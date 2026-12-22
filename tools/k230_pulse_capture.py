#!/usr/bin/env python3
"""Jetson pin7 上升沿捕获守护进程（K230 对时脉冲）。

把每次 pin7 上升沿的主机时间戳（time.time()，秒）追加写入共享日志文件，
容器内 vision_receiver 读取该文件，用帧里的 p/pn 把 K230 ticks_ms 映射成主机时间。

日志按字节轮转（默认 8 MiB，保留 1 个备份 k230_pulses.log.1，约 1.4 MB/天）。
轮转时当前文件改名且重新创建，vision_receiver 检测到 inode 变化会重置读取偏移。

运行：sudo python3 /home/chl/ros2_ws/tools/k230_pulse_capture.py
      （systemd 单元 scripts/termite-k230-pulse.service）
"""
import argparse
import os
import signal
import threading
import time


def rotate_log(path, backups=1):
    """把 path 轮转为 path.1..path.N；backups<=0 时直接删除 path。"""
    if backups <= 0:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        return
    oldest = '%s.%d' % (path, backups)
    if os.path.exists(oldest):
        os.remove(oldest)
    for idx in range(backups - 1, 0, -1):
        src = '%s.%d' % (path, idx)
        dst = '%s.%d' % (path, idx + 1)
        if os.path.exists(src):
            os.replace(src, dst)
    if os.path.exists(path):
        os.replace(path, '%s.1' % path)


class RotatingLineWriter:
    """线程安全、按字节轮转的行写入器；启动时截断当前文件（新会话）。"""

    def __init__(self, path, max_bytes=8 * 1024 * 1024, backups=1):
        self.path = path
        self.max_bytes = int(max_bytes)
        self.backups = int(backups)
        self._lock = threading.Lock()
        self._fh = open(path, 'w')
        self._size = 0

    def _rotate_locked(self):
        try:
            self._fh.close()
        except Exception:
            pass
        try:
            rotate_log(self.path, self.backups)
            self._fh = open(self.path, 'w')
            self._size = 0
            return True
        except Exception:
            try:
                self._fh = open(self.path, 'a')
            except Exception:
                self._fh = None
            return False

    def write(self, line):
        with self._lock:
            if self._fh is None:
                return False
            data_len = len(line.encode('utf-8'))
            if (self.max_bytes > 0 and self._size > 0
                    and self._size + data_len > self.max_bytes):
                if not self._rotate_locked():
                    return False
            try:
                self._fh.write(line)
                self._fh.flush()
                self._size += data_len
            except Exception:
                return False
            return True

    def close(self):
        with self._lock:
            if self._fh is not None:
                try:
                    self._fh.close()
                finally:
                    self._fh = None


def main():
    ap = argparse.ArgumentParser(description='Jetson pin7 上升沿时间戳捕获')
    ap.add_argument('--pin', type=int, default=7, help='BOARD 排针号（默认 pin7）')
    ap.add_argument('--out', default='/home/chl/ros2_ws/k230_pulses.log')
    ap.add_argument('--max-bytes', type=int, default=8 * 1024 * 1024,
                    help='单日志达到此字节数后轮转（默认 8MiB；0=不轮转）')
    ap.add_argument('--backup-count', type=int, default=1,
                    help='保留的轮转备份数（默认 1，即 k230_pulses.log.1）')
    args = ap.parse_args()

    import Jetson.GPIO as GPIO

    parent = os.path.dirname(args.out)
    if parent:
        os.makedirs(parent, exist_ok=True)
    writer = RotatingLineWriter(args.out, args.max_bytes, args.backup_count)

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
            writer.write('%.6f\n' % time.time())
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
            writer.close()
        except Exception:
            pass
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
