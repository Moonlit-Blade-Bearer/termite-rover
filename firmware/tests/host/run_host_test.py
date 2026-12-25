#!/usr/bin/env python3
"""在 PC 上编译并运行固件逻辑的主机测试。

源码不依赖本地固件目录：直接从 firmware/patches/0003-*.patch 里提取
gamepad_ctrl / xinput_parse / host_watchdog，再应用其后命中这些文件的补丁
（如 0005 的 USB 断开停车钩子）；packet_handle 用 fixtures；
CAN 编解码与 bxCAN 配置直接用 firmware/tests/host/can_codec/ 的源码。

用法：
    python firmware/tests/host/run_host_test.py
    python firmware/tests/host/run_host_test.py --suite gamepad
    python firmware/tests/host/run_host_test.py --suite xinput --keep
    python firmware/tests/host/run_host_test.py --suite can
    python firmware/tests/host/run_host_test.py --suite bxcan
    python firmware/tests/host/run_host_test.py --analyze
    python firmware/tests/host/run_host_test.py --sanitize   # Linux/CI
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
PACKET_FIXTURE = HERE / "fixtures" / "packet_handle.c"
PACKET_LOCAL = ROOT / "firmware" / "rrc-m4-src" / "Hiwonder" / "System" / "packet_handle.c"
CAN_DIR = HERE / "can_codec"
FIRMWARE_CAN_DIR = ROOT / "firmware" / "rrc-m4-src" / "Hiwonder" / "Peripherals"
CAN_FILES = (
    "can_protocol.c", "can_protocol.h",
    "can_bxcan.c", "can_bxcan.h",
    "can_node.c", "can_node.h",
)


def check_can_mirror() -> list[str]:
    """本地有固件树时，检查 host 副本与固件副本一致；CI 没有固件树则跳过。"""
    if not FIRMWARE_CAN_DIR.is_dir():
        return []
    bad: list[str] = []
    for name in CAN_FILES:
        host = CAN_DIR / name
        firmware = FIRMWARE_CAN_DIR / name
        if not firmware.is_file():
            bad.append(f"{name}: 固件树缺少")
        elif host.read_bytes() != firmware.read_bytes():
            bad.append(f"{name}: 两边内容不同")
    return bad

WANTED = (
    "Hiwonder/System/gamepad_ctrl.cpp",
    "Hiwonder/System/gamepad_ctrl.h",
    "Hiwonder/System/host_watchdog.cpp",
    "Hiwonder/System/host_watchdog.h",
    "Hiwonder/USB_HOST/xinput_parse.hpp",
)

GAMEPAD_CASES = (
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
    "usb_disconnect",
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


def find_cxx() -> str:
    env = os.environ.get("CXX")
    if env:
        return env
    for name in ("g++", "c++"):
        path = shutil.which(name)
        if path:
            return path
    for candidate in (
        r"D:\MSYS2\ucrt64\bin\g++.exe",
        r"C:\msys64\ucrt64\bin\g++.exe",
    ):
        if Path(candidate).is_file():
            return candidate
    raise SystemExit("找不到 g++：请安装 g++ 或设置环境变量 CXX")


def pick_tool(files: list[Path]) -> tuple[str, bool]:
    if any(f.suffix in (".cpp", ".hpp") for f in files):
        return find_cxx(), True
    return find_cc(), False


def build(cc: str, work: Path, name: str, test_file: Path,
          sources: list[Path], includes: list[Path], env: dict[str, str],
          sanitize: bool = False) -> Path | None:
    cc, is_cxx = pick_tool([test_file] + sources)
    std = "-std=c++14" if is_cxx else "-std=c11"
    exe = work / (f"{name}.exe" if os.name == "nt" else name)
    cmd = [cc, std, "-Wall", "-Wextra", "-O1", "-g", "-pipe"]
    if sanitize:
        # alignment 关掉：厂商 packet_handle.c 用 packed 结构体，UBSan alignment
        # 在 x86 上会报一堆非真实问题；ASan + 其余 UB 仍然开启。
        cmd.extend([
            "-fsanitize=address,undefined",
            "-fno-sanitize=alignment",
            "-fno-omit-frame-pointer",
        ])
    for include in includes:
        cmd.extend(["-I", str(include)])
    cmd.extend(["-o", str(exe), str(test_file)])
    cmd.extend(str(source) for source in sources)

    print(f"\n[{name}] compile:", " ".join(cmd))
    result = subprocess.run(cmd, capture_output=True, text=True,
                            encoding="utf-8", errors="replace", env=env)
    if result.stdout.strip():
        print(result.stdout.strip())
    if result.stderr.strip():
        print(result.stderr.strip())
    if result.returncode != 0:
        return None
    return exe


def run_gamepad(exe: Path) -> list[str]:
    failed: list[str] = []
    for case in GAMEPAD_CASES:
        result = subprocess.run(
            [str(exe), case], capture_output=True, text=True,
            encoding="utf-8", errors="replace",
        )
        print((result.stdout or "").strip() or f"FAIL: {case} (no output)")
        if result.returncode != 0:
            failed.append(case)
            if result.stderr.strip():
                print(result.stderr.strip())
    return failed


def run_xinput(exe: Path) -> list[str]:
    failed: list[str] = []

    result = subprocess.run(
        [str(exe)], capture_output=True, text=True,
        encoding="utf-8", errors="replace",
    )
    print((result.stdout or "").strip() or "FAIL: xinput (no output)")
    if result.returncode != 0:
        if result.stderr.strip():
            print(result.stderr.strip())
        failed.append("xinput_parse")

    fuzz = subprocess.run(
        [str(exe), "fuzz", "200000"], capture_output=True, text=True,
        encoding="utf-8", errors="replace",
    )
    print((fuzz.stdout or "").strip() or "FAIL: xinput fuzz (no output)")
    if fuzz.returncode != 0:
        if fuzz.stderr.strip():
            print(fuzz.stderr.strip())
        failed.append("xinput_parse(fuzz)")

    return failed


def run_watchdog(exe: Path) -> list[str]:
    result = subprocess.run(
        [str(exe)], capture_output=True, text=True,
        encoding="utf-8", errors="replace",
    )
    print((result.stdout or "").strip() or "FAIL: watchdog (no output)")
    if result.returncode != 0:
        if result.stderr.strip():
            print(result.stderr.strip())
        return ["host_watchdog"]
    return []


def run_packet(exe: Path) -> list[str]:
    failed: list[str] = []

    result = subprocess.run(
        [str(exe)], capture_output=True, text=True,
        encoding="utf-8", errors="replace",
    )
    print((result.stdout or "").strip() or "FAIL: packet (no output)")
    if result.returncode != 0:
        if result.stderr.strip():
            print(result.stderr.strip())
        failed.append("packet_handle")

    fuzz = subprocess.run(
        [str(exe), "fuzz", "200000"], capture_output=True, text=True,
        encoding="utf-8", errors="replace",
    )
    print((fuzz.stdout or "").strip() or "FAIL: packet fuzz (no output)")
    if fuzz.returncode != 0:
        if fuzz.stderr.strip():
            print(fuzz.stderr.strip())
        failed.append("packet_handle(fuzz)")

    return failed


def run_can(exe: Path) -> list[str]:
    failed: list[str] = []

    result = subprocess.run(
        [str(exe)], capture_output=True, text=True,
        encoding="utf-8", errors="replace",
    )
    print((result.stdout or "").strip() or "FAIL: can_protocol (no output)")
    if result.returncode != 0:
        if result.stderr.strip():
            print(result.stderr.strip())
        failed.append("can_protocol")

    fuzz = subprocess.run(
        [str(exe), "fuzz", "200000"], capture_output=True, text=True,
        encoding="utf-8", errors="replace",
    )
    print((fuzz.stdout or "").strip() or "FAIL: can_protocol fuzz (no output)")
    if fuzz.returncode != 0:
        if fuzz.stderr.strip():
            print(fuzz.stderr.strip())
        failed.append("can_protocol(fuzz)")

    return failed


def run_can_node(exe: Path) -> list[str]:
    result = subprocess.run(
        [str(exe)], capture_output=True, text=True,
        encoding="utf-8", errors="replace",
    )
    print((result.stdout or "").strip() or "FAIL: can_node (no output)")
    if result.returncode != 0:
        if result.stderr.strip():
            print(result.stderr.strip())
        return ["can_node"]
    return []


def run_bxcan(exe: Path) -> list[str]:
    result = subprocess.run(
        [str(exe)], capture_output=True, text=True,
        encoding="utf-8", errors="replace",
    )
    print((result.stdout or "").strip() or "FAIL: can_bxcan (no output)")
    if result.returncode != 0:
        if result.stderr.strip():
            print(result.stderr.strip())
        return ["can_bxcan"]
    return []


def analyze(cc: str, work: Path, env: dict[str, str]) -> list[str]:
    """用 gcc -fanalyzer 扫一遍主机侧源码；有 warning 就算失败。"""
    jobs = (
        ("gamepad_ctrl", work / "Hiwonder" / "System" / "gamepad_ctrl.cpp",
         (HERE / "stubs", work / "Hiwonder" / "System")),
        ("xinput_parse", work / "Hiwonder" / "USB_HOST" / "xinput_parse.hpp",
         (HERE / "stubs", work / "Hiwonder" / "USB_HOST")),
        ("host_watchdog", work / "Hiwonder" / "System" / "host_watchdog.cpp",
         (HERE / "stubs", work / "Hiwonder" / "System")),
        ("packet_handle", PACKET_FIXTURE, (HERE / "stubs" / "packet",)),
        ("can_protocol", CAN_DIR / "can_protocol.c", (CAN_DIR,)),
        ("can_bxcan", CAN_DIR / "can_bxcan.c", (CAN_DIR,)),
        ("can_node", CAN_DIR / "can_node.c", (CAN_DIR,)),
    )
    failed: list[str] = []
    for name, source, includes in jobs:
        cc, is_cxx = pick_tool([source])
        std = "-std=c++14" if is_cxx else "-std=c11"
        cmd = [
            cc, std, "-Wall", "-Wextra", "-fanalyzer", "-O0", "-pipe", "-c",
            str(source), "-o", str(work / f"analyze_{name}.o"),
        ]
        for include in includes:
            cmd.extend(["-I", str(include)])
        print(f"\n[analyze] {name}")
        result = subprocess.run(
            cmd, capture_output=True, text=True,
            encoding="utf-8", errors="replace", env=env,
        )
        output = ((result.stdout or "") + (result.stderr or "")).strip()
        if output:
            print(output)
        if result.returncode != 0 or "warning:" in output:
            failed.append(f"analyze({name})")
        else:
            print(f"[analyze] {name}: OK")
    return failed


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--suite", choices=("all", "gamepad", "xinput", "watchdog", "packet", "can", "can_node", "bxcan"),
                        default="all")
    parser.add_argument("--keep", action="store_true", help="保留临时编译目录")
    parser.add_argument("--analyze", action="store_true", help="用 gcc -fanalyzer 做静态分析")
    parser.add_argument("--sanitize", action="store_true",
                        help="用 -fsanitize=address,undefined 编译（Linux/CI）")
    parser.add_argument("--list", action="store_true", help="列出用例")
    args = parser.parse_args()

    if args.list:
        print("gamepad:", ", ".join(GAMEPAD_CASES))
        print("xinput: xinput_parse (9 groups) + fuzz (200k)")
        print("watchdog: host_watchdog (8 cases)")
        print("packet: packet_handle bounds (18 cases) + fuzz (200k)")
        print("can: can_protocol v1.0 (10 groups) + fuzz (200k)")
        print("can_node: heartbeat/command/ACK/params/events (8 groups)")
        print("bxcan: 500k timing + standard-ID filters (5 groups)")
        print("analyze: gcc -fanalyzer on gamepad/xinput/watchdog/packet/can/can_node/bxcan")
        print("sanitize: ASan/UBSan build (Linux/CI)")
        return 0

    if not PATCH.is_file():
        print(f"缺少补丁：{PATCH}")
        return 1

    mirror = check_can_mirror()
    if mirror:
        print("CAN host 副本与固件树不一致：")
        for item in mirror:
            print(f"  - {item}")
        print("请同步 firmware/tests/host/can_codec/ 与 Hiwonder/Peripherals/")
        return 1

    if os.name == "nt":
        base = Path(r"C:\Windows\Temp\opencode")
        base.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="firmware_host_", dir=str(base)))
    else:
        work = Path(tempfile.mkdtemp(prefix="firmware_host_"))

    try:
        extract_from_patch(PATCH, work)
        for later in sorted(PATCH.parent.glob("*.patch")):
            if later != PATCH:
                apply_patch_to_tree(later, work)
        cc = find_cc()

        env = os.environ.copy()
        if os.name == "nt":
            # gcc 的临时 .s/.o 不能落在带中文的 %TEMP% 下；
            # 放到本次 work 目录里，避免和别的编译/清理撞车。
            tmp = work / "tmp"
            tmp.mkdir(parents=True, exist_ok=True)
            env.update(TMPDIR=str(tmp), TMP=str(tmp), TEMP=str(tmp))

        failed: list[str] = []

        if args.suite in ("all", "gamepad"):
            exe = build(
                cc, work, "test_gamepad_ctrl",
                HERE / "test_gamepad_ctrl.cpp",
                [work / "Hiwonder" / "System" / "gamepad_ctrl.cpp"],
                [HERE / "stubs", work / "Hiwonder" / "System"],
                env, sanitize=args.sanitize,
            )
            if exe is None:
                failed.append("gamepad(compile)")
            else:
                failed.extend(run_gamepad(exe))

        if args.suite in ("all", "xinput"):
            exe = build(
                cc, work, "test_xinput_parse",
                HERE / "test_xinput_parse.cpp",
                [work / "Hiwonder" / "USB_HOST" / "xinput_parse.hpp"],
                [HERE / "stubs", work / "Hiwonder" / "USB_HOST"],
                env, sanitize=args.sanitize,
            )
            if exe is None:
                failed.append("xinput(compile)")
            else:
                failed.extend(run_xinput(exe))

        if args.suite in ("all", "watchdog"):
            exe = build(
                cc, work, "test_host_watchdog",
                HERE / "test_host_watchdog.cpp",
                [work / "Hiwonder" / "System" / "host_watchdog.cpp"],
                [work / "Hiwonder" / "System"],
                env, sanitize=args.sanitize,
            )
            if exe is None:
                failed.append("watchdog(compile)")
            else:
                failed.extend(run_watchdog(exe))

        if args.suite in ("all", "packet"):
            source: Path | None = PACKET_FIXTURE
            if PACKET_LOCAL.is_file():
                if PACKET_LOCAL.read_bytes() != PACKET_FIXTURE.read_bytes():
                    print("\n[packet] fixture 与本地 packet_handle.c 不一致")
                    print(f"  本地: {PACKET_LOCAL}")
                    print(f"  基准: {PACKET_FIXTURE}")
                    print("  请把本地文件复制到 fixtures/ 后重跑")
                    failed.append("packet(fixture-out-of-date)")
                    source = None
                else:
                    source = PACKET_LOCAL
            if source is None:
                pass
            elif not source.is_file():
                print(f"\n[packet] 缺少 {source}，跳过")
            else:
                # 复制到工作目录，避免编译器优先找到源文件同目录的真实 global.h
                packet_src = work / "packet_handle.c"
                shutil.copyfile(source, packet_src)
                exe = build(
                    cc, work, "test_packet_handle",
                    HERE / "test_packet_handle.c",
                    [packet_src],
                    [HERE / "stubs" / "packet"],
                    env, sanitize=args.sanitize,
                )
                if exe is None:
                    failed.append("packet(compile)")
                else:
                    failed.extend(run_packet(exe))

        if args.suite in ("all", "can"):
            exe = build(
                cc, work, "test_can_protocol",
                HERE / "test_can_protocol.c",
                [CAN_DIR / "can_protocol.c"],
                [CAN_DIR],
                env, sanitize=args.sanitize,
            )
            if exe is None:
                failed.append("can(compile)")
            else:
                failed.extend(run_can(exe))

        if args.suite in ("all", "can_node"):
            exe = build(
                cc, work, "test_can_node",
                HERE / "test_can_node.c",
                [CAN_DIR / "can_node.c", CAN_DIR / "can_protocol.c"],
                [CAN_DIR],
                env, sanitize=args.sanitize,
            )
            if exe is None:
                failed.append("can_node(compile)")
            else:
                failed.extend(run_can_node(exe))

        if args.suite in ("all", "bxcan"):
            exe = build(
                cc, work, "test_can_bxcan",
                HERE / "test_can_bxcan.c",
                [CAN_DIR / "can_bxcan.c", CAN_DIR / "can_protocol.c"],
                [CAN_DIR],
                env, sanitize=args.sanitize,
            )
            if exe is None:
                failed.append("bxcan(compile)")
            else:
                failed.extend(run_bxcan(exe))

        if args.analyze:
            failed.extend(analyze(cc, work, env))

        print()
        if failed:
            print(f"失败：{', '.join(failed)}")
            return 1
        print("all host tests passed")
        return 0
    finally:
        if args.keep:
            print(f"work dir: {work}")
        else:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
