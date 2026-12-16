# Wi-Fi CSI 接入（ESP32-S3，2026-12-17）

## 为什么路由器页面看不到板子？

板子实际已经连上现场 2.4 GHz AP：Jetson/PC 同网段可直达 `192.168.0.107`（MAC `80:b5:4e:e3:20:0c`，ARP 表有记录），
CI 回调持续触发、RSSI -41..-38 dBm。路由器管理页看不到通常不是没连上，而是：

1. 原 `csi_send` 固件没有设置 DHCP hostname，路由器客户端列表可能只显示 `--`/未知设备/纯 MAC，甚至不列出无主机名设备；
2. 部分路由器页面把 2.4 GHz / 5 GHz 客户端分页显示，S3 只支持 2.4 GHz，要看 2.4G 页；
3. DHCP 租约表需要刷新/重新登录管理页，旧租约可能还挂着之前的信息。

现在固件已设置 DHCP hostname **`termite-esp32s3`**，重新关联后路由器页面刷新应能看到主机名；若仍不显示，按 MAC/IP 找。
注意本板是 **ESP32-S3（单 2.4 GHz）**，不是 PPT 里的双频 ESP32-C5；双频 5 GHz 路径需另换 C5 板。

## 已完成链路

```
ESP32-S3 (CSI 采集, 921600 二进制帧)
   └─ CP2102N USB 串口 ──> Jetson /dev/esp32_csi
                              └─ wifi_csi_receiver ──> /wifi/csi (termite_interfaces/WifiCsi)
                                                         /wifi/csi/status (JSON, 5s)
                              └─ fusion_grid (10 Hz) ──> /fusion/state + /fusion/status (含 csi age)
                              └─ mapping_session.sh → bag 录 /wifi/csi、/wifi/csi/status
```

| 组件 | 文件 |
| --- | --- |
| 固件源码（脱敏，Wi-Fi 凭据忽略） | `firmware/esp32s3-csi/`（说明见其 README） |
| 原厂 `csi_send` 备份 | `firmware/backup/esp32s3_csi_send_stock_20261217.bin` |
| 二进制协议 + 流式解析 + CSI 特征辅助 | `ros2_ws/src/termite_bringup/termite_bringup/wifi_csi_core.py` |
| 接收节点 | `ros2_ws/src/termite_bringup/termite_bringup/wifi_csi_receiver.py` |
| 自定义消息 | `ros2_ws/src/termite_interfaces/msg/WifiCsi.msg` |
| 启动集成 | `ros2_ws/src/termite_bringup/launch/mapping.launch.py` |
| 录包/预检 | `scripts/mapping_session.sh`（11 个话题；预检含 `/wifi/csi` 速率警告） |
| 固定软链规则 | `scripts/99-esp32-csi.rules`（序列号匹配，需手动装到 `/etc/udev/rules.d/`） |
| 体检 | `scripts/health.sh` 增加 `/wifi/csi` 速率显示（不作为 PASS 硬条件，板子未接时 0 Hz） |

## 消息与话题

- `/wifi/csi` — `termite_interfaces/WifiCsi`：`header`（Jetson 接收时刻 stamp、frame_id=`esp32_csi`）、
  `device_seq`、`device_ts`、`src_mac`、`channel`、`rssi`、`rate`、`sig_mode`、`mcs`、`noise_floor`、
  `agc_gain`（S3 为 0）、`ant`、`int8[] csi`（384 字节；`[imag, real]` 交错）。
- `/wifi/csi/status` — `std_msgs/String` JSON：每 5 s 发布窗口速率、累计帧数、`bad_crc`、`bad_length`、
  `skipped_bytes`、`seq_dropped`、`last_age_s`、`last_rssi`、`last_channel`、`last_csi_len`、`connected`、
  `trigger_ip/trigger_port/trigger_hz/trigger_sent/trigger_errors`。
- `/fusion/state` — 增加 `wifi_csi` 摘要（device_seq/rssi/channel/csi_len）和 `age_ms.csi`；
  `/fusion/status` 增加 `csi` 的 age P50/P95、`limits_ms.csi=250`、`pass.csi`。
- `/time_align_monitor` 的三路 `ApproximateTimeSynchronizer` 保持不变（scan/vision/radar）；
  CSI 约 40 Hz，按 T10.3 的“公共栅格取最新值 + age”架构接入 `fusion_grid`，避免破坏原三路配对统计。

## 上板步骤（板子从 PC 移到 Jetson 时）

1. 把 ESP32-S3 接到 Jetson USB（2.4 GHz AP 信号需覆盖现场；若换 AP 需改本地 `wifi_secrets.h` 重新烧录）。
2. 安装 udev 规则（当前 `sudo` 需要密码，尚未自动安装）：

   ```bash
   sudo cp ~/termite-rover/scripts/99-esp32-csi.rules /etc/udev/rules.d/
   sudo udevadm control --reload-rules
   sudo udevadm trigger --subsystem-match=tty
   ls -l /dev/esp32_csi /dev/serial/by-id/*CP210*
   ```

   规则按 USB 序列号 `D21AD99F9571F0119FBCFF9E1045C30F`（及小写写法）匹配，不会抢 RPLIDAR 的 CP2102（serial `0001`）。
3. 确认 `~/termite-rover/scripts/health.sh` 中 `/wifi/csi` 有速率（约 40 Hz）；或：

   ```bash
   docker exec termite_ros2 bash -lc \
     'source /opt/ros/humble/install/setup.bash && source /root/ros2_ws/install/setup.bash && export ROS_DOMAIN_ID=42 && ros2 topic hz /wifi/csi'
   ```

4. 触发流量：`wifi_csi_receiver` 在串口打开后自动按 `trigger_hz`（默认 50 Hz）向
   `trigger_ip:trigger_port`（默认 `192.168.0.107:5000`）发 `csi-ping` UDP 包，CSI 回调约 40–47 Hz。
   若板子 DHCP 后 IP 变化，用 launch 参数或 `ros2 run` 参数覆盖 `trigger_ip`（`mapping.launch.py` 已显式写默认值）；
   板子未接/串口打不开时不会发触发包。PC 联调脚本当时是 20 ms 一个 UDP 包触发。

## 验证记录（2026-12-17）

- **PC + 真板 COM15**：二进制帧 8.01 s 收到 327 帧，40.81 Hz，`bad_crc=0`、`bad_length=0`、
  序号无缺口、CSI 384 字节、RSSI -41..-38、MAC 为对端 PC。
- **Jetson 容器 `wifi_csi_receiver`（PTY 注入 80 帧 @40 Hz + 本地 UDP 5057 监听触发）**：80/80 发布，
  消息字段与输入逐项一致，启动引导文本 39 字节被跳过、`seq_dropped=0`，状态 JSON 正常发布，
  串口连上后触发包约 50 Hz 到达；抓到的真实 bug（ROS2 Header 无 `seq` 字段）已修复。
- **`fusion_grid` 接入（隔离 domain 43 合成 40 Hz CSI）**：`/fusion/status` 实测
  `csi age P50 13.4 ms / P95 32.1 ms`、`pass.csi=true`（上限 250 ms）；`/fusion/state` 带 `wifi_csi` 摘要。
- **主容器重启后**：`termite_ros2` healthy，`health.sh` PASS；因板子尚未移到 Jetson，
  `/wifi/csi` 显示 0.00 Hz、`fusion_grid` 中 `csi` age 为 null / `pass.csi=false`，不影响 scan/vision/radar 三路。
- **回归**：纯逻辑单测 211 项通过（含 `test_wifi_csi_core.py` 10 项），ruff/mypy/compileall 通过。

## 尚未完成

- 板子物理移到 Jetson、安装 udev 规则并现场 `/dev/esp32_csi` 真机录包（需要用户拔线换口 + sudo）。
- 双频 5 GHz CSI（需真正的 ESP32-C5 板）。
- 毫米波 + Wi-Fi CSI 双模特征/融合（按 PPT 的 MB-CFNet 路线，待 CSI 上车录到实测 bag 后做）。
