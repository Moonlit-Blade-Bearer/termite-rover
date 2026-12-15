#!/usr/bin/env python3
"""Mock NavigateToPose action server（只给隔离 domain 43 巡检客户端验证用）。

不接真车、不发 /cmd_vel，按坐标模拟三种结果：
- wp1 (0.5, 0.0)：第 1 次 abort，之后成功；
- wp2 (1.0, 0.5)：第 1 次挂起（触发客户端超时 + cancel），之后成功；
- wp5 (0.5, -0.5)：永远 abort；
- wp3/wp4：直接成功。
配 waypoints_patrol.yaml + --goals 10 --retries 1 应得到 8/10、总尝试 14。
"""
import threading
import time

import rclpy
from rclpy.action import ActionServer, CancelResponse, GoalResponse
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from nav2_msgs.action import NavigateToPose

WP1 = (0.5, 0.0)
WP2 = (1.0, 0.5)
WP5 = (0.5, -0.5)
HANG_SECONDS = 30.0


class MockNavigateToPose(Node):
    def __init__(self):
        super().__init__('mock_navigate_to_pose')
        self.attempts = {}
        self.lock = threading.Lock()
        self.server = ActionServer(
            self, NavigateToPose, 'navigate_to_pose',
            execute_callback=self.execute,
            goal_callback=self.goal_cb,
            cancel_callback=self.cancel_cb,
            callback_group=ReentrantCallbackGroup())

    @staticmethod
    def goal_cb(request):
        return GoalResponse.ACCEPT

    @staticmethod
    def cancel_cb(goal_handle):
        return CancelResponse.ACCEPT

    def execute(self, goal_handle):
        pose = goal_handle.request.pose.pose
        key = (round(pose.position.x, 2), round(pose.position.y, 2))
        with self.lock:
            n = self.attempts.get(key, 0) + 1
            self.attempts[key] = n
        self.get_logger().info('mock goal %s attempt %d' % (key, n))
        result = NavigateToPose.Result()

        if key == WP1 and n == 1:
            goal_handle.abort()
            return result
        if key == WP2 and n == 1:
            deadline = time.monotonic() + HANG_SECONDS
            while time.monotonic() < deadline:
                if goal_handle.is_cancel_requested:
                    goal_handle.canceled()
                    self.get_logger().info('mock goal %s canceled' % (key,))
                    return result
                time.sleep(0.05)
            goal_handle.abort()
            return result
        if key == WP5:
            goal_handle.abort()
            return result

        time.sleep(0.05)
        goal_handle.succeed()
        return result


def main():
    rclpy.init()
    node = MockNavigateToPose()
    executor = MultiThreadedExecutor(num_threads=8)
    executor.add_node(node)
    try:
        executor.spin()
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
