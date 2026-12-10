#!/usr/bin/env python3
"""解析 Keil/armlink .map，输出 Flash/RAM 占用与 Top 符号。

用法：
    python scripts/analyze_keil_map.py firmware/rrc-m4-src/MDK-ARM/RosRobotControllerM4/RosRobotControllerM4.map
    python scripts/analyze_keil_map.py <map> --top 20
"""
from __future__ import annotations

import argparse
import re
from dataclasses import dataclass, field
from pathlib import Path

REGION_RE = re.compile(
    r"Execution Region (\S+) \(Exec base: (0x[0-9A-Fa-f]+), "
    r"Load base: (0x[0-9A-Fa-f]+), Size: (0x[0-9A-Fa-f]+), Max: (0x[0-9A-Fa-f]+)"
)
ROW_RE = re.compile(
    r"^\s*(0x[0-9A-Fa-f]+)\s+(?:0x[0-9A-Fa-f]+|-)\s+(0x[0-9A-Fa-f]+)\s+"
    r"(\w+)\s+(\w+)\s+(\d+)\s+(\S+)\s+(.*)$"
)
TOTAL_RW_RE = re.compile(r"Total RW\s+Size.*?(\d+)\s+\(")
TOTAL_ROM_RE = re.compile(r"Total ROM Size.*?(\d+)\s+\(")


@dataclass
class Section:
    addr: int
    size: int
    name: str
    obj: str


@dataclass
class Region:
    name: str
    base: int
    size: int
    max_size: int
    sections: list[Section] = field(default_factory=list)


def parse(path: Path) -> tuple[list[Region], int | None, int | None]:
    regions: list[Region] = []
    current: Region | None = None
    total_rw = None
    total_rom = None

    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = REGION_RE.search(line)
        if m:
            current = Region(
                name=m.group(1),
                base=int(m.group(2), 16),
                size=int(m.group(4), 16),
                max_size=int(m.group(5), 16),
            )
            regions.append(current)
            continue

        if line.startswith("Image component sizes"):
            current = None

        if current is not None:
            row = ROW_RE.match(line)
            if row:
                current.sections.append(
                    Section(
                        addr=int(row.group(1), 16),
                        size=int(row.group(2), 16),
                        name=row.group(6),
                        obj=row.group(7).strip(),
                    )
                )

        if total_rw is None:
            m = TOTAL_RW_RE.search(line)
            if m:
                total_rw = int(m.group(1))
        if total_rom is None:
            m = TOTAL_ROM_RE.search(line)
            if m:
                total_rom = int(m.group(1))

    return regions, total_rw, total_rom


def fmt_bytes(n: int) -> str:
    return f"{n:,} B ({n / 1024:.2f} KB)"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("map_file", type=Path)
    parser.add_argument("--top", type=int, default=15)
    args = parser.parse_args()

    regions, total_rw, total_rom = parse(args.map_file)

    print(f"map: {args.map_file}")
    if total_rw is not None:
        print(f"Total RW  (RW Data + ZI): {fmt_bytes(total_rw)}")
    if total_rom is not None:
        print(f"Total ROM (Code + RO + RW): {fmt_bytes(total_rom)}")

    for region in regions:
        used = region.size
        max_size = region.max_size
        pct = (used / max_size * 100.0) if max_size else 0.0
        free = max_size - used
        print(
            f"\n{region.name}: base=0x{region.base:08X} "
            f"used={fmt_bytes(used)} max={fmt_bytes(max_size)} "
            f"({pct:.1f}%), free={fmt_bytes(free)}"
        )

        top = sorted(region.sections, key=lambda s: s.size, reverse=True)[: args.top]
        print(f"  Top {len(top)} sections:")
        for section in top:
            print(
                f"    0x{section.addr:08X}  {section.size:>7} B  "
                f"{section.name:<32} {section.obj}"
            )

    # 关键符号
    print("\n关键符号：")
    keys = ("ucHeap", "HEAP", "STACK", "_acUpBuffer", "_SEGGER_RTT")
    for region in regions:
        for section in region.sections:
            if any(k in section.name for k in keys):
                print(
                    f"  {section.name:<28} {section.size:>7} B  "
                    f"0x{section.addr:08X}  {region.name}"
                )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
