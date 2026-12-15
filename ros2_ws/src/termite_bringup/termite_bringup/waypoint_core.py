#!/usr/bin/env python3
"""T4.3 巡检航点纯逻辑（不依赖 ROS，可离线单测）。

YAML 结构：
    frame_id: map            # 缺省 map
    waypoints:
      - name: wp1            # 缺省 wp1...
        x: 0.5
        y: 0.0
        yaw: 0.0             # 弧度，逆时针为正；缺省 0
"""
import math
from typing import NamedTuple

DEFAULT_FRAME_ID = 'map'
DEFAULT_MIN_SUCCESS_RATE = 0.8


class Waypoint(NamedTuple):
    name: str
    x: float
    y: float
    yaw: float


def _number(value, field_name):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError('%s 必须是数字' % field_name)
    val = float(value)
    if not math.isfinite(val):
        raise ValueError('%s 必须是有限数字' % field_name)
    return val


def parse_waypoints(data):
    """把 YAML dict 解析成 (frame_id, tuple[Waypoint])；校验不合法抛 ValueError。"""
    if not isinstance(data, dict):
        raise ValueError('waypoints YAML 顶层必须是字典')
    frame_id = data.get('frame_id', DEFAULT_FRAME_ID)
    if not isinstance(frame_id, str) or not frame_id.strip():
        raise ValueError('frame_id 必须是非空字符串')
    frame_id = frame_id.strip()
    items = data.get('waypoints')
    if not isinstance(items, (list, tuple)) or len(items) == 0:
        raise ValueError('waypoints 必须是非空列表')
    waypoints = []
    seen = set()
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValueError('第 %d 个航点必须是字典' % (idx + 1))
        name = item.get('name', 'wp%d' % (idx + 1))
        if not isinstance(name, str) or not name.strip():
            raise ValueError('第 %d 个航点 name 必须是非空字符串' % (idx + 1))
        name = name.strip()
        if name in seen:
            raise ValueError('航点 name 重复：%s' % name)
        seen.add(name)
        if 'x' not in item or 'y' not in item:
            raise ValueError('航点 %s 缺少 x/y' % name)
        x = _number(item['x'], '%s.x' % name)
        y = _number(item['y'], '%s.y' % name)
        yaw = _number(item.get('yaw', 0.0), '%s.yaw' % name)
        waypoints.append(Waypoint(name=name, x=x, y=y, yaw=yaw))
    return frame_id, tuple(waypoints)


def plan_goal_sequence(waypoints, goals):
    """按航点顺序循环，生成 goals 个逻辑目标（返回 Waypoint 元组）。"""
    if not waypoints:
        raise ValueError('waypoints 不能为空')
    if isinstance(goals, bool) or not isinstance(goals, int) or goals <= 0:
        raise ValueError('goals 必须是正整数')
    n = len(waypoints)
    return tuple(waypoints[i % n] for i in range(goals))


def acceptance_threshold(goals, min_success_rate=DEFAULT_MIN_SUCCESS_RATE):
    """10 次目标、0.8 门槛 -> 8；返回至少成功多少次才算通过。"""
    if isinstance(goals, bool) or not isinstance(goals, int) or goals <= 0:
        raise ValueError('goals 必须是正整数')
    rate = float(min_success_rate)
    if not math.isfinite(rate) or rate <= 0.0 or rate > 1.0:
        raise ValueError('min_success_rate 必须在 (0, 1] 内')
    return max(1, int(math.ceil(goals * rate - 1e-9)))


def mission_passed(successes, goals, min_success_rate=DEFAULT_MIN_SUCCESS_RATE):
    if isinstance(successes, bool) or not isinstance(successes, int) or successes < 0:
        raise ValueError('successes 必须是非负整数')
    return successes >= acceptance_threshold(goals, min_success_rate)


__all__ = [
    'DEFAULT_FRAME_ID',
    'DEFAULT_MIN_SUCCESS_RATE',
    'Waypoint',
    'parse_waypoints',
    'plan_goal_sequence',
    'acceptance_threshold',
    'mission_passed',
]
