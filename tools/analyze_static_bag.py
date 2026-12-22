#!/usr/bin/env python3
"""静态全链路 bag 统计/一致性校验（termite_ros2 容器内运行）。

用法：
    python3 /root/ros2_ws/tools/analyze_static_bag.py \
        --bag /root/ros2_ws/bags/static_pulse_20261222 \
        --out /root/ros2_ws/bags/static_pulse_20261222/summary.json

校验内容：
- 15 个话题计数、时长、解码错误；
- 关键话题 header.stamp 到录包接收的 age 分布、/detections 时间戳逆序数；
- 检测雷达 infer/publish/detected；
- /fusion/state 的 vision age 与 /detections.header.stamp 一致性；
- /fusion/status、/time_align/status 窗口是否全部 pass / align_rate。
"""
import argparse
import bisect
import json

DEFAULT_BAG = '/root/ros2_ws/bags/static_pulse_20261222'


def pct(vals, q):
    vals = sorted(v for v in vals if v is not None)
    if not vals:
        return None
    pos = (len(vals) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(vals) - 1)
    return vals[lo] + (vals[hi] - vals[lo]) * (pos - lo)


def stats(vals):
    vals = [float(v) for v in vals if v is not None]
    if not vals:
        return None
    return {
        'n': len(vals),
        'min': round(min(vals), 2),
        'p50': round(pct(vals, 0.5), 2),
        'p95': round(pct(vals, 0.95), 2),
        'max': round(max(vals), 2),
        'mean': round(sum(vals) / len(vals), 2),
    }


def intervals(times):
    return [(times[i + 1] - times[i]) * 1000.0 for i in range(len(times) - 1)]


def analyze(bag):
    import rosbag2_py
    from nav_msgs.msg import OccupancyGrid, Odometry
    from rclpy.serialization import deserialize_message
    from sensor_msgs.msg import Imu, LaserScan
    from std_msgs.msg import String, UInt16
    from tf2_msgs.msg import TFMessage
    from termite_interfaces.msg import TermiteDetection, WifiCsi
    from vision_msgs.msg import Detection2DArray

    types = {
        '/scan': LaserScan,
        '/tf': TFMessage,
        '/tf_static': TFMessage,
        '/odometry/filtered': Odometry,
        '/odom_raw': Odometry,
        '/ros_robot_controller/imu_raw': Imu,
        '/ros_robot_controller/battery': UInt16,
        '/map': OccupancyGrid,
        '/termite/detection': TermiteDetection,
        '/detections': Detection2DArray,
        '/wifi/csi': WifiCsi,
        '/wifi/csi/status': String,
        '/fusion/state': String,
        '/fusion/status': String,
        '/time_align/status': String,
    }
    reader = rosbag2_py.SequentialReader()
    reader.open(rosbag2_py.StorageOptions(uri=bag, storage_id='sqlite3'),
                rosbag2_py.ConverterOptions('cdr', 'cdr'))
    counts = {}
    rows = {t: [] for t in types}
    start_t = None
    end_t = None
    decode_errors = 0
    unknown_topics = 0
    while reader.has_next():
        topic, data, tns = reader.read_next()
        t = tns * 1e-9
        start_t = t if start_t is None else min(start_t, t)
        end_t = t if end_t is None else max(end_t, t)
        counts[topic] = counts.get(topic, 0) + 1
        if topic not in types:
            unknown_topics += 1
            continue
        try:
            msg = deserialize_message(data, types[topic])
        except Exception:
            decode_errors += 1
            continue
        if topic in ('/detections', '/termite/detection', '/scan',
                     '/odom_raw', '/odometry/filtered',
                     '/ros_robot_controller/imu_raw'):
            stamp = msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9
            rows[topic].append((t, stamp, msg))
        elif topic in ('/fusion/state', '/fusion/status', '/time_align/status'):
            rows[topic].append((t, json.loads(msg.data)))
        elif topic == '/map':
            rows[topic].append((t, msg.info.width, msg.info.height, msg.info.resolution))
        elif topic == '/wifi/csi':
            rows[topic].append((t, msg))
        elif topic == '/ros_robot_controller/battery':
            rows[topic].append((t, int(msg.data)))
        elif topic == '/wifi/csi/status':
            rows[topic].append((t, json.loads(msg.data)))

    duration = end_t - start_t if start_t is not None else 0.0
    summary = {
        'bag': bag,
        'duration_s': round(duration, 3),
        'total_messages': sum(counts.values()),
        'counts': counts,
        'decode_errors': decode_errors,
        'unknown_topics': unknown_topics,
        'header_age_ms': {},
        'detections': {},
        'radar': {},
        'fusion': {},
        'time_align': {},
        'misc': {},
    }

    for topic in ('/scan', '/odom_raw', '/odometry/filtered',
                  '/ros_robot_controller/imu_raw', '/detections', '/termite/detection'):
        rec = rows[topic]
        rec.sort(key=lambda x: x[0])
        ages = [(t - s) * 1000.0 for t, s, _ in rec]
        summary['header_age_ms'][topic] = {
            'recv_minus_stamp': stats(ages),
            'interval': stats(intervals([t for t, _, _ in rec])),
        }

    det = sorted(rows['/detections'], key=lambda x: x[0])
    det_times = [t for t, _, _ in det]
    det_stamps = [s for _, s, _ in det]
    summary['detections'] = {
        'frames': len(det),
        'stamp_span_s': round(det_stamps[-1] - det_stamps[0], 3) if det_stamps else None,
        'stamp_inversions': sum(1 for i in range(len(det_stamps) - 1)
                                if det_stamps[i + 1] <= det_stamps[i]),
        'frames_with_boxes': sum(1 for _, _, m in det if m.detections),
        'frame_ids': sorted(set(m.header.frame_id for _, _, m in det)),
    }

    rad = sorted(rows['/termite/detection'], key=lambda x: x[0])
    pub_vals = []
    for _, _, m in rad:
        try:
            dbg = json.loads(m.debug_json) if m.debug_json else {}
        except Exception:
            dbg = {}
        pub_vals.append(dbg.get('publish_latency_ms'))
    summary['radar'] = {
        'messages': len(rad),
        'infer_ms': stats([m.infer_ms for _, _, m in rad]),
        'publish_latency_ms': stats(pub_vals),
        'detected_true': sum(1 for _, _, m in rad if m.detected),
        'frame_ids': sorted(set(m.header.frame_id for _, _, m in rad)),
        'valid_all': all(bool(m.valid) for _, _, m in rad),
    }

    fst = sorted(rows['/fusion/state'], key=lambda x: x[0])
    vis_age = []
    valid = {'scan': 0, 'vision': 0, 'radar': 0, 'csi': 0, 'total': 0}
    errs = []
    for t, st in fst:
        now = st.get('stamp')
        age = (st.get('age_ms') or {}).get('vision')
        if now is None or age is None:
            continue
        vis_age.append(float(age))
        valid['total'] += 1
        for k in ('scan', 'vision', 'radar', 'csi'):
            if (st.get('valid') or {}).get(k):
                valid[k] += 1
        idx = bisect.bisect_right(det_times, t) - 1
        if idx >= 0:
            expected = (now - det_stamps[idx]) * 1000.0
            errs.append(float(age) - expected)
    summary['fusion']['state'] = {
        'n': len(fst),
        'vision_age_ms': stats(vis_age),
        'valid_counts': valid,
        'vision_age_minus_expected_ms': stats(errs),
        'vision_match_within_1ms_ratio': (
            round(sum(1 for e in errs if abs(e) <= 1.0) / len(errs), 4) if errs else None),
    }
    fstat = [d for _, d in rows['/fusion/status']]
    summary['fusion']['status_windows'] = len(fstat)
    summary['fusion']['status_all_pass'] = all(
        all((d.get('pass') or {}).values()) for d in fstat) if fstat else None
    summary['fusion']['status_vision_age_p95_ms'] = stats(
        [(d.get('age_p95_ms') or {}).get('vision') for d in fstat])
    summary['fusion']['status_radar_age_p95_ms'] = stats(
        [(d.get('age_p95_ms') or {}).get('radar') for d in fstat])
    summary['fusion']['status_last'] = fstat[-1] if fstat else None

    tstat = [d for _, d in rows['/time_align/status']]
    summary['time_align'] = {
        'windows': len(tstat),
        'align_rate_min': min((d.get('align_rate', 0.0) for d in tstat), default=None),
        'align_rate_max': max((d.get('align_rate', 0.0) for d in tstat), default=None),
        'spread_p95_ms': stats([d.get('spread_p95_ms') for d in tstat]),
        'last': tstat[-1] if tstat else None,
    }

    csi = rows['/wifi/csi']
    summary['misc'] = {
        'wifi_csi_hz': round(len(csi) / max(duration, 1e-9), 2),
        'wifi_csi_interval_ms': stats(intervals([t for t, _ in csi])),
        'wifi_csi_status_last': (rows['/wifi/csi/status'][-1][1]
                                 if rows['/wifi/csi/status'] else None),
        'map_last': rows['/map'][-1][1:] if rows['/map'] else None,
        'battery_mv_first_last': (
            [rows['/ros_robot_controller/battery'][0][1],
             rows['/ros_robot_controller/battery'][-1][1]]
            if rows['/ros_robot_controller/battery'] else None),
        'tf_static_messages': counts.get('/tf_static', 0),
    }
    return summary


def main():
    ap = argparse.ArgumentParser(description='静态全链路 bag 一致性校验')
    ap.add_argument('--bag', default=DEFAULT_BAG)
    ap.add_argument('--out', default='')
    args = ap.parse_args()
    summary = analyze(args.bag)
    text = json.dumps(summary, ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, 'w', encoding='utf-8') as fh:
            fh.write(text)
        print('wrote:', args.out)
    else:
        print(text)


if __name__ == '__main__':
    main()
