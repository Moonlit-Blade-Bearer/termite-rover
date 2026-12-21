# 静止全链路 bag 基线（2026-12-22 脉冲对时版；含 2026-12-15 旧基线）

> **当前推荐**：2026-12-22 脉冲对时版 `~/ros2_ws/bags/static_pulse_20261222/`（Jetson `termite_ros2` 内 `/root/ros2_ws/bags/static_pulse_20261222/`）。
> 目的：不动车、不扩展地图，把当前静止场景的 15 个 ROS 话题录成可回放基线；
> 本版含 K230 反向脉冲绝对时间戳、单线程优化后的检测雷达、CSI 与 fusion/time_align 状态话题。
> 归档：`out/static_bag_pulse_20261222/bag_summary.json`（全量统计）与 `metadata.yaml`；bag 本体 8.2 MiB 留在 Jetson。

## 1. 录制结果（2026-12-22 01:22:42–01:23:40）

| 项 | 值 |
| --- | --- |
| 时长 | **58.508 s**（`timeout -s INT 60`，metadata 正常落盘） |
| 消息总数 | **14,956** |
| 文件大小 | **8.2 MiB** |
| 解码错误 | **0**（15 个话题逐条反序列化成功） |
| 录制环境 | `termite_ros2`、`ROS_DOMAIN_ID=42`、只读订阅；看门狗 timer 运行中 |
| 录前体检 | `health.sh` PASS：`/scan` 6.67Hz、`/detections` 8.83Hz、`/termite/detection` 0.83Hz、K230 脉冲 active；电池 **12232 mV**（略低于 12.3V 建议值，录制正常） |

### 话题与消息数

| 话题 | 类型 | 条数 | 频率/说明 |
| --- | --- | ---: | --- |
| `/scan` | `sensor_msgs/msg/LaserScan` | 385 | 6.58Hz；录包接收−stamp P50 151.1 / P95 173.7ms（含扫描周期） |
| `/tf` | `tf2_msgs/msg/TFMessage` | 4,676 | ≈79.9Hz |
| `/tf_static` | `tf2_msgs/msg/TFMessage` | 68 | 静态 TF 周期重发 |
| `/odometry/filtered` | `nav_msgs/msg/Odometry` | 1,756 | 30.0Hz；age P50 19.8 / P95 28.1ms |
| `/odom_raw` | `nav_msgs/msg/Odometry` | 2,733 | 46.7Hz；age P50 1.31 / P95 2.22ms |
| `/ros_robot_controller/imu_raw` | `sensor_msgs/msg/Imu` | 1,146 | 19.6Hz；age P50 1.09 / P95 3.77ms |
| `/ros_robot_controller/battery` | `std_msgs/msg/UInt16` | 55 | 0.94Hz；12240 → 12244 mV |
| `/map` | `nav_msgs/msg/OccupancyGrid` | 31 | 68×79 @ 0.05m（slam_toolbox 原地小图） |
| `/termite/detection` | `termite_interfaces/msg/TermiteDetection` | 46 | 0.79Hz；`frame_id=radar`、valid 全 true、detected=false；infer P50 44.1 / P95 52.2ms，publish P50 50.4 / P95 59.5ms，接收−stamp P50 51.5 / P95 60.2ms |
| `/detections` | `vision_msgs/msg/Detection2DArray` | **519** | 8.87Hz；`frame_id=k230_camera`，接收−stamp P50 **51.6** / P95 **55.0ms**（min 48.9 / max 59.6），stamp 逆序 0，空场景 0 框 |
| `/wifi/csi` | `termite_interfaces/msg/WifiCsi` | 2,935 | **50.16Hz**；间隔 P50 20.0 / P95 23.1ms |
| `/wifi/csi/status` | `std_msgs/msg/String` | 11 | 5s 统计：connected、rate 50.4Hz、RSSI -47dBm、ch9、len 384；窗口 0 丢弃；累计 bad_crc=2/seq_dropped=3（开机以来，非本包新增） |
| `/fusion/state` | `std_msgs/msg/String` | 585 | 10.0Hz；585/585 条 scan/vision/radar/csi 全 `valid=true` |
| `/fusion/status` | `std_msgs/msg/String` | 5 | 5 个 10s 窗口 **四项全 pass** |
| `/time_align/status` | `std_msgs/msg/String` | 5 | 5 个窗口 **align_rate 全 1.0** |

### 关键验证

- **K230 绝对时间戳**：`/detections` 519 帧覆盖 58.47s、stamp 逆序 0，录包接收−`header.stamp` P50 51.59 / P95 54.95ms（与脉冲离线标定 50.06/51.44ms 一致）。
- **下游融合无重复修正**：`/fusion/state` 的 `age_ms.vision` P50 **108.6** / P95 **159.98** / max 172.8ms（10Hz 栅格等待 + ~52ms 固定延迟）；与 `state.stamp − 对应 detections.header.stamp` 逐条核对，**585 条中 574 条（98.1%）误差 ≤1ms**（P50 0.01 / P95 0.25ms），余下 11 条为 10Hz 栅格边界跨话题记录顺序造成的单帧（≈113ms）偏差，不是二次换算。
- **融合验收**：`/fusion/status` 5 窗口四项全 pass；vision age P95 156.9–160.6ms（上限 300）、radar age P95 **1242.0–1279.8ms**（上限 3000）；末窗 P50：scan 79.2 / vision 111.0 / radar 658.6 / csi 18.7ms。
- **检测雷达**：infer P50 44.1 / P95 52.2ms，接收−stamp P50 51.5 / P95 60.2ms（单线程优化后，见 `延迟标定.md` 第 7 节）。
- **回放冒烟**：`ROS_DOMAIN_ID=43` 下 `ros2 bag play ... --clock --disable-keyboard-controls -r 2` 播放 8s，监听端收到 `/clock` 183、`/detections` 80、`/scan` 60、`/wifi/csi` 452、`/fusion/status` 1 条，播放日志无 WARN/ERROR。`/clock` 是 BEST_EFFORT QoS，订阅端需用 `ReliabilityPolicy.BEST_EFFORT`（默认 reliable 会提示 QoS 不兼容）。

## 2. 回放方式

建议用**独立 domain 43**，避免和实时栈（domain 42）抢话题。bag 含自定义 `termite_interfaces` 和新增 CSI/fusion 话题，在 `termite_ros2` 容器内回放：

```bash
docker exec -it termite_ros2 bash -lc '
  source /opt/ros/humble/install/setup.bash
  source /root/ros2_ws/install/setup.bash
  export ROS_DOMAIN_ID=43
  ros2 bag play /root/ros2_ws/bags/static_pulse_20261222 --clock --disable-keyboard-controls
'
```

注意 `ros2 bag play` 要把 `--clock` 放在 bag 路径**后面**，否则会把路径当成 clock 参数值。

只回放 Nav2 相关话题时加 `--topics`（跳过 CSI/fusion 和自定义检测话题）：

```text
/scan /tf /tf_static /odometry/filtered /odom_raw /map /ros_robot_controller/imu_raw
```

需要模拟时间时给 Nav2 节点加 `use_sim_time:=true`（bag 会发布 `/clock`）。

## 3. 限制

- 静止 bag 里里程计几乎不动，只能做接口/回放/融合基线，不能验证定位漂移、转弯/打滑、动态避障；
- 复跑校验：`tools/analyze_static_bag.py --bag /root/ros2_ws/bags/static_pulse_20261222 --out .../summary.json` 可重算本页统计（已入库并随 `deploy.ps1` 同步到 `~/ros2_ws/tools/`）；回放冒烟订阅端用 `tools/replay_check.py --duration 6`（与 `ros2 bag play ... --clock` 同时跑，domain 43）；
- `/map` 是 68×79 的原地小图，不是完整绕场地图；
- 电池 12.232V 略低于建图建议的 12.3V；下次现场建图前先补电；
- 以后实车绕场建图后再补一条运动 bag 做闭环回归。

---

## 历史：2026-12-15 旧静止基线（旧 `OffsetEstimator`，9 话题）

> 位置：Jetson `~/ros2_ws/bags/static_full_20261215/`（`static_full_20261215_0.db3`，约 6.2 MB）。
> 旧版 `/detections` 时间戳来自 `OffsetEstimator` 相对最小偏移；2026-12-22 起以新 bag 为准，本段仅留作历史对照。

| 项 | 值 |
| --- | --- |
| 时长 | 58.40 s |
| 消息总数 | 11,281 |
| 回放冒烟 | `ROS_DOMAIN_ID=43` `ros2 bag play ... --clock` 4 秒无报错 |

| 话题 | 条数 | 说明 |
| --- | ---: | --- |
| `/scan` | 363 | ≈6.2Hz |
| `/tf` | 4,655 | ≈79.7Hz |
| `/tf_static` | 69 | 静态 TF |
| `/odometry/filtered` | 1,737 | ≈29.7Hz |
| `/odom_raw` | 2,714 | ≈46.5Hz |
| `/ros_robot_controller/imu_raw` | 1,145 | ≈19.6Hz |
| `/map` | 30 | slam_toolbox 周期发布 |
| `/termite/detection` | 46 | ≈0.79Hz |
| `/detections` | 522 | ≈8.94Hz（旧时间戳，视野内 0 人） |

- 当时录制前电池 12165 mV；K230 首次录制无帧，重插并重启容器后补录。
- 旧版在 domain 43 以 `-r 2` 回放 9 个话题接收数与 metadata 逐项一致（scan=363、tf=4655、tf_static=69、odom=1737、odom_raw=2714、imu=1145、map=30、detections=522、termite=46）。
