#!/usr/bin/env python3
"""T10.2 链路延迟标定探针（在 termite_ros2 容器内运行，ROS_DOMAIN_ID=42）。

订阅各传感器话题，记录 header.stamp 到订阅回调时刻的 age（毫秒）以及各链路特有字段：
  /wifi/csi           发布→订阅 age；device_ts 与主机时间偏移 spread（板端排队/串口抖动）
  /detections         K230 采集时间戳估计→订阅 age
  /termite/detection  debug_json.publish_latency_ms / infer_ms；queue_ms=publish-infer；dds_ms=age-publish
  /scan               发布→订阅 age、scan_time、消息间隔
  /odom_raw, /ros_robot_controller/imu_raw, /ros_robot_controller/battery  发布→订阅 age
  /time_align/status, /fusion/status   记录最后一条 JSON 作为交叉参考

用法（容器内）：
  source /opt/ros/humble/install/setup.bash
  source /root/ros2_ws/install/setup.bash
  export ROS_DOMAIN_ID=42
  python3 /root/ros2_ws/tools/latency_probe.py --duration 20 \
      --out /root/ros2_ws/latency_probe.json
"""
import argparse
import json
import math
import time


def percentile(values, p):
    if not values:
        return None
    vals = sorted(float(v) for v in values)
    if len(vals) == 1:
        return vals[0]
    pos = (len(vals) - 1) * p
    lo = int(pos)
    hi = min(lo + 1, len(vals) - 1)
    frac = pos - lo
    return vals[lo] * (1.0 - frac) + vals[hi] * frac


def stats(values):
    vals = [float(v) for v in values if v is not None and math.isfinite(float(v))]
    if not vals:
        return None
    return {
        'n': len(vals),
        'min': round(min(vals), 3),
        'p50': round(percentile(vals, 0.50), 3),
        'p95': round(percentile(vals, 0.95), 3),
        'max': round(max(vals), 3),
        'mean': round(sum(vals) / len(vals), 3),
    }


def intervals_ms(recv_times):
    if len(recv_times) < 2:
        return []
    return [(b - a) * 1000.0 for a, b in zip(recv_times, recv_times[1:])]


def _stamp_ns(msg):
    stamp = msg.header.stamp
    return int(stamp.sec) * 1000000000 + int(stamp.nanosec)


def _age_ms(now_ns, msg):
    stamp_ns = _stamp_ns(msg)
    if stamp_ns <= 0:
        return None
    return (now_ns - stamp_ns) / 1e6


def analyze_radar_bag(bag_path):
    """从 bag 离线提取 /termite/detection 的延迟字段（实时雷达未出数时的兜底）。"""
    import rosbag2_py
    from rclpy.serialization import deserialize_message
    from termite_interfaces.msg import TermiteDetection

    reader = rosbag2_py.SequentialReader()
    reader.open(
        rosbag2_py.StorageOptions(uri=bag_path, storage_id='sqlite3'),
        rosbag2_py.ConverterOptions('cdr', 'cdr'))
    rec = {
        'age_ms': [], 'recv': [], 'publish_latency_ms': [],
        'infer_ms': [], 'queue_ms': [], 'dds_ms': [],
    }
    while reader.has_next():
        topic, data, t = reader.read_next()
        if topic != '/termite/detection':
            continue
        msg = deserialize_message(data, TermiteDetection)
        try:
            dbg = json.loads(msg.debug_json) if msg.debug_json else {}
        except Exception:  # noqa: BLE001
            dbg = {}
        stamp_ns = int(msg.header.stamp.sec) * 1000000000 + int(msg.header.stamp.nanosec)
        age = (int(t) - stamp_ns) / 1e6
        rec['age_ms'].append(age)
        rec['recv'].append(0.0)
        pub = dbg.get('publish_latency_ms')
        if pub is not None:
            rec['publish_latency_ms'].append(float(pub))
            rec['dds_ms'].append(age - float(pub))
        rec['infer_ms'].append(float(msg.infer_ms))
        if pub is not None:
            rec['queue_ms'].append(float(pub) - float(msg.infer_ms))
    item = {
        'source': 'bag:%s' % bag_path,
        'count': len(rec['age_ms']),
        'age_ms': stats(rec['age_ms']),
        'interval_ms': None,
        'publish_latency_ms': stats(rec['publish_latency_ms']),
        'infer_ms': stats(rec['infer_ms']),
        'queue_ms': stats(rec['queue_ms']),
        'dds_ms': stats(rec['dds_ms']),
    }
    return item


def run_probe(duration=20.0):
    """需要 rclpy + termite_interfaces/vision_msgs 等（仅 Jetson 容器内可用）。"""
    import rclpy
    from rclpy.node import Node
    from nav_msgs.msg import Odometry
    from sensor_msgs.msg import Imu, LaserScan
    from std_msgs.msg import String, UInt16
    from vision_msgs.msg import Detection2DArray
    from termite_interfaces.msg import TermiteDetection, WifiCsi

    data = {
        '/wifi/csi': {'age_ms': [], 'recv': [], 'offsets_ns': [], 'rssi': []},
        '/detections': {'age_ms': [], 'recv': []},
        '/termite/detection': {
            'age_ms': [], 'recv': [], 'publish_latency_ms': [],
            'infer_ms': [], 'queue_ms': [], 'dds_ms': [],
        },
        '/scan': {'age_ms': [], 'recv': [], 'scan_time_ms': []},
        '/odom_raw': {'age_ms': [], 'recv': []},
        '/ros_robot_controller/imu_raw': {'age_ms': [], 'recv': []},
        '/ros_robot_controller/battery': {'age_ms': [], 'recv': []},
    }
    status = {'time_align': None, 'fusion': None}

    class Probe(Node):
        def __init__(self):
            super().__init__('latency_probe')
            self.create_subscription(WifiCsi, '/wifi/csi', self.on_csi, 200)
            self.create_subscription(Detection2DArray, '/detections', self.on_det, 50)
            self.create_subscription(TermiteDetection, '/termite/detection',
                                     self.on_radar, 20)
            self.create_subscription(LaserScan, '/scan', self.on_scan, 20)
            self.create_subscription(Odometry, '/odom_raw', self.on_odom, 100)
            self.create_subscription(Imu, '/ros_robot_controller/imu_raw',
                                     self.on_imu, 100)
            self.create_subscription(UInt16, '/ros_robot_controller/battery',
                                     self.on_bat, 10)
            self.create_subscription(String, '/time_align/status',
                                     self.on_time_align, 10)
            self.create_subscription(String, '/fusion/status',
                                     self.on_fusion, 10)

        def _now_ns(self):
            return int(self.get_clock().now().nanoseconds)

        def on_csi(self, msg):
            now = self._now_ns()
            rec = data['/wifi/csi']
            age = _age_ms(now, msg)
            if age is not None:
                rec['age_ms'].append(age)
            rec['recv'].append(time.monotonic())
            rec['offsets_ns'].append(now - int(msg.device_ts) * 1000)
            rec['rssi'].append(int(msg.rssi))

        def on_det(self, msg):
            now = self._now_ns()
            age = _age_ms(now, msg)
            if age is not None:
                data['/detections']['age_ms'].append(age)
            data['/detections']['recv'].append(time.monotonic())

        def on_radar(self, msg):
            now = self._now_ns()
            rec = data['/termite/detection']
            age = _age_ms(now, msg)
            if age is not None:
                rec['age_ms'].append(age)
            rec['recv'].append(time.monotonic())
            try:
                dbg = json.loads(msg.debug_json) if msg.debug_json else {}
            except Exception:  # noqa: BLE001
                dbg = {}
            pub = dbg.get('publish_latency_ms')
            if pub is not None:
                rec['publish_latency_ms'].append(float(pub))
                if age is not None:
                    rec['dds_ms'].append(age - float(pub))
            if msg.infer_ms is not None:
                rec['infer_ms'].append(float(msg.infer_ms))
                if pub is not None:
                    rec['queue_ms'].append(float(pub) - float(msg.infer_ms))

        def on_scan(self, msg):
            now = self._now_ns()
            rec = data['/scan']
            age = _age_ms(now, msg)
            if age is not None:
                rec['age_ms'].append(age)
            rec['recv'].append(time.monotonic())
            rec['scan_time_ms'].append(float(msg.scan_time) * 1000.0)

        def on_odom(self, msg):
            now = self._now_ns()
            age = _age_ms(now, msg)
            if age is not None:
                data['/odom_raw']['age_ms'].append(age)
            data['/odom_raw']['recv'].append(time.monotonic())

        def on_imu(self, msg):
            now = self._now_ns()
            age = _age_ms(now, msg)
            if age is not None:
                data['/ros_robot_controller/imu_raw']['age_ms'].append(age)
            data['/ros_robot_controller/imu_raw']['recv'].append(time.monotonic())

        def on_bat(self, msg):
            # UInt16 没有 header.stamp，只记录接收间隔
            data['/ros_robot_controller/battery']['recv'].append(time.monotonic())

        def on_time_align(self, msg):
            status['time_align'] = msg.data

        def on_fusion(self, msg):
            status['fusion'] = msg.data

    rclpy.init()
    node = Probe()
    t0 = time.monotonic()
    try:
        while time.monotonic() - t0 < duration and rclpy.ok():
            rclpy.spin_once(node, timeout_sec=0.05)
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
    elapsed = time.monotonic() - t0

    out = {
        'duration_s': round(elapsed, 2),
        'generated_epoch': round(time.time(), 3),
        'topics': {},
        'status_snapshot': status,
    }
    for topic, rec in data.items():
        item = {
            'count': len(rec['recv']),
            'age_ms': stats(rec['age_ms']),
            'interval_ms': stats(intervals_ms(rec['recv'])),
        }
        if topic == '/wifi/csi':
            offs = rec['offsets_ns']
            spread = None
            if len(offs) >= 2:
                # device_ts 是 32 位微秒计数，只取不跨越回绕的样本
                spread = (max(offs) - min(offs)) / 1e6
            item['device_ts_offset_spread_ms'] = (
                round(spread, 3) if spread is not None else None)
            item['serial_theory'] = {
                'baud': 921600, 'frame_bytes': 414,
                'frame_wire_ms': round(414 * 10.0 / 921600 * 1000.0, 3),
            }
        if topic == '/termite/detection':
            item['publish_latency_ms'] = stats(rec['publish_latency_ms'])
            item['infer_ms'] = stats(rec['infer_ms'])
            item['queue_ms'] = stats(rec['queue_ms'])
            item['dds_ms'] = stats(rec['dds_ms'])
        if topic == '/scan':
            item['scan_time_ms'] = stats(rec['scan_time_ms'])
        out['topics'][topic] = item
    return out


def print_summary(result):
    print('latency_probe duration=%.2fs' % result['duration_s'])
    for topic, item in result['topics'].items():
        age = item.get('age_ms') or {}
        iv = item.get('interval_ms') or {}
        line = '%-34s n=%-4d age_p50=%-8s age_p95=%-8s max=%-8s interval_p50=%s' % (
            topic, item['count'], age.get('p50'), age.get('p95'),
            age.get('max'), iv.get('p50'))
        print(line)
        if topic == '/wifi/csi':
            print('    device_ts offset spread=%sms serial_theory=%sms' % (
                item.get('device_ts_offset_spread_ms'),
                item['serial_theory']['frame_wire_ms']))
        if topic == '/termite/detection':
            for key in ('publish_latency_ms', 'infer_ms', 'queue_ms', 'dds_ms'):
                st = item.get(key) or {}
                print('    %-20s p50=%s p95=%s max=%s' % (
                    key, st.get('p50'), st.get('p95'), st.get('max')))
        if topic == '/scan':
            st = item.get('scan_time_ms') or {}
            print('    scan_time_ms p50=%s p95=%s' % (st.get('p50'), st.get('p95')))
    if result.get('status_snapshot', {}).get('fusion'):
        print('fusion_status:', result['status_snapshot']['fusion'][:200])


def main():
    ap = argparse.ArgumentParser(description='T10.2 链路延迟标定探针')
    ap.add_argument('--duration', type=float, default=20.0)
    ap.add_argument('--out', default='/root/ros2_ws/latency_probe.json')
    ap.add_argument('--radar-bag', default='',
                    help='可选：/termite/detection 的 bag 路径（实时雷达无数据时离线提取）')
    args = ap.parse_args()
    result = run_probe(args.duration)
    if args.radar_bag:
        radar = analyze_radar_bag(args.radar_bag)
        result['radar_bag'] = radar
        if result['topics']['/termite/detection']['count'] == 0:
            result['topics']['/termite/detection'] = radar
    with open(args.out, 'w', encoding='utf-8') as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)
    print_summary(result)
    print('wrote:', args.out)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
