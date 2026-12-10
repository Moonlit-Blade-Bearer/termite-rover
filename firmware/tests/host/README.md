# 固件逻辑主机测试

不接板子、不接车，在 PC 上用 gcc 验证手柄链路与安全逻辑：

- **B1 报文解析**：20 字节 XInput 报文 → 固件统一 Gamepad 结构；
- **B2 仲裁/底盘控制**：方向、死区、死手键、交接、失联、速度；
- **补丁 A 看门狗**：上位机失联 500ms 停电机，以及与 B2 手柄接管的交互。

源码不复制进仓库：测试运行时从
`firmware/patches/0003-xinput-and-gamepad-chassis.patch` 里提取
`gamepad_ctrl.c/.h`、`xinput_parse.c/.h`、`host_watchdog.c/.h`，
测的就是补丁里的真实代码。

## 运行

```bash
python firmware/tests/host/run_host_test.py                 # 全部
python firmware/tests/host/run_host_test.py --suite gamepad
python firmware/tests/host/run_host_test.py --suite xinput
python firmware/tests/host/run_host_test.py --suite watchdog
```

Windows 下如果 `gcc` 不在 PATH，会自动尝试 `D:\MSYS2\ucrt64\bin\gcc.exe`；
也可以显式指定：

```powershell
$env:CC = "D:\MSYS2\ucrt64\bin\gcc.exe"
python firmware/tests/host/run_host_test.py
```

## B1：XInput 报文解析（9 组）

| 用例组 | 验证点 |
| --- | --- |
| `zero` | 全 0 报文 → 无按键、中位 |
| `face_buttons` | A/B/X/Y → 0x0100/0x0200/0x0800/0x1000 |
| `shoulders` | LB/RB → 0x4000/0x8000 |
| `system_buttons` | Start/Back/L3/R3 |
| `triggers` | LT/RT >128 → 0x0001/0x0002（128 不触发） |
| `hat` | 十字键 9/13/15/11/0 |
| `axes` | int16 高字节 → int8，含 +127/-128/-1 |
| `combined` | 多按键 + 十字键 + 摇杆组合 |

## B2：仲裁与底盘控制（16 项）

| 用例 | 验证点 |
| --- | --- |
| `no_frames` | 从未收到手柄帧时不接管 |
| `forward` / `backward` | 前/后 → ±300 mm/s |
| `turn_left` / `turn_right` | 左/右 → 半径 ±300 |
| `diag_b` / `diag_h` | 左前/右前 → 半径 ±625 |
| `diag_d` / `diag_f` | 左后/右后 → -300 mm/s + 半径 ±300 |
| `deadzone` | 摇杆在 ±60 死区内不接管 |
| `deadman` | 没按 LB 不接管；松开 LB 立即停车 |
| `release_timeout` | 松开摇杆先停车，1 秒后交还 ROS |
| `link_loss` | 300 ms 没有新帧立即停车 |
| `speed_set` | △ 加速后，下一次运动使用新速度 |
| `speed_down_clamp` | × 连按下限 50 mm/s |
| `speed_up_clamp` | △ 连按上限 450 mm/s |

## 补丁 A：失联看门狗（8 项）

| 用例 | 验证点 |
| --- | --- |
| `no_host` | 从未收到上位机帧 → 不清零 |
| `alive` | 心跳正常 → 不清零 |
| `exact_timeout` | 恰好 500ms 不触发（要求 >500） |
| `timeout_once` | 501ms 触发一次，后续周期不重复 |
| `recover_and_retrigger` | 心跳恢复解锁，再次失联可再触发 |
| `override_skips` | 手柄接管期间即使失联也不清零 |
| `override_keeps_locked` | 接管前已锁定 → 接管期间保持，不重复清零 |
| `tick_wraparound` | 32 位 tick 回绕时差值仍正确 |

## 原理

- `stubs/global.h`：只提供 `ChassisTypeDef` 和 `chassis` 指针；
- `stubs/cmsis_os2.h`：`osKernelGetTickCount()` 由测试提供假时钟；
- `stubs/packet_reports.h`：只保留 7 字节 Gamepad 上报结构；
- 假底盘记录 `set_velocity` / `stop` 的调用和参数；
- 每个 B2 用例在独立进程里跑，避免静态状态互相污染；
- 看门狗测试直接调用 `host_watchdog_step()`，不依赖电机对象。

## CI

`.github/workflows/python-tests.yml` 的 `firmware-host` job 会在 Ubuntu 上跑三套测试，
不需要固件源码或任何硬件。
