#!/usr/bin/env python3
"""离线冒烟用假底盘 TF：odom->base_footprint 与静态传感器外参。

在 termite-nav2:humble 容器里运行，只用于不接真车的 Nav2 launch 冒烟。
`--map-odom` 额外发一个静态 map->odom（无 scan、无 AMCL 定位时用）；
bag 回放场景不要加 --map-odom，让 AMCL 自己广播 map->odom。
"""
import sys

import rclpy
from geometry_msgs.msg import TransformStamped
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
from tf2_msgs.msg import TFMessage


class FakeBaseTf(Node):
    def __init__(self, with_map_odom=False):
        super().__init__('fake_base_tf')
        qos = QoSProfile(depth=10, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.pub = self.create_publisher(TFMessage, '/tf_static', qos)
        pairs = [
            ('odom', 'base_footprint'),
            ('base_footprint', 'base_link'),
            ('base_link', 'imu_link'),
            ('base_link', 'laser'),
        ]
        if with_map_odom:
            pairs.append(('map', 'odom'))
        self.msg = TFMessage()
        for parent, child in pairs:
            t = TransformStamped()
            t.header.frame_id = parent
            t.child_frame_id = child
            t.transform.rotation.w = 1.0
            self.msg.transforms.append(t)
        self.create_timer(1.0, self.publish)
        self.publish()

    def publish(self):
        stamp = self.get_clock().now().to_msg()
        stamp.sec = 0
        stamp.nanosec = 0
        for t in self.msg.transforms:
            t.header.stamp = stamp
        self.pub.publish(self.msg)


def main():
    with_map_odom = '--map-odom' in sys.argv
    rclpy.init()
    node = FakeBaseTf(with_map_odom)
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        try:
            rclpy.shutdown()
        except Exception:
            pass


if __name__ == '__main__':
    main()
