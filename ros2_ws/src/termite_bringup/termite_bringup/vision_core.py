#!/usr/bin/env python3
"""K230 视觉接收的纯逻辑：CRC、行解析、检测框归一化、时间戳 offset。

不依赖 ROS / serial / 硬件；`vision_receiver.py` 只负责串口线程和发布。
"""
from typing import List, Optional, Tuple

import json
from collections import deque
from dataclasses import dataclass

LINE_OK = "ok"
LINE_IGNORE = "ignore"
LINE_BAD_CRC = "bad_crc"
LINE_BAD_JSON = "bad_json"

DEFAULT_WIDTH = 640.0
DEFAULT_HEIGHT = 360.0


def crc16(data: bytes) -> int:
    """CRC-16/CCITT-FALSE，与 K230 端一致。"""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


@dataclass(frozen=True)
class ParsedLine:
    status: str
    seq: Optional[bytes] = None
    data: Optional[dict] = None


def parse_line(line: bytes) -> ParsedLine:
    """解析一行 `$D,<seq>,<json>,<crc16>`。

    - 非 `$D,` 行：ignore；
    - 结构不完整：ignore；
    - CRC hex 非法 / CRC 不匹配：bad_crc；
    - JSON 非法：bad_json；
    - 成功：ok，data 为 dict。
    """
    if not line.startswith(b"$D,"):
        return ParsedLine(LINE_IGNORE)

    # JSON 内部含逗号，必须从右侧切 CRC，再从左侧切 tag/seq
    try:
        body, crc_hex = line.rsplit(b",", 1)
        _tag, seq, payload = body.split(b",", 2)
    except ValueError:
        return ParsedLine(LINE_IGNORE)

    try:
        expected = int(crc_hex, 16)
    except ValueError:
        return ParsedLine(LINE_BAD_CRC)

    if crc16(payload) != expected:
        return ParsedLine(LINE_BAD_CRC)

    try:
        data = json.loads(payload.decode())
    except Exception:
        return ParsedLine(LINE_BAD_JSON)

    if not isinstance(data, dict):
        return ParsedLine(LINE_BAD_JSON)

    return ParsedLine(LINE_OK, seq=seq, data=data)


@dataclass(frozen=True)
class Detection:
    class_id: str
    center_x: float
    center_y: float
    size_x: float
    size_y: float
    score: float


@dataclass(frozen=True)
class DetectionFrame:
    width: float
    height: float
    detections: Tuple[Detection, ...]
    tick_ms: Optional[float]


def _positive_float(value, fallback: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return fallback
    return number if number > 0 else fallback


def parse_frame(data: dict) -> DetectionFrame:
    """把 K230 的 JSON dict 转成归一化检测框（0..1）。

    与原节点行为一致：w/h 非法时回退 640×360；d 非 list 当空；
    单个检测项少于 5 个字段则跳过；score 缺省为 1.0。
    """
    if not isinstance(data, dict):
        raise ValueError("frame JSON root must be an object")

    width = _positive_float(data.get("w"), DEFAULT_WIDTH)
    height = _positive_float(data.get("h"), DEFAULT_HEIGHT)

    raw_dets = data.get("d") or []
    if not isinstance(raw_dets, list):
        raw_dets = []

    detections: List[Detection] = []
    for item in raw_dets:
        if not isinstance(item, (list, tuple)) or len(item) < 5:
            continue
        name = str(item[0])
        x, y, bw, bh = (float(value) for value in item[1:5])
        score = float(item[5]) if len(item) > 5 else 1.0
        detections.append(Detection(
            class_id=name,
            center_x=(x + bw / 2.0) / width,
            center_y=(y + bh / 2.0) / height,
            size_x=bw / width,
            size_y=bh / height,
            score=score,
        ))

    tick = data.get("t")
    tick_ms = float(tick) if isinstance(tick, (int, float)) else None
    return DetectionFrame(
        width=width,
        height=height,
        detections=tuple(detections),
        tick_ms=tick_ms,
    )


class PulseMapper:
    """K230 -> Jetson 对时脉冲映射（纯逻辑，线程内使用）。

    输入：
    - 主机捕获的 pin7 上升沿时间戳 edges（秒，按到达顺序）；
    - 每帧来自 K230 的 (pn, p_tick, t_cap, rx_ts)。

    做法：每次看到新的 pn，把它与帧到达前最近一个尚未配对的边沿配对，得到
    (p_tick, host_edge_ts)；用最近两对脉冲做线性映射（外推一个脉冲周期内，
    K230 石英漂移可忽略）：

        host(t_cap) = T1 + (T2 - T1) * (t_cap - p1) / (p2 - p1)
    """

    def __init__(self, max_pairs: int = 8, pair_window_s: float = 2.0) -> None:
        self._edges: List[float] = []
        self._pairs: List[Tuple[int, float, float]] = []  # [(pn, p_tick_ms, host_edge_s)]
        self._last_pn = 0
        self._last_edge_idx = -1
        self._max_pairs = max_pairs
        self._pair_window_s = pair_window_s

    def add_edge(self, host_ts: float) -> None:
        self._edges.append(float(host_ts))

    def add_edges(self, host_ts_values) -> None:
        for value in host_ts_values:
            self.add_edge(value)

    def reset_edges(self) -> None:
        """脉冲日志被截断/守护进程重启后调用：丢弃旧边沿，保留已有配对。"""
        self._edges = []
        self._last_edge_idx = -1

    @property
    def pair_count(self) -> int:
        return len(self._pairs)

    def map(self, pn, p_tick, t_cap, rx_ts: float):
        """返回映射后的主机时间戳（int ns）；配对不足或参数非法返回 None。"""
        if (isinstance(pn, int) and
                isinstance(p_tick, (int, float)) and t_cap is not None):
            if pn < self._last_pn:
                # K230 重启后脉冲序号归零：丢弃旧映射，保留窗口内的新边沿后重新配对
                self._pairs = []
                self._edges = [e for e in self._edges
                               if -0.005 <= rx_ts - e <= self._pair_window_s]
                self._last_edge_idx = -1
                self._last_pn = 0
            if pn > self._last_pn:
                for idx in range(len(self._edges) - 1, self._last_edge_idx, -1):
                    delta = rx_ts - self._edges[idx]
                    if -0.005 <= delta <= self._pair_window_s:
                        self._pairs.append((pn, float(p_tick), self._edges[idx]))
                        self._last_pn = pn
                        self._last_edge_idx = idx
                        if len(self._pairs) > self._max_pairs:
                            self._pairs = self._pairs[-self._max_pairs:]
                        break
        if len(self._pairs) < 2 or t_cap is None:
            return None
        _pn1, p1, t1 = self._pairs[-2]
        _pn2, p2, t2 = self._pairs[-1]
        if p2 <= p1 or t2 <= t1:
            return None
        host_t = t1 + (t2 - t1) * (float(t_cap) - p1) / (p2 - p1)
        return int(round(host_t * 1_000_000_000))


class OffsetEstimator:
    """用 K230 ticks_ms 估计主机时间戳：offset 取滑动窗口最小值。"""

    def __init__(self, maxlen: int = 200) -> None:
        if maxlen <= 0:
            raise ValueError("maxlen must be > 0")
        self._offsets: deque[int] = deque(maxlen=maxlen)

    def update(self, tick_ms: float, now_ns: int) -> int:
        offset = int(now_ns) - int(tick_ms) * 1_000_000
        self._offsets.append(offset)
        return int(tick_ms) * 1_000_000 + min(self._offsets)

    def jitter_ms(self) -> float:
        if len(self._offsets) < 2:
            return 0.0
        return (max(self._offsets) - min(self._offsets)) / 1e6

    def clear(self) -> None:
        self._offsets.clear()

    @property
    def values(self) -> List[int]:
        return list(self._offsets)


def is_stale(last_rx: float, now: float, stale_sec: float) -> bool:
    return bool(last_rx) and (now - last_rx) > stale_sec


__all__ = [
    "LINE_OK",
    "LINE_IGNORE",
    "LINE_BAD_CRC",
    "LINE_BAD_JSON",
    "DEFAULT_WIDTH",
    "DEFAULT_HEIGHT",
    "crc16",
    "ParsedLine",
    "parse_line",
    "Detection",
    "DetectionFrame",
    "PulseMapper",
    "parse_frame",
    "OffsetEstimator",
    "is_stale",
]
