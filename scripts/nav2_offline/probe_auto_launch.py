#!/usr/bin/env python3
"""检查 nav2_auto.launch.py 启动后的关键节点/话题状态（容器内运行）。"""
import argparse
import json
import sys
import time

import rclpy
from geometry_msgs.msg import PoseWithCovarianceStamped, Twist
from nav_msgs.msg import OccupancyGrid
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from rosgraph_msgs.msg import Clock

REQUIRED_NODES = {
    'map_server',
    'amcl',
    'planner_server',
    'controller_server',
    'bt_navigator',
    'velocity_smoother',
    'cmd_vel_mux',
}


class Probe(Node):
    def __init__(self):
        super().__init__('auto_launch_probe')
        self.map = None
        self.pose = None
        self.cmd_n = 0
        self.cmd_all_zero = True
        self.cmd_last = None
        self.clock_n = 0
        tl = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                        durability=DurabilityPolicy.TRANSIENT_LOCAL)
        be = QoSProfile(depth=10, reliability=ReliabilityPolicy.BEST_EFFORT,
                        durability=DurabilityPolicy.VOLATILE)
        self.create_subscription(OccupancyGrid, '/map', self.on_map, tl)
        self.create_subscription(PoseWithCovarianceStamped, '/amcl_pose', self.on_pose, tl)
        self.create_subscription(Twist, '/cmd_vel', self.on_cmd, 10)
        self.create_subscription(Clock, '/clock', self.on_clock, be)

    def on_map(self, m):
        self.map = m

    def on_pose(self, m):
        self.pose = m

    def on_cmd(self, m):
        self.cmd_n += 1
        self.cmd_last = [round(m.linear.x, 4), round(m.angular.z, 4)]
        if abs(m.linear.x) > 1e-6 or abs(m.angular.z) > 1e-6:
            self.cmd_all_zero = False

    def on_clock(self, m):
        self.clock_n += 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--duration', type=float, default=8.0)
    parser.add_argument('--expect-pose', action='store_true')
    parser.add_argument('--expect-clock', action='store_true')
    parser.add_argument('--expect-mux-zero', action='store_true')
    parser.add_argument('--min-cmd-msgs', type=int, default=10)
    args = parser.parse_args()

    rclpy.init()
    node = Probe()
    deadline = time.time() + args.duration
    while time.time() < deadline:
        rclpy.spin_once(node, timeout_sec=0.05)

    node_names = set(node.get_node_names())
    missing_nodes = sorted(REQUIRED_NODES - node_names)
    failures = []
    if missing_nodes:
        failures.append('missing nodes: %s' % ', '.join(missing_nodes))

    map_info = None
    if node.map is None:
        failures.append('/map not received')
    else:
        map_info = {
            'frame': node.map.header.frame_id,
            'width': node.map.info.width,
            'height': node.map.info.height,
            'resolution': round(node.map.info.resolution, 3),
        }
        if map_info != {'frame': 'map', 'width': 67, 'height': 79, 'resolution': 0.05}:
            failures.append('unexpected map: %s' % map_info)

    if args.expect_pose:
        if node.pose is None:
            failures.append('/amcl_pose not received')
        else:
            p = node.pose.pose.pose.position
            if node.pose.header.frame_id != 'map':
                failures.append('amcl_pose frame=%r' % node.pose.header.frame_id)
            if abs(p.x) > 0.2 or abs(p.y) > 0.2:
                failures.append('amcl_pose too far from origin: (%.3f, %.3f)' % (p.x, p.y))

    if args.expect_clock and node.clock_n == 0:
        failures.append('/clock not received')

    if args.expect_mux_zero:
        if node.cmd_n < args.min_cmd_msgs:
            failures.append('/cmd_vel too few msgs: %d' % node.cmd_n)
        if not node.cmd_all_zero:
            failures.append('/cmd_vel was not all zero: last=%s' % node.cmd_last)

    result = {
        'nodes_ok': not missing_nodes,
        'map': map_info,
        'amcl_pose': None if node.pose is None else {
            'frame': node.pose.header.frame_id,
            'x': round(node.pose.pose.pose.position.x, 3),
            'y': round(node.pose.pose.pose.position.y, 3),
        },
        'cmd_vel_msgs': node.cmd_n,
        'cmd_vel_all_zero': node.cmd_all_zero,
        'cmd_vel_last': node.cmd_last,
        'clock_msgs': node.clock_n,
    }
    print('AUTO_LAUNCH_PROBE=' + json.dumps(result, sort_keys=True), flush=True)
    if failures:
        for f in failures:
            print('FAIL:', f)
        rc = 1
    else:
        print('PASS: auto launch probe')
        rc = 0
    node.destroy_node()
    rclpy.shutdown()
    return rc


if __name__ == '__main__':
    sys.exit(main())
