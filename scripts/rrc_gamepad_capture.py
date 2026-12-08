#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抓取 RRC-M4 的 GAMEPAD 帧，显示摇杆/按键变化。"""
import struct
import sys
import time

import serial

PORT = sys.argv[1] if len(sys.argv) > 1 else 'COM12'
DURATION = float(sys.argv[2]) if len(sys.argv) > 2 else 15.0

s = serial.Serial(PORT, 1000000, timeout=0.1)
s.reset_input_buffer()
buf = bytearray()
last = None
t0 = time.monotonic()
stats = {'lx': [], 'ly': [], 'rx': [], 'ry': []}

while time.monotonic() - t0 < DURATION:
    n = s.in_waiting
    if n:
        buf += s.read(n)
    else:
        time.sleep(0.005)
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
        func, length = buf[2], buf[3]
        if func >= 11 or length > 64:
            buf = buf[1:]
            continue
        if len(buf) < 5 + length:
            break
        data = bytes(buf[4:4 + length])
        buf = buf[5 + length:]
        if func == 8 and length >= 7:
            buttons, hat, lx, ly, rx, ry = struct.unpack('<HB4b', data[:7])
            for k2, v in (('lx', lx), ('ly', ly), ('rx', rx), ('ry', ry)):
                stats[k2].append(v)
            cur = (buttons, hat, lx, ly, rx, ry)
            if cur != last:
                last = cur
                print('%.1fs buttons=0x%04X hat=%2d  lx=%4d ly=%4d rx=%4d ry=%4d'
                      % (time.monotonic() - t0, buttons, hat, lx, ly, rx, ry), flush=True)

s.close()
print('\n--- 极值 ---')
for k, v in stats.items():
    if v:
        print('%s min=%d max=%d' % (k, min(v), max(v)))
