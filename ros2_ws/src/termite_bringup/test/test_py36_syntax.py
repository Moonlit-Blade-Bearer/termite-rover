#!/usr/bin/env python3
"""Jetson 容器是 Python 3.6：package 源码必须能被 3.6 解析。

CI 的 3.10/3.12 不会暴露 3.9+ 的 `list[int]` / `X | None` /
`from __future__ import annotations`，这里用 feature_version 兜底。
"""
from __future__ import annotations

import ast
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "termite_bringup"


def test_package_parses_as_py36():
    bad = []
    for path in sorted(PACKAGE.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        if "from __future__ import annotations" in text:
            bad.append(f"{path.name}: future annotations")
            continue
        try:
            ast.parse(text, filename=str(path), feature_version=(3, 6))
        except SyntaxError as exc:
            bad.append(f"{path.name}: {exc}")
    assert not bad, "\n".join(bad)
