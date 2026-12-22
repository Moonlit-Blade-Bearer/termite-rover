#!/usr/bin/env python3
"""tools/radar_observe.py 与 tools/analyze_static_bag.py 的纯统计函数单测（不依赖 ROS）。"""
import importlib.util
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[4] / 'tools'


def _load(name):
    spec = importlib.util.spec_from_file_location(name, TOOLS / (name + '.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_radar_observe_stats():
    mod = _load('radar_observe')
    assert mod.pct([], 0.5) is None
    assert mod.pct([5.0], 0.95) == 5.0
    assert mod.pct([1, 2, 3, 4], 0.5) == 2.5
    st = mod.stats([10.0, 20.0, 30.0, None])
    assert st['n'] == 3
    assert st['min'] == 10.0
    assert st['p50'] == 20.0
    assert st['max'] == 30.0
    assert mod.stats([]) is None
    assert mod.stats([None, None]) is None


def test_analyze_static_bag_stats_and_intervals():
    mod = _load('analyze_static_bag')
    assert mod.pct([], 0.5) is None
    assert mod.pct([1.0, 3.0], 0.5) == 2.0
    st = mod.stats([1.0, 2.0, 3.0, None])
    assert st == {'n': 3, 'min': 1.0, 'p50': 2.0, 'p95': 2.9, 'max': 3.0, 'mean': 2.0}
    assert mod.stats([]) is None
    assert mod.intervals([1.0]) == []
    assert mod.intervals([1.0, 1.5, 2.0]) == [500.0, 500.0]


def test_tool_modules_import_without_ros():
    # 纯统计函数与命令行入口解耦，PC/CI 无 rclpy/rosbag2 也能导入
    radar = _load('radar_observe')
    bag = _load('analyze_static_bag')
    assert hasattr(radar, 'main')
    assert hasattr(bag, 'analyze')
    assert bag.DEFAULT_BAG.endswith('static_pulse_20261222')
