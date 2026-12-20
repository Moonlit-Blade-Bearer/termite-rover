#!/usr/bin/env python3
"""scripts/csi_soak_summary.py 纯逻辑单测。"""
import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[4] / 'scripts' / 'csi_soak_summary.py'


def _load():
    spec = importlib.util.spec_from_file_location('csi_soak_summary', SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _line(ts, sample, rate=50.0, win=250, bad_crc=0, bad_len=0, skip=0,
          seq_drop=0, dev='/dev/ttyUSB1', health='healthy', mem='440.0MiB',
          total=1000, trig=1000, extra=''):
    return (
        '%s sample=%d dev=%s health=%s mem=%s / 3.871GiB '
        '[wifi_csi_receiver-8] [INFO] [123] [wifi_csi_receiver]: '
        '[wifi_csi] rate=%.1fHz win=%d total=%d bad_crc=%d bad_len=%d '
        'skip=%d seq_drop=%d age=0.010s rssi=-45 ch=6 len=384 trig=%d%s' % (
            ts, sample, dev, health, mem, rate, win, total, bad_crc,
            bad_len, skip, seq_drop, trig, extra))


def test_new_firmware_log_pass(tmp_path):
    mod = _load()
    log = tmp_path / 'soak.log'
    lines = [
        '[csi_soak] start 20261221_013313 dur=7200s',
        _line('2026-12-21 01:33:13', 1, rate=50.4, win=252, total=100,
              trig=100, extra=' d_seq=0 d_skip=0 d_crc=0 d_trig=250 tgap=27ms '
              'bdrop=0 bdrop_d=0 bcb=95 bqhw=1/48 btx_us=3918'),
        _line('2026-12-21 01:33:43', 2, rate=44.0, win=220, total=350,
              trig=360, extra=' d_seq=0 d_skip=0 d_crc=0 d_trig=250 tgap=50ms '
              'bdrop=0 bdrop_d=0 bcb=340 bqhw=11/48 btx_us=5192'),
        _line('2026-12-21 01:34:13', 3, rate=50.2, win=251, total=600,
              trig=610, extra=' d_seq=0 d_skip=0 d_crc=0 d_trig=250 tgap=25ms '
              'bdrop=0 bdrop_d=0 bcb=590 bqhw=3/48 btx_us=4000'),
    ]
    log.write_text('\n'.join(lines), encoding='utf-8')
    summary = mod.summarize(mod.parse_log(log), log_path=log)
    assert summary['result'] == 'PASS'
    assert summary['samples'] == 3
    assert summary['rate_hz']['min'] == 44.0
    assert summary['rate_hz']['p50'] == 50.2
    assert summary['zero_rate_windows'] == 0
    assert summary['dev_missing'] == 0
    assert summary['unhealthy'] == 0
    assert summary['bad_crc_total'] == 0
    assert summary['board_dropped_total'] == 0
    assert summary['board_queue_high_water_max'] == 11
    assert summary['board_queue_capacity'] == 48
    assert summary['board_max_tx_us'] == 5192
    assert summary['trigger_gap_max_ms'] == 50.0
    assert summary['frames_last_total'] == 600
    assert len(summary['low_rate_samples']) == 1
    assert summary['events'] == []
    assert summary['anomaly_samples'] == []
    assert 'result=PASS' in mod.format_summary(summary)


def test_old_log_events_and_fail_detection(tmp_path):
    mod = _load()
    log = tmp_path / 'old.log'
    lines = [
        _line('2026-12-18 03:00:42', 1, rate=50.2, total=100, trig=100,
              mem='441.9MiB'),
        _line('2026-12-18 03:01:12', 2, rate=0.0, win=0, total=100, trig=150,
              bad_crc=0, skip=0, seq_drop=0, health='unhealthy',
              dev='MISSING', mem='450.0MiB'),
        _line('2026-12-18 03:01:42', 3, rate=30.0, total=150, trig=200,
              bad_crc=1, skip=2000, seq_drop=3, mem='455.0MiB'),
        _line('2026-12-18 03:02:12', 4, rate=50.0, total=400, trig=450,
              bad_crc=1, skip=2000, seq_drop=5, mem='460.0MiB'),
    ]
    log.write_text('\n'.join(lines), encoding='utf-8')
    summary = mod.summarize(mod.parse_log(log), log_path=log)
    assert summary['result'] == 'FAIL'
    assert summary['zero_rate_windows'] == 1
    assert summary['dev_missing'] == 1
    assert summary['unhealthy'] == 1
    assert summary['bad_crc_total'] == 1
    assert summary['skip_bytes_total'] == 2000
    assert summary['seq_drop_total'] == 5
    assert summary['board_dropped_total'] is None
    assert summary['board_queue_high_water_max'] is None
    assert summary['mem_mib_first_last'] == [441.9, 460.0]
    assert len(summary['events']) == 2
    assert summary['events'][0]['deltas'] == {
        'bad_crc': 1, 'skip': 2000, 'seq_drop': 3}
    assert summary['events'][1]['deltas'] == {'seq_drop': 2}
    # 旧日志没有 d_crc 字段（不能误把 bad_crc 当成 d_crc）
    assert summary['anomaly_samples'] == []
