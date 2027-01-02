#!/usr/bin/env python3
"""cmd_vel_mux ROS 节点冒烟测试（在 ROS2 容器里运行，不接底盘）。

测试 manual 优先、manual 回零保持 1s、manual 消失 0.5s 故障安全、auto 限幅/超时。
用法（容器内，PYTHONPATH 指向 termite_bringup 源码）：
    python3 check_cmd_vel_mux.py
"""
import os
import subprocess
import sys
import time

import rclpy
from geometry_msgs.msg import Twist
from rclpy.node import Node


class Probe(Node):
    def __init__(self):
        super().__init__('cmd_vel_mux_probe')
        self.last = None
        self.count = 0
        self.pub_manual = self.create_publisher(Twist, '/cmd_vel_manual', 10)
        # 节点默认 auto_topic 与 config/cmd_vel_mux.yaml 保持一致
        self.pub_auto = self.create_publisher(Twist, '/cmd_vel_nav_smoothed', 10)
        self.create_subscription(Twist, '/cmd_vel', self.on_cmd, 10)

    def on_cmd(self, msg):
        self.last = (msg.linear.x, msg.angular.z)
        self.count += 1


def twist(vx, wz):
    m = Twist()
    m.linear.x = vx
    m.angular.z = wz
    return m


def pump(node, seconds, auto=None, manual=None, rate=20.0):
    """按 rate 持续发给定命令并 spin，返回期间收到的最后一条 /cmd_vel。"""
    deadline = time.time() + seconds
    interval = 1.0 / rate
    next_pub = 0.0
    while time.time() < deadline:
        now = time.time()
        if now >= next_pub:
            if auto is not None:
                node.pub_auto.publish(twist(*auto))
            if manual is not None:
                node.pub_manual.publish(twist(*manual))
            next_pub = now + interval
        rclpy.spin_once(node, timeout_sec=0.01)
    return node.last


def wait_for_output(node, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline and node.count == 0:
        rclpy.spin_once(node, timeout_sec=0.05)
    return node.count > 0


def approx(a, b, tol=0.02):
    return abs(a - b) <= tol


def main():
    env = dict(os.environ)
    env.setdefault('PYTHONPATH', '')
    if '/opt/mux_test' not in env['PYTHONPATH']:
        env['PYTHONPATH'] = '/opt/mux_test:' + env['PYTHONPATH']
    node_log = open('/tmp/cmd_vel_mux_node.log', 'w')
    proc = subprocess.Popen(
        [sys.executable, '-m', 'termite_bringup.cmd_vel_mux'],
        stdout=node_log, stderr=subprocess.STDOUT, env=env)
    rclpy.init()
    node = Probe()
    failures = []
    try:
        if not wait_for_output(node, 8.0):
            failures.append('no /cmd_vel output from cmd_vel_mux node')
        else:
            # 1) 空载 -> 0
            out = pump(node, 0.3)
            if out is None or not (approx(out[0], 0.0) and approx(out[1], 0.0)):
                failures.append('idle output not zero: %s' % (out,))
            # 2) auto 限幅 0.9/-0.9 -> 0.2/-0.5
            out = pump(node, 0.6, auto=(0.9, -0.9))
            print('auto clamped:', out)
            if out is None or not (approx(out[0], 0.2) and approx(out[1], -0.5)):
                failures.append('auto clamp failed: %s' % (out,))
            # 3) manual 非零覆盖 auto
            out = pump(node, 0.4, auto=(0.15, 0.0), manual=(0.12, 0.1))
            print('manual override:', out)
            if out is None or not (approx(out[0], 0.12) and approx(out[1], 0.1)):
                failures.append('manual override failed: %s' % (out,))
            # 4) manual 回零 -> 立即 0，保持约 1s 后交还 auto
            out = pump(node, 0.15, auto=(0.15, 0.0), manual=(0.0, 0.0))
            print('manual zero:', out)
            if out is None or not (approx(out[0], 0.0) and approx(out[1], 0.0)):
                failures.append('manual zero did not stop: %s' % (out,))
            # 继续送 auto + manual zero；0.3s 后仍在 hold 内 -> 0
            out = pump(node, 0.3, auto=(0.15, 0.0), manual=(0.0, 0.0))
            if out is None or not approx(out[0], 0.0):
                failures.append('manual hold released too early: %s' % (out,))
            # 再等 0.9s（距最后非零手动 >1s），应回到 auto 0.15
            out = pump(node, 0.9, auto=(0.15, 0.0), manual=(0.0, 0.0))
            print('auto resumed:', out)
            if out is None or not approx(out[0], 0.15):
                failures.append('auto did not resume after hold: %s' % (out,))
            # 5) auto 超时 -> 0
            out = pump(node, 0.8)
            print('auto timeout:', out)
            if out is None or not approx(out[0], 0.0):
                failures.append('auto timeout did not stop: %s' % (out,))
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            proc.kill()
        node.destroy_node()
        rclpy.shutdown()
        node_log.close()
    if failures:
        for f in failures:
            print('FAIL:', f)
        print('--- node log ---')
        print(open('/tmp/cmd_vel_mux_node.log').read()[-2000:])
        return 1
    print('PASS: cmd_vel_mux node (manual override/hold/timeout/clamp)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
