# ESP32-S3 Wi-Fi CSI 采集固件

现场新板子是 **ESP32-S3 DevKitC-1-N8 兼容板**（不是早期判坏的 ESP32-C5；只支持 2.4 GHz Wi-Fi）。
本固件连接现场 2.4 GHz AP，开启 CSI，主机向板子 UDP 5000 发触发包产生下行流量，CSI 通过 CP2102N 串口以 **921600 8N1** 二进制帧输出。

## 硬件与串口

| 项 | 值 |
| --- | --- |
| 芯片 | ESP32-S3 QFN56 rev v0.2，240 MHz，8 MB Flash + 8 MB PSRAM，2.4 GHz Wi-Fi |
| 板上 LED | 红色=电源；`RGB@IO38`=可寻址 RGB（固件拉低 IO38，防悬空感应乱亮） |
| USB 串口 | CP2102N `VID 10c4 PID ea60`，USB 序列号 `D21AD99F9571F0119FBCFF9E1045C30F` |
| Jetson 固定软链 | `/dev/esp32_csi`（见 `scripts/99-esp32-csi.rules`，需复制到 `/etc/udev/rules.d/`） |
| 串口参数 | 921600 8N1 |
| 主机名 | DHCP hostname `termite-esp32s3` + mDNS `termite-esp32s3.local`（必须先 `setHostname` 再 `mode(WIFI_STA)`） |

原厂别人的 `csi_send` 固件（ESP-NOW 发送端，无 CSI 串口输出）已完整备份：
`firmware/backup/esp32s3_csi_send_stock_20261217.bin`（2 MB，SHA256 `CA2971FE227EC56EF44368C2945A78011683A59AB024CD770E52C0C0AD6E7DE4`）。
恢复原固件可从地址 `0x0` 写回该 2 MB 文件。

## 凭据（绝不入库）

Wi-Fi 配置放在 `include/wifi_secrets.h`，该文件已在 `.gitignore` 忽略。首次构建前：

```powershell
Copy-Item firmware\esp32s3-csi\include\wifi_secrets.example.h firmware\esp32s3-csi\include\wifi_secrets.h
# 编辑 wifi_secrets.h 填入现场 2.4 GHz SSID / 密码
```

仓库和文档里不保存任何 Wi-Fi 密码；日志只打印 `[esp32csi]` 状态，不打印密码。

## 构建 / 烧录

Windows 下 xtensa 编译器不认含中文/波浪线的用户目录，先建纯英文联接目录（只需一次）：

```powershell
cmd /c mklink /J C:\pio "%USERPROFILE%\.platformio"
$env:PLATFORMIO_CORE_DIR = 'C:\pio'
Set-Location firmware\esp32s3-csi
D:\Python3.12\Scripts\pio.exe run
D:\Python3.12\Scripts\pio.exe run -t upload   # 板子插 PC 时串口为 COM15
```

2026-12-17 最终构建产物：`firmware.bin` **738,464** 字节，SHA256
`59DD8A53053234E46B393EA2B571BFDDBCC91F209F47A0BBC4AE34AFA11D8AFC`；
PlatformIO 平台 `espressif32@6.9.0`（Arduino framework）。

#### 网关 TCP 叩门（LM90 终端列表上榜）

LM90 管理页的 `ipmonitor` 只收录向网关发过真实流量的客户端；仅 DHCP/被触发 UDP 仍会“隐身”。
固件在 WiFi 连上且拿到 IP 后执行一次 `WiFiClient.connect(WiFi.gatewayIP(), 80, 2000)` 并立即 `stop()`，
日志打印 `[esp32csi] gateway_knock=ok gw=192.168.0.1:80`；WiFi 掉线恢复后也会补一次。
这对应旧 STM32+ESP8266 工程的 `ESP8266::KnockGateway("192.168.0.1", 80)` 方案。

### 在 Jetson 上手动刷写（无 PC 时）

PlatformIO 构建出的镜像头是 **DIO**（`bootloader.bin`/`firmware.bin` 第 3 字节 0x02），
Jetson 上可用 `python3 -m pip install --target /tmp/esptool_pkg esptool==3.3.2` 后刷写：

```bash
PYTHONPATH=/tmp/esptool_pkg python3 -m esptool --chip esp32s3 --port /dev/esp32_csi \
  --baud 921600 --before default_reset --after hard_reset write_flash -z \
  --flash_mode dio --flash_freq 80m --flash_size 8MB \
  0x0 bootloader.bin 0x8000 partitions.bin 0xe000 boot_app0.bin 0x10000 firmware.bin
```

`boot_app0.bin` 来自 framework `tools/partitions/boot_app0.bin`。**不要用 `--flash_mode qio`**：
会让 ROM 以 `mode:QIO` 启动并 `TG0WDT_SYS_RST` 复位循环（串口 921600 读到 `80 80 00...` 噪声）。
刷写前先让容器停止占用串口（`docker stop termite_ros2`，刷完再 `docker start termite_ros2`）。
启动日志应回读 `connected host=termite-esp32s3 ip=...` 和 `mdns=termite-esp32s3.local`。

## 串口二进制帧协议

多字节字段均为小端；CSI 原始字节为 ESP32 约定的有符号 int8 `(imag, real)` 交错对。

| 偏移 | 长度 | 字段 | 说明 |
| --- | --- | --- | --- |
| 0 | 2 | magic | `A5 5A` |
| 2 | 1 | version | `1` |
| 3 | 1 | type | `1` = CSI；`2` = 板端统计（2026-12-21 起每 5s 一帧） |
| 4 | 4 | seq | 固件递增序号（u32） |
| 8 | 4 | device_ts | `rx_ctrl.timestamp` 微秒（u32，板端） |
| 12 | 6 | src_mac | 触发帧源 MAC |
| 18 | 1 | channel | 信道 |
| 19 | 1 | rssi | 有符号 dBm |
| 20 | 1 | rate | PHY rate |
| 21 | 1 | sig_mode | 0=11bg, 1=11n |
| 22 | 1 | mcs | MCS |
| 23 | 1 | noise_floor | 有符号 dBm |
| 24 | 1 | agc_gain | ESP32-S3 无此字段，保留 0 |
| 25 | 1 | ant | 天线号 |
| 26 | 2 | csi_len | CSI 字节数（实测 384） |
| 28 | csi_len | csi | int8 I/Q 原始字节 |
| 28+csi_len | 2 | crc16 | CRC-16/CCITT-FALSE（init 0xFFFF，poly 0x1021，覆盖偏移 2..末尾 CSI） |

说明：若 `first_word_invalid=true`，固件把 CSI 前 4 字节清零后再打包。
主机侧解析实现：`ros2_ws/src/termite_bringup/termite_bringup/wifi_csi_core.py`（流式解析、半包/粘包/垃圾字节/CRC 校验，Py3.6+ 兼容）。

**type=2 统计帧（2026-12-21 新增）**：头部仍为 28 字节（`seq`=当前固件序号，`device_ts`=millis，MAC/射频字段全 0），
`csi_len` 固定 20，负载小端 `<IIIHHI>`：`callbacks`（CSI 回调累计）、`dropped`（队列满累计丢帧，即板端 `seq_drop` 来源）、
`udp_packets`（累计收到触发包）、`queue_high_water`（本 5s 窗口队列占用峰值）、`queue_capacity`（队列容量，48；分配失败降级 24/8）、
`max_tx_us`（本 5s 窗口单帧 `Serial.write` 最大耗时 µs）。末尾 CRC 规则同 CSI 帧。
队列容量从 8 提升到 48，用于吸收 WiFi 短时卡顿恢复后的回调突发（12-18 2h 浸泡 `seq_drop=35` 即队列满丢弃）。

## 实测

- 真板接 Jetson `/dev/esp32_csi`（921600）：50.0 Hz、`bad_crc=0`、`seq_drop=0`、`skip=0`、384 字节、RSSI -44..-46；`fusion_grid` 的 `csi` age P95 10.5–13.3 ms；`health.sh` PASS；3 s 录包 167 帧。
- 主机名：先 `setHostname` 再 `mode` 后，实际 netif 回读 `termite-esp32s3`，`ping termite-esp32s3.local` → 192.168.0.107（mDNS 正常）。
- 上榜：启动日志 `gateway_knock=ok gw=192.168.0.1:80`；LM90 `/lan_clients.asp` 的 `ipmonitor_last` 已列出
  `192.168.0.107 / 80:b5:4e:e3:20:0c / termite-esp32s3 / LM90-2.4G-8EE3`。
- 主机侧上电打印 ASCII 启动行后即进入纯二进制帧输出；解析器会自动跳过启动文本。
- Jetson 侧 `wifi_csi_receiver` 在串口打开后自动发 50 Hz UDP 触发包到 `trigger_ip:5000`（默认 `192.168.0.107`，可用参数覆盖）。
