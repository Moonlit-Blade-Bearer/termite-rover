#!/usr/bin/env python3
"""scripts/csi_fusion_baseline.py 纯逻辑单测（numpy，不依赖 matplotlib）。"""
import importlib.util
from pathlib import Path

import numpy as np

SCRIPT = Path(__file__).resolve().parents[4] / 'scripts' / 'csi_fusion_baseline.py'


def _load():
    spec = importlib.util.spec_from_file_location('csi_fusion_baseline', SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_npz(path, n=60, nsub=16):
    rng = np.random.RandomState(0)
    amp = 30.0 + rng.randn(n, nsub).astype(np.float32)
    amp[:, 0] = 0.0  # 一个不活跃子载波
    amp_std = np.abs(rng.randn(n, nsub)).astype(np.float32)
    pcos = rng.uniform(-1, 1, size=(n, nsub)).astype(np.float32)
    psin = rng.uniform(-1, 1, size=(n, nsub)).astype(np.float32)
    valid = np.ones(n, dtype=bool)
    valid[0] = False
    np.savez(
        str(path),
        valid_mask=valid,
        csi_amp_vec=amp,
        csi_amp_time_std_vec=amp_std,
        csi_phase_cos_vec=pcos,
        csi_phase_sin_vec=psin,
        radar_stamp_ns=np.arange(n, dtype=np.int64) * 10 ** 9,
        radar_detected=np.ones(n, dtype=bool),
        radar_confidence=rng.uniform(0.2, 0.99, size=n),
        radar_depth_mm=rng.uniform(10, 40, size=n),
        radar_infer_ms=rng.uniform(100, 200, size=n),
        csi_rssi_mean=rng.uniform(-50, -40, size=n),
        csi_rssi_std=np.abs(rng.randn(n)),
        csi_frame_amp_std=np.abs(rng.randn(n)),
        csi_subcarrier_time_std_mean=np.abs(rng.randn(n)),
        csi_active_subcarriers=np.full(n, nsub - 1, dtype=np.int64),
        csi_phase_resultant_mean=rng.uniform(0, 1, size=n),
        csi_last_gap_ms=np.abs(rng.randn(n)),
        csi_frames=np.full(n, 100, dtype=np.int64),
    )
    return str(path)


def test_ridge_and_metrics_recover_linear():
    mod = _load()
    rng = np.random.RandomState(1)
    Xtr = rng.randn(80, 3)
    Xte = rng.randn(20, 3)
    coef = np.array([1.0, -2.0, 0.5])
    ytr = Xtr @ coef + 3.0
    yte = Xte @ coef + 3.0
    pred = mod.ridge_fit_predict(Xtr, ytr, Xte, alpha=0.01)
    assert np.max(np.abs(pred - yte)) < 0.05
    m = mod.regression_metrics(yte, pred)
    assert m['mae'] < 0.05
    assert m['r2'] > 0.99
    assert m['pearson_r'] > 0.99


def test_phase_diff_features_and_feature_sets(tmp_path):
    mod = _load()
    cos_v = np.array([[1.0, 0.0, -1.0]])
    sin_v = np.array([[0.0, 1.0, 0.0]])
    # θ = [0, π/2, π] → 相邻差 π/2, π/2 → cos=0, sin=1
    diff = mod._phase_diff_features(cos_v, sin_v)
    assert diff.shape == (1, 4)
    assert np.allclose(diff[0, :2], [0.0, 0.0], atol=1e-6)
    assert np.allclose(diff[0, 2:], [1.0, 1.0], atol=1e-6)

    npz = _make_npz(tmp_path / 'f.npz', n=50, nsub=8)
    data = np.load(npz, allow_pickle=False)
    valid = np.asarray(data['valid_mask'], dtype=bool)
    sets, n_train = mod.build_csi_feature_sets(data, valid)
    assert n_train == max(10, int(round(valid.sum() * 0.7)))
    assert sets['amp_active'][0].shape[1] == 7  # 8 个子载波中 1 个恒 0
    assert sets['amp_stable32'][0].shape[1] <= 32
    assert sets['amp_pca8'][0].shape[1] == 8
    assert sets['phase_raw'][0].shape[1] == 16
    assert sets['phase_diff'][0].shape[1] == 14
    assert sets['combined'][0].shape[1] > 0
    assert sets['amp_all'][0].shape[0] + sets['amp_all'][1].shape[0] == valid.sum()


def test_analyze_case_structure(tmp_path):
    mod = _load()
    npz = _make_npz(tmp_path / 'f.npz', n=60, nsub=16)
    case = mod.analyze_case(2.56, npz)
    assert case['window_s'] == 2.56
    assert case['windows_total'] == 60
    assert case['windows_valid'] == 59
    assert case['n_train'] + case['n_test'] == 59
    assert len(case['pca_explained_variance_ratio']) == 5
    assert 'radar_confidence' in case['best']
    assert 'radar_depth_mm' in case['best']
    models = {(r['feature_set'], r['model'], r['target']) for r in case['rows']}
    assert ('combined', 'fusion', 'radar_confidence') in models
    assert ('radar_only', 'radar_only', 'radar_depth_mm') in models
    assert ('mean_baseline', 'mean_baseline', 'radar_confidence') in models
    assert 'time_s' in case['top_correlations']
    for target in ('radar_confidence', 'radar_depth_mm'):
        assert case['target_stats'][target]['mean'] is not None
