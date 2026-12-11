# CAN 协议 v1.0（冻结）

> 状态：**v1.0 冻结（2026-12-11）**。ID 分配、报文布局、错误码、心跳/离线语义不再改；新增字段走 v1.1。  
> 硬件前提已确认：RRC-M4 V1.2 实物与原理图一致，板载 **VP230 + 120R**。  
> 适用范围：Jetson ↔ RRC-M4 ↔ 辅助传感器节点。**底盘运动仍走 UART，CAN 不接管底盘。**  
> 参考实现：Python `can_protocol.py` / `can_node.py`；C host 副本 `firmware/tests/host/can_codec/`；固件树 `Hiwonder/Peripherals/` + `Hiwonder/Portings/can_porting.c`（由 `0004` 补丁加入）。

## 1. 物理层

| 项目 | 定值 |
| --- | --- |
| 标准 | 经典 CAN 2.0A（11 位标准 ID） |
| 波特率 | **500 kbps** |
| 采样点 | 75%（12 TQ：BS1=8、BS2=3、SJW=1） |
| 帧类型 | 只发数据帧；不用远程帧（RTR） |
| 最大负载 | 8 字节 |
| CAN FD | **不支持**（VP230 上限 1 Mbps） |

### 1.1 接线

RRC-M4 的 CAN 在 26 pin 扩展口 **H1** 上，没有独立 CAN 座。接线、终端测量和上电顺序见 [CAN接线与上电checklist.md](CAN接线与上电checklist.md)：

| H1 引脚 | 信号 | 接到 USB-CAN |
| --- | --- | --- |
| pin 24 | CANH | CANH |
| pin 23 | CANL | CANL |
| pin 18 / 26 | GND | GND（建议接） |

### 1.2 终端电阻

- 板上 **R23 = 120R** 固定跨接 CANH/CANL，是一端；
- USB-CAN 端需要另一个 120R：
  - 适配器自带（CANable 等多数板载，部分带跳线）→ 打开；
  - 没有 → 在 CANH/CANL 之间补一个 120R；
- 两端各 120R，总线约 **60Ω**。不要再加第三个。

### 1.3 线束

- 用双绞线（CANH/CANL 一对），长度尽量短，台架 < 1 m、整车 < 5 m；
- 分支（stub）< 0.3 m；
- 屏蔽层建议只在 Jetson 端接地，避免地环路；
- 电机动力线与 CAN 线分开走，避免并行。

## 2. 链路层约定

- 11 位标准 ID，DLC 0–8；
- 多字节整数一律 **小端（LE）**；
- 所有节点默认 **自动重传开启**（NART=DISABLE），应用层用 seq + 超时去重；
- 总线关闭（Bus-Off）自动恢复，建议 `ABOM=ENABLE`，恢复后上报一次事件；
- 不使用 CANopen/NMEA2000 等上层协议，保持裸帧。

## 3. ID 分配

11 位 ID 拆成三段：

```text
bit10..8   bit7..4    bit3..0
优先级     消息类型    目标节点
```

```text
ID = (priority << 8) | (type << 4) | dest
```

### 3.1 优先级（bit10..8）

| 值 | 用途 |
| --- | --- |
| 0 | 急停/安全事件（最高） |
| 1 | 心跳、状态、告警 |
| 2 | 命令/应答 |
| 3 | 实时传感器数据 |
| 4 | 常规传感器数据 |
| 5 | 配置、时间同步 |
| 6 | 日志文本（保留） |
| 7 | 调试（最低） |

### 3.2 消息类型（bit7..4）

| 值 | 类型 | 方向 |
| --- | --- | --- |
| 0x0 | 心跳/状态 | 所有节点 → 广播 |
| 0x1 | 毫米波目标 | 传感器节点 → Jetson |
| 0x2 | 环境量（温湿度/声学） | 传感器节点 → Jetson |
| 0x3 | 命令 | Jetson → 节点 |
| 0x4 | 命令应答 | 节点 → Jetson |
| 0x5 | 事件/告警 | 节点 → 广播或 Jetson |
| 0x6 | 保留（日志走 UART/文件） | — |
| 0x7 | 时间同步 | Jetson → 广播 |
| 0x8–0x9 | 保留（参数走 5.2 命令 0x05/0x06） | — |
| 0xA | Bootloader | 保留 |
| 0xB–0xF | 保留 | — |

### 3.3 节点号（bit3..0）

| 值 | 节点 |
| --- | --- |
| 0x1 | Jetson（USB-CAN） |
| 0x2 | RRC-M4（F407） |
| 0x3 | 辅助传感器节点（毫米波/声学桥；首版用第二路 USB-CAN 或 `cangen` 模拟） |
| 0x4 | 臂端 Pi5（**不上 CAN**，仅保留编号） |
| 0x5–0xE | 预留 |
| 0xF | 广播 |

### 3.4 常用 ID 速查

| 报文 | 优先级 | 类型 | 目标 | ID |
| --- | --- | --- | --- | --- |
| 心跳（广播） | 1 | 0 | F | `0x10F` |
| 事件（广播） | 1 | 5 | F | `0x15F` |
| 命令 → RRC-M4 | 2 | 3 | 2 | `0x232` |
| 命令 → 传感器节点 | 2 | 3 | 3 | `0x233` |
| 应答 → Jetson | 2 | 4 | 1 | `0x241` |
| 毫米波目标 → Jetson | 3 | 1 | 1 | `0x311` |
| 环境量 → Jetson | 4 | 2 | 1 | `0x421` |
| 时间同步（广播） | 5 | 7 | F | `0x57F` |

## 4. 公共负载头

所有报文第 0 字节统一为：

```text
bit7..4  seq   发送序号，0..15 循环；普通帧每发一帧 +1，应答帧复制请求帧的 seq
bit3..0  src   源节点号
```

接收端用 `(src, seq)` 做短窗口去重；传感器数据重复可忽略，命令重复直接丢弃。

## 5. 报文定义

### 5.1 心跳/状态（type 0x0，广播，ID `0x10F`）

周期 **1000 ms**，超时 **3000 ms** 判离线。DLC=8。  
各节点心跳初相位错开 0–200 ms，避免同 ID 同时发送；真撞上由 CAN 仲裁处理，不会丢帧，只会多一点延迟。

| 字节 | 内容 |
| --- | --- |
| 0 | `seq<<4 \| src` |
| 1 | state：0=BOOT，1=OK，2=WARN，3=ERROR，4=SAFE |
| 2 | error_code（见 6.1） |
| 3 | flags（见下） |
| 4–5 | uptime_s，uint16 LE |
| 6 | TEC（发送错误计数） |
| 7 | REC（接收错误计数） |

flags：

| 位 | 含义 |
| --- | --- |
| bit0 | 当前 Bus-Off |
| bit1 | Error-Passive |
| bit2 | RX FIFO 溢出过 |
| bit3 | TX 失败过 |
| bit4 | 传感器超时 |
| bit5 | 低压 |
| bit6 | 看门狗复位过 |
| bit7 | 保留 |

### 5.2 命令（type 0x3，Jetson → 节点，ID `0x23N`）

DLC=8。

| 字节 | 内容 |
| --- | --- |
| 0 | `seq<<4 \| src` |
| 1 | cmd |
| 2–7 | 参数（6 字节，按命令定义） |

| cmd | 名称 | 参数 | 说明 |
| --- | --- | --- | --- |
| 0x01 | PING | 无 | 探活，应答带版本 |
| 0x02 | SET_REPORT_PERIOD | uint16 ms（字节2–3） | 1–1000 ms |
| 0x03 | SENSOR_START | sensor_id（字节2） | 启动指定传感器 |
| 0x04 | SENSOR_STOP | sensor_id（字节2） | 停止指定传感器 |
| 0x05 | SET_PARAM | param_id（2–3）+ uint32（4–7） | 写参数 |
| 0x06 | GET_PARAM | param_id（2–3） | 读参数 |
| 0x07 | CLEAR_ERROR | 无 | 清锁存错误 |
| 0x08–0xFF | 保留 | — | 未知命令回应答 1 |

> **安全约束**：CAN 命令只允许传感器配置/查询，不包含电机、舵机、底盘运动指令。底盘运动只走 UART + ROS 仲裁。

### 5.3 命令应答（type 0x4，节点 → Jetson，ID `0x24N`）

DLC=8。

| 字节 | 内容 |
| --- | --- |
| 0 | `seq<<4 \| src`，**seq 复制请求帧的 seq** |
| 1 | cmd（回显） |
| 2 | result（见下） |
| 3 | data_len（0–4） |
| 4–7 | data，uint32 LE（不足 4 字节高位补 0） |

| result | 含义 |
| --- | --- |
| 0 | OK |
| 1 | 未知命令 |
| 2 | 参数错误 |
| 3 | 忙 |
| 4 | 未就绪 |
| 5 | 拒绝（状态不允许） |
| 6 | 超时 |
| 7 | 内部错误 |

约定：

- **同一节点同时只允许一个未完成命令**，不做流水线；
- 请求方用 `(src=应答节点, seq=请求 seq, cmd)` 匹配应答；
- PING：`data_len=4`，data 为固件版本 `major.minor.patch.build`；
- GET_PARAM：`data_len=4`，data 为参数值；
- SET_PARAM：`data_len=0`，只回 result。

### 5.4 毫米波目标（type 0x1，传感器节点 → Jetson，ID `0x311`）

DLC=8，默认 10 Hz/目标。

| 字节 | 内容 |
| --- | --- |
| 0 | `seq<<4 \| src` |
| 1 | `sensor_id<<4 \| target_id` |
| 2–3 | range_mm，uint16 LE |
| 4–5 | velocity_mm_s，int16 LE（正=靠近，负=远离） |
| 6 | angle_deg，int8（-90..90，0=正前方） |
| 7 | confidence，0–100（%） |

约定：

- `target_id = 0xF` 表示“存在但未分目标”的汇总帧，此时速度/角度填 0；
- 多目标时每个目标一帧，target_id 0–14；
- 原始点云不走 CAN，仍走 IWR6843 的 USB/UART。

### 5.5 环境量（type 0x2，传感器节点 → Jetson，ID `0x421`）

DLC=8，默认 1 Hz。

| 字节 | 内容 |
| --- | --- |
| 0 | `seq<<4 \| src` |
| 1 | `sensor_id<<4 \| channel` |
| 2–3 | temperature_c_x100，int16 LE |
| 4–5 | humidity_rh_x100，uint16 LE |
| 6–7 | acoustic_dba_x10，uint16 LE |

没有的通道填 0xFFFF 表示无效。

### 5.6 事件/告警（type 0x5，广播或 Jetson，ID `0x15F`/`0x151`）

DLC=8。

| 字节 | 内容 |
| --- | --- |
| 0 | `seq<<4 \| src` |
| 1 | event_code |
| 2–3 | event_data，uint16 LE |
| 4–7 | timestamp_ms，uint32 LE（节点 uptime 毫秒） |

| event_code | 含义 |
| --- | --- |
| 0x01 | 过流 |
| 0x02 | 低压 |
| 0x03 | 过温 |
| 0x04 | 传感器超时 |
| 0x05 | CAN Bus-Off |
| 0x06 | CAN RX 溢出 |
| 0x07 | 命令被拒绝 |
| 0x08 | 看门狗复位 |
| 0x09 | 急停（预留） |
| 0x0A | 节点上线 |
| 0x0B | 节点离线（由 Jetson 代发） |

### 5.7 时间同步（type 0x7，Jetson → 广播，ID `0x57F`，可选）

DLC=8，周期 10 s。当前 Jetson 已有 chrony，F407 无 RTC，此报文用于给事件打时间戳；第一版可不实现。

| 字节 | 内容 |
| --- | --- |
| 0 | `seq<<4 \| src` |
| 1 | flags：bit0=request，bit1=response |
| 2–5 | unix_ms，uint32 LE（低 32 位） |
| 6–7 | sub_ms，uint16 LE（0–999） |

## 6. 错误码与状态

### 6.1 error_code

| 值 | 含义 |
| --- | --- |
| 0x00 | 无错误 |
| 0x01 | CAN Bus-Off |
| 0x02 | CAN Error-Passive |
| 0x03 | CAN RX 溢出 |
| 0x04 | CAN TX 超时 |
| 0x05 | 传感器超时 |
| 0x06 | 传感器数据无效 |
| 0x07 | 未知命令 |
| 0x08 | 参数越界 |
| 0x09 | 状态不允许 |
| 0x0A | 内部错误 |
| 0x0B | 看门狗复位 |
| 0x0C | 低压 |
| 0x0D | 过温 |
| 0x0E–0xFF | 保留 |

### 6.2 节点状态机

```text
BOOT → OK
         ├─ 可恢复告警 → WARN → OK
         ├─ 不可恢复错误 → ERROR（等待 CLEAR_ERROR/复位）
         └─ 安全事件 → SAFE（只应答，不执行新命令）
```

### 6.3 离线判定

Jetson 侧维护每个节点最后一次心跳时间：

- 3 s 无心跳 → 标记离线，发事件 `0x0B`（Jetson 代发，src=0x1）；
- 重新收到心跳 → 标记在线，发事件 `0x0A`；
- 离线不影响底盘 UART 控制。

## 7. 时序与总线负载

| 项目 | 值 |
| --- | --- |
| 心跳周期 | 1000 ms |
| 心跳超时 | 3000 ms |
| 传感器默认周期 | 100 ms（10 Hz），可配 1–1000 ms |
| 命令重试 | 最多 3 次，间隔 50 ms |
| 命令应答超时 | 100 ms |
| Bus-Off 恢复 | 自动，约 100 ms 后重试 |

500 kbps 下，8 字节标准帧约 220–260 µs。按 3 节点、每节点 10 Hz 传感器 + 1 Hz 心跳估算：

```text
30 帧/s × 0.26 ms ≈ 7.8 ms/s ≈ 0.8% 总线负载
```

余量很大，后续加节点/提高频率都够用。

## 8. 测试与验收

### 8.1 台架

1. Jetson 起 `can0`：

   ```bash
   sudo ip link set can0 down
   sudo ip link set can0 up type can bitrate 500000 sample-point 0.75 sjw 1 restart-ms 100
   ip -details link show can0
   ```

2. 监听：

   ```bash
   candump -tz can0
   ```

3. 预期 1 s 内看到 RRC-M4 心跳 `0x10F`，负载第 1 字节 state=1。

4. 发 PING：

   ```bash
   cansend can0 232#0101000000000000
   ```

   （byte0=0x01 表示 seq=0、src=1；byte1=0x01 是 PING）

   预期收到 `0x241` 应答，result=0。

### 8.2 错误注入

- 拔掉 CANL：观察 Bus-Off，心跳 flags bit0 置位；插回后自动恢复；
- 拔掉终端电阻：短距离可能仍通，但错误计数上升，不作为验收状态；
- 发送未知命令：应答 result=1；
- 发送错误 DLC：节点忽略，不崩溃。

### 8.3 24h 浸泡

- 节点：Jetson + RRC-M4 + 一个模拟节点（第二个 USB-CAN 或 `cangen`）；
- 统计：

  ```bash
  ip -s -d link show can0
  ```

- 验收：
  - `bus_error`、`error_warning`、`error_passive`、`bus_off` 均为 0（启动阶段除外）；
  - 心跳丢失 < 0.1%；
  - RX FIFO 溢出 0；
  - 无节点死机/复位。

## 9. 实现要点（T11.3）

### 9.1 STM32 bxCAN

```c
/* APB1 = 42 MHz */
hcan1.Init.Prescaler = 7;          /* 6 MHz */
hcan1.Init.TimeSeg1 = CAN_BS1_8TQ;
hcan1.Init.TimeSeg2 = CAN_BS2_3TQ;
hcan1.Init.SyncJumpWidth = CAN_SJW_1TQ;  /* 500 kbps，采样点 75% */
hcan1.Init.Mode = CAN_MODE_NORMAL;
hcan1.Init.AutoBusOff = ENABLE;
hcan1.Init.AutoRetransmission = ENABLE;
hcan1.Init.AutoWakeUp = DISABLE;
hcan1.Init.ReceiveFifoLocked = DISABLE;
hcan1.Init.TimeTriggeredMode = DISABLE;
hcan1.Init.TransmitFifoPriority = ENABLE;
```

- PD0/PD1 配 `GPIO_AF9_CAN1`，无上下拉；
- 滤波器：两个 32 位掩码 bank，一个收本节点 ID（mask 低 4 位），一个收广播 `0xF`；也可以先接收全部、软件过滤；
  - 位时序/滤波器寄存器值已做主机测试：`firmware/rrc-m4-src/Hiwonder/Peripherals/can_bxcan.c/.h`（42 MHz → 7/8/3/1；标准 ID `id<<5`；目标节点 + 广播两 bank）；
- RX FIFO0 中断优先级在**数值上不小于** `configLIBRARY_MAX_SYSCALL_INTERRUPT_PRIORITY`（通常 5），建议设 6；否则中断里不能调 FreeRTOS 的 FromISR API；
- 中断里只做 `HAL_CAN_GetRxMessage` + 入 FreeRTOS 队列（16 帧静态队列），解析放任务；
- 发送用 `HAL_CAN_AddTxMessage`，检查空邮箱，最多等 10 ms（`osDelay(1)` 重试），不忙等；
- 心跳任务 1 Hz，传感器任务按配置周期；RRC 任务栈 1 KB 静态分配，RX 队列 16 帧静态分配；
- Bus-Off 由 `ABOM=ENABLE` 自动恢复；任务轮询 ESR，恢复后补发一次 Bus-Off 事件和上线事件，不重复 `HAL_CAN_Start`。

### 9.2 Jetson 侧

- USB-CAN 走 SocketCAN，`can-utils` + `python-can`；
- ROS2 节点建议命名 `can_bridge`：
  - 收 `0x10F` → `/can/heartbeat`；
  - 收 `0x311` → `/can/mmwave_target`；
  - 收 `0x15F` → `/can/event`；
  - 发命令服务 `/can/send_command`；
- 时间戳用 Jetson 收到帧的时刻（`CLOCK_REALTIME`），需要更准再启用 5.7 时间同步。

### 9.3 参数表

| param_id | 名称 | 类型 | 读/写 |
| --- | --- | --- | --- |
| 0x0001 | report_period_ms | uint16 | 读写 |
| 0x0002 | sensor_enable_mask | uint16 | 读写 |
| 0x0003 | fw_version | uint32 | 只读 |
| 0x0004 | node_id | uint8 | 只读 |
| 0x0005 | can_bitrate | uint32 | 只读（固定 500000） |

### 9.4 参考实现（PC 端，无硬件）

纯 Python 编解码已经写进 `termite_bringup`：

- `ros2_ws/src/termite_bringup/termite_bringup/can_protocol.py`：ID/帧/报文编解码，无 ROS、无 `python-can` 依赖；
- `ros2_ws/src/termite_bringup/termite_bringup/can_node.py`：节点状态机（心跳、命令/应答、参数、传感器开关、`PeerMonitor` 离线监控）；
- `ros2_ws/src/termite_bringup/test/test_can_protocol.py`：27 项边界测试（已知字节、往返、非法值、DLC、目标节点、序号回绕）；
- `ros2_ws/src/termite_bringup/test/test_can_node.py`：26 项状态机测试（心跳周期、PING/ACK、参数读写、状态拒绝、上线/离线）；
- `scripts/can_virtual_smoke.py`：用 `python-can` 的 virtual 总线跑 PING→ACK，不需要 USB-CAN；
- `scripts/can_virtual_bus.py`：3 节点（Jetson/RRC/传感器）压缩时间模拟，覆盖心跳、PING/ACK、参数、Bus-Off 拒命令、离线/恢复；
  - **24h 压缩模拟（2026-12-12）**：`--duration 86400 --step-ms 20`，协议时间 86,400 s、实际 13.38 s；172,772 心跳、17,285 命令、17,284 OK + 1 REJECTED、0 bad。注意这是逻辑时间压缩，不是真实 24h/硬件浸泡；
- `can/termite.dbc` + `scripts/can_dbc_check.py`：9 条报文，`cantools` 校验与 Python 逐字节一致；
- `firmware/tests/host/can_codec/can_protocol.c/.h`：v1.0 可移植 C 实现（host 副本），10 组 gcc 主机测试，已知字节与 Python 完全一致；
- `firmware/tests/host/can_codec/can_node.c/.h`：节点状态机（host 副本），8 组主机测试（心跳/命令/应答/参数/Boot 限制/事件/seq 回绕）；
- `firmware/rrc-m4-src/Core/Src/can.c`：bxCAN 500 kbps、双 bank 滤波器、PD0/PD1 AF9、NVIC 6；
- `firmware/rrc-m4-src/Hiwonder/Portings/can_porting.c`：FreeRTOS 任务、16 帧 RX 队列、1 Hz 心跳、ACK、Bus-Off 恢复/事件；
- 全量 pytest 137 项通过，纯逻辑模块覆盖率约 96%。

```bash
python scripts/can_virtual_smoke.py
# OK: PING -> ACK over python-can virtual bus
```

用法：

```python
from termite_bringup import can_protocol as can

frame = can.encode_heartbeat(can.Heartbeat(src=can.NODE_RRC, uptime_s=123))
hb = can.decode_heartbeat(frame)

cmd = can.ping(dest=can.NODE_RRC, seq=0)
ack = can.Ack(src=can.NODE_RRC, dest=can.NODE_JETSON,
              cmd=cmd.cmd, seq=cmd.seq, result=can.RESULT_OK,
              data=bytes([1, 0, 0, 0]))
```

后续 ROS2 `can_bridge` 和固件 C 实现都以这套常量为准，避免两边各写一份 ID 表。

## 10. 已定与待定

### 10.1 已定（2026-12-11）

1. **第三个节点 = 辅助传感器节点 `0x3`**，不把臂端 Pi5 拉上 CAN：
   - 最终架构目标是“无 Pi5 也能全功能稳定”，Pi5 上 CAN 会制造反向依赖；
   - `0x3` 用于毫米波/声学桥，真实硬件用独立 MCU + VP230（首版不买，先用第二路 USB-CAN 或 `cangen` 模拟）；
   - 24h 验收按 3 个逻辑节点跑：Jetson `0x1` + RRC-M4 `0x2` + 模拟节点 `0x3`。

### 10.2 待定

1. Jetson 侧 USB-CAN 具体型号（CANable 2.0 / SLCAN / 其他）——决定 120R 跳线和驱动；
2. 时间同步 5.7 第一版是否实现——建议先不做，用 Jetson 收帧时间；
3. 11 位 ID 是否够用——当前够；若以后要兼容厂商 29 位例程，再升 v0.2，不建议混用。

### 10.3 冻结与实现顺序

- **2026-12-11 已冻结为 v1.0**：ID 表、命令集、应答匹配、错误码、心跳/离线语义确认完毕；
- **C 编解码 + 10 组 gcc 主机测试已完成**：host 副本在 `firmware/tests/host/can_codec/`，与 Python 已知字节逐字节一致；
- **bxCAN 驱动集成已完成（2026-12-12）**：`0004-can-firmware.patch` 新增固件树副本、HAL/IRQ/FreeRTOS 队列/1 Hz 心跳/命令应答/Bus-Off 事件；`build_firmware.ps1` 编译 **0 error / 0 warning**，尚未烧板；
- USB-CAN 只影响真实总线联调，PC 端 C 编解码和固件编译不需要它；
- 剩余顺序：USB-CAN 台架 → 3 节点 24h 浸泡。

## 11. 变更记录

| 版本 | 日期 | 内容 |
| --- | --- | --- |
| **v1.0** | 2026-12-11 | **冻结**：经典 CAN 2.0A / 500 kbps / 11 位 ID；Python + C 编解码、DBC、10 组 C 主机测试 |
| v0.1 | 2026-12-11 | 首版：500 kbps、经典帧、11 位 ID、心跳/命令/传感器/事件 |
