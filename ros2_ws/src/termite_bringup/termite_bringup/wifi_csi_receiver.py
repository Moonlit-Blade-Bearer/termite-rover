#!/usr/bin/env python3
"""ESP32-S3 Wi-Fi CSI 接收节点。

从 /dev/esp32_csi（921600 8N1）读取二进制 CSI 帧，校验 CRC 后发布：
  - /wifi/csi         termite_interfaces/WifiCsi   每帧一条
  - /wifi/csi/status  std_msgs/String (JSON)       每 report_period 秒一条

二进制协议见 wifi_csi_core.py。串口打不开/拔出/固件重启时自动重连；
host 侧 header.stamp 用接收时刻（Jetson 已由 chrony 对时）。
"""
import json
import socket
import threading
import time

import rclpy
import serial
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from std_msgs.msg import Float32, String
from termite_interfaces.msg import WifiCsi

from termite_bringup.wifi_csi_core import (
    FrameParser,
    WifiCsiStats,
    counter_deltas,
    csi_mean_amplitude,
    csi_to_int8_list,
    seq_gap_dropped,
)
from termite_bringup.mdns_resolve import resolve_a


class WifiCsiReceiver(Node):
    def __init__(self):
        super().__init__('wifi_csi_receiver')
        self.declare_parameter('port', '/dev/esp32_csi')
        self.declare_parameter('baud', 921600)
        self.declare_parameter('topic', '/wifi/csi')
        self.declare_parameter('status_topic', '/wifi/csi/status')
        self.declare_parameter('frame_id', 'esp32_csi')
        self.declare_parameter('stale_sec', 3.0)
        self.declare_parameter('report_period', 5.0)
        self.declare_parameter('trigger_ip', '192.168.0.107')
        self.declare_parameter('trigger_port', 5000)
        self.declare_parameter('trigger_hz', 50.0)
        self.declare_parameter('mdns_discovery', True)
        self.declare_parameter('mdns_host', 'termite-esp32s3.local')
        self.declare_parameter('mdns_period', 5.0)

        self.port = str(self.get_parameter('port').value)
        self.baud = int(self.get_parameter('baud').value)
        self.frame_id = str(self.get_parameter('frame_id').value)
        self.stale_sec = float(self.get_parameter('stale_sec').value)
        report_period = max(float(self.get_parameter('report_period').value), 0.5)
        self.trigger_ip = str(self.get_parameter('trigger_ip').value)
        self.trigger_port = int(self.get_parameter('trigger_port').value)
        self.trigger_hz = float(self.get_parameter('trigger_hz').value)
        self.mdns_discovery = bool(self.get_parameter('mdns_discovery').value)
        self.mdns_host = str(self.get_parameter('mdns_host').value)
        self.mdns_period = float(self.get_parameter('mdns_period').value)

        self.pub = self.create_publisher(WifiCsi, self.get_parameter('topic').value, 10)
        self.pub_status = self.create_publisher(
            String, self.get_parameter('status_topic').value, 10)
        # 供 Foxglove Plot 面板直接绘图的数值话题
        self.pub_rssi = self.create_publisher(Float32, '/wifi/csi/rssi', 10)
        self.pub_amp = self.create_publisher(Float32, '/wifi/csi/amp_mean', 10)
        self.pub_rate = self.create_publisher(Float32, '/wifi/csi/rate_hz', 10)
        self.pub_age = self.create_publisher(Float32, '/wifi/csi/age_ms', 10)

        self.ser = None
        self.parser = FrameParser()
        self.stop = False
        self.lock = threading.Lock()
        self.last_seq = None

        self.frames = 0
        self.window_frames = 0
        self.window_start = time.monotonic()
        self.last_rx = None
        self.seq_dropped = 0
        self.last_rssi = 0
        self.last_channel = 0
        self.last_csi_len = 0
        self.bad_crc = 0
        self.bad_length = 0
        self.skipped_bytes = 0
        self.connected = False
        self.trigger_sent = 0
        self.trigger_errors = 0
        self.trigger_gap_max = 0.0
        self.mdns_resolved = None
        self.prev_report = {}
        self.prev_board_report = {}
        self.board = None
        self.board_rx = None

        self.thread = threading.Thread(target=self._reader, daemon=True)
        self.thread.start()
        self.trigger_thread = threading.Thread(target=self._trigger_loop, daemon=True)
        if self.trigger_hz > 0.0:
            self.trigger_thread.start()
        self.mdns_thread = threading.Thread(target=self._mdns_loop, daemon=True)
        if self.mdns_discovery:
            self.mdns_thread.start()

        self.create_timer(report_period, self._report)
        self.get_logger().info(
            'wifi_csi_receiver: %s @ %d -> %s（串口打开后 UDP 触发 %.0fHz -> %s:%d；mDNS 发现 %s）' % (
                self.port, self.baud, self.get_parameter('topic').value,
                self.trigger_hz, self.trigger_ip, self.trigger_port,
                '开' if self.mdns_discovery else '关'))

    # ---------- 串口线程 ----------
    def _reader(self):
        while not self.stop and rclpy.ok():
            if self.ser is None:
                try:
                    self.ser = serial.Serial(self.port, self.baud, timeout=0.05)
                    with self.lock:
                        self.parser.reset()
                        self.last_seq = None
                        self.connected = True
                    self.get_logger().info('CSI 串口已打开：%s @ %d' % (self.port, self.baud))
                except Exception as exc:
                    with self.lock:
                        self.connected = False
                    self.get_logger().warn(
                        '打不开 %s：%s（1s 后重试）' % (self.port, exc),
                        throttle_duration_sec=10.0)
                    time.sleep(1.0)
                    continue

            try:
                waiting = self.ser.in_waiting
                chunk = self.ser.read(min(max(waiting, 1), 4096))
            except Exception as exc:
                self.get_logger().warn('读 CSI 串口失败：%s（重连）' % exc,
                                       throttle_duration_sec=5.0)
                try:
                    self.ser.close()
                except Exception:
                    pass
                self.ser = None
                with self.lock:
                    self.connected = False
                time.sleep(0.5)
                continue

            if not chunk:
                continue

            frames = self.parser.feed(chunk)
            for frame in frames:
                try:
                    self._handle_frame(frame)
                except Exception as exc:
                    self.get_logger().warn('CSI 发布异常：%s' % exc,
                                           throttle_duration_sec=5.0)
            with self.lock:
                self.bad_crc = self.parser.bad_crc
                self.bad_length = self.parser.bad_length
                self.skipped_bytes = self.parser.skipped_bytes

    def _trigger_loop(self):
        """串口连上后按 trigger_hz 向板子 UDP 5000 发触发包，产生 CSI 下行流量。"""
        if self.trigger_hz <= 0.0:
            return
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        period = 1.0 / self.trigger_hz
        next_t = time.monotonic()
        last_tick = None
        while not self.stop and rclpy.ok():
            now = time.monotonic()
            if last_tick is not None:
                gap_ms = (now - last_tick) * 1000.0
                with self.lock:
                    if gap_ms > self.trigger_gap_max:
                        self.trigger_gap_max = gap_ms
            last_tick = now
            with self.lock:
                connected = self.connected
                tip = self.trigger_ip
                tport = self.trigger_port
            if connected:
                try:
                    sock.sendto(b'csi-ping', (tip, tport))
                    with self.lock:
                        self.trigger_sent += 1
                except OSError as exc:
                    with self.lock:
                        self.trigger_errors += 1
                    self.get_logger().warn(
                        'CSI 触发 UDP 发送失败：%s' % exc,
                        throttle_duration_sec=10.0)
            next_t += period
            delay = next_t - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            else:
                next_t = time.monotonic()
        sock.close()

    def _mdns_loop(self):
        """周期解析板子主机名，板子 DHCP 换 IP 后自动更新 trigger_ip。"""
        if not self.mdns_discovery:
            return
        period = max(self.mdns_period, 1.0)
        while not self.stop and rclpy.ok():
            ip = resolve_a(self.mdns_host, timeout=2.0)
            if ip:
                with self.lock:
                    changed = ip != self.trigger_ip
                    first = self.mdns_resolved is None
                    self.trigger_ip = ip
                    self.mdns_resolved = ip
                if changed or first:
                    self.get_logger().info(
                        '[wifi_csi] mDNS %s -> %s（%s）' % (
                            self.mdns_host, ip,
                            'trigger_ip 已更新' if changed else '首次解析'))
            end = time.monotonic() + period
            while not self.stop and time.monotonic() < end:
                time.sleep(0.2)

    def _handle_frame(self, frame):
        if isinstance(frame, WifiCsiStats):
            self._handle_stats(frame)
            return
        msg = WifiCsi()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = self.frame_id
        msg.device_seq = int(frame.seq)
        msg.device_ts = int(frame.timestamp)
        msg.src_mac = frame.mac
        msg.channel = int(frame.channel)
        msg.rssi = int(frame.rssi)
        msg.rate = int(frame.rate)
        msg.sig_mode = int(frame.sig_mode)
        msg.mcs = int(frame.mcs)
        msg.noise_floor = int(frame.noise_floor)
        msg.agc_gain = int(frame.agc_gain)
        msg.ant = int(frame.ant)
        msg.csi = csi_to_int8_list(frame.csi)
        self.pub.publish(msg)

        rssi_msg = Float32()
        rssi_msg.data = float(frame.rssi)
        self.pub_rssi.publish(rssi_msg)
        amp_msg = Float32()
        amp_msg.data = float(csi_mean_amplitude(frame.csi))
        self.pub_amp.publish(amp_msg)

        now = time.monotonic()
        with self.lock:
            if self.last_seq is not None:
                self.seq_dropped += seq_gap_dropped(self.last_seq, frame.seq)
            self.last_seq = int(frame.seq)
            self.frames += 1
            self.window_frames += 1
            self.last_rx = now
            self.last_rssi = int(frame.rssi)
            self.last_channel = int(frame.channel)
            self.last_csi_len = len(frame.csi)

    def _handle_stats(self, frame):
        """固件 5s 统计帧：记录板端回调/队列丢弃/高水位/最大串口写耗时。"""
        now = time.monotonic()
        with self.lock:
            self.board = {
                'callbacks': int(frame.callbacks),
                'dropped': int(frame.dropped),
                'udp_packets': int(frame.udp_packets),
                'queue_high_water': int(frame.queue_high_water),
                'queue_capacity': int(frame.queue_capacity),
                'max_tx_us': int(frame.max_tx_us),
            }
            self.board_rx = now

    # ---------- 频率/age 诊断 ----------
    def _report(self):
        now = time.monotonic()
        with self.lock:
            elapsed = max(now - self.window_start, 1e-6)
            frames = self.window_frames
            age = None if self.last_rx is None else round(max(now - self.last_rx, 0.0), 3)
            payload = {
                'window_s': round(elapsed, 2),
                'frames': frames,
                'rate_hz': round(frames / elapsed, 2),
                'total_frames': self.frames,
                'bad_crc': self.bad_crc,
                'bad_length': self.bad_length,
                'skipped_bytes': self.skipped_bytes,
                'seq_dropped': self.seq_dropped,
                'last_age_s': age,
                'last_rssi': self.last_rssi,
                'last_channel': self.last_channel,
                'last_csi_len': self.last_csi_len,
                'connected': self.connected,
                'trigger_ip': self.trigger_ip,
                'trigger_port': self.trigger_port,
                'trigger_hz': self.trigger_hz,
                'trigger_sent': self.trigger_sent,
                'trigger_errors': self.trigger_errors,
                'mdns_host': self.mdns_host,
                'mdns_discovery': self.mdns_discovery,
                'mdns_resolved': self.mdns_resolved,
            }
            cur = {
                'bad_crc': self.bad_crc,
                'bad_length': self.bad_length,
                'skipped_bytes': self.skipped_bytes,
                'seq_dropped': self.seq_dropped,
                'trigger_sent': self.trigger_sent,
                'trigger_errors': self.trigger_errors,
            }
            deltas = counter_deltas(self.prev_report, cur)
            self.prev_report = cur
            payload.update({
                'bad_crc_window': deltas['bad_crc'],
                'bad_length_window': deltas['bad_length'],
                'skipped_bytes_window': deltas['skipped_bytes'],
                'seq_dropped_window': deltas['seq_dropped'],
                'trigger_sent_window': deltas['trigger_sent'],
                'trigger_errors_window': deltas['trigger_errors'],
                'trigger_gap_max_ms': round(self.trigger_gap_max, 1),
            })
            self.trigger_gap_max = 0.0

            board = None
            board_age = None
            bdeltas = None
            if self.board is not None:
                board = dict(self.board)
                board_age = round(max(now - self.board_rx, 0.0), 3)
                cur_board = {
                    'callbacks': board['callbacks'],
                    'dropped': board['dropped'],
                    'udp_packets': board['udp_packets'],
                }
                bdeltas = counter_deltas(self.prev_board_report, cur_board)
                self.prev_board_report = cur_board
            payload.update({
                'board_dropped': None if board is None else board['dropped'],
                'board_callbacks': None if board is None else board['callbacks'],
                'board_udp_packets': None if board is None else board['udp_packets'],
                'board_queue_high_water': (
                    None if board is None else board['queue_high_water']),
                'board_queue_capacity': (
                    None if board is None else board['queue_capacity']),
                'board_max_tx_us': None if board is None else board['max_tx_us'],
                'board_age_s': board_age,
                'board_dropped_window': (
                    None if bdeltas is None else bdeltas['dropped']),
                'board_callbacks_window': (
                    None if bdeltas is None else bdeltas['callbacks']),
                'board_udp_window': (
                    None if bdeltas is None else bdeltas['udp_packets']),
            })
            self.window_start = now
            self.window_frames = 0

        msg = String()
        msg.data = json.dumps(payload, sort_keys=True)
        self.pub_status.publish(msg)
        rate_msg = Float32()
        rate_msg.data = float(payload['rate_hz'])
        self.pub_rate.publish(rate_msg)
        if age is not None:
            age_msg = Float32()
            age_msg.data = float(age * 1000.0)
            self.pub_age.publish(age_msg)

        def _fmt(value):
            return '-' if value is None else str(value)

        self.get_logger().info(
            '[wifi_csi] rate=%.1fHz win=%d total=%d bad_crc=%d bad_len=%d '
            'skip=%d seq_drop=%d age=%s rssi=%d ch=%d len=%d trig=%d '
            'd_seq=%d d_skip=%d d_crc=%d d_trig=%d tgap=%.0fms '
            'bdrop=%s bdrop_d=%s bcb=%s bqhw=%s btx_us=%s' % (
                payload['rate_hz'], frames, payload['total_frames'],
                payload['bad_crc'], payload['bad_length'], payload['skipped_bytes'],
                payload['seq_dropped'],
                'none' if age is None else '%.3fs' % age,
                payload['last_rssi'], payload['last_channel'], payload['last_csi_len'],
                payload['trigger_sent'],
                deltas['seq_dropped'], deltas['skipped_bytes'], deltas['bad_crc'],
                deltas['trigger_sent'], payload['trigger_gap_max_ms'],
                _fmt(payload['board_dropped']),
                _fmt(payload['board_dropped_window']),
                _fmt(payload['board_callbacks']),
                '%s/%s' % (_fmt(payload['board_queue_high_water']),
                           _fmt(payload['board_queue_capacity'])),
                _fmt(payload['board_max_tx_us'])))
        anomaly = (deltas['seq_dropped'] or deltas['skipped_bytes'] or
                   deltas['bad_crc'] or deltas['bad_length'] or
                   (bdeltas is not None and bdeltas['dropped']))
        if anomaly:
            self.get_logger().warn(
                '[wifi_csi_anomaly] window_s=%.1f rate=%.1fHz d_seq=%d '
                'd_skip=%d d_crc=%d d_len=%d board_drop_d=%s '
                'trig_gap=%.0fms' % (
                    payload['window_s'], payload['rate_hz'],
                    deltas['seq_dropped'], deltas['skipped_bytes'],
                    deltas['bad_crc'], deltas['bad_length'],
                    _fmt(None if bdeltas is None else bdeltas['dropped']),
                    payload['trigger_gap_max_ms']))
        if age is None or age > self.stale_sec:
            self.get_logger().warn(
                'ESP32 CSI %s 无有效帧（port=%s；检查 /dev/esp32_csi / 固件 / LM90 连接）' % (
                    '尚未收到' if age is None else '超过 %.1fs' % self.stale_sec,
                    self.port),
                throttle_duration_sec=30.0)

    def destroy_node(self):
        self.stop = True
        if self.thread.is_alive():
            self.thread.join(timeout=1.0)
        if self.trigger_thread.is_alive():
            self.trigger_thread.join(timeout=1.0)
        if self.mdns_thread.is_alive():
            self.mdns_thread.join(timeout=1.0)
        try:
            if self.ser is not None:
                self.ser.close()
        except Exception:
            pass
        super().destroy_node()


def main():
    rclpy.init()
    node = WifiCsiReceiver()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
