#!/usr/bin/env python3
"""分组阈值/重校准可行性分析（val 标定 -> test 验证）。

回答 `docs/测试误差分析.md` 的建议 3：
- 35/40mm 胡桃木正样本能否靠分组阈值救回来？
- 全局阈值 / 按木种阈值在 val 上标定后，test 是否真的更好？

用法：
    python scripts/analyze_threshold_feasibility.py --device auto
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from radar_eval_replay import sigmoid  # noqa: E402


def youden_threshold(labels: np.ndarray, probs: np.ndarray) -> float:
    best_th, best_j = 0.5, -9.0
    for th in np.linspace(0.05, 0.95, 91):
        pred = probs >= th
        tp = int((pred & (labels == 1)).sum())
        fn = int((~pred & (labels == 1)).sum())
        tn = int((~pred & (labels == 0)).sum())
        fp = int((pred & (labels == 0)).sum())
        j = tp / max(tp + fn, 1) + tn / max(tn + fp, 1) - 1.0
        if j > best_j:
            best_th, best_j = float(th), float(j)
    return best_th


def perf(labels: np.ndarray, probs: np.ndarray, threshold: float) -> dict:
    pred = probs >= threshold
    tp = int((pred & (labels == 1)).sum())
    fn = int((~pred & (labels == 1)).sum())
    tn = int((~pred & (labels == 0)).sum())
    fp = int((pred & (labels == 0)).sum())
    return {
        "threshold": round(float(threshold), 3),
        "sens": round(tp / max(tp + fn, 1), 4),
        "spec": round(tn / max(tn + fp, 1), 4),
        "tp": tp, "tn": tn, "fp": fp, "fn": fn,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=Path(r"E:\白蚁\白蚁数据集"))
    ap.add_argument("--ckpt", type=Path, default=None)
    ap.add_argument("--batch", type=int, default=2048)
    ap.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto")
    ap.add_argument("--json", type=Path, default=ROOT / "out" / "threshold_feasibility.json")
    args = ap.parse_args()

    root = args.root
    ckpt_path = args.ckpt or (root / "checkpoints" / "best_multitask.pth")
    if not ckpt_path.is_file():
        print(f"checkpoint 不存在：{ckpt_path}")
        return 1

    sys.path.insert(0, str(root))
    import model as M  # noqa: E402

    if args.device == "auto":
        device = "cuda" if torch.cuda.is_available() else "cpu"
    else:
        device = args.device

    ckpt = torch.load(ckpt_path, map_location="cpu", weights_only=False)
    net = M.build_multitask_model()
    net.load_state_dict(ckpt["model_state"])
    net.eval().to(device)
    feat_mean = np.asarray(ckpt["feat_mean"], dtype=np.float32)
    feat_std = np.asarray(ckpt["feat_std"], dtype=np.float32)

    meta = np.load(root / "out" / "all_meta.npz", allow_pickle=True)
    starts = meta["session_slot_starts"].astype(np.int64)
    counts = meta["session_slot_counts"].astype(np.int64)
    split = meta["session_split_code"].astype(int)
    depth_y = meta["session_y_mm"].astype(np.float32)
    termite = meta["session_termite"].astype(np.int8)
    wood_id = meta["session_wood_id"].astype(int)
    woods = json.loads(str(meta["woods_json"]))
    feats = np.load(root / "out" / "all_feats.npy", mmap_mode="r")

    def infer(code: int) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        ids = [i for i, c in enumerate(split) if c == code]
        idx: list[int] = []
        sid: list[int] = []
        for i in ids:
            idx.extend(range(int(starts[i]), int(starts[i]) + int(counts[i])))
            sid.extend([i] * int(counts[i]))
        idx_arr = np.asarray(idx, dtype=np.int64)
        sid_arr = np.asarray(sid, dtype=np.int64)
        x = np.asarray(feats[idx_arr], dtype=np.float32)
        x = (x - feat_mean) / feat_std
        depths: list[np.ndarray] = []
        logits: list[np.ndarray] = []
        with torch.no_grad():
            for a in range(0, len(x), args.batch):
                xb = torch.from_numpy(x[a:a + args.batch]).to(device)
                d, logit = net(xb)
                depths.append(d.squeeze(-1).cpu().numpy())
                logits.append(logit.squeeze(-1).cpu().numpy())
        depth = np.clip(np.concatenate(depths) * float(ckpt["y_std"]) + float(ckpt["y_mean"]), 0.0, 50.0)
        prob = sigmoid(np.concatenate(logits) / 3.671)
        labels = termite[sid_arr]
        labels_d = depth_y[sid_arr]
        w = np.asarray([woods[int(wood_id[i])] for i in sid_arr])
        return depth, prob, labels_d, labels, w

    vd, vp, vy, vt, vw = infer(2)
    td, tp, ty, tt, tw = infer(3)

    global_th = youden_threshold(vt, vp)
    per_wood = []
    for wood in sorted(set(vw.tolist())):
        mv = vw == wood
        mt = tw == wood
        labels_v = vt[mv]
        th = youden_threshold(labels_v, vp[mv]) if len(set(labels_v.tolist())) > 1 else 0.5
        per_wood.append({
            "wood": wood,
            "val_n": int(mv.sum()),
            "val_pos": int(labels_v.sum()),
            "val_threshold": round(float(th), 3),
            "test": perf(tt[mt], tp[mt], th),
        })

    sweeps = []
    for th in (0.1, 0.2, 0.3, 0.4, 0.5, 0.6):
        p = perf(tt, tp, th)
        m50 = ty == 50
        p["fp_true50"] = int((tp[m50] >= th).sum())
        p["n_true50"] = int(m50.sum())
        sweeps.append(p)

    cells = []
    for wood in sorted(set(vw.tolist())):
        for thickness in range(0, 51, 5):
            mv = (vw == wood) & (vy == thickness)
            if mv.any():
                cells.append({
                    "wood": wood,
                    "thickness_mm": float(thickness),
                    "val_pos": int(vt[mv].sum()),
                    "val_neg": int((vt[mv] == 0).sum()),
                })
    both_class = [c for c in cells if c["val_pos"] > 0 and c["val_neg"] > 0]

    m_thick = np.isin(ty, [35.0, 40.0])
    m_walnut = tw == "胡桃木"
    m_target = m_thick & m_walnut
    target_val = (np.isin(vy, [35.0, 40.0]) & (vw == "胡桃木"))
    payload = {
        "n_val": int(len(vd)),
        "n_test": int(len(td)),
        "global": {
            "val_threshold": round(float(global_th), 3),
            "at_0_5_test": perf(tt, tp, 0.5),
            "at_val_threshold_test": perf(tt, tp, global_th),
        },
        "per_wood": per_wood,
        "test_threshold_sweep": sweeps,
        "val_support": {
            "n_cells": len(cells),
            "n_both_class": len(both_class),
            "both_class": both_class,
            "walnut_35_40": {
                "val_pos": int(vt[target_val].sum()),
                "val_neg": int((vt[target_val] == 0).sum()),
                "test_pos": int(tt[m_target].sum()),
                "test_neg": int((tt[m_target] == 0).sum()),
                "test_prob_quantiles": [round(float(q), 3) for q in
                                        np.quantile(tp[m_target], [0.1, 0.25, 0.5, 0.75, 0.9])],
            },
        },
        "decision": (
            "不改进节点阈值：val 中胡桃木 35/40mm 没有正样本，无法标定；"
            "按木种阈值在 test 上反而降低敏感度；全局阈值从 0.5 下调会显著增加 50mm 负样本误报。"
        ),
    }

    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"val={len(vd)} test={len(td)}")
    print(f"global val thr={global_th:.3f}  test@0.5={payload['global']['at_0_5_test']}")
    print(f"  test@val_thr={payload['global']['at_val_threshold_test']}")
    print("\nper wood")
    for r in per_wood:
        print(f"  {r['wood']:<4} val_thr={r['val_threshold']:.2f} "
              f"val_pos={r['val_pos']}/{r['val_n']} test={r['test']}")
    print("\nwalnut 35/40 support")
    print(f"  {payload['val_support']['walnut_35_40']}")
    print(f"\nJSON: {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
