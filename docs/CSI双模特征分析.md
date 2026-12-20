# CSI 窗口特征向量与毫米波字段相关性分析（2026-12-18）

## 1. 从 bag 提取特征向量

新增容器工具 `csi_radar_features`（`rosbag2_py` 直接读 bag，不播放）：

```bash
docker exec termite_ros2 bash -lc \
  'source /opt/ros/humble/install/setup.bash && source /root/ros2_ws/install/setup.bash && \
   ros2 run termite_bringup csi_radar_features /root/ros2_ws/bags/map_20261218_014853 \
     --out-dir /root/ros2_ws/csi_radar_features --window 2.56'
```

对每个 `/termite/detection` 消息（stamp = 2.56 s 窗口最后一帧时刻），取 `[stamp-2.56s, stamp]`
的 CSI 帧聚合，输出：

- `csi_radar_features.npz`：
  - `valid_mask`（235 个窗口中 234 个有 CSI）
  - `csi_amp_vec (235×192)`：每窗口 192 个子载波的平均幅度
  - `csi_amp_time_std_vec (235×192)`：每子载波时间 std
  - `csi_phase_cos_vec / csi_phase_sin_vec (235×192)`：相位圆周均值的 cos/sin（避免 ±π 跳变）
  - 雷达字段：`radar_stamp_ns`、`radar_confidence`、`radar_depth_mm`、`radar_infer_ms`、`radar_detected` 等
  - CSI 标量：`csi_rssi_mean/std/min/max`、`csi_amp_mean`、`csi_frame_amp_std`、
    `csi_subcarrier_time_std_mean`、`csi_active_subcarriers`、`csi_last_gap_ms`、
    `csi_span_ms`、`csi_phase_resultant_mean`
- `csi_radar_features.csv`：同一批标量字段，便于肉眼/Excel 查看；
- `features_summary.json`：形状和缺失窗口统计。

## 2. 离线分析脚本

`scripts/csi_feature_analyze.py`（PC，numpy + matplotlib）：

- 对 `csi_amp_vec` 的每个子载波做 z-score 后 SVD 降维（幅度 PCA，前 5 个主成分）；
- 计算标量特征 / PCA 分数与 `radar_confidence`、`radar_depth_mm`、`radar_infer_ms`、
  窗口序号/时间的 Pearson 相关系数；
- 输出 `feature_summary.json`、`feature_scatter.png`、`feature_timeseries.png`。

运行命令：

```bash
python scripts/csi_feature_analyze.py \
  out/csi_feature_analysis_20261218/csi_radar_features.npz \
  --out-dir out/csi_feature_analysis_20261218
```

## 3. 5 分钟静止基线结果

有效窗口 234 / 235（首窗无 CSI），子载波 192。

### 幅度 PCA

| 主成分 | 解释方差比例 |
| --- | --- |
| PC1 | 78.49% |
| PC2 | 13.71% |
| PC3 | 3.27% |
| PC4 | 1.41% |
| PC5 | 1.20% |
| 前 5 累计 | **98.07%** |

### 标量均值

| 特征 | 均值 |
| --- | --- |
| `csi_rssi_mean` | -43.47 dBm |
| `csi_amp_mean` | 32.825 |
| `csi_frame_amp_std` | 1.332 |
| `csi_subcarrier_time_std_mean` | 2.157 |
| `csi_active_subcarriers` | 166（静止基线全窗口恒定，相关系数无定义） |
| `csi_phase_resultant_mean` | 0.205（原始相位圆周一致性低） |
| `csi_last_gap_ms` | 10.48 ms |

### 相关性（Pearson r，仅探索）

| 目标 | 相关性最高的前几个特征 |
| --- | --- |
| `radar_confidence` | `amp_pc1` +0.206、`csi_rssi_mean` -0.171、`amp_pc2` -0.144、`csi_rssi_std` -0.133 |
| `radar_depth_mm` | `csi_frame_amp_std` +0.239、`csi_rssi_mean` -0.218、`csi_subcarrier_time_std_mean` +0.203、`csi_amp_mean` -0.186 |
| `radar_infer_ms` | `csi_rssi_mean` +0.237、`csi_frame_amp_std` -0.153、`csi_subcarrier_time_std_mean` -0.147 |
| 时间/窗口序号 | `amp_pc1` -0.426（慢漂移）、`csi_frame_amp_std` -0.274、`csi_subcarrier_time_std_mean` -0.209 |

解读注意：

1. 这是**静止空场景**基线，所有相关系数绝对值都较小（≤0.43），且 PC1 与时间有明显慢漂移；
   这些相关性只能说明“有弱趋势”，**不能证明 CSI 能预测毫米波字段**。
2. `csi_active_subcarriers=166` 恒定是静止场景的正常现象；只有加入遮挡/移动场景后，该特征才可能有变化。
3. 原始相位一致性只有 0.205，符合此前 CSI 分析中绝对相位不稳定的结论；后续应使用幅度/PCA 或做相位校准/差分。
4. 下一步需做遮挡/移动场景对比，看哪些特征真正随场景变化，再决定进入双模融合的特征。

## 4. 输出文件

`out/csi_feature_analysis_20261218/`：

- `csi_radar_features.csv`（50 KB）
- `csi_radar_features.npz`（577 KB，含 192 维幅度/相位向量）
- `features_summary.json`
- `feature_summary.json`（PCA/相关性总览）
- `feature_scatter.png`（CSI 特征 vs 雷达置信度，颜色=雷达深度）
- `feature_timeseries.png`（雷达置信度/深度、CSI RSSI/幅度、PC1/PC2 时间序列）

![feature scatter](../out/csi_feature_analysis_20261218/feature_scatter.png)

![feature timeseries](../out/csi_feature_analysis_20261218/feature_timeseries.png)

> 后续窗口长度/子载波选择/相位差分与特征级融合离线基线见 `docs/CSI双模融合离线基线.md`（`scripts/csi_fusion_baseline.py`）。
