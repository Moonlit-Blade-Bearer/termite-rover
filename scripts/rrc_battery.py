#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从 RRC-M4 串口读取电池电压（SYS 帧 sub_cmd=0x04）。"""
import struct
import sys
import time

import serial

PORT = sys.argv[1] if len(sys.argv) > 1 else 'COM12'
DURATION = float(sys.argv[2]) if len(sys.argv) > 2 else 5.0

s = serial.Serial(PORT, 1000000, timeout=0.1)
s.reset_input_buffer()
buf = bytearray()
volts = []
t0 = time.monotonic()

while time.monotonic() - t0 < DURATION:
    n = s.in_waiting
    if n:
        buf += s.read(n)
    else:
        time.sleep(0.01)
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
        if func == 0 and length >= 3 and data[0] == 0x04:
            mv = struct.unpack_from('<H', data, 1)[0]
            volts.append(mv)
        buf = buf[5 + length:]

s.close()
if volts:
    print('samples', len(volts), 'last_mV', volts[-1], 'min', min(volts), 'max', max(volts))
    print('battery_V = %.2f' % (volts[-1] / 1000.0))
else:
    print('no SYS battery frames')
