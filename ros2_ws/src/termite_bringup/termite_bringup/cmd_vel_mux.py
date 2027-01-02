#!/usr/bin/env python3
"""ROS 侧 /cmd_vel 仲裁节点（基础栈常驻，唯一写 /cmd_vel 的节点）。

话题：
  /cmd_vel_manual         手动输入（joy_teleop 缺省发这里）
  /cmd_vel_nav_smoothed   自动输入（Nav2 velocity_smoother 输出）
  /cmd_vel                最终输出到底盘 odom_publisher

注意：直接插 RRC-M4 的 B2 手柄不经过 ROS，由固件层先仲裁；
此节点负责 ROS 内部手动/自动来源切换与超时/限幅，由 robot.launch.py
常驻拉起（respawn）。Nav2 launch 不再重复启动，避免两个节点同写 /cmd_vel。
"""
import threading
import time

import rclpy
from geometry_msgs.msg import Twist
from rclpy.node import Node

from termite_bringup.cmd_vel_core import (
    DEFAULT_MAX_ANGULAR,
    DEFAULT_MAX_LINEAR,
    DEFAULT_MANUAL_HOLD,
    DEFAULT_MANUAL_TIMEOUT,
    DEFAULT_AUTO_TIMEOUT,
    CmdVelArbiter,
)


class CmdVelMux(Node):
    def __init__(self):
        super().__init__('cmd_vel_mux')
        self.declare_parameter('manual_topic', '/cmd_vel_manual')
        self.declare_parameter('auto_topic', '/cmd_vel_nav_smoothed')
        self.declare_parameter('output_topic', '/cmd_vel')
        self.declare_parameter('publish_rate', 20.0)
        self.declare_parameter('max_linear', DEFAULT_MAX_LINEAR)
        self.declare_parameter('max_angular', DEFAULT_MAX_ANGULAR)
        self.declare_parameter('manual_hold', DEFAULT_MANUAL_HOLD)
        self.declare_parameter('manual_timeout', DEFAULT_MANUAL_TIMEOUT)
        self.declare_parameter('auto_timeout', DEFAULT_AUTO_TIMEOUT)

        p = self.get_parameter
        self._lock = threading.Lock()
        self._arb = CmdVelArbiter(
            max_linear=float(p('max_linear').value),
            max_angular=float(p('max_angular').value),
            manual_hold=float(p('manual_hold').value),
            manual_timeout=float(p('manual_timeout').value),
            auto_timeout=float(p('auto_timeout').value),
        )
        self._last_source = None
        self.pub = self.create_publisher(Twist, p('output_topic').value, 10)
        self.create_subscription(Twist, p('manual_topic').value, self._on_manual, 10)
        self.create_subscription(Twist, p('auto_topic').value, self._on_auto, 10)
        rate = max(1.0, float(p('publish_rate').value))
        self.create_timer(1.0 / rate, self._tick)
        self.get_logger().info(
            'cmd_vel_mux: manual=%s auto=%s -> %s (limit %.2f m/s, %.2f rad/s)'
            % (p('manual_topic').value, p('auto_topic').value,
               p('output_topic').value, float(p('max_linear').value),
               float(p('max_angular').value)))

    def _on_manual(self, msg):
        now = time.monotonic()
        with self._lock:
            self._arb.update_manual(msg.linear.x, msg.angular.z, now)

    def _on_auto(self, msg):
        now = time.monotonic()
        with self._lock:
            self._arb.update_auto(msg.linear.x, msg.angular.z, now)

    def _tick(self):
        now = time.monotonic()
        with self._lock:
            out = self._arb.compute(now)
        if out.source != self._last_source:
            self.get_logger().info(
                'cmd_vel source %s -> %s (v=%.3f w=%.3f)'
                % (self._last_source, out.source, out.linear_x, out.angular_z))
            self._last_source = out.source
        msg = Twist()
        msg.linear.x = out.linear_x
        msg.angular.z = out.angular_z
        self.pub.publish(msg)


def main():
    rclpy.init()
    node = CmdVelMux()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
