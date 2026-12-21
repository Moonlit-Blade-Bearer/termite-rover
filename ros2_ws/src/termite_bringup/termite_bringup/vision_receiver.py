#!/usr/bin/env python3
"""K230 视觉接收节点。

从 /dev/k230（USB CDC）读取检测帧，发布 vision_msgs/Detection2DArray。

K230 端帧格式（ASCII 行）：
    $D,<seq>,<json>,<crc16>\\n
    json = {"w":640,"h":360,"fps":19.1,"d":[["person",x,y,w,h,score], ...]}
    crc16 = CRC-16/CCITT-FALSE(json)

设计要点：
- 串口线程持续读、按行解析；断线自动重连（K230 复位会重枚举）
- CRC 校验失败只计数、不发布
- 检测框坐标归一化到 0..1 再发布，方便下游与分辨率解耦
"""
import os
import threading
import time

import rclpy
import serial
from rclpy.node import Node
from vision_msgs.msg import (
    BoundingBox2D,
    Detection2D,
    Detection2DArray,
    ObjectHypothesis,
    ObjectHypothesisWithPose,
)

from termite_bringup.vision_core import (
    LINE_BAD_CRC,
    LINE_BAD_JSON,
    LINE_IGNORE,
    OffsetEstimator,
    PulseMapper,
    is_stale,
    parse_frame,
    parse_line,
)


class VisionReceiver(Node):
    def __init__(self):
        super().__init__('vision_receiver')
        self.declare_parameter('port', '/dev/k230')
        self.declare_parameter('baud', 115200)
        self.declare_parameter('topic', '/detections')
        self.declare_parameter('frame_id', 'k230_camera')
        self.declare_parameter('stale_sec', 3.0)
        self.declare_parameter('pulse_file', '/root/ros2_ws/k230_pulses.log')
        self.declare_parameter('pulse_stamp', True)

        self.port = self.get_parameter('port').value
        self.baud = int(self.get_parameter('baud').value)
        self.frame_id = self.get_parameter('frame_id').value
        self.stale_sec = float(self.get_parameter('stale_sec').value)
        self.pulse_file = self.get_parameter('pulse_file').value
        self.use_pulse_stamp = bool(self.get_parameter('pulse_stamp').value)

        self.pub = self.create_publisher(Detection2DArray, self.get_parameter('topic').value, 10)

        self.ser = None
        self.buf = b''
        self.stop = False
        self.lock = threading.Lock()

        self.frames = 0
        self.bad_crc = 0
        self.bad_json = 0
        self.dets = 0
        self.last_rx = 0.0
        # K230 没有 RTC：用它自带的 ticks_ms 估计采集时刻。
        # offset = 主机接收时间 - K230 ticks；取滑动窗口最小值作为"零延迟"基准。
        self.offset_estimator = OffsetEstimator(maxlen=200)
        # 2026-12-21：在线脉冲映射（K230 帧带 p/pn；宿主 pin7 捕获边沿写 pulse_file）
        self.pulse_mapper = PulseMapper()
        self.pulse_offset = 0
        self.pulse_inode = None
        self.pulse_stamps = 0
        self.pulse_fallbacks = 0

        self.thread = threading.Thread(target=self._reader, daemon=True)
        self.thread.start()

        self.create_timer(5.0, self._report)
        self.create_timer(1.0, self._check_stale)
        self.get_logger().info('vision_receiver: %s @ %d -> %s' % (
            self.port, self.baud, self.get_parameter('topic').value))

    # ---------- 串口线程 ----------
    def _reader(self):
        while not self.stop and rclpy.ok():
            if self.ser is None:
                try:
                    self.ser = serial.Serial(self.port, self.baud, timeout=0.02)
                    self.get_logger().info('串口已打开：%s' % self.port)
                except Exception as exc:
                    self.get_logger().warn('打不开 %s：%s（1s 后重试）' % (self.port, exc),
                                           throttle_duration_sec=10.0)
                    time.sleep(1.0)
                    continue

            try:
                n_waiting = self.ser.in_waiting
                chunk = self.ser.read(n_waiting if n_waiting > 0 else 1)
            except Exception as exc:
                self.get_logger().warn('读串口失败：%s（重连）' % exc)
                try:
                    self.ser.close()
                except Exception:
                    pass
                self.ser = None
                time.sleep(0.5)
                continue

            if not chunk:
                continue
            self.buf += chunk
            if len(self.buf) > 65536:          # 防御：异常数据不涨内存
                self.buf = self.buf[-8192:]
            while b'\n' in self.buf:
                line, self.buf = self.buf.split(b'\n', 1)
                try:
                    self._handle(line.strip())
                except Exception as exc:
                    self.get_logger().warn('解析异常：%s' % exc, throttle_duration_sec=5.0)

    def _sync_pulses(self, rx_ts):
        """从宿主脉冲日志增量读取 pin7 上升沿时间戳，喂给 PulseMapper。"""
        if not self.use_pulse_stamp or not self.pulse_file:
            return
        try:
            st = os.stat(self.pulse_file)
        except OSError:
            return
        if self.pulse_inode != st.st_ino or st.st_size < self.pulse_offset:
            self.pulse_inode = st.st_ino
            self.pulse_offset = 0
            self.pulse_mapper.reset_edges()
        if st.st_size <= self.pulse_offset:
            return
        try:
            with open(self.pulse_file, 'r') as fh:
                fh.seek(self.pulse_offset)
                chunk = fh.read()
                self.pulse_offset = fh.tell()
        except OSError:
            return
        edges = []
        for line in chunk.splitlines():
            text = line.strip()
            if not text:
                continue
            try:
                edges.append(float(text))
            except ValueError:
                continue
        if edges:
            self.pulse_mapper.add_edges(edges)

    def _handle(self, line):
        if line.startswith(b'$READY'):
            self.get_logger().info('K230 检测器就绪')
            return
        if line.startswith(b'$ERR') or line.startswith(b'$STOP'):
            self.get_logger().warn(line.decode(errors='replace'))
            return
        if line.startswith(b'$TIMEOUT') or line.startswith(b'$BOOT_') or line.startswith(b'$CLEANUP_ERR'):
            # 2026-12-17：K230 端退出/超时/启动异常行要上日志（以前静默忽略，
            # 导致 MAX_SEC=3600 每小时退出时主机侧看不到原因）
            self.get_logger().warn(line.decode(errors='replace'))
            return
        parsed = parse_line(line)
        if parsed.status == LINE_IGNORE:
            return
        if parsed.status == LINE_BAD_CRC:
            self.bad_crc += 1
            return
        if parsed.status == LINE_BAD_JSON:
            self.bad_json += 1
            return

        data = parsed.data
        self.frames += 1
        now = time.time()
        self.last_rx = now

        # K230 采集时间戳 -> 主机时间：优先用脉冲映射（p/pn + 宿主 pin7 边沿），
        # 没有脉冲数据时回退旧的最小偏移估计。
        frame = parse_frame(data)
        stamp_ns = None
        if self.use_pulse_stamp:
            self._sync_pulses(now)
            stamp_ns = self.pulse_mapper.map(
                data.get('pn'), data.get('p'), frame.tick_ms, now)
            if stamp_ns is not None:
                self.pulse_stamps += 1
        if stamp_ns is None and frame.tick_ms is not None:
            self.pulse_fallbacks += 1
            now_ns = int(now * 1000000000)
            with self.lock:
                stamp_ns = self.offset_estimator.update(frame.tick_ms, now_ns)

        self._publish(frame, stamp_ns)

    def _publish(self, frame, stamp_ns=None):
        msg = Detection2DArray()
        if stamp_ns:
            msg.header.stamp.sec = int(stamp_ns // 1000000000)
            msg.header.stamp.nanosec = int(stamp_ns % 1000000000)
        else:
            msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = self.frame_id

        with self.lock:
            for item in frame.detections:
                det = Detection2D()
                det.header = msg.header
                box = BoundingBox2D()
                # vision_msgs 的 Pose2D 是 position(x,y) + theta
                box.center.position.x = item.center_x
                box.center.position.y = item.center_y
                box.center.theta = 0.0
                box.size_x = item.size_x
                box.size_y = item.size_y
                det.bbox = box

                hyp = ObjectHypothesis()
                hyp.class_id = item.class_id
                hyp.score = item.score
                oh = ObjectHypothesisWithPose()
                oh.hypothesis = hyp
                det.results.append(oh)
                msg.detections.append(det)

            self.dets += len(msg.detections)
            self.pub.publish(msg)

    # ---------- 诊断 ----------
    def _report(self):
        with self.lock:
            age = time.time() - self.last_rx if self.last_rx else -1
            jitter = self.offset_estimator.jitter_ms()
            frames, dets = self.frames, self.dets
            bad_crc, bad_json = self.bad_crc, self.bad_json
            pulse_stamps, fallbacks = self.pulse_stamps, self.pulse_fallbacks
        self.get_logger().info(
            'frames=%d dets=%d bad_crc=%d bad_json=%d last=%.1fs offset_jitter=%.1fms pulse=%d fallback=%d' % (
                frames, dets, bad_crc, bad_json, age, jitter, pulse_stamps, fallbacks))

    def _check_stale(self):
        now = time.time()
        if is_stale(self.last_rx, now, self.stale_sec):
            self.get_logger().warn('K230 超过 %.1fs 无有效帧' % (now - self.last_rx),
                                   throttle_duration_sec=5.0)

    def destroy_node(self):
        self.stop = True
        try:
            if self.ser is not None:
                self.ser.close()
        except Exception:
            pass
        super().destroy_node()


def main():
    rclpy.init()
    node = VisionReceiver()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
