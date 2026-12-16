#!/usr/bin/env python3
"""RRC-M4 遥测自愈守护（在 termite_ros2 容器内由 entrypoint 后台启动）。

背景：2026-12-16 断电重启后出现过 `/dev/rrc -> ttyACM1` 在、`/odom_raw` 正常，
但 `/ros_robot_controller/imu_raw` 与 `/ros_robot_controller/battery` 一直无数据；
手动让 `ros_robot_controller` 节点重生（launch respawn=2s）重新打开串口即恢复。
本守护实时订阅这两个话题：开机宽限期后若连续无数据且 `/dev/rrc` 存在，
就按节奏重拉 `ros_robot_controller` 节点（默认最多 3 次，数据恢复后计数清零）。
"""

import argparse
import os
import subprocess
import sys
import time

import rclpy
from rclpy.node import Node
from sensor_msgs.msg import Imu
from std_msgs.msg import UInt16

DEFAULT_PATTERN = 'ros_robot_controller/ros_robot_controller --ros-args'


def log(msg):
    print('[rrc_guard] %s' % msg, flush=True)


class Guard(Node):
    def __init__(self):
        super().__init__('rrc_guard')
        self.last_any = None
        self.imu_count = 0
        self.bat_count = 0
        # 与 mapping_preflight 相同的默认 QoS（publisher 为 RELIABLE/VOLATILE depth=1）
        self.sub_imu = self.create_subscription(
            Imu, '/ros_robot_controller/imu_raw', self._on_imu, 10)
        self.sub_bat = self.create_subscription(
            UInt16, '/ros_robot_controller/battery', self._on_bat, 10)

    def _on_imu(self, _msg):
        self.last_any = time.monotonic()
        self.imu_count += 1

    def _on_bat(self, _msg):
        self.last_any = time.monotonic()
        self.bat_count += 1


def main():
    p = argparse.ArgumentParser(description='RRC 遥测自愈守护')
    p.add_argument('--grace', type=float, default=35.0,
                   help='启动后等待节点稳定的秒数（默认 35）')
    p.add_argument('--stale', type=float, default=20.0,
                   help='IMU+battery 连续无数据多少秒判定静默（默认 20）')
    p.add_argument('--cooldown', type=float, default=45.0,
                   help='两次重拉之间至少间隔秒数（默认 45）')
    p.add_argument('--max-attempts', type=int, default=3,
                   help='最多连续重拉次数（默认 3）')
    p.add_argument('--duration', type=float, default=0.0,
                   help='运行多少秒后退出（0=常驻，测试用）')
    p.add_argument('--rrc-device', default='/dev/rrc')
    p.add_argument('--pattern', default=DEFAULT_PATTERN)
    p.add_argument('--dry-run', action='store_true',
                   help='只打印将要重拉，不实际 pkill（测试用）')
    args = p.parse_args()

    rclpy.init()
    node = Guard()
    start = time.monotonic()
    last_attempt = -1e9
    attempts = 0
    gave_up = False
    logged_data = False
    log('started grace=%.0fs stale=%.0fs cooldown=%.0fs max_attempts=%d dry_run=%s'
        % (args.grace, args.stale, args.cooldown, args.max_attempts, args.dry_run))
    try:
        while rclpy.ok():
            rclpy.spin_once(node, timeout_sec=0.2)
            now = time.monotonic()
            elapsed = now - start
            if args.duration > 0.0 and elapsed >= args.duration:
                break
            if node.last_any is not None and not logged_data:
                log('data OK: imu=%d battery=%d' % (node.imu_count, node.bat_count))
                logged_data = True
            if elapsed < args.grace:
                continue

            last_ref = node.last_any if node.last_any is not None else start
            age = now - last_ref
            silent = age > args.stale

            if not silent:
                if attempts:
                    log('telemetry recovered after %d attempt(s)' % attempts)
                    attempts = 0
                    gave_up = False
                continue

            if not os.path.exists(args.rrc_device):
                continue

            if attempts >= args.max_attempts:
                if not gave_up:
                    log('still silent after %d attempt(s); stop auto-respawn, '
                        'check RRC power/cable (device=%s)' % (attempts, args.rrc_device))
                    gave_up = True
                continue

            if now - last_attempt < args.cooldown:
                continue

            attempts += 1
            last_attempt = now
            msg = ('IMU+battery %.1fs no data (device=%s), respawn '
                   'ros_robot_controller attempt %d/%d'
                   % (age, args.rrc_device, attempts, args.max_attempts))
            if args.dry_run:
                log('DRY_RUN: would ' + msg)
                continue
            log(msg)
            try:
                rc = subprocess.call(['pkill', '-TERM', '-f', args.pattern])
                log('pkill rc=%d (launch will respawn in ~2s)' % rc)
            except Exception as exc:  # noqa: BLE001
                log('pkill failed: %s' % exc)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        try:
            rclpy.shutdown()
        except Exception:
            pass


if __name__ == '__main__':
    sys.exit(main())
