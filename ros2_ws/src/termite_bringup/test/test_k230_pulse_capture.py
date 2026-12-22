#!/usr/bin/env python3
"""tools/k230_pulse_capture.py 纯逻辑单测（日志轮转，不依赖 Jetson.GPIO）。"""
import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[4] / 'tools' / 'k230_pulse_capture.py'


def _load():
    spec = importlib.util.spec_from_file_location('k230_pulse_capture', SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_rotate_log(tmp_path):
    mod = _load()
    path = tmp_path / 'k230_pulses.log'
    path.write_text('a\n', encoding='utf-8')
    mod.rotate_log(str(path), backups=2)
    assert not path.exists()
    assert (tmp_path / 'k230_pulses.log.1').read_text(encoding='utf-8') == 'a\n'

    path.write_text('b\n', encoding='utf-8')
    mod.rotate_log(str(path), backups=2)
    assert (tmp_path / 'k230_pulses.log.1').read_text(encoding='utf-8') == 'b\n'
    assert (tmp_path / 'k230_pulses.log.2').read_text(encoding='utf-8') == 'a\n'

    path_no_bak = tmp_path / 'nobak.log'
    path_no_bak.write_text('x\n', encoding='utf-8')
    mod.rotate_log(str(path_no_bak), backups=0)
    assert not path_no_bak.exists()
    assert not (tmp_path / 'nobak.log.1').exists()


def test_rotating_line_writer(tmp_path):
    mod = _load()
    path = tmp_path / 'pulses.log'
    writer = mod.RotatingLineWriter(str(path), max_bytes=10, backups=1)
    assert writer.write('12345678\n')          # 9 字节，未到阈值
    assert path.read_text(encoding='utf-8') == '12345678\n'
    assert writer.write('abc\n')               # 13 字节，触发轮转
    assert (tmp_path / 'pulses.log.1').read_text(encoding='utf-8') == '12345678\n'
    assert path.read_text(encoding='utf-8') == 'abc\n'
    writer.close()
    assert not writer.write('zzz\n')           # 关闭后不再写
    assert path.read_text(encoding='utf-8') == 'abc\n'


def test_rotate_log_missing_file(tmp_path):
    mod = _load()
    # 不存在的文件轮转/删除不报错
    mod.rotate_log(str(tmp_path / 'missing.log'), backups=1)
    mod.rotate_log(str(tmp_path / 'missing.log'), backups=0)


def test_rotating_writer_no_limit(tmp_path):
    mod = _load()
    path = tmp_path / 'unlimited.log'
    writer = mod.RotatingLineWriter(str(path), max_bytes=0, backups=1)
    assert writer.write('a\n')
    assert writer.write('b\n')
    assert path.read_text(encoding='utf-8') == 'a\nb\n'
    assert not (tmp_path / 'unlimited.log.1').exists()
    writer.close()


def test_rotating_writer_zero_backups(tmp_path):
    mod = _load()
    path = tmp_path / 'zero.log'
    writer = mod.RotatingLineWriter(str(path), max_bytes=5, backups=0)
    assert writer.write('12345\n')             # 6 字节超阈值但首行先写，下一行触发轮转
    assert path.read_text(encoding='utf-8') == '12345\n'
    assert writer.write('6\n')                 # 超阈值 -> 删旧文件 -> 新文件只留这一行
    assert path.read_text(encoding='utf-8') == '6\n'
    assert not (tmp_path / 'zero.log.1').exists()
    writer.close()
