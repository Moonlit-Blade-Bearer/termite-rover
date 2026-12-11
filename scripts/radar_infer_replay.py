#!/usr/bin/env python3
"""端到端离线推理回放：CSV -> 256 帧窗口 -> SVD/特征 -> 多任务模型。

不需要 Jetson / ROS / 雷达。用于验证 PC 端整条推理链与数据集 checkpoint 一致。
依赖数据集根目录下的 `model.py`、`config.py`、`pipeline.py`、
`prepare_all_data.py`，以及 `checkpoints/best_multitask.pth`。

用法：
    python scripts/radar_infer_replay.py --session "<会话目录>"
    python scripts/radar_infer_replay.py --session "<正样本>" "<负样本>" --limit-windows 5 --device auto
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np


def sigmoid(x: float) -> float:
    x = max(min(x, 50.0), -50.0)
    return 1.0 / (1.0 + np.exp(-x))


def calibrated_prob(logit: float, calib: dict | None) -> float:
    if not calib:
        return float(sigmoid(logit))
    method = calib.get("method", "temperature")
    if method == "platt":
        a = float(calib.get("platt_a", 1.0))
        b = float(calib.get("platt_b", 0.0))
        return float(sigmoid(a * logit + b))
    t = max(float(calib.get("temperature", 1.0)), 1e-3)
    return float(sigmoid(logit / t))


def sample_indices(n: int, limit: int) -> list[int]:
    k = min(max(1, limit), n)
    if k == 1:
        return [0]
    return sorted({round(i * (n - 1) / (k - 1)) for i in range(k)})


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=Path(r"E:\白蚁\白蚁数据集"))
    ap.add_argument("--session", type=Path, nargs="+", required=True)
    ap.add_argument("--ckpt", type=Path, default=None)
    ap.add_argument("--calib", type=Path, default=None)
    ap.add_argument("--limit-windows", type=int, default=5)
    ap.add_argument("--threshold", type=float, default=0.5)
    ap.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto")
    ap.add_argument("--json", type=Path, default=None)
    args = ap.parse_args()

    root = args.root
    if not root.is_dir():
        print(f"数据集根目录不存在：{root}")
        return 1
    ckpt_path = args.ckpt or (root / "checkpoints" / "best_multitask.pth")
    calib_path = args.calib or (root / "checkpoints" / "best_multitask.calib.json")
    if not ckpt_path.is_file():
        print(f"checkpoint 不存在：{ckpt_path}")
        return 1

    sys.path.insert(0, str(root))
    import config as C  # noqa: E402
    import dsutil as D  # noqa: E402
    import model as M  # noqa: E402
    import pipeline  # noqa: E402
    import prepare_all_data as P  # noqa: E402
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

    stats = (
        np.asarray(ckpt["feat_mean"]),
        np.asarray(ckpt["feat_std"]),
        float(ckpt["y_mean"]),
        float(ckpt["y_std"]),
    )
    thickness_max = float(ckpt.get("cfg", {}).get("thickness_max", C.THICKNESS_MAX))
    calib = None
    if calib_path.is_file():
        calib = json.loads(calib_path.read_text(encoding="utf-8"))

    print(f"device={device}  ckpt={ckpt_path}")
    print(f"task=multitask  params={sum(p.numel() for p in net.parameters())}  "
          f"calib={calib.get('method') if calib else 'none'}")

    payload = {
        "device": device,
        "ckpt": str(ckpt_path),
        "calib": str(calib_path) if calib else None,
        "threshold": args.threshold,
        "sessions": [],
    }
    ok = True

    for session_arg in args.session:
        session = session_arg if session_arg.is_absolute() else root / session_arg
        if not session.is_dir():
            print(f"\n[跳过] 会话不存在：{session}")
            ok = False
            continue
        csv_parts = sorted(session.glob("range_fft_iq_*.csv"))
        if not csv_parts:
            print(f"\n[跳过] 没有 CSV：{session}")
            ok = False
            continue
        meta = {}
        meta_path = session / "session_metadata.json"
        if meta_path.is_file():
            meta = json.loads(meta_path.read_text(encoding="utf-8"))

        t0 = time.time()
        frames = P._read_session_frames([str(p) for p in csv_parts])
        t_read = time.time() - t0
        starts = D.window_starts(frames.shape[0])
        if not starts:
            print(f"\n[跳过] 帧数不足一个窗口：{session}")
            ok = False
            continue
        indices = sample_indices(len(starts), args.limit_windows)

        details = []
        probs = []
        depths = []
        for local_wi in indices:
            st = starts[local_wi]
            win = frames[st:st + C.WINDOW_LEN]

            t1 = time.perf_counter()
            dyn, static_c = pipeline.svd_step(win)
            feats = pipeline.feature_step(dyn, static_c,
                                          norm=(stats[0], stats[1]))
            x = torch.from_numpy(feats).unsqueeze(0).to(device)
            with torch.no_grad():
                d_raw, logit = net(x)
            if device == "cuda":
                torch.cuda.synchronize()
            t2 = time.perf_counter()

            depth = float(pipeline.decode_step(
                d_raw.cpu().numpy().ravel(),
                stats[2], stats[3],
                hi=thickness_max,
            )[0])
            prob = calibrated_prob(float(logit.item()), calib)
            detected = prob >= args.threshold
            probs.append(prob)
            depths.append(depth)

            details.append({
                "window": local_wi,
                "start_frame": int(st),
                "prob": round(prob, 6),
                "detected": bool(detected),
                "depth_mm": round(depth, 3),
                "infer_ms": round((t2 - t1) * 1000, 2),
            })

        termite = int(meta.get("termite_present", -1)) if meta else -1
        thickness = float(meta.get("board_thickness_mm", -1.0)) if meta else -1.0
        detected_n = sum(1 for d in details if d["detected"])
        match = None
        if termite in (0, 1):
            match = detected_n == (len(details) if termite == 1 else 0)
        mae = None
        if thickness >= 0:
            mae = round(float(np.mean(np.abs(np.array(depths) - thickness))), 3)

        summary = {
            "session": str(session),
            "label_termite": termite,
            "label_thickness_mm": thickness if thickness >= 0 else None,
            "frames": int(frames.shape[0]),
            "windows": len(starts),
            "sampled_windows": len(details),
            "read_s": round(t_read, 3),
            "prob_mean": round(float(np.mean(probs)), 6),
            "detected": detected_n,
            "detected_ratio": round(detected_n / len(details), 3),
            "depth_mean_mm": round(float(np.mean(depths)), 3),
            "depth_mae_vs_session_mm": mae,
            "label_match": match,
            "details": details,
        }
        payload["sessions"].append(summary)

        print(f"\n{session}")
        print(f"  label: termite={termite} thickness={thickness:.1f}mm  "
              f"frames={frames.shape[0]} windows={len(starts)} sampled={len(details)}")
        print(f"  read {t_read:.2f}s  detected {detected_n}/{len(details)}  "
              f"prob_mean={summary['prob_mean']:.4f}  depth_mean={summary['depth_mean_mm']:.2f}mm  "
              f"label_match={match}")
        for d in details:
            print(f"    win {d['window']:3d} start={d['start_frame']:5d}  "
                  f"prob={d['prob']:.4f} detected={d['detected']}  "
                  f"depth={d['depth_mm']:.2f}mm  {d['infer_ms']:.1f}ms")

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                             encoding="utf-8")
        print(f"\nJSON: {args.json}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
