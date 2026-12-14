#!/usr/bin/env python3
"""Nav2 离线 AMCL 检查（在 termite-nav2 容器里运行）。

假设同一容器内已启动 map_server_test（发布 /map_saved）和 amcl_test
（global frame = map_test，tf_broadcast=true），且两者已 active。
输出关键指标，全部达标返回 0。
"""
import math
import sys
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from geometry_msgs.msg import PoseWithCovarianceStamped, Twist
from nav2_msgs.msg import ParticleCloud
from std_srvs.srv import Empty
from tf2_ros import Buffer, TransformListener


def yaw_of(q):
    return math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))


def angle_diff(a, b):
    return abs(math.atan2(math.sin(a - b), math.cos(a - b)))


class Probe(Node):
    def __init__(self):
        super().__init__("nav2_offline_amcl_probe")
        self.pose = None
        self.pose_count = 0
        self.cloud = None
        self.cloud_count = 0
        self.cmd_vel_count = 0
        pose_qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                              durability=DurabilityPolicy.TRANSIENT_LOCAL)
        cloud_qos = QoSProfile(depth=10, reliability=ReliabilityPolicy.BEST_EFFORT,
                               durability=DurabilityPolicy.VOLATILE)
        self.create_subscription(PoseWithCovarianceStamped, "/amcl_pose", self.on_pose, pose_qos)
        self.create_subscription(ParticleCloud, "/particle_cloud", self.on_cloud, cloud_qos)
        self.create_subscription(Twist, "/cmd_vel", self.on_cmd, 10)
        self.create_subscription(Twist, "/cmd_vel_nav", self.on_cmd, 10)
        self.init_pub = self.create_publisher(PoseWithCovarianceStamped, "/initialpose", 10)
        self.tf_buffer = Buffer()
        self.tf_listener = TransformListener(self.tf_buffer, self)

    def on_pose(self, msg):
        self.pose = msg
        self.pose_count += 1

    def on_cloud(self, msg):
        self.cloud = msg
        self.cloud_count += 1

    def on_cmd(self, msg):
        self.cmd_vel_count += 1


def spin_until(node, predicate, timeout, step=0.05):
    deadline = time.time() + timeout
    while time.time() < deadline:
        rclpy.spin_once(node, timeout_sec=step)
        if predicate():
            return True
    return predicate()


def main():
    rclpy.init()
    node = Probe()
    failures = []

    # 1) 等 AMCL 激活并订阅 /initialpose
    if not spin_until(node, lambda: node.init_pub.get_subscription_count() > 0, 30.0):
        print("FAIL: AMCL did not subscribe /initialpose within 30s")
        node.destroy_node()
        rclpy.shutdown()
        return 1

    # 2) 发带协方差的初始位姿（x/y std=0.1m，yaw std≈0.071rad）
    msg = PoseWithCovarianceStamped()
    msg.header.frame_id = "map_test"
    msg.header.stamp = node.get_clock().now().to_msg()
    msg.pose.pose.orientation.w = 1.0
    msg.pose.covariance[0] = 0.01
    msg.pose.covariance[7] = 0.01
    msg.pose.covariance[35] = 0.005
    for _ in range(2):
        node.init_pub.publish(msg)
        rclpy.spin_once(node, timeout_sec=0.2)
    if not spin_until(node, lambda: node.pose is not None and node.pose.pose.covariance[0] > 1e-4, 5.0):
        print("WARN: no non-zero-covariance /amcl_pose yet; will still request nomotion update")

    # 3) 调 /request_nomotion_update 强制静止更新
    client = node.create_client(Empty, "/request_nomotion_update")
    if not client.wait_for_service(timeout_sec=10.0):
        failures.append("request_nomotion_update service not ready")
    else:
        for _ in range(3):
            fut = client.call_async(Empty.Request())
            spin_until(node, lambda: fut.done(), 3.0)
            if fut.done():
                break
            time.sleep(0.2)
        if not fut.done():
            failures.append("request_nomotion_update call timed out")

    spin_until(node, lambda: node.pose is not None and node.cloud is not None, 8.0)
    # 再 spin 一点，让 TF 与最新回调稳定
    t_end = time.time() + 0.5
    while time.time() < t_end:
        rclpy.spin_once(node, timeout_sec=0.05)

    if node.pose is None:
        print("FAIL: /amcl_pose TIMEOUT")
        node.destroy_node()
        rclpy.shutdown()
        return 1
    if node.cloud is None:
        print("FAIL: /particle_cloud TIMEOUT")
        node.destroy_node()
        rclpy.shutdown()
        return 1

    p = node.pose.pose.pose
    yaw = yaw_of(p.orientation)
    cov_xx = node.pose.pose.covariance[0]
    cov_yy = node.pose.pose.covariance[7]
    cov_aa = node.pose.pose.covariance[35]
    xs = [q.pose.position.x for q in node.cloud.particles]
    ys = [q.pose.position.y for q in node.cloud.particles]
    n = len(xs)
    mx = sum(xs) / n
    my = sum(ys) / n
    sx = (sum((x - mx) ** 2 for x in xs) / n) ** 0.5
    sy = (sum((y - my) ** 2 for y in ys) / n) ** 0.5
    print("AMCL_POSE frame=%s x=%.4f y=%.4f yaw=%.4f cov_xx=%.6f cov_yy=%.6f cov_aa=%.6f" % (
        node.pose.header.frame_id, p.position.x, p.position.y, yaw, cov_xx, cov_yy, cov_aa))
    print("PARTICLE_CLOUD n=%d mean=(%.4f,%.4f) std=(%.4f,%.4f) frame=%s" % (
        n, mx, my, sx, sy, node.cloud.header.frame_id))

    tf_ok = False
    tf_x = tf_y = tf_yaw = float("nan")
    try:
        tf = node.tf_buffer.lookup_transform("map_test", "odom", rclpy.time.Time(),
                                             rclpy.duration.Duration(seconds=1.0))
        tf_x = tf.transform.translation.x
        tf_y = tf.transform.translation.y
        tf_yaw = yaw_of(tf.transform.rotation)
        tf_ok = True
    except Exception as exc:  # noqa: BLE001 - 诊断输出需要原始异常
        failures.append("TF map_test->odom missing: %s" % exc)
    if tf_ok:
        print("TF map_test->odom x=%.4f y=%.4f yaw=%.4f rad (%.3f deg)" % (
            tf_x, tf_y, tf_yaw, math.degrees(tf_yaw)))
        if math.hypot(tf_x - p.position.x, tf_y - p.position.y) > 0.05:
            failures.append("map_test->odom translation does not match amcl_pose")
        if angle_diff(tf_yaw, yaw) > 0.05:
            failures.append("map_test->odom yaw does not match amcl_pose")

    if node.pose.header.frame_id != "map_test":
        failures.append("amcl_pose frame is %r, expected map_test" % node.pose.header.frame_id)
    if node.cloud.header.frame_id != "map_test":
        failures.append("particle_cloud frame is %r, expected map_test" % node.cloud.header.frame_id)
    if not (abs(p.position.x) < 0.15 and abs(p.position.y) < 0.15 and abs(yaw) < 0.10):
        failures.append("pose too far from initial (0,0,0): (%.3f, %.3f, %.3f)" % (
            p.position.x, p.position.y, yaw))
    if n < 100 or sx <= 0.01 or sy <= 0.01:
        failures.append("particle cloud not populated/spread: n=%d std=(%.4f,%.4f)" % (n, sx, sy))
    if node.cmd_vel_count != 0:
        failures.append("cmd_vel messages observed: %d" % node.cmd_vel_count)

    print("CMD_VEL messages=%d" % node.cmd_vel_count)
    if failures:
        for f in failures:
            print("FAIL:", f)
        rc = 1
    else:
        print("PASS: AMCL map_server/pose/particle_cloud/map_test->odom")
        rc = 0
    node.destroy_node()
    rclpy.shutdown()
    return rc


if __name__ == "__main__":
    sys.exit(main())
