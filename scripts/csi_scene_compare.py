#!/usr/bin/env python3
"""汇总多组 CSI 场景实验结果：对比表（MD/CSV/JSON）+ 图（PNG）。

场景目录约定（out/csi_scenes/<label>/，由 scripts/csi_scene_pipeline.py 生成）：
  meta.json
  csi_export.csv
  csi_analysis/summary.json
  csi_feature_analysis/feature_summary.json
  csi_radar_align/summary.json
  csi_radar_features/{csi_radar_features.npz,features_summary.json}

用法（PC，需要 numpy；出图需要 matplotlib）：
  python scripts/csi_scene_compare.py --root out/csi_scenes --out-dir out/csi_scene_compare
  python scripts/csi_scene_compare.py --scene empty=out/csi_scenes/empty \
      --scene metal=out/csi_scenes/metal --baseline empty --out-dir out/csi_scene_compare
"""
import argparse
import csv
import json
import math
import time
from pathlib import Path

import numpy as np

# (key, 中文标签) —— Markdown 关键指标表的展示顺序
KEY_ROWS = [
    ('duration_s', '时长 (s)'),
    ('frames', 'CSI 帧数'),
    ('rate_hz', '速率 (Hz)'),
    ('rssi_mean', 'RSSI 均值 (dBm)'),
    ('rssi_std', 'RSSI std (dB)'),
    ('amp_frame_std', '帧平均幅度 std'),
    ('active_subcarriers', '活跃子载波数'),
    ('feat_csi_subcarrier_time_std_mean', '子载波时间 std 均值'),
    ('feat_csi_phase_resultant_mean', '相位 resultant 均值'),
    ('pca_pc1', '幅度 PCA PC1'),
    ('pca_pc2', '幅度 PCA PC2'),
    ('pca_cum5', '幅度 PCA 前5累计'),
    ('windows_valid', '有效雷达窗口数'),
    ('radar_confidence_mean', '雷达 confidence 均值'),
    ('radar_depth_mm_mean', '雷达 depth 均值 (mm)'),
    ('win_rssi_p50', '逐窗口 RSSI 中位数 (dBm)'),
    ('win_frame_amp_std_p50', '逐窗口 frame_amp_std 中位数'),
]

PERCENT_KEYS = {'pca_pc1', 'pca_pc2', 'pca_pc3', 'pca_pc4', 'pca_pc5', 'pca_cum5'}
WINDOW_SERIES = [
    ('csi_rssi_mean', 'win_rssi', 'Per-window CSI RSSI (dBm)'),
    ('csi_frame_amp_std', 'win_frame_amp_std', 'Per-window frame amp std'),
    ('csi_subcarrier_time_std_mean', 'win_subcarrier_time_std',
     'Per-window subcarrier time std mean'),
    ('csi_phase_resultant_mean', 'win_phase_resultant',
     'Per-window phase resultant mean'),
]


def _read_json(path):
    path = Path(path)
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding='utf-8-sig'))
    except Exception as exc:  # noqa: BLE001
        print('WARN: 读取 %s 失败：%s' % (path, exc))
        return None


def _dig(data, *keys):
    cur = data
    for key in keys:
        if not isinstance(cur, dict) or key not in cur:
            return None
        cur = cur[key]
    return cur


def _num(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(v) or math.isinf(v):
        return None
    return v


def _put(metrics, key, value):
    v = _num(value)
    if v is not None:
        metrics[key] = round(v, 6)


def _window_stats(npz_path):
    """从 csi_radar_features.npz 计算逐窗口分布统计，返回 (metrics, series)。"""
    metrics = {}
    series = {}
    if not Path(npz_path).is_file():
        return metrics, series
    try:
        data = np.load(str(npz_path), allow_pickle=False)
    except Exception as exc:  # noqa: BLE001
        print('WARN: 读取 %s 失败：%s' % (npz_path, exc))
        return metrics, series
    valid = np.asarray(data['valid_mask'], dtype=bool) if 'valid_mask' in data else None
    for src_key, short, _label in WINDOW_SERIES:
        if src_key not in data:
            continue
        arr = np.asarray(data[src_key], dtype=np.float64)
        if valid is not None and len(valid) == len(arr):
            arr = arr[valid]
        arr = arr[np.isfinite(arr)]
        if len(arr) == 0:
            continue
        series[short] = arr
        metrics[short + '_p50'] = round(float(np.percentile(arr, 50)), 6)
        metrics[short + '_mean'] = round(float(np.mean(arr)), 6)
        metrics[short + '_std'] = round(float(np.std(arr)), 6)
        metrics[short + '_p05'] = round(float(np.percentile(arr, 5)), 6)
        metrics[short + '_p95'] = round(float(np.percentile(arr, 95)), 6)
    return metrics, series


def load_scene(name, path):
    path = Path(path)
    meta = _read_json(path / 'meta.json') or {}
    csi = _read_json(path / 'csi_analysis' / 'summary.json')
    feat = _read_json(path / 'csi_feature_analysis' / 'feature_summary.json')
    align = _read_json(path / 'csi_radar_align' / 'summary.json')
    metrics = {}
    pca_ratios = []

    if csi:
        _put(metrics, 'duration_s', csi.get('duration_s'))
        _put(metrics, 'frames', csi.get('frames'))
        _put(metrics, 'rate_hz', csi.get('rate_hz'))
        _put(metrics, 'seq_gaps', csi.get('seq_gaps'))
        _put(metrics, 'subcarriers', csi.get('subcarriers'))
        _put(metrics, 'rssi_mean', _dig(csi, 'rssi', 'mean'))
        _put(metrics, 'rssi_std', _dig(csi, 'rssi', 'std'))
        _put(metrics, 'rssi_min', _dig(csi, 'rssi', 'min'))
        _put(metrics, 'rssi_max', _dig(csi, 'rssi', 'max'))
        _put(metrics, 'amp_frame_mean', _dig(csi, 'amp', 'frame_mean'))
        _put(metrics, 'amp_frame_std', _dig(csi, 'amp', 'frame_std'))
        _put(metrics, 'active_subcarriers',
             _dig(csi, 'subcarrier_counts', 'mean_gt_0.5'))
        stable = csi.get('stable_subcarriers_top10') or []
        if stable:
            _put(metrics, 'stable_cv_min', _dig(stable[0], 'cv_percent'))
    if feat:
        _put(metrics, 'windows_valid', feat.get('windows_valid'))
        _put(metrics, 'windows_total', feat.get('windows_total'))
        ratios = feat.get('pca_amplitude_explained_variance_ratio') or []
        pca_ratios = [float(x) for x in ratios if _num(x) is not None]
        for i, val in enumerate(pca_ratios[:5]):
            _put(metrics, 'pca_pc%d' % (i + 1), val)
        _put(metrics, 'pca_cum5', feat.get('pca_amplitude_cumulative'))
        scalar = feat.get('scalar_feature_mean') or {}
        for key in ('csi_rssi_mean', 'csi_rssi_std', 'csi_amp_mean',
                    'csi_frame_amp_std', 'csi_subcarrier_time_std_mean',
                    'csi_active_subcarriers', 'csi_phase_resultant_mean',
                    'csi_last_gap_ms', 'csi_span_ms'):
            if key in scalar:
                _put(metrics, 'feat_' + key, scalar.get(key))
    if align:
        _put(metrics, 'radar_messages', align.get('radar_messages'))
        _put(metrics, 'windows_with_csi', align.get('windows_with_csi'))
        _put(metrics, 'windows_without_csi', align.get('windows_without_csi'))
        _put(metrics, 'align_frames_per_window_mean',
             _dig(align, 'csi_frames_per_window', 'mean'))
        _put(metrics, 'align_frames_per_window_std',
             _dig(align, 'csi_frames_per_window', 'std'))
        _put(metrics, 'radar_confidence_mean',
             _dig(align, 'radar_confidence', 'mean'))
        _put(metrics, 'radar_confidence_std',
             _dig(align, 'radar_confidence', 'std'))
        _put(metrics, 'radar_depth_mm_mean',
             _dig(align, 'radar_depth_mm', 'mean'))
        _put(metrics, 'radar_depth_mm_std',
             _dig(align, 'radar_depth_mm', 'std'))
        _put(metrics, 'align_csi_rssi_mean', _dig(align, 'csi_rssi_mean', 'mean'))
        _put(metrics, 'align_csi_amp_mean', _dig(align, 'csi_amp_mean', 'mean'))
        _put(metrics, 'align_last_gap_ms_mean',
             _dig(align, 'csi_last_gap_ms', 'mean'))

    win_metrics, win_series = _window_stats(
        path / 'csi_radar_features' / 'csi_radar_features.npz')
    metrics.update(win_metrics)
    return {
        'name': name,
        'path': str(path),
        'meta': meta,
        'metrics': metrics,
        'pca_ratios': pca_ratios,
        'window_series': win_series,
    }


def discover_scenes(root):
    root = Path(root)
    if not root.is_dir():
        return []
    names = []
    for child in sorted(root.iterdir()):
        if not child.is_dir() or child.name.startswith('.'):
            continue
        markers = [
            child / 'meta.json',
            child / 'csi_analysis' / 'summary.json',
            child / 'csi_feature_analysis' / 'feature_summary.json',
            child / 'csi_radar_align' / 'summary.json',
        ]
        if any(p.is_file() for p in markers):
            names.append((child.name, child))
    return names


def _fmt_value(key, value):
    if value is None:
        return '-'
    if key in PERCENT_KEYS:
        return '%.2f%%' % (value * 100.0)
    if key in ('frames', 'radar_messages', 'windows_valid', 'windows_total',
               'windows_with_csi', 'windows_without_csi', 'active_subcarriers',
               'subcarriers', 'seq_gaps'):
        return '%d' % round(value)
    if abs(value) >= 100:
        return '%.2f' % value
    return '%.3f' % value


def _fmt_delta(key, value, base):
    if value is None or base is None:
        return '-'
    delta = value - base
    if key in PERCENT_KEYS:
        return '%+.2f pp' % (delta * 100.0)
    if abs(base) > 1e-9:
        return '%+.3f (%+.1f%%)' % (delta, delta / abs(base) * 100.0)
    return '%+.3f' % delta


def _write_markdown(scenes, baseline, out_path, generated):
    names = [s['name'] for s in scenes]
    base_scene = next((s for s in scenes if s['name'] == baseline), scenes[0])
    lines = [
        '# CSI 场景对比报告',
        '',
        '- 生成时间：%s' % generated,
        '- 基线场景：**%s**' % baseline,
        '- 场景数：%d（%s）' % (len(scenes), '、'.join(names)),
        '',
        '## 1. 场景概览',
        '',
        '| 场景 | 时长 (s) | CSI 帧数 | 速率 (Hz) | 有效雷达窗口 | 备注 |',
        '| --- | ---: | ---: | ---: | ---: | --- |',
    ]
    for s in scenes:
        m = s['metrics']
        note = str(s['meta'].get('note') or '')
        lines.append('| %s | %s | %s | %s | %s | %s |' % (
            s['name'], _fmt_value('duration_s', m.get('duration_s')),
            _fmt_value('frames', m.get('frames')),
            _fmt_value('rate_hz', m.get('rate_hz')),
            _fmt_value('windows_valid', m.get('windows_valid')),
            note.replace('|', '/')))
    lines += ['', '## 2. 关键指标对比', '',
              '| 指标 | ' + ' | '.join(names) + ' |',
              '| --- | ' + ' | '.join(['---:'] * len(names)) + ' |']
    for key, label in KEY_ROWS:
        vals = [s['metrics'].get(key) for s in scenes]
        if all(v is None for v in vals):
            continue
        lines.append('| %s | %s |' % (
            label, ' | '.join(_fmt_value(key, v) for v in vals)))
    lines += ['', '## 3. 相对基线变化（%s）' % baseline, '',
              '| 指标 | ' + ' | '.join(names) + ' |',
              '| --- | ' + ' | '.join(['---:'] * len(names)) + ' |']
    delta_rows = [
        ('rssi_mean', 'RSSI 均值 (dBm)'),
        ('amp_frame_std', '帧平均幅度 std'),
        ('feat_csi_subcarrier_time_std_mean', '子载波时间 std 均值'),
        ('active_subcarriers', '活跃子载波数'),
        ('feat_csi_phase_resultant_mean', '相位 resultant 均值'),
        ('pca_pc1', '幅度 PCA PC1'),
        ('win_frame_amp_std_p50', '逐窗口 frame_amp_std 中位数'),
        ('win_rssi_p50', '逐窗口 RSSI 中位数 (dBm)'),
    ]
    for key, label in delta_rows:
        base_val = base_scene['metrics'].get(key)
        vals = [s['metrics'].get(key) for s in scenes]
        if all(v is None for v in vals):
            continue
        cells = []
        for s in scenes:
            if s['name'] == baseline:
                cells.append('基线')
            else:
                cells.append(_fmt_delta(key, s['metrics'].get(key), base_val))
        lines.append('| %s | %s |' % (label, ' | '.join(cells)))
    lines += [
        '',
        '## 4. 说明',
        '',
        '- 指标含义与采集方法见 `docs/CSI场景对比实验.md`；'
        '逐窗口分布来自 `csi_radar_features.npz`（2.56s 窗口）。',
        '- 静止空场景与遮挡/移动场景的差异只作特征筛选依据，'
        '不能单独证明 CSI 能预测毫米波字段。',
        '- 图：`scene_compare_bars.png`、`scene_compare_pca.png`、'
        '`scene_window_boxplots.png`（若场景含 NPZ）。',
        '',
    ]
    Path(out_path).write_text('\n'.join(lines), encoding='utf-8')


def _make_plots(scenes, out_dir, baseline=None):
    try:
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt  # noqa: E402
    except Exception as exc:  # noqa: BLE001
        print('WARN: matplotlib 不可用，跳过出图：%s' % exc)
        return
    out_dir = Path(out_dir)
    names = [s['name'] for s in scenes]

    panels = [
        ('rssi_mean', 'RSSI mean (dBm)', 1.0),
        ('amp_frame_std', 'Frame amp std', 1.0),
        ('feat_csi_subcarrier_time_std_mean', 'Subcarrier time std mean', 1.0),
        ('active_subcarriers', 'Active subcarriers', 1.0),
        ('pca_pc1', 'Amp PCA PC1 (%)', 100.0),
        ('feat_csi_phase_resultant_mean', 'Phase resultant mean', 1.0),
    ]
    fig, axes = plt.subplots(2, 3, figsize=(13, 7.5))
    for ax, (key, title, scale) in zip(axes.flat, panels):
        vals = [s['metrics'].get(key) for s in scenes]
        plot_vals = [0.0 if v is None else v * scale for v in vals]
        colors = ['#2563eb' if s['name'] == baseline else '#f59e0b'
                  for s in scenes]
        bars = ax.bar(range(len(scenes)), plot_vals, color=colors)
        for bar, v in zip(bars, vals):
            if v is not None:
                ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height(),
                        ('%.2f' % (v * scale)) if scale != 1.0 or abs(v) < 100
                        else ('%.0f' % v),
                        ha='center', va='bottom', fontsize=8)
        ax.set_xticks(range(len(scenes)))
        ax.set_xticklabels(names, rotation=20, ha='right', fontsize=8)
        ax.set_title(title, fontsize=10)
        ax.grid(axis='y', alpha=0.3)
    fig.suptitle('CSI scene comparison')
    fig.tight_layout()
    fig.savefig(out_dir / 'scene_compare_bars.png', dpi=110)
    plt.close(fig)

    if any(s['pca_ratios'] for s in scenes):
        fig, ax = plt.subplots(figsize=(10, 5))
        n_pc = 5
        width = 0.8 / max(len(scenes), 1)
        for idx, s in enumerate(scenes):
            ratios = list(s['pca_ratios'])[:n_pc]
            ratios += [0.0] * (n_pc - len(ratios))
            xs = [p + (idx - (len(scenes) - 1) / 2.0) * width
                  for p in range(n_pc)]
            ax.bar(xs, [r * 100.0 for r in ratios], width=width,
                   label=s['name'])
        ax.set_xticks(range(n_pc))
        ax.set_xticklabels(['PC%d' % (i + 1) for i in range(n_pc)])
        ax.set_ylabel('Explained variance (%)')
        ax.set_title('Amplitude PCA explained variance by scene')
        ax.legend(fontsize=8)
        ax.grid(axis='y', alpha=0.3)
        fig.tight_layout()
        fig.savefig(out_dir / 'scene_compare_pca.png', dpi=110)
        plt.close(fig)

    with_series = [s for s in scenes if s['window_series']]
    if with_series:
        fig, axes = plt.subplots(2, 2, figsize=(12, 8))
        for ax, (src_key, short, title) in zip(axes.flat, WINDOW_SERIES):
            data = []
            labels = []
            for s in with_series:
                arr = s['window_series'].get(short)
                if arr is not None and len(arr) > 0:
                    data.append(arr)
                    labels.append(s['name'])
            if not data:
                ax.set_visible(False)
                continue
            try:
                ax.boxplot(data, tick_labels=labels, showfliers=False)
            except TypeError:  # matplotlib < 3.9
                ax.boxplot(data, labels=labels, showfliers=False)
            ax.set_title(title, fontsize=10)
            ax.tick_params(axis='x', rotation=20, labelsize=8)
            ax.grid(axis='y', alpha=0.3)
        fig.suptitle('Per-window feature distribution (2.56s windows)')
        fig.tight_layout()
        fig.savefig(out_dir / 'scene_window_boxplots.png', dpi=110)
        plt.close(fig)


def compare_scenes(scene_specs, out_dir, baseline=None, make_plots=True):
    """scene_specs: [(name, path), ...]；返回 summary dict。"""
    if not scene_specs:
        raise ValueError('没有可比较的场景')
    scenes = [load_scene(name, path) for name, path in scene_specs]
    names = [s['name'] for s in scenes]
    if baseline is None or baseline not in names:
        baseline = 'empty' if 'empty' in names else names[0]
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    generated = time.strftime('%Y-%m-%d %H:%M:%S')

    # 指标列顺序：先固定顺序，再补充额外 key
    order = [k for k, _ in KEY_ROWS]
    for extra in ('seq_gaps', 'subcarriers', 'rssi_min', 'rssi_max',
                  'amp_frame_mean', 'stable_cv_min', 'windows_total',
                  'radar_messages', 'windows_with_csi', 'windows_without_csi',
                  'align_frames_per_window_mean', 'align_frames_per_window_std',
                  'radar_confidence_std', 'radar_depth_mm_std',
                  'align_csi_rssi_mean', 'align_csi_amp_mean',
                  'align_last_gap_ms_mean', 'pca_pc3', 'pca_pc4', 'pca_pc5',
                  'feat_csi_rssi_mean', 'feat_csi_amp_mean',
                  'feat_csi_active_subcarriers', 'feat_csi_last_gap_ms',
                  'win_rssi_mean', 'win_rssi_std', 'win_rssi_p05',
                  'win_rssi_p95', 'win_frame_amp_std_mean',
                  'win_frame_amp_std_std', 'win_frame_amp_std_p05',
                  'win_frame_amp_std_p95', 'win_subcarrier_time_std_mean',
                  'win_subcarrier_time_std_std', 'win_subcarrier_time_std_p05',
                  'win_subcarrier_time_std_p95', 'win_phase_resultant_mean',
                  'win_phase_resultant_std', 'win_phase_resultant_p05',
                  'win_phase_resultant_p95'):
        if extra not in order:
            order.append(extra)
    present = set()
    for s in scenes:
        present.update(s['metrics'].keys())
    cols = [k for k in order if k in present] + sorted(present - set(order))

    # JSON
    payload = {
        'generated': generated,
        'baseline': baseline,
        'scenes': [{
            'name': s['name'],
            'path': s['path'],
            'meta': s['meta'],
            'metrics': s['metrics'],
            'pca_ratios': s['pca_ratios'],
        } for s in scenes],
        'metrics_order': cols,
    }
    (out_dir / 'comparison.json').write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')

    # CSV：每行一个场景
    with open(out_dir / 'comparison.csv', 'w', encoding='utf-8', newline='') as fh:
        writer = csv.writer(fh)
        writer.writerow(['scene'] + cols)
        for s in scenes:
            writer.writerow([s['name']] + [
                '' if s['metrics'].get(k) is None else s['metrics'][k]
                for k in cols])

    _write_markdown(scenes, baseline, out_dir / 'comparison.md', generated)
    if make_plots:
        _make_plots(scenes, out_dir, baseline=baseline)
    return payload


def main():
    ap = argparse.ArgumentParser(description='汇总多组 CSI 场景实验对比表/图')
    ap.add_argument('--root', default='out/csi_scenes',
                    help='场景根目录（默认 out/csi_scenes）')
    ap.add_argument('--scene', action='append', default=[],
                    metavar='NAME=PATH', help='显式指定场景（可重复）')
    ap.add_argument('--out-dir', default='out/csi_scene_compare')
    ap.add_argument('--baseline', default=None,
                    help='基线场景名（默认 empty，否则第一个）')
    ap.add_argument('--no-plots', action='store_true', help='不出图')
    args = ap.parse_args()

    if args.scene:
        specs = []
        for item in args.scene:
            if '=' not in item:
                ap.error('--scene 格式应为 NAME=PATH')
            name, path = item.split('=', 1)
            specs.append((name, Path(path)))
    else:
        specs = discover_scenes(args.root)
    if not specs:
        ap.error('没有找到场景：检查 --root 或 --scene NAME=PATH')
    payload = compare_scenes(specs, args.out_dir, baseline=args.baseline,
                             make_plots=not args.no_plots)
    print('scenes=%d baseline=%s' % (len(payload['scenes']), payload['baseline']))
    for s in payload['scenes']:
        m = s['metrics']
        print('  %-16s rssi_mean=%s amp_frame_std=%s active=%s pc1=%s' % (
            s['name'], m.get('rssi_mean'), m.get('amp_frame_std'),
            m.get('active_subcarriers'), m.get('pca_pc1')))
    print('outputs:', Path(args.out_dir))


if __name__ == '__main__':
    main()
