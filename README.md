# termite-rover — 无人车白蚁探测系统

基于 **Jetson Nano B01**（ROS2 Humble 容器）的阿克曼式无人车，搭载 **60GHz 毫米波雷达（TI IWR6843AOPEVM）**、声学/低频雷达备选通道、机械臂与 K230 视觉载荷，用于木材/建筑场景的地下白蚁活动探测，并构建/标注相关数据集。

![当前架构图](docs/架构图_当前.png)

> 当前架构图（2026-12-18）：在旧版 `docs/架构图.png` 原图基础上**仅新增 Wi-Fi CSI 分支**（Lenovo LM90 5G MiFi + ESP32-S3 CSI 节点，含 PPT 目标 C5 双频说明），并清理旧图右上角水印；旧版原图保留，矢量源文件 `docs/架构图_当前.svg` 由 `scripts/gen_architecture_diagram.py` 生成。

## 当前状态（2026-12-22）

| 线 | 状态 |
| --- | --- |
| **M1 底盘 / 固件** | ✅ RRC-M4 驱动栈在容器内跑通（`/odom_raw` ≈42 Hz、IMU ≈19.5 Hz）；固件补丁 A（上位机失联 500 ms 停电机）已烧录；**手柄 B1/B2**：飞智 XInput 与幻尔 HID 都能直连 STM32，B2 直控底盘已编译、待上车 |
| **M2 大脑** | ✅ **不刷机**：L4T R32.7.6 + `dustynv/ros:humble-ros-base-l4t-r32.7.1` 派生镜像；容器自启、三层看门狗、断电恢复、chrony 对时全部验收；**PC 工具链 2026-12-16 已配好**：VS Code Remote-SSH `ssh jetson` + Foxglove Studio 1.87.0（免登录）+ Jetson 只读桥 `termite-foxglove:humble`（`ws://chl-desktop.local:8765`，`capabilities=[connectionGraph]`），实测实时显示话题/电池/IMU/里程计曲线；`entrypoint` 已加 `rrc_guard.py` 冷启动 RRC 遥测自愈（02:24 容器重启 + 02:35 整机断电冷启动均实测生效），`health.sh` 已改 6s rclpy 直连体检（重启后 RESULT PASS，不走 CLI daemon）；`deploy.ps1` 同步改 PC 侧 LF + tar 原子同步（修掉远端 sed 删行尾 r）；**2026-12-21 加固**：主栈 CycloneDDS 固定绑 `docker0`（`docker/cyclonedds_docker0.xml`），wlan0 DHCP IP 变化不再影响 ROS；`scripts/watchdog.sh` 检测 wlan0 IP 变化自动重启 `termite_ros2` + Foxglove 桥；LM90 真重启约 93s 全链路自动恢复 PASS（容器 `restarts=0`） |
| **M3 建图** | 🟡 栈就绪：RPLIDAR A1（≈6.7 Hz）+ slam_toolbox，`/map` 与 `map→base_link` TF 已验证；已保存原地小图快照 `maps/termite_map.*`（67×79，大部分 unknown）供离线验证；**2026-12-16 一键建图会话 `scripts/mapping_session.sh` 冒烟 PASS**（预检全绿、录 9 话题、`--duration 5` 自动存图、Enter/Ctrl-C 交互收尾均 rc=0，测试产物已清理）；待车/场地绕场建图（T3.3） |
| **M5 视觉** | ✅ K230 YOLOv8n 320 @19.3 FPS；30 分钟 16,955 帧、0 坏帧，`/detections` 8.9 Hz；开机自启；**桌面 COM13：人像 89/89 dets、5 分钟 2,639 帧/0 坏帧、age P95≈100ms**；**2026-12-16 K230 重插后 15 分钟静止复测 PASS**（893s，`/detections` 8.76–9.00 Hz 中位 8.89，内存 487.6–515.1 MB，50°C，0 重启）；02:47 发现约 60 分钟后曾静默离线一次（USB 仍在、无帧，已记录）；第 3 次重插后 **30 分钟带 dmesg/udev 监测 PASS**（8.76–9.07 Hz 中位 8.89，0 USB/udev 事件）；**2 小时长稳 FAIL（复现静默离线）**：K230 两次都在枚举后约 **60 分 04–05 秒**停止输出帧（`/dev/k230` 仍在、USB/内核 0 事件、frames 冻结、bad_crc/json=0，需物理重插）；**根因已定位：K230 detector `MAX_SEC=3600` 定时退出（非硬件），2026-12-17 已改 `MAX_SEC=0`、重生成 `main.py` 并写卡，00:52 上电后 70 分钟复测 PASS（8.76–9.09Hz 中位 8.89，覆盖旧 60min 退出点、无 `$TIMEOUT`/`$STOP`）**；电池 2h 12.464→12.339V（min 12.324）、扫描/雷达全程稳定、容器 0 重启 |
| **M9 毫米波探测** | ✅ 747 会话 / 44 GB 数据集；多任务 CNN **AUC 0.9418**、深度 MAE 5.5 mm、温度缩放校准；`/termite/detection` 已部署；**604 个有 raw 的会话回放 604/604 帧数一致**；**端到端离线推理正/负样本 5/5、0/5；全量 test 25,846 窗复现 AUC 0.9418 / MAE 5.498mm；全量 CSV 重算 110 会话指标一致；误差分析定位 45/50mm 深度饱和、35/40mm 胡桃木漏检、50mm 榉木误报；薄板偏移+深度区间已进节点（test MAE 5.498→5.290，区间覆盖率 0.85–0.99）**；剩余活体/木板实测 |
| **M10 时间对齐** | ✅ 10 Hz 公共栅格，age P95：视觉 176–182 ms、激光 151–157 ms、雷达 1.36–1.38 s（全部达标）；**ESP32-S3 Wi-Fi CSI 真机接入**：`/dev/esp32_csi` 50 Hz、0 坏 CRC/丢序，公共栅格 `csi` age P95 10.5–13.3 ms、四项全 pass，`health.sh` PASS；固件主机名顺序修复 + mDNS `termite-esp32s3.local`；按 STM32/ESP8266 老方案在入网后对网关 `:80` 做一次 TCP 叩门，LM90 接口 `ipmonitor` 已出现 `termite-esp32s3`（现 DHCP `.100`）；`wifi_csi_receiver` mDNS 自动更新触发 IP（板子保持 DHCP）；30 分钟浸泡 PASS；**新固件（队列 48 + type=2 统计帧）2 小时浸泡全清 PASS（227 采样、P50 50.2 Hz、0 零窗/0 坏 CRC/0 skip/0 丢序/0 板端丢弃，队列高水位 11/48）**；5 分钟 bag 导出 15049 帧≈50.15 Hz，雷达 235 窗口对齐（234 有 CSI），192 维特征向量 NPZ + PCA/相关性基线；场景实验录制/分析/对比管线与双模融合离线基线已建；60 s bag 导出 3019 行（≈50.3 Hz） |
| **M11 CAN 辅助通道** | 🟡 板载 VP230 + 120R 已确认；**协议 v1.0 冻结** + Python 编解码/节点状态机 + C 编解码（10 组）+ 节点状态机（8 组）+ bxCAN 配置（5 组）+ DBC；**24h 压缩模拟 PASS**；**F407 HAL/IRQ/FreeRTOS 已集成，Keil 编译 0 error / 0 warning（未烧板）**；等 USB-CAN 台架 |
| **M4 导航** | 🟡 独立 Nav2 镜像 **`termite-nav2:humble`**（2.48 GB，Nav2 1.1.20；现有 `termite_ros2` 未动）；**车不动离线验证通过**：AMCL 粒子云/TF、SmacHybrid DUBIN 干跑（R_min 0.449 m、全程前进、0 `/cmd_vel`）、global/local costmap + footprint/0.54 m 膨胀/scan 对齐、Ackermann 单测；**修掉 `smooth_path: true` 会把半径压到 0.28 m**（改 false），**inflation 0.45→0.54**（满足 R_min×1.2），**RPP lookahead 收紧**，**速度统一为底盘 `/cmd_vel` 限幅 0.20 m/s / 0.50 rad/s**；`cmd_vel_mux` 仲裁实现+单测+节点冒烟 PASS；**`nav2_auto.launch.py` 集成（map_server+AMCL / Nav2 / mux）已离线冒烟（含静止 bag `use_sim_time` 回放）**；**T4.3 航点脚本 mock 验证 8/10 通过**（mock server + 自动校验已收编 `scripts/nav2_offline/`，`-Mode patrol`）；剩余完整建图 + 实车低速闭环 |

**当前基线**：`v0.9.0-firmware`（2026-12-11），hex SHA256 `BA112EF3…3902AE`，
详见 [docs/发布说明-v0.9.0.md](docs/发布说明-v0.9.0.md)。

**2026-12-22 新增（T10.2 收尾）**：K230 反向脉冲对时完成在线化——K230 IO50 每 1s 5ms 高脉冲 → Jetson pin7（GPIO216），宿主机 `termite-k230-pulse.service` 常驻捕获，`vision_receiver` 的 `PulseMapper` 用帧内 `p/pn` 线性映射给 `/detections` 打真实主机时间戳（回退旧 `OffsetEstimator`，K230 重启 `pn` 归零自动重配对）；离线绝对延迟 P50 **50.06ms** / P95 **51.44ms**，在线 `/detections` age P50 **57.59ms** / P95 **78.05ms**；15 分钟回归 PASS（898s，脉冲 1.00Hz、`/detections` 8.80Hz、0 坏帧、fallback 恒定、32/32 health PASS、容器 0 重启）。`scripts/watchdog.sh` 增加 `/termite/detection`、`/scan` 连续 2 轮无数据自动 `pkill` 节点由 respawn 重开串口（修掉 `/odom_raw` 正常时提前 `exit 0` 导致检查不执行的 bug），SIGSTOP 故障注入实测自动恢复、健康 PASS。接线/协议/踩坑见 [docs/WonderMK接线与对时.md](docs/WonderMK接线与对时.md)。**后续收尾**：`scripts/deploy.ps1` 自动同步宿主机 3 个 tools 脚本并检查 systemd 单元一致性；`scripts/health.sh` 增加 K230 脉冲捕获服务/日志新鲜度检查（计入 `RESULT: PASS`，负向自测触发 `WARN`）；`/scan` 分支 SIGSTOP `rplidar_node` 故障注入同样自动 respawn 恢复、健康 PASS。脉冲映射后融合复测：`/detections` age P50 **57.89** / P95 **77.31ms**（25s），`fusion_grid` vision age P50 **110.3** / P95 **165.8ms**（<300ms，四项 pass），23s 静止 bag 核对 204 帧接收−stamp P50 51.79 / P95 54.94ms、231 条融合状态与 header stamp 关系 230/231 误差 <1ms（无重复修正），详见 [docs/T10.3-时间对齐.md](docs/T10.3-时间对齐.md)。

**2026-12-22 续（看门狗降载 / 检测雷达单线程 / 新基线 bag）**：`scripts/watchdog.sh` 改为单次 6s 轻量 rclpy 四路探针（`nice -n 19`，旧版每 2 分钟串行 3 个 `ros2 topic hz` 进程约 30–40s，实测抢 CPU 把检测雷达推理 P95 拖到 2.4s）；新增 K230 `/detections` 断流兜底（连续 2 轮无数据、`/dev/k230` 在则重拉 `vision_receiver`，设备不在只告警），雷达/激光/K230 四分支 SIGSTOP 故障注入均 PASS。`termite_detector.py` 固定 OpenBLAS/torch 单线程后：雷达推理 **infer P50 44.6 / P95 62.2ms**（优化前 585/2389ms）、总 age P50 54.3 / P95 73.4ms，`fusion_grid` radar age P50 714 / P95 1278ms（limit 3000），四项 pass；`health.sh` 探针同样 `nice -n 19`；最终 25s `latency_probe` `/detections` age P50 53.3 / P95 58.4ms。新录 **2026-12-22 脉冲对时版静止全链路 bag**（58.5s / 14,956 条 / 15 话题 / 8.2MB，`~/ros2_ws/bags/static_pulse_20261222`，含 CSI/fusion/time_align 状态），回放冒烟 PASS，详见 [docs/静止bag基线.md](docs/静止bag基线.md)、[docs/延迟标定.md](docs/延迟标定.md) 第 7 节。

**2026-12-22 续②（验证脚本入库 / 严格体检 / K230 USB 复位兜底 / 20 分钟回归）**：新增 `tools/radar_observe.py`、`tools/bench_detector.py`、`tools/analyze_static_bag.py`、`tools/replay_check.py`（`deploy.ps1` 自动同步）；`health.sh --strict` 在 WARN 时退出码 1（默认仍 0，未知参数 2）；看门狗 K230 `/detections` 断流升级为：重拉 `vision_receiver` → 仍无数据则 `scripts/reset_k230_usb.sh` 只对 `1209:abd1` 做 USB sysfs `authorized 0→1` 复位 → 再不行只记日志；台架实测复位后 `/dev/k230` `ttyACM0→ttyACM1`、旧接收节点自动重连、`/detections` 8.82Hz、其他 USB 设备不受影响、`health.sh` PASS；CI 增加 `bash -n scripts/*.sh` 与 `tools/` 语法编译检查。**20 分钟短回归 PASS**（01:42:15–02:02:16，1201s）：脉冲 0.999Hz、`/detections` 8.837Hz（10,525 帧全部脉冲映射、fallback 恒 10、bad_crc/json=0）、检测雷达 fps 99.6–99.8、16/16 `health.sh` PASS（scan 中位 6.66、detections 8.83、radar 0.83、CSI 50.31Hz）、3 次雷达观察 infer P50 40.95–41.05 / P95 45.06–54.55ms、age P95 59.35–76.32ms、看门狗运行 10 次无异常、容器 `restarts=0`、内核 0 USB 事件；汇总见 `out/regression_final_20m_20261222/`。

**2026-12-22 续③（断电恢复验收 / 建图冒烟 / 日志轮转）**：整机断电重启后检查（uptime 6min）：`termite_ros2` healthy、restarts=0；`termite-k230-pulse.service`、`termite-watchdog.timer` 均 enabled+active；看门狗 14:39/14:41 自动运行 2 次无告警；`/dev/k230(ttyACM0)`、`/dev/radar_cfg(ttyUSB2)`、`/dev/radar_data(ttyUSB3)`、`/dev/rrc(ttyACM1)` udev 软链重建；脉冲日志持续 1Hz、`vision_receiver` `pulse=3282 fallback=6`（持续映射）；`health.sh --strict` PASS（scan 6.16、detections 8.83、radar 0.83、CSI 50.29Hz）。`mapping_session.sh --duration 5 --no-save-map` 冒烟 rc=0（21s、预检 11 路全绿、5.286s/1305 条/11 话题均有数据、测试 bag 已清理）。`k230_pulse_capture.py` 加 `RotatingLineWriter`（默认 8MiB 轮转、保留 1 个 `.log.1` 备份）并补 3 项单测，总计 256 项；重启脉冲服务后日志切换正常、`vision_receiver` 持续映射（fallback=6 恒定）、`health.sh --strict` PASS。

**2026-12-22 续④（脉冲服务自检 / 操作卡片更新）**：`watchdog.sh` 增加 K230 脉冲服务检查：`termite-k230-pulse.service` inactive 自动 `systemctl start`；active 但 `k230_pulses.log` >5s 未更新只记日志告警（K230 未接/脉冲停时不盲目重启）；实测停服务后看门狗启动成功、vision `pulse=15001 fallback=6`，旧日志/缺失日志均告警。`docs/操作卡片.md` 更新到 2026-12-22（单探针看门狗、K230 三级自愈、脉冲服务、`health --strict`、新静态 bag/验证工具、故障速查与文档索引）。

**2026-12-22 续⑤（自动存图冒烟 / 旧文档一致性清理）**：`mapping_session.sh --duration 5` 自动存图分支复验 rc=0（25s）：预检全绿（battery 12.462V、imu 19.58、odom 29.97、odom_raw 46.96、radar 0.8、scan 6.39、tf 79.92、vision 8.79、CSI 50.55Hz），`map_saver_cli` 生成 `termite_map_20261222_150953.yaml/.pgm`（PGM 69×94、6499B），测试 bag 与测试地图已清理。旧文档同步：`docs/上车测试计划.md`（battery 12.46–12.52V、上电 `health --strict`/服务检查、K230 相机 TF 待装车实测、建图 11 话题、2026-12-22 两次冒烟记录、手动录包补 CSI 话题）、`docs/全传感器静止浸泡.md`（标注历史记录+当前自愈/优化状态）、`docs/时间同步.md`（K230 改反向脉冲对时）、`docs/接线与上电checklist.md`（`health --strict`、服务/脉冲/K230/检测雷达/CSI 期望值）、`docs/K230视觉链路.md`、`docs/WonderMK接线与对时.md`。

**2026-12-22 续⑥（工具单测 + shellcheck）**：新增 `test_tool_helpers.py`（`tools/radar_observe.py`、`tools/analyze_static_bag.py` 纯统计函数与无 ROS 导入检查，`analyze_static_bag.py` 的 ROS 导入移入 `analyze()` 内）和 `test_k230_pulse_capture.py` 2 项补充测试（无上限/缺失文件轮转），单测 **261** 项；ShellCheck 0.12 修掉 4 个脚本问题：`jetson_wifi_priority.sh` pipefail+grep 竞态改进程替换、`mapping_session.sh` 删除未用变量、`nav2_auto.sh` 参数拼接 `"$@"` 引号 bug 改为 `bash -lc '... "$@"' -- "$@"`、`test_teleop.sh` 加 `source=/dev/null` 指令；`scripts/*.sh` ShellCheck 0 warning，CI 新增 `Shell lint (shellcheck)`（未安装时 apt 安装）。

**2026-12-22 续⑦（1 小时长稳回归 PASS）**：15:16:30–16:16:30（3600s），207 个采样；脉冲 695→4279（**1.000Hz**）；`/detections` 21075→52838 帧（**8.86Hz**），**31,763 帧全部脉冲映射、fallback 恒 6、bad_crc/bad_json=0、last 最大 0.1s**；检测雷达 fps 99.7–99.9、windows 1849→4650；26/26 `health.sh` PASS（`/scan` 6.15–6.50 中位 6.33、`/detections` 8.82–9.00 中位 8.83、`/termite/detection` 0.67–0.83 中位 0.83、`/wifi/csi` 46.31–50.99 中位 50.25Hz）；10 次雷达观察 infer P50 **40.28–42.15** / P95 **44.36–55.76ms**、age P50 50.11–54.78 / P95 54.05–73.87ms、load1 1.49–3.22；看门狗 30 次运行无异常、状态文件清空、容器 `restarts=0`、内核 USB/tty 事件 0；结束 `health.sh --strict` PASS。归档 `out/regression_final_60m_20261222/{regression_final_60m.log,summary.json}`。部署后复验：`analyze_static_bag.py` 重构后输出与原 summary `same_summary=True`（14,956 条/0 解码错误）；`mapping_session.sh --duration 5 --no-save-map` rc=0（20s，预检全绿，测试 bag 已清）；`bash -n` 12 个脚本全过，`nav2_auto.sh` 参数引号修复模拟传参为独立的 `--` / `use_amcl:=true` / `initial_pose_x:=1.2`。

## 文档导航

| 文件 | 内容 |
| --- | --- |
| [docs/plan.md](docs/plan.md) | **核心 roadmap**：M0–M12 里程碑、架构修订表、BOM、风险 |
| [docs/todo.md](docs/todo.md) | 可勾选执行清单（Phase 0–12） |
| [docs/汇报-2026-12-22.md](docs/汇报-2026-12-22.md) | 阶段进度汇报（12-02～12-22 新增）与 [简版](docs/汇报-2026-12-22-简版.md) |
| [docs/操作卡片.md](docs/操作卡片.md) | 现场一页速查：不动车红线、部署/检查/建图/导航/巡检命令与故障对策 |
| [docs/Foxglove与RemoteSSH.md](docs/Foxglove与RemoteSSH.md) | Foxglove Studio 1.87.0（离线免登录）+ Jetson 只读桥（8765）+ VS Code Remote-SSH；含速度/电池/IMU/CSI 8 面板布局 |
| [docs/盘点清单.md](docs/盘点清单.md) | 硬件盘点结论 + 采购清单 |
| [docs/机械装配与螺丝采购清单.md](docs/机械装配与螺丝采购清单.md) | 装车机械紧固件清单：螺丝/螺母/垫片/铜柱规格数量与工具辅料 |
| [docs/机械装配布局与器件位置.md](docs/机械装配布局与器件位置.md) | 装车器件位置：RPLIDAR/K230/毫米波/ESP32/USB HUB/Jetson/RRC-M4/电池布局与雷达默认朝向 |
| [docs/接线与上电checklist.md](docs/接线与上电checklist.md) | 固定接口、上电顺序、烧录流程、故障对策、日常自检 |
| [docs/系统固化与运维.md](docs/系统固化与运维.md) | 容器自启、看门狗、断电恢复、健康检查 |
| [docs/RRC-M4刷机与解锁排障记录.md](docs/RRC-M4刷机与解锁排障记录.md) | 救砖、解锁、烧录与串口排障全记录 |
| [docs/固件补丁A-上位机失联看门狗.md](docs/固件补丁A-上位机失联看门狗.md) | 补丁 A：500 ms 失联停电机 |
| [docs/固件补丁B1-XInput手柄.md](docs/固件补丁B1-XInput手柄.md) | B1：飞智 XInput 直连 RRC-M4（含供电坑） |
| [docs/固件补丁B2-手柄直控底盘.md](docs/固件补丁B2-手柄直控底盘.md) | B2：手柄直控底盘 + ROS 仲裁 |
| [docs/固件静态分析.md](docs/固件静态分析.md) | cppcheck 2.22 对 B1/B2 文件的静态分析与修复记录 |
| [docs/固件协议入口加固.md](docs/固件协议入口加固.md) | 串口协议入口的 `data_length` / ID 边界检查与越界风险修复 |
| [docs/RRC-M4串口协议.md](docs/RRC-M4串口协议.md) | 帧格式、CRC-8/MAXIM、功能号、电机/舵机/IMU/手柄报文布局 |
| [docs/FreeRTOS安全配置.md](docs/FreeRTOS安全配置.md) | 栈溢出/堆耗尽钩子与复位策略 |
| [docs/固件内存与栈分析.md](docs/固件内存与栈分析.md) | Keil map 的 Flash/RAM/任务栈占用与余量 |
| [docs/可复现构建.md](docs/可复现构建.md) | 厂商源码 + 补丁重建固件的验证方法与结果 |
| [docs/ROS2节点静态审查.md](docs/ROS2节点静态审查.md) | vision_receiver / termite_detector 的静态审查与运行时待办 |
| [docs/上车测试计划.md](docs/上车测试计划.md) | 烧录、B2 架空、static_tf、低速、建图、失联、回滚的现场清单 |
| [docs/发布说明-v0.9.0.md](docs/发布说明-v0.9.0.md) | v0.9.0-firmware 基线、hex 哈希与已知限制 |
| [docs/CAN厂商资料与例程分析.md](docs/CAN厂商资料与例程分析.md) | V1.2 原理图 CAN 电路、H1 引脚、VP230/120R、例程缺口与接线 |
| [docs/CAN协议.md](docs/CAN协议.md) | CAN 协议 v1.0（冻结）：500 kbps、11 位 ID、心跳/命令/传感器/事件 |
| [docs/CAN接线与上电checklist.md](docs/CAN接线与上电checklist.md) | H1 引脚、120R 测量、USB-CAN 起 `can0`、故障对策 |
| [can/termite.dbc](can/termite.dbc) | CAN DBC：9 条报文，与 `can_protocol.py` 逐字节一致 |
| [docs/技能修复记录.md](docs/技能修复记录.md) | `~/.agents/skills/shared` 缺失模块的修复记录（tool_config / profile_store / idf_env） |
| [docs/毫米波接收器.md](docs/毫米波接收器.md) | IWR6843 接收链、167 列 CSV 格式 |
| [docs/雷达单路回放.md](docs/雷达单路回放.md) | raw UART → 解析器回放、CSV 对照、帧率/窗口统计 |
| [docs/雷达预处理回放.md](docs/雷达预处理回放.md) | CSV → 256 帧窗口 → SVD → 特征，与 all_feats 缓存对比 |
| [docs/端到端离线推理.md](docs/端到端离线推理.md) | CSV → SVD → 权重 → detected/confidence/depth，正负样本实测 |
| [docs/全量测试集复现.md](docs/全量测试集复现.md) | test 110 会话 / 25,846 窗：AUC/深度/校准全量复现 |
| [docs/测试误差分析.md](docs/测试误差分析.md) | test 分组误差：厚度/木种/湿度、漏检误报、薄板校正/深度区间/阈值结论 |
| [docs/Nav2参数草案.md](docs/Nav2参数草案.md) | Ackermann 尺寸、SmacHybrid/RPP、R_min 0.45m、独立镜像、车不动离线验证（AMCL/规划/costmap/Ackermann 单测/RPP 离线仿真） |
| [scripts/nav2_offline/README.md](scripts/nav2_offline/README.md) | 车不动一键离线检查（AMCL/planner/costmap）与冒烟（`-Mode amcl/bag/patrol`，含 T4.3 巡检 mock） |
| [docs/cmd_vel仲裁.md](docs/cmd_vel仲裁.md) | ROS 侧 `/cmd_vel` 仲裁（基础栈常驻单写者，manual/auto + 超时 + 限幅）与 B2 固件分工 |
| [scripts/nav2_auto.sh](scripts/nav2_auto.sh) | Nav2 自动导航一键启动（velocity_smoother → mux → `/cmd_vel`，可选 AMCL） |
| [scripts/mapping_session.sh](scripts/mapping_session.sh) | 一键建图会话：话题/电池/磁盘自检（含 `/wifi/csi` 警告）→ 录 11 话题 bag（含 `/wifi/csi`、`/wifi/csi/status`）→ 自动存地图 |
| [scripts/nav2_patrol.sh](scripts/nav2_patrol.sh) | T4.3 航点巡检：NavigateToPose 超时取消/重试/成功率统计 |
| [scripts/foxglove_bridge.sh](scripts/foxglove_bridge.sh) | Foxglove 只读 WebSocket 桥（0.8.5 legacy，独立容器，domain 42，`capabilities=[connectionGraph]`，支持 `--detach/--stop`） |
| [foxglove/termite_layout.json](foxglove/termite_layout.json) | Foxglove 现场布局：3D `/scan`+`/map`+TF、`/cmd_vel` 曲线、检测/雷达原始消息、日志 |
| [docs/静止bag基线.md](docs/静止bag基线.md) | 2026-12-22 脉冲对时版全链路 bag（58.5s/14,956 条/15 话题，含绝对时间戳与 CSI/fusion）与 2026-12-15 旧基线、回放方式 |
| [docs/航点巡检脚本.md](docs/航点巡检脚本.md) | T4.3 航点 YAML、超时取消/重试/成功率门槛、mock 8/10 验证（`-Mode patrol`）与现场用法 |
| [docs/全传感器静止浸泡.md](docs/全传感器静止浸泡.md) | 15 分钟浸泡 PASS；K230 静默离线事件；30 分钟 dmesg/udev 监测 PASS；2 小时长稳 FAIL 并定位约 60min 停帧规律；MAX_SEC=0 修复后 70 分钟复测 PASS |
| [docs/K230视觉链路.md](docs/K230视觉链路.md) | K230 端侧 YOLO、帧协议、开机自启 |
| [docs/T10.3-时间对齐.md](docs/T10.3-时间对齐.md) | 10 Hz 公共栅格与 age P95 指标（含 Wi-Fi CSI 接入、2026-12-22 脉冲对时后复测） |
| [docs/WiFi_CSI接入.md](docs/WiFi_CSI接入.md) | ESP32-S3 Wi-Fi CSI：路由器看不到设备的原因、协议/节点/录包/融合实测与上板步骤 |
| [docs/CSI离线分析.md](docs/CSI离线分析.md) | 5 分钟真机 CSI 录包导出（15049 帧/50.15Hz）与离线幅度/相位/子载波稳定性分析（含 PNG） |
| [docs/CSI雷达离线对齐.md](docs/CSI雷达离线对齐.md) | CSI 与毫米波检测 2.56s 窗口离线对齐（235 窗口/234 有 CSI）与输出字段说明 |
| [docs/CSI双模特征分析.md](docs/CSI双模特征分析.md) | 192 子载波幅度/相位窗口特征向量、PCA 与毫米波字段相关性基线（NPZ/图） |
| [docs/CSI场景对比实验.md](docs/CSI场景对比实验.md) | 场景对比实验流程：一键录制/分析管线、对比报告（MD/CSV/JSON/图）与指标说明；基线归档 `out/csi_scenes/empty/` |
| [docs/CSI双模融合离线基线.md](docs/CSI双模融合离线基线.md) | 双模融合离线基线：1.28/2.56/5.12s 窗口、子载波选择、相位差分、radar/csi/fusion 岭回归对比（`scripts/csi_fusion_baseline.py`） |
| [docs/延迟标定.md](docs/延迟标定.md) | T10.2 每条链路延迟标定：探针 `tools/latency_probe.py` 实测 CSI/视觉/雷达/激光/里程计/IMU 固定延迟与采样/推理耗时；含 2026-12-22 检测雷达单线程优化排查 |
| [docs/WonderMK接线与对时.md](docs/WonderMK接线与对时.md) | WonderMK K230 4P 座引脚/实物孔位、反向脉冲对时接线、在线 `PulseMapper`、复现与踩坑 |
| [firmware/esp32s3-csi/README.md](firmware/esp32s3-csi/README.md) | ESP32-S3 CSI 采集固件构建、二进制帧协议、原厂 `csi_send` 备份与烧录说明 |
| [docs/白蚁数据集审计报告.md](docs/白蚁数据集审计报告.md) | 747 会话数据集的全量审计（采集质量 / 标签一致性 / 配对能量检验 / 问题清单） |
| [docs/数据集划分审计.md](docs/数据集划分审计.md) | split.json 会话级/防泄漏复核、窗口总数、分布偏移 |
| [docs/FAST-LIO2适配评估.md](docs/FAST-LIO2适配评估.md) | FAST-LIO2 源码收编说明 + 2D 雷达限制与三条适配路线（2D SLAM / K230 点云 / 3D 雷达升级） |
| [docs/无人车白蚁探测系统-技术栈与硬件架构.md](docs/无人车白蚁探测系统-技术栈与硬件架构.md) | 原始架构文档（路线图的依据） |
| [docs/原始需求笔记.txt](docs/原始需求笔记.txt) | 项目最初需求记录 |
| [tools/](tools/) | 数据集审计/配对检验脚本（audit_baiyi / npz_full_check / pair_energy2 等）；车载验证脚本（`radar_observe.py` / `bench_detector.py` / `analyze_static_bag.py` / `replay_check.py`，随 deploy 同步到 Jetson） |

## 开发与测试

纯逻辑（不依赖 ROS、不依赖硬件）在 PC 上直接跑：

```bash
PYTHONPATH=ros2_ws/src/termite_bringup python -m pytest ros2_ws/src/termite_bringup/test -q -W error --strict-markers --strict-config
```

Windows PowerShell：

```powershell
$env:PYTHONPATH = "ros2_ws\src\termite_bringup"
python -m pytest ros2_ws\src\termite_bringup\test -q -W error --strict-markers --strict-config
```

仓库 Python 代码已工程化：`pyproject.toml` 统一声明打包
（`tools/` → `termite_tools`、`scripts/` → `termite_scripts`）与
ruff/mypy/pytest 配置，可用 `python -m pip wheel . --no-deps` 验证打包。
固件逻辑主机测试是独立 CMake 工程：

```bash
cmake -S firmware/tests/host -B build/host
cmake --build build/host -j
ctest --test-dir build/host --output-on-failure   # 27 个用例
```

覆盖 `teleop_core`（死区/限速/死手键）、`radar_iq`（4 天线 magic、167 列 CSV、组帧）、
`rrc_protocol`（帧格式、CRC-8/MAXIM、电机/舵机命令、上报解析）、
`joy_input_core`（js_event 解析）、`fusion_core`（age/P95）、
`can_protocol`（CAN 2.0A 帧、ID 分配、心跳/命令/应答/毫米波/事件编解码）、
`can_node`（心跳、命令/应答、参数、离线监控）、
`time_align_core`（时间对齐计数、spread/两两差、P50/P95、窗口重置）、
`vision_core`（K230 CRC/行解析、检测框归一化、ticks offset、反向脉冲 `PulseMapper`）、
`depth_calibration`（薄板偏移、深度区间/置信度）、
`tf_layout`（静态 TF 根/传感器坐标系完整性与占位偏移校验）、
`ackermann_core`（转角/后轮差速、30° 限幅、R_min 0.3896m、倒车/原地旋转拦截）、
`cmd_vel_core`（manual/auto 仲裁、1s 保持、超时归零、限幅）、
`waypoint_core`（航点校验、循环计划、8/10 门槛）和
Nav2 配置校验（RPP/Smac/costmap 膨胀/BT 无 Spin/maps/巡检配置）。
当前 268 项（含 Python 3.6 语法兜底），纯逻辑模块总覆盖率（含分支）约 95.5%（CI 门槛 93%）；
CI 跑 Python 3.10/3.12 矩阵 + `ruff` + `mypy`（全包 23 个模块）+ 分支覆盖（3.9 本地 venv 也验证过）。

CAN 协议 PC 冒烟（需要 `python-can`，不需要 USB-CAN）：

```powershell
python scripts\can_virtual_smoke.py
python scripts\can_virtual_bus.py   # 3 节点压缩时间模拟
python scripts\can_dbc_check.py     # 需要 cantools
```

雷达单路回放（需要数据集，不需要 Jetson）：

```powershell
python scripts\radar_replay.py --session "E:\白蚁\白蚁数据集\...\<会话目录>"
python scripts\radar_preprocess_replay.py --session "<会话目录>" --compare-cache
python scripts\radar_infer_replay.py --session "<会话目录>" --limit-windows 5
python scripts\radar_eval_replay.py --device auto
python scripts\radar_full_pipeline_eval.py --workers 4
python scripts\analyze_test_errors.py --device auto
python scripts\eval_depth_calibration.py
python scripts\analyze_threshold_feasibility.py --device auto
```

固件静态分析（需要 cppcheck）：

```powershell
$env:CPPCHECK_PATH = "C:\tools\cppcheck\cppcheck.exe"   # 或加入 PATH
.\scripts\static_check.ps1          # 摘要
.\scripts\static_check.ps1 -Full    # 全部明细
```

固件逻辑的主机测试（CMake + ctest；自研模块是 C++，用 g++ 编译，不需要板子/车）：

```bash
cmake -S firmware/tests/host -B build/host
cmake --build build/host -j
ctest --test-dir build/host --output-on-failure
```

兼容入口：`python firmware/tests/host/run_host_test.py --analyze`（共 27 个 ctest 用例：
B1 报文解析 9 组 + fuzz、B2 仲裁 17 项、失联看门狗 8 项、协议入口边界 18 项 + fuzz、
Ackermann 右转方向回归、CAN 编解码 10 组 + fuzz、CAN 节点状态机 8 组、bxCAN 配置 5 组）。
覆盖按键/十字键/轴映射、方向、死区、死手键、1 秒交还、300ms 失联、USB 拔线立即停车、
500ms 看门狗、速度限幅、右转驱动轮方向与畸形帧越界防护。源码在 CMake configure 阶段从 `0003` 补丁提取，
厂商 `packet_handle.c` / `ackermann_chassis.c` 用 `fixtures/`。
CI 的 `firmware-host` 跑 `-DFIRMWARE_HOST_ANALYZE=ON`（gcc/g++ `-fanalyzer`），
`firmware-sanitize` 用 `-DFIRMWARE_HOST_SANITIZE=ON`（ASan/UBSan）再跑一遍。

固件构建/发布（Keil UV4，输出 hex/axf/map + manifest）：

```powershell
.\scripts\build_firmware.ps1              # 全量重编（推荐）
.\scripts\build_firmware.ps1 -Incremental # 增量构建
```

产物在 `firmware\build\<时间>_<git短哈希>\`，manifest 记录 Code/RO/RW/ZI、
SHA256、commit 和 patch 哈希。

烧录（先 dry-run 校验 manifest/SHA256，再检测 ST-Link）：

```powershell
.\scripts\flash_firmware.ps1 -DryRun
.\scripts\flash_firmware.ps1
```

## 硬件栈

- 主控：Jetson Nano B01（L4T R32.7.6 原厂系统 + `termite-ros:humble-l4t-r32.7.1` 容器，不刷机）
- 底盘：幻尔阿克曼套件（官方 ROS2 包 `ros_robot_controller` + `controller`）
- 激光：RPLIDAR A1 ｜ 视觉：K230（端侧检测载荷）
- 毫米波：TI IWR6843AOPEVM（60GHz AOP）＋ HB100 10.525GHz（厚木通道）＋ 压电声学（保底）
- 机械臂：STM32F407VET6 + LX 总线舵机（双总线范式，对齐协作者 avp_robot 选型）

## 约定

- **44 GB 原始数据集存于 `E:\白蚁\白蚁数据集`**，不进 git；仓库只放脚本、文档与小型分析产物。
- 所有工程改动**实时 git push**；任何人不需要也不会收到账号凭据。
