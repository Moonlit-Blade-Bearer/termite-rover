#!/usr/bin/env python3
"""Nav2 planner-only 干跑检查（在 termite-nav2 容器里运行）。

只调用 /compute_path_to_pose，不启动 controller，不发布 /cmd_vel。
用法：python3 check_planner.py [--min-radius 0.45] x,y,yaw [x,y,yaw ...]
"""
import argparse
import math
import sys
import time

import rclpy
from rclpy.action import ActionClient
from rclpy.node import Node
from nav2_msgs.action import ComputePathToPose
from geometry_msgs.msg import Twist


def yaw_of(q):
    return math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))


def path_metrics(path):
    pts = [(p.pose.position.x, p.pose.position.y) for p in path.poses]
    yaws = [yaw_of(p.pose.orientation) for p in path.poses]
    length = 0.0
    min_radius = float("inf")
    min_r_at = -1
    max_travel_angle_deg = 0.0
    max_dyaw_deg = 0.0
    for i in range(1, len(pts)):
        dx = pts[i][0] - pts[i - 1][0]
        dy = pts[i][1] - pts[i - 1][1]
        ds = math.hypot(dx, dy)
        length += ds
        if ds > 1e-4:
            dir_seg = math.atan2(dy, dx)
            diff = abs(math.atan2(math.sin(dir_seg - yaws[i - 1]), math.cos(dir_seg - yaws[i - 1])))
            max_travel_angle_deg = max(max_travel_angle_deg, math.degrees(diff))
        dyaw = abs(math.atan2(math.sin(yaws[i] - yaws[i - 1]), math.cos(yaws[i] - yaws[i - 1])))
        max_dyaw_deg = max(max_dyaw_deg, math.degrees(dyaw))
    for i in range(1, len(pts) - 1):
        ax, ay = pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]
        bx, by = pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]
        la, lb = math.hypot(ax, ay), math.hypot(bx, by)
        if la < 1e-4 or lb < 1e-4:
            continue
        dir_a = math.atan2(ay, ax)
        dir_b = math.atan2(by, bx)
        dev = abs(math.atan2(math.sin(dir_b - dir_a), math.cos(dir_b - dir_a)))
        if dev > 1e-4:
            # 三相邻点弦方向变化 = 圆心角的一半；R = 平均弦长 / 弦方向变化
            r = ((la + lb) / 2.0) / dev
            if r < min_radius:
                min_radius = r
                min_r_at = i
    final_yaw = 0.0
    if len(pts) >= 2:
        dx = pts[-1][0] - pts[-2][0]
        dy = pts[-1][1] - pts[-2][1]
        if math.hypot(dx, dy) > 1e-4:
            final_yaw = math.degrees(abs(math.atan2(
                math.sin(yaws[-1] - math.atan2(dy, dx)),
                math.cos(yaws[-1] - math.atan2(dy, dx)))))
    return {
        "n": len(pts),
        "length": length,
        "min_radius": min_radius,
        "min_r_at": min_r_at,
        "max_travel_angle_deg": max_travel_angle_deg,
        "max_dyaw_deg": max_dyaw_deg,
        "final_yaw_err_deg": final_yaw,
        "yaw_change_deg": math.degrees(yaws[-1] - yaws[0]) if yaws else 0.0,
        "start": pts[0] if pts else None,
        "end": pts[-1] if pts else None,
    }


class Probe(Node):
    def __init__(self):
        super().__init__("nav2_offline_planner_probe")
        self.cmd_vel_count = 0
        self.client = ActionClient(self, ComputePathToPose, "/compute_path_to_pose")
        self.create_subscription(Twist, "/cmd_vel", self.on_cmd, 10)
        self.create_subscription(Twist, "/cmd_vel_nav", self.on_cmd, 10)

    def on_cmd(self, msg):
        self.cmd_vel_count += 1


def send_goal(node, x, y, yaw, timeout):
    goal = ComputePathToPose.Goal()
    goal.start.header.frame_id = "map"
    goal.start.header.stamp = node.get_clock().now().to_msg()
    goal.start.pose.orientation.w = 1.0
    goal.goal.header.frame_id = "map"
    goal.goal.header.stamp = node.get_clock().now().to_msg()
    goal.goal.pose.position.x = x
    goal.goal.pose.position.y = y
    goal.goal.pose.orientation.z = math.sin(yaw / 2.0)
    goal.goal.pose.orientation.w = math.cos(yaw / 2.0)
    goal.planner_id = "GridBased"
    goal.use_start = True
    t0 = time.time()
    fut = node.client.send_goal_async(goal)
    deadline = time.time() + timeout
    while not fut.done() and time.time() < deadline:
        rclpy.spin_once(node, timeout_sec=0.05)
    if not fut.done():
        return None, None, "send_goal timeout", time.time() - t0
    handle = fut.result()
    if handle is None or not handle.accepted:
        return None, None, "goal rejected", time.time() - t0
    rfut = handle.get_result_async()
    while not rfut.done() and time.time() < deadline:
        rclpy.spin_once(node, timeout_sec=0.05)
    if not rfut.done():
        return None, None, "result timeout", time.time() - t0
    wrapped = rfut.result()
    return wrapped.result, wrapped.status, None, time.time() - t0


def spin_until(node, predicate, timeout):
    deadline = time.time() + timeout
    while time.time() < deadline:
        rclpy.spin_once(node, timeout_sec=0.05)
        if predicate():
            return True
    return predicate()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--min-radius", type=float, default=0.45)
    parser.add_argument("--goal-timeout", type=float, default=15.0)
    parser.add_argument("--wait-active", type=float, default=0.0,
                        help="action server 出现后再等若干秒，给 lifecycle activate 留时间")
    parser.add_argument("goals", nargs="*", default=["0.4,0.4,-0.5236", "0.5,0.0,0.0"])
    args = parser.parse_args()
    targets = []
    for arg in args.goals:
        parts = arg.split(",")
        targets.append((float(parts[0]), float(parts[1]),
                        float(parts[2]) if len(parts) > 2 else 0.0))

    rclpy.init()
    node = Probe()
    if not spin_until(node, lambda: node.client.server_is_ready(), 45.0):
        print("FAIL: /compute_path_to_pose action server not ready in 45s")
        node.destroy_node()
        rclpy.shutdown()
        return 1

    if args.wait_active > 0.0:
        spin_until(node, lambda: False, args.wait_active)

    failures = []
    for x, y, yaw in targets:
        result, status, err, dt = send_goal(node, x, y, yaw, args.goal_timeout)
        # lifecycle manager 可能刚 configure 完、还没 activate，短暂重试被拒绝的目标
        retry_deadline = time.time() + 10.0
        while err == "goal rejected" and time.time() < retry_deadline:
            spin_until(node, lambda: False, 0.5)
            result, status, err, dt = send_goal(node, x, y, yaw, args.goal_timeout)
        if err or result is None or not result.path.poses:
            msg = err or ("no path (action_status=%s)" % status)
            print("GOAL (%.2f,%.2f,%.2f): FAIL %s (%.2fs)" % (x, y, yaw, msg, dt))
            failures.append("goal (%.2f,%.2f,%.2f): %s" % (x, y, yaw, msg))
            continue
        path = result.path
        m = path_metrics(path)
        end = m["end"]
        goal_err = math.hypot(end[0] - x, end[1] - y)
        plan_ms = result.planning_time.sec * 1000.0 + result.planning_time.nanosec / 1e6
        print("GOAL (%.2f,%.2f,%.2f): OK status=%s frame=%s n=%d len=%.3f min_R=%s@%d "
              "max_travel_deg=%.2f max_dyaw=%.2f final_yaw_err=%.2f goal_err=%.3f plan_ms=%.1f" % (
                  x, y, yaw, status, path.header.frame_id, m["n"], m["length"],
                  ("%.3f" % m["min_radius"]) if math.isfinite(m["min_radius"]) else "straight",
                  m["min_r_at"], m["max_travel_angle_deg"], m["max_dyaw_deg"],
                  m["final_yaw_err_deg"], goal_err, plan_ms))
        if path.header.frame_id != "map":
            failures.append("goal (%.2f,%.2f) path frame %r" % (x, y, path.header.frame_id))
        if math.hypot(m["start"][0], m["start"][1]) > 0.05:
            failures.append("goal (%.2f,%.2f) start not at origin: %s" % (x, y, m["start"]))
        if m["max_travel_angle_deg"] >= 90.0:
            failures.append("goal (%.2f,%.2f) has reverse/abnormal travel angle %.1f deg" % (
                x, y, m["max_travel_angle_deg"]))
        if math.isfinite(m["min_radius"]) and m["min_radius"] < args.min_radius * 0.98:
            failures.append("goal (%.2f,%.2f) min R %.3f < 0.98*R_min(%.3f)" % (
                x, y, m["min_radius"], args.min_radius))
        if goal_err > 0.25:
            failures.append("goal (%.2f,%.2f) goal_err %.3f" % (x, y, goal_err))

    for _ in range(5):
        rclpy.spin_once(node, timeout_sec=0.05)
    print("CMD_VEL messages=%d" % node.cmd_vel_count)
    if node.cmd_vel_count != 0:
        failures.append("cmd_vel messages observed: %d" % node.cmd_vel_count)
    if failures:
        for f in failures:
            print("FAIL:", f)
        rc = 1
    else:
        print("PASS: planner-only dry run")
        rc = 0
    node.destroy_node()
    rclpy.shutdown()
    return rc


if __name__ == "__main__":
    sys.exit(main())
