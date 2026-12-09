#!/usr/bin/env python3
"""teleop_core 纯逻辑单测（不需要 ROS、不需要手柄）。

运行：
    PYTHONPATH=ros2_ws/src/termite_bringup python -m pytest ros2_ws/src/termite_bringup/test -q
"""
import pytest

from termite_bringup.teleop_core import apply_deadzone, axes_to_twist


# 与 joy_teleop.py 的默认参数一致（飞智八爪鱼 5 + xpad 实测配置）
CFG = {
    'axis_linear': 1,
    'axis_angular': 3,
    'invert_linear': True,    # 摇杆上推是 -1，取反后前进为正
    'invert_angular': True,   # 右推 +1，取反后顺时针（右转）为负
    'scale_linear': 0.15,
    'scale_angular': 0.4,
    'deadzone': 0.08,
    'enable_button': -1,
}


def _axes(lx=0.0, ly=0.0, rx=0.0, ry=0.0):
    axes = [0.0] * 8
    axes[0] = lx
    axes[1] = ly
    axes[2] = rx
    axes[3] = ry
    return axes


def test_deadzone_none_is_zero():
    assert apply_deadzone(None, 0.08) == 0.0


def test_deadzone_inside_is_zero():
    assert apply_deadzone(0.05, 0.08) == 0.0
    assert apply_deadzone(-0.05, 0.08) == 0.0
    assert apply_deadzone(0.0, 0.08) == 0.0


def test_deadzone_boundary_is_zero():
    # 恰好等于阈值时 (|v|-dz) 为 0，仍然输出 0
    assert apply_deadzone(0.08, 0.08) == pytest.approx(0.0)
    assert apply_deadzone(-0.08, 0.08) == pytest.approx(0.0)


def test_deadzone_rescales_linearly():
    # (0.54 - 0.08) / (1 - 0.08) = 0.5
    assert apply_deadzone(0.54, 0.08) == pytest.approx(0.5)
    assert apply_deadzone(-0.54, 0.08) == pytest.approx(-0.5)
    assert apply_deadzone(1.0, 0.08) == pytest.approx(1.0)
    assert apply_deadzone(-1.0, 0.08) == pytest.approx(-1.0)


def test_forward_and_backward():
    linear, angular = axes_to_twist(_axes(ly=-1.0), [], CFG)
    assert linear == pytest.approx(0.15)
    assert angular == pytest.approx(0.0)

    linear, angular = axes_to_twist(_axes(ly=1.0), [], CFG)
    assert linear == pytest.approx(-0.15)
    assert angular == pytest.approx(0.0)


def test_turn_right_and_left():
    # 右推 → 角速度 -0.4（REP-103：负 z 为顺时针）
    linear, angular = axes_to_twist(_axes(ry=1.0), [], CFG)
    assert linear == pytest.approx(0.0)
    assert angular == pytest.approx(-0.4)

    linear, angular = axes_to_twist(_axes(ry=-1.0), [], CFG)
    assert linear == pytest.approx(0.0)
    assert angular == pytest.approx(0.4)


def test_deadzone_applies_to_twist():
    linear, angular = axes_to_twist(_axes(ly=-0.05, ry=0.05), [], CFG)
    assert (linear, angular) == (0.0, 0.0)


def test_enable_button_gates_output():
    cfg = dict(CFG, enable_button=0)
    assert axes_to_twist(_axes(ly=-1.0), [0], cfg) == (0.0, 0.0)

    linear, _ = axes_to_twist(_axes(ly=-1.0), [1], cfg)
    assert linear == pytest.approx(0.15)


def test_enable_button_out_of_range_is_disabled():
    cfg = dict(CFG, enable_button=5)
    assert axes_to_twist(_axes(ly=-1.0), [1], cfg) == (0.0, 0.0)


def test_missing_axis_is_zero():
    # 轴号越界或小于 0 时按 0 处理
    cfg = dict(CFG, axis_linear=99, axis_angular=-1)
    assert axes_to_twist(_axes(ly=-1.0, ry=1.0), [], cfg) == (0.0, 0.0)


def test_none_axis_is_zero():
    axes = _axes()
    axes[1] = None
    assert axes_to_twist(axes, [], CFG) == (0.0, 0.0)


def test_scales_are_configurable():
    cfg = dict(CFG, scale_linear=0.3, scale_angular=0.8)
    linear, angular = axes_to_twist(_axes(ly=-1.0, ry=1.0), [], cfg)
    assert linear == pytest.approx(0.3)
    assert angular == pytest.approx(-0.8)
