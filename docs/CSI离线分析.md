# CSI 5 分钟真机录包与离线特征分析（2026-12-18）

## 1. 录包与导出

- 录包：`bash ~/termite-rover/scripts/mapping_session.sh --duration 300 --no-save-map`
  - 时间：2026-12-18 01:48:53 起 300 s
  - bag：Jetson `~/ros2_ws/bags/map_20261218_014853/`（41 MB）
  - 11 话题全部录制；其中 `/wifi/csi` **15,049 条**、`/wifi/csi/status` 60 条
  - 预检：`wifi_csi_hz=50.36`、`radar_hz=0.8`、`vision_hz=8.99`、`scan_hz=6.59`，电池 12321 mV
- 导出（容器内隔离 `ROS_DOMAIN_ID=43`，2× 回放）：
  ```bash
  docker exec -e ROS_DOMAIN_ID=43 termite_ros2 bash -lc \
    'source /opt/ros/humble/install/setup.bash && source /root/ros2_ws/install/setup.bash && \
     ros2 run termite_bringup csi_export /root/ros2_ws/bags/map_20261218_014853 \
       --out /root/ros2_ws/csi_long_export.csv --rate 2.0'
  ```
  - 导出 **15,049 行**，与 bag 内条数完全一致（2× 回放 0 丢消息），CSV 14 MB；
  - `csi_export` 写 `stamp_ns`（原始 header 采集时刻）和 `recv_ns`（回放宿主时刻）；离线分析用 `stamp_ns` 计算时长/速率，避免被回放倍速误导。

## 2. 离线分析结果

脚本：`python scripts/csi_analyze.py csi_long_export.csv --out-dir out/csi_analysis_20261218`
原始汇总：`out/csi_analysis_20261218/summary.json`

| 指标 | 结果 |
| --- | --- |
| 帧数 / 时长 / 速率 | 15,049 帧 / 300.04 s / **50.15 Hz** |
| 序号缺口 / 估算丢帧 | 0 / 0 |
| CSI 长度 / 子载波数 | 384 B / **192** 个 I/Q 子载波对 |
| RSSI | 均值 **-43.47 dBm**，std 1.45，范围 -48..-39 dBm |
| 每帧平均幅度 | 32.83 ± 1.43（所有子载波平均） |
| 活跃子载波（mean amp > 1.0） | **166 / 192**（索引 6..190；26 个近零/空子载波） |
| 幅度最稳子载波（CV 最低） | #188、#190、#187、#68、#66、#189、#185、#70、#181、#67（CV ≈ 5.4%–6.3%） |
| 原始绝对相位圆周 std | 约 169°–199°（相位未校准，绝对值不可靠） |

结论：

1. 5 分钟真机 CSI 链路非常稳定：**50.15 Hz、0 序号缺口**、RSSI 波动约 ±1.5 dB；
2. 192 个子载波中 166 个有明显能量，26 个近零（首尾和部分空子载波）；
3. 幅度（尤其是 CV 5%–6% 的子载波）比原始绝对相位稳定得多；后续做特征时应优先用幅度或做相位校准/差分，不要直接拿未校准的绝对相位。
4. 2× 回放导出与 bag 条数一致，说明 `csi_export` 的队列足够（验证了回放导出脚本可靠性）。

## 3. 生成图

- `out/csi_analysis_20261218/overview.png`：RSSI、每帧平均幅度、帧间隔（ms）随时间
- `out/csi_analysis_20261218/subcarrier_amp_heatmap.png`：192 子载波 × 时间 的幅度热力图
- `out/csi_analysis_20261218/subcarrier_profile.png`：子载波平均幅度 / CV 曲线

![overview](../out/csi_analysis_20261218/overview.png)

![subcarrier profile](../out/csi_analysis_20261218/subcarrier_profile.png)

![subcarrier heatmap](../out/csi_analysis_20261218/subcarrier_amp_heatmap.png)

## 4. 复现命令

```bash
# 1) 录 5 分钟 bag（Jetson 宿主机）
bash ~/termite-rover/scripts/mapping_session.sh --duration 300 --no-save-map

# 2) 回放 bag 导出 CSV（容器内）
docker exec -e ROS_DOMAIN_ID=43 termite_ros2 bash -lc \
  'source /opt/ros/humble/install/setup.bash && source /root/ros2_ws/install/setup.bash && \
   ros2 run termite_bringup csi_export /root/ros2_ws/bags/map_<stamp> \
     --out /root/ros2_ws/csi_export.csv --rate 2.0'

# 3) 复制到 PC 分析（需要 numpy + matplotlib）
scp chl@chl-desktop.local:/home/chl/ros2_ws/csi_export.csv .
python scripts/csi_analyze.py csi_export.csv --out-dir out/csi_analysis_20261218
```

## 5. 后续

- 用同样脚本对“遮挡/手持移动/不同板子位置”等场景重复录包对比；
- 与毫米波检测窗口做时间对齐后再做双模特征实验；
- ESP32-S3 为 2.4 GHz 单频；5 GHz 双频需等可用的 ESP32-C5 板。
