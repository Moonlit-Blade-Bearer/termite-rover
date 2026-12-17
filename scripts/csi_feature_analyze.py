#!/usr/bin/env python3
"""离线分析 csi_radar_features.npz：子载波幅度 PCA + 与毫米波字段的相关性 + 图表。

用法（PC，需要 numpy + matplotlib）：
  python scripts/csi_feature_analyze.py csi_radar_features.npz --out-dir out/csi_feature_analysis_20261218
"""
import argparse
import json
import math
from pathlib import Path

import numpy as np

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402


SCALAR_FEATURES = [
    'csi_rssi_mean', 'csi_rssi_std', 'csi_amp_mean', 'csi_frame_amp_mean',
    'csi_frame_amp_std', 'csi_subcarrier_time_std_mean',
    'csi_active_subcarriers', 'csi_phase_resultant_mean',
    'csi_last_gap_ms', 'csi_span_ms',
]

TARGET_FIELDS = ['radar_confidence', 'radar_depth_mm', 'radar_infer_ms']


def _clean(v):
    if v is None:
        return None
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    if math.isnan(v) or math.isinf(v):
        return None
    return round(v, 6)


def _pearson(x, y):
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    ok = np.isfinite(x) & np.isfinite(y)
    if ok.sum() < 3:
        return None
    x = x[ok]
    y = y[ok]
    if np.std(x) < 1e-12 or np.std(y) < 1e-12:
        return None
    return float(np.corrcoef(x, y)[0, 1])


def _pca_amplitude(amp):
    # amp: (n_windows, n_subcarriers)；按子载波 z-score 后做 SVD
    mu = amp.mean(axis=0)
    sd = amp.std(axis=0)
    sd[sd < 1e-9] = 1.0
    z = (amp - mu) / sd
    u, s, vt = np.linalg.svd(z, full_matrices=False)
    energy = s * s
    total = float(energy.sum()) if len(energy) else 0.0
    ratio = (energy / total) if total > 0 else np.zeros_like(energy)
    scores = u * s
    return scores[:, :5], ratio[:5], vt[:5], mu, sd


def analyze(npz_path, out_dir):
    data = np.load(npz_path, allow_pickle=False)
    valid = np.asarray(data['valid_mask'], dtype=bool)
    n_total = int(len(valid))
    n_valid = int(valid.sum())
    nsub = int(data['csi_amp_vec'].shape[1])
    t_all = (np.asarray(data['radar_stamp_ns'], dtype=np.float64)
             - float(data['radar_stamp_ns'][0])) / 1e9

    feat = {}
    for key in SCALAR_FEATURES:
        if key in data:
            feat[key] = np.asarray(data[key], dtype=np.float64)[valid]
    scores, ratio, loadings, mu, sd = _pca_amplitude(
        np.asarray(data['csi_amp_vec'], dtype=np.float64)[valid])
    for i in range(scores.shape[1]):
        feat['amp_pc%d' % (i + 1)] = scores[:, i]

    targets = {}
    for key in TARGET_FIELDS:
        targets[key] = np.asarray(data[key], dtype=np.float64)[valid]
    targets['window_index'] = np.arange(n_total, dtype=np.float64)[valid]
    targets['time_s'] = t_all[valid]

    corr = {}
    for tname, tvals in targets.items():
        corr[tname] = {fname: _clean(_pearson(fvec, tvals))
                       for fname, fvec in feat.items()}

    def _ranked(target):
        items = [(k, v) for k, v in corr[target].items() if v is not None]
        items.sort(key=lambda kv: abs(kv[1]), reverse=True)
        return [{'feature': k, 'pearson_r': v} for k, v in items[:8]]

    summary = {
        'npz': str(npz_path),
        'windows_total': n_total,
        'windows_valid': n_valid,
        'subcarriers': nsub,
        'pca_amplitude_explained_variance_ratio': [_clean(x) for x in ratio],
        'pca_amplitude_cumulative': _clean(float(np.cumsum(ratio)[-1])),
        'scalar_feature_mean': {
            k: _clean(np.nanmean(v)) for k, v in feat.items() if not k.startswith('amp_pc')
        },
        'correlations': {
            t: {k: _clean(v) for k, v in d.items()} for t, d in corr.items()
        },
        'top_correlations': {t: _ranked(t) for t in TARGET_FIELDS},
        'notes': ('5 分钟静止基线数据（无移动/遮挡）；相关性仅作探索，'
                  '不能代表动态场景下的因果或预测能力。'),
    }
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / 'feature_summary.json').write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')

    # ---- 图 1：CSI 特征 vs 毫米波置信度散点 ----
    fig, axes = plt.subplots(2, 2, figsize=(10, 7))
    conf = targets['radar_confidence']
    depth = targets['radar_depth_mm']
    plot_feats = ['csi_rssi_mean', 'csi_amp_mean', 'amp_pc1', 'amp_pc2']
    for ax, fname in zip(axes.flat, plot_feats):
        fv = feat[fname]
        sc = ax.scatter(fv, conf, c=depth, cmap='viridis', s=12, alpha=0.8)
        r = _pearson(fv, conf)
        ax.set_xlabel(fname)
        ax.set_ylabel('radar confidence')
        ax.set_title('%s vs confidence (r=%s)' % (
            fname, 'NA' if r is None else '%.3f' % r), fontsize=9)
        ax.grid(alpha=0.3)
    cbar_ax = fig.add_axes([0.90, 0.15, 0.02, 0.70])
    fig.colorbar(sc, cax=cbar_ax, label='radar depth (mm)')
    fig.subplots_adjust(left=0.08, right=0.86, top=0.94, bottom=0.08,
                        hspace=0.35, wspace=0.28)
    fig.savefig(out / 'feature_scatter.png', dpi=110)
    plt.close(fig)

    # ---- 图 2：时间序列（雷达 + CSI 标量 + PCA） ----
    t = targets['time_s']
    fig, axes = plt.subplots(3, 2, figsize=(11, 8), sharex=True)
    axes[0, 0].plot(t, conf, color='#ef4444', linewidth=0.8)
    axes[0, 0].set_ylabel('radar confidence')
    axes[0, 1].plot(t, depth, color='#f59e0b', linewidth=0.8)
    axes[0, 1].set_ylabel('radar depth (mm)')
    axes[1, 0].plot(t, feat['csi_rssi_mean'], color='#06b6d4', linewidth=0.8)
    axes[1, 0].set_ylabel('CSI RSSI mean (dBm)')
    axes[1, 1].plot(t, feat['csi_amp_mean'], color='#22c55e', linewidth=0.8)
    axes[1, 1].set_ylabel('CSI amp mean')
    axes[2, 0].plot(t, feat['amp_pc1'], color='#8b5cf6', linewidth=0.8)
    axes[2, 0].set_ylabel('amp PC1')
    axes[2, 0].set_xlabel('time (s)')
    axes[2, 1].plot(t, feat['amp_pc2'], color='#ec4899', linewidth=0.8)
    axes[2, 1].set_ylabel('amp PC2')
    axes[2, 1].set_xlabel('time (s)')
    for ax in axes.flat:
        ax.grid(alpha=0.3)
    fig.suptitle('Radar vs CSI window features (5 min static baseline, n=%d)' % n_valid)
    fig.tight_layout()
    fig.savefig(out / 'feature_timeseries.png', dpi=110)
    plt.close(fig)

    return summary


def main():
    ap = argparse.ArgumentParser(description='分析 CSI-雷达窗口特征 NPZ')
    ap.add_argument('npz', help='csi_radar_features.npz')
    ap.add_argument('--out-dir', default='out/csi_feature_analysis')
    args = ap.parse_args()
    summary = analyze(args.npz, args.out_dir)
    print('windows_valid=%d/%d subcarriers=%d pca_cum=%.3f' % (
        summary['windows_valid'], summary['windows_total'],
        summary['subcarriers'], summary['pca_amplitude_cumulative']))
    for target in TARGET_FIELDS:
        top = summary['top_correlations'][target][:3]
        print('%s top: %s' % (
            target, ', '.join('%s=%.3f' % (x['feature'], x['pearson_r'])
                              for x in top if x['pearson_r'] is not None)))
    print('outputs:', Path(args.out_dir))


if __name__ == '__main__':
    main()
