#!/usr/bin/env python3
"""毫米波 + Wi-Fi CSI 双模离线融合基线（只用现有静止 bag，PC 运行）。

做四件事（均为离线、可复现）：
  1) 窗口长度敏感性：1.28s / 2.56s / 5.12s（输入 csi_radar_features.npz）
  2) 子载波选择：全部 192 / 活跃子载波 / 最稳 32 子载波 / 幅度 PCA 8 维
  3) 相位处理：原始相位 cos/sin vs 相邻子载波差分相位 cos/sin
  4) 特征级融合基线：radar_only / csi_only / fusion（岭回归，按时间 70/30 切分）
     目标字段 radar_confidence / radar_depth_mm（仅作流程与基线验证；静止数据上相关性弱）

用法：
  python scripts/csi_fusion_baseline.py \
    --case 1.28=out/csi_fusion_baseline_20261221/windows/window_1.28.npz \
    --case 2.56=out/csi_feature_analysis_20261218/csi_radar_features.npz \
    --case 5.12=out/csi_fusion_baseline_20261221/windows/window_5.12.npz \
    --out-dir out/csi_fusion_baseline_20261221
"""
import argparse
import csv
import json
import math
import time
from pathlib import Path

import numpy as np

FEATURE_SETS = [
    'amp_all', 'amp_active', 'amp_stable32', 'amp_pca8',
    'time_std', 'phase_raw', 'phase_diff', 'scalar', 'combined',
]
TARGETS = ['radar_confidence', 'radar_depth_mm']
RADAR_ONLY_FEATURES = {
    'radar_confidence': ['radar_depth_mm', 'radar_infer_ms', 'radar_detected'],
    'radar_depth_mm': ['radar_confidence', 'radar_infer_ms', 'radar_detected'],
}
SCALAR_KEYS = [
    'csi_rssi_mean', 'csi_rssi_std', 'csi_frame_amp_std',
    'csi_subcarrier_time_std_mean', 'csi_active_subcarriers',
    'csi_phase_resultant_mean', 'csi_last_gap_ms', 'csi_frames',
]
ALPHA = 10.0


def _pearson(x, y):
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    ok = np.isfinite(x) & np.isfinite(y)
    if ok.sum() < 3:
        return None
    x, y = x[ok], y[ok]
    if np.std(x) < 1e-12 or np.std(y) < 1e-12:
        return None
    return float(np.corrcoef(x, y)[0, 1])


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


def _standardize(train, test):
    mu = np.mean(train, axis=0)
    sd = np.std(train, axis=0)
    sd = np.where(sd < 1e-9, 1.0, sd)
    return (train - mu) / sd, (test - mu) / sd


def ridge_fit_predict(X_train, y_train, X_test, alpha=ALPHA):
    """标准化 + 岭回归（闭式解），返回测试预测值。"""
    X_train = np.asarray(X_train, dtype=np.float64)
    X_test = np.asarray(X_test, dtype=np.float64)
    y_train = np.asarray(y_train, dtype=np.float64)
    if X_train.ndim == 1:
        X_train = X_train[:, None]
        X_test = X_test[:, None]
    Xtr, Xte = _standardize(X_train, X_test)
    y_mean = float(np.mean(y_train))
    yc = y_train - y_mean
    n_feat = Xtr.shape[1]
    reg = alpha * np.eye(n_feat)
    w = np.linalg.solve(Xtr.T @ Xtr + reg, Xtr.T @ yc)
    return Xte @ w + y_mean


def regression_metrics(y_true, y_pred):
    y_true = np.asarray(y_true, dtype=np.float64)
    y_pred = np.asarray(y_pred, dtype=np.float64)
    err = y_pred - y_true
    mae = float(np.mean(np.abs(err)))
    rmse = float(np.sqrt(np.mean(err * err)))
    ss_res = float(np.sum(err * err))
    ss_tot = float(np.sum((y_true - np.mean(y_true)) ** 2))
    r2 = None if ss_tot < 1e-12 else float(1.0 - ss_res / ss_tot)
    return {
        'mae': _clean(mae),
        'rmse': _clean(rmse),
        'r2': _clean(r2),
        'pearson_r': _clean(_pearson(y_true, y_pred)),
        'n_test': int(len(y_true)),
    }


def _pca_fit_transform(X_train, X_test, n_components):
    Xtr, Xte = _standardize(X_train, X_test)
    u, s, vt = np.linalg.svd(Xtr, full_matrices=False)
    k = max(1, min(int(n_components), len(s)))
    energy = s * s
    total = float(np.sum(energy)) or 1.0
    ratios = (energy / total)[:k]
    comps = vt[:k]
    return Xtr @ comps.T, Xte @ comps.T, [float(r) for r in ratios]


def _phase_diff_features(cos_vec, sin_vec):
    # 相邻子载波相位差 θ_k - θ_{k-1} 的 cos/sin（避免绝对相位 ±π 跳变）
    c1, c0 = cos_vec[:, 1:], cos_vec[:, :-1]
    s1, s0 = sin_vec[:, 1:], sin_vec[:, :-1]
    cos_d = c1 * c0 + s1 * s0
    sin_d = s1 * c0 - c1 * s0
    return np.concatenate([cos_d, sin_d], axis=1)


def build_csi_feature_sets(data, valid):
    """返回 {feature_set: (X_train, X_test, names)}；选择/PCA 只在 train 上拟合。"""
    amp = np.asarray(data['csi_amp_vec'], dtype=np.float64)[valid]
    amp_std = np.asarray(data['csi_amp_time_std_vec'], dtype=np.float64)[valid]
    pcos = np.asarray(data['csi_phase_cos_vec'], dtype=np.float64)[valid]
    psin = np.asarray(data['csi_phase_sin_vec'], dtype=np.float64)[valid]
    n = amp.shape[0]
    n_train = max(10, int(round(n * 0.7)))
    n_train = min(n_train, n - 3)

    def split(X):
        return X[:n_train], X[n_train:]

    out = {}
    # 全部子载波幅度
    tr, te = split(amp)
    out['amp_all'] = (tr, te, ['amp[%d]' % i for i in range(amp.shape[1])])
    # 活跃子载波（train 平均幅度 > 0.5）
    mean_train = np.mean(tr, axis=0)
    active_idx = np.where(mean_train > 0.5)[0]
    if len(active_idx) == 0:
        active_idx = np.arange(amp.shape[1])
    out['amp_active'] = (
        amp[:n_train][:, active_idx], amp[n_train:][:, active_idx],
        ['amp[%d]' % i for i in active_idx])
    # 最稳 32 子载波（train 时间 CV 最小且均值 > 0.5）
    sd = np.std(tr, axis=0)
    denom = np.where(np.abs(mean_train) > 1e-9, np.abs(mean_train), 1.0)
    cv = np.where(np.abs(mean_train) > 1e-9, sd / denom, 1e9)
    order = [i for i in np.argsort(cv) if mean_train[i] > 0.5][:32]
    if not order:
        order = list(np.argsort(cv)[:32])
    out['amp_stable32'] = (
        amp[:n_train][:, order], amp[n_train:][:, order],
        ['amp[%d]' % i for i in order])
    # 幅度 PCA 8 维（train 拟合）
    tr_p, te_p, _ = _pca_fit_transform(amp[:n_train], amp[n_train:], 8)
    out['amp_pca8'] = (tr_p, te_p, ['amp_pc%d' % (i + 1) for i in range(tr_p.shape[1])])
    # 时间 std 向量
    out['time_std'] = split(amp_std)
    out['time_std'] = (out['time_std'][0], out['time_std'][1],
                       ['amp_std[%d]' % i for i in range(amp_std.shape[1])])
    # 原始相位 cos/sin
    phase_raw = np.concatenate([pcos, psin], axis=1)
    out['phase_raw'] = (phase_raw[:n_train], phase_raw[n_train:],
                        ['phase_cos[%d]' % i for i in range(pcos.shape[1])]
                        + ['phase_sin[%d]' % i for i in range(psin.shape[1])])
    # 差分相位 cos/sin
    pdiff = _phase_diff_features(pcos, psin)
    out['phase_diff'] = (pdiff[:n_train], pdiff[n_train:],
                         ['dphase_cos[%d]' % i for i in range(pdiff.shape[1] // 2)]
                         + ['dphase_sin[%d]' % i for i in range(pdiff.shape[1] // 2)])
    # 标量特征
    scalar_cols = []
    for key in SCALAR_KEYS:
        if key in data:
            scalar_cols.append(np.asarray(data[key], dtype=np.float64)[valid])
    scalar = np.stack(scalar_cols, axis=1) if scalar_cols else np.zeros((n, 0))
    scalar_names = [k for k in SCALAR_KEYS if k in data]
    out['scalar'] = (scalar[:n_train], scalar[n_train:], scalar_names)
    # 组合：幅度 PCA8 + 时间 std PCA8 + 差分相位 PCA8 + 标量
    ts_tr, ts_te, _ = _pca_fit_transform(amp_std[:n_train], amp_std[n_train:], 8)
    pd_tr, pd_te, _ = _pca_fit_transform(pdiff[:n_train], pdiff[n_train:], 8)
    combined_tr = np.concatenate([tr_p, ts_tr, pd_tr, scalar[:n_train]], axis=1)
    combined_te = np.concatenate([te_p, ts_te, pd_te, scalar[n_train:]], axis=1)
    combined_names = (
        ['amp_pc%d' % (i + 1) for i in range(tr_p.shape[1])]
        + ['std_pc%d' % (i + 1) for i in range(ts_tr.shape[1])]
        + ['dphase_pc%d' % (i + 1) for i in range(pd_tr.shape[1])]
        + scalar_names)
    out['combined'] = (combined_tr, combined_te, combined_names)
    return out, n_train


def analyze_case(window_s, npz_path):
    data = np.load(str(npz_path), allow_pickle=False)
    valid = np.asarray(data['valid_mask'], dtype=bool)
    n_total = int(len(valid))
    valid = valid & np.isfinite(np.asarray(data['radar_confidence'], dtype=np.float64))
    amp = np.asarray(data['csi_amp_vec'], dtype=np.float64)[valid]
    amp_tr = amp[:max(10, int(round(len(amp) * 0.7)))]
    # PCA 方差比例（全部有效窗口，仅作窗口长度/降维描述）
    mu = np.mean(amp, axis=0)
    sd = np.std(amp, axis=0)
    sd = np.where(sd < 1e-9, 1.0, sd)
    z = (amp - mu) / sd
    _, s, _ = np.linalg.svd(z, full_matrices=False)
    energy = s * s
    ratios = (energy / (float(np.sum(energy)) or 1.0))[:5]
    t = (np.asarray(data['radar_stamp_ns'], dtype=np.float64)[valid]
         - float(data['radar_stamp_ns'][0])) / 1e9
    targets = {
        name: np.asarray(data[name], dtype=np.float64)[valid]
        for name in TARGETS
    }
    feature_sets, n_train = build_csi_feature_sets(data, valid)
    y_train = {k: v[:n_train] for k, v in targets.items()}
    y_test = {k: v[n_train:] for k, v in targets.items()}

    # radar_only 特征（目标不包含自身）
    radar_features = {}
    for target in TARGETS:
        cols = [np.asarray(data[k], dtype=np.float64)[valid]
                for k in RADAR_ONLY_FEATURES[target]]
        radar_features[target] = (np.stack(cols, axis=1)[:n_train],
                                  np.stack(cols, axis=1)[n_train:])

    rows = []
    # 基线：预测训练集均值
    mean_rows = {}
    for target in TARGETS:
        pred = np.full(len(y_test[target]), float(np.mean(y_train[target])))
        m = regression_metrics(y_test[target], pred)
        mean_rows[target] = m
        rows.append({
            'window_s': window_s, 'feature_set': 'mean_baseline',
            'model': 'mean_baseline', 'target': target, **m,
        })
    # radar_only
    radar_metrics = {}
    for target in TARGETS:
        xtr, xte = radar_features[target]
        pred = ridge_fit_predict(xtr, y_train[target], xte)
        m = regression_metrics(y_test[target], pred)
        radar_metrics[target] = m
        rows.append({
            'window_s': window_s, 'feature_set': 'radar_only',
            'model': 'radar_only', 'target': target, **m,
        })
    # csi_only / fusion 各特征集
    best = {t: {'r2': -1e9, 'feature_set': None, 'model': None} for t in TARGETS}
    for fset in FEATURE_SETS:
        xtr, xte, _names = feature_sets[fset]
        for target in TARGETS:
            pred_csi = ridge_fit_predict(xtr, y_train[target], xte)
            m_csi = regression_metrics(y_test[target], pred_csi)
            rows.append({
                'window_s': window_s, 'feature_set': fset,
                'model': 'csi_only', 'target': target, **m_csi,
            })
            rtr, rte = radar_features[target]
            pred_fus = ridge_fit_predict(
                np.concatenate([xtr, rtr], axis=1), y_train[target],
                np.concatenate([xte, rte], axis=1))
            m_fus = regression_metrics(y_test[target], pred_fus)
            rows.append({
                'window_s': window_s, 'feature_set': fset,
                'model': 'fusion', 'target': target, **m_fus,
            })
            for model_name, m in (('csi_only', m_csi), ('fusion', m_fus)):
                r2 = m['r2'] if m['r2'] is not None else -1e9
                if r2 > best[target]['r2']:
                    best[target] = {
                        'r2': r2, 'feature_set': fset, 'model': model_name,
                        'mae': m['mae'], 'pearson_r': m['pearson_r'],
                    }

    # 顶部相关性（标量 + 幅度 PCA + 相位差分 PCA 的代表特征）
    corr = {}
    for target in TARGETS + ['time_s']:
        y = t if target == 'time_s' else targets[target]
        top = []
        for fset in ('amp_all', 'amp_active', 'amp_stable32', 'amp_pca8',
                     'time_std', 'phase_raw', 'phase_diff', 'scalar'):
            xtr, xte, names = feature_sets[fset]
            full = np.concatenate([xtr, xte], axis=0)
            for j, name in enumerate(names):
                r = _pearson(full[:, j], y)
                if r is not None:
                    top.append((abs(r), r, fset, name))
        top.sort(key=lambda x: -x[0])
        corr[target] = [
            {'feature': '%s:%s' % (fset, name), 'pearson_r': _clean(r)}
            for _a, r, fset, name in top[:5]
        ]

    return {
        'window_s': window_s,
        'npz': str(npz_path),
        'windows_total': n_total,
        'windows_valid': int(valid.sum()),
        'n_train': int(n_train),
        'n_test': int(valid.sum() - n_train),
        'pca_explained_variance_ratio': [_clean(x) for x in ratios],
        'pca_cumulative5': _clean(float(np.sum(ratios))),
        'mean_baseline': mean_rows,
        'radar_only': radar_metrics,
        'best': best,
        'top_correlations': corr,
        'rows': rows,
        'target_stats': {
            name: {
                'mean': _clean(np.mean(vals)),
                'std': _clean(np.std(vals)),
                'min': _clean(np.min(vals)),
                'max': _clean(np.max(vals)),
            } for name, vals in targets.items()
        },
    }


def _write_markdown(cases, out_path):
    lines = [
        '# 毫米波 + Wi-Fi CSI 双模离线融合基线',
        '',
        '- 数据：12-18 5 分钟静止空场景 bag `map_20261218_014853`（235 个雷达窗口，234 个有 CSI）',
        '- 模型：特征标准化 + 岭回归（alpha=%.1f），按时间前 70%% 训练 / 后 30%% 测试' % ALPHA,
        '- 目标：`radar_confidence`、`radar_depth_mm`（仅作离线流程/基线验证；静止数据上相关性弱，不能当检测性能）',
        '',
        '## 1. 窗口长度敏感性',
        '',
        '| 窗口 (s) | 有效窗口 | 幅度 PCA PC1 | 前5累计 | confidence 最佳 (R²/MAE) | depth 最佳 (R²/MAE) |',
        '| ---: | ---: | ---: | ---: | --- | --- |',
    ]
    for c in cases:
        p = c['pca_explained_variance_ratio']
        pc1 = '%.2f%%' % (p[0] * 100.0) if p else '-'
        cum = '%.2f%%' % (c['pca_cumulative5'] * 100.0) if c['pca_cumulative5'] is not None else '-'
        bc = c['best']['radar_confidence']
        bd = c['best']['radar_depth_mm']
        def _best_txt(b):
            if b.get('feature_set') is None:
                return '-'
            return '%s/%s R²=%s MAE=%s' % (
                b['model'], b['feature_set'],
                '-' if b['r2'] is None else '%.3f' % b['r2'],
                '-' if b['mae'] is None else '%.4f' % b['mae'])
        lines.append('| %.2f | %d | %s | %s | %s | %s |' % (
            c['window_s'], c['windows_valid'], pc1, cum, _best_txt(bc), _best_txt(bd)))

    lines += ['', '## 2. 2.56s 窗口各特征集测试指标（R² / MAE）', '']
    main_case = next((c for c in cases if abs(c['window_s'] - 2.56) < 1e-6), cases[0])
    rows = [r for r in main_case['rows'] if r['feature_set'] != 'mean_baseline']
    by_key = {}
    for r in rows:
        by_key[(r['feature_set'], r['model'], r['target'])] = r
    lines += [
        '| 特征集 | 模型 | confidence R² / MAE | depth R² / MAE |',
        '| --- | --- | ---: | ---: |',
    ]
    for fset in ['radar_only'] + FEATURE_SETS:
        models = ['radar_only'] if fset == 'radar_only' else ['csi_only', 'fusion']
        for model in models:
            cells = []
            for target in TARGETS:
                r = by_key.get((fset, model, target))
                if not r:
                    cells.append('-')
                else:
                    r2 = '-' if r['r2'] is None else '%.3f' % r['r2']
                    mae = '-' if r['mae'] is None else '%.4f' % r['mae']
                    cells.append('%s / %s' % (r2, mae))
            lines.append('| %s | %s | %s | %s |' % (
                fset, model, cells[0], cells[1]))

    lines += ['', '## 3. 子载波选择 / 相位处理对比（2.56s，fusion）', '',
              '| 特征集 | confidence R² | confidence MAE | depth R² | depth MAE |',
              '| --- | ---: | ---: | ---: | ---: |']
    for fset in ['amp_all', 'amp_active', 'amp_stable32', 'amp_pca8',
                 'phase_raw', 'phase_diff', 'time_std', 'scalar', 'combined']:
        cells = []
        for target in TARGETS:
            r = by_key.get((fset, 'fusion', target), {})
            cells.append('-' if r.get('r2') is None else '%.3f' % r['r2'])
            cells.append('-' if r.get('mae') is None else '%.4f' % r['mae'])
        lines.append('| %s | %s | %s | %s | %s |' % (
            fset, cells[0], cells[1], cells[2], cells[3]))

    lines += ['', '## 4. 2.56s 顶部相关性（|r| 前 3）', '']
    for target in TARGETS + ['time_s']:
        top = main_case['top_correlations'].get(target, [])[:3]
        txt = ', '.join('%s=%+.3f' % (x['feature'], x['pearson_r'])
                        for x in top if x['pearson_r'] is not None)
        lines.append('- `%s`：%s' % (target, txt or '-'))
    lines += [
        '',
        '## 5. 结论与限制',
        '',
        '- 静止基线 5 分钟内没有遮挡/移动/白蚁目标变化，雷达字段主要反映噪声与慢漂移；'
        '所有模型 R² 较低甚至为负属预期，本结果只用于验证特征管线、切分与对比代码，不能证明融合检测能力。',
        '- 窗口长度、子载波选择与相位差分对比提供方法学基线；后续录制 `hand_move` / `wood_block` / '
        '`metal_block` 场景后，用同一脚本即可重跑对比。',
        '- 相位使用窗口内圆周均值 cos/sin（未做硬件相位校准），差分相位特征可缓解绝对相位 ±π 跳变；'
        '更严格的相位校准需要原始每帧 CSI 复数数据与共参考时钟。',
        '',
    ]
    Path(out_path).write_text('\n'.join(lines), encoding='utf-8')


def _make_plots(cases, out_dir):
    try:
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt  # noqa: E402
    except Exception as exc:  # noqa: BLE001
        print('WARN: matplotlib 不可用，跳过出图：%s' % exc)
        return
    out_dir = Path(out_dir)
    ws = [c['window_s'] for c in cases]

    fig, axes = plt.subplots(2, 2, figsize=(11, 8))
    ax = axes[0, 0]
    pc1 = [c['pca_explained_variance_ratio'][0] * 100.0
           if c['pca_explained_variance_ratio'] else 0.0 for c in cases]
    cum = [c['pca_cumulative5'] * 100.0 if c['pca_cumulative5'] is not None else 0.0
           for c in cases]
    ax.plot(ws, pc1, 'o-', label='PC1')
    ax.plot(ws, cum, 's--', label='PC1-5 cum')
    ax.set_xlabel('window (s)')
    ax.set_ylabel('explained variance (%)')
    ax.set_title('Amplitude PCA vs window length')
    ax.grid(alpha=0.3)
    ax.legend(fontsize=8)

    for ax, target in zip([axes[0, 1], axes[1, 0]], TARGETS):
        for model, style in (('radar_only', 'k--'), ('csi_only', 'o-'), ('fusion', 's-')):
            vals = []
            for c in cases:
                if model == 'radar_only':
                    r2 = c['radar_only'][target]['r2']
                else:
                    r2 = c['best'][target]['r2'] if c['best'][target]['model'] == model else None
                    if r2 is None:
                        # 取 combined 特征集的结果作代表
                        row = next((r for r in c['rows']
                                    if r['feature_set'] == 'combined'
                                    and r['model'] == model
                                    and r['target'] == target), None)
                        r2 = row['r2'] if row else None
                vals.append(np.nan if r2 is None else r2)
            ax.plot(ws, vals, style, label=model)
        ax.set_xlabel('window (s)')
        ax.set_ylabel('test R²')
        ax.set_title('%s test R² vs window' % target)
        ax.axhline(0.0, color='gray', linewidth=0.8)
        ax.grid(alpha=0.3)
        ax.legend(fontsize=8)

    ax = axes[1, 1]
    main_case = next((c for c in cases if abs(c['window_s'] - 2.56) < 1e-6), cases[0])
    fset_labels = ['amp_all', 'amp_active', 'amp_stable32', 'amp_pca8',
                   'time_std', 'phase_raw', 'phase_diff', 'scalar', 'combined']
    x = np.arange(len(fset_labels))
    width = 0.2
    for idx, (model, target, color) in enumerate([
            ('csi_only', 'radar_confidence', '#2563eb'),
            ('fusion', 'radar_confidence', '#60a5fa'),
            ('csi_only', 'radar_depth_mm', '#f59e0b'),
            ('fusion', 'radar_depth_mm', '#fbbf24')]):
        vals = []
        for fs in fset_labels:
            row = next((r for r in main_case['rows']
                        if r['feature_set'] == fs and r['model'] == model
                        and r['target'] == target), None)
            vals.append(np.nan if not row or row['r2'] is None else row['r2'])
        ax.bar(x + (idx - 1.5) * width, vals, width, label='%s/%s' % (
            model, target.replace('radar_', '')), color=color)
    ax.set_xticks(x)
    ax.set_xticklabels(fset_labels, rotation=35, ha='right', fontsize=7)
    ax.set_ylabel('test R²')
    ax.set_title('Feature-set comparison (2.56s)')
    ax.axhline(0.0, color='gray', linewidth=0.8)
    ax.legend(fontsize=6)
    ax.grid(axis='y', alpha=0.3)
    fig.tight_layout()
    fig.savefig(out_dir / 'fusion_overview.png', dpi=110)
    plt.close(fig)


def run(case_specs, out_dir, make_plots=True):
    """case_specs: [(window_s, npz_path), ...]"""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    cases = []
    all_rows = []
    for window_s, npz_path in case_specs:
        c = analyze_case(window_s, npz_path)
        cases.append(c)
        all_rows.extend(c['rows'])
    cases.sort(key=lambda c: c['window_s'])

    summary = {
        'generated': time.strftime('%Y-%m-%d %H:%M:%S'),
        'alpha': ALPHA,
        'split': 'chronological 70/30',
        'note': ('静止空场景基线，仅作离线融合流程/特征对比验证，'
                 '不代表检测性能；目标为雷达字段。'),
        'cases': [{k: v for k, v in c.items() if k != 'rows'} for c in cases],
    }
    (out_dir / 'fusion_summary.json').write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')

    fields = ['window_s', 'feature_set', 'model', 'target',
              'mae', 'rmse', 'r2', 'pearson_r', 'n_test']
    with open(out_dir / 'fusion_metrics.csv', 'w', encoding='utf-8', newline='') as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        for row in all_rows:
            w.writerow({k: row.get(k) for k in fields})

    _write_markdown(cases, out_dir / 'fusion_report.md')
    if make_plots:
        _make_plots(cases, out_dir)
    return summary


def main():
    ap = argparse.ArgumentParser(description='毫米波 + CSI 双模离线融合基线')
    ap.add_argument('--case', action='append', default=[],
                    metavar='WINDOW_S=NPZ', help='窗口长度=NPZ 路径（可重复）')
    ap.add_argument('--out-dir', default='out/csi_fusion_baseline_20261221')
    ap.add_argument('--no-plots', action='store_true')
    args = ap.parse_args()
    specs = []
    if args.case:
        for item in args.case:
            if '=' not in item:
                ap.error('--case 格式应为 WINDOW_S=NPZ')
            ws, path = item.split('=', 1)
            specs.append((float(ws), Path(path)))
    else:
        default = Path('out/csi_feature_analysis_20261218/csi_radar_features.npz')
        if not default.is_file():
            ap.error('未给 --case 且默认 NPZ 不存在：%s' % default)
        specs.append((2.56, default))
    for _ws, path in specs:
        if not path.is_file():
            ap.error('NPZ 不存在：%s' % path)
    summary = run(specs, args.out_dir, make_plots=not args.no_plots)
    for c in summary['cases']:
        print('window=%.2fs valid=%d/%d pc1=%.3f best_conf=%s best_depth=%s' % (
            c['window_s'], c['windows_valid'], c['windows_total'],
            c['pca_explained_variance_ratio'][0] if c['pca_explained_variance_ratio'] else 0.0,
            c['best']['radar_confidence'].get('feature_set'),
            c['best']['radar_depth_mm'].get('feature_set')))
    print('outputs:', Path(args.out_dir))


if __name__ == '__main__':
    main()
