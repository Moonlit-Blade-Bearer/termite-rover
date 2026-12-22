# WonderMK K230 接线与对时（T10.2 收尾）

> 适用板子：幻尔 WonderMK K230 视觉模块（黑色外壳，CanMV `k230_canmv_wondermk` 定制镜像，固件 `v0.9.0-firmware` 冻结、不烧固件）。
> 目标：在不烧固件的前提下，把 K230 采集时刻换算成 Jetson 主机时间，实测**采集→主机收到**的绝对延迟。
> 相关：[延迟标定.md](延迟标定.md)（第 6 节）｜[K230视觉链路.md](K230视觉链路.md)｜[系统固化与运维.md](系统固化与运维.md)

## 1. 结论速览

| 项 | 结果 |
| --- | --- |
| 对时方向 | **反向脉冲：K230 发 → Jetson 收**（原方向 Jetson → K230 反复失败，改用反向） |
| 当前接线 | **2026-12-22 晚已恢复单根信号线**：K230 物理 **4 脚 IO50** ↔ Jetson **pin 7**（GPIO216 / GPIO09）；**GND 不接**（USB 已共地，避免地环路）；5V 不接。接单根后脉冲捕获恢复 1Hz、`health.sh --strict` PASS，继续观察 Jetson 稳定性 |
| K230 端 | `detector.py` 每 1s 在 IO50 发 5ms 高脉冲，检测帧 JSON 追加 `p`（脉冲 ticks_ms）和 `pn`（脉冲序号）；CRC = `0xFB4C` |
| Jetson 端 | `termite-k230-pulse.service` 常驻捕获 pin7 上升沿写 `k230_pulses.log`；`vision_receiver` 用 `PulseMapper` 在线把 K230 `t` 转成真实主机时间戳，无脉冲时回退旧 `OffsetEstimator` |
| 离线标定（20.04s） | 绝对延迟 **min 48.12 / P50 50.06 / P95 51.44 / max 52.05ms**（mean 50.11ms，抖动 <4ms）；177 帧/168 帧可映射/20 对脉冲/bad_crc=0 |
| 在线实测（20.24s，00:03） | `/detections` age **min 49.69 / P50 57.59 / P95 78.05 / max 104.56ms**（真实绝对延迟 + DDS/调度；旧 `OffsetEstimator` 只是相对最小偏移，P95≈102.6ms） |

## 2. 接口与引脚（按原理图 + 实物核对）

依据：`E:\学习\百度网盘\WonderMK视觉模块\3.芯片资料&镜像&AI模型文件\04 原理图文件\SCH_K230线上款AI大模型公开版原理图202601.pdf` 第 4 页《Debug/UART_I2C接口电路》（5264-4PW 座，J2=UART 口，J4=I2C 口，J6 10Pin 在原理图有但实物未引出）。

### 2.1 当前使用的 J2（UART 4P 口）——实物孔位

以本次实测/用户确认的**实物孔位**为准：

| 实物脚位 | 信号 | 说明 | 当前接线 |
| --- | --- | --- | --- |
| **1** | **5V** | 电源（经 F3 保险） | **不接**（勿与 Jetson 5V 互灌） |
| **2** | **GND** | 地 | **不接**（USB 已共地；多接这条 GND 线疑似导致 Jetson 掉线） |
| **3** | **IO51**（UART3_RXD） | 备用；实测在 K230 侧只能输出、读不到输入 | 悬空 |
| **4** | **IO50**（UART3_TXD） | 经 R86 100Ω 串联 + R115 4.7K 上拉到 3.3V | ↔ Jetson pin 7（GPIO216/GPIO09） |

> ⚠️ **原理图脚号与本次实物孔位编号相反**：原理图 J2 按 1=GND、2=IO50(TXD)、3=IO51(RXD)、4=5V 编号；本次实物孔位实测为 1=5V、2=GND、3=IO51、4=IO50。**不要照原理图数字直接对孔**，接线以“信号名 + 万用表通断/实测”为准。

### 2.2 另一个 J4（I2C 4P 口，未采用）

原理图：1=GND、2=I2C2_SCL/GPIO11、3=I2C2_SDA/GPIO12、4=5V（各信号经 100Ω + 4.7K 上拉）。本次实测该口物理顺序为 1=GND、2=GPIO11、3=GPIO12、4=5V；**未用于对时**，如需双向 GPIO 可再评估，接线前务必重新量通断。

### 2.3 Jetson Nano 端（40-pin J41）

| Jetson 引脚 | 信号 | 说明 |
| --- | --- | --- |
| **pin 7** | GPIO216 / GPIO09 | 输入，`Jetson.GPIO` BOARD 模式 pin 7，捕获上升沿 |
| **pin 6** | GND | 与 K230 已通过 USB 共地，不需要再接杜邦线 |

> ⚠️ **2026-12-22 稳定性更新**：之前接了两根杜邦线（IO50→pin7 + GND→pin6）时，Jetson 多次开机几分钟后整机/WiFi 失联；拔掉两根线后恢复稳定（Jetson 与 K230 已通过 USB 共地，第二根 GND 线是多余的地环路；且 K230 开机比 Jetson 快，IO50 会在 Jetson 启动完成前往 pin7 灌 3.3V）。
> 拆掉两根线后 Jetson 恢复稳定；2026-12-22 22:57 已恢复**单根信号线**（K230 4 脚 IO50 → Jetson pin7，GND 仍不接）：脉冲捕获恢复、健康检查 PASS、`/detections` 脉冲映射正常、Jetson 未再掉线（继续观察）。**GND 线不要再接**；K230 上电时尽量确保 Jetson 已上电或同时上电。

- 两端均为 3.3V 电平，**无需电平转换或额外上拉**；
- K230 端 4 脚有 4.7K 上拉、串联 100Ω，杜邦线直连即可；
- Jetson 容器内看不到 GPIO（`Jetson.GPIO` 只在宿主机可用），所以脉冲捕获必须跑在**宿主机**的 systemd 服务里，通过共享的 `~/ros2_ws/k230_pulses.log`（容器内 `/root/ros2_ws/k230_pulses.log`）交给节点。

## 3. 为什么是“反向脉冲”

调试记录（2026-12-21）：

1. 最初方案是 **Jetson pin7 输出脉冲 → K230 4P 口输入**。但 J2/J4 两个口、pin7/pin15 输出、K230 IO10/IO9/IO11/IO12/IO51 各种输入配置（PULL_DOWN/NONE/UP）都试过：
   - K230 把脚设输入时，Jetson 输出 0/1，K230 `p.value()` 始终读到 1（低电平拉不下去，K230 侧量到 2.5–3V）；
   - 杜邦线/原配插头通断均 <1Ω，非线材问题；IO51 设 `Pin.irq` 试过一次直接卡死、USB 重枚举。
2. 反方向 **K230 输出 → Jetson 输入**一直稳定：K230 IO50 输出 0/1，Jetson pin7 连续读到 0/1 正确；因此改为 K230 在 IO50 发脉冲、Jetson pin7 只收边沿。**最终采用单根信号线（GND 不接，见 2026-12-22 稳定性更新）。**
3. 注意 `Jetson.GPIO` 已装（2.0.17）。捕获边沿必须用 `Jetson.GPIO.add_event_detect(RISING, callback)`；不要用 sysfs `select` 轮询 `/sys/class/gpio/.../value`，本内核上该文件一直可读，会产生大量假边沿。

## 4. 脉冲协议与双方实现

### 4.1 K230 检测脚本（`scripts/k230_detector.py` → `/sdcard/termite/detector.py`）

- 导入 `FPIOA, Pin`，`fpioa.set_function(50, FPIOA.GPIO50)`，`pulse_pin = Pin(50, Pin.OUT)`，初始拉低；
- 主循环内每 `PULSE_MS=1000ms` 到点：拉高 → 记 `pulse_tick = time.ticks_ms()` → `sleep_ms(5)` → 拉低 → `pulse_seq += 1`；
- 每 2 帧（`SEND_EVERY=2`，约 9Hz）发送的 JSON 附加 `"p": pulse_tick, "pn": pulse_seq`：
  ```json
  {"w":640,"h":360,"fps":19.1,"t":123456,"d":[...],"p":123000,"pn":7}
  ```
  `t` 仍是 `snapshot()` 后立刻记的采集时刻 `ticks_ms()`；`p` 是该帧发出时**最近一次脉冲**的 K230 ticks；`pn` 是脉冲序号。
- 检测脚本变化后 CRC16 由 `0x4A53` 变为 **`0xFB4C`**（4884B），必须用 `python scripts/make_k230_main.py scripts/k230_detector.py scripts/k230_main.py` 重新生成 `/sdcard/main.py`（`EXPECT = 0xFB4C`）。
- SD 卡已备份：`/sdcard/termite/detector.py.bak`、`/sdcard/main.py.bak`；`MAX_SEC=0` 保持不变。
- 实测脉冲间隔：K230 侧 P50 1015.0 / P95 1019.3ms（均值 999.05ms，受约 56ms 主循环节拍影响）。

### 4.2 Jetson 宿主机捕获（`tools/k230_pulse_capture.py` + `scripts/termite-k230-pulse.service`）

- systemd 服务开机启动，root 运行 `python3 /home/chl/ros2_ws/tools/k230_pulse_capture.py --out /home/chl/ros2_ws/k230_pulses.log`；
- `GPIO.setmode(BOARD)`、`setup(7, IN)`、`add_event_detect(7, RISING, callback, bouncetime=100)`；
- 每次上升沿把 `time.time()`（epoch 秒，6 位小数）追加一行到 `k230_pulses.log` 并 flush；
- 服务启动时截断日志；`vision_receiver` 检测到 inode 变化或文件变短会清掉旧边沿重新读。
- 日志按字节轮转：`RotatingLineWriter` 默认 `--max-bytes 8 MiB`、`--backup-count 1`（保留 `k230_pulses.log.1`；按 1Hz 约 1.4MB/天，两个文件约 11 天封顶）；写满时先改名再新建当前文件，`vision_receiver` 通过 inode 变化自动重置读取偏移。
- 看门狗同时自检本服务：inactive 自动 `systemctl start`；active 但 `k230_pulses.log` >5s 未更新只记日志告警，不盲目重启（可能是 K230 未接/脉冲停，`/detections` 会回退旧 `OffsetEstimator`）。`PULSE_UNIT`/`PULSE_LOG`/`PULSE_STALE_SEC` 可覆盖，便于台架测试。
- 安装/启动：
  ```bash
  sudo cp ~/termite-rover/scripts/termite-k230-pulse.service /etc/systemd/system/
  sudo systemctl daemon-reload
  sudo systemctl enable --now termite-k230-pulse.service
  ```
- 日常部署：`scripts/deploy.ps1` 会自动把 `tools/k230_pulse_capture.py`、`k230_pulse_probe.py`、`latency_probe.py`、`radar_observe.py`、`analyze_static_bag.py`、`replay_check.py`、`bench_detector.py` 同步到宿主机 `~/ros2_ws/tools/`，并检查 3 个 systemd 单元是否与仓库一致；有差异时若免密 sudo 可用就自动安装，否则打印手工 `sudo cp ... && sudo systemctl daemon-reload` 命令。

### 4.3 `vision_receiver` 在线映射（`ros2_ws/src/termite_bringup/termite_bringup/vision_core.py` / `vision_receiver.py`）

- 新参数：`pulse_file`（默认 `/root/ros2_ws/k230_pulses.log`）、`pulse_stamp`（默认 `true`，可设 `false` 强制回退旧逻辑）；
- `PulseMapper`（纯逻辑，单测见 `test/test_vision_core.py`）：
  1. 每收到一帧带 `pn`/`p` 的帧，把新 `pn` 与帧到达前最近一个上升沿配对，得到 `(pn, p_tick, host_edge_ts)`；
  2. 用最近两对脉冲线性映射：`host(t_cap) = T1 + (T2 - T1) * (t_cap - p1) / (p2 - p1)`；
  3. 配对数 <2 或参数缺失时返回 `None`，节点回退 `OffsetEstimator`（旧滑窗最小偏移）；K230 重启导致 `pn` 归零时自动清空旧映射、保留窗口内新边沿重新配对（约 2 个脉冲周期内短暂回退，不会继续用旧时钟）；
- 日志每 5s 输出 `pulse=<映射帧数> fallback=<回退帧数>`；正常启动后 fallback 只出现最初几帧（等第二对脉冲），之后应一直是 `fallback=8` 左右不再增长；
- 串口读取顺手修了一个延迟坑：原来 `serial.Serial(timeout=0.1)` + `read(4096)`，帧只有几百字节时每次会等满 100ms 才返回，使在线 age 多 60–90ms；改为 `timeout=0.02` + 按 `in_waiting` 立即读之后在线延迟回到 ~57ms（含 DDS/调度）。

## 5. 实测结果

### 5.1 离线绝对延迟（`tools/k230_pulse_probe.py`，2026-12-21 23:18）

- 条件：探针在 Jetson 宿主机 root 运行，`--pause-vision` 临时 SIGSTOP `vision_receiver`，直接读 `/dev/k230`；20.04s；
- 结果（`out/k230_pulse_probe_20261221/k230_pulse_probe.json`）：
  - frames=177，可映射 168，pulse_pairs=20，pulse_edges=20，bad_crc=0，bad_json=0；
  - **绝对延迟 ms：min 48.12 / P50 50.06 / P95 51.44 / max 52.05 / mean 50.11**（抖动 <4ms）；
  - 组成：主要是一帧 YOLO 推理（17.9fps≈56ms/帧，推理约 45–50ms）+ USB CDC 115200（~50B≈4ms）+ 主机读取/调度；映射误差 ≈1ms tick 量化 + 边沿回调（<1ms），满足 <20ms。

### 5.2 在线映射（`tools/latency_probe.py`，2026-12-22 00:03）

- 部署并重启 `vision_receiver` 后，日志稳定 `pulse≈九成帧数、fallback=8`（启动后不再增长）；
- 20.24s ROS 探针（`out/latency_probe_pulse_20261221/latency_probe_pulse.json`）：
  - `/detections` n=177，age min 49.69 / **P50 57.59 / P95 78.05 / max 104.56ms**（mean 60.48），间隔 P50 113.33ms；
  - 与离线 50.06ms 的差值主要是 ROS 发布→DDS→探针回调的调度开销（约 7ms 起）；P95 78ms 比旧 `OffsetEstimator` 的 102.6ms 更稳；
  - 同期 `health.sh` PASS：`/scan` 6.49–6.66Hz、`/detections` 8.82Hz、`/termite/detection` 0.67–0.83Hz、`/wifi/csi` 50.1Hz。

### 5.3 15 分钟回归浸泡（2026-12-22 00:04:47–00:19:50 PASS）

- 原始日志：`out/k230_regression_15m_20261222/k230_regression_15m.log`（每 5s 记录 `pulses`/`vision_receiver` 日志，每 3 轮跑一次 `health.sh`，实际历时 898s）；
- K230 脉冲日志 585 → 1483 行（delta 898，**1.00Hz**）；
- `/detections` 帧数 972 → 8878（delta 7906，**8.80Hz**；5 个 3 分钟分桶 8.78–9.11Hz 无衰减），`pulse` 映射计数增量与帧增量完全一致（7906），`fallback` 全程保持 8 不变（仅启动时等第二对脉冲；重启节点后新实例稳定在 9），**bad_crc=0、bad_json=0**，采样时 `last_rx` 最大 0.1s；
- 32 次 `health.sh` **全部 PASS**：`/scan` 6.49–6.67（中位 6.50）、`/detections` 8.82–9.00（中位 8.83）、`/termite/detection` 0.17–0.83（中位 0.83，偶发 6s 窗口只含 1 帧）、`/wifi/csi` 42.99–51.11（中位 50.12）Hz；
- 容器 `restarts=0`，期间内核无 USB/tty 事件，结束 `health.sh` PASS（scan 6.66 / detections 8.83 / radar 0.83 / csi 50.65Hz）。

### 5.4 时间对齐 / 融合复测（2026-12-22 00:43–00:44）

- 25.24s `latency_probe`（`out/time_align_pulse_20261222/latency_probe.json`）：`/detections` n=222，age P50 **57.89** / P95 **77.31ms**（min 50.86 / max 109.21）；`/time_align/status` align_rate 1.0、spread P50 60.7/P95 74.9ms；`fusion_grid` vision age P50 **110.3** / P95 **165.8ms**（<300ms，含 10Hz 栅格等待 0–113ms），scan/radar/csi/vision 四项 pass。
- 23s 静止 bag（Jetson `~/ros2_ws/bags/pulse_check_20261222`，分析 `out/time_align_pulse_20261222/bag_check.json`）：204 帧 `/detections` 录包接收−stamp P50 **51.79** / P95 **54.94ms**、0 逆序；231 条 `/fusion/state` 中 230 条 `age_ms.vision` 与 `state.stamp − header.stamp` 误差 <1ms（唯一例外是录包前已到的首帧），确认下游无重复修正。详见 `docs/T10.3-时间对齐.md`。

### 5.5 检测雷达优化后最终复测（2026-12-22 01:22）

- `out/radar_latency_20261222/latency_probe_final.json`（25.22s）：`/detections` age P50 **53.33** / P95 **58.43ms**；检测雷达 infer P50 **44.6** / P95 **62.2ms**、总 age P50 **54.3** / P95 **73.4ms**；`fusion_grid` vision 105.7/156.7ms、radar 714.4/1277.7ms（limit 3000）、scan 80.4/154.6、csi 18.3/19.5，四项 pass。
- 看门狗 `scripts/watchdog.sh` 已改为单次 6s 轻量 rclpy 四路探针（`nice -n 19`）；`/detections` 断流三级策略：连续 2 轮无数据且 `/dev/k230` 存在 → 重拉 `vision_receiver`，再 2 轮无数据 → `reset_k230_usb.sh` 按 `1209:abd1` 做 USB 复位，再不行只记日志等人工；设备不存在只记日志等待枚举/重插。看门狗同时自检脉冲服务（inactive 自动 start；日志 >5s 不更新只告警）。详见 `docs/系统固化与运维.md` 第四节、`docs/延迟标定.md` 第 7 节。

## 6. 复现与日常检查

```powershell
# PC 侧部署 ROS 节点 + 脚本 + 宿主机 tools，并检查 systemd 单元（改完代码跑这个）
powershell -ExecutionPolicy Bypass -File scripts\deploy.ps1

# Jetson 上确认服务
systemctl is-active termite-k230-pulse.service
wc -l /home/chl/ros2_ws/k230_pulses.log
docker logs --tail 80 termite_ros2 2>&1 | grep vision_receiver | tail -2

# 一键体检（包含 K230 脉冲捕获检查，计入 RESULT）；--strict 时 WARN 退出码 1
bash ~/termite-rover/scripts/health.sh
bash ~/termite-rover/scripts/health.sh --strict
# 期望看到：K230 脉冲捕获: active（... 行，最后更新 0–1s 前） + RESULT: PASS
# 负向自测（模拟服务/日志异常，应输出 WARN 且 RESULT: WARN；带 --strict 退出码 1）：
PULSE_LOG=/tmp/does-not-exist-k230.log bash ~/termite-rover/scripts/health.sh
PULSE_LOG=/tmp/does-not-exist-k230.log bash ~/termite-rover/scripts/health.sh --strict

# 离线复测绝对延迟
sudo python3 /home/chl/ros2_ws/tools/k230_pulse_probe.py --duration 20 \
  --out /home/chl/ros2_ws/k230_pulse_probe.json --pause-vision

# 在线探针（容器内）
docker exec termite_ros2 bash -lc 'source /opt/ros/humble/install/setup.bash && \
  source /root/ros2_ws/install/setup.bash && export ROS_DOMAIN_ID=42 && \
  python3 /root/ros2_ws/tools/latency_probe.py --duration 20 \
    --out /root/ros2_ws/latency_probe_pulse.json'
```

> `health.sh` 的脉冲检查：宿主机上确认 `termite-k230-pulse.service` active 且 `k230_pulses.log` 非空、3s 内更新；服务或日志异常会输出 `WARN` 并让 `RESULT` 变成 `WARN`（避免静默退回旧 `OffsetEstimator` 而体检仍显示 PASS）。

## 7. 踩坑清单

1. **原理图脚号 ≠ 实测实物孔位**：J2 原理图 1=GND/2=IO50/3=IO51/4=5V，本次实物孔位 1=5V/2=GND/3=IO51/4=IO50；接错有把 5V 灌到信号脚的风险，务必按信号名/通断接。
2. **Jetson → K230 不可用**：K230 侧输入读不到低电平，已放弃；保持 K230→Jetson 反向脉冲。
3. **sysfs 轮询出假边沿**：必须 `Jetson.GPIO` 边沿回调；探针/守护进程都在宿主机 root 运行。
4. **串口 100ms 读超时**：`vision_receiver` 已改为 `timeout=0.02` + `in_waiting`；如再改串口读取逻辑，注意别退化。
5. **`pkill -f 'vision_receiver --ros-args'` 会杀掉自己的 `docker exec bash -c`**：应 `pgrep -f 'vision_receiver --ros-[a]rgs'` 取 PID 再 `kill -STOP/-CONT`。
6. **K230 SD 卡上传**：该固件 `binascii.a2b_base64` 只收 bytes，用 `ubinascii.a2b_base64(str)` 分块传；写完必须 `f.close()`；写卡报 EPERM/USB 卡住时断电重插或换读卡器。`main.py` 不能改名/删除，改了 `detector.py` 必须同步重生成 `main.py`（CRC 0xFB4C）。
7. **USB Hub 重枚举 / K230 断流**：K230/雷达/激光雷达共享 Hub 时插拔可能让节点进程活着但串口 fd 失效；现由 `scripts/watchdog.sh` 单次 6s 轻量探针检查四路：
   - `/termite/detection`、`/scan` 连续 2 轮无数据 → 直接 `pkill` 对应节点，由 launch respawn 恢复（重开串口）；
   - `/detections` 连续 2 轮无数据 → `/dev/k230` 存在先重拉 `vision_receiver`（marker=1）；再连续 2 轮仍无数据 → `scripts/reset_k230_usb.sh` 只针对 `1209:abd1` 的 USB 设备 sysfs `authorized 0→1` 复位（marker=2）；再不行只记日志等人工；设备不存在只记日志等待枚举/重插。
   - 台架实测：复位后 `/dev/k230` 从 `ttyACM0 → ttyACM1` 重新枚举，旧 `vision_receiver` 自动重连、`/detections` 8.82Hz、`health.sh` PASS，检测雷达/激光雷达/RRC 不受影响。若设备在而 K230 固件自身静默卡死，复位 USB 相当于软件重插；仍无效时需物理断电/重插 K230。
8. **不烧 K230 固件**：`v0.9.0-firmware` 冻结，只改 SD 卡脚本；不要动默认 `COMMUNICATION_PROTOCOL="i2c"` 等固件配置。
