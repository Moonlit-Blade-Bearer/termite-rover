# 接线与上电 checklist

> 把已经踩过的坑固化下来。硬件细节的来龙去脉见
> `RRC-M4刷机与解锁排障记录.md`、`系统固化与运维.md`、`固件补丁B1-XInput手柄.md`。

## 1. 固定接口一览

### RRC-M4（STM32F407）

| 接口 | 用途 | 参数 | 备注 |
| --- | --- | --- | --- |
| USB 串口 1（Type-C） | 烧录 / 调试日志 | 115200 | 开串口会复位，只打印一次 `LOG_DEBUG` 文本 |
| USB 串口 2（CH9102） | ROS 协议口 | **1,000,000** | PC 上是 `COM12`（`1A86:55D4`，序列 `596F003600`）；Jetson 上是 `/dev/rrc` |
| USB HOST | 手柄接收器 | — | 飞智 `37d7:2501`（XInput 类）/ 幻尔 `2563:0526`（HID 类） |

> 两个串口各有一颗 CH9102，**别插错**：协议只走 UART3/串口 2。

### Jetson（Nano B01）

| 设备 | 固定名 | 识别方式 | 规则文件 |
| --- | --- | --- | --- |
| RPLIDAR A1 | `/dev/serial/by-id/usb-Silicon_Labs_CP2102_...-if00-port0` | CP2102 | `mapping.launch.py` 内置 |
| IWR6843 配置口 | `/dev/radar_cfg` | `10c4:ea70` 接口 00 | `scripts/99-radar.rules` |
| IWR6843 数据口 | `/dev/radar_data` | `10c4:ea70` 接口 01 | 同上 |
| K230 | `/dev/k230` | `1209:abd1` | `scripts/99-k230.rules` |
| ESP32-S3 Wi-Fi CSI | `/dev/esp32_csi` | CP2102N（`10c4:ea60`，USB 序列号 `D21AD99F...`） | `scripts/99-esp32-csi.rules`（需复制到 `/etc/udev/rules.d/`） |
| RRC-M4 | `/dev/rrc` | CH9102 | 板上 `99-rrc.rules` |

- 容器：`termite_ros2`，镜像 `termite-ros:humble-l4t-r32.7.1`，host 网络，`restart: unless-stopped`；
- 网络：优先用 mDNS `chl-desktop.local`（当前解析 `192.168.0.104`；DHCP 可能变），`ROS_DOMAIN_ID=42`；mDNS 不通时用 `hostname -I` 的实际 IP；
- 对时：Jetson 是 chrony 服务端（Aliyun 上游，`allow 192.168.0.0/24`）；K230 反向脉冲接线见 `docs/WonderMK接线与对时.md`（K230 J2 实物 1=5V、2=GND、3=IO51、4=IO50）。**当前只接 4 脚 IO50↔Jetson pin7 一根信号线，GND 不接**（USB 已共地；之前多接 GND 线疑似导致 Jetson 掉线）；5V 不接。

### CAN（RRC-M4 V1.2）

- 板载 **VP230 + 120R**，CAN 在 26 pin 扩展口 **H1**：**pin24=CANH、pin23=CANL、pin18/26=GND**；
- 完整接线、终端测量和 USB-CAN 起网见 [CAN接线与上电checklist.md](CAN接线与上电checklist.md)；
- 当前固件 `v0.9.0-firmware` 还没有 CAN 节点代码，板上不会主动发心跳。

## 2. 上电顺序

1. 接好 12V 电池 → 板子；
2. Jetson 5V 供电：RRC-M4 `5V5A对外供电` Type-C → DC5521 线接 Jetson 桶口（2026-12-27 已接并实测余量充足）；
3. 手柄接收器**先插在 RRC-M4 的 USB HOST 口**，再给板子上电（冷启动最稳）；
4. 等 Jetson 起容器：约 20 s 能 SSH，约 60 s 全栈就绪；
5. `~/termite-rover/scripts/health.sh --strict` 全绿（`RESULT: PASS`）再动车。

> **不要**在板子运行中把 ST-Link 和手柄接收器同时挂着——两者会抢供电，接收器一加载串口就哑。

### 供电分配与实测（2026-12-27）

- RRC-M4 `5V5A对外供电`（RT8389GSP，官方外接设备总功耗上限 25W）→ Type-C 转 DC5521 → Jetson Nano 桶口；
- 2026-12-27 当前接法：RPLIDAR、毫米波雷达、ESP32 串口、RRC-M4 协议串口、K230 全部经 USB HUB 接回 Jetson 本体 USB 口（实测功耗仍很低，见下）；
- 全栈运行时通过 Jetson INA3221 `POM_5V_IN` 实测：输入电压约 4.78–4.90 V（随负载/电量波动，均在 Jetson 规格 4.75–5.25 V 内），电流平均约 0.67 A、峰值约 0.89 A，功率平均约 3.2 W、峰值约 4.3 W，远低于 25 W 上限；
- 结论：5V5A 口余量充足，外设全接 Jetson 也够用；不需要切 5W 模式或另加供电；
- 换 USB 设备尽量**先断电**：热插拔移动过程中 K230 曾重枚举几次；2026-12-27 停容器测 ROS 交接期间 K230 又重枚举 2 次（恢复后 `/detections` 正常，如再复现优先检查 K230 USB 线/口）；RPLIDAR 换口（`ttyUSB4→ttyUSB0`）后旧 `rplidar_node` 仍占着失效设备句柄，`/scan` 会停在 0 Hz，`docker exec termite_ros2 bash -lc 'pkill -x rplidar_node'` 让 launch 重启节点（或重启容器）即可恢复，重启后 `health.sh --strict` PASS；
- 2026-12-27 `health.sh --strict` 电池读数约 12.0 V 且仍在下掉（低于 12.3 V 建图建议值），建图/路试前先充电。

## 3. 烧录固件

推荐用脚本（自动校验 manifest/SHA256、检测 ST-Link）：

```powershell
.\scripts\build_firmware.ps1
.\scripts\flash_firmware.ps1 -DryRun   # 先校验
.\scripts\flash_firmware.ps1           # 烧录
```

手工方式：

```powershell
# 1) 编译（Keil UV4；改了 usbh_conf.h 这类宏必须加 -r 全量重编）
UV4.exe -b firmware\rrc-m4-src\MDK-ARM\RosRobotControllerM4.uvprojx -j0 -o build.log

# 2) 烧录（hex 在 MDK-ARM\RosRobotControllerM4\ 下）
pyocd flash -t stm32f407vetx <hex>

# 3) 关键：拔掉 ST-Link，再插手柄接收器
```

- 烧完先不插接收器，读 3 秒串口确认 `IMU` 帧正常，再插接收器看 `GAMEPAD`；
- 换接收器（飞智 ↔ 幻尔）**先断电**，换好再上电；
- 固件源码不入库，改动通过 `firmware/patches/` 恢复，见下节。

## 4. 故障对策

| 现象 | 先查 | 处理 |
| --- | --- | --- |
| 串口 0 字节 | 是否插着 ST-Link | 拔掉 ST-Link 再读 |
| 串口 0 字节（无 ST-Link） | 电池开关/电量、CH9102 是否枚举 | 断电 3 s 重上；换 USB 数据线/口；确认 `1A86:55D4` |
| 插接收器后串口哑 | 供电冲突 | 拔接收器 → 串口恢复 → 冷启动重试；仍不行给接收器单独供电 |
| GAMEPAD 全 0 | 手柄是否开机/配对 | 按 Home 键唤醒；幻尔接收器做一次冷启动 |
| `/scan` 无数据，RPLIDAR 能读 S/N/health 但 `Can not start scan: 80008000/80008002` | 电机是否转、USB 供电 | 换 Jetson 直插口/有源 hub；A1 电机单独 5V；断电重插。4 个 USB 设备（RRC/毫米波雷达/K230/RPLIDAR）同挂一个总线供电 hub 时优先查供电 |
| 容器不在 / 节点缺失 | `docker ps`、`docker logs termite_ros2` | `docker compose up -d`；看门狗 2 分钟一轮会自动拉起 |
| `/odom_raw` 没有 | `/dev/rrc` 是否存在、UART3 是否插对 | 换到协议口；`health.sh` 看频率 |
| 时间年份不对 | Jetson 是否联网 | 容器 entrypoint 有时间守卫，年份正常才起栈；检查 chrony |
| 车不动但话题正常 | 固件补丁 A 是否触发 | 停发速度 0.6 s 内应停转；持续发速度 10 s 不抖 |

## 5. 固件与源码恢复

- 整片备份（**已入库**，见 `firmware/README.md` 的哈希表）：
  - `firmware/backup/rrc_m4_stock_20261126.bin`：厂商原始固件（补丁A 之前）；
  - `firmware/backup/rrc_m4_patchA_imu_20261126.bin`：补丁A + IMU 基线（B1/B2 之前）。
- 回滚：`pyocd flash -t stm32f407vetx firmware/backup/<文件>.bin`；
- 源码重建：
  1. 解压厂商第 16 节 rar 到 `firmware/rrc-m4-src`；
  2. `.\firmware\apply_patches.ps1`（0001 看门狗、0002 IMU 上报、0003 B1+B2、0004 CAN）；
- 补丁应用必须带 `core.autocrlf=false`，脚本已处理。

## 6. 日常 30 秒自检

```bash
~/termite-rover/scripts/health.sh --strict
```

期望值（RRC-M4 + 雷达 + 激光 + K230 + CSI 都接着）：

| 项 | 期望 |
| --- | --- |
| 容器 | `termite_ros2  Up (healthy)` |
| 看门狗/脉冲服务 | `termite-watchdog.timer`、`termite-k230-pulse.service` 均 active |
| K230 脉冲捕获 | `active（... 行，最后更新 0–1s 前）` |
| `/scan` | ≈6.3–6.7 Hz（A1 在 2 kHz 采样下的上限） |
| `/odom_raw` | 30–50 Hz（实测 42–47） |
| `/ros_robot_controller/imu_raw` | ≈19.5 Hz |
| `/detections` | ≈9 Hz（K230 在线） |
| `/termite/detection` | ≈0.8 Hz（检测雷达） |
| `/wifi/csi` | ≈50 Hz（CSI 板在线） |
| `/map` | 有宽高（建图中） |
| `map→base_link` | TF 能查到平移 |
| RESULT | `PASS`（`--strict` 时 WARN 退出码 1） |

异常时按第 4 节排查，仍不行再看 `docs/RRC-M4刷机与解锁排障记录.md`。
