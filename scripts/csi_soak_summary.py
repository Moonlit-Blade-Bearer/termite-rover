#!/usr/bin/env python3
"""解析 scripts/csi_soak.sh 的 csi_soak.log，生成 summary.json / 终端汇总。

兼容 12-18 旧固件日志（无 d_seq/tgap/bdrop 字段）与 12-21 新固件日志（含板端统计字段）。
用法（PC）：
  python scripts/csi_soak_summary.py out/csi_soak_2h_20261221/csi_soak.log \
      --out out/csi_soak_2h_20261221/summary_generated.json
"""
import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

LOW_RATE_HZ = 45.0


def _grab(pat, text, cast=float):
    m = re.search(pat, text)
    if not m:
        return None
    try:
        return cast(m.group(1))
    except (TypeError, ValueError):
        return None


def parse_log(path):
    lines = Path(path).read_text(encoding='utf-8', errors='replace').splitlines()
    samples = []
    for line in lines:
        if 'sample=' not in line:
            continue
        m = re.match(r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\s+sample=(\d+)', line)
        if not m:
            continue
        ts_text = m.group(1)
        try:
            ts = datetime.strptime(ts_text, '%Y-%m-%d %H:%M:%S')
        except ValueError:
            continue
        rec = {
            'ts': ts_text,
            'ts_dt': ts,
            'sample': int(m.group(2)),
            'dev': _grab(r'dev=(\S+)', line, str),
            'health': _grab(r'health=(\S+)', line, str),
            'mem_mib': _grab(r'mem=([0-9.]+)MiB', line),
            'rate_hz': _grab(r'rate=([0-9.]+)Hz', line),
            'win': _grab(r'win=(\d+)', line, int),
            'total': _grab(r'total=(\d+)', line, int),
            'trig': _grab(r'trig=(\d+)', line, int),
            'bad_crc': _grab(r'bad_crc=(\d+)', line, int),
            'bad_length': _grab(r'bad_len=(\d+)', line, int),
            'skip': _grab(r'skip=(\d+)', line, int),
            'seq_drop': _grab(r'seq_drop=(\d+)', line, int),
            'age_s': _grab(r'age=([0-9.]+)s', line),
            'rssi': _grab(r'rssi=(-?\d+)', line, int),
            'channel': _grab(r'ch=(\d+)', line, int),
            'csi_len': _grab(r'len=(\d+)', line, int),
            'd_seq': _grab(r'\bd_seq=(\d+)', line, int),
            'd_skip': _grab(r'\bd_skip=(\d+)', line, int),
            'd_crc': _grab(r'\bd_crc=(\d+)', line, int),
            'd_trig': _grab(r'\bd_trig=(\d+)', line, int),
            'tgap_ms': _grab(r'tgap=([0-9.]+)ms', line),
            'bdrop': _grab(r'\bbdrop=(\d+)', line, int),
            'bdrop_d': _grab(r'\bbdrop_d=(\d+)', line, int),
            'bcb': _grab(r'bcb=(\d+)', line, int),
            'bqhw_high': _grab(r'bqhw=(\d+)/\d+', line, int),
            'bqhw_cap': _grab(r'bqhw=\d+/(\d+)', line, int),
            'btx_us': _grab(r'btx_us=(\d+)', line, int),
        }
        samples.append(rec)
    return samples


def _pct(values, p):
    if not values:
        return None
    vals = sorted(values)
    if len(vals) == 1:
        return float(vals[0])
    pos = (len(vals) - 1) * p
    lo = int(pos)
    hi = min(lo + 1, len(vals) - 1)
    frac = pos - lo
    return float(vals[lo] * (1.0 - frac) + vals[hi] * frac)


def _r(v, nd=3):
    if v is None:
        return None
    return round(float(v), nd)


def summarize(samples, log_path=None):
    if not samples:
        raise ValueError('日志里没有 sample= 采样行')
    rates = [s['rate_hz'] for s in samples if s['rate_hz'] is not None]
    zero = sum(1 for s in samples if s['rate_hz'] is not None and s['rate_hz'] <= 0.0)
    missing = sum(1 for s in samples if s['dev'] in (None, 'MISSING'))
    unhealthy = sum(1 for s in samples if s['health'] not in (None, 'healthy'))
    low_rate = [
        {'time': s['ts'], 'rate_hz': s['rate_hz'], 'win': s['win']}
        for s in samples
        if s['rate_hz'] is not None and s['rate_hz'] < LOW_RATE_HZ
    ]
    events = []
    for prev, cur in zip(samples, samples[1:]):
        deltas = {}
        for key in ('bad_crc', 'bad_length', 'skip', 'seq_drop', 'bdrop'):
            if cur.get(key) is not None and prev.get(key) is not None:
                d = cur[key] - prev[key]
                if d != 0:
                    deltas[key] = d
        if deltas:
            events.append({
                'time': cur['ts'],
                'rate_hz': cur['rate_hz'],
                'deltas': deltas,
            })
    anomaly_samples = [
        {
            'time': s['ts'],
            'rate_hz': s['rate_hz'],
            'd_seq': s.get('d_seq'),
            'd_skip': s.get('d_skip'),
            'd_crc': s.get('d_crc'),
            'bdrop_d': s.get('bdrop_d'),
        }
        for s in samples
        if any((s.get(k) or 0) > 0 for k in ('d_seq', 'd_skip', 'd_crc', 'bdrop_d'))
    ]
    last = samples[-1]
    first = samples[0]
    duration = None
    if len(samples) > 1:
        duration = (last['ts_dt'] - first['ts_dt']).total_seconds()
    bqhw = [s['bqhw_high'] for s in samples if s.get('bqhw_high') is not None]
    bqcap = [s['bqhw_cap'] for s in samples if s.get('bqhw_cap') is not None]
    btx = [s['btx_us'] for s in samples if s.get('btx_us') is not None]
    tgap = [s['tgap_ms'] for s in samples if s.get('tgap_ms') is not None]
    mem = [s['mem_mib'] for s in samples if s.get('mem_mib') is not None]
    result = 'PASS' if (zero == 0 and missing == 0 and unhealthy == 0) else 'FAIL'
    summary = {
        'log': str(log_path) if log_path else None,
        'start': first['ts'],
        'end': last['ts'],
        'duration_s': _r(duration, 1),
        'samples': len(samples),
        'rate_hz': {
            'min': _r(min(rates), 2) if rates else None,
            'p50': _r(_pct(rates, 0.50), 2) if rates else None,
            'p95': _r(_pct(rates, 0.95), 2) if rates else None,
            'max': _r(max(rates), 2) if rates else None,
        },
        'zero_rate_windows': zero,
        'dev_missing': missing,
        'unhealthy': unhealthy,
        'bad_crc_total': last.get('bad_crc'),
        'bad_length_total': last.get('bad_length'),
        'skip_bytes_total': last.get('skip'),
        'seq_drop_total': last.get('seq_drop'),
        'board_dropped_total': last.get('bdrop'),
        'board_callbacks_last': last.get('bcb'),
        'board_queue_high_water_max': max(bqhw) if bqhw else None,
        'board_queue_capacity': max(bqcap) if bqcap else None,
        'board_max_tx_us': max(btx) if btx else None,
        'trigger_gap_max_ms': _r(max(tgap), 1) if tgap else None,
        'frames_last_total': last.get('total'),
        'trig_last_total': last.get('trig'),
        'mem_mib_first_last': [mem[0], mem[-1]] if mem else None,
        'low_rate_samples': low_rate,
        'events': events,
        'anomaly_samples': anomaly_samples,
        'result': result,
    }
    return summary


def format_summary(summary):
    lines = [
        'result=%s samples=%d (%s → %s, %ss)' % (
            summary['result'], summary['samples'], summary['start'],
            summary['end'], summary['duration_s']),
        'rate_hz min=%s p50=%s p95=%s max=%s' % (
            summary['rate_hz']['min'], summary['rate_hz']['p50'],
            summary['rate_hz']['p95'], summary['rate_hz']['max']),
        'zero=%d dev_missing=%d unhealthy=%d' % (
            summary['zero_rate_windows'], summary['dev_missing'],
            summary['unhealthy']),
        'totals bad_crc=%s bad_len=%s skip=%s seq_drop=%s board_dropped=%s' % (
            summary['bad_crc_total'], summary['bad_length_total'],
            summary['skip_bytes_total'], summary['seq_drop_total'],
            summary['board_dropped_total']),
        'board queue_high_water_max=%s/%s max_tx_us=%s trigger_gap_max_ms=%s' % (
            summary['board_queue_high_water_max'],
            summary['board_queue_capacity'],
            summary['board_max_tx_us'], summary['trigger_gap_max_ms']),
        'frames=%s trig=%s callbacks=%s mem=%s' % (
            summary['frames_last_total'], summary['trig_last_total'],
            summary['board_callbacks_last'], summary['mem_mib_first_last']),
    ]
    if summary['low_rate_samples']:
        lines.append('low_rate_samples (%d): %s' % (
            len(summary['low_rate_samples']),
            ', '.join('%s %.1fHz' % (x['time'][11:], x['rate_hz'])
                      for x in summary['low_rate_samples'])))
    if summary['events']:
        lines.append('events (%d):' % len(summary['events']))
        for ev in summary['events']:
            lines.append('  %s rate=%s %s' % (
                ev['time'], ev['rate_hz'], ev['deltas']))
    if summary['anomaly_samples']:
        lines.append('anomaly_samples (%d):' % len(summary['anomaly_samples']))
        for a in summary['anomaly_samples']:
            lines.append('  %s rate=%s d_seq=%s d_skip=%s d_crc=%s bdrop_d=%s' % (
                a['time'], a['rate_hz'], a['d_seq'], a['d_skip'],
                a['d_crc'], a['bdrop_d']))
    return '\n'.join(lines)


def main():
    ap = argparse.ArgumentParser(description='解析 csi_soak.log 生成汇总')
    ap.add_argument('log', help='csi_soak.log 路径')
    ap.add_argument('--out', default=None, help='写出 summary.json 路径')
    ap.add_argument('--print-json', action='store_true')
    args = ap.parse_args()
    try:
        samples = parse_log(args.log)
        summary = summarize(samples, log_path=args.log)
    except Exception as exc:  # noqa: BLE001
        print('FAIL: %s' % exc, file=sys.stderr)
        return 1
    print(format_summary(summary))
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                       encoding='utf-8')
        print('wrote:', out)
    if args.print_json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary['result'] == 'PASS' else 2


if __name__ == '__main__':
    sys.exit(main())
