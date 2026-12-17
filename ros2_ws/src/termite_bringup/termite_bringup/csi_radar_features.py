#!/usr/bin/env python3
"""从 rosbag 直接提取每个毫米波检测窗口的 CSI 特征向量（幅度/相位）并保存 NPZ/CSV。

每个 /termite/detection 消息（stamp = 2.56s 窗口结束时刻）向前取 window_s 秒的 CSI：
  - csi_amp_vec[i, :]          该窗口 192 个子载波的平均幅度
  - csi_amp_time_std_vec[i, :] 该窗口 192 个子载波的时间标准差
  - csi_phase_cos_vec[i, :] / csi_phase_sin_vec[i, :]  相位圆周均值的 cos/sin
  - 标量特征：RSSI 统计、平均幅度、子载波时间 std 均值、活跃子载波数、最后 CSI 间隔等

用法（容器内，直接读 bag，不播放）：
  ros2 run termite_bringup csi_radar_features /root/ros2_ws/bags/map_xxx \
      --out-dir /root/ros2_ws/csi_radar_features --window 2.56
"""
import argparse
import csv
import json
import os

import numpy as np
import rosbag2_py
from rclpy.serialization import deserialize_message
from rosidl_runtime_py.utilities import get_message

from termite_bringup.csi_radar_align_core import (
    basic_stats,
    debug_number,
    finite_or_none,
    parse_debug,
    window_indices,
)

CSI_TOPIC = '/wifi/csi'
RADAR_TOPIC = '/termite/detection'

SCALAR_HEADER = [
    'radar_index', 'radar_stamp_ns', 'radar_stamp_s', 'radar_detected',
    'radar_confidence', 'radar_depth_mm', 'radar_infer_ms',
    'radar_publish_latency_ms', 'radar_depth_low_mm', 'radar_depth_high_mm',
    'radar_depth_confidence', 'csi_frames', 'csi_rssi_mean', 'csi_rssi_std',
    'csi_rssi_min', 'csi_rssi_max', 'csi_amp_mean', 'csi_frame_amp_mean',
    'csi_frame_amp_std', 'csi_subcarrier_time_std_mean',
    'csi_active_subcarriers', 'csi_last_gap_ms', 'csi_span_ms',
    'csi_phase_resultant_mean',
]


def _load_bag_with_phase(bag_path):
    reader = rosbag2_py.SequentialReader()
    reader.open(
        rosbag2_py.StorageOptions(uri=bag_path, storage_id='sqlite3'),
        rosbag2_py.ConverterOptions(
            input_serialization_format='cdr',
            output_serialization_format='cdr'))
    topic_types = {t.name: t.type for t in reader.get_all_topics_and_types()}
    if CSI_TOPIC not in topic_types or RADAR_TOPIC not in topic_types:
        raise RuntimeError('bag 缺少 %s 或 %s' % (CSI_TOPIC, RADAR_TOPIC))
    csi_cls = get_message(topic_types[CSI_TOPIC])
    radar_cls = get_message(topic_types[RADAR_TOPIC])

    csi_stamps = []
    csi_rssi = []
    csi_amps = []
    csi_phases = []
    nsub = None
    radar_raw = []
    while reader.has_next():
        topic, raw, _bag_ts = reader.read_next()
        if topic == CSI_TOPIC:
            msg = deserialize_message(raw, csi_cls)
            vals = np.asarray(msg.csi, dtype=np.int8)
            n = (len(vals) // 2) * 2
            imag = vals[0:n:2].astype(np.float32)
            real = vals[1:n:2].astype(np.float32)
            amp = np.hypot(real, imag)
            phase = np.arctan2(imag, real)
            if nsub is None:
                nsub = len(amp)
            elif len(amp) != nsub:
                continue
            csi_stamps.append(msg.header.stamp.sec * 10 ** 9 + msg.header.stamp.nanosec)
            csi_rssi.append(int(msg.rssi))
            csi_amps.append(amp)
            csi_phases.append(phase)
        elif topic == RADAR_TOPIC:
            radar_raw.append(deserialize_message(raw, radar_cls))

    if nsub is None:
        raise RuntimeError('bag 中没有可解析的 /wifi/csi 帧')
    amps = np.stack(csi_amps) if csi_amps else np.zeros((0, nsub), dtype=np.float32)
    phases = np.stack(csi_phases) if csi_phases else np.zeros((0, nsub), dtype=np.float32)
    return csi_stamps, csi_rssi, amps, phases, radar_raw


def _extract(bag_path, out_dir, window_s):
    csi_stamps, csi_rssi, amps, phases, radar_raw = _load_bag_with_phase(bag_path)
    nwin = len(radar_raw)
    nsub = amps.shape[1]
    scalar_rows = []
    vec_amp = np.full((nwin, nsub), np.nan, dtype=np.float32)
    vec_amp_std = np.full((nwin, nsub), np.nan, dtype=np.float32)
    vec_phase_cos = np.full((nwin, nsub), np.nan, dtype=np.float32)
    vec_phase_sin = np.full((nwin, nsub), np.nan, dtype=np.float32)
    valid = np.zeros((nwin,), dtype=bool)

    arr = {
        'radar_index': np.arange(nwin, dtype=np.int64),
        'radar_stamp_ns': np.zeros((nwin,), dtype=np.int64),
        'radar_stamp_s': np.full((nwin,), np.nan, dtype=np.float64),
        'radar_detected': np.zeros((nwin,), dtype=bool),
        'radar_confidence': np.full((nwin,), np.nan, dtype=np.float64),
        'radar_depth_mm': np.full((nwin,), np.nan, dtype=np.float64),
        'radar_infer_ms': np.full((nwin,), np.nan, dtype=np.float64),
        'csi_frames': np.zeros((nwin,), dtype=np.int64),
        'csi_rssi_mean': np.full((nwin,), np.nan, dtype=np.float64),
        'csi_rssi_std': np.full((nwin,), np.nan, dtype=np.float64),
        'csi_rssi_min': np.full((nwin,), np.nan, dtype=np.float64),
        'csi_rssi_max': np.full((nwin,), np.nan, dtype=np.float64),
        'csi_amp_mean': np.full((nwin,), np.nan, dtype=np.float64),
        'csi_frame_amp_mean': np.full((nwin,), np.nan, dtype=np.float64),
        'csi_frame_amp_std': np.full((nwin,), np.nan, dtype=np.float64),
        'csi_subcarrier_time_std_mean': np.full((nwin,), np.nan, dtype=np.float64),
        'csi_active_subcarriers': np.zeros((nwin,), dtype=np.int64),
        'csi_last_gap_ms': np.full((nwin,), np.nan, dtype=np.float64),
        'csi_span_ms': np.full((nwin,), np.nan, dtype=np.float64),
        'csi_phase_resultant_mean': np.full((nwin,), np.nan, dtype=np.float64),
    }

    for idx, msg in enumerate(radar_raw):
        stamp_ns = int(msg.header.stamp.sec * 10 ** 9 + msg.header.stamp.nanosec)
        debug = parse_debug(msg.debug_json)
        row = {
            'radar_index': idx,
            'radar_stamp_ns': stamp_ns,
            'radar_stamp_s': round(stamp_ns / 1e9, 6),
            'radar_detected': bool(msg.detected),
            'radar_confidence': finite_or_none(msg.confidence),
            'radar_depth_mm': finite_or_none(msg.depth_mm),
            'radar_infer_ms': finite_or_none(msg.infer_ms),
            'radar_publish_latency_ms': debug_number(debug, 'publish_latency_ms'),
            'radar_depth_low_mm': debug_number(debug, 'depth_low_mm'),
            'radar_depth_high_mm': debug_number(debug, 'depth_high_mm'),
            'radar_depth_confidence': debug.get('depth_confidence'),
            'csi_frames': 0,
            'csi_rssi_mean': None, 'csi_rssi_std': None,
            'csi_rssi_min': None, 'csi_rssi_max': None,
            'csi_amp_mean': None, 'csi_frame_amp_mean': None,
            'csi_frame_amp_std': None,
            'csi_subcarrier_time_std_mean': None,
            'csi_active_subcarriers': None,
            'csi_last_gap_ms': None, 'csi_span_ms': None,
            'csi_phase_resultant_mean': None,
        }
        arr['radar_stamp_ns'][idx] = stamp_ns
        arr['radar_stamp_s'][idx] = stamp_ns / 1e9
        arr['radar_detected'][idx] = bool(msg.detected)
        if row['radar_confidence'] is not None:
            arr['radar_confidence'][idx] = row['radar_confidence']
        if row['radar_depth_mm'] is not None:
            arr['radar_depth_mm'][idx] = row['radar_depth_mm']
        if row['radar_infer_ms'] is not None:
            arr['radar_infer_ms'][idx] = row['radar_infer_ms']

        lo, hi = window_indices(csi_stamps, stamp_ns, window_s)
        n = hi - lo
        row['csi_frames'] = n
        arr['csi_frames'][idx] = n
        if n > 0:
            block = amps[lo:hi]
            phase_block = phases[lo:hi]
            frame_amp = block.mean(axis=1)
            sc_mean = block.mean(axis=0)
            sc_std = block.std(axis=0)
            cos_mean = np.cos(phase_block).mean(axis=0)
            sin_mean = np.sin(phase_block).mean(axis=0)
            resultant = np.hypot(cos_mean, sin_mean)
            rssi_stats = basic_stats(csi_rssi[lo:hi])
            gap_ms = (stamp_ns - csi_stamps[hi - 1]) / 1e6
            span_ms = (csi_stamps[hi - 1] - csi_stamps[lo]) / 1e6
            vals = {
                'csi_frames': n,
                'csi_rssi_mean': round(rssi_stats['mean'], 3),
                'csi_rssi_std': round(rssi_stats['std'], 3),
                'csi_rssi_min': rssi_stats['min'],
                'csi_rssi_max': rssi_stats['max'],
                'csi_amp_mean': round(float(block.mean()), 4),
                'csi_frame_amp_mean': round(float(frame_amp.mean()), 4),
                'csi_frame_amp_std': round(float(frame_amp.std()), 4),
                'csi_subcarrier_time_std_mean': round(float(sc_std.mean()), 4),
                'csi_active_subcarriers': int((sc_mean > 1.0).sum()),
                'csi_last_gap_ms': round(gap_ms, 3),
                'csi_span_ms': round(span_ms, 3),
                'csi_phase_resultant_mean': round(float(resultant.mean()), 4),
            }
            row.update(vals)
            for key, value in vals.items():
                arr[key][idx] = value
            vec_amp[idx, :] = sc_mean
            vec_amp_std[idx, :] = sc_std
            vec_phase_cos[idx, :] = cos_mean
            vec_phase_sin[idx, :] = sin_mean
            valid[idx] = True
        scalar_rows.append(row)

    os.makedirs(out_dir, exist_ok=True)
    csv_path = os.path.join(out_dir, 'csi_radar_features.csv')
    with open(csv_path, 'w', newline='', encoding='utf-8') as fh:
        writer = csv.DictWriter(fh, fieldnames=SCALAR_HEADER, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(scalar_rows)

    npz_path = os.path.join(out_dir, 'csi_radar_features.npz')
    np.savez_compressed(
        npz_path,
        valid_mask=valid,
        csi_amp_vec=vec_amp,
        csi_amp_time_std_vec=vec_amp_std,
        csi_phase_cos_vec=vec_phase_cos,
        csi_phase_sin_vec=vec_phase_sin,
        **arr)

    summary = {
        'bag': os.path.basename(os.path.normpath(bag_path)),
        'window_s': window_s,
        'radar_messages': nwin,
        'csi_messages': len(csi_stamps),
        'subcarriers': int(nsub),
        'windows_with_csi': int(valid.sum()),
        'windows_without_csi': int(nwin - valid.sum()),
        'vector_shapes': {
            'csi_amp_vec': list(vec_amp.shape),
            'csi_amp_time_std_vec': list(vec_amp_std.shape),
            'csi_phase_cos_vec': list(vec_phase_cos.shape),
            'csi_phase_sin_vec': list(vec_phase_sin.shape),
        },
        'csi_frames_per_window': basic_stats([int(x) for x in arr['csi_frames']]),
    }
    summary_path = os.path.join(out_dir, 'features_summary.json')
    with open(summary_path, 'w', encoding='utf-8') as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2)
    return summary, csv_path, npz_path, summary_path


def main():
    ap = argparse.ArgumentParser(description='提取 CSI 窗口特征向量（NPZ + CSV）')
    ap.add_argument('bag', help='rosbag 目录（容器内路径）')
    ap.add_argument('--out-dir', default='/root/ros2_ws/csi_radar_features')
    ap.add_argument('--window', type=float, default=2.56)
    args = ap.parse_args()
    summary, csv_path, npz_path, summary_path = _extract(args.bag, args.out_dir, args.window)
    print('csi_radar_features: radar=%d csi=%d windows_with_csi=%d subcarriers=%d'
          % (summary['radar_messages'], summary['csi_messages'],
             summary['windows_with_csi'], summary['subcarriers']))
    print('outputs: %s %s %s' % (csv_path, npz_path, summary_path))


if __name__ == '__main__':
    main()
