#!/usr/bin/env python3
"""K230 -> Jetson 反向脉冲对时探针（T10.2）。

K230 检测脚本每 1s 在 GPIO50 发 5ms 高脉冲，并在每个检测帧 JSON 里附带
最近一次脉冲的 K230 ticks（`p`）和脉冲序号（`pn`）。Jetson pin 7 (gpio216)
捕获上升沿到达时间（主机 epoch 时间），用相邻两个脉冲做线性映射：

    host(t_cap) = T1 + (T2 - T1) * (t_cap - p1) / (p2 - p1)

绝对延迟 = 主机收到该帧的时间 - host(t_cap)，包含 K230 采集 -> 推理 ->
USB CDC -> 主机读取整条链路。

注意：
- 需在 Jetson 宿主机以 root 运行（访问 /sys/class/gpio 和 /dev/k230）。
- 默认不处理正在占用 /dev/k230 的 vision_receiver；可加 --pause-vision 让它
  临时 SIGSTOP 容器内 vision_receiver，探针结束后 SIGCONT。
- 依赖 K230 检测脚本已包含脉冲逻辑（/sdcard/termite/detector.py 新版本）。
"""
import argparse
import datetime
import json
import math
import os
import select
import subprocess
import time

DEFAULT_BAUD = 115200
GPIO_BASE = '/sys/class/gpio'


def percentile(values, p):
    if not values:
        return None
    vals = sorted(float(v) for v in values)
    if len(vals) == 1:
        return vals[0]
    pos = (len(vals) - 1) * p
    lo = int(pos)
    hi = min(lo + 1, len(vals) - 1)
    frac = pos - lo
    return vals[lo] * (1.0 - frac) + vals[hi] * frac


def stats(values):
    vals = [float(v) for v in values if v is not None and math.isfinite(float(v))]
    if not vals:
        return None
    return {
        'n': len(vals),
        'min': round(min(vals), 3),
        'p50': round(percentile(vals, 0.50), 3),
        'p95': round(percentile(vals, 0.95), 3),
        'max': round(max(vals), 3),
        'mean': round(sum(vals) / len(vals), 3),
    }


def crc16(data):
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def parse_detection_line(line):
    """返回 (seq, data) 或 None；不合法/CRC 失败返回 None。"""
    if not line.startswith(b'$D,'):
        return None
    try:
        body, crc_hex = line.rsplit(b',', 1)
        _tag, seq, payload = body.split(b',', 2)
        if crc16(payload) != int(crc_hex, 16):
            return None
        data = json.loads(payload.decode())
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    return seq, data


def setup_gpio(gpio):
    path = os.path.join(GPIO_BASE, 'gpio%d' % gpio)
    if not os.path.isdir(path):
        with open(os.path.join(GPIO_BASE, 'export'), 'w') as f:
            f.write(str(gpio))
        time.sleep(0.3)
    with open(os.path.join(path, 'direction'), 'w') as f:
        f.write('in')
    with open(os.path.join(path, 'edge'), 'w') as f:
        f.write('rising')
    return path


def open_serial(port, baud):
    import termios
    import tty
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    tty.setraw(fd)
    attrs = termios.tcgetattr(fd)
    attrs[4] = attrs[5] = termios.B115200 if baud == 115200 else baud
    attrs[2] &= ~(termios.PARENB | termios.CSTOPB | termios.CSIZE | termios.CRTSCTS)
    attrs[2] |= termios.CS8 | termios.CREAD | termios.CLOCAL
    termios.tcsetattr(fd, termios.TCSANOW, attrs)
    termios.tcflush(fd, termios.TCIOFLUSH)
    return fd


def _docker_pids():
    try:
        r = subprocess.run(
            ['docker', 'exec', 'termite_ros2', 'pgrep', '-f',
             'vision_receiver --ros-[a]rgs'],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            universal_newlines=True)
        return [int(x) for x in (r.stdout or '').split() if x.isdigit()]
    except Exception:
        return []


def pause_vision():
    pids = _docker_pids()
    for pid in pids:
        subprocess.run(['docker', 'exec', 'termite_ros2', 'kill', '-STOP', str(pid)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return pids


def resume_vision(pids):
    for pid in pids:
        subprocess.run(['docker', 'exec', 'termite_ros2', 'kill', '-CONT', str(pid)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def run_probe(port, gpio, duration):
    import Jetson.GPIO as GPIO
    board_pin = 7  # Jetson Nano 40-pin pin7 = GPIO09 / linux gpio216
    GPIO.setwarnings(False)
    GPIO.setmode(GPIO.BOARD)
    GPIO.setup(board_pin, GPIO.IN)
    edges = []                  # 主机捕获的上升沿时间戳（time.time()）
    def _edge(channel):
        edges.append(time.time())
    GPIO.add_event_detect(board_pin, GPIO.RISING, callback=_edge, bouncetime=100)
    sfd = open_serial(port, DEFAULT_BAUD)

    pairs = {}                  # pn -> (k230_p, host_edge_ts)
    frames = []                 # (rx_host_ts, t_cap)
    last_pn_paired = 0
    last_edge_idx = -1
    buf = b''
    bad_crc = 0
    bad_json = 0
    bad_lines = 0

    t_start = time.time()
    t_end = t_start + duration
    try:
        while time.time() < t_end:
            try:
                ready, _, _ = select.select([sfd], [], [], 0.05)
            except InterruptedError:
                continue
            # 读取串口数据（脉冲边沿由 Jetson.GPIO 回调线程写入 edges）
            if sfd in ready:
                try:
                    chunk = os.read(sfd, 8192)
                except BlockingIOError:
                    chunk = b''
                except OSError:
                    chunk = b''
                if chunk:
                    buf += chunk
                    if len(buf) > 65536:
                        buf = buf[-8192:]
                    while b'\n' in buf:
                        raw, buf = buf.split(b'\n', 1)
                        line = raw.strip()
                        if not line.startswith(b'$D,'):
                            continue
                        parsed = parse_detection_line(line)
                        if parsed is None:
                            if line.rsplit(b',', 1)[-1].strip():
                                bad_crc += 1
                            else:
                                bad_lines += 1
                            continue
                        _seq, data = parsed
                        rx_ts = time.time()
                        t_cap = data.get('t')
                        p_tick = data.get('p')
                        pn = data.get('pn')
                        if isinstance(t_cap, (int, float)):
                            frames.append((rx_ts, float(t_cap)))
                        if isinstance(pn, int) and pn > 0 and isinstance(p_tick, (int, float)):
                            if pn > last_pn_paired:
                                # 找最新一个尚未配对的边沿（在帧到达前 max 2s 内）
                                cand = None
                                for idx in range(len(edges) - 1, last_edge_idx, -1):
                                    if rx_ts - edges[idx] <= 2.0:
                                        cand = idx
                                        break
                                if cand is not None:
                                    pairs[pn] = (float(p_tick), edges[cand])
                                    last_pn_paired = pn
                                    last_edge_idx = cand
    finally:
        try:
            GPIO.remove_event_detect(board_pin)
        except Exception:
            pass
        try:
            GPIO.cleanup(board_pin)
        except Exception:
            pass
        try:
            os.close(sfd)
        except Exception:
            pass
    t_stop = time.time()

    # 线性映射每一帧的采集时刻
    ordered = sorted(pairs.items(), key=lambda kv: kv[1][0])
    pair_ranges = []
    for i in range(len(ordered) - 1):
        pn1, (p1, T1) = ordered[i]
        pn2, (p2, T2) = ordered[i + 1]
        if p2 <= p1 or T2 <= T1:
            continue
        pair_ranges.append((p1, T1, p2, T2))
    latencies = []
    samples = []
    for rx_ts, t_cap in frames:
        for p1, T1, p2, T2 in pair_ranges:
            if p1 <= t_cap <= p2:
                host_t = T1 + (T2 - T1) * (t_cap - p1) / (p2 - p1)
                latencies.append((rx_ts - host_t) * 1000.0)
                samples.append({
                    'rx_unix': round(rx_ts, 6),
                    't_cap_ms': t_cap,
                    'host_tcap_unix': round(host_t, 6),
                    'latency_ms': round((rx_ts - host_t) * 1000.0, 3),
                })
                break
    k230_intervals = [ordered[i + 1][1][0] - ordered[i][1][0]
                      for i in range(len(ordered) - 1)]
    host_intervals = [(ordered[i + 1][1][1] - ordered[i][1][1]) * 1000.0
                      for i in range(len(ordered) - 1)]
    return {
        'probe': 'k230_pulse_probe',
        'timestamp': datetime.datetime.now().isoformat(timespec='seconds'),
        'duration_s': round(t_stop - t_start, 2),
        'port': port,
        'gpio': gpio,
        'frames': len(frames),
        'frames_mapped': len(latencies),
        'pulse_pairs': len(ordered),
        'pulse_edges': len(edges),
        'bad_crc': bad_crc,
        'bad_json': bad_json,
        'latency_ms': stats(latencies),
        'k230_pulse_interval_ms': stats(k230_intervals),
        'host_pulse_interval_ms': stats(host_intervals),
        'pairs': [
            {'pn': pn, 'p_ms': int(p), 'host_ts': round(T, 6)}
            for pn, (p, T) in ordered
        ],
        'samples': samples,
    }


def print_summary(result):
    print('k230_pulse_probe duration=%.2fs' % result['duration_s'])
    print('frames=%d mapped=%d pairs=%d edges=%d bad_crc=%d bad_json=%d' % (
        result['frames'], result['frames_mapped'], result['pulse_pairs'],
        result['pulse_edges'], result['bad_crc'], result['bad_json']))
    lat = result.get('latency_ms') or {}
    print('K230->Jetson absolute latency ms: n=%s min=%s p50=%s p95=%s max=%s mean=%s' % (
        lat.get('n'), lat.get('min'), lat.get('p50'), lat.get('p95'),
        lat.get('max'), lat.get('mean')))
    ki = result.get('k230_pulse_interval_ms') or {}
    hi = result.get('host_pulse_interval_ms') or {}
    print('pulse interval ms: k230 p50=%s p95=%s | host p50=%s p95=%s' % (
        ki.get('p50'), ki.get('p95'), hi.get('p50'), hi.get('p95')))


def main():
    ap = argparse.ArgumentParser(description='K230 -> Jetson 脉冲对时/绝对延迟探针')
    ap.add_argument('--duration', type=float, default=20.0)
    ap.add_argument('--port', default='/dev/k230')
    ap.add_argument('--gpio', type=int, default=216,
                    help='Jetson 40-pin pin7 = sysfs gpio216')
    ap.add_argument('--out', default='/tmp/k230_pulse_probe.json')
    ap.add_argument('--pause-vision', action='store_true',
                    help='临时 SIGSTOP 容器内 vision_receiver，结束后 SIGCONT')
    args = ap.parse_args()

    pids = pause_vision() if args.pause_vision else []
    if args.pause_vision:
        time.sleep(0.25)
    try:
        result = run_probe(args.port, args.gpio, args.duration)
    finally:
        if pids:
            resume_vision(pids)
    with open(args.out, 'w', encoding='utf-8') as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)
    print_summary(result)
    print('wrote:', args.out)
    return 0 if result['latency_ms'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
