#!/usr/bin/env python3
"""scripts/csi_scene_compare.py 的纯逻辑单测（不依赖 matplotlib）。"""
import importlib.util
import json
from pathlib import Path

import numpy as np

SCRIPT = Path(__file__).resolve().parents[4] / 'scripts' / 'csi_scene_compare.py'


def _load_module():
    spec = importlib.util.spec_from_file_location('csi_scene_compare', SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _write_scene(root, name, *, rssi=-40.0, amp_std=1.0, active=160,
                 pc1=0.8, with_feat=True, with_npz=False, note=''):
    scene = root / name
    (scene / 'csi_analysis').mkdir(parents=True)
    (scene / 'csi_radar_align').mkdir(parents=True)
    (scene / 'meta.json').write_text(
        json.dumps({'label': name, 'note': note}), encoding='utf-8')
    (scene / 'csi_analysis' / 'summary.json').write_text(json.dumps({
        'duration_s': 60.0, 'frames': 3000, 'rate_hz': 50.0, 'seq_gaps': 0,
        'subcarriers': 192,
        'rssi': {'mean': rssi, 'std': 1.2, 'min': -50, 'max': -30},
        'amp': {'frame_mean': 32.0, 'frame_std': amp_std},
        'subcarrier_counts': {'mean_gt_0.5': active},
        'stable_subcarriers_top10': [{'cv_percent': 5.5}],
    }), encoding='utf-8')
    (scene / 'csi_radar_align' / 'summary.json').write_text(json.dumps({
        'radar_messages': 20, 'windows_with_csi': 20,
        'csi_frames_per_window': {'mean': 120.0, 'std': 3.0},
        'radar_confidence': {'mean': 0.9, 'std': 0.05},
        'radar_depth_mm': {'mean': 30.0, 'std': 2.0},
        'csi_rssi_mean': {'mean': rssi}, 'csi_amp_mean': {'mean': 32.0},
        'csi_last_gap_ms': {'mean': 10.0},
    }), encoding='utf-8')
    if with_feat:
        (scene / 'csi_feature_analysis').mkdir(parents=True)
        (scene / 'csi_feature_analysis' / 'feature_summary.json').write_text(
            json.dumps({
                'windows_total': 21, 'windows_valid': 20,
                'pca_amplitude_explained_variance_ratio':
                    [pc1, 0.1, 0.03, 0.02, 0.01],
                'pca_amplitude_cumulative': 0.96,
                'scalar_feature_mean': {
                    'csi_rssi_mean': rssi, 'csi_amp_mean': 32.0,
                    'csi_frame_amp_std': amp_std,
                    'csi_subcarrier_time_std_mean': 2.0,
                    'csi_active_subcarriers': active,
                    'csi_phase_resultant_mean': 0.2,
                },
            }), encoding='utf-8')
    if with_npz:
        rf = scene / 'csi_radar_features'
        rf.mkdir(parents=True)
        np.savez(
            rf / 'csi_radar_features.npz',
            valid_mask=np.array([True, True, False, True]),
            csi_rssi_mean=np.array([-40.0, -42.0, -99.0, -41.0]),
            csi_frame_amp_std=np.array([1.0, 1.5, 9.0, 2.0]),
            csi_subcarrier_time_std_mean=np.array([2.0, 2.5, 9.0, 3.0]),
            csi_phase_resultant_mean=np.array([0.2, 0.3, 0.9, 0.4]),
        )
    return scene


def test_compare_scenes_outputs_and_baseline(tmp_path):
    mod = _load_module()
    root = tmp_path / 'scenes'
    s1 = _write_scene(root, 'empty', rssi=-40.0, amp_std=1.0, active=160, pc1=0.80)
    s2 = _write_scene(root, 'wood_block', rssi=-46.0, amp_std=2.0,
                      active=120, pc1=0.60, note='木板遮挡')
    out = tmp_path / 'compare'
    payload = mod.compare_scenes([('empty', s1), ('wood_block', s2)],
                                 out, baseline='empty', make_plots=False)
    assert payload['baseline'] == 'empty'
    assert [s['name'] for s in payload['scenes']] == ['empty', 'wood_block']
    assert (out / 'comparison.json').is_file()
    assert (out / 'comparison.csv').is_file()
    md = (out / 'comparison.md').read_text(encoding='utf-8')
    assert 'wood_block' in md
    assert '木板遮挡' in md
    assert 'RSSI 均值' in md
    data = json.loads((out / 'comparison.json').read_text(encoding='utf-8'))
    wood = data['scenes'][1]['metrics']
    assert wood['rssi_mean'] == -46.0
    assert wood['active_subcarriers'] == 120
    assert abs(wood['pca_pc1'] - 0.60) < 1e-9
    assert wood['windows_valid'] == 20
    assert 'rssi_mean' in data['metrics_order']
    csv_text = (out / 'comparison.csv').read_text(encoding='utf-8')
    assert 'empty' in csv_text and 'wood_block' in csv_text


def test_discover_scenes_and_missing_files(tmp_path):
    mod = _load_module()
    root = tmp_path / 'scenes'
    _write_scene(root, 'empty', with_feat=False)
    (root / 'not_a_scene').mkdir(parents=True)
    (root / '.hidden').mkdir(parents=True)
    found = mod.discover_scenes(root)
    assert [name for name, _ in found] == ['empty']
    scene = mod.load_scene('empty', root / 'empty')
    assert scene['metrics']['rssi_mean'] == -40.0
    assert 'pca_pc1' not in scene['metrics']
    out = tmp_path / 'out'
    payload = mod.compare_scenes([('empty', root / 'empty')], out,
                                 make_plots=False)
    assert payload['baseline'] == 'empty'
    assert (out / 'comparison.md').is_file()


def test_window_stats_from_npz(tmp_path):
    mod = _load_module()
    root = tmp_path / 'scenes'
    s = _write_scene(root, 'empty', with_npz=True)
    scene = mod.load_scene('empty', s)
    m = scene['metrics']
    # valid_mask 过滤掉第三个 -99/9.0；剩余 [-40,-42,-41] 中位数 -41
    assert abs(m['win_rssi_p50'] - (-41.0)) < 1e-9
    assert abs(m['win_frame_amp_std_p50'] - 1.5) < 1e-9
    assert 'win_rssi' in scene['window_series']
    assert len(scene['window_series']['win_rssi']) == 3
