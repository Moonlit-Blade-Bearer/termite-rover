# 固件补丁 B1：飞智八爪鱼 XInput 直连 RRC-M4

**目标**：让飞智八爪鱼 5（有线数据线直连，1000Hz；2.4G 接收器也可）插在 RRC-M4 的 USB HOST 口上，由 STM32 读取并上报，不依赖 Jetson。

**状态**：✅ 2026-12-09 完成（B1：读取+上报）；B2（手柄直控底盘）后置。
**2026-12-25 更新**：自研模块改为 C++（`usbh_xinput.cpp/.hpp` + `xinput_parse.hpp`，C API 与 `XINPUT_CLASS` 不变），并按 ST HID 标准写法修复有线 1000Hz 上报空档（见文末“1000Hz 轮询修复”）。

## 背景

1. 原厂固件的自定义 HID 类只认幻尔自家手柄（`VID 0x2563`，PID `0x0526/0x0575`），飞智接收器（`37d7:2501`）的游戏数据在 **vendor 接口**（class `0xFF` / subclass `0x5D` / protocol `0x01`，即 XInput），不属于 HID 类，所以永远不会被认领。
2. 本工程（第16节 ROS 版）里 **`USBH_Process` 没有任何地方调用**，USB 主机状态机根本不跑（连幻尔手柄也不会工作）。

## 改动清单

| 文件 | 改动 |
| --- | --- |
| `Hiwonder/USB_HOST/usbh_xinput.cpp/.hpp` | **新增（C++）**：XInput 主机类，认领 `FF/5D/01` 接口，读中断 IN 端点；SOF 按 `bInterval` 节拍置 `GET_DATA` 并 `os_msg=USBH_URB_EVENT` 唤醒 USB Host 任务重提 URB（与 ST HID 类一致） |
| `Hiwonder/USB_HOST/xinput_parse.hpp` | **新增（纯头文件 C++）**：`termite::xinput::ParseReport` 解析 20 字节报文 → `GamepadState` |
| `USB_HOST/App/usb_host.c` | 注册 `XINPUT_CLASS`（在 HID 类之前）；设备断开回调 `gamepad_ctrl_disconnect()` 立即停车 |
| `USB_HOST/Target/usbh_conf.h` | `MAX_NUM_ENDPOINTS 2→3`、`MAX_NUM_INTERFACES 2→3`、`MAX_NUM_SUPPORTED_CLASS 1→2` |
| `USB_HOST/Target/usbh_conf.c` | `Sof_enable = ENABLE`（打开 SOF 中断，提供轮询节拍） |
| `Core/Src/freertos.c` | `StartDefaultTask` **不再**每 1ms 调 `USBH_Process`（只留 ST 库自带 `USBH_Process_OS` 线程，双线程会竞态丢帧）；栈 `256→512` words；include `usart.h` |
| `Hiwonder/Portings/packet_porting.c` | TX DMA 失败时释放缓冲并归还信号量（原代码失败即永久卡死）+ `tx_fail_count` 计数 |
| `MDK-ARM/RosRobotControllerM4.uvprojx` | 工程加入 C++ 模块条目（`.cpp` FileType=8、`.hpp` FileType=5）；自研模块用 armclang 编译 C++，厂商 C 文件不动 |

XInput 报文（20 字节，小端）：

```
[0]=0x00 [1]=0x14
[2] buttons1: up 01, down 02, left 04, right 08, start 10, back 20, L3 40, R3 80
[3] buttons2: LB 01, RB 02, guide 04, A 10, B 20, X 40, Y 80
[4] LT [5] RT
[6..7] LX [8..9] LY [10..11] RX [12..13] RY   (int16，Y 向上为正)
```

映射到现有 `PacketReportGamepadTypeDef`（7 字节）：

| 飞智 | 上报位 |
| --- | --- |
| A / B / X / Y | Cross 0x0100 / Circle 0x0200 / Square 0x0800 / Triangle 0x1000 |
| LB / RB | L1 0x4000 / R1 0x8000 |
| LT / RT（>128） | L2 0x0001 / R2 0x0002 |
| Back / Start | Select 0x0004 / Start 0x0008 |
| L3 / R3 | 0x0020 / 0x0040 |

**限流**：每 10ms 最多上报一次（100Hz）。实测设备约 34Hz，不限流时 1.4kHz 的报文会把串口发送队列打满。

## 实测（2026-12-09）

```
设备：37d7:2501，接口 FF/5D/01，IN 端点 0x81，包长 32
串口：SYS 6 | IMU 117 | GAMEPAD 204（6 秒，约 34Hz）
左摇杆：前 ly=+127、后 ly=-128、右 lx=+127、左 lx 负
按键：A→0x0100、LT→0x0001、RT→0x0002、L3→0x0020
肩键：LB→0x4000（松开 0x0000，2026-12-09 补测）
```

## ⚠️ 供电坑（很重要）

**ST-Link 插着的时候，接收器一插上，CH9102 串口立刻变成 0 字节**（板子还在跑，IMU 计数正常，但串口无声）。拔掉 ST-Link 后一切正常。

- 电池电压 12.33V，电量正常；
- 判断是 ST-Link 的 3.3V 与板子电源互相顶，接收器负载下把 CH9102 的 UART 拉垮。

**烧录流程**：插 ST-Link → 编译烧录 → **拔掉 ST-Link** → 再插接收器测试。

## 幻尔原装手柄对照测试（2026-12-09）

原厂 HID 类本身是好的（`0x2563:0x0526/0x0575`），不需要改代码。实测：

| 项 | 结果 |
| --- | --- |
| 上电方式 | 推荐"先插接收器再开机"（原厂设计）；**2026-12-09 复测热插也正常**（含拔掉 ST-Link 后），早期一次热插后串口静默未能复现，判断为供电瞬态/手柄未配对时的偶发 |
| 帧率 | GAMEPAD ≈ 20Hz |
| 左摇杆前 / 后 | `ly = +127 / -128` |
| 左摇杆右 | `lx = +127` |
| A / B / X / Y | `0x0100` / `0x0200` / `0x0800` / `0x1000`（Cross / Circle / Square / Triangle） |
| L1（左肩键，按住/松开） | `0x4000` / `0x0000`（2026-12-09 补测，无卡键） |

> 幻尔手柄正面是 **A/B/X/Y 印字**（不是 PS 符号），映射与飞智保持一致，B2 里按键功能可以两套通用。

> 热插挂起是当前固件的已知问题（USB Host 在运行中枚举新设备时可能出异常）。在修复前，换手柄一律**断电 → 插接收器 → 上电**。

## 调试手段

新增全局计数器，可用 pyocd 直接读：

```bash
pyocd cmd -t stm32f407vetx --elf <axf> \
  -c "read32 xinput_dbg_init" -c "read32 xinput_dbg_fail" \
  -c "read32 xinput_dbg_reports" -c "read32 xinput_dbg_urb" \
  -c "read32 xinput_dbg_ep" -c "read32 xinput_dbg_len"
```

| 变量 | 含义 |
| --- | --- |
| `xinput_dbg_init` | 1 = 类初始化成功 |
| `xinput_dbg_fail` | 1 找接口 / 2 选接口 / 3 内存 / 4 端点 |
| `xinput_dbg_urb` | 最近 URB 状态（0 IDLE / 1 DONE / 2 NOTREADY / 3 ERROR / 4 STALL） |
| `tx_fail_count` | UART DMA 发送失败次数 |

## 主机测试（2026-12-10；2026-12-25 适配 C++）

报文解析已拆成纯函数 `xinput_parse.hpp`（`termite::xinput::ParseReport`），在 PC 上做 9 组断言 + 20 万帧随机输入 fuzz：

- A/B/X/Y、LB/RB、Start/Back/L3/R3、LT/RT 阈值；
- 十字键 9/13/15/11/0；
- int16 轴 → int8（含 +127、-128、-1 边界）；
- 多按键组合。

运行：`python firmware/tests/host/run_host_test.py --suite xinput`，或 CMake/ctest：
`ctest --test-dir build/host -R xinput`（CI 自动跑）。

## 1000Hz 轮询修复（2026-12-25）

现象：飞智有线直连时约每秒 0.5–2 个空档（卡顿）。用 usbmon 抓包确认手柄本身 1000Hz 持续上报（每秒 965–989 包、最大间隔 2ms），根因在 STM32 固件：

1. `StartDefaultTask` 每 1ms 调 `USBH_Process`，与 ST USB Host 库自带的 `USBH_Process_OS` 线程同时推进状态机 → 竞态丢帧。已删掉手写轮询，只留库线程；
2. `Sof_enable = DISABLE` 导致 SOF 节拍不走。改为 `ENABLE`；
3. `SOFProcess` 按 `bInterval`（1ms）设置 `GET_DATA` 时没有 `os_msg = USBH_URB_EVENT` 唤醒等待中的 USB Host 任务，URB 要等到别的消息才重提。补齐唤醒（与 ST HID 类一致）。

保留 300ms 失联停车 + `usb_host.c` 断开回调立即停车。

## B2 手柄直控底盘

已单独实现（代码完成、编译通过，未上车），见 `docs/固件补丁B2-手柄直控底盘.md`。

## 烧录记录

| 项 | 内容 |
| --- | --- |
| 固件基线 | 2026-11-26 补丁版（已确认 100% 匹配） |
| 编译 | Keil MDK，0 Error / 0 Warning，Code≈115.5KB |
| 烧录 | pyocd + ST-Link，118,784 字节 |
| 备份 | 改动前的全片备份见 `firmware/backup/`（11-26） |

## 2026-12-25 C++ 重编（已烧录）

- Keil MDK / armclang 6.24，0 Error / 0 Warning（含 `0004` CAN 节点与 `0005` 右转方向修复）；
- Code 126,688 B，RO-data 2,912 B，RW-data 156 B，ZI-data 99,984 B；
- hex SHA256 `099A576105CDEE2706A6196E0B21C7FF7FC2859A89513AC6F6816D609EDF1822`；
- 产物：`firmware/build/20261225_160953_013eee4/RosRobotControllerM4.hex`（commit `013eee4`，dirty=false，2026-12-25 已通过 ST-Link 烧录）。
- 2026-12-25 幻尔官方手柄（原生 HID，2.4G 接收器）在同版固件架空复测：断电换接收器冷启动后摇杆、前轮偏转、L1 松手停车、拔接收器停车、Y/A 速度键均正常（用户反馈“应该都是没问题的”）；换手柄仍需断电冷启动，避免热插。
