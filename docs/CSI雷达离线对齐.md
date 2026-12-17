# WiFi CSI 与毫米波检测窗口离线对齐（2026-12-18）

## 1. 数据与窗口定义

- 数据源：Jetson `~/ros2_ws/bags/map_20261218_014853`（5 分钟，41 MB）
  - `/wifi/csi`：15,049 条，约 50 Hz
  - `/termite/detection`：235 条（毫米波检测，约 1.28 s 一条；stamp = 窗口最后一帧采集时刻 `window_end_ns`）
- 对齐方式：对每条毫米波检测消息，取它 `header.stamp` 之前 **2.56 s**（`[stamp - 2.56s, stamp]`，闭区间）的 CSI 帧聚合；
  与毫米波 256 帧滑窗（100 Hz × 2.56 s）保持一致的时间语义。
- 读取方式：`csi_radar_align` 用 `rosbag2_py.SequentialReader` 直接读 bag，不播放、不依赖 `ROS_DOMAIN_ID`，不会丢消息。

## 2. 运行命令

容器内（无需重启其它节点）：

```bash
docker exec termite_ros2 bash -lc \
  'source /opt/ros/humble/install/setup.bash && source /root/ros2_ws/install/setup.bash && \
   ros2 run termite_bringup csi_radar_align /root/ros2_ws/bags/map_20261218_014853 \
     --out-dir /root/ros2_ws/csi_radar_align --window 2.56'
```

输出：

- `aligned_windows.csv`：每个雷达检测消息一行，附该窗口 CSI 统计；
- `summary.json`：总览（窗口数、每窗口 CSI 帧数、时间范围、统计量）。

仓库留档：`out/csi_radar_align_20261218/`（`aligned_windows.csv`、`summary.json`、`aligned_overview.png`）。

## 3. 本次 5 分钟 bag 对齐结果

| 指标 | 结果 |
| --- | --- |
| 毫米波检测消息 | 235 |
| CSI 帧数 | 15,049（192 子载波/帧） |
| 有 CSI 的雷达窗口 | **234 / 235**（仅第 1 个窗口无 CSI：其 stamp 比首帧 CSI 早 0.485 s） |
| 每窗口 CSI 帧数 | 均值 127.33，std 10.72，min 0（首窗），max 133 |
| 窗口内 CSI 时间跨度 | 均值 2527.9 ms，max 2559.0 ms |
| 窗口最后一帧 CSI 距雷达 stamp | 均值 10.48 ms，std 5.86 ms，min 0.15 ms，max 30.54 ms |
| 窗口 CSI RSSI 均值 | -43.47 ± 1.03 dBm（-45.48..-40.22） |
| 窗口 CSI 平均幅度 | 32.83 ± 0.23（31.95..33.35） |
| 毫米波置信度 | 0.881 ± 0.100（0.393..0.994） |
| 毫米波深度 | 29.25 ± 3.08 mm（17.57..36.29） |
| `radar_detected=true` | 234 / 235 |

说明：这是一段静止基线数据（手边没有移动遮挡物、车未动），CSI 的 RSSI/幅度和毫米波置信度/深度都较平稳；
本轮目的是验证窗口格式、时间对齐与数据落盘，不评价检测性能。

`aligned_windows.csv` 列：

- 雷达：`radar_index, radar_stamp_ns, radar_stamp_s, radar_valid, radar_detected, radar_confidence,
  radar_depth_mm, radar_infer_ms, radar_source, radar_publish_latency_ms, radar_depth_low_mm,
  radar_depth_high_mm, radar_depth_confidence`
- CSI：`csi_frames, csi_rssi_mean/std/min/max, csi_amp_mean, csi_frame_amp_mean,
  csi_frame_amp_std, csi_subcarrier_time_std_mean, csi_active_subcarriers, csi_last_gap_ms, csi_span_ms`

其中 `csi_subcarrier_time_std_mean` 为 192 个子载波各自时间标准差的平均；`csi_active_subcarriers`
为窗口内子载波平均幅度 > 1.0 的个数；`csi_last_gap_ms` 为雷达 stamp 到窗口内最后一帧 CSI 的间隔。

## 4. 生成图

![aligned overview](../out/csi_radar_align_20261218/aligned_overview.png)

## 5. 后续

- 这版是“雷达窗口 → CSI 窗口统计”的离线对齐骨架，可继续加入：
  - 每个子载波的幅度/相位向量（而不是只看均值）；
  - 多窗口滑窗特征、与雷达深度/置信度的相关性分析；
  - 场景对比（遮挡/移动）后再决定哪些 CSI 特征进入双模融合。
- 单元测试：`test_csi_radar_align_core.py` 覆盖窗口闭区间、空窗口、统计、debug_json 解析。
