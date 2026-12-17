#!/usr/bin/env python3
"""离线分析 csi_export 导出的 CSV：子载波幅度/相位统计 + PNG 曲线。

用法（PC，需要 numpy + matplotlib）：
  python scripts/csi_analyze.py csi_export.csv --out-dir out/csi_analysis_sample

输出：
  summary.json
  overview.png
  subcarrier_amp_heatmap.png
  subcarrier_profile.png
"""
import argparse
import csv
import json
import math
import time
from pathlib import Path

import numpy as np

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402


def _to_amp_phase(hexstr):
    raw = bytes.fromhex(hexstr or '')
    vals = np.frombuffer(raw, dtype=np.int8).astype(np.float32)
    n = (len(vals) // 2) * 2
    imag = vals[0:n:2]
    real = vals[1:n:2]
    return np.hypot(real, imag), np.arctan2(imag, real)


def load_csv(path):
    with open(path, 'r', encoding='utf-8', newline='') as fh:
        rows = list(csv.DictReader(fh))
    if not rows:
        raise ValueError('CSV 为空：%s' % path)

    parsed = [_to_amp_phase(r.get('csi_hex', '')) for r in rows]
    nsub = max((len(a) for a, _ in parsed), default=0)
    if nsub == 0:
        raise ValueError('CSV 中没有可用 csi_hex')

    n = len(rows)
    amp = np.zeros((n, nsub), dtype=np.float32)
    phase = np.zeros((n, nsub), dtype=np.float32)
    for i, (a, p) in enumerate(parsed):
        k = len(a)
        amp[i, :k] = a
        phase[i, :k] = p

    recv_ns = np.array([int(r.get('recv_ns') or 0) for r in rows], dtype=np.int64)
    stamp_ns = np.array([int(r.get('stamp_ns') or 0) for r in rows], dtype=np.int64)
    # 原始记录时刻用 header stamp（回放时 recv_ns 是回放墙钟，会随倍速变化）
    use_stamp = bool(np.any(stamp_ns > 0))
    time_ns = stamp_ns if use_stamp else recv_ns
    rssi = np.array([int(r.get('rssi') or 0) for r in rows], dtype=np.float32)
    seq = np.array([int(r.get('device_seq') or 0) for r in rows], dtype=np.int64)
    lens = sorted(set(int(r.get('csi_len') or 0) for r in rows))
    return {
        'n': n, 'nsub': nsub, 'amp': amp, 'phase': phase,
        'time_ns': time_ns, 'time_source': 'stamp_ns' if use_stamp else 'recv_ns',
        'rssi': rssi, 'seq': seq, 'csi_lengths': lens,
    }


def analyze(data):
    n = data['n']
    amp = data['amp']
    phase = data['phase']
    rssi = data['rssi']
    t = (data['time_ns'] - data['time_ns'][0]).astype(np.float64) / 1e9
    duration = float(t[-1]) if n > 1 else 0.0
    rate_hz = (n - 1) / duration if duration > 0 else 0.0

    seq = data['seq']
    if n > 1:
        diffs = (seq[1:] - seq[:-1]) & 0xFFFFFFFF
        gaps = diffs != 1
        gap_count = int(gaps.sum())
        dropped = int(((diffs[gaps] - 1) & 0xFFFFFFFF).sum())
    else:
        gap_count = 0
        dropped = 0

    frame_amp_mean = amp.mean(axis=1)
    sc_mean = amp.mean(axis=0)
    sc_std = amp.std(axis=0)
    sc_cv = sc_std / np.maximum(sc_mean, 1e-9)
    cos_mean = np.cos(phase).mean(axis=0)
    sin_mean = np.sin(phase).mean(axis=0)
    resultant = np.clip(np.hypot(cos_mean, sin_mean), 1e-12, 1.0)
    sc_phase_std = np.sqrt(-2.0 * np.log(resultant)) * 180.0 / math.pi

    active = sc_mean > 1.0
    active_idx = np.where(active)[0]

    def _round(x):
        return round(float(x), 4)

    stable = []
    order = active_idx[np.argsort(sc_cv[active_idx])] if len(active_idx) else []
    for idx in list(order[:10]):
        stable.append({
            'subcarrier': int(idx),
            'mean_amp': _round(sc_mean[idx]),
            'std_amp': _round(sc_std[idx]),
            'cv_percent': _round(sc_cv[idx] * 100.0),
            'phase_std_deg': _round(sc_phase_std[idx]),
        })

    summary = {
        'generated_utc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'frames': int(n),
        'time_source': data['time_source'],
        'duration_s': _round(duration),
        'rate_hz': _round(rate_hz),
        'csi_lengths': data['csi_lengths'],
        'subcarriers': int(data['nsub']),
        'seq_gaps': gap_count,
        'seq_dropped_est': dropped,
        'rssi': {
            'mean': _round(np.mean(rssi)),
            'std': _round(np.std(rssi)),
            'min': int(np.min(rssi)),
            'max': int(np.max(rssi)),
        },
        'amp': {
            'frame_mean': _round(np.mean(frame_amp_mean)),
            'frame_std': _round(np.std(frame_amp_mean)),
            'all_mean': _round(np.mean(amp)),
            'all_std': _round(np.std(amp)),
        },
        'subcarrier_counts': {
            'mean_gt_0.5': int((sc_mean > 0.5).sum()),
            'mean_gt_1.0': int(len(active_idx)),
            'mean_gt_2.0': int((sc_mean > 2.0).sum()),
            'mean_le_1.0': int((~active).sum()),
        },
        'active_subcarrier_range': (
            [int(active_idx[0]), int(active_idx[-1])] if len(active_idx) else []
        ),
        'stable_subcarriers_top10': stable,
    }
    return summary, {
        't': t, 'duration': duration, 'rssi': rssi,
        'frame_amp_mean': frame_amp_mean, 'dt_ms': np.diff(t) * 1000.0,
        'amp': amp, 'sc_mean': sc_mean, 'sc_cv': sc_cv,
        'sc_phase_std': sc_phase_std, 'active_idx': active_idx,
    }


def make_plots(aux, out_dir):
    t = aux['t']
    fig, axes = plt.subplots(3, 1, figsize=(11, 8), sharex=True)
    axes[0].plot(t, aux['rssi'], color='#f97316', linewidth=0.8)
    axes[0].set_ylabel('RSSI (dBm)')
    axes[0].set_title('CSI overview')
    axes[0].grid(alpha=0.3)
    axes[1].plot(t, aux['frame_amp_mean'], color='#06b6d4', linewidth=0.8)
    axes[1].set_ylabel('Mean amplitude')
    axes[1].grid(alpha=0.3)
    if len(aux['dt_ms']):
        axes[2].plot(t[1:], aux['dt_ms'], color='#22c55e', linewidth=0.6)
    axes[2].set_ylabel('Inter-frame dt (ms)')
    axes[2].set_xlabel('time (s)')
    axes[2].grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(out_dir / 'overview.png', dpi=110)
    plt.close(fig)

    amp = aux['amp']
    n = amp.shape[0]
    max_cols = 1200
    if n > max_cols:
        block = int(math.ceil(n / max_cols))
        usable = (n // block) * block
        ds = amp[:usable].reshape(usable // block, block, amp.shape[1]).mean(axis=1)
    else:
        ds = amp
    fig, ax = plt.subplots(figsize=(11, 5))
    im = ax.imshow(ds.T, aspect='auto', origin='lower',
                   extent=[0, aux['duration'], 0, amp.shape[1]],
                   cmap='viridis')
    ax.set_xlabel('time (s)')
    ax.set_ylabel('subcarrier index')
    ax.set_title('CSI amplitude (time-averaged columns: %d)' % ds.shape[0])
    fig.colorbar(im, ax=ax, label='amplitude')
    fig.tight_layout()
    fig.savefig(out_dir / 'subcarrier_amp_heatmap.png', dpi=110)
    plt.close(fig)

    sc = np.arange(len(aux['sc_mean']))
    active = set(int(i) for i in aux['active_idx'])
    fig, axes = plt.subplots(2, 1, figsize=(11, 7), sharex=True)
    axes[0].plot(sc, aux['sc_mean'], color='#06b6d4', linewidth=0.9)
    axes[0].set_ylabel('mean amplitude')
    axes[0].set_title('Per-subcarrier profile (active: mean amp > 1.0, %d/%d)'
                      % (len(active), len(sc)))
    axes[0].grid(alpha=0.3)
    cvs = [aux['sc_cv'][i] * 100.0 if int(i) in active else np.nan for i in sc]
    axes[1].plot(sc, cvs, color='#a855f7', linewidth=0.8)
    axes[1].set_ylabel('CV (%)')
    axes[1].set_xlabel('subcarrier index')
    axes[1].grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(out_dir / 'subcarrier_profile.png', dpi=110)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description='离线分析 csi_export CSV')
    ap.add_argument('csv', help='csi_export 生成的 CSV 路径')
    ap.add_argument('--out-dir', default='out/csi_analysis',
                    help='输出目录（默认 out/csi_analysis）')
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    data = load_csv(args.csv)
    summary, aux = analyze(data)
    (out_dir / 'summary.json').write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    make_plots(aux, out_dir)

    print('frames=%d duration=%.2fs rate=%.2fHz rssi_mean=%.1f dBm '
          'active_subcarriers=%d/%d seq_gaps=%d dropped=%d' % (
              summary['frames'], summary['duration_s'], summary['rate_hz'],
              summary['rssi']['mean'],
              summary['subcarrier_counts']['mean_gt_1.0'],
              summary['subcarriers'],
              summary['seq_gaps'], summary['seq_dropped_est']))
    print('outputs:', out_dir / 'summary.json', out_dir / 'overview.png',
          out_dir / 'subcarrier_amp_heatmap.png',
          out_dir / 'subcarrier_profile.png')


if __name__ == '__main__':
    main()
