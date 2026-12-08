#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""读取 RRC-M4 的串口协议（1Mbaud），统计各功能号帧数，判断固件是否上报手柄。

协议：0xAA 0x55 <func> <len> <data...> <crc8>
func: 0=SYS 1=LED 2=BUZZER 3=MOTOR 4=PWM 5=BUS 6=KEY 7=IMU 8=GAMEPAD 9=SBUS
"""
import sys
import time
from collections import Counter

import serial

PORT = sys.argv[1] if len(sys.argv) > 1 else 'COM12'
DURATION = float(sys.argv[2]) if len(sys.argv) > 2 else 6.0

NAMES = {0: 'SYS(battery)', 1: 'LED', 2: 'BUZZER', 3: 'MOTOR', 4: 'PWM',
         5: 'BUS_SERVO', 6: 'KEY', 7: 'IMU', 8: 'GAMEPAD', 9: 'SBUS'}

s = serial.Serial(PORT, 1000000, timeout=0.2)
s.reset_input_buffer()
buf = bytearray()
counts = Counter()
gamepad_samples = []
t0 = time.monotonic()
next_report = t0 + 2

while time.monotonic() - t0 < DURATION:
    n = s.in_waiting
    if n:
        buf += s.read(n)
    else:
        time.sleep(0.02)
        continue

    while True:
        k = buf.find(b'\xAA\x55')
        if k < 0:
            if len(buf) > 1:
                buf = buf[-1:]
            break
        if k > 0:
            buf = buf[k:]
        if len(buf) < 4:
            break
        func = buf[2]
        length = buf[3]
        if func >= 11 or length > 64:
            buf = buf[1:]
            continue
        if len(buf) < 4 + length + 1:
            break
        data = bytes(buf[4:4 + length])
        counts[func] += 1
        if func == 8 and len(gamepad_samples) < 3:
            gamepad_samples.append(data.hex())
        buf = buf[5 + length:]

    if time.monotonic() >= next_report:
        el = time.monotonic() - t0
        print('t=%.0fs 帧: %s' % (el, {NAMES.get(k, k): v for k, v in sorted(counts.items())}))
        next_report += 2

s.close()
print('\n总计:')
for k, v in sorted(counts.items()):
    print('  %-14s %d' % (NAMES.get(k, k), v))
print('GAMEPAD 样本:', gamepad_samples or '（无）')
