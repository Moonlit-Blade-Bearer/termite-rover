# 毫米波 + Wi-Fi CSI 双模离线融合基线（2026-12-21）

> 用现有 12-18 5 分钟静止空场景 bag（`map_20261218_014853`，235 个雷达窗口/234 个有 CSI）
> 搭好窗口长度、子载波选择、相位处理与特征级融合的离线基线流程；**静止数据上没有动态场景，
> 所有 R² 偏低/为负属预期，结果只用于验证管线与特征对比方法，不能证明融合检测能力**。

## 1. 数据与特征

- 输入：`csi_radar_features.npz`（每个 `/termite/detection` 消息一个窗口，含 192 子载波幅度/时间 std/相位 cos·sin 与雷达字段）
- 三个窗口长度：1.28s / 2.56s / 5.12s（由容器工具 `csi_radar_features --window` 从同一 bag 提取；均 234 有效窗口）
- 目标字段：`radar_confidence`、`radar_depth_mm`（仅作流程/基线验证）
- 模型：特征标准化 + 岭回归（alpha=10.0，闭式解），按时间前 70% 训练（164 窗）/ 后 30% 测试（70 窗）
- 对比模型：`mean_baseline`（训练均值）、`radar_only`（用其它雷达字段预测目标，不含目标自身）、`csi_only`、`fusion`（CSI + 其它雷达字段）
- 特征集：
  - `amp_all`（192 子载波平均幅度）
  - `amp_active`（train 平均幅度 >0.5 的 166 个活跃子载波）
  - `amp_stable32`（train 时间 CV 最小的 32 个子载波）
  - `amp_pca8`（train 拟合幅度 PCA 前 8 主成分）
  - `time_std`（192 子载波时间 std）
  - `phase_raw`（原始相位圆周均值 cos/sin，384 维）
  - `phase_diff`（相邻子载波相位差 cos/sin，382 维）
  - `scalar`（RSSI/帧幅度 std/活跃子载波/相位 resultant 等 8 个标量）
  - `combined`（幅度 PCA8 + 时间 std PCA8 + 差分相位 PCA8 + 标量 = 32 维）

> 说明：26 个未激活子载波在窗口幅度向量里恒为 0，标准化后无贡献，所以 `amp_all` 与 `amp_active`
> 的岭回归指标相同；活跃子载波数仍是有用的可解释指标。

## 2. 窗口长度敏感性

| 窗口 (s) | 有效窗口 | 幅度 PCA PC1 | 前 5 累计 | confidence 最佳 (R² / MAE) | depth 最佳 (R² / MAE) |
| ---: | ---: | ---: | ---: | --- | --- |
| 1.28 | 234 | 75.62% | 97.34% | fusion/amp_all -0.023 / 0.0853 | fusion/amp_all 0.006 / 1.930 |
| 2.56 | 234 | 78.49% | 98.07% | fusion/amp_all -0.067 / 0.0859 | fusion/amp_all 0.056 / 1.880 |
| 5.12 | 234 | 80.90% | 98.64% | csi_only/time_std 0.108 / 0.0813 | fusion/amp_pca8 -0.004 / 1.941 |

- 窗口越长，PCA 第一主成分解释方差越高（75.6% → 80.9%），但目标预测 R² 仍很低（≤0.11），
  没有稳定变好的窗口长度；5.12s 的 `time_std → confidence` R²=0.108 也可能是时间漂移/偶然相关。

## 3. 2.56s 窗口特征集对比（fusion，测试集）

| 特征集 | confidence R² / MAE | depth R² / MAE |
| --- | ---: | ---: |
| `radar_only` | -0.177 / 0.0921 | -0.244 / 2.196 |
| `amp_all` / `amp_active` | -0.067 / 0.0859 | 0.056 / 1.880 |
| `amp_stable32` | -0.081 / 0.0874 | -0.286 / 2.199 |
| `amp_pca8` | -0.105 / 0.0882 | -0.034 / 1.974 |
| `time_std` | -0.336 / 0.0989 | -0.768 / 2.712 |
| `phase_raw` | -0.250 / 0.0950 | -0.490 / 2.398 |
| `phase_diff` | -0.618 / 0.1121 | -1.376 / 3.230 |
| `scalar` | -0.167 / 0.0897 | -0.198 / 2.101 |
| `combined` | -0.140 / 0.0866 | -0.174 / 2.104 |

- 静止基线下 `fusion/amp_all` 的 depth R²≈0.056、MAE 1.88mm，仅略好于 `mean_baseline`；
  `radar_only`、`phase_diff` 明显更差（特征多、噪声大，岭回归泛化差）。
- 差分相位没有优于原始相位（在静止数据上相位本来就是噪声/未校准）；需要更多帧原始 CSI 复数与校准方法再评估。

## 4. 顶部相关性（2.56s，|r| 前 3）

- `radar_confidence`：`amp[6]` -0.272、`amp[138]` -0.270
- `radar_depth_mm`：`time_std[37]` +0.285、`amp_pc8` +0.284、`time_std[44]` +0.264
- `time_s`：`amp[14]` +0.456、`amp[16]` +0.453（明显慢漂移）

注意：`time_std[37]` 与时间也有强负相关（5.12s 窗口 r≈-0.50），因此 depth 的弱相关可能来自时间漂移混杂。

## 5. 复现命令与输出

```powershell
# 1) 重新提取 1.28s / 5.12s 窗口特征（Jetson 容器内；已有输出在 out/csi_fusion_baseline_20261221/windows/）
docker exec termite_ros2 bash -lc 'source /opt/ros/humble/install/setup.bash && source /root/ros2_ws/install/setup.bash && \
  ros2 run termite_bringup csi_radar_features /root/ros2_ws/bags/map_20261218_014853 \
  --out-dir /root/ros2_ws/csi_radar_features_w128 --window 1.28'

# 2) PC 融合基线分析
python scripts\csi_fusion_baseline.py `
  --case 1.28=out\csi_fusion_baseline_20261221\windows\window_1.28.npz `
  --case 2.56=out\csi_feature_analysis_20261218\csi_radar_features.npz `
  --case 5.12=out\csi_fusion_baseline_20261221\windows\window_5.12.npz `
  --out-dir out\csi_fusion_baseline_20261221
```

输出（`out/csi_fusion_baseline_20261221/`）：

- `fusion_report.md`、`fusion_metrics.csv`、`fusion_summary.json`
- `fusion_overview.png`（PCA/窗口长度、各特征集 R² 对比）
- `windows/window_1.28.npz`、`windows/window_5.12.npz` 及 `features_summary.json`

## 6. 下一步

1. 录 `hand_move` / `wood_block` / `metal_block` 场景（`scripts/csi_scene_pipeline.py`）后，用同一脚本把场景数据加入对比；
2. 有场景标签/动态数据后，再考虑真正的特征级融合模型（MLP/注意力/多模态融合）与置信度校准；
3. 若要做相位级融合，需要保留每帧原始 CSI 复数（或共参考时钟/硬件相位校准）再做差分/去漂移。
