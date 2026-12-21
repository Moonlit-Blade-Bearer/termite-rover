#!/usr/bin/env python3
"""Jetson pin7 上升沿捕获守护进程（K230 对时脉冲）。

把每次 pin7 上升沿的主机时间戳（time.time()，秒）追加写入共享日志文件，
容器内 vision_receiver 读取该文件，用帧里的 p/pn 把 K230 ticks_ms 映射成主机时间。

运行：sudo python3 /home/chl/ros2_ws/tools/k230_pulse_capture.py
      （systemd 单元 scripts/termite-k230-pulse.service）
"""
import argparse
import os
import signal
import time


def main():
    ap = argparse.ArgumentParser(description='Jetson pin7 上升沿时间戳捕获')
    ap.add_argument('--pin', type=int, default=7, help='BOARD 排针号（默认 pin7）')
    ap.add_argument('--out', default='/home/chl/ros2_ws/k230_pulses.log')
    args = ap.parse_args()

    import Jetson.GPIO as GPIO

    parent = os.path.dirname(args.out)
    if parent:
        os.makedirs(parent, exist_ok=True)
    # 守护进程启动时清空日志（新会话）；vision_receiver 发现文件变短会重置读取偏移
    fh = open(args.out, 'w')

    stop = False

    def _on_signal(_signum, _frame):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)

    GPIO.setwarnings(False)
    GPIO.setmode(GPIO.BOARD)
    GPIO.setup(args.pin, GPIO.IN)

    def _edge(_channel):
        try:
            fh.write('%.6f\n' % time.time())
            fh.flush()
        except Exception:
            pass

    GPIO.add_event_detect(args.pin, GPIO.RISING, callback=_edge, bouncetime=100)
    try:
        while not stop:
            time.sleep(0.5)
    finally:
        try:
            GPIO.remove_event_detect(args.pin)
        except Exception:
            pass
        try:
            GPIO.cleanup(args.pin)
        except Exception:
            pass
        try:
            fh.close()
        except Exception:
            pass
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
