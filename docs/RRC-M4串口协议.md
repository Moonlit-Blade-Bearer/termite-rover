# RRC-M4 串口协议手册

> 适用：幻尔 RosRobotControllerM4（STM32F407VET6）ROS 协议口（UART3）。
> 依据源码：`Hiwonder/Misc/packet.c`、`Hiwonder/System/packet_handle.c`、
> `Hiwonder/Portings/packet_reports.h`、`Hiwonder/Misc/checksum.c`。
> 固件基线：2026-12-11（含 B1/B2 与协议入口加固）。

## 1. 物理层

| 项 | 值 |
| --- | --- |
| 波特率 | **1,000,000** |
| 数据格式 | 8N1，无流控 |
| 板载转换 | CH9102（PC 上 `1A86:55D4`，Jetson 上 `/dev/rrc`） |
| 方向 | 全双工；同一帧格式双向使用 |

> 板子另有一个 Type-C 调试口（115200），只用于烧录/日志，不要和协议口混淆。

## 2. 帧格式

```
偏移  长度  字段
0     1     0xAA
1     1     0x55
2     1     function
3     1     data_length
4     N     data[data_length]
4+N   1     crc8
```

- 多字节整数/浮点均为 **小端**（ARM）；
- `data_length` 为 payload 字节数，0–255；
- 整帧长度 = `data_length + 5`；
- 解析器只接受 `function < 10`（`PACKET_FUNC_NONE` 之前），CRC 错误整帧丢弃。

### CRC-8

覆盖范围：`function + data_length + data`，**不含** `0xAA 0x55` 和 CRC 字节本身。

参数：CRC-8/MAXIM，多项式 `0x31`（反射写法 `0x8C`），初值 `0x00`，无最终异或。

```python
def crc8(data: bytes) -> int:
    crc = 0
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = ((crc >> 1) ^ 0x8C) if (crc & 1) else (crc >> 1)
    return crc & 0xFF
```

## 3. 功能号

| 值 | 名称 | 方向 | 用途 |
| --- | --- | --- | --- |
| 0 | `SYS` | 板 → 上位机 | 电池电压等系统信息 |
| 1 | `LED` | 上位机 → 板 | LED 闪烁 |
| 2 | `BUZZER` | 上位机 → 板 | 蜂鸣器 |
| 3 | `MOTOR` | 上位机 → 板 | 电机速度 |
| 4 | `PWM_SERVO` | 双向 | PWM 舵机控制/读取 |
| 5 | `BUS_SERVO` | 双向 | 总线舵机控制/读取 |
| 6 | `KEY` | 板 → 上位机 | 按键事件 |
| 7 | `IMU` | 板 → 上位机 | IMU 原始数据 |
| 8 | `GAMEPAD` | 板 → 上位机 | 手柄状态 |
| 9 | `SBUS` | 板 → 上位机 | SBUS 接收机通道 |

> 板端只注册了 LED / BUZZER / MOTOR / PWM_SERVO / BUS_SERVO 的接收回调；
> 其余功能号从上位机发来会被忽略。

## 4. 上位机 → 板

### 4.1 LED（func 1）

```c
#pragma pack(1)
typedef struct {
    uint8_t  led_id;     // 固定 1
    uint16_t on_time;    // ms
    uint16_t off_time;   // ms
    uint16_t repeat;     // 次数
} LedCommandTypeDef;     // 7 字节
```

LED ID 从 1 开始；本板只有 1 个。

### 4.2 蜂鸣器（func 2）

```c
typedef struct {
    uint16_t freq;       // Hz
    uint16_t on_time;    // ms
    uint16_t off_time;   // ms
    uint16_t repeat;
} BuzzerCommandTypeDef;  // 8 字节
```

### 4.3 电机（func 3）

速度单位：**rps（转/秒）**。固件通过 `encoder_motor_set_speed()` 按电机
`rps_limit` 限幅；ID 为 0–3。

| cmd | 含义 | payload |
| --- | --- | --- |
| 0 | 单电机 | `uint8 motor_id, float speed`（6 字节） |
| 1 | 多电机 | `uint8 motor_num, {uint8 motor_id, float speed}[]`（2 + 5n） |
| 2 | 单电机停止 | `uint8 motor_id`（2 字节） |
| 3 | 按掩码停止 | `uint8 motor_mask`（2 字节，bit0–3） |

多电机 `motor_num ≤ 4`，且必须与 `data_length` 一致；非法帧直接丢弃。

示例（0 号电机 1 rps）：

```
AA 55 03 06 00 00 00 00 80 3F 9B
```

### 4.4 PWM 舵机（func 4）

ID 从 1 开始，范围 1–4；`pulse` 为舵机脉宽（通常 500–2500）。

| cmd | 含义 | payload |
| --- | --- | --- |
| 0x01 | 多舵机 | `uint16 duration, uint8 servo_num, {uint8 servo_id, uint16 pulse}[]`（4 + 3n） |
| 0x03 | 单舵机 | `uint16 duration, uint8 servo_id, uint16 pulse`（6 字节） |
| 0x05 | 读当前位置 | `uint8 servo_id`（2 字节） |
| 0x07 | 设置偏差 | `uint8 servo_id, int8 offset`（3 字节） |
| 0x09 | 读偏差 | `uint8 servo_id`（2 字节） |

响应见 5.6。

### 4.5 总线舵机（func 5）

ID 从 1 开始（常见 1–253）；位置范围通常 500–2500。

| cmd | 含义 | 请求 payload | 响应长度 |
| --- | --- | --- | --- |
| 0x01 | 多舵机位置 | `uint16 duration, uint8 servo_num, {uint8 id, uint16 pos}[]`（4 + 3n） | 无 |
| 0x03 | 多舵机停止 | `uint8 servo_num, uint8 id[]`（2 + n） | 无 |
| 0x05 | 读位置 | `uint8 servo_id` | 5（int16） |
| 0x07 | 读输入电压 | `uint8 servo_id` | 5（uint16 mV） |
| 0x09 | 读温度 | `uint8 servo_id` | 4（uint8 ℃） |
| 0x0B | 卸载动力 | `uint8 servo_id` | 无 |
| 0x0C | 加载动力 | `uint8 servo_id` | 无 |
| 0x0D | 读动力状态 | `uint8 servo_id` | 4 |
| 0x10 | 写 ID | `uint8 servo_id, uint8 new_id` | 无 |
| 0x12 | 读 ID | `uint8 servo_id` | 4 |
| 0x20 | 设置偏差 | `uint8 servo_id, int8 deviation` | 无 |
| 0x22 | 读偏差 | `uint8 servo_id` | 4 |
| 0x24 | 保存偏差 | `uint8 servo_id` | 无 |
| 0x30 | 设置角度限位 | `uint8 servo_id, uint16 min, uint16 max` | 无 |
| 0x32 | 读角度限位 | `uint8 servo_id` | 7（两个 uint16） |
| 0x34 | 设置电压限位 | `uint8 servo_id, uint16 min, uint16 max` | 无 |
| 0x36 | 读电压限位 | `uint8 servo_id` | 7 |
| 0x38 | 设置温度限位 | `uint8 servo_id, uint8 max` | 无 |
| 0x3A | 读温度限位 | `uint8 servo_id` | 4 |

> 0x01/0x03 的 `servo_num` 必须与 `data_length` 一致，否则整帧丢弃。

## 5. 板 → 上位机

### 5.1 SYS：电池电压

`sub_cmd = 0x04`，共 3 字节：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| sub_cmd | uint8 | 0x04 |
| voltage | uint16 | mV，例如 12333 = 12.333 V |

### 5.2 KEY：按键事件

2 字节：`uint8 key_id, uint8 event`。

`event` 位定义（可组合）：

| 位 | 含义 |
| --- | --- |
| 0x01 | 按下 |
| 0x02 | 长按 |
| 0x04 | 长按重复触发 |
| 0x08 | 从长按中松开 |
| 0x10 | 从短按中松开 |
| 0x20 | 单击 |
| 0x40 | 双击 |
| 0x80 | 三连击 |

### 5.3 IMU：原始数据

24 字节，6 个 `float`（小端）：

```text
accel.x, accel.y, accel.z, gyro.x, gyro.y, gyro.z
```

单位为 QMI8658 驱动配置下的原始换算值（上位机 EKF 直接使用该序列）。

### 5.4 GAMEPAD：手柄状态

7 字节：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| buttons | uint16 | 按键位（见 B1 文档） |
| hat | uint8 | 9/13/15/11/0 |
| lx/ly/rx/ry | int8 ×4 | -128–127，Y 向上为正 |

### 5.5 SBUS：接收机通道

36 字节：

```c
typedef struct {
    int16_t channels[16];
    uint8_t ch17;
    uint8_t ch18;
    uint8_t signal_loss;
    uint8_t fail_safe;
} PacketReportSBusTypeDef;
```

### 5.6 舵机响应

PWM 舵机（func 4）响应统一为 `uint8 servo_id, uint8 sub_command, uint8 args[]`：

| 原 cmd | 响应长度 | args |
| --- | --- | --- |
| 0x05 | 4 | 当前位置（uint16） |
| 0x07 | 无响应 | — |
| 0x09 | 3 | 偏差（int8） |

总线舵机（func 5）响应为 `uint8 servo_id, uint8 sub_command, uint8 success, uint8 args[8]`，
实际发送长度按命令为 3/4/5/7 字节：

| 原 cmd | 长度 | args |
| --- | --- | --- |
| 0x05 | 5 | int16 位置 |
| 0x07 | 5 | uint16 电压 mV |
| 0x09 | 4 | uint8 温度 |
| 0x0D | 4 | uint8 动力状态 |
| 0x12 | 4 | uint8 ID |
| 0x22 | 4 | int8 偏差 |
| 0x32 / 0x36 | 7 | 两个 uint16 限位 |
| 0x3A | 4 | uint8 温度限位 |

## 6. 示例帧

### 6.1 全部电机停止（掩码 0x0F）

```
AA 55 03 02 03 0F D3
```

### 6.2 LED 1 亮 100ms、灭 100ms、1 次

```
AA 55 01 07 01 64 00 64 00 01 00 0C
```

### 6.3 0 号电机 1 rps

```
AA 55 03 06 00 00 00 00 80 3F 9B
```

## 7. 时序与安全

- **心跳**：任意 CRC 正确的帧都会刷新 `packet_last_host_rx_tick`；
  超过 500ms 没有合法帧，固件把 4 个电机目标速度清零（补丁 A）。
- **手柄仲裁**：手柄接管期间（B2），固件丢弃 `MOTOR` 帧；
  松开摇杆 1 秒后交还 ROS；300ms 收不到手柄帧立即停车。
- **入口加固**：所有命令都检查 `data_length`、`motor_id`、`servo_id`、`servo_num`；
  畸形帧静默丢弃，不修改任何状态。
- **限幅**：电机速度经 `rps_limit` 限幅；PWM/总线舵机位置由各自驱动限幅。
- **XInput 限流**：USB 手柄报文最多 10ms 上报一次，与 UART 协议无关。

## 8. 相关文档

- `docs/固件补丁A-上位机失联看门狗.md`
- `docs/固件补丁B1-XInput手柄.md`
- `docs/固件补丁B2-手柄直控底盘.md`
- `docs/固件协议入口加固.md`
- `docs/接线与上电checklist.md`
