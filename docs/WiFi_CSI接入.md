# Wi-Fi CSI 接入（ESP32-S3，2026-12-17）

## 路由器页面看不到板子？

板子实际已经连上现场 2.4 GHz AP：Jetson/PC 同网段可直达 `192.168.0.107`（MAC `80:b5:4e:e3:20:0c`，ARP 表有记录），
ping 通，CSI 回调持续触发（RSSI -44..-46 dBm / PC 联调时 -41..-38 dBm）。

**2026-12-17 晚复测定位到的真实固件 bug**：最初固件在 `WiFi.mode(WIFI_STA)` **之后** 才调用
`WiFi.setHostname("termite-esp32s3")`。Arduino-ESP32 2.0.17 的 `setHostname()` 只写静态默认名，
`WiFi.mode()` 才会把它写进 STA netif；顺序反了导致 DHCP 一直使用默认名，自定义主机名没有生效。
已改为 **先 `setHostname()` 再 `mode()`** 并重刷，串口启动日志回读实际 netif：

```
[esp32csi] connected host=termite-esp32s3 ip=192.168.0.107 rssi=-39 channel=4
[esp32csi] mdns=termite-esp32s3.local
```

SDK `lwipopts.h` 中 `LWIP_NETIF_HOSTNAME=1`，DHCP option 12 会携带 `termite-esp32s3`；
同时启用了 mDNS：PC 上 `ping termite-esp32s3.local` 成功解析到 `192.168.0.107`，原始 mDNS 查询也有应答。

如 LM90 管理页仍不显示：请**刷新/重新登录管理页**或等 DHCP 租约刷新，在 **2.4G 客户端列表/设备管理** 找
主机名 `termite-esp32s3`，或按 IP `192.168.0.107` / MAC `80:b5:4e:e3:20:0c` 找；部分页面分 2.4G/5G，
且当前没有路由器管理密码，我这边只能验证到局域网/DHCP/mDNS 层。若页面仍完全列不出该 MAC，需要看页面是否只显示部分设备。

### 根因与解决（23:54，参照 STM32/ESP8266 老方案）

- DHCP 抓包已确认板子 MAC `80:b5:4e:e3:20:0c` 发 `DISCOVER/REQUEST`，option 12 hostname 为
  `termite-esp32s3`、请求 `192.168.0.107`；PC/Jetson 的 AP BSSID 与板子 CSI `src_mac` 同为
  `3c:67:c9:36:8e:e3`，确认在同一 BSS。
- 读 LM90 管理页接口 `/lan_clients.asp` 发现终端表 `ipmonitor_last` 只有 `.101/.103/.106` 三台；
  LM90 的 `ipmonitor` **只收录向网关发过真实流量的客户端**（不是仅凭 DHCP 租约/关联）。
- 参照用户旧的 STM32+ESP8266 工程 `D:\STM32\STM32`（`ESP8266::KnockGateway` + `app.cpp` 注释：
  “向网关 80 端口短暂连接并断开，热点终端列表才上榜”），在 ESP32-S3 固件入网后增加同样的
  **网关 TCP 叩门**：`WiFiClient.connect(WiFi.gatewayIP(), 80, 2000)` 后立即 `stop()`；WiFi 掉线重连后也补一次。
- 烧录后启动日志：`[esp32csi] gateway_knock=ok gw=192.168.0.1:80`；随后直接查
  `/lan_clients.asp`，`ipmonitor_last` 已新增第 4 项：

  ```text
  ["192.168.0.107", "80:b5:4e:e3:20:0c", "termite-esp32s3", "0", "0", "0", "LM90-2.4G-8EE3", "-", "-"]
  ```

  刷新 `http://192.168.0.1/` 的“网络地图 → WiFi 终端列表”即可看到 `termite-esp32s3`。
- 结论：不是 DHCP 名字或刷新问题，而是 LM90 终端表需要一次“主动流量上榜”；Wi-Fi 密码仅在本地
  `wifi_secrets.h`，路由器管理登录信息只现场使用，均不写入仓库/文档/日志。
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
| 固定软链规则 | `scripts/99-esp32-csi.rules`（序列号匹配，已装到 Jetson `/etc/udev/rules.d/`） |
| 体检 | `scripts/health.sh` 增加 `/wifi/csi` 速率显示（不作为 PASS 硬条件，板子未接时 0 Hz） |

## 消息与话题

- `/wifi/csi` — `termite_interfaces/WifiCsi`：`header`（Jetson 接收时刻 stamp、frame_id=`esp32_csi`）、
  `device_seq`、`device_ts`、`src_mac`、`channel`、`rssi`、`rate`、`sig_mode`、`mcs`、`noise_floor`、
  `agc_gain`（S3 为 0）、`ant`、`int8[] csi`（384 字节；`[imag, real]` 交错）。
- `/wifi/csi/status` — `std_msgs/String` JSON：每 5 s 发布窗口速率、累计帧数、`bad_crc`、`bad_length`、
  `skipped_bytes`、`seq_dropped`、`last_age_s`、`last_rssi`、`last_channel`、`last_csi_len`、`connected`、
  `trigger_ip/trigger_port/trigger_hz/trigger_sent/trigger_errors`、
  `mdns_host/mdns_discovery/mdns_resolved`。
- 数值话题（`std_msgs/Float32`，Foxglove Plot 用）：`/wifi/csi/rssi`（每帧）、`/wifi/csi/amp_mean`（每帧）、
  `/wifi/csi/rate_hz`（每 5 s）、`/wifi/csi/age_ms`（每 5 s，无数据时不发）。
- `/fusion/state` — 增加 `wifi_csi` 摘要（device_seq/rssi/channel/csi_len）和 `age_ms.csi`；
  `/fusion/status` 增加 `csi` 的 age P50/P95、`limits_ms.csi=250`、`pass.csi`。
- `/time_align_monitor` 的三路 `ApproximateTimeSynchronizer` 保持不变（scan/vision/radar）；
  CSI 约 50 Hz，按 T10.3 的“公共栅格取最新值 + age”架构接入 `fusion_grid`，避免破坏原三路配对统计。
- 注：STA 模式下实测 `src_mac` 为 AP BSSID（`3c:67:c9:36:8e:e3`），不是 PC/对端主机 MAC；仅作诊断字段。

## 上板状态与复查步骤（2026-12-17 已上板）

1. ESP32-S3 已接 Jetson USB；udev 规则已安装到 `/etc/udev/rules.d/99-esp32-csi.rules`。
   2026-12-17 23:18 整机重启后软链仍正确（当次枚举：`/dev/esp32_csi -> ttyUSB0`、
   `/dev/radar_cfg -> ttyUSB1`、`/dev/radar_data -> ttyUSB2`、RPLIDAR by-id -> `ttyUSB3`；以软链为准）。
   换板/重装时执行：

   ```bash
   sudo cp ~/termite-rover/scripts/99-esp32-csi.rules /etc/udev/rules.d/
   sudo udevadm control --reload-rules
   sudo udevadm trigger --subsystem-match=tty
   ls -l /dev/esp32_csi /dev/serial/by-id/*CP210*
   ```

   规则按 USB 序列号 `D21AD99F9571F0119FBCFF9E1045C30F`（及小写写法）匹配，不会抢 RPLIDAR 的 CP2102（serial `0001`）。
2. 确认体检里的 `/wifi/csi` 速率（真机实测约 50 Hz）；或：

   ```bash
   docker exec termite_ros2 bash -lc \
     'source /opt/ros/humble/install/setup.bash && source /root/ros2_ws/install/setup.bash && export ROS_DOMAIN_ID=42 && ros2 topic hz /wifi/csi'
   ```

3. 触发流量：`wifi_csi_receiver` 在串口打开后自动按 `trigger_hz`（默认 50 Hz）向
   `trigger_ip:trigger_port`（默认 `192.168.0.107:5000`）发 `csi-ping` UDP 包，实测 CSI 50 Hz。
   **板子保持 DHCP 自动获取 IP**：节点默认开启 `mdns_discovery`，周期解析
   `termite-esp32s3.local`（默认 5 s 一次），板子换 IP 后自动更新 `trigger_ip`
   （2026-12-18 PTY 实测：初始 `trigger_ip=192.168.0.108`，mDNS 解析到 `.107` 后 <1 s 自动切换并记日志）。
   实测再次命中：LM90 重新分配租约/换信道后板子从 `.107` 变为 **`.100`**、信道 4→6，
   容器重启后日志先显示 `mDNS termite-esp32s3.local -> 192.168.0.100（trigger_ip 已更新）`，CSI 自动恢复到 50 Hz。
   若板子未接/串口打不开时不会发触发包。
4. 固件更新注意：PlatformIO 构建出的镜像头是 **DIO**；在 Jetson 上手动用 esptool（3.3.2）刷写时必须
   `--flash_mode dio --flash_freq 80m --flash_size 8MB`。若误用 `--flash_mode qio`，ROM 会以
   `mode:QIO` 启动并在 `TG0WDT_SYS_RST` 复位循环，串口读到 `80 80 00...` 噪声（2026-12-17 踩过并已改正）。

## 验证记录（2026-12-17）

- **PC + 真板 COM15**：二进制帧 8.01 s 收到 327 帧，40.81 Hz，`bad_crc=0`、`bad_length=0`、
  序号无缺口、CSI 384 字节、RSSI -41..-38、MAC 为对端 PC。
- **Jetson 容器 `wifi_csi_receiver`（PTY 注入 80 帧 @40 Hz + 本地 UDP 5057 监听触发）**：80/80 发布，
  消息字段与输入逐项一致，启动引导文本 39 字节被跳过、`seq_dropped=0`，状态 JSON 正常发布，
  串口连上后触发包约 50 Hz 到达；抓到的真实 bug（ROS2 Header 无 `seq` 字段）已修复。
- **`fusion_grid` 接入（隔离 domain 43 合成 40 Hz CSI）**：`/fusion/status` 实测
  `csi age P50 13.4 ms / P95 32.1 ms`、`pass.csi=true`（上限 250 ms）；`/fusion/state` 带 `wifi_csi` 摘要。
- **真板接 Jetson + udev 安装（12-17 05:41）**：`/dev/esp32_csi` 固定，容器内 `/wifi/csi` 实测 46.8–50.0 Hz，
  `bad_crc=0`、`seq_drop=0`、`skip=0`、CSI 384 字节、RSSI -43..-53，`fusion_grid` 的 `pass.csi=true`。
- **主机名修复 + 重刷（12-17 23:35 后）**：修复 `setHostname()` 调用顺序并加 mDNS；DIO 方式刷写后启动日志回读
  `host=termite-esp32s3 ip=192.168.0.107` / `mdns=termite-esp32s3.local`；PC `ping termite-esp32s3.local` 解析到 `.107`。
  真机稳态 `/wifi/csi` **50.0 Hz**、`bad_crc=0`、`bad_len=0`、`skip=0`、`seq_drop=0`、`len=384`、RSSI -44..-46；
  `fusion_grid` 实测 `csi` age P50 9.8 ms / P95 10.5–13.3 ms，scan/vision/radar/csi **四项 pass 全 true**。
- **网关 TCP 叩门上榜（12-17 23:54）**：ESP32-S3 固件加入 `knock_gateway()`（TCP 连 `WiFi.gatewayIP():80` 后立即断开，
  WiFi 恢复重连后也会补一次）；启动日志 `gateway_knock=ok gw=192.168.0.1:80`。查 LM90
  `/lan_clients.asp`：`ipmonitor_last` 已含
  `["192.168.0.107", "80:b5:4e:e3:20:0c", "termite-esp32s3", ..., "LM90-2.4G-8EE3", ...]`，
  管理页“WiFi 终端列表”可见（解决原只列 3 台的问题）；CSI 保持约 50 Hz、0 坏 CRC/丢序。
- **30 分钟 CSI 静止浸泡（12-18 00:33:36–01:03:36）PASS**：`scripts/csi_soak.sh 1800` 共 57 个 30s 采样，
  `rate` min 49.6 / P50 50.2 / P95 50.8 / max 51.2 Hz，0 个零速率窗口；
  `bad_crc=0`、`seq_drop=0`、`skip=0`；`/dev/esp32_csi` 0 缺失、容器 0 unhealthy；
  累计帧数 22,088 → 111,712；容器内存 401.6 → 482.1 MiB（含缓存）；日志 `/tmp/csi_soak_20261218_003336/csi_soak.log`。
- **板子重启/重新 DHCP 自愈（12-18 约 01:52）**：停容器 → esptool `chip_id` 硬复位 → 串口启动日志回读
  `connected host=termite-esp32s3 ip=192.168.0.100 rssi=-37 channel=6`、`mdns=...`、`udp listening 5000`、
  `gateway_knock=ok gw=192.168.0.1:80`、`csi=on rc=0`；启动容器后 mDNS 自动解析、CSI 50 Hz、0 坏 CRC/丢序。
- **Foxglove CSI 面板（12-18）**：`wifi_csi_receiver` 新增 `/wifi/csi/rssi`、`/wifi/csi/amp_mean`（约 50 Hz）与
  `/wifi/csi/rate_hz`、`/wifi/csi/age_ms`（5 s）；3 s 容器探针实测 rssi 153 条、amp_mean 152 条、rate_hz 1 条 50.4、
  age_ms 1 条 3.0 ms；布局库与 `foxglove/termite_layout.json` 增加第 8 个面板 `Plot!csi`（RSSI/幅度/速率）。
- **整机重启后 + 真机录包冒烟（23:31）**：`termite_ros2` healthy，`health.sh` PASS（`/wifi/csi` 49.81 Hz、电池 12483 mV）；
  `mapping_session.sh --duration 3 --no-save-map` 预检 `wifi_csi_hz=50.38`、无 CSI 告警，bag 817 条中
  `WifiCsi` **167 条**（测试 bag 已清理）。
- **5 分钟真机 CSI 长录包 + 离线分析（12-18 01:48–01:53）PASS**：bag `map_20261218_014853`（41 MB）录到
  `/wifi/csi` **15,049 条**；隔离 domain 43 以 2× 回放导出 15,049 行（0 丢）；`scripts/csi_analyze.py`
  分析：时长 300.04 s、**50.15 Hz**、0 序号缺口、RSSI 均值 -43.47±1.45 dBm（-48..-39）、192 子载波中
  **166 个活跃**（索引 6..190）、平均幅度 32.83±1.43；幅度最稳子载波 CV≈5.4%–6.3%（#188/#190/#187/#68/#66 等）；
  原始绝对相位圆周 std≈169°–199°（未校准，后续优先用幅度或差分相位）。图与 summary 在
  `out/csi_analysis_20261218/`，详见 `docs/CSI离线分析.md`。
- **双模特征向量基线（12-18）**：新增 `csi_radar_features`（直接从 bag 输出 235×192 幅度/相位 cos/sin 向量 + 标量 + 雷达字段 NPZ/CSV）；`scripts/csi_feature_analyze.py` 做幅度 z-score PCA（前 5 主成分解释 98.07%，PC1 78.49%）与相关性分析：
  静止基线下相关系数较弱（confidence: PC1 +0.206、RSSI -0.171；depth: frame_amp_std +0.239、RSSI -0.218；PC1 与时间 -0.426 慢漂移），`active_subcarriers=166` 全窗口恒定、原始相位 resultant 0.205；
  输出在 `out/csi_feature_analysis_20261218/`（NPZ/CSV/JSON/2 图）；需遮挡/移动场景验证特征区分度。详见 `docs/CSI双模特征分析.md`。
- **受控 WiFi 断线重连测试（12-18 02:51:34，LM90 重启）**：通过 `/apply.cgi action_mode=Reboot` 重启 LM90；板子重连后 DHCP `.100`、mDNS `termite-esp32s3.local -> .100`、`/lan_clients.asp` 的 `ipmonitor_last` 重新出现 `termite-esp32s3`（证明 `gateway_knock` 重发）；Jetson wlan0 IP `.106→.103` 后 `termite_ros2` 内 FastDDS 仍绑定旧 `.106` 导致所有话题 0 Hz，`docker restart termite_ros2` 后恢复（CSI 50.2 Hz、mDNS 自动跟 `.100`、health PASS；Foxglove 桥同步重启）。结论：LM90 重启若导致 Jetson DHCP 换 IP，需要重启容器/桥，或后续改为 loopback DDS 绑定。
- **CSI 2 小时浸泡（03:00:42–05:00:31）完成**：227 个 30s 采样；连续 5s 窗口速率 min **10.2** / P50 **50.2** / P95 50.8 / max 51.0 Hz；**0 个零速率窗口、0 设备缺失、0 unhealthy**；累计最后 `total=368,609` 帧、`trig=370,239`。
  存在少量瞬态：`bad_crc=1`、`skip=3367 B`、`seq_drop=35`（约 0.009%），分别出现在
  03:08（rate 16.8/30.8Hz，skip+2035，seq_drop+3）、03:31–03:32（rate 10.2Hz，seq_drop+27）、03:41（37.6Hz）、
  04:18/04:27（seq_drop +3/+2）、04:32（bad_crc+1，skip+1332）；容器内存 441.9→506.5 MiB。
  按 0 零窗口/不掉设备/容器健康判据 **PASS**，但记录有短时串口噪声/丢帧；结束 `health.sh` PASS（`/wifi/csi 49.46 Hz`）。
  日志与汇总：`out/csi_soak_2h_20261218/csi_soak.log`、`summary.json`；Jetson 原日志 `/tmp/csi_soak_20261218_030042/csi_soak.log`。
- **2h 浸泡瞬态复盘 + 诊断增强（12-21）**：
  - 逐 30s 采样重算 `trig` 增量：46.9–56.5/s（≈50 Hz）全程未停 → 主机触发线程没有卡死；
  - 低速率窗口（03:08 16.8Hz、03:31 10.2Hz/age 0.349s、03:41 37.6Hz）为 LM90/WiFi 空口到板子的 CSI 回包短时卡顿（触发照发但板端回调少），不是串口丢；
  - `seq_drop` 增量（03:08 +3、03:32 +27、04:18 +3、04:27 +2 = 35）发生时 `skip/bad_crc` 均不变 → 帧根本没发上串口，判定为**固件队列满（`xQueueSend` 失败）**；03:08 同时 `skip+2035`、04:32 `skip+1332+bad_crc+1`（seq 无缺口）为串口/USB 突发损坏；
  - **固件加固**：队列 8→48 帧（约 50KB；分配失败自动降级 24/8）；新增 type=2 统计帧（每 5s：callbacks/dropped/udp_packets/queue_high_water/queue_capacity/max_tx_us）；
  - **接收端**：`wifi_csi_core` 解析统计帧 + `counter_deltas`；`/wifi/csi/status` 与日志追加 `d_seq/d_skip/d_crc/d_trig/tgap/bdrop/bdrop_d/bcb/bqhw/btx_us` 与 `board_*` 字段，出现异常额外输出 `[wifi_csi_anomaly]` 告警行；
  - 新固件（738,992 B，SHA256 `85E73BC1…79AA4`）已通过 Jetson esptool 3.3.2（`--flash_mode dio`）刷写并验证：`/wifi/csi` 50.2 Hz、`bdrop=0`、`bqhw` 1–8/48、`btx_us≈3.9–5.2 ms`、`health.sh` PASS。
  - 浸泡日志自动汇总：`scripts/csi_soak_summary.py <csi_soak.log> --out summary.json`（兼容 12-18 旧固件日志与 12-21 新固件字段，输出速率分位/零窗/事件/异常采样/板端队列统计）；已用 12-18 与 12-21 两份归档日志验证。
- **新固件 2 小时浸泡（12-21 01:33:13–03:33:01）PASS（全清）**：227 个 30s 采样；速率 min **27.2** / P50 **50.2** / P95 50.6 / max 51.2 Hz；**0 零速率窗口、0 设备缺失、0 unhealthy**；累计 `bad_crc=0`、`bad_length=0`、`skip=0`、`seq_drop=0`、`bdrop=0`；末值 `total=377,240`、`trig=378,984`、`bcb=377,020`；队列高水位最大 **11/48**、单帧 `Serial.write` 最大 **5,192 µs**、触发间隔最大 **50 ms**；容器内存 426.5→444.7 MiB。
  - 5 个 30s 采样速率偏低（01:40:07 40.6Hz、02:18:48 43.2Hz、03:03:20 42.6Hz、**03:04:55 27.2Hz**、03:10:13 41.6Hz），但 **0 丢帧/0 板端丢弃**（03:04:55 队列高水位 11/48），说明 WiFi 短时卡顿已被 48 帧队列吸收。
  - 逐条检查容器内最近 2h 的 **1,785 条 5s 状态日志**：`d_seq/d_skip/d_crc/d_len/bdrop_d` 全为 0，`[wifi_csi_anomaly]` **0 条**。
  - 结束 `health.sh` **PASS**（`/wifi/csi 50.00Hz`、`/termite/detection 0.83Hz`、`/detections 9.00Hz`、`/scan 6.67Hz`、`/odom_raw 46.83Hz`、`map 91×78@0.05`、TF 正常；电池 12283mV 偏低提示）。
  - 日志/汇总：`out/csi_soak_2h_20261221/csi_soak.log`、`summary.json`；Jetson 原日志 `/tmp/csi_soak_20261221_013313/csi_soak.log`。
- **LM90 真重启全链路复测（12-21 03:42，新固件 + DDS 固定 docker0，PASS）**：通过管理页 `/apply.cgi action_mode= Reboot ` 重启；03:42:38 断网 → 03:42:44 CSI 0Hz（`d_skip=135`）→ 03:43:05 wlan0 IP 暂时消失 → 03:43:38 板子先恢复（CSI 0.2→1.6Hz）→ 03:44:11 Jetson wlan0 回到同一 `.103/24`、网关恢复 → 03:44:18 CSI 恢复 50.2Hz；网络中断约 93s、CSI 50Hz 恢复约 100s。`termite_ros2` StartedAt 未变/`restarts=0`/全程 healthy，Foxglove 桥全程 up 未重启（IP 未变未触发 watchdog）；mDNS 自动 `termite-esp32s3.local -> 192.168.0.100`、LM90 信道 4→9、`ipmonitor_last` 重新出现 `termite-esp32s3`（gateway_knock 重发）；期间 `[wifi_csi_anomaly]` 记录 `d_skip=135/88`（bad_crc/seq_drop/bdrop 全 0）；结束 `health.sh` PASS（scan 6.66/odom_raw 45.64/imu 19.99/detections 9.16/radar 0.83/csi 48.97Hz/map 91×78，电池 12274mV 偏低）。详见 `docs/系统固化与运维.md` 第八节。
- **回归**：纯逻辑单测 238 项通过，ruff/mypy/compileall 通过。

## 尚未完成

- 场景对比（遮挡/手持移动/不同位置）后再筛选 CSI 特征，进入双模特征融合（按 PPT 的 MB-CFNet 路线）；已先完成 235 个毫米波窗口的 2.56 s CSI 窗口离线对齐（234/235 有 CSI，输出见 `docs/CSI雷达离线对齐.md`）。
- 用户浏览器侧最终确认：LM90 接口已返回 `termite-esp32s3`（当前 `.100`），刷新页面应可见。
- 双频 5 GHz CSI（ESP32-C5 板子已坏，暂缓；当前 ESP32-S3 2.4 GHz 路径已稳定）。
