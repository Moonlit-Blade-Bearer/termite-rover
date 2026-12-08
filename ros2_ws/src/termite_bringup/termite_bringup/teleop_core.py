#!/usr/bin/env python3
"""Joy → Twist 的纯逻辑（不依赖 ROS，PC 上可直接单测）。

Linux 与 Windows 的轴编号不同，所以轴号由调用方传入：
    Linux  js:  axis1=左摇杆Y(上=-1)  axis3=右摇杆X(右=+1)
    Windows/SDL: axis1=左摇杆Y(上=-1)  axis2=右摇杆X(右=+1)
"""


def apply_deadzone(value, deadzone):
    """死区 + 重新映射到 0..1，避免死区边缘跳变。"""
    if value is None:
        return 0.0
    if abs(value) < deadzone:
        return 0.0
    scaled = (abs(value) - deadzone) / max(1.0 - deadzone, 1e-6)
    return scaled if value > 0 else -scaled


def axes_to_twist(axes, buttons, cfg):
    """返回 (linear_x, angular_z)。

    cfg 字段：
        axis_linear, axis_angular, invert_linear, invert_angular,
        scale_linear, scale_angular, deadzone, enable_button
    """
    def axis(idx, invert):
        if idx < 0 or idx >= len(axes):
            return 0.0
        v = apply_deadzone(axes[idx], cfg['deadzone'])
        return -v if invert else v

    enable = cfg.get('enable_button', -1)
    enabled = (enable < 0 or
               (enable < len(buttons) and bool(buttons[enable])))
    if not enabled:
        return 0.0, 0.0

    return (axis(cfg['axis_linear'], cfg['invert_linear']) * cfg['scale_linear'],
            axis(cfg['axis_angular'], cfg['invert_angular']) * cfg['scale_angular'])
