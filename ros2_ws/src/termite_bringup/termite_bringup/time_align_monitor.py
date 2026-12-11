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
from termite_bringup.time_align_core import AlignWindow, message_stamp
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

        self.window = AlignWindow(window_start=time.time())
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
        return message_stamp(msg.header.stamp.sec, msg.header.stamp.nanosec)

    def _on_scan(self, _msg):
        self.window.on_scan()

    def _on_vision(self, _msg):
        self.window.on_vision()

    def _on_radar(self, _msg):
        self.window.on_radar()

    def _on_synced(self, scan, vis, rad):
        self.window.on_synced(
            self._stamp(scan),
            self._stamp(vis),
            self._stamp(rad),
        )

    def _report(self):
        now = time.time()
        payload = self.window.report(now)
        warn_no_match = self.window.should_warn()

        msg = String()
        msg.data = json.dumps(payload)
        self.pub.publish(msg)
        self.get_logger().info(json.dumps(payload))
        if warn_no_match:
            self.get_logger().warn(
                '本窗口三路未配对：检查 slop 是否覆盖雷达窗口延迟（当前 %.1fs）'
                % float(self.get_parameter('slop').value))

        self.window.reset(now)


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
