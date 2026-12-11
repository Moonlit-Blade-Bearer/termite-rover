# 厂商 CAN 资料与例程分析（2026-12-11）

资料位置：`E:\学习\百度网盘\STM32机器人控制器`

| 路径 | 内容 |
| --- | --- |
| `3.RosRobot Controller程序分析\第22节 RRC CAN总线通讯例程\RosRobotControllerM4_CAN.rar` | 厂商 CAN 例程（69 MB，已解压分析） |
| `...\第22节 ...\RosRobotControllerM4.hex` | 例程编译产物 |
| `附录\开发资料\CAN通信驱动芯片\VP230.pdf` | SN65HVD230（VP230）3.3V CAN 收发器手册 |
| `1.控制板硬件学习\...\主芯片Ros Robot ControllerV1.2.pdf` | 控制板原理图 |

## 硬件：板载 CAN 可能被低估了

原理图 V1.2 里能明确看到：

- **VP230**（SN65HVD230，3.3V CAN 收发器）；
- **120R** 终端电阻；
- **CAN 接口**（CANH/CANL/GND/3V3）；
- STM32 侧：**PD0 = CAN1_RX，PD1 = CAN1_TX，AF9**。

> 这和 todo 里 T11.4 的“RRC-M4 板载无 CAN”**矛盾**。请先看实物：
> 板上是否有 VP230 芯片、CAN 座/焊盘、120R。如果已焊接，CAN 不需要再买收发器；
> 如果只是预留焊盘，仍需外接 VP230/TJA1050 模块。

## 例程配置

```c
CAN1: Prescaler=16, BS1=4TQ, BS2=4TQ, SJW=2TQ
APB1 = 42 MHz（HSE 8M → PLL 168M → APB1 /4）
```

计算：42 MHz / 16 / (1+4+4) = **291.7 kbps**，不是标准波特率。
和普通 USB-CAN 适配器（250k/500k/1M）大概率无法直接通信。

若要改成标准 500 kbps（APB1 42MHz）：

- Prescaler=7 → 6 MHz，12 TQ/bit；
- BS1=8TQ、BS2=3TQ、SJW=1TQ（采样点 75%）。

> 1 Mbps：Prescaler=7、6 TQ（BS1=4、BS2=1）；
> 250 kbps：Prescaler=14、12 TQ（BS1=8、BS2=3）。

## 报文与 ID

- 29 位扩展 ID，经典 CAN 2.0（VP230 最高 1 Mbps，不支持 CAN FD）；
- 设备 1：RX `0x15407701`，TX `0x15407702`；
- 设备 2：RX/TX 互换（`can_config.h` 的 `#if 1/#else`）；
- 滤波器：32 位 ID+MASK，`FilterMask=0xFFFF`，只收精确 ID，FIFO0；
- 数据：DLC 最大 8 字节。例程用 `0x11 0x22 counter ...`，
  接收端按 `counter % 5 + 1` 响蜂鸣器。

## 例程的问题

1. **接收路径不完整**：`CAN_init()` 开了 `CAN_IT_RX_FIFO0_MSG_PENDING`，
   但工程里没有 `CAN1_RX0_IRQHandler`，也没有
   `HAL_CAN_RxFifo0MsgPendingCallback` / `HAL_CAN_GetRxMessage`，
   `can_rx_readyHandle` 没有任何地方 `osSemaphoreRelease`。
   所以 `app.c` 的 `osSemaphoreAcquire(..., osWaitForever)` 会永远等下去——
   **例程能发不能收**，更像教学模板，需要自己补接收回调。
2. `CAN_send()` 把 `len` 直接拷进 `message[8]`，没有检查 `len > 8`；
3. `CAN_send()` 用 `while(HAL_CAN_GetTxMailboxesFreeLevel()!=3){}` 忙等，
   发送失败/总线异常时可能卡住；
4. `AutoBusOff`/`AutoRetransmission` 都是 DISABLE，总线异常后不会自动恢复。

补接收回调的最小骨架：

```c
void CAN1_RX0_IRQHandler(void)
{
    HAL_CAN_IRQHandler(&hcan1);
}

void HAL_CAN_RxFifo0MsgPendingCallback(CAN_HandleTypeDef *hcan)
{
    HAL_CAN_GetRxMessage(hcan, CAN_RX_FIFO0, &RxHeader, can_RxBuf);
    osSemaphoreRelease(can_rx_readyHandle);   /* 注意 ISR 优先级 */
}
```

## 对选型/协议的影响

- 若板载 VP230 确认可用，**F407 侧不用再买收发器**，只差 CAN 线/端子；
- Jetson 侧仍需 USB-CAN（CANable/SLCAN 等，SocketCAN）；
- 波特率先定 **500 kbps 经典 CAN**（兼容性最好；VP230 不支持 FD）；
- 例程 ID/滤波/回调可以复用，但波特率、发送忙等、接收回调必须改；
- 正式协议仍建议用简单 ID 规划（如 `0x180+node`），不要照抄 `0x15407701` 这种长 ID。

## 待确认

1. 你的 RRC-M4 实物是否有 VP230/CAN 座/120R；
2. 板子版本是否 V1.2；
3. Jetson 侧 USB-CAN 型号（CANable/SLCAN/其他）与 Linux SocketCAN 支持；
4. 是否只做经典 CAN 2.0（建议先不做 FD）。
