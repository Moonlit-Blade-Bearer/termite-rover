#!/usr/bin/env python3
"""雷达预处理离线回放：CSV -> 256 帧窗口 -> SVD -> 20×80 特征。

复用数据集自己的 `config.py` / `dsutil.py` / `pipeline.py` /
`prepare_all_data._read_session_frames`，保证和训练/板端是同一条路径。
可选与 `out/all_x.npy`、`out/all_feats.npy` 的对应窗口对比。

用法：
    python scripts/radar_preprocess_replay.py --session "E:\\白蚁\\白蚁数据集\\...\\<会话>"
    python scripts/radar_preprocess_replay.py --session ... --limit-windows 10 --compare-cache
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=Path(r"E:\白蚁\白蚁数据集"))
    ap.add_argument("--session", type=Path, required=True)
    ap.add_argument("--limit-windows", type=int, default=5)
    ap.add_argument("--compare-cache", action="store_true",
                    help="与 out/all_x.npy / all_feats.npy 对比")
    ap.add_argument("--json", type=Path, default=None)
    args = ap.parse_args()

    root = args.root
    session = args.session
    if not session.is_absolute():
        session = root / session
    if not session.is_dir():
        print(f"会话不存在：{session}")
        return 1

    sys.path.insert(0, str(root))
    import config as C  # noqa: E402
    import dsutil as D  # noqa: E402
    import pipeline  # noqa: E402
    import prepare_all_data as P  # noqa: E402

    csv_parts = sorted(session.glob("range_fft_iq_*.csv"))
    if not csv_parts:
        print(f"没有 CSV：{session}")
        return 1

    t0 = time.time()
    frames = P._read_session_frames([str(p) for p in csv_parts])
    t_read = time.time() - t0
    starts = D.window_starts(frames.shape[0])
    if not starts:
        print(f"帧数不足一个窗口：{frames.shape[0]}")
        return 1

    n = min(max(1, args.limit_windows), len(starts))
    if n == 1:
        indices = [0]
    else:
        indices = sorted({round(i * (len(starts) - 1) / (n - 1)) for i in range(n)})

    cache = None
    cache_note = ""
    if args.compare_cache:
        meta = np.load(D.ALL_META, allow_pickle=True)
        rels = json.loads(str(meta["session_rel_json"]))
        rel = str(session.relative_to(root))
        if rel not in rels:
            cache_note = f"会话不在 all_meta（{rel}）"
        else:
            si = rels.index(rel)
            slot_start = int(meta["session_slot_starts"][si])
            slot_count = int(meta["session_slot_counts"][si])
            if slot_count != len(starts):
                cache_note = f"窗口数不一致：meta={slot_count} csv={len(starts)}"
            else:
                cache = {
                    "slot_start": slot_start,
                    "x": np.load(D.ALL_X, mmap_mode="r"),
                    "feats": np.load(D.ALL_FEATS, mmap_mode="r"),
                }

    details = []
    feature_ok = True
    x_match = True
    feat_match = True
    max_feat_diff = 0.0
    total_svd = 0.0
    total_feat = 0.0

    for local_wi in indices:
        st = starts[local_wi]
        win = frames[st:st + C.WINDOW_LEN]

        a = time.perf_counter()
        dyn, static_c = pipeline.svd_step(win)
        b = time.perf_counter()
        feats = pipeline.feature_step(dyn, static_c, norm=None)
        c = time.perf_counter()
        total_svd += b - a
        total_feat += c - b

        valid = (
            feats.shape == (C.F_CHANNELS, C.N_CH)
            and feats.dtype == np.float32
            and bool(np.isfinite(feats).all())
        )
        feature_ok = feature_ok and valid

        detail = {
            "window": local_wi,
            "start_frame": int(st),
            "shape": list(feats.shape),
            "dtype": str(feats.dtype),
            "finite": bool(np.isfinite(feats).all()),
            "svd_ms": round((b - a) * 1000, 2),
            "feature_ms": round((c - b) * 1000, 2),
            "feat_min": float(feats.min()),
            "feat_max": float(feats.max()),
        }

        if cache is not None:
            global_wi = cache["slot_start"] + local_wi
            cached_x = cache["x"][global_wi]
            cached_feats = cache["feats"][global_wi]
            x_equal = bool(np.array_equal(cached_x, win))
            diff = float(np.max(np.abs(feats - cached_feats)))
            close = bool(np.allclose(feats, cached_feats, atol=1e-5, rtol=1e-4))
            x_match = x_match and x_equal
            feat_match = feat_match and close
            max_feat_diff = max(max_feat_diff, diff)
            detail.update({
                "cache_x_equal": x_equal,
                "cache_feat_allclose": close,
                "cache_feat_max_abs_diff": diff,
            })

        details.append(detail)

    payload = {
        "session": str(session),
        "csv_parts": len(csv_parts),
        "frames": int(frames.shape[0]),
        "windows": len(starts),
        "sampled_windows": len(details),
        "read_s": round(t_read, 3),
        "feature_ok": feature_ok,
        "cache_note": cache_note,
        "cache_x_match": x_match if cache is not None else None,
        "cache_feat_match": feat_match if cache is not None else None,
        "cache_feat_max_abs_diff": max_feat_diff if cache is not None else None,
        "avg_svd_ms": round(total_svd / len(details) * 1000, 2),
        "avg_feature_ms": round(total_feat / len(details) * 1000, 2),
        "details": details,
    }
    payload["ok"] = feature_ok and (cache is None or (x_match and feat_match))

    print("== 雷达预处理离线回放 ==")
    print(f"session : {session}")
    print(f"frames  : {frames.shape[0]}  windows: {len(starts)}  sampled: {len(details)}")
    print(f"read    : {t_read:.2f}s  SVD avg {payload['avg_svd_ms']}ms  "
          f"feature avg {payload['avg_feature_ms']}ms")
    print(f"feature : {C.F_CHANNELS}x{C.N_CH} float32 finite={feature_ok}")
    if cache_note:
        print(f"cache   : {cache_note}")
    elif cache is not None:
        print(f"cache   : x_match={x_match}  feat_allclose={feat_match}  "
              f"max_abs_diff={max_feat_diff:.3e}")
    print("结果:", "PASS" if payload["ok"] else "FAIL")

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                             encoding="utf-8")
        print(f"JSON: {args.json}")

    return 0 if payload["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
