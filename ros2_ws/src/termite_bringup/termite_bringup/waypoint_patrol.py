#!/usr/bin/env python3
"""T4.3 5 航点巡检脚本（Nav2 NavigateToPose action 客户端）。

在 termite-nav2:humble 容器里运行，配合已启动的 Nav2 栈：
    python3 -m termite_bringup.waypoint_patrol \
      --waypoints-file config/waypoints_patrol.yaml --goals 10 --retries 1

规则：
- 读取 YAML 的 5 个航点，按顺序循环发送 NavigateToPose，默认发 10 个逻辑目标；
- 每个目标超时 --goal-timeout（默认 45s），超时后 cancel_goal_async 取消；
- 每个目标最多重试 --retries 次（默认 1，即尝试 2 次）；
- 统计逻辑目标成功数，至少 ceil(goals * --min-success-rate) 才 PASS（10 次默认 ≥8）。
"""
import argparse
import json
import math
import sys
import time

import rclpy
import yaml  # type: ignore
from action_msgs.msg import GoalStatus
from rclpy.action import ActionClient
from rclpy.node import Node
from nav2_msgs.action import NavigateToPose

from termite_bringup.waypoint_core import (
    DEFAULT_MIN_SUCCESS_RATE,
    acceptance_threshold,
    mission_passed,
    parse_waypoints,
    plan_goal_sequence,
)


def load_waypoints_file(path):
    with open(path, encoding='utf-8') as f:
        data = yaml.safe_load(f)
    return parse_waypoints(data)


class WaypointPatrol(Node):
    def __init__(self):
        super().__init__('waypoint_patrol')
        self.client = ActionClient(self, NavigateToPose, 'navigate_to_pose')

    def spin_until_done(self, future, timeout):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if future.done():
                return True
            rclpy.spin_once(self, timeout_sec=0.05)
        return future.done()

    def send_goal_once(self, frame_id, wp, goal_timeout):
        goal = NavigateToPose.Goal()
        goal.pose.header.frame_id = frame_id
        goal.pose.header.stamp = self.get_clock().now().to_msg()
        goal.pose.pose.position.x = wp.x
        goal.pose.pose.position.y = wp.y
        goal.pose.pose.orientation.z = math.sin(wp.yaw / 2.0)
        goal.pose.pose.orientation.w = math.cos(wp.yaw / 2.0)

        t0 = time.monotonic()
        send_fut = self.client.send_goal_async(goal)
        if not self.spin_until_done(send_fut, max(goal_timeout, 5.0)):
            return False, 'send_timeout', time.monotonic() - t0
        handle = send_fut.result()
        if handle is None or not handle.accepted:
            return False, 'rejected', time.monotonic() - t0

        result_fut = handle.get_result_async()
        remaining = goal_timeout - (time.monotonic() - t0)
        if remaining > 0.0 and self.spin_until_done(result_fut, remaining):
            wrapped = result_fut.result()
            status = wrapped.status
            ok = (status == GoalStatus.STATUS_SUCCEEDED)
            reason = 'succeeded' if ok else 'status=%d' % status
            return ok, reason, time.monotonic() - t0

        # 超时：主动取消，等待取消应答（最多 3s）
        cancel_fut = handle.cancel_goal_async()
        self.spin_until_done(cancel_fut, 3.0)
        return False, 'timeout_cancelled', time.monotonic() - t0


def main():
    parser = argparse.ArgumentParser(description='T4.3 NavigateToPose 5 航点巡检')
    parser.add_argument('--waypoints-file',
                        default='/root/ros2_ws/src/termite_bringup/config/waypoints_patrol.yaml')
    parser.add_argument('--goals', type=int, default=10, help='逻辑目标数（默认 10，循环航点）')
    parser.add_argument('--goal-timeout', type=float, default=45.0, help='单个目标超时秒数')
    parser.add_argument('--retries', type=int, default=1, help='每个目标失败后额外重试次数')
    parser.add_argument('--pause', type=float, default=0.5, help='目标/重试间隔秒数')
    parser.add_argument('--min-success-rate', type=float, default=DEFAULT_MIN_SUCCESS_RATE)
    parser.add_argument('--server-timeout', type=float, default=30.0,
                        help='等待 navigate_to_pose action server 的秒数')
    parser.add_argument('--result-json', default='', help='可选：把汇总写到该 JSON 文件')
    parser.add_argument('--dry-run', action='store_true', help='只打印计划，不发送目标')
    args = parser.parse_args()

    try:
        frame_id, waypoints = load_waypoints_file(args.waypoints_file)
        plan = plan_goal_sequence(waypoints, args.goals)
        need = acceptance_threshold(args.goals, args.min_success_rate)
    except Exception as exc:  # noqa: BLE001
        print('FAIL: 配置错误：%s' % exc)
        return 2
    if args.retries < 0:
        print('FAIL: --retries 不能为负')
        return 2
    if args.goal_timeout <= 0.0:
        print('FAIL: --goal-timeout 必须 > 0')
        return 2
    print('[patrol] frame=%s waypoints=%d goals=%d threshold=%d/%d retries=%d timeout=%.1fs' % (
        frame_id, len(waypoints), args.goals, need, args.goals, args.retries, args.goal_timeout))
    for i, wp in enumerate(waypoints):
        print('  wp%d: %-8s x=%.3f y=%.3f yaw=%.3f' % (i + 1, wp.name, wp.x, wp.y, wp.yaw))

    if args.dry_run:
        print('[patrol] dry-run: 不发送 action')
        return 0

    rclpy.init()
    node = WaypointPatrol()
    try:
        if not node.client.wait_for_server(timeout_sec=args.server_timeout):
            print('FAIL: /navigate_to_pose action server 未就绪（%.0fs）' % args.server_timeout)
            return 2

        results = []
        successes = 0
        attempts_total = 0
        for goal_idx, wp in enumerate(plan):
            goal_ok = False
            attempts = 0
            max_attempts = args.retries + 1
            for attempt in range(1, max_attempts + 1):
                attempts += 1
                print('[goal %d/%d] %s attempt %d/%d' % (
                    goal_idx + 1, args.goals, wp.name, attempt, max_attempts), flush=True)
                ok, reason, elapsed = node.send_goal_once(
                    frame_id, wp, args.goal_timeout)
                print('  -> %s (%s, %.2fs)' % ('OK' if ok else 'FAIL', reason, elapsed), flush=True)
                if ok:
                    goal_ok = True
                    break
                if attempt < max_attempts and args.pause > 0.0:
                    time.sleep(args.pause)
            attempts_total += attempts
            if goal_ok:
                successes += 1
            results.append({
                'goal': goal_idx + 1, 'waypoint': wp.name,
                'x': wp.x, 'y': wp.y, 'yaw': wp.yaw,
                'success': goal_ok, 'attempts': attempts,
            })
            if goal_idx + 1 < args.goals and args.pause > 0.0:
                time.sleep(args.pause)

        passed = mission_passed(successes, args.goals, args.min_success_rate)
        summary = {
            'goals': args.goals,
            'successes': successes,
            'failures': args.goals - successes,
            'success_rate': round(successes / float(args.goals), 4),
            'threshold': need,
            'min_success_rate': args.min_success_rate,
            'attempts_total': attempts_total,
            'passed': passed,
            'results': results,
        }
        print('PATROL_SUMMARY=' + json.dumps(summary, sort_keys=True), flush=True)
        if args.result_json:
            with open(args.result_json, 'w', encoding='utf-8') as f:
                json.dump(summary, f, ensure_ascii=False, indent=2)
        return 0 if passed else 1
    finally:
        node.destroy_node()
        try:
            rclpy.shutdown()
        except Exception:
            pass


if __name__ == '__main__':
    sys.exit(main())
