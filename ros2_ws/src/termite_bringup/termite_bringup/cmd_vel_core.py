#!/usr/bin/env python3
"""ROS 侧 /cmd_vel 仲裁纯逻辑（不依赖 ROS，可离线单测）。

与固件 B2 的分工：
- 手柄直接插 RRC-M4 时，B2 固件已经做“手柄优先 / 松开 1 s 交还 ROS”；
- 这里的 mux 负责 ROS 内部多来源：手动（如 Jetson 手柄桥 /cmd_vel_manual）
  优先于自动（Nav2 /cmd_vel_nav），输出最终 /cmd_vel 给底盘驱动。

规则：
- 手动非零命令到达：立即接管，持续收到非零则一直续期；
- 手动零命令：立即输出 0，但保持手动占用到 hold 超时（默认 1.0 s）再交还自动；
- 手动占用期间收不到手动消息超过 manual_timeout（默认 0.5 s）：输出 0（故障安全）；
- 自动命令 fresh（auto_timeout=0.5 s 内）才能输出，否则输出 0；
- 所有命令先按 max_linear/max_angular 限幅（默认 0.20 m/s、0.50 rad/s，
  与底盘 odom_publisher 的 /cmd_vel 限幅一致）。
"""
import math
from typing import NamedTuple, Optional, Tuple

DEFAULT_MAX_LINEAR = 0.20
DEFAULT_MAX_ANGULAR = 0.50
DEFAULT_MANUAL_HOLD = 1.0
DEFAULT_MANUAL_TIMEOUT = 0.5
DEFAULT_AUTO_TIMEOUT = 0.5
_EPS = 1e-4


class ArbiterOutput(NamedTuple):
    linear_x: float
    angular_z: float
    source: str


def clamp_twist(
    linear_x,
    angular_z,
    max_linear=DEFAULT_MAX_LINEAR,
    max_angular=DEFAULT_MAX_ANGULAR,
):
    """限幅；NaN/Inf 按 0 处理。返回 (linear_x, angular_z)。"""
    if max_linear <= 0.0 or max_angular <= 0.0:
        raise ValueError("max_linear and max_angular must be positive")
    vx = float(linear_x)
    wz = float(angular_z)
    if not math.isfinite(vx):
        vx = 0.0
    if not math.isfinite(wz):
        wz = 0.0
    vx = max(-max_linear, min(max_linear, vx))
    wz = max(-max_angular, min(max_angular, wz))
    return vx, wz


class CmdVelArbiter:
    def __init__(
        self,
        max_linear=DEFAULT_MAX_LINEAR,
        max_angular=DEFAULT_MAX_ANGULAR,
        manual_hold=DEFAULT_MANUAL_HOLD,
        manual_timeout=DEFAULT_MANUAL_TIMEOUT,
        auto_timeout=DEFAULT_AUTO_TIMEOUT,
    ):
        if max_linear <= 0.0 or max_angular <= 0.0:
            raise ValueError("max_linear and max_angular must be positive")
        if manual_hold < 0.0 or manual_timeout <= 0.0 or auto_timeout <= 0.0:
            raise ValueError("timeouts must be positive (manual_hold >= 0)")
        self.max_linear = float(max_linear)
        self.max_angular = float(max_angular)
        self.manual_hold = float(manual_hold)
        self.manual_timeout = float(manual_timeout)
        self.auto_timeout = float(auto_timeout)
        self._manual_cmd: Tuple[float, float] = (0.0, 0.0)
        self._manual_rx: Optional[float] = None
        self._manual_hold_until: Optional[float] = None
        self._auto_cmd: Tuple[float, float] = (0.0, 0.0)
        self._auto_rx: Optional[float] = None

    def update_manual(self, linear_x, angular_z, now):
        vx, wz = clamp_twist(linear_x, angular_z, self.max_linear, self.max_angular)
        self._manual_cmd = (vx, wz)
        self._manual_rx = float(now)
        if abs(vx) > _EPS or abs(wz) > _EPS:
            self._manual_hold_until = float(now) + self.manual_hold

    def update_auto(self, linear_x, angular_z, now):
        self._auto_cmd = clamp_twist(linear_x, angular_z, self.max_linear, self.max_angular)
        self._auto_rx = float(now)

    def _auto_fresh(self, now):
        return self._auto_rx is not None and (now - self._auto_rx) <= self.auto_timeout

    def _manual_owned(self, now):
        return self._manual_hold_until is not None and now < self._manual_hold_until

    def compute(self, now):
        now = float(now)
        if self._manual_owned(now):
            fresh = self._manual_rx is not None and (now - self._manual_rx) <= self.manual_timeout
            if fresh:
                return ArbiterOutput(self._manual_cmd[0], self._manual_cmd[1], "manual")
            return ArbiterOutput(0.0, 0.0, "manual_stale")
        if self._auto_fresh(now):
            return ArbiterOutput(self._auto_cmd[0], self._auto_cmd[1], "auto")
        return ArbiterOutput(0.0, 0.0, "none")


__all__ = [
    "DEFAULT_MAX_LINEAR",
    "DEFAULT_MAX_ANGULAR",
    "DEFAULT_MANUAL_HOLD",
    "DEFAULT_MANUAL_TIMEOUT",
    "DEFAULT_AUTO_TIMEOUT",
    "ArbiterOutput",
    "CmdVelArbiter",
    "clamp_twist",
]
