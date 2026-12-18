#!/usr/bin/env python3
"""在旧版 docs/架构图.png 原图上叠加新增内容，生成 docs/架构图_当前.svg。

保持旧图原有布局/节点/连线不变，仅新增 2026-12 的 Wi-Fi CSI 分支：
- Lenovo LM90 5G MiFi（2.4GHz 热点）
- ESP32-S3 Wi-Fi CSI 节点（USB 串口接入 Jetson）
并清理旧图右上角水印。渲染 PNG 可用 Edge/Playwright 打开 SVG 后截图。
"""
import base64
from pathlib import Path

W, H = 1252, 575
FONT = "Microsoft YaHei, Segoe UI, sans-serif"
ARROW_COLOR = "#666666"


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def text(x, y, s, size=11, color="#333333", weight="400",
         anchor="start") -> str:
    return (
        f'<text x="{x}" y="{y}" font-family="{FONT}" font-size="{size}" '
        f'fill="{color}" font-weight="{weight}" text-anchor="{anchor}">'
        f"{esc(s)}</text>"
    )


def node_box(x, y, w, h, line1, line2, font1=11, font2=9.2) -> str:
    return "\n".join([
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" '
        f'fill="#FFFFFF" stroke="#E3E3E3" stroke-width="1.2"/>',
        text(x + w / 2, y + 15, line1, font1, "#222222", anchor="middle"),
        text(x + w / 2, y + 30, line2, font2, "#666666", anchor="middle"),
    ])


def build_svg() -> str:
    old_png = Path(__file__).resolve().parent.parent / "docs" / "架构图.png"
    b64 = base64.b64encode(old_png.read_bytes()).decode("ascii")
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
        f'viewBox="0 0 {W} {H}" font-family="{FONT}">',
        '<defs>',
        f'<marker id="arrow" viewBox="0 0 10 10" refX="8.5" refY="5" '
        f'markerWidth="6" markerHeight="6" orient="auto-start-reverse">'
        f'<path d="M 0 0 L 10 5 L 0 10 z" fill="{ARROW_COLOR}"/></marker>',
        '</defs>',
        # 原图原样作为底图
        f'<image href="data:image/png;base64,{b64}" x="0" y="0" '
        f'width="{W}" height="{H}"/>',
        # 清理旧图右上角水印（保留原集群边框线）
        '<rect x="1150" y="68" width="102" height="56" fill="#FFFFFF"/>',
        '<line x1="1150" y1="79" x2="1252" y2="79" stroke="#E8E8E8" '
        'stroke-width="1"/>',
    ]

    # ============ 新增：Wi-Fi CSI 感知集群（旧图左下空白区） ============
    out.extend([
        '<rect x="8" y="376" width="400" height="185" rx="6" fill="none" '
        'stroke="#E6E6E6" stroke-width="1.2"/>',
        text(18, 392, "Wi-Fi CSI 感知（当前新增）", 11.2, "#333333", "700"),
    ])
    # LM90
    out.append(node_box(
        22, 404, 372, 38,
        "Lenovo LM90 5G MiFi（2.4GHz 热点）",
        "DHCP + mDNS · 网关 TCP :80 叩门 → ipmonitor 终端列表可见",
    ))
    # LM90 <-> ESP32-S3
    out.append(
        f'<line x1="208" y1="442" x2="208" y2="468" stroke="{ARROW_COLOR}" '
        f'stroke-width="1.1" marker-start="url(#arrow)" marker-end="url(#arrow)"/>'
    )
    out.append(text(216, 458, "2.4GHz Wi-Fi / DHCP + mDNS",
                    9.2, "#555555"))
    # ESP32-S3
    out.append(node_box(
        22, 468, 372, 38,
        "ESP32-S3 Wi-Fi CSI 节点（192 子载波，50Hz）",
        "USB 串口 /dev/esp32_csi · 二进制帧 921600 + CRC16",
    ))
    # 预留说明
    out.append(text(
        18, 528,
        "PPT 目标：ESP32-C5 双频（2.4/5GHz）——C5 板坏暂缓",
        9.2, "#777777",
    ))
    out.append(text(
        18, 542,
        "现用 ESP32-S3 2.4GHz 完成全链路、2h 浸泡与离线分析",
        9.2, "#777777",
    ))

    # ============ 新增连线：CSI 节点 / LM90 -> Jetson 大脑 ============
    # LM90 -> Jetson wlan0（2.4G Wi-Fi）
    out.append(
        f'<path d="M 394,423 L 430,423 L 430,350" fill="none" '
        f'stroke="{ARROW_COLOR}" stroke-width="1.1" marker-end="url(#arrow)"/>'
    )
    out.append(text(
        458, 392, "Jetson wlan0：2.4G Wi-Fi / UDP 5000 触发",
        9.8, "#333333",
    ))
    # ESP32-S3 -> Jetson USB 串口 CSI
    out.append(
        f'<path d="M 394,487 L 450,487 L 450,350" fill="none" '
        f'stroke="{ARROW_COLOR}" stroke-width="1.1" marker-end="url(#arrow)"/>'
    )
    out.append(text(
        458, 455, "ESP32-S3 → USB 串口 CSI（≈50Hz）",
        9.8, "#333333",
    ))
    out.append(text(
        458, 469, "→ /wifi/csi · fusion_grid 10Hz · 雷达 2.56s 窗对齐",
        9.2, "#666666",
    ))

    out.append("</svg>")
    return "\n".join(out)


def main() -> None:
    repo = Path(__file__).resolve().parent.parent
    out_path = repo / "docs" / "架构图_当前.svg"
    out_path.write_text(build_svg(), encoding="utf-8")
    print("wrote", out_path)


if __name__ == "__main__":
    main()
