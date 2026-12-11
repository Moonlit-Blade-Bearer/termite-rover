#!/usr/bin/env python3
"""数据集划分审计：确认 split.json 是会话级、无泄漏、与 all_meta 一致。

检查：
1. train/val/test 两两无交集；
2. split 并集 == all_meta 的 744 个会话；
3. all_meta 每个会话的 split_code 与 split.json 一致；
4. 不在 split 的会话必须是空 raw / invalid，且 manifest 标 exclude；
5. 各 split 的窗口总数、正样本率、木种/厚度/湿度/地点分布。

用法：
    python scripts/audit_dataset_split.py --root "E:\\白蚁\\白蚁数据集"
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

import numpy as np


def load_manifest(path: Path) -> dict[str, dict]:
    rows = list(csv.DictReader(path.open("r", encoding="utf-8-sig", newline="")))
    return {r["session_rel"]: r for r in rows}


def norm_thickness(value: str) -> str:
    try:
        return f"{float(value):g}"
    except (TypeError, ValueError):
        return str(value)


def counter_dict(rows: list[dict], key: str) -> dict[str, int]:
    return dict(sorted(Counter(r[key] for r in rows).items(), key=lambda kv: str(kv[0])))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=Path(r"E:\白蚁\白蚁数据集"))
    ap.add_argument("--out", type=Path, default=None,
                    help="JSON 输出；默认 <root>/out/dataset_split_audit.json")
    args = ap.parse_args()

    root = args.root
    out_path = args.out or (root / "out" / "dataset_split_audit.json")
    split = json.loads((root / "split.json").read_text(encoding="utf-8"))
    meta = np.load(root / "out" / "all_meta.npz", allow_pickle=True)
    manifest = load_manifest(root / "manifest.csv")

    names = ("train", "val", "test")
    codes = {"train": 1, "val": 2, "test": 3}
    sets = {name: set(split.get(name, [])) for name in names}
    union = set().union(*sets.values())

    rels = json.loads(str(meta["session_rel_json"]))
    session_codes = meta["session_split_code"].astype(int).tolist()
    window_counts = meta["session_slot_counts"].astype(int).tolist()
    code_of_rel = {rel: int(code) for rel, code in zip(rels, session_codes)}

    checks: dict[str, object] = {}
    warnings: list[str] = []

    # 1) 两两交集
    overlaps = {
        "train_val": sorted(sets["train"] & sets["val"]),
        "train_test": sorted(sets["train"] & sets["test"]),
        "val_test": sorted(sets["val"] & sets["test"]),
    }
    checks["overlaps"] = overlaps
    checks["overlap_count"] = sum(len(v) for v in overlaps.values())

    # 2) split 并集 vs all_meta
    checks["split_counts"] = {name: len(sets[name]) for name in names}
    checks["split_union"] = len(union)
    checks["all_meta_sessions"] = len(rels)
    checks["all_meta_equals_split"] = set(rels) == union
    checks["split_missing_in_meta"] = sorted(union - set(rels))
    checks["meta_missing_in_split"] = sorted(set(rels) - union)

    # 3) 每会话 split_code 一致性
    mismatches = []
    for name in names:
        for rel in sets[name]:
            actual = code_of_rel.get(rel)
            if actual != codes[name]:
                mismatches.append({"session_rel": rel, "expected": codes[name], "actual": actual})
    checks["split_code_mismatches"] = mismatches
    checks["split_code_mismatch_count"] = len(mismatches)

    # 4) 不在 split 的会话
    extra = sorted(set(manifest) - union)
    checks["not_in_split"] = [
        {
            "session_rel": rel,
            "status": manifest[rel]["status"],
            "exclude": manifest[rel]["exclude"],
        }
        for rel in extra
    ]
    bad_extra = [
        e for e in checks["not_in_split"]
        if e["status"] != "empty_raw" or str(e["exclude"]) != "1"
    ]
    checks["bad_extra"] = bad_extra

    # 5) 窗口数与分布
    window_totals = {}
    for name in names:
        window_totals[name] = sum(
            window_counts[i] for i, rel in enumerate(rels) if code_of_rel.get(rel) == codes[name]
        )
    checks["window_totals"] = window_totals
    checks["window_counts_min"] = min(window_counts)
    checks["window_counts_max"] = max(window_counts)
    checks["window_counts_unique"] = sorted(set(window_counts))
    checks["windows_per_session_meta"] = split.get("windows_per_session")
    if split.get("windows_per_session") != max(window_counts):
        warnings.append(
            "split.json windows_per_session=%s 与实际每会话窗口数 %s 不一致（旧 4 窗基线遗留，不影响会话级划分）"
            % (split.get("windows_per_session"), sorted(set(window_counts)))
        )

    # 分布
    balance: dict[str, dict[str, dict[str, int]]] = {}
    for name in names:
        rows = [manifest[rel] for rel in sets[name] if rel in manifest]
        balance[name] = {
            "group": counter_dict(rows, "group"),
            "wood": counter_dict(rows, "wood"),
            "thickness_mm": counter_dict(
                [{"thickness_mm": norm_thickness(r["thickness_mm"])} for r in rows],
                "thickness_mm",
            ),
            "moisture": counter_dict(rows, "moisture"),
            "location": counter_dict(rows, "location"),
        }
    checks["balance"] = balance

    # 正样本率
    checks["termite_rate"] = {
        name: round(
            sum(int(manifest[rel]["termite_present"]) for rel in sets[name]
                if rel in manifest) / max(len(sets[name]), 1), 4)
        for name in names
    }

    # T9.4 文档数字
    checks["expected_window_totals"] = {"train": 122401, "val": 26545, "test": 25846}
    checks["window_totals_match_docs"] = window_totals == checks["expected_window_totals"]

    ok = (
        checks["overlap_count"] == 0
        and checks["all_meta_equals_split"]
        and checks["split_code_mismatch_count"] == 0
        and not checks["split_missing_in_meta"]
        and not checks["meta_missing_in_split"]
        and not bad_extra
    )
    checks["ok"] = ok
    checks["warnings"] = warnings

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(checks, ensure_ascii=False, indent=2), encoding="utf-8")

    print("== 数据集划分审计 ==")
    print("split 会话:", checks["split_counts"], "并集", checks["split_union"])
    print("两两重叠:", checks["overlap_count"])
    print("all_meta = split:", checks["all_meta_equals_split"], "会话", checks["all_meta_sessions"])
    print("split_code 不一致:", checks["split_code_mismatch_count"])
    print("不在 split 的会话:", len(checks["not_in_split"]), "异常:", len(bad_extra))
    print("窗口总数:", window_totals, "与 T9.4 文档一致:", checks["window_totals_match_docs"])
    print("每会话窗口数:", checks["window_counts_unique"])
    print("正样本率:", checks["termite_rate"])
    for w in warnings:
        print("WARN:", w)
    print("JSON:", out_path)
    print("结果:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
