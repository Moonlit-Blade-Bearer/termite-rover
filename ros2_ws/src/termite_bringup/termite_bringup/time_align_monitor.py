#!/usr/bin/env python3
"""T10.3 时间对齐监控。

订阅 /scan、/detections、/termite/detection，用 ApproximateTimeSynchronizer
按时间戳配对，统计：
  - 每个输入的消息数
  - 配对成功数 / 对齐率
  - 三路时间差的 P50 / P95（秒）
  - 视觉的 offset jitter、雷达的 publish latency 由各自节点日志给出

每 10 秒在 /time_align/status 发布一条 JSON（std_msgs/String）。
"""
import json
import time

import message_filters
import rclpy
from rclpy.node import Node
from sensor_msgs.msg import LaserScan
from std_msgs.msg import String
from termite_interfaces.msg import TermiteDetection
from vision_msgs.msg import Detection2DArray


class TimeAlignMonitor(Node):
    def __init__(self):
        super().__init__('time_align_monitor')
        # 雷达的 header.stamp 是窗口最后一帧的采集时刻，发布时已经晚了约 1.3–1.4s；
        # slop 必须覆盖这个延迟，否则三路永远配不上（matched 恒为 0）。
        self.declare_parameter('slop', 3.0)
        self.declare_parameter('report_period', 10.0)

        slop = float(self.get_parameter('slop').value)
        period = float(self.get_parameter('report_period').value)

        self.counts = {'scan': 0, 'vision': 0, 'radar': 0}
        self.matched = 0
        self.spreads = []
        self.pairs = {'scan_vision': [], 'scan_radar': [], 'vision_radar': []}
        self.window_start = time.time()
        self.pub = self.create_publisher(String, '/time_align/status', 10)

        self.create_subscription(LaserScan, '/scan', self._on_scan, 10)
        self.create_subscription(Detection2DArray, '/detections', self._on_vision, 10)
        self.create_subscription(TermiteDetection, '/termite/detection', self._on_radar, 10)

        self.f_scan = message_filters.Subscriber(self, LaserScan, '/scan')
        self.f_vis = message_filters.Subscriber(self, Detection2DArray, '/detections')
        self.f_rad = message_filters.Subscriber(self, TermiteDetection, '/termite/detection')
        self.sync = message_filters.ApproximateTimeSynchronizer(
            [self.f_scan, self.f_vis, self.f_rad], queue_size=30, slop=slop)
        self.sync.registerCallback(self._on_synced)

        self.create_timer(period, self._report)
        self.get_logger().info('time_align_monitor: slop=%.3fs period=%.0fs' % (slop, period))

    @staticmethod
    def _stamp(msg):
        return msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9

    @staticmethod
    def _pct(vals, q):
        if not vals:
            return None
        s = sorted(vals)
        return round(s[int(q * (len(s) - 1))] * 1000, 1)

    def _on_scan(self, _msg):
        self.counts['scan'] += 1

    def _on_vision(self, _msg):
        self.counts['vision'] += 1

    def _on_radar(self, _msg):
        self.counts['radar'] += 1

    def _on_synced(self, scan, vis, rad):
        ts_scan = self._stamp(scan)
        ts_vis = self._stamp(vis)
        ts_rad = self._stamp(rad)
        ts = [ts_scan, ts_vis, ts_rad]
        self.spreads.append(max(ts) - min(ts))
        self.pairs['scan_vision'].append(abs(ts_scan - ts_vis))
        self.pairs['scan_radar'].append(abs(ts_scan - ts_rad))
        self.pairs['vision_radar'].append(abs(ts_vis - ts_rad))
        self.matched += 1

    def _report(self):
        el = max(time.time() - self.window_start, 1e-6)
        n = len(self.spreads)
        if n:
            s = sorted(self.spreads)
            p50 = s[int(0.50 * (n - 1))]
            p95 = s[int(0.95 * (n - 1))]
        else:
            p50 = p95 = None
        base = max(min(self.counts.values()), 1)
        payload = {
            'window_s': round(el, 1),
            'rates_hz': {k: round(v / el, 2) for k, v in self.counts.items()},
            'matched': self.matched,
            'align_rate': round(self.matched / base, 3),
            'spread_p50_ms': None if p50 is None else round(p50 * 1000, 1),
            'spread_p95_ms': None if p95 is None else round(p95 * 1000, 1),
            'pair_p50_ms': {k: self._pct(v, 0.50) for k, v in self.pairs.items()},
            'pair_p95_ms': {k: self._pct(v, 0.95) for k, v in self.pairs.items()},
        }
        msg = String()
        msg.data = json.dumps(payload)
        self.pub.publish(msg)
        self.get_logger().info(json.dumps(payload))
        if self.matched == 0 and self.counts['radar'] > 0:
            self.get_logger().warn(
                '本窗口三路未配对：检查 slop 是否覆盖雷达窗口延迟（当前 %.1fs）'
                % float(self.get_parameter('slop').value))

        self.counts = {'scan': 0, 'vision': 0, 'radar': 0}
        self.matched = 0
        self.spreads = []
        self.pairs = {'scan_vision': [], 'scan_radar': [], 'vision_radar': []}
        self.window_start = time.time()


def main():
    rclpy.init()
    node = TimeAlignMonitor()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
