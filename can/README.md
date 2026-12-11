# CAN DBC

`termite.dbc` 对应 [docs/CAN协议.md](../docs/CAN协议.md) **v1.0（冻结）**：

- 经典 CAN 2.0A，11 位标准 ID；
- 9 条报文：心跳、命令（RRC/传感器）、应答、毫米波、环境量、事件（广播/Jetson）、时间同步；
- 与 `ros2_ws/src/termite_bringup/termite_bringup/can_protocol.py` **逐字节一致**；
- C 参考实现：`firmware/tests/host/can_codec/`（10 组 gcc 主机测试）。

## 校验

```bash
pip install cantools
python scripts/can_dbc_check.py
```

预期：

```text
DBC OK: 9 messages, 全部与 can_protocol 逐字节一致
```

## 用途

- CANdb++ / SavvyCAN / `cantools` 打开，直接看信号名和物理量；
- `candump -L` 抓的日志可以用 `cantools` 解码；
- 现场排查时对照 `docs/CAN接线与上电checklist.md` 的 ID 表。
