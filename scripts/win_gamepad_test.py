#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PC（Windows）手柄测试：pygame 读飞智八爪鱼 5，复用 teleop_core 的映射逻辑。

用法：
    python scripts/win_gamepad_test.py           # 实时显示
    python scripts/win_gamepad_test.py --list    # 只列设备

注意：Windows/SDL 的轴编号与 Linux 不同
    SDL: axis0=LX  axis1=LY(上=-1)  axis2=RX(右=+1)  axis3=RY(上=-1)  axis4=LT  axis5=RT
    Linux js: axis0=LX  axis1=LY  axis2=LT  axis3=RX  axis4=RY  axis5=RT
所以 Windows 上 axis_angular=2，Linux 上是 3。
"""
import os
import sys
import time

import pygame

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, 'ros2_ws', 'src', 'termite_bringup'))
from termite_bringup.teleop_core import axes_to_twist  # noqa: E402

CFG = {
    'axis_linear': 1,        # 左摇杆 Y（上 = -1）
    'axis_angular': 2,       # Windows/SDL 右摇杆 X（右 = +1）；Linux 用 3
    'invert_linear': True,
    'invert_angular': True,
    'scale_linear': 0.15,
    'scale_angular': 0.4,
    'deadzone': 0.08,
    'enable_button': -1,
}


def main():
    pygame.init()
    pygame.joystick.init()

    count = pygame.joystick.get_count()
    print('joystick count =', count)
    for i in range(count):
        j = pygame.joystick.Joystick(i)
        j.init()
        print('  [%d] %s  axes=%d buttons=%d' % (
            i, j.get_name(), j.get_numaxes(), j.get_numbuttons()))
    if '--list' in sys.argv or count == 0:
        return

    js = pygame.joystick.Joystick(0)
    js.init()
    print('使用 [0] %s' % js.get_name())
    print('推左摇杆前后、右摇杆左右；Ctrl-C 退出\n')

    last = None
    try:
        while True:
            pygame.event.pump()
            axes = [round(js.get_axis(i), 2) for i in range(js.get_numaxes())]
            buttons = [js.get_button(i) for i in range(js.get_numbuttons())]
            if (axes, buttons) != last:
                last = (axes, buttons)
                lin, ang = axes_to_twist(axes, buttons, CFG)
                print('axes=%s  buttons=%s  ->  linear.x=%+.2f  angular.z=%+.2f'
                      % (axes, ''.join(str(b) for b in buttons), lin, ang))
            time.sleep(0.02)
    except KeyboardInterrupt:
        pass
    finally:
        pygame.quit()


if __name__ == '__main__':
    main()
