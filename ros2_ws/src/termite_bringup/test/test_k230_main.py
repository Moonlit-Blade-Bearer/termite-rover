#!/usr/bin/env python3
"""K230 启动器生成物与脚本一致性（不依赖 K230 / ROS）。"""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
SCRIPTS = ROOT / 'scripts'


def _load_generator():
    spec = importlib.util.spec_from_file_location(
        'make_k230_main', SCRIPTS / 'make_k230_main.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_k230_main_matches_generator():
    gen = _load_generator()
    detector = (SCRIPTS / 'k230_detector.py').read_bytes()
    expect = gen.crc16(detector)
    assert expect == 0xFB4C
    expected_main = gen.TEMPLATE % expect
    assert (SCRIPTS / 'k230_main.py').read_text(encoding='utf-8') == expected_main
    assert 'WIFI' in expected_main and 'wifi_start()' in expected_main
