# can_protocol v1.0（可移植 C 编解码）

对应 [docs/CAN协议.md](../../../docs/CAN协议.md) v1.0：

- 经典 CAN 2.0A，11 位 ID，500 kbps；
- 心跳、命令、应答、毫米波、环境量、事件、时间同步；
- 小端字节序，`CanFrame` 固定 8 字节；
- 无 HAL / RTOS / 动态分配，只用 `stdint.h` + `string.h`。

## 当前定位

这是**主机测试版**，放在 `firmware/tests/host/can_codec/`，尚未接入 Keil 工程。
等 bxCAN 驱动（T11.3）开始时，把 `can_protocol.c/.h` 复制进固件源码树即可，
接口按 `CanFrame` + `CanXxx` 结构体设计，不依赖 STM32 HAL。

`can_bxcan.c/.h` 是同一目录下的纯配置模块：

- APB1=42 MHz → 500 kbps：prescaler 7、BS1 8、BS2 3、SJW 1、采样点 75%；
- 11 位标准 ID 的 32 位掩码滤波器寄存器值；
- 目标节点 + 广播两个 filter bank。

它只算寄存器值，不包含 HAL/IRQ；主机测试 `--suite bxcan` 覆盖。

## 主机测试

```bash
python firmware/tests/host/run_host_test.py --suite can
```

已知字节向量与 `ros2_ws/src/termite_bringup/test/test_can_protocol.py` 一致：

- 心跳 `0x10F`：`32 01 00 00 34 12 05 06`
- PING 命令 `0x232`：`01 01 00 00 00 00 00 00`
- 应答 `0x241`：`02 01 00 04 01 02 03 04`
- 毫米波 `0x311`：`43 12 d2 04 c8 ff f4 57`
- 环境量 `0x421`：`53 12 2e fb d7 11 59 01`
- 事件 `0x151`：`62 05 34 12 78 56 34 12`
- 时间同步 `0x57F`：`71 01 78 56 34 12 e7 03`
