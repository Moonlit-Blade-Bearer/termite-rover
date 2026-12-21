#!/usr/bin/env python3
"""轻量检测雷达延迟观察器（容器内运行，只订阅 2 个话题，避免自身扰动）。

用法（termite_ros2 容器内）：
    source /opt/ros/humble/install/setup.bash
    source /root/ros2_ws/install/setup.bash
    export ROS_DOMAIN_ID=42
    python3 /root/ros2_ws/tools/radar_observe.py --duration 40 --out /root/ros2_ws/radar.json

输出：radar 推理/发布/排队/总 age 的 P50/P95/max，及 `/fusion/status` 的 radar age 窗口。
"""
import argparse
import json
import time


def pct(vals, q):
    vals = sorted(v for v in vals if v is not None)
    if not vals:
        return None
    pos = (len(vals) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(vals) - 1)
    return vals[lo] + (vals[hi] - vals[lo]) * (pos - lo)


def stats(vals):
    vals = [v for v in vals if v is not None]
    if not vals:
        return None
    return {
        'n': len(vals),
        'min': round(min(vals), 2),
        'p50': round(pct(vals, 0.5), 2),
        'p95': round(pct(vals, 0.95), 2),
        'max': round(max(vals), 2),
    }


def main():
    ap = argparse.ArgumentParser(description='检测雷达延迟观察器')
    ap.add_argument('--duration', type=float, default=60.0)
    ap.add_argument('--out', default='')
    args = ap.parse_args()

    import rclpy
    from rclpy.node import Node
    from std_msgs.msg import String
    from termite_interfaces.msg import TermiteDetection

    class Obs(Node):
        def __init__(self):
            super().__init__('radar_observe')
            self.rows = []
            self.fusions = []
            self.t0 = time.time()
            self.create_subscription(TermiteDetection, '/termite/detection',
                                     self.on_radar, 10)
            self.create_subscription(String, '/fusion/status',
                                     self.on_fusion, 10)

        def on_radar(self, msg):
            now = time.time()
            try:
                dbg = json.loads(msg.debug_json) if msg.debug_json else {}
            except Exception:
                dbg = {}
            pub = dbg.get('publish_latency_ms')
            stamp = msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9
            row = {
                't_rel': round(now - self.t0, 3),
                'stamp': round(stamp, 3),
                'age_ms': round((now - stamp) * 1000.0, 2),
                'infer_ms': round(float(msg.infer_ms), 2) if msg.infer_ms else None,
                'pub_ms': round(float(pub), 2) if pub is not None else None,
                'queue_ms': (round(float(pub) - float(msg.infer_ms), 2)
                             if pub is not None and msg.infer_ms else None),
                'dds_ms': (round((now - stamp) * 1000.0 - float(pub), 2)
                           if pub is not None else None),
                'frames': int(msg.frames),
                'windows': int(dbg.get('windows_done', 0)),
            }
            try:
                row['load1'] = round(float(open('/proc/loadavg').read().split()[0]), 2)
            except Exception:
                row['load1'] = None
            self.rows.append(row)

        def on_fusion(self, msg):
            try:
                d = json.loads(msg.data)
            except Exception:
                return
            self.fusions.append({
                't_rel': round(time.time() - self.t0, 2),
                'radar_p50': (d.get('age_p50_ms') or {}).get('radar'),
                'radar_p95': (d.get('age_p95_ms') or {}).get('radar'),
                'pass': (d.get('pass') or {}).get('radar'),
            })

    rclpy.init()
    node = Obs()
    t0 = time.monotonic()
    while time.monotonic() - t0 < args.duration and rclpy.ok():
        rclpy.spin_once(node, timeout_sec=0.02)
    node.destroy_node()
    rclpy.shutdown()

    rows = node.rows
    out = {
        'duration_s': round(args.duration, 2),
        'n': len(rows),
        'infer_ms': stats([r['infer_ms'] for r in rows]),
        'pub_ms': stats([r['pub_ms'] for r in rows]),
        'queue_ms': stats([r['queue_ms'] for r in rows]),
        'age_ms': stats([r['age_ms'] for r in rows]),
        'dds_ms': stats([r['dds_ms'] for r in rows]),
        'load1_min': min([r['load1'] for r in rows if r['load1'] is not None] or [None]),
        'load1_max': max([r['load1'] for r in rows if r['load1'] is not None] or [None]),
        'rows': rows,
        'fusion': node.fusions,
    }
    text = json.dumps(out, ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, 'w', encoding='utf-8') as fh:
            fh.write(text)
    summary = {k: out[k] for k in (
        'duration_s', 'n', 'infer_ms', 'pub_ms', 'queue_ms', 'age_ms', 'dds_ms',
        'load1_min', 'load1_max')}
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == '__main__':
    main()
