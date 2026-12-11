# CAN 接线与上电 checklist

> 适用：RRC-M4 **V1.2** + USB-CAN + Jetson Nano。  
> 硬件依据：`docs/CAN厂商资料与例程分析.md`；协议：`docs/CAN协议.md`。  
> **板上现固件仍是 `v0.9.0-firmware`，没有 CAN 节点代码**，不会主动发帧；CAN 集成固件已于 2026-12-12 编译通过（0 error / 0 warning）但尚未烧板。本文先保证接线、终端和适配器不出错，通信验收等烧录后再跑。

## 1. 先认接口

RRC-M4 V1.2 的 CAN 不在独立座上，在 **26 pin 扩展口 H1**：

| H1 引脚 | 信号 | 说明 |
| --- | --- | --- |
| **pin 24** | **CANH** | 接 USB-CAN CANH |
| **pin 23** | **CANL** | 接 USB-CAN CANL |
| pin 18 / 26 | GND | 建议接 USB-CAN GND |
| pin 25 | 5V | **不要碰**，和 pin 23 相邻 |
| pin 1 | 3V3 | 不要接 |

板上：

- **U2 = VP230**（SN65HVD230，3.3V 收发器）；
- **R23 = 120R**，固定跨接 CANH/CANL；
- H1 是 2×13、2.54 mm 排针，pin 23/24 在同一排、相邻。

> **接线坑**：pin 23 旁边就是 pin 25 的 5V。不要用单根杜邦线裸插，建议做 **2 pin 杜邦壳**（23/24 一对）并套热缩，避免滑到 5V。

## 2. 断电测量（可选）

> 正常万用表测量不会损坏元件，除非表笔打滑短路。  
> 没有把握/没有细表笔可以**跳过本节**，按 V1.2 原理图和 VP230 数据手册视为已知；上车前再复核。  
> 如果测，必须断电，USB-CAN 也拔掉。

全部断电，USB-CAN 也拔掉：

| 测点 | 期望 | 异常时查 |
| --- | --- | --- |
| H1 pin24 – pin23 | **约 120Ω** | 开路 → R23 没焊/虚焊；明显小于 120Ω → 板内短路 |
| H1 pin24 – GND | 高阻（>1MΩ） | 短路 → CANH 碰地/线破皮 |
| H1 pin23 – GND | 高阻（>1MΩ） | 短路 → CANL 碰地/线破皮 |
| H1 pin24 – 3V3 | 高阻 | 短路 → 查 H1 附近锡渣 |
| H1 pin23 – 5V | 高阻 | 短路 → 查是否碰 pin25 |

再把 USB-CAN 接上（仍然断电），如果它的 120R 已使能：

| 测点 | 期望 |
| --- | --- |
| H1 pin24 – pin23 | **约 60Ω**（两个 120R 并联） |

- 只有 120Ω → USB-CAN 端没有终端，需要补一个 120R；
- 约 40Ω → 多接了第三个 120R，拆掉；
- 接近 0Ω → 短路，先别上电。

上电后（只给 RRC-M4 上电，USB-CAN 先不插）：

| 测点 | 期望 |
| --- | --- |
| U2 pin3 – GND | **3.3V** |
| U2 pin8 – GND | 0V（RS 接地，高速模式） |
| U2 pin7 – pin6 | 约 120Ω（板内 R23） |

## 3. 接线

```text
RRC-M4 H1                    USB-CAN
pin 24  CANH ─────────────── CANH
pin 23  CANL ─────────────── CANL
pin 18  GND  ─────────────── GND
```

要求：

- CANH/CANL 用**双绞线**，台架 < 1 m，整车 < 5 m；
- 分支（stub）< 0.3 m；
- 屏蔽层只在 **USB-CAN/Jetson 端**接地，不要两端都接；
- 与电机动力线分开走，必须交叉时尽量 90°；
- 线束做应力释放，别让杜邦线拽着排针；
- 颜色只作辅助，**以 H1 丝印 pin 号为准**。

## 4. 上电顺序

1. 全部断电；
2. 接好 CANH/CANL/GND，检查没有碰 pin25 的 5V；
3. 给 RRC-M4 上电，量 U2 pin3 = 3.3V；
4. USB-CAN 插 Jetson，`dmesg` 看识别：
   - SLCAN：出现 `/dev/ttyACM*`；
   - candleLight/gs_usb：出现 `can0`；
5. 按适配器类型起 `can0`。

### 4.1 SLCAN（CANable 1.0 等，推荐给 L4T 4.9）

```bash
sudo slcand -o -s6 -t hw -S 500000 /dev/ttyACM0
sudo ip link set can0 up
ip -details link show can0
```

`-s6` 就是 500 kbps。`/dev/ttyACM0` 以实际枚举为准。

### 4.2 candleLight / gs_usb（CANable 2.0 等）

```bash
sudo ip link set can0 up type can bitrate 500000 sample-point 0.75 sjw 1 restart-ms 100
ip -details link show can0
```

> L4T R32.7.6（kernel 4.9）不一定带 `gs_usb`。如果 `can0` 不出现：
> `dmesg | tail`、`lsusb`、`sudo modprobe gs_usb` 依次查；
> 还是不行就把适配器刷成 SLCAN 固件，走 4.1。

### 4.3 当前阶段的预期

板上仍是 `v0.9.0-firmware`，没有 CAN 代码，所以：

- `candump -tz can0` **不会**看到 RRC-M4 心跳；
- 这是正常的，不代表接线错；
- 想先验证适配器，用第二路 USB-CAN，或把适配器切 loopback 自测：

```bash
sudo ip link set can0 down
sudo ip link set can0 type can loopback on
sudo ip link set can0 up
candump -tz can0 &
cangen can0 -g 100 -n 5
```

能收到自己发的帧，说明适配器和 SocketCAN 路径正常。

### 4.4 烧录 CAN 集成固件后的预期

2026-12-12 的 CAN 集成固件已编译通过（0 error / 0 warning），但**尚未烧板**。烧录后：

- `candump -tz can0` 应看到 **1 Hz** 的 `10F` 心跳，`data[0]` 低 4 位 = `2`（RRC-M4）；
- PING：
  ```bash
  cansend can0 232#0101000000000000
  ```
  应收到 `241` 应答，`data[0]=0x02`、`data[1]=0x01`、`data[2]=0x00`、`data[3]=0x04`、`data[4..7]=00 00 00 01`；
- 拔掉 CANL 若干秒：心跳 flags bit0（Bus-Off）置位；插回后自动恢复，心跳 flags 清零并补发一次上线事件。

## 5. 故障对策

| 现象 | 先查 | 处理 |
| --- | --- | --- |
| `can0` 不存在 | `dmesg`、`lsusb`、内核模块 | SLCAN 用 `slcand`；gs_usb 试 `modprobe gs_usb`；不行刷 SLCAN |
| 完全无帧 | 120R、CANH/CANL 是否反、GND、`ip link` | 断电量 60Ω；对调 CANH/CANL 试；确认 `can0` UP |
| 大量错误帧 / Bus-Off | 终端不匹配、波特率不一致、一根线断 | 两端各 120R；两端都 500 kbps；查 continuity |
| 电机一启动就掉总线 | EMI、地弹、线束并行 | 双绞、屏蔽单端接地、远离动力线、加磁环 |
| 能收到但发不出 | 收发器供电/焊接、TX 线 | 量 U2 pin3=3.3V；补焊 U2 pin1/4；换适配器试 |
| 接上 USB-CAN 后板子复位 | 地环路/浪涌 | 先共地再上电；USB-CAN 用带隔离的；避免热插拔大电流 |

## 6. 记录表

| 项目 | 记录 |
| --- | --- |
| 日期 | |
| 板子版本 | V1.2 |
| U2 丝印 | VP230 / SN65HVD230 |
| 断电 H1.24–23 | ____ Ω |
| 接 USB-CAN 后 H1.24–23 | ____ Ω |
| U2 pin3 电压 | ____ V |
| USB-CAN 型号 | |
| 固件/协议 | SLCAN / candleLight |
| `can0` 状态 | `ip -details link show can0` 输出粘贴 |
| 备注 | |

## 7. 安全

- **绝不能**把 CANH/CANL 接到 5V、3V3 或电池电压；
- 改线一律断电；
- 先共地，再上电；避免在电机大电流运行时插拔 CAN；
- 台架用短线和 2 pin 壳，别让 5V 排针裸露；
- 上车前确认线束固定、远离轮子和电机。

## 8. 上电前 30 秒自检

> 测量项没做可以按图视为满足；做了再打勾。

- [ ] H1 pin23/24 没有和 pin25(5V) 短路
- [ ] 断电 H1.24–23 约 120Ω（可选）
- [ ] 接 USB-CAN 后约 60Ω（或确认适配器无终端，可选）
- [ ] U2 pin3 上电 3.3V（可选）
- [ ] CANH/CANL 没有反（不确定就先按丝印）
- [ ] GND 已接
- [ ] `can0` 已 UP，500 kbps
- [ ] 知道当前固件还没有 CAN 心跳，不把“没帧”误判成接线故障
