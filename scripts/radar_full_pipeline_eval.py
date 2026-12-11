#!/usr/bin/env python3
"""全量 test split 端到端重算：CSV -> 窗口 -> SVD/特征 -> 模型。

与 `radar_eval_replay.py` 的区别：**完全不读 all_feats.npy 缓存**，
110 个 test 会话逐个读 CSV、切 256 帧窗、算 SVD+特征，再跑模型。
用于确认 CSV 路径和缓存路径给出同一套指标。

用法：
    python scripts/radar_full_pipeline_eval.py --workers 8
    python scripts/radar_full_pipeline_eval.py --workers 4 --limit-sessions 5
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

# SVD/FFT 都是小矩阵，线程池并行；BLAS 限单线程避免超订
for _v in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from radar_eval_replay import binary_metrics, depth_metrics, sigmoid  # noqa: E402


def process_session(rel: str, root: Path, expected_windows: int) -> tuple[str, np.ndarray, float]:
    sys.path.insert(0, str(root))
    import config as C
    import dsutil as D
    import pipeline
    import prepare_all_data as P

    session = root / rel
    csv_parts = sorted(session.glob("range_fft_iq_*.csv"))
    if not csv_parts:
        raise FileNotFoundError(f"没有 CSV：{session}")
    t0 = time.time()
    frames = P._read_session_frames([str(p) for p in csv_parts])
    starts = D.window_starts(frames.shape[0])
    if len(starts) != expected_windows:
        raise ValueError(f"{rel}: windows {len(starts)} != meta {expected_windows}")

    feats = np.empty((len(starts), C.F_CHANNELS, C.N_CH), dtype=np.float32)
    for i, st in enumerate(starts):
        dyn, static_c = pipeline.svd_step(frames[st:st + C.WINDOW_LEN])
        feats[i] = pipeline.feature_step(dyn, static_c, norm=None)
    return rel, feats, time.time() - t0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=Path(r"E:\白蚁\白蚁数据集"))
    ap.add_argument("--ckpt", type=Path, default=None)
    ap.add_argument("--calib", type=Path, default=None)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--limit-sessions", type=int, default=None)
    ap.add_argument("--batch", type=int, default=2048)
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
    rels = json.loads(str(meta["session_rel_json"]))
    split = meta["session_split_code"].astype(int)
    counts = meta["session_slot_counts"].astype(int)
    session_y = meta["session_y_mm"].astype(np.float32)
    session_term = meta["session_termite"].astype(np.int8)

    test_ids = [i for i, code in enumerate(split) if code == 3]
    if args.limit_sessions:
        test_ids = test_ids[: args.limit_sessions]
    print(f"device={device}  test sessions={len(test_ids)}  workers={args.workers}")

    started = time.time()
    features: dict[str, np.ndarray] = {}
    order: list[str] = []
    workers = max(1, min(args.workers, os.cpu_count() or 1))
    with ProcessPoolExecutor(max_workers=workers) as ex:
        futs = {
            ex.submit(process_session, rels[i], root, int(counts[i])): i
            for i in test_ids
        }
        for done, fut in enumerate(as_completed(futs), 1):
            try:
                rel, feats, sec = fut.result()
            except Exception as exc:  # noqa: BLE001
                print(f"[FAIL] session {futs[fut]}: {exc}")
                return 1
            features[rel] = feats
            if done % 10 == 0 or done == len(futs):
                elapsed = time.time() - started
                eta = (len(futs) - done) / max(done / elapsed, 1e-9)
                print(f"  {done}/{len(futs)}  {elapsed:.0f}s  ETA {eta:.0f}s  "
                      f"{rels[futs[fut]]}  {sec:.1f}s")

    for i in test_ids:
        order.append(rels[i])
    x = np.concatenate([features[rel] for rel in order], axis=0)
    x = (x - feat_mean) / feat_std
    labels = np.concatenate([
        np.full(int(counts[i]), session_term[i], dtype=np.int8) for i in test_ids
    ])
    true_depth = np.concatenate([
        np.full(int(counts[i]), session_y[i], dtype=np.float32) for i in test_ids
    ])
    print(f"features={x.shape}  labels={labels.shape}  "
          f"feature_time={time.time() - started:.0f}s")

    depths_norm = []
    logits = []
    t_infer = time.time()
    with torch.no_grad():
        for a in range(0, len(x), args.batch):
            xb = torch.from_numpy(x[a:a + args.batch]).to(device)
            d, l = net(xb)
            if device == "cuda":
                torch.cuda.synchronize()
            depths_norm.append(d.squeeze(-1).cpu().numpy())
            logits.append(l.squeeze(-1).cpu().numpy())
    print(f"infer={time.time() - t_infer:.1f}s")

    depth_norm = np.concatenate(depths_norm)
    logit = np.concatenate(logits)
    depth = np.clip(depth_norm * y_std + y_mean, 0.0, thickness_max)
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
        "n_test_sessions": len(test_ids),
        "n_test_windows": int(len(x)),
        "positive_rate": round(float(labels.mean()), 4),
        "raw": raw_cls,
        "calibrated": cal_cls,
        "temperature": temperature,
        "depth": depth_m,
        "expected": expected,
        "checks_abs_diff": {k: round(v, 6) for k, v in checks.items()},
        "feature_seconds": round(time.time() - started, 1),
    }

    print("\n== 分类（raw） ==")
    print(f"  AUC={raw_cls['auc']:.4f} acc={raw_cls['accuracy']:.4f} "
          f"sens={raw_cls['sensitivity']:.4f} spec={raw_cls['specificity']:.4f}")
    print(f"  tp={raw_cls['tp']} tn={raw_cls['tn']} fp={raw_cls['fp']} fn={raw_cls['fn']}")
    print("\n== 深度 ==")
    print(f"  MAE={depth_m['MAE']:.3f} RMSE={depth_m['RMSE']:.3f} R2={depth_m['R2']:.4f}")
    print("\n== 校准（T=%.3f） ==" % temperature)
    print(f"  NLL={cal_cls['nll']:.4f} Brier={cal_cls['brier']:.4f} ECE={cal_cls['ece']:.4f}")
    print("\n== 与 checkpoint 差异 ==")
    for k, v in checks.items():
        print(f"  {k:12s} {v:.6f}")

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                             encoding="utf-8")
        print(f"\nJSON: {args.json}")

    ok = all(v <= 0.005 for v in checks.values()) if not args.limit_sessions else True
    print("结果:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
