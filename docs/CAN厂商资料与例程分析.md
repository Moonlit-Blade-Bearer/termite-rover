# 厂商 CAN 资料与例程分析（2026-12-11）

资料位置：`E:\学习\百度网盘\STM32机器人控制器`

| 路径 | 内容 |
| --- | --- |
| `3.RosRobot Controller程序分析\第22节 RRC CAN总线通讯例程\RosRobotControllerM4_CAN.rar` | 厂商 CAN 例程（69 MB，已解压分析） |
| `...\第22节 ...\RosRobotControllerM4.hex` | 例程编译产物 |
| `附录\开发资料\CAN通信驱动芯片\VP230.pdf` | SN65HVD230（VP230）3.3V CAN 收发器手册 |
| `1.控制板硬件学习\...\主芯片Ros Robot ControllerV1.2.pdf` | 控制板原理图（3 页，2024-10-31，V1.2） |
| `1.控制板硬件学习\...\第2课 Ros Robot Controller 原理图讲解.pdf` | 原理图讲解，第 11–12 页专门讲 CAN 接口 |

## 原理图 V1.2：板载 CAN 已画全

结合原理图第 2 页和讲解文档第 11 页，CAN 部分如下：

```text
STM32 PD1 (CAN1_TX) ──> U2 VP230 pin1 D
STM32 PD0 (CAN1_RX) <── U2 VP230 pin4 R
                        pin2 GND
                        pin3 VCC = 3V3
                        pin8 RS  = GND（高速模式，无斜率控制）
                        pin5 VREF = NC（图上打叉）
                        pin7 CANH ──┬── H1 pin24
                        pin6 CANL ──┴── H1 pin23
                                    R23 120R（跨接 CANH–CANL，固定终端）
```

关键点：

- 收发器 **U2 = VP230（SN65HVD230 兼容）**，3.3V 供电，最高 1 Mbps，**只支持经典 CAN 2.0，不支持 CAN FD**；
- **R23 = 120R 直接跨接在 CANH/CANL 上**，不是可插拔终端；这块板子天然是总线的一端；
- **没有独立 CAN 座**。CANH/CANL 引到 **26 pin 扩展接口 H1**：
  - H1 pin 23 = CANL
  - H1 pin 24 = CANH
  - H1 pin 18 / 26 = GND
- 原理图讲解原文也确认：“这个属于 CAN 的接口中间接了一个 120R 的电阻，这个电阻是 CAN 通信的终端电阻，进行阻抗匹配及减少回波发射的。”

## 与当前固件是否冲突

已核对 `firmware/rrc-m4-src` 当前引脚配置：

- `gpio.c` 把 **PD0/PD1 设为 GPIO_MODE_ANALOG**，没有分配给其他外设；
- 按键 KEY1/KEY2 在 **PE0/PE1**，不在 PD0/PD1；
- 因此加 CAN 不需要改现有电机/编码器/串口引脚，只需：
  1. 开 GPIOA/GPIOB/GPIOD 和 CAN1 时钟；
  2. PD0/PD1 配成 `GPIO_AF9_CAN1`；
  3. 配 CAN1 位时序、滤波器、NVIC；
  4. 补接收回调和 FreeRTOS 队列/信号量。

## 例程配置（第 22 节）

```c
CAN1: Prescaler=16, BS1=4TQ, BS2=4TQ, SJW=2TQ
APB1 = 42 MHz（HSE 8M → PLL 168M → APB1 /4）
```

计算：42 MHz / 16 / (1+4+4) = **291.7 kbps**，不是标准波特率。
普通 USB-CAN 适配器（250k/500k/1M）大概率无法直接通信。

改成标准 **500 kbps**（APB1 42MHz）：

- Prescaler=7 → 6 MHz，12 TQ/bit；
- BS1=8TQ、BS2=3TQ、SJW=1TQ（采样点 75%）。

> 1 Mbps：Prescaler=7、6 TQ（BS1=4、BS2=1，采样点 83.3%）；
> 250 kbps：Prescaler=14、12 TQ（BS1=8、BS2=3）。

## 报文与 ID

- 29 位扩展 ID，经典 CAN 2.0；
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

## 实物核对（30 秒，断电做）

> 2026-12-11 用户已确认：**实物与 V1.2 原理图一致**，U2/R23 按图焊接。  
> 下面三步保留为上车前复核，尤其是换板/换车时。

原理图与实物对照：

1. **看 U2**：26 pin 扩展接口 H1 附近应有一颗 8 脚芯片，丝印 `VP230` 或 `SN65HVD230`；
2. **量 R23**：万用表电阻档，测 **H1 pin23 与 pin24**：
   - 约 **120Ω** → 120R 终端已焊；
   - 开路/很大 → R23 没焊，需要外接 120Ω；
3. **量电源**：3V3 对 GND 不应短路；上电后 U2 pin3 应为 3.3V。

## 总线接线与终端

两节点短总线（Jetson USB-CAN ↔ RRC-M4）：

| RRC-M4 H1 | 接到 USB-CAN |
| --- | --- |
| pin 24 CANH | CANH |
| pin 23 CANL | CANL |
| pin 18 或 26 GND | GND（建议接） |

- 板上已有 120R；USB-CAN 端若也有 120R（CANable 等多数板载，部分带跳线），
  两端各 120R，总线约 **60Ω**，正确；
- 若 USB-CAN 端没有终端，短距离台架可先跑，但正式上车应在 USB-CAN 端补一个 120R；
- 不要再多加第三个 120R，否则总线阻抗过低。

## 对选型/协议的影响

- **F407 侧选型已定**：板载 VP230 + 120R，不需要再买收发器模块；
- **Jetson 侧仍需 USB-CAN**（CANable/SLCAN 等，SocketCAN）；
- 帧格式定为 **经典 CAN 2.0**（VP230 上限 1 Mbps，CAN FD 直接排除，T11.6 可关闭）；
- 波特率先定 **500 kbps**（兼容性最好）；
- 例程 ID/滤波/回调可以复用，但波特率、发送忙等、接收回调必须改；
- 正式协议仍建议用简单 ID 规划（如 `0x180+node`），不要照抄 `0x15407701` 这种长 ID。

## 待确认

1. ~~实物 U2/R23 是否焊接~~ → 已确认与 V1.2 原理图一致；
2. Jetson 侧 USB-CAN 型号（CANable/SLCAN/其他）与 Linux SocketCAN 支持；
3. USB-CAN 端是否自带 120R 终端。

协议已冻结为 [docs/CAN协议.md](CAN协议.md) v1.0（500 kbps、经典 CAN 2.0、11 位 ID）；C 编解码/ bxCAN 配置在 `firmware/rrc-m4-src/Hiwonder/Peripherals/`，HAL/FreeRTOS 胶水在 `Hiwonder/Portings/can_porting.c`。
