#!/usr/bin/env python3
"""回放冒烟订阅端：在 domain 43 与 `ros2 bag play ... --clock` 同时运行。

用法：
    # 终端 A（domain 43）
    ros2 bag play /root/ros2_ws/bags/static_pulse_20261222 \
        --clock --disable-keyboard-controls -r 2
    # 终端 B（domain 43）
    python3 /root/ros2_ws/tools/replay_check.py --duration 6

`/clock` 是 BEST_EFFORT QoS，订阅端需用 ReliabilityPolicy.BEST_EFFORT。
"""
import argparse
import json
import time


def main():
    ap = argparse.ArgumentParser(description='bag 回放冒烟订阅端')
    ap.add_argument('--duration', type=float, default=6.0)
    args = ap.parse_args()

    import rclpy
    from rclpy.node import Node
    from rclpy.qos import QoSProfile, ReliabilityPolicy
    from rosgraph_msgs.msg import Clock
    from sensor_msgs.msg import LaserScan
    from std_msgs.msg import String
    from termite_interfaces.msg import WifiCsi
    from vision_msgs.msg import Detection2DArray

    rclpy.init()
    node = Node('replay_check')
    counts = {'clock': 0, 'detections': 0, 'scan': 0, 'csi': 0, 'fusion_status': 0}

    def _inc(key):
        def _cb(_msg):
            counts[key] += 1
        return _cb

    node.create_subscription(Clock, '/clock', _inc('clock'),
                             QoSProfile(depth=10,
                                        reliability=ReliabilityPolicy.BEST_EFFORT))
    node.create_subscription(Detection2DArray, '/detections', _inc('detections'), 10)
    node.create_subscription(LaserScan, '/scan', _inc('scan'), 10)
    node.create_subscription(WifiCsi, '/wifi/csi', _inc('csi'), 10)
    node.create_subscription(String, '/fusion/status', _inc('fusion_status'), 10)
    t0 = time.monotonic()
    while time.monotonic() - t0 < args.duration and rclpy.ok():
        rclpy.spin_once(node, timeout_sec=0.05)
    print(json.dumps(counts))
    node.destroy_node()
    rclpy.shutdown()


if __name__ == '__main__':
    main()
