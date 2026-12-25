# 固件逻辑主机测试

不接板子、不接车，在 PC 上验证手柄链路与安全逻辑。固件里的自研模块
（gamepad_ctrl / xinput_parse / host_watchdog）已经是 C++（`.cpp/.hpp`），
对应测试用 `g++` 编译，其余（packet_handle / CAN 编解码）仍是 C（`gcc`）：

- **B1 报文解析**：20 字节 XInput 报文 → 固件统一 Gamepad 结构；
- **B2 仲裁/底盘控制**：方向、死区、死手键、交接、失联、速度；
- **补丁 A 看门狗**：上位机失联 500ms 停电机，以及与 B2 手柄接管的交互；
- **协议入口边界**：畸形帧不能越界读写 `motors[]` / `pwm_servos[]`。

源码不复制进仓库：测试运行时从
`firmware/patches/0003-xinput-and-gamepad-chassis.patch` 里提取
`gamepad_ctrl.cpp/.h`、`xinput_parse.hpp`、`host_watchdog.cpp/.h`；
`packet_handle.c` 与 `ackermann_chassis.c` 是修过/待回归的厂商文件，用
`fixtures/` 下的副本；本地存在固件源码时会先校验两者一致。

## 运行

**推荐：CMake + ctest（工程化入口）**

```bash
# 全部（Ubuntu / 带 MinGW 的 Windows 都行；Windows 建议 -G Ninja）
cmake -S firmware/tests/host -B build/host
cmake --build build/host -j
ctest --test-dir build/host --output-on-failure

# 静态分析（gcc/g++ -fanalyzer，有 warning 即失败）
cmake -S firmware/tests/host -B build/host-an -DFIRMWARE_HOST_ANALYZE=ON
cmake --build build/host-an -j

# ASan/UBSan（仅 Linux/CI；Windows MinGW 可能缺 libubsan）
cmake -S firmware/tests/host -B build/host-san -DFIRMWARE_HOST_SANITIZE=ON
cmake --build build/host-san -j
ctest --test-dir build/host-san --output-on-failure
```

源码由 `extract_sources.py` 在 CMake configure 阶段从 `0003` 补丁提取到
`<build>/extracted/`；ctest 共 27 个用例（gamepad 17 + xinput 2 + watchdog 1 +
packet 2 + ackermann 1 + can 4）。

**兼容入口：python runner（与 CMake 等价，适合手工单跑）**

```bash
python firmware/tests/host/run_host_test.py                 # 全部
python firmware/tests/host/run_host_test.py --suite gamepad
python firmware/tests/host/run_host_test.py --suite xinput
python firmware/tests/host/run_host_test.py --suite watchdog
python firmware/tests/host/run_host_test.py --suite packet
python firmware/tests/host/run_host_test.py --suite ackermann
python firmware/tests/host/run_host_test.py --suite can
python firmware/tests/host/run_host_test.py --suite bxcan
python firmware/tests/host/run_host_test.py --analyze       # 额外跑 gcc/g++ -fanalyzer
python firmware/tests/host/run_host_test.py --sanitize      # ASan/UBSan（Linux/CI）
```

Windows 下如果 `gcc` / `g++` 不在 PATH，会自动尝试
`D:\MSYS2\ucrt64\bin\gcc.exe` / `g++.exe`；也可以显式指定：

```powershell
$env:CC = "D:\MSYS2\ucrt64\bin\gcc.exe"
$env:CXX = "D:\MSYS2\ucrt64\bin\g++.exe"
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

另外 `test_xinput_parse fuzz 200000` 会给解析函数灌 20 万帧随机 20 字节报文，确认不会越界/崩溃。

## B2：仲裁与底盘控制（17 项）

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
| `link_loss` | 流式 HID 手柄 300 ms 没有新帧立即停车 |
| `usb_disconnect` | USB 断开回调下一周期立即停车；重新插入后可恢复接管 |
| `speed_set` | Y（△）加速后，下一次运动使用新速度 |
| `speed_down_clamp` | A（×）连按下限 50 mm/s |
| `speed_up_clamp` | Y（△）连按上限 450 mm/s |

## Ackermann 右转方向回归（1 组）

`fixtures/ackermann_chassis.c`（对应 `0005` 补丁修复后的 `Hiwonder/Chassis/ackermann_chassis.c`）
用假 `set_motors` 按 `jetacker_set_motors()` 映射记录右轮（首参）/左轮（次参）：

- 直行前进/倒退：两驱动轮方向与速度符号一致；
- 左前/左后：舵机 > 500，右外轮比左内轮快；
- **右前/右后（原 bug）**：舵机 < 500，两驱动轮仍与直行同向，左外轮比右内轮快；
- 半径 300 / 625 都覆盖，`stop()` 回中位 500 且两轮 0。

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

## 协议入口边界（18 项）

| 用例组 | 验证点 |
| --- | --- |
| 电机单控 | `motor_id=200` 丢弃；合法 ID 才会调 `encoder_motor_set_speed()` |
| 电机多控 | `motor_num>4`、`motor_num` 与 `data_length` 不符时丢弃 |
| PWM 舵机 | `servo_id=0`、`servo_num` 超长时丢弃 |
| 总线舵机 | `servo_num` 超长时丢弃；合法多舵机帧正常下发 |
| LED / 蜂鸣器 | 短帧不读结构体、不调用回调 |
| 空帧 | 电机/PWM/总线舵机 0 长度帧不崩溃 |
| 仲裁 | 手柄接管时电机帧被丢弃 |

## CAN 协议编解码（10 组）

`can_codec/can_protocol.c/.h` 是 v1.0 的可移植 C 实现（host 跟踪副本）；`0004` 补丁会把同一份加到固件树 `Hiwonder/Peripherals/`。主机测试覆盖：

- 11 位 ID 拼/拆；
- 心跳、命令、应答、毫米波、环境量、事件、时间同步的已知字节与往返；
- DLC、目标节点、类型、角度/置信度/子毫秒等非法值；
- 4 位发送序号回绕。

已知向量与 Python `test_can_protocol.py` 完全一致。

另外 `test_can_protocol fuzz 200000` 会给 7 个解码器灌随机 11 位 ID / 0–8 DLC / 随机 8 字节，
确认没有越界；ASan/UBSan 下也跑。

## bxCAN 纯配置（5 组）

`can_codec/can_bxcan.c/.h` 不依赖 HAL，只算：

- **500 kbps 位时序**：APB1=42 MHz → prescaler=7、BS1=8、BS2=3、SJW=1、采样点 75%；
- 其他 APB1（36/24/6 MHz）与非法 APB1；
- 11 位标准 ID 的 32 位掩码滤波器寄存器值；
- 目标节点 + 广播两个 filter bank。

固件里由 `Core/Src/can.c` 包成 `HAL_CAN_ConfigFilter`；主机测试不需要板子。

## CAN 节点状态机（8 组）

`can_codec/can_node.c/.h`（host 跟踪副本，`0004` 补丁同步到固件树）不依赖 HAL/RTOS：

- BOOT 100ms 后转 OK；心跳 seq/uptime/TEC/REC；
- PING、SET_REPORT_PERIOD、SENSOR_START/STOP、SET/GET_PARAM、CLEAR_ERROR、未知命令；
- BOOT/ERROR/SAFE 状态只允许 PING/GET_PARAM/CLEAR_ERROR；
- ACK 的 seq 复制请求、data_len/data 编码；
- 事件帧和 4 位 seq 回绕。

HAL/FreeRTOS 胶水在固件树 `Hiwonder/Portings/can_porting.c`（由 `0004` 补丁加入），
负责 RX 队列、心跳任务、Bus-Off 事件和发送邮箱；Keil 工程已包含这些文件。

本地同时存在 host 副本和固件树时，`run_host_test.py` 会先比较 6 个 CAN 文件，
不一致直接报错，避免两边漂移。

## 随机畸形帧 fuzz

`test_packet_handle fuzz 200000` 用确定性 xorshift 随机数，向五个已注册的
处理函数（电机/PWM/总线舵机/LED/蜂鸣器）灌 20 万帧随机长度、随机内容。
默认随 `--suite packet` 和 `--suite all` 一起跑；崩溃或越界即失败。

## gcc/g++ -fanalyzer

CMake 加 `-DFIRMWARE_HOST_ANALYZE=ON`（或 Python runner 加 `--analyze`）会在主机侧源码上跑
`gcc/g++ -fanalyzer`（C++ 模块用 `g++ -std=c++14`）：

- `gamepad_ctrl.cpp`
- `xinput_parse.hpp`
- `host_watchdog.cpp`
- `packet_handle.c`
- `ackermann_chassis.c`
- `can_protocol.c`
- `can_bxcan.c`
- `can_node.c`

有 warning 或编译失败即算失败。CI 的 `firmware-host` job 已改为 `-DFIRMWARE_HOST_ANALYZE=ON`。

## ASan / UBSan

`--sanitize` 用 `-fsanitize=address,undefined` 重编所有主机测试，
并关闭 `alignment`（厂商 `packet_handle.c` 的 packed 结构体会误报）：

- 覆盖越界、use-after-free、未定义行为；
- 两套 20 万帧 fuzz 也在 sanitizer 下跑；
- Linux/CI 专用；Windows MSYS2 默认没有 `-lasan`。

## 原理

- `stubs/global.h`：只提供 `ChassisTypeDef` 和 `chassis` 指针；
- `stubs/cmsis_os2.h`：`osKernelGetTickCount()` 由测试提供假时钟；
- `stubs/packet_reports.h`：只保留 7 字节 Gamepad 上报结构；
- 假底盘记录 `set_velocity` / `stop` 的调用和参数；
- 每个 B2 用例在独立进程里跑，避免静态状态互相污染；
- 看门狗测试直接调用 `host_watchdog_step()`，不依赖电机对象。

## CI

`.github/workflows/python-tests.yml`：

- `firmware-host` 在 Ubuntu 上用 CMake 配置 `-DFIRMWARE_HOST_ANALYZE=ON`、构建并 `ctest`（27 个用例）；
- `firmware-sanitize` 用 `-DFIRMWARE_HOST_SANITIZE=ON`（ASan/UBSan）再跑一遍（含三套 20 万帧 fuzz）。

都不需要固件源码或任何硬件。
