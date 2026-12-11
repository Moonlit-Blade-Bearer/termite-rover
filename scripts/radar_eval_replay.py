#!/usr/bin/env python3
"""全量 test split 离线复现：all_feats + all_meta + best_multitask.pth。

不加载 CSV、不需要 Jetson。按 split_code=3 取 110 会话 / 25,846 窗，
复现 checkpoint 的分类和深度指标，并额外报告温度缩放后的校准指标。

用法：
    python scripts/radar_eval_replay.py
    python scripts/radar_eval_replay.py --limit-windows 2000   # 冒烟
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np


def sigmoid(x):
    x = np.clip(x, -50.0, 50.0)
    return 1.0 / (1.0 + np.exp(-x))


def binary_metrics(labels, probs):
    labels = labels.astype(np.int8)
    probs = probs.astype(np.float64)
    pred = (probs >= 0.5).astype(np.int8)
    tp = int(((pred == 1) & (labels == 1)).sum())
    tn = int(((pred == 0) & (labels == 0)).sum())
    fp = int(((pred == 1) & (labels == 0)).sum())
    fn = int(((pred == 0) & (labels == 1)).sum())

    eps = 1e-7
    p = np.clip(probs, eps, 1.0 - eps)
    nll = float(-np.mean(labels * np.log(p) + (1 - labels) * np.log(1 - p)))
    brier = float(np.mean((probs - labels) ** 2))

    # 10-bin ECE
    bins = np.linspace(0.0, 1.0, 11)
    ece = 0.0
    for i in range(10):
        lo, hi = bins[i], bins[i + 1]
        mask = (probs >= lo) & (probs < hi if i < 9 else probs <= hi)
        if mask.any():
            ece += abs(probs[mask].mean() - labels[mask].mean()) * mask.sum() / len(labels)

    from sklearn.metrics import roc_auc_score
    return {
        "auc": round(float(roc_auc_score(labels, probs)), 4),
        "accuracy": round(float((pred == labels).mean()), 4),
        "sensitivity": round(tp / max(tp + fn, 1), 4),
        "specificity": round(tn / max(tn + fp, 1), 4),
        "tp": tp, "tn": tn, "fp": fp, "fn": fn,
        "nll": round(nll, 4),
        "brier": round(brier, 4),
        "ece": round(float(ece), 4),
    }


def depth_metrics(pred_mm, true_mm):
    pred_mm = pred_mm.astype(np.float64)
    true_mm = true_mm.astype(np.float64)
    err = pred_mm - true_mm
    mae = float(np.mean(np.abs(err)))
    rmse = float(np.sqrt(np.mean(err ** 2)))
    ss_res = float(np.sum(err ** 2))
    ss_tot = float(np.sum((true_mm - true_mm.mean()) ** 2))
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else float("nan")
    return {
        "n": int(len(pred_mm)),
        "MAE": round(mae, 3),
        "RMSE": round(rmse, 3),
        "R2": round(r2, 4),
        "bias": round(float(np.mean(err)), 3),
        "acc_2_5mm": round(float(np.mean(np.abs(err) <= 2.5)), 4),
        "acc_5mm": round(float(np.mean(np.abs(err) <= 5.0)), 4),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=Path(r"E:\白蚁\白蚁数据集"))
    ap.add_argument("--ckpt", type=Path, default=None)
    ap.add_argument("--calib", type=Path, default=None)
    ap.add_argument("--batch", type=int, default=2048)
    ap.add_argument("--limit-windows", type=int, default=None)
    ap.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto")
    ap.add_argument("--json", type=Path, default=None)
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
    starts = meta["session_slot_starts"].astype(np.int64)
    counts = meta["session_slot_counts"].astype(np.int64)
    session_split = meta["session_split_code"].astype(np.int8)
    session_y = meta["session_y_mm"].astype(np.float32)
    session_term = meta["session_termite"].astype(np.int8)
    total = int(meta["total_windows"])

    split = np.zeros(total, dtype=np.int8)
    y_mm = np.zeros(total, dtype=np.float32)
    termite = np.zeros(total, dtype=np.int8)
    for i in range(len(starts)):
        st = int(starts[i])
        cnt = int(counts[i])
        split[st:st + cnt] = session_split[i]
        y_mm[st:st + cnt] = session_y[i]
        termite[st:st + cnt] = session_term[i]

    test_idx = np.flatnonzero(split == 3)
    if args.limit_windows:
        test_idx = test_idx[: args.limit_windows]
    n_test_sessions = int((session_split == 3).sum())
    print(f"device={device}  test windows={len(test_idx)}  "
          f"test sessions={n_test_sessions}  ckpt={ckpt_path}")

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

    depth_norm = np.concatenate(depths_norm) if depths_norm else np.array([])
    logit = np.concatenate(logits) if logits else np.array([])
    depth = np.clip(depth_norm * y_std + y_mean, 0.0, thickness_max)

    labels = termite[test_idx]
    true_depth = y_mm[test_idx]
    prob_raw = sigmoid(logit)
    prob_cal = sigmoid(logit / temperature)

    raw_cls = binary_metrics(labels, prob_raw)
    cal_cls = binary_metrics(labels, prob_cal)
    depth_m = depth_metrics(depth, true_depth)

    expected = ckpt.get("test_metrics", {})
    expected_depth = expected.get("depth", {})
    checks = {
        "auc": abs(raw_cls["auc"] - float(expected.get("auc", -1))),
        "accuracy": abs(raw_cls["accuracy"] - float(expected.get("accuracy", -1))),
        "sensitivity": abs(raw_cls["sensitivity"] - float(expected.get("sensitivity", -1))),
        "specificity": abs(raw_cls["specificity"] - float(expected.get("specificity", -1))),
        "depth_MAE": abs(depth_m["MAE"] - float(expected_depth.get("MAE", -1))),
        "depth_RMSE": abs(depth_m["RMSE"] - float(expected_depth.get("RMSE", -1))),
        "depth_R2": abs(depth_m["R2"] - float(expected_depth.get("R2", -1))),
    }

    payload = {
        "device": device,
        "ckpt": str(ckpt_path),
        "n_test_windows": int(len(test_idx)),
        "n_test_sessions": n_test_sessions,
        "positive_rate": round(float(labels.mean()), 4),
        "raw": raw_cls,
        "calibrated": cal_cls,
        "temperature": temperature,
        "depth": depth_m,
        "expected": expected,
        "checks_abs_diff": {k: round(v, 6) for k, v in checks.items()},
    }

    print("\n== 分类（raw sigmoid） ==")
    print(f"  AUC={raw_cls['auc']:.4f}  acc={raw_cls['accuracy']:.4f}  "
          f"sens={raw_cls['sensitivity']:.4f}  spec={raw_cls['specificity']:.4f}")
    print(f"  tp={raw_cls['tp']} tn={raw_cls['tn']} fp={raw_cls['fp']} fn={raw_cls['fn']}  "
          f"positive_rate={payload['positive_rate']:.4f}")
    print(f"\n== 分类（温度缩放 T={temperature:.3f}） ==")
    print(f"  AUC={cal_cls['auc']:.4f}  acc={cal_cls['accuracy']:.4f}  "
          f"NLL={cal_cls['nll']:.4f}  Brier={cal_cls['brier']:.4f}  ECE={cal_cls['ece']:.4f}")
    print("\n== 深度 ==")
    print(f"  MAE={depth_m['MAE']:.3f}  RMSE={depth_m['RMSE']:.3f}  R2={depth_m['R2']:.4f}  "
          f"bias={depth_m['bias']:.3f}")
    print(f"  acc≤2.5mm={depth_m['acc_2_5mm']:.4f}  acc≤5mm={depth_m['acc_5mm']:.4f}")
    print("\n== 与 checkpoint 的绝对差 ==")
    for k, v in checks.items():
        print(f"  {k:12s} {v:.6f}")

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                             encoding="utf-8")
        print(f"\nJSON: {args.json}")

    # 全量时要求与 checkpoint 基本一致；冒烟模式跳过
    if args.limit_windows is None:
        ok = all(v <= 0.005 for v in checks.values())
    else:
        ok = True
    print("结果:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
