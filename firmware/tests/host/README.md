# gamepad_ctrl 主机测试

不接板子、不接车，在 PC 上验证 B2 手柄仲裁逻辑。

源码不复制进仓库：测试运行时从 `firmware/patches/0003-xinput-and-gamepad-chassis.patch`
里提取 `gamepad_ctrl.c` / `gamepad_ctrl.h`，因此测的就是补丁里的真实代码。

## 运行

```bash
python firmware/tests/host/run_host_test.py
```

Windows 下如果 `gcc` 不在 PATH，会自动尝试 `D:\MSYS2\ucrt64\bin\gcc.exe`；
也可以显式指定：

```powershell
$env:CC = "D:\MSYS2\ucrt64\bin\gcc.exe"
python firmware/tests/host/run_host_test.py
```

## 覆盖的用例（16 项）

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

## 原理

- `stubs/global.h`：只提供 `ChassisTypeDef` 和 `chassis` 指针；
- `stubs/cmsis_os2.h`：`osKernelGetTickCount()` 由测试提供假时钟；
- 假底盘记录 `set_velocity` / `stop` 的调用和参数；
- 每个用例在独立进程里跑，避免静态状态互相污染。

## CI

`.github/workflows/python-tests.yml` 的 `firmware-host` job 会在 Ubuntu 上跑这 16 项，
不需要固件源码或任何硬件。
