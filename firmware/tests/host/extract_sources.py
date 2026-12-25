#!/usr/bin/env python3
"""从 firmware/patches 提取主机测试源码（自研模块的 .cpp/.hpp/.h）。

用法：
    python extract_sources.py --dest <目录>
    python extract_sources.py --dest <目录> --patch <补丁文件>

默认提取 `firmware/patches/0003-xinput-and-gamepad-chassis.patch` 里的
gamepad_ctrl / host_watchdog / xinput_parse，并顺序应用其后命中这些文件的补丁。
被 run_host_test.py 和 CMakeLists.txt（configure 阶段）共用。
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

WANTED = (
    "Hiwonder/System/gamepad_ctrl.cpp",
    "Hiwonder/System/gamepad_ctrl.h",
    "Hiwonder/System/host_watchdog.cpp",
    "Hiwonder/System/host_watchdog.h",
    "Hiwonder/USB_HOST/xinput_parse.hpp",
)


def extract_from_patch(patch: Path, dest: Path) -> None:
    text = patch.read_text(encoding="utf-8")
    sections = re.split(r"(?m)^(?=diff --git )", text)
    found: set[str] = set()

    for section in sections:
        match = re.match(r"diff --git a/(.*?) b/(.*?)\r?\n", section)
        if not match:
            continue
        rel = match.group(2)
        if rel not in WANTED:
            continue

        lines = section.splitlines(keepends=True)
        content: list[str] = []
        in_hunk = False
        for line in lines:
            if line.startswith("@@"):
                in_hunk = True
                continue
            if not in_hunk:
                continue
            if line.startswith("+") and not line.startswith("+++ "):
                content.append(line[1:])
            elif line.startswith(" "):
                content.append(line[1:])
            elif line.startswith("\\"):
                continue

        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes("".join(content).encode("utf-8"))
        found.add(rel)

    missing = set(WANTED) - found
    if missing:
        raise SystemExit(f"patch 中缺少文件：{', '.join(sorted(missing))}")


def apply_patch_to_tree(patch: Path, dest: Path) -> None:
    """把补丁里命中 WANTED 文件的改动应用到已提取的源码树（仅普通 unified diff）。"""
    text = patch.read_text(encoding="utf-8")
    for section in re.split(r"(?m)^(?=diff --git )", text):
        match = re.match(r"diff --git a/(.*?) b/(.*?)\r?\n", section)
        if not match:
            continue
        rel = match.group(2)
        target = dest / rel
        if rel not in WANTED or not target.is_file():
            continue
        with target.open("r", encoding="utf-8", newline="") as fh:
            lines = fh.read().splitlines(keepends=True)
        newline = "\r\n" if lines and lines[0].endswith("\r\n") else "\n"
        sec_lines = section.splitlines(keepends=True)
        out: list[str] = []
        pos = 0
        i = 0
        while i < len(sec_lines):
            hunk = re.match(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", sec_lines[i])
            if not hunk:
                i += 1
                continue
            old_start = int(hunk.group(1))
            while pos < old_start - 1:
                out.append(lines[pos])
                pos += 1
            i += 1
            while i < len(sec_lines) and not sec_lines[i].startswith(("@@", "diff --git ")):
                hl = sec_lines[i]
                if hl.startswith("\\"):
                    i += 1
                    continue
                tag, body = hl[:1], hl[1:].rstrip("\r\n")
                if tag == " ":
                    if pos >= len(lines) or lines[pos].rstrip("\r\n") != body:
                        raise SystemExit(f"{patch.name}: 上下文不匹配 {rel}:{pos + 1}")
                    out.append(lines[pos])
                    pos += 1
                elif tag == "-":
                    if pos >= len(lines) or lines[pos].rstrip("\r\n") != body:
                        raise SystemExit(f"{patch.name}: 删除行不匹配 {rel}:{pos + 1}")
                    pos += 1
                elif tag == "+":
                    out.append(body + newline)
                i += 1
        out.extend(lines[pos:])
        with target.open("w", encoding="utf-8", newline="") as fh:
            fh.write("".join(out))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", required=True, help="输出目录")
    parser.add_argument("--patch", default=None, help="0003 补丁路径（默认取仓库里的）")
    args = parser.parse_args()

    here = Path(__file__).resolve().parent
    patch = Path(args.patch) if args.patch else here.parents[1] / "patches" / "0003-xinput-and-gamepad-chassis.patch"
    dest = Path(args.dest)
    if not patch.is_file():
        print(f"缺少补丁：{patch}", file=sys.stderr)
        return 1

    extract_from_patch(patch, dest)
    for later in sorted(patch.parent.glob("*.patch")):
        if later != patch:
            apply_patch_to_tree(later, dest)
    print(f"extracted to {dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
