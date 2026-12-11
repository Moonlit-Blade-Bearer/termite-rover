#!/usr/bin/env python3
"""评估深度后处理：薄板偏移 + 保守区间覆盖率。

读取 `out/test_predictions_multitask.csv`（由 `analyze_test_errors.py` 生成），
对同一批逐窗预测比较 raw / corrected，并统计各区间的覆盖率。

用法：
    python scripts/eval_depth_calibration.py
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ros2_ws" / "src" / "termite_bringup"))
sys.path.insert(0, str(ROOT / "scripts"))
from radar_eval_replay import depth_metrics  # noqa: E402
from termite_bringup.depth_calibration import correct_depth, depth_band  # noqa: E402


def band_stats(raw: np.ndarray, true: np.ndarray) -> list[dict]:
    bands = [
        ("raw<12", raw < 12.0),
        ("12<=raw<35", (raw >= 12.0) & (raw < 35.0)),
        ("raw>=35", raw >= 35.0),
    ]
    rows = []
    for name, mask in bands:
        if not mask.any():
            continue
        covered = 0
        for r, t in zip(raw[mask], true[mask]):
            low, high, _ = depth_band(float(r))
            covered += int(low <= t <= high)
        rows.append({
            "band": name,
            "n": int(mask.sum()),
            "coverage": round(covered / int(mask.sum()), 4),
        })
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", type=Path, default=ROOT / "out" / "test_predictions_multitask.csv")
    ap.add_argument("--json", type=Path, default=ROOT / "out" / "depth_calibration_metrics.json")
    args = ap.parse_args()

    if not args.csv.is_file():
        print(f"预测文件不存在：{args.csv}")
        print("先跑：python scripts/analyze_test_errors.py --device auto")
        return 1

    df = pd.read_csv(args.csv, encoding="utf-8-sig")
    raw = df["pred_depth_mm"].to_numpy(np.float64)
    true = df["thickness_mm"].to_numpy(np.float64)
    corrected = np.asarray([correct_depth(float(x)) for x in raw], dtype=np.float64)

    raw_metrics = depth_metrics(raw, true)
    corr_metrics = depth_metrics(corrected, true)

    by_thickness = []
    for thickness, g in df.groupby("thickness_mm"):
        i = g.index.to_numpy()
        r = depth_metrics(raw[i], true[i])
        c = depth_metrics(corrected[i], true[i])
        by_thickness.append({
            "thickness_mm": float(thickness),
            "n": int(len(g)),
            "raw_MAE": r["MAE"],
            "corrected_MAE": c["MAE"],
            "raw_bias": r["bias"],
            "corrected_bias": c["bias"],
        })
    by_thickness.sort(key=lambda r: r["thickness_mm"])

    payload = {
        "n": int(len(df)),
        "raw": raw_metrics,
        "corrected": corr_metrics,
        "delta_MAE": round(corr_metrics["MAE"] - raw_metrics["MAE"], 3),
        "by_thickness": by_thickness,
        "bands": band_stats(raw, true),
    }
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"n={payload['n']}")
    print(f"raw       MAE={raw_metrics['MAE']:.3f} bias={raw_metrics['bias']:.3f}")
    print(f"corrected MAE={corr_metrics['MAE']:.3f} bias={corr_metrics['bias']:.3f} "
          f"delta={payload['delta_MAE']:+.3f}")
    print("\nthickness  n     raw_MAE  corr_MAE  raw_bias  corr_bias")
    for r in by_thickness:
        print(f"  {r['thickness_mm']:>4.0f} {r['n']:>6}  {r['raw_MAE']:>8.2f}  "
              f"{r['corrected_MAE']:>8.2f}  {r['raw_bias']:>8.2f}  {r['corrected_bias']:>9.2f}")
    print("\nband coverage")
    for r in payload["bands"]:
        print(f"  {r['band']:<12} n={r['n']:>6} coverage={r['coverage']:.3f}")
    print(f"\nJSON: {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
