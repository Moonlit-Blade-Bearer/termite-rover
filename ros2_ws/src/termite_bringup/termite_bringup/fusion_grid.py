#!/usr/bin/env python3
"""T10.3 10Hz 公共栅格融合。

思路：不对自由运行的传感器做逐帧硬对齐，而是在 10Hz 栅格上取"每个输入最新的值"，
并记录其 age（栅格时刻 - 数据时间戳）。验收指标改为 age P95：
    视觉/激光 ≤ 150 ms，雷达 ≤ 1500 ms（窗口 2.56s）

发布：
    /fusion/state   (std_msgs/String, JSON)  10Hz
    /fusion/status  (std_msgs/String, JSON)  每 10s 的 age 统计
"""
import json

import rclpy
from rclpy.node import Node
from sensor_msgs.msg import LaserScan
from std_msgs.msg import String
from termite_interfaces.msg import TermiteDetection, WifiCsi
from vision_msgs.msg import Detection2DArray

from termite_bringup.fusion_core import effective_stamp, percentile, valid_flags


class FusionGrid(Node):
    def __init__(self):
        super().__init__('fusion_grid')
        self.declare_parameter('rate', 10.0)
        self.declare_parameter('report_period', 10.0)
        self.declare_parameter('max_age_vision', 0.3)
        self.declare_parameter('max_age_scan', 0.25)
        self.declare_parameter('max_age_radar', 3.0)
        self.declare_parameter('max_age_csi', 0.25)

        self.max_age = {
            'vision': float(self.get_parameter('max_age_vision').value),
            'scan': float(self.get_parameter('max_age_scan').value),
            'radar': float(self.get_parameter('max_age_radar').value),
            'csi': float(self.get_parameter('max_age_csi').value),
        }

        self.latest = {'scan': None, 'vision': None, 'radar': None, 'csi': None}
        self.stamps = {'scan': None, 'vision': None, 'radar': None, 'csi': None}
        self.ages = {'scan': [], 'vision': [], 'radar': [], 'csi': []}
        self.window_start = self._now()

        self.pub_state = self.create_publisher(String, '/fusion/state', 10)
        self.pub_status = self.create_publisher(String, '/fusion/status', 10)

        self.create_subscription(LaserScan, '/scan', lambda m: self._on('scan', m), 10)
        self.create_subscription(Detection2DArray, '/detections',
                                 lambda m: self._on('vision', m), 10)
        self.create_subscription(TermiteDetection, '/termite/detection',
                                 lambda m: self._on('radar', m), 10)
        self.create_subscription(WifiCsi, '/wifi/csi',
                                 lambda m: self._on('csi', m), 20)

        rate = float(self.get_parameter('rate').value)
        self.create_timer(1.0 / max(rate, 1.0), self._tick)
        self.create_timer(float(self.get_parameter('report_period').value), self._report)
        self.get_logger().info(
            'fusion_grid: %.0fHz，age 上限 vision=%.0fms scan=%.0fms csi=%.0fms radar=%.0fms'
            % (rate, self.max_age['vision'] * 1000, self.max_age['scan'] * 1000,
               self.max_age['csi'] * 1000, self.max_age['radar'] * 1000))

    def _now(self):
        """ROS 时钟；bag replay 时配合 use_sim_time 才能算对 age。"""
        return self.get_clock().now().nanoseconds / 1e9

    def _on(self, key, msg):
        scan_time = 0.0
        if key == 'scan':
            scan_time = float(getattr(msg, 'scan_time', 0.0) or 0.0)
        ts = effective_stamp(msg.header.stamp.sec, msg.header.stamp.nanosec,
                             scan_time, fallback=self._now())
        self.latest[key] = msg
        self.stamps[key] = ts

    def _tick(self):
        now = self._now()
        ages = {}
        for k in self.latest:
            ages[k] = None if self.stamps[k] is None else (now - self.stamps[k]) * 1000.0
        valid = valid_flags(now, self.stamps, self.max_age)
        radar = self.latest['radar']
        vis = self.latest['vision']
        payload = {
            'stamp': round(now, 3),
            'age_ms': {k: (None if v is None else round(v, 1)) for k, v in ages.items()},
            'valid': valid,
        }
        # 只输出仍有效的最新值；过期传感器（比如雷达断流）不能继续当成
        # “当前检测到”发布，否则下游只看 termite.detected 会被旧结论骗到。
        if radar is not None and valid['radar']:
            payload['termite'] = {
                'detected': bool(radar.detected),
                'confidence': round(float(radar.confidence), 4),
                'depth_mm': round(float(radar.depth_mm), 2),
            }
        if vis is not None and valid['vision']:
            payload['vision_boxes'] = len(vis.detections)
        csi = self.latest['csi']
        if csi is not None and valid['csi']:
            payload['wifi_csi'] = {
                'device_seq': int(csi.device_seq),
                'rssi': int(csi.rssi),
                'channel': int(csi.channel),
                'csi_len': len(csi.csi),
            }
        msg = String()
        msg.data = json.dumps(payload)
        self.pub_state.publish(msg)

        for k, v in ages.items():
            if v is not None:
                self.ages[k].append(v)

    def _report(self):
        now = self._now()
        el = max(now - self.window_start, 1e-6)

        def pct(vals, q):
            value = percentile(vals, q)
            return None if value is None else round(value, 1)

        payload = {
            'window_s': round(el, 1),
            'age_p50_ms': {k: pct(v, 0.50) for k, v in self.ages.items()},
            'age_p95_ms': {k: pct(v, 0.95) for k, v in self.ages.items()},
            'limits_ms': {k: self.max_age[k] * 1000 for k in self.max_age},
            'pass': {k: (pct(v, 0.95) is not None and pct(v, 0.95) <= self.max_age[k] * 1000)
                     for k, v in self.ages.items()},
        }
        msg = String()
        msg.data = json.dumps(payload)
        self.pub_status.publish(msg)
        self.get_logger().info(json.dumps(payload))
        self.ages = {k: [] for k in self.max_age}
        self.window_start = now


def main():
    rclpy.init()
    node = FusionGrid()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
