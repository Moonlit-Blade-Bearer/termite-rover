#!/usr/bin/env python3
"""从 rosbag 直接读取 /wifi/csi 与 /termite/detection，做离线窗口对齐。

用法（容器内，隔离 domain 不需要播放）：
  ros2 run termite_bringup csi_radar_align /root/ros2_ws/bags/map_xxx \
      --out-dir /root/ros2_ws/csi_radar_align --window 2.56

输出：
  aligned_windows.csv   每个毫米波检测消息一行，附带其前 2.56s 的 CSI 统计
  summary.json          总览/窗口 CSI 帧数/时间对齐偏差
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
    ALIGN_HEADER,
    basic_stats,
    debug_number,
    finite_or_none,
    parse_debug,
    window_indices,
)

CSI_TOPIC = '/wifi/csi'
RADAR_TOPIC = '/termite/detection'


def _load_bag(bag_path):
    reader = rosbag2_py.SequentialReader()
    reader.open(
        rosbag2_py.StorageOptions(uri=bag_path, storage_id='sqlite3'),
        rosbag2_py.ConverterOptions(
            input_serialization_format='cdr',
            output_serialization_format='cdr'))
    topic_types = {t.name: t.type for t in reader.get_all_topics_and_types()}
    if CSI_TOPIC not in topic_types:
        raise RuntimeError('bag 中没有 %s' % CSI_TOPIC)
    if RADAR_TOPIC not in topic_types:
        raise RuntimeError('bag 中没有 %s' % RADAR_TOPIC)
    csi_cls = get_message(topic_types[CSI_TOPIC])
    radar_cls = get_message(topic_types[RADAR_TOPIC])

    csi_stamps = []
    csi_rssi = []
    csi_amps = []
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
            if nsub is None:
                nsub = len(amp)
            elif len(amp) != nsub:
                # 长度异常帧跳过，保证矩阵可对齐
                continue
            csi_stamps.append(msg.header.stamp.sec * 10 ** 9 + msg.header.stamp.nanosec)
            csi_rssi.append(int(msg.rssi))
            csi_amps.append(amp)
        elif topic == RADAR_TOPIC:
            msg = deserialize_message(raw, radar_cls)
            radar_raw.append(msg)

    if nsub is None:
        raise RuntimeError('bag 中没有可解析的 /wifi/csi 帧')
    # 防御：bag 若乱序则按时间戳排序（正常录包已升序）
    if any(csi_stamps[i] < csi_stamps[i - 1] for i in range(1, len(csi_stamps))):
        order = sorted(range(len(csi_stamps)), key=lambda i: csi_stamps[i])
        csi_stamps = [csi_stamps[i] for i in order]
        csi_rssi = [csi_rssi[i] for i in order]
        csi_amps = [csi_amps[i] for i in order]
    amps = np.stack(csi_amps) if csi_amps else np.zeros((0, nsub), dtype=np.float32)
    return csi_stamps, csi_rssi, amps, radar_raw


def _align(bag_path, out_dir, window_s):
    csi_stamps, csi_rssi, amps, radar_raw = _load_bag(bag_path)
    rows = []
    for idx, msg in enumerate(radar_raw):
        stamp_ns = int(msg.header.stamp.sec * 10 ** 9 + msg.header.stamp.nanosec)
        debug = parse_debug(msg.debug_json)
        row = {
            'radar_index': idx,
            'radar_stamp_ns': stamp_ns,
            'radar_stamp_s': round(stamp_ns / 1e9, 6),
            'radar_valid': bool(msg.valid),
            'radar_detected': bool(msg.detected),
            'radar_confidence': finite_or_none(msg.confidence),
            'radar_depth_mm': finite_or_none(msg.depth_mm),
            'radar_infer_ms': finite_or_none(msg.infer_ms),
            'radar_source': msg.source,
            'radar_publish_latency_ms': debug_number(debug, 'publish_latency_ms'),
            'radar_depth_low_mm': debug_number(debug, 'depth_low_mm'),
            'radar_depth_high_mm': debug_number(debug, 'depth_high_mm'),
            'radar_depth_confidence': debug.get('depth_confidence'),
        }
        lo, hi = window_indices(csi_stamps, stamp_ns, window_s)
        n = hi - lo
        row.update({
            'csi_frames': n,
            'csi_rssi_mean': None, 'csi_rssi_std': None,
            'csi_rssi_min': None, 'csi_rssi_max': None,
            'csi_amp_mean': None, 'csi_frame_amp_mean': None,
            'csi_frame_amp_std': None,
            'csi_subcarrier_time_std_mean': None,
            'csi_active_subcarriers': None,
            'csi_last_gap_ms': None, 'csi_span_ms': None,
        })
        if n > 0:
            block = amps[lo:hi]
            frame_amp = block.mean(axis=1)
            sc_mean = block.mean(axis=0)
            sc_std = block.std(axis=0)
            rssi_stats = basic_stats(csi_rssi[lo:hi])
            row.update({
                'csi_rssi_mean': round(rssi_stats['mean'], 3),
                'csi_rssi_std': round(rssi_stats['std'], 3),
                'csi_rssi_min': rssi_stats['min'],
                'csi_rssi_max': rssi_stats['max'],
                'csi_amp_mean': round(float(block.mean()), 3),
                'csi_frame_amp_mean': round(float(frame_amp.mean()), 3),
                'csi_frame_amp_std': round(float(frame_amp.std()), 3),
                'csi_subcarrier_time_std_mean': round(float(sc_std.mean()), 3),
                'csi_active_subcarriers': int((sc_mean > 1.0).sum()),
                'csi_last_gap_ms': round((stamp_ns - csi_stamps[hi - 1]) / 1e6, 3),
                'csi_span_ms': round((csi_stamps[hi - 1] - csi_stamps[lo]) / 1e6, 3),
            })
        rows.append(row)

    os.makedirs(out_dir, exist_ok=True)
    csv_path = os.path.join(out_dir, 'aligned_windows.csv')
    with open(csv_path, 'w', newline='', encoding='utf-8') as fh:
        writer = csv.DictWriter(fh, fieldnames=ALIGN_HEADER, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(rows)

    csi_counts = [r['csi_frames'] for r in rows]
    with_csi = [r for r in rows if r['csi_frames'] > 0]
    summary = {
        'bag': os.path.basename(os.path.normpath(bag_path)),
        'window_s': window_s,
        'radar_messages': len(rows),
        'csi_messages': len(csi_stamps),
        'subcarriers': int(amps.shape[1]) if amps.ndim == 2 else 0,
        'windows_with_csi': len(with_csi),
        'windows_without_csi': len(rows) - len(with_csi),
        'csi_frames_per_window': basic_stats(csi_counts),
        'radar_stamp_range_s': (
            [round(min(r['radar_stamp_s'] for r in rows), 3),
             round(max(r['radar_stamp_s'] for r in rows), 3)] if rows else []),
        'csi_stamp_range_s': (
            [round(csi_stamps[0] / 1e9, 3), round(csi_stamps[-1] / 1e9, 3)]
            if csi_stamps else []),
        'radar_detected_true': sum(1 for r in rows if r['radar_detected']),
        'radar_confidence': basic_stats(
            [r['radar_confidence'] for r in rows if r['radar_confidence'] is not None]),
        'radar_depth_mm': basic_stats(
            [r['radar_depth_mm'] for r in rows if r['radar_depth_mm'] is not None]),
        'csi_rssi_mean': basic_stats(
            [r['csi_rssi_mean'] for r in with_csi]),
        'csi_amp_mean': basic_stats(
            [r['csi_amp_mean'] for r in with_csi]),
        'csi_last_gap_ms': basic_stats(
            [r['csi_last_gap_ms'] for r in with_csi]),
        'csi_span_ms': basic_stats(
            [r['csi_span_ms'] for r in with_csi]),
    }
    summary_path = os.path.join(out_dir, 'summary.json')
    with open(summary_path, 'w', encoding='utf-8') as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2)
    return summary, csv_path, summary_path


def main():
    ap = argparse.ArgumentParser(description='离线对齐 /wifi/csi 与 /termite/detection')
    ap.add_argument('bag', help='rosbag 目录（容器内路径）')
    ap.add_argument('--out-dir', default='/root/ros2_ws/csi_radar_align')
    ap.add_argument('--window', type=float, default=2.56,
                    help='每个雷达消息向前取的 CSI 窗口秒数（默认 2.56s）')
    args = ap.parse_args()
    summary, csv_path, summary_path = _align(args.bag, args.out_dir, args.window)
    print('csi_radar_align: radar=%d csi=%d windows_with_csi=%d frames/window=%s '
          'last_gap_ms=%s' % (
              summary['radar_messages'], summary['csi_messages'],
              summary['windows_with_csi'],
              summary['csi_frames_per_window'], summary['csi_last_gap_ms']))
    print('outputs: %s %s' % (csv_path, summary_path))


if __name__ == '__main__':
    main()
