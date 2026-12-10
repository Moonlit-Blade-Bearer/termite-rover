#!/usr/bin/env python3
"""在 PC 上编译并运行 gamepad_ctrl 的主机测试。

源码不依赖本地固件目录：直接从 firmware/patches/0003-*.patch 里提取
gamepad_ctrl.c / gamepad_ctrl.h，再用主机 gcc 编译。

用法：
    python firmware/tests/host/run_host_test.py
    python firmware/tests/host/run_host_test.py --keep
    CC=gcc python firmware/tests/host/run_host_test.py
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PATCH = ROOT / "firmware" / "patches" / "0003-xinput-and-gamepad-chassis.patch"

WANTED = (
    "Hiwonder/System/gamepad_ctrl.c",
    "Hiwonder/System/gamepad_ctrl.h",
)

CASES = (
    "no_frames",
    "forward",
    "backward",
    "turn_left",
    "turn_right",
    "diag_b",
    "diag_h",
    "diag_d",
    "diag_f",
    "deadzone",
    "deadman",
    "release_timeout",
    "link_loss",
    "speed_set",
    "speed_down_clamp",
    "speed_up_clamp",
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


def find_cc() -> str:
    env = os.environ.get("CC")
    if env:
        return env
    for name in ("gcc", "cc"):
        path = shutil.which(name)
        if path:
            return path
    for candidate in (
        r"D:\MSYS2\ucrt64\bin\gcc.exe",
        r"C:\msys64\ucrt64\bin\gcc.exe",
    ):
        if Path(candidate).is_file():
            return candidate
    raise SystemExit("找不到 gcc：请安装 gcc 或设置环境变量 CC")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--keep", action="store_true", help="保留临时编译目录")
    parser.add_argument("--list", action="store_true", help="列出用例")
    args = parser.parse_args()

    if args.list:
        print("\n".join(CASES))
        return 0

    if not PATCH.is_file():
        print(f"缺少补丁：{PATCH}")
        return 1

    if os.name == "nt":
        base = Path(r"C:\Windows\Temp\opencode")
        base.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="gamepad_host_", dir=str(base)))
    else:
        work = Path(tempfile.mkdtemp(prefix="gamepad_host_"))

    try:
        extract_from_patch(PATCH, work)

        cc = find_cc()
        exe = work / ("test_gamepad_ctrl.exe" if os.name == "nt" else "test_gamepad_ctrl")
        cmd = [
            cc,
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-O1",
            "-g",
            "-I",
            str(HERE / "stubs"),
            "-I",
            str(work / "Hiwonder" / "System"),
            "-o",
            str(exe),
            str(HERE / "test_gamepad_ctrl.c"),
            str(work / "Hiwonder" / "System" / "gamepad_ctrl.c"),
        ]
        print("compile:", " ".join(cmd))
        env = os.environ.copy()
        if os.name == "nt":
            # gcc 的临时 .o 不能落在带中文的 %TEMP% 下
            tmp = r"C:\Windows\Temp\opencode"
            env.update(TMPDIR=tmp, TMP=tmp, TEMP=tmp)
        build = subprocess.run(cmd, capture_output=True, text=True,
                               encoding="utf-8", errors="replace", env=env)
        if build.returncode != 0:
            print(build.stdout)
            print(build.stderr)
            return 1
        if build.stderr.strip():
            print(build.stderr)

        failed: list[str] = []
        for case in CASES:
            result = subprocess.run(
                [str(exe), case],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            output = (result.stdout or "").strip()
            print(output or f"FAIL: {case} (no output)")
            if result.returncode != 0:
                failed.append(case)
                if result.stderr.strip():
                    print(result.stderr)

        print()
        if failed:
            print(f"{len(failed)} / {len(CASES)} 失败：{', '.join(failed)}")
            return 1
        print(f"all {len(CASES)} cases passed")
        return 0
    finally:
        if args.keep:
            print(f"work dir: {work}")
        else:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
