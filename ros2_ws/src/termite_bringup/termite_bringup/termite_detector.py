#!/usr/bin/env python3
"""T9.5 毫米波白蚁检测节点。

流程：
    /dev/radar_cfg 配置雷达 → /dev/radar_data 读 921600 流
    → radar_iq 解析/组帧 → 滚动窗口 256 帧
    → 每 128 帧跑一次 CNN（板厚回归） → /termite/detection (std_msgs/String JSON)

设计：
    - 读取线程只做串口 + 解析，保证 100Hz 不丢帧
    - 推理线程独立，窗口快照通过 Queue(maxsize=1) 传递（慢时丢旧窗口）
    - 模型目录默认 /root/ros2_ws/ml（挂载卷），需要 torch
"""
import json
import math
import os
import queue
import sys
import threading
import time
from collections import deque

# 2026-12-22：256x160 小矩阵 SVD/小 CNN 在 4 核 Jetson 上多线程反而更慢，
# 且会和监控探针抢 CPU（实测单线程 SVD+CNN ≈40ms vs 多线程 170ms+）。
# OpenBLAS 环境变量必须在 import numpy 之前设置；torch 线程数在 import 后设置。
os.environ.setdefault('OPENBLAS_NUM_THREADS', '1')
os.environ.setdefault('OMP_NUM_THREADS', '1')
os.environ.setdefault('MKL_NUM_THREADS', '1')

import numpy as np  # noqa: E402
import rclpy  # noqa: E402
import serial  # noqa: E402
import torch  # noqa: E402
from rclpy.node import Node  # noqa: E402
from termite_interfaces.msg import TermiteDetection  # noqa: E402

from termite_bringup.depth_calibration import correct_depth, depth_band  # noqa: E402
from termite_bringup.radar_iq import FrameAssembler, PacketStreamParser  # noqa: E402

torch.set_num_threads(1)

sys.path.insert(0, '/root/ros2_ws/ml')
import config as C          # noqa: E402
import model                # noqa: E402
import pipeline             # noqa: E402

N_RAW_COL = 160


class TermiteDetector(Node):
    def __init__(self):
        super().__init__('termite_detector')
        self.declare_parameter('cfg_port', '/dev/radar_cfg')
        self.declare_parameter('data_port', '/dev/radar_data')
        self.declare_parameter('cfg_file', '/root/ros2_ws/radar_dataset.cfg')
        self.declare_parameter('ckpt', '/root/ros2_ws/ml/best_multitask.pth')
        self.declare_parameter('topic', '/termite/detection')
        self.declare_parameter('stride', 128)          # 每 128 帧（1.28s）推理一次
        self.declare_parameter('configure_radar', True)
        self.declare_parameter('detect_threshold', 0.5)
        self.declare_parameter('calibration', '/root/ros2_ws/ml/best_multitask.calib.json')
        self.declare_parameter('depth_calibration', True)   # 薄板偏移 + 保守区间

        self.pub = self.create_publisher(TermiteDetection, self.get_parameter('topic').value, 10)
        self.stride = max(1, int(self.get_parameter('stride').value))

        # ---- 模型 ----
        ckpt_path = self.get_parameter('ckpt').value
        ck = torch.load(ckpt_path, map_location='cpu')
        self.multitask = (ck.get('task') == 'multitask')
        if self.multitask:
            self.net = model.build_multitask_model()
        else:
            self.net = model.build_model()
        self.net.load_state_dict(ck['model_state'])
        self.net.eval()
        self.stats = (np.asarray(ck['feat_mean'], dtype=np.float32),
                      np.asarray(ck['feat_std'], dtype=np.float32),
                      float(ck['y_mean']), float(ck['y_std']))
        self.threshold = float(self.get_parameter('detect_threshold').value)
        self.calibrate_depth = bool(self.get_parameter('depth_calibration').value)

        # 概率校准（温度缩放 / Platt），没有文件就用原始 sigmoid
        self.calib = None
        calib_path = self.get_parameter('calibration').value
        if calib_path and os.path.exists(calib_path):
            try:
                with open(calib_path, 'r', encoding='utf-8') as f:
                    self.calib = json.load(f)
                self.get_logger().info('校准已加载：method=%s T=%.3f'
                                       % (self.calib.get('method'),
                                          float(self.calib.get('temperature', 1.0))))
            except Exception as exc:
                self.get_logger().warn('校准文件读取失败：%s' % exc)

        self.get_logger().info(
            '模型已加载：%s（task=%s，%d 参数）'
            % (ckpt_path, 'multitask' if self.multitask else 'depth', model.count_params(self.net)))

        # ---- 状态 ----
        self.stop = False
        self.window = deque(maxlen=C.WINDOW_LEN)
        self.frames = 0
        self.windows_done = 0
        self.depth = float('nan')
        self.depth_raw = float('nan')
        self.prob = 0.0
        self.detected = False
        self.last_window_time = 0.0
        self.win_queue = queue.Queue(maxsize=1)
        self.lock = threading.Lock()
        self.t0 = time.time()

        # ---- 线程 ----
        self.reader = threading.Thread(target=self._read_loop, daemon=True)
        self.infer = threading.Thread(target=self._infer_loop, daemon=True)
        self.reader.start()
        self.infer.start()
        self.create_timer(5.0, self._report)

    # ---------------- 雷达 ----------------
    def _configure(self):
        cfg_file = self.get_parameter('cfg_file').value
        with open(cfg_file) as f:
            lines = [line.strip() for line in f
                     if line.strip() and not line.strip().startswith('%')]
        cfg_port = self.get_parameter('cfg_port').value
        last_exc = None
        for attempt in range(1, 4):
            s = None
            try:
                s = serial.Serial(cfg_port, 115200, timeout=0.1)
                time.sleep(0.3)
                s.write(b'\r')
                time.sleep(0.2)
                s.read(256)
                # 2026-12-21：若雷达已在 streaming（如检测节点单独重启），直接发
                # configDataPort/flushCfg 会触发 CP2105 USB 复位/读超时导致配置失败；
                # 先 sensorStop 再按 cfg 文件配置，并允许失败后等待 USB 重枚举重试。
                s.write(b'sensorStop\r')
                time.sleep(0.1)
                s.read(256)
                for line in lines:
                    s.write((line + '\r').encode())
                    time.sleep(0.05)
                    resp = s.read(512).decode(errors='replace')
                    if 'error' in resp.lower():
                        self.get_logger().warn('雷达配置报错：%s -> %s' % (line, resp.strip()[-60:]))
                    if line == 'configDataPort 921600 1':
                        time.sleep(0.3)
                return
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                self.get_logger().warn(
                    '雷达配置失败（第 %d/3 次）：%s；等待 USB 重新枚举后重试' % (attempt, exc))
            finally:
                if s is not None:
                    try:
                        s.close()
                    except Exception:  # noqa: BLE001
                        pass
            time.sleep(2.0)
        if last_exc is not None:
            raise last_exc

    def _read_loop(self):
        configure_radar = bool(self.get_parameter('configure_radar').value)
        configured = not configure_radar
        next_config_try = 0.0
        last_frame_at = time.monotonic()
        parser = None
        assembler = FrameAssembler(antenna_count=4, range_bins=20)
        ser = None

        while not self.stop:
            now = time.monotonic()
            if configure_radar and not configured and now >= next_config_try:
                try:
                    self._configure()
                    configured = True
                    self.get_logger().info('雷达已配置')
                except Exception as exc:
                    # 配置口暂时不可用（USB 未枚举/刚复位）不阻塞：先试着读数据口，
                    # 同时每 5s 重试配置，直到收到数据流或配置成功。
                    self.get_logger().error('雷达配置失败：%s（5s 后重试）' % exc)
                    next_config_try = now + 5.0

            if ser is None:
                try:
                    # timeout 只做无数据时的轮询节拍；每轮只读当前已到的字节，
                    # 避免 read(65536) 攒满/等满 200ms 才批处理一次引入额外延迟。
                    ser = serial.Serial(
                        self.get_parameter('data_port').value, 921600, timeout=0.05)
                    ser.reset_input_buffer()
                    parser = PacketStreamParser(range_bins=20)
                    assembler = FrameAssembler(antenna_count=4, range_bins=20)
                    last_frame_at = time.monotonic()
                    self.get_logger().info('数据口已打开')
                except Exception as exc:
                    self.get_logger().warn('数据口打不开：%s（1s 后重试）' % exc)
                    for _ in range(10):
                        if self.stop:
                            break
                        time.sleep(0.1)
                    continue

            try:
                n_waiting = ser.in_waiting
                chunk = ser.read(n_waiting if n_waiting > 0 else 1)
            except Exception as exc:
                self.get_logger().warn('读数据口失败：%s（重新配置/打开）' % exc)
                try:
                    ser.close()
                except Exception:
                    pass
                ser = None
                # 数据口读错通常伴随 USB 重枚举，雷达配置也会丢，需重配
                if configure_radar:
                    configured = False
                    next_config_try = 0.0
                time.sleep(0.5)
                continue

            got_frame = False
            if chunk:
                for pkt in parser.feed(chunk):
                    frame = assembler.add(pkt)
                    if frame is None:
                        continue
                    got_frame = True
                    with self.lock:
                        self.frames += 1
                        self.window.append((frame.iq.reshape(-1).astype(np.float32),
                                            int(frame.host_time_ns)))
                        ready = (len(self.window) == C.WINDOW_LEN
                                 and self.frames % self.stride == 0)
                        if ready:
                            snapshot = np.array([w[0] for w in self.window], dtype=np.float32)
                            end_ns = self.window[-1][1]
                        else:
                            snapshot = None
                            end_ns = 0
                    if snapshot is not None:
                        try:
                            self.win_queue.put_nowait((snapshot, end_ns))
                        except queue.Full:
                            pass
            if got_frame:
                last_frame_at = time.monotonic()
                if not configured:
                    # 数据口已经有完整帧：说明雷达在外部已配置/仍在 streaming，
                    # 不必再抢配置口；若后面断流会重新走配置流程。
                    configured = True
                    self.get_logger().info('检测到雷达数据流，跳过配置重试')
            elif time.monotonic() - last_frame_at > 5.0:
                self.get_logger().warn('数据口 5s 无完整帧，重开串口/重配雷达')
                try:
                    ser.close()
                except Exception:
                    pass
                ser = None
                if configure_radar:
                    configured = False
                    next_config_try = 0.0

    # ---------------- 推理 ----------------
    def _calibrated_prob(self, logit):
        """把 logit 转成校准后的概率（无校准文件则原始 sigmoid）。"""
        if not self.calib:
            return self._sigmoid(logit)
        method = self.calib.get('method', 'temperature')
        if method == 'platt':
            a = float(self.calib.get('platt_a', 1.0))
            b = float(self.calib.get('platt_b', 0.0))
            return self._sigmoid(a * logit + b)
        t = max(float(self.calib.get('temperature', 1.0)), 1e-3)
        return self._sigmoid(logit / t)

    @staticmethod
    def _sigmoid(x):
        x = max(min(x, 50.0), -50.0)
        return 1.0 / (1.0 + math.exp(-x))

    def _infer_loop(self):
        while not self.stop:
            try:
                win, window_end_ns = self.win_queue.get(timeout=0.5)
            except queue.Empty:
                continue
            t0 = time.time()
            try:
                if self.multitask:
                    dyn, static_c = pipeline.svd_step(win)
                    feats = pipeline.feature_step(dyn, static_c,
                                                  norm=(self.stats[0], self.stats[1]))
                    x = torch.from_numpy(feats).unsqueeze(0)
                    with torch.no_grad():
                        d_raw, logit = self.net(x)
                    depth = float(pipeline.decode_step(
                        d_raw.cpu().numpy().ravel(), self.stats[2], self.stats[3])[0])
                    prob = self._calibrated_prob(float(logit.item()))
                    times = {'T_total': time.time() - t0}
                else:
                    depth, times = pipeline.full_pipeline(win, self.net, self.stats, device='cpu')
                    prob = 0.0
            except Exception as exc:
                self.get_logger().warn('推理失败：%s' % exc)
                continue
            raw_depth = float(depth)
            depth_low = depth_high = None
            depth_conf = ''
            if self.calibrate_depth and math.isfinite(raw_depth):
                depth = correct_depth(raw_depth)
                depth_low, depth_high, depth_conf = depth_band(raw_depth)

            detected = prob >= self.threshold
            with self.lock:
                self.depth = float(depth)
                self.depth_raw = raw_depth
                self.prob = float(prob)
                self.detected = bool(detected)
                self.windows_done += 1
                self.last_window_time = time.time()
                frames = self.frames
                windows_done = self.windows_done
            msg = TermiteDetection()
            if window_end_ns > 0:
                # 用窗口最后一帧的采集时刻，而不是推理完成时刻
                msg.header.stamp.sec = int(window_end_ns // 1000000000)
                msg.header.stamp.nanosec = int(window_end_ns % 1000000000)
            else:
                msg.header.stamp = self.get_clock().now().to_msg()
            msg.header.frame_id = 'radar'
            msg.valid = True
            msg.detected = bool(detected)      # 分类模型输出
            msg.confidence = float(prob)
            msg.depth_mm = float(depth)
            msg.infer_ms = float(times['T_total'] * 1000.0)
            msg.frames = int(C.WINDOW_LEN)
            msg.source = 'mmwave'
            debug = {
                'total_frames': int(frames),
                'windows_done': int(windows_done),
                'window_end_ns': int(window_end_ns),
                'publish_latency_ms': round((time.time() - window_end_ns / 1e9) * 1000.0, 1),
                'depth_raw_mm': round(raw_depth, 2),
            }
            if depth_low is not None:
                debug.update({
                    'depth_low_mm': round(depth_low, 2),
                    'depth_high_mm': round(depth_high, 2),
                    'depth_confidence': depth_conf,
                })
            msg.debug_json = json.dumps(debug)
            self.pub.publish(msg)

    # ---------------- 诊断 ----------------
    def _report(self):
        el = time.time() - self.t0
        with self.lock:
            self.get_logger().info(
                'frames=%d fps=%.1f windows=%d depth=%.2fmm raw=%.2fmm P=%.2f detected=%s'
                % (self.frames, self.frames / max(el, 1), self.windows_done,
                   self.depth, self.depth_raw, self.prob, self.detected))

    def destroy_node(self):
        self.stop = True
        super().destroy_node()


def main():
    rclpy.init()
    node = TermiteDetector()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
