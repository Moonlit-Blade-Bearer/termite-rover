#!/usr/bin/env python3
"""test split 离线误差分析：逐窗 depth/prob + 分组指标。

使用当前 `best_multitask.pth` + `all_feats.npy`，不跑 CSV。
输出：
  - out/test_predictions_multitask.csv（逐窗预测）
  - out/test_error_analysis.json（分组指标）
  - 终端 Markdown 风格摘要

用法：
    python scripts/analyze_test_errors.py --device auto
"""
from __future__ import annotations

import argparse
import json
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from radar_eval_replay import binary_metrics, depth_metrics, sigmoid  # noqa: E402


def group_table(df: pd.DataFrame, key: str) -> list[dict]:
    rows = []
    for value, g in df.groupby(key, dropna=False):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            cls = binary_metrics(g["termite"].to_numpy(), g["prob"].to_numpy())
        dep = depth_metrics(g["pred_depth_mm"].to_numpy(), g["thickness_mm"].to_numpy())
        rows.append({
            key: value,
            "n": int(len(g)),
            **{f"cls_{k}": v for k, v in cls.items()},
            **{f"depth_{k}": v for k, v in dep.items()},
        })
    rows.sort(key=lambda r: (str(r[key])))
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=Path(r"E:\白蚁\白蚁数据集"))
    ap.add_argument("--ckpt", type=Path, default=None)
    ap.add_argument("--calib", type=Path, default=None)
    ap.add_argument("--batch", type=int, default=2048)
    ap.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto")
    ap.add_argument("--threshold", type=float, default=0.5)
    ap.add_argument("--limit-windows", type=int, default=None)
    ap.add_argument("--json", type=Path, default=ROOT / "out" / "test_error_analysis.json")
    ap.add_argument("--csv", type=Path, default=ROOT / "out" / "test_predictions_multitask.csv")
    args = ap.parse_args()

    root = args.root
    ckpt_path = args.ckpt or (root / "checkpoints" / "best_multitask.pth")
    calib_path = args.calib or (root / "checkpoints" / "best_multitask.calib.json")
    if not ckpt_path.is_file():
        print(f"checkpoint 不存在：{ckpt_path}")
        return 1

    sys.path.insert(0, str(root))
    import config as C  # noqa: E402
    import dsutil as D  # noqa: E402
    import model as M  # noqa: E402
    import torch  # noqa: E402

    if args.device == "auto":
        device = "cuda" if torch.cuda.is_available() else "cpu"
    else:
        device = args.device

    ckpt = torch.load(ckpt_path, map_location="cpu", weights_only=False)
    if ckpt.get("task") != "multitask":
        print(f"checkpoint task={ckpt.get('task')}，需要 multitask")
        return 1
    net = M.build_multitask_model()
    net.load_state_dict(ckpt["model_state"])
    net.eval().to(device)

    feat_mean = np.asarray(ckpt["feat_mean"], dtype=np.float32)
    feat_std = np.asarray(ckpt["feat_std"], dtype=np.float32)
    y_mean = float(ckpt["y_mean"])
    y_std = float(ckpt["y_std"])
    thickness_max = float(ckpt.get("cfg", {}).get("thickness_max", C.THICKNESS_MAX))
    calib = None
    if calib_path.is_file():
        calib = json.loads(calib_path.read_text(encoding="utf-8"))
    temperature = max(float((calib or {}).get("temperature", 1.0)), 1e-3)

    meta = np.load(D.ALL_META, allow_pickle=True)
    rels = json.loads(str(meta["session_rel_json"]))
    starts = meta["session_slot_starts"].astype(np.int64)
    counts = meta["session_slot_counts"].astype(np.int64)
    split = meta["session_split_code"].astype(int)
    session_y = meta["session_y_mm"].astype(np.float32)
    session_term = meta["session_termite"].astype(np.int8)
    session_moist = meta["session_moisture"].astype(np.float32)
    session_loc = meta["session_location"].astype(np.int8)
    session_wood = meta["session_wood_id"].astype(np.int16)
    woods = json.loads(str(meta["woods_json"]))

    test_ids = [i for i, code in enumerate(split) if code == 3]
    rows = []
    indices = []
    for i in test_ids:
        for w in range(int(counts[i])):
            indices.append(int(starts[i]) + w)
            rows.append(i)
    if args.limit_windows:
        indices = indices[: args.limit_windows]
        rows = rows[: args.limit_windows]
    test_idx = np.asarray(indices, dtype=np.int64)
    session_i = np.asarray(rows, dtype=np.int64)

    feats = np.load(D.ALL_FEATS, mmap_mode="r")
    x = np.asarray(feats[test_idx], dtype=np.float32)
    x = (x - feat_mean) / feat_std

    depths_norm = []
    logits = []
    with torch.no_grad():
        for a in range(0, len(x), args.batch):
            xb = torch.from_numpy(x[a:a + args.batch]).to(device)
            d, l = net(xb)
            if device == "cuda":
                torch.cuda.synchronize()
            depths_norm.append(d.squeeze(-1).cpu().numpy())
            logits.append(l.squeeze(-1).cpu().numpy())
    depth = np.clip(np.concatenate(depths_norm) * y_std + y_mean, 0.0, thickness_max)
    logit = np.concatenate(logits)
    prob = sigmoid(logit / temperature)
    detected = prob >= args.threshold

    true_depth = session_y[session_i]
    termite = session_term[session_i]
    df = pd.DataFrame({
        "window_global_idx": test_idx,
        "session_rel": [rels[i] for i in session_i],
        "thickness_mm": true_depth,
        "termite": termite,
        "wood": [woods[int(session_wood[i])] for i in session_i],
        "moisture": session_moist[session_i],
        "location": session_loc[session_i],
        "pred_depth_mm": depth.astype(np.float64),
        "prob": prob.astype(np.float64),
        "detected": detected.astype(np.int8),
    })
    df["abs_error_mm"] = (df["pred_depth_mm"] - df["thickness_mm"]).abs()
    df["signed_error_mm"] = df["pred_depth_mm"] - df["thickness_mm"]

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        overall_cls = binary_metrics(df["termite"].to_numpy(), df["prob"].to_numpy())
    overall_depth = depth_metrics(df["pred_depth_mm"].to_numpy(), df["thickness_mm"].to_numpy())

    by_thickness = group_table(df, "thickness_mm")
    by_thickness.sort(key=lambda r: float(r["thickness_mm"]))
    by_moisture = group_table(df, "moisture")
    by_moisture.sort(key=lambda r: float(r["moisture"]))
    by_wood = group_table(df, "wood")
    by_location = group_table(df, "location")

    # 会话级
    sess_rows = []
    for rel, g in df.groupby("session_rel"):
        dep = depth_metrics(g["pred_depth_mm"].to_numpy(), g["thickness_mm"].to_numpy())
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            cls = binary_metrics(g["termite"].to_numpy(), g["prob"].to_numpy())
        sess_rows.append({
            "session_rel": rel,
            "n": int(len(g)),
            "thickness_mm": float(g["thickness_mm"].iloc[0]),
            "termite": int(g["termite"].iloc[0]),
            "wood": g["wood"].iloc[0],
            "MAE": dep["MAE"],
            "bias": dep["bias"],
            "auc": cls["auc"],
            "fn": cls["fn"],
            "fp": cls["fp"],
        })
    worst_mae = sorted(sess_rows, key=lambda r: r["MAE"], reverse=True)[:15]
    worst_bias = sorted(sess_rows, key=lambda r: abs(r["bias"]), reverse=True)[:15]
    most_fn = sorted(sess_rows, key=lambda r: r["fn"], reverse=True)[:10]
    most_fp = sorted(sess_rows, key=lambda r: r["fp"], reverse=True)[:10]

    # 按阈值统计各厚度的 FN/FP，便于看偏差来源
    thick_cls = []
    for value, g in df.groupby("thickness_mm"):
        pred = g["detected"].to_numpy()
        lab = g["termite"].to_numpy()
        thick_cls.append({
            "thickness_mm": float(value),
            "n": int(len(g)),
            "positive_rate": round(float(lab.mean()), 4),
            "fn": int(((pred == 0) & (lab == 1)).sum()),
            "fp": int(((pred == 1) & (lab == 0)).sum()),
        })

    payload = {
        "n_windows": int(len(df)),
        "n_sessions": int(df["session_rel"].nunique()),
        "positive_rate": round(float(df["termite"].mean()), 4),
        "overall_classification": overall_cls,
        "overall_depth": overall_depth,
        "by_thickness": by_thickness,
        "by_wood": by_wood,
        "by_moisture": by_moisture,
        "by_location": by_location,
        "threshold_by_thickness": sorted(thick_cls, key=lambda r: r["thickness_mm"]),
        "worst_mae_sessions": worst_mae,
        "worst_bias_sessions": worst_bias,
        "most_fn_sessions": most_fn,
        "most_fp_sessions": most_fp,
    }

    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    args.csv.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(args.csv, index=False, encoding="utf-8-sig")

    print(f"windows={len(df)} sessions={payload['n_sessions']} "
          f"positive_rate={payload['positive_rate']}")
    print("\n== Overall ==")
    print(f"  AUC={overall_cls['auc']:.4f} acc={overall_cls['accuracy']:.4f} "
          f"sens={overall_cls['sensitivity']:.4f} spec={overall_cls['specificity']:.4f}")
    print(f"  depth MAE={overall_depth['MAE']:.3f} RMSE={overall_depth['RMSE']:.3f} "
          f"R2={overall_depth['R2']:.4f} bias={overall_depth['bias']:.3f}")

    print("\n== By thickness ==")
    print("  mm    n     MAE    bias   acc5   pos_rate  FN   FP")
    for r in by_thickness:
        pos_rate = (r["cls_tp"] + r["cls_fn"]) / max(r["n"], 1)
        print(f"  {float(r['thickness_mm']):>4.0f} {r['n']:>5}  {r['depth_MAE']:>6.2f} "
              f"{r['depth_bias']:>7.2f}  {r['depth_acc_5mm']:.3f}  "
              f"{pos_rate:.3f}  {r['cls_fn']:>4} {r['cls_fp']:>4}")

    print("\n== By wood ==")
    for r in by_wood:
        print(f"  {r['wood']:<4} n={r['n']:>5} MAE={r['depth_MAE']:>6.2f} "
              f"bias={r['depth_bias']:>7.2f} AUC={r['cls_auc']:.4f} "
              f"sens={r['cls_sensitivity']:.3f} spec={r['cls_specificity']:.3f}")

    print("\n== Worst MAE sessions ==")
    for r in worst_mae[:10]:
        print(f"  MAE={r['MAE']:>6.2f} bias={r['bias']:>7.2f} "
              f"th={r['thickness_mm']:>4.0f} label={r['termite']} "
              f"{r['session_rel']}")

    print(f"\nJSON: {args.json}")
    print(f"CSV : {args.csv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
