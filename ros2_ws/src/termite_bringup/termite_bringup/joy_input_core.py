#!/usr/bin/env python3
"""Linux js_event 解析与手柄状态更新（纯逻辑，无 ROS / 无设备依赖）。"""
from __future__ import annotations

import struct

EVENT_FMT = "<IhBB"
EVENT_SIZE = struct.calcsize(EVENT_FMT)

JS_EVENT_BUTTON = 0x01
JS_EVENT_AXIS = 0x02
JS_EVENT_INIT = 0x80


class JoyEventParser:
    """增量解析 js_event 字节流，支持任意拆分/多事件粘包。"""

    def __init__(self) -> None:
        self.buf = b""

    def feed(self, data: bytes) -> list[tuple[int, int, int]]:
        """返回 [(type, number, value), ...]，type 保留 INIT 标志。"""
        self.buf += data
        events: list[tuple[int, int, int]] = []
        while len(self.buf) >= EVENT_SIZE:
            _t, value, etype, number = struct.unpack(EVENT_FMT, self.buf[:EVENT_SIZE])
            self.buf = self.buf[EVENT_SIZE:]
            events.append((etype, number, value))
        return events


def apply_event(axes: list[float], buttons: list[int],
                etype: int, number: int, value: int) -> bool:
    """把一个事件应用到 axes/buttons；返回是否发生了有效更新。"""
    etype &= 0x7F  # 去掉 INIT
    if etype == JS_EVENT_AXIS:
        if 0 <= number < len(axes):
            axes[number] = max(-1.0, min(1.0, value / 32767.0))
            return True
    elif etype == JS_EVENT_BUTTON:
        if 0 <= number < len(buttons):
            buttons[number] = 1 if value else 0
            return True
    return False
