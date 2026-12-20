# CSI 场景对比实验（录制 / 自动分析 / 对比报告）

> 目的：在静止空场景基线之外，采集几组**遮挡/移动**场景（手靠近、木板/纸板、金属板等），
> 对比 CSI 的 RSSI、幅度、子载波稳定性、PCA 主成分等随场景的变化，为毫米波 + CSI 双模融合筛选特征。
> 只需要在板子旁摆东西，不用动车。

## 1. 场景命名建议

| label | 场景 | 说明 |
| --- | --- | --- |
| `empty` | 空场景 / 静止基线 | 已有 5 分钟基线归档在 `out/csi_scenes/empty/` |
| `hand_move` | 手靠近 / 在板子周围移动 | 人手在板与 LM90 之间缓慢移动 |
| `wood_block` | 木板或纸板遮挡 | 板子与 LM90 之间放木板/纸板 |
| `metal_block` | 金属板遮挡 | 板子与 LM90 之间放金属板 |

每组建议 **60–120 秒**，保持板子、LM90、Jetson 位置不动，只改变遮挡/移动条件。
`label` 只能包含字母、数字、下划线、横线。

## 2. 一键录制 + 分析 + 更新对比

在 PC 仓库根目录执行（需要 SSH 能连 `chl@chl-desktop.local`，PC 有 numpy/matplotlib）：

```powershell
# 摆好场景后运行；自动录 bag -> 容器内导出/对齐/特征 -> 拉回 PC -> PC 分析 -> 更新对比
python scripts\csi_scene_pipeline.py --label empty --duration 90 --note "空场景"
python scripts\csi_scene_pipeline.py --label hand_move --duration 90 --note "手在板周围移动"
python scripts\csi_scene_pipeline.py --label wood_block --duration 90 --note "木板遮挡"
python scripts\csi_scene_pipeline.py --label metal_block --duration 90 --note "金属板遮挡"
```

说明：

- 录制在 Jetson 上由 `scripts/csi_scene_record.sh` 完成（只录 `/wifi/csi`、`/wifi/csi/status`、
  `/termite/detection` 三个话题，bag 存在 Jetson `~/ros2_ws/bags/csi_scene_<label>_<stamp>/`）。
- `csi_export` 用 `ros2 bag play` 回放，1× 倍速下耗时 ≈ 录制时长；可用 `--export-rate 2.0` 加速
  （12-18 基线实测 2× 回放 15049 行 0 丢；1× 最稳）。
- 结果落到 `out/csi_scenes/<label>/`：
  - `meta.json`
  - `csi_analysis/`（`summary.json` + `overview.png` + `subcarrier_amp_heatmap.png` + `subcarrier_profile.png`）
  - `csi_feature_analysis/`（`feature_summary.json` + `feature_scatter.png` + `feature_timeseries.png`）
  - `csi_radar_align/`（`summary.json` + `aligned_windows.csv`）
  - `csi_radar_features/`（`csi_radar_features.npz`、`csi_radar_features.csv`、`features_summary.json`）
- 默认分析完删除 `csi_export.csv`（原始 bag 仍在 Jetson，可加 `--keep-csv` 保留）。
- 同名场景已存在时需加 `--force`（旧目录会自动改名为 `.label.bak_<stamp>`）。
- 不想录制、只处理已有 bag：

```powershell
python scripts\csi_scene_pipeline.py --label empty --bag map_20261218_014853 --export-rate 2.0
```

## 3. 单独重跑对比

所有场景录完后（或新增场景后）可单独重跑汇总：

```powershell
python scripts\csi_scene_compare.py --root out\csi_scenes --out-dir out\csi_scene_compare
# 显式指定场景 / 基线
python scripts\csi_scene_compare.py --scene empty=out\csi_scenes\empty `
  --scene metal_block=out\csi_scenes\metal_block --baseline empty `
  --out-dir out\csi_scene_compare
```

输出（默认 `out/csi_scene_compare/`）：

- `comparison.md`：场景概览、关键指标对比、相对基线变化（论文/报告可直接引用）
- `comparison.csv`：一行一个场景，全部指标列
- `comparison.json`：完整结构化结果（含各场景 meta/metrics/PCA 方差比例）
- `scene_compare_bars.png`：RSSI 均值、帧平均幅度 std、子载波时间 std、活跃子载波、PC1、相位 resultant
- `scene_compare_pca.png`：各场景幅度 PCA 前 5 主成分解释方差
- `scene_window_boxplots.png`：逐窗口（2.56s）RSSI / frame_amp_std / 子载波时间 std / 相位 resultant 分布（需要 NPZ）

## 4. 关键指标说明

| 指标 | 来源 | 含义 |
| --- | --- | --- |
| `rssi_mean` / `rssi_std` | `csi_analysis/summary.json` | 全段 RSSI 均值/标准差（dBm） |
| `amp_frame_std` | 同上 | 每帧平均幅度的波动（遮挡/移动通常会变大） |
| `active_subcarriers` | 同上 | 平均幅度 > 0.5 的子载波数（192 中；遮挡可能减少） |
| `feat_csi_subcarrier_time_std_mean` | `feature_summary.json` | 各子载波时间 std 的均值 |
| `feat_csi_phase_resultant_mean` | 同上 | 原始相位圆周一致性（未校准，仅参考） |
| `pca_pc1` / `pca_pc2` / `pca_cum5` | 同上 | 子载波幅度 z-score PCA 解释方差比例 |
| `win_*_p50` / `p95` | `csi_radar_features.npz` | 逐 2.56s 窗口特征的中位数/分位数 |
| `radar_confidence_mean` / `radar_depth_mm_mean` | `csi_radar_align/summary.json` | 毫米波检测节点窗口均值（仅参考，场景实验中雷达可能无变化） |

## 5. 已归档基线（2026-12-18 5 分钟静止空场景）

`out/csi_scenes/empty/` 已由 12-18 的 `map_20261218_014853` bag 经管线生成：

- 300.04 s / 15,049 帧 / 50.15 Hz；RSSI -43.47±1.45 dBm；帧平均幅度 std 1.428；
  活跃子载波 166；子载波时间 std 均值 2.157；相位 resultant 0.205
- 幅度 PCA：PC1 78.49% / PC2 13.71% / 前 5 累计 98.07%
- 有效雷达窗口 234；雷达 confidence 0.881 / depth 29.25 mm
- 逐窗口 RSSI 中位数 -43.73 dBm；逐窗口 frame_amp_std 中位数 1.272
- 对比输出（单场景基线）：`out/csi_scene_compare/`

后续录了 `hand_move` / `wood_block` / `metal_block` 后，直接跑第 3 节命令即可自动生成多场景对比表和图。
