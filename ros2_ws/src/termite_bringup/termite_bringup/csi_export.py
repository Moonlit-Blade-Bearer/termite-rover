#!/usr/bin/env python3
"""回放 rosbag 并把 /wifi/csi 导出为 CSV。

在独立 ROS_DOMAIN_ID（如 43）里运行，避免和正在运行的主栈互相干扰：
  export ROS_DOMAIN_ID=43
  ros2 run termite_bringup csi_export /root/ros2_ws/bags/map_xxx --out /root/ros2_ws/csi_export.csv
"""
import argparse
import csv
import subprocess
import time

import rclpy
from rclpy.node import Node
from termite_interfaces.msg import WifiCsi

from termite_bringup.csi_export_core import HEADER, build_row


class CsiRecorder(Node):
    def __init__(self):
        super().__init__('csi_export')
        self.rows = []
        self.create_subscription(WifiCsi, '/wifi/csi', self._on_csi, 2000)

    def _on_csi(self, msg):
        now_ns = int(time.time() * 1e9)
        stamp_ns = msg.header.stamp.sec * 10 ** 9 + msg.header.stamp.nanosec
        row = build_row(
            now_ns, stamp_ns,
            msg.device_seq, msg.device_ts, msg.src_mac,
            msg.channel, msg.rssi, msg.rate, msg.sig_mode, msg.mcs,
            msg.noise_floor, msg.agc_gain, msg.ant, list(msg.csi))
        self.rows.append(row)


def main():
    ap = argparse.ArgumentParser(description='回放 bag 导出 /wifi/csi 到 CSV')
    ap.add_argument('bag', help='rosbag 目录（容器内路径）')
    ap.add_argument('-o', '--out', default='/root/ros2_ws/csi_export.csv')
    ap.add_argument('--rate', type=float, default=1.0, help='回放倍速（CSI 约 50Hz，倍速过高会丢消息）')
    args = ap.parse_args()

    rclpy.init()
    node = CsiRecorder()
    proc = subprocess.Popen(
        ['ros2', 'bag', 'play', args.bag, '--rate', str(args.rate)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)

    try:
        while proc.poll() is None:
            rclpy.spin_once(node, timeout_sec=0.05)
        # 回放结束后再排空 1s 的迟到消息
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            rclpy.spin_once(node, timeout_sec=0.05)
    finally:
        out, _ = proc.communicate()

    with open(args.out, 'w', newline='') as fh:
        writer = csv.DictWriter(fh, fieldnames=HEADER)
        writer.writeheader()
        writer.writerows(node.rows)

    node.get_logger().info('csi_export: %d 行 -> %s（bag 回放输出尾段：%s）' % (
        len(node.rows), args.out, (out or '').strip().splitlines()[-1:]
        if out else '无'))
    node.destroy_node()
    rclpy.shutdown()


if __name__ == '__main__':
    main()
