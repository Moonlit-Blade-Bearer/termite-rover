#!/usr/bin/env python3
"""生成当前系统架构图 SVG（docs/架构图_当前.svg）。

基于原 docs/架构图.png，补充 2026-12-18 当前实际接入链路：
- ESP32-S3 Wi-Fi CSI 节点 + LM90 5G MiFi（2.4GHz、DHCP/mDNS、网关 TCP 叩门）
- Jetson 容器软件栈 / Foxglove 只读桥 / 健康看门狗
- 标注 PPT 目标 ESP32-C5 双频、超声波、CAN、机械臂等预留/后期模块
渲染 PNG 可用 Edge/Playwright 打开 SVG 后截图。
"""
from pathlib import Path

W, H = 1800, 920
FONT = "Microsoft YaHei, Segoe UI, sans-serif"

# 调色
INK = "#0F172A"
MUTED = "#475569"
SUBTLE = "#64748B"
BRAIN = "#EFF6FF"
BRAIN_STROKE = "#2563EB"
BRAIN_TITLE = "#1D4ED8"
CHIP_STROKE = "#93C5FD"
CHIP_TITLE = "#1E3A8A"

PALETTE = [
    "#2563EB", "#7C3AED", "#EA580C", "#059669", "#0D9488",
    "#D97706", "#DC2626", "#9333EA", "#64748B", "#94A3B8",
    "#0E7490",
]


def esc(s: str) -> str:
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def text(x, y, s, size=12.5, color=MUTED, weight="400",
         anchor="start", family=FONT) -> str:
    return (
        f'<text x="{x}" y="{y}" font-family="{family}" font-size="{size}" '
        f'fill="{color}" font-weight="{weight}" text-anchor="{anchor}">'
        f"{esc(s)}</text>"
    )


def box(x, y, w, h, title, lines, fill="#FFFFFF", stroke="#94A3B8",
        title_color=INK, body_color=MUTED, title_size=16.5,
        body_size=12.2, line_h=20, dashed=False, radius=14,
        title_y=None, body_start=None) -> str:
    dash = ' stroke-dasharray="8 5"' if dashed else ""
    parts = [
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" '
        f'fill="{fill}" stroke="{stroke}" stroke-width="2"{dash}/>'
    ]
    ty = title_y if title_y is not None else y + 28
    parts.append(text(x + 14, ty, title, title_size, title_color, "700"))
    by = body_start if body_start is not None else y + 52
    for i, line in enumerate(lines):
        parts.append(text(x + 14, by + i * line_h, line, body_size, body_color))
    return "\n".join(parts)


def chip(x, y, w, h, title, lines) -> str:
    parts = [
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" '
        f'fill="#FFFFFF" stroke="{CHIP_STROKE}" stroke-width="1.5"/>',
        text(x + 12, y + 23, title, 13.6, CHIP_TITLE, "700"),
    ]
    for i, line in enumerate(lines):
        parts.append(text(x + 12, y + 43 + i * 17.5, line, 11.2, "#334155"))
    return "\n".join(parts)


def arrow(points, color="#334155", width=2.2, dashed=False, double=False,
          label=None, label_xy=None, label_size=11.2, label_color=None,
          label_anchor="middle") -> str:
    dash = ' stroke-dasharray="7 5"' if dashed else ""
    d = "M " + " L ".join(f"{px},{py}" for px, py in points)
    mid = color.replace("#", "")
    ms = f' marker-start="url(#arrow-{mid})"' if double else ""
    me = f' marker-end="url(#arrow-{mid})"'
    parts = [
        f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{width}" '
        f'stroke-linejoin="round" stroke-linecap="round"{dash}{ms}{me}/>'
    ]
    if label and label_xy:
        lx, ly = label_xy
        lc = label_color or color
        # 估算文字宽度做半透明白底
        est = sum(label_size * (1.0 if ord(ch) > 127 else 0.58) for ch in label)
        bw = est + 12
        parts.append(
            f'<rect x="{lx - bw / 2 if label_anchor == "middle" else lx - 4}" '
            f'y="{ly - label_size - 1}" width="{bw}" height="{label_size + 7}" '
            f'rx="4" fill="#FFFFFF" fill-opacity="0.92"/>'
        )
        parts.append(text(lx, ly, label, label_size, lc, "500", label_anchor))
    return "\n".join(parts)


def build_svg() -> str:
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
        f'viewBox="0 0 {W} {H}" font-family="{FONT}">',
        '<defs>',
    ]
    for c in PALETTE:
        mid = c.replace("#", "")
        out.append(
            f'<marker id="arrow-{mid}" viewBox="0 0 10 10" refX="8.5" refY="5" '
            f'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
            f'<path d="M 0 0 L 10 5 L 0 10 z" fill="{c}"/></marker>'
        )
    out.extend([
        '</defs>',
        f'<rect x="0" y="0" width="{W}" height="{H}" fill="#FFFFFF"/>',
        # 顶部标题
        text(30, 43, "无人车白蚁探测系统 · 当前架构图", 27, INK, "700"),
        text(30, 68,
             "2026-12-18 · 在原架构图 docs/架构图.png 基础上更新：Wi-Fi CSI（ESP32-S3 + LM90）、"
             "Foxglove 只读桥、当前实测链路",
             12.8, SUBTLE),
    ])
    # 图例（右上）
    out.append(arrow([(1430, 38), (1470, 38)], "#2563EB", 2.2))
    out.append(text(1478, 42, "已接入 / 已实测", 11.8, SUBTLE))
    out.append(arrow([(1590, 38), (1630, 38)], "#94A3B8", 2.2, dashed=True))
    out.append(text(1638, 42, "预留 / 后期 / 暂缓", 11.8, SUBTLE))
    out.append(arrow([(1430, 60), (1470, 60)], "#EA580C", 2.2, double=True))
    out.append(text(1478, 64, "Wi-Fi 无线链路", 11.8, SUBTLE))
    out.append(text(1638, 64, "数据截至 2026-12-18", 11.8, SUBTLE))

    # ===================== 左侧：网络 / 上位机 =====================
    out.append(box(
        30, 85, 300, 140, "PC · 上位机", [
            "Foxglove Studio 1.87.0（免登录）",
            "8 面板：3D / 曲线 / 检测 / CSI Plot",
            "VS Code Remote-SSH + deploy.ps1",
            "经 LM90 局域网访问 Jetson",
        ], fill="#F5F3FF", stroke="#7C3AED", title_color="#5B21B6",
        title_size=17, body_size=12.2, line_h=21,
    ))
    out.append(box(
        30, 250, 300, 190, "Lenovo LM90 5G MiFi", [
            "2.4GHz 热点：LM90-2.4G-8EE3",
            "网关 192.168.0.1 · DHCP + mDNS",
            "管理页 /lan_clients.asp：ipmonitor",
            "仅收录向网关发过真实流量的客户端",
            "ESP32 入网后 TCP :80 叩门",
            "→ 终端列表可见 termite-esp32s3",
        ], fill="#FFF7ED", stroke="#EA580C", title_color="#C2410C",
        title_size=17, body_size=12.0, line_h=20,
    ))
    out.append(box(
        30, 475, 300, 225, "ESP32-S3 Wi-Fi CSI 节点", [
            "Arduino-ESP32 2.0.17 · 单 2.4GHz Wi-Fi 4",
            "主机名 termite-esp32s3 / mDNS .local",
            "CSI ≈50Hz · 384B（192 子载波）",
            "二进制帧 921600：A5 5A + CRC16",
            "UDP 5000 触发（Jetson → 板）",
            "入网后 gateway_knock=ok（重连补发）",
        ], fill="#ECFDF5", stroke="#059669", title_color="#047857",
        title_size=17, body_size=12.0, line_h=20,
    ))
    out.append(box(
        30, 735, 300, 115, "PPT 目标：ESP32-C5 双频", [
            "2.4 + 5GHz Wi-Fi 6 / 双频 CSI",
            "当前 C5 板已坏 → 5GHz 路径暂缓",
            "现用 S3 2.4GHz 完成全链路与长稳",
        ], fill="#F8FAFC", stroke="#94A3B8", title_color="#64748B",
        body_color="#64748B", title_size=16.2, body_size=11.8, line_h=19,
        dashed=True,
    ))

    # ===================== 中央：Jetson 大脑 =====================
    bx, by, bw, bh = 500, 85, 620, 590
    out.append(
        f'<rect x="{bx}" y="{by}" width="{bw}" height="{bh}" rx="16" '
        f'fill="{BRAIN}" stroke="{BRAIN_STROKE}" stroke-width="2.2"/>'
    )
    out.append(text(bx + 22, by + 36, "大脑 · NVIDIA Jetson Nano B01",
                    21.5, BRAIN_TITLE, "700"))
    out.append(text(
        bx + 22, by + 61,
        "L4T R32.7.6 · Docker 容器 · ROS2 Humble + Nav2（独立 Nav2 镜像离线验证）",
        12.6, "#1E40AF",
    ))
    out.append(
        f'<rect x="{bx + 20}" y="{by + 76}" width="{bw - 40}" height="30" '
        f'rx="8" fill="#DBEAFE"/>'
    )
    out.append(text(
        bx + bw / 2, by + 96,
        "常驻容器 termite_ros2 · 10Hz 公共栅格融合 / 状态发布",
        13.0, "#1E40AF", "700", anchor="middle",
    ))

    chip_w = (bw - 40 - 18) / 2
    chip_x1 = bx + 20
    chip_x2 = chip_x1 + chip_w + 18
    rows = [by + 120 + i * 86 for i in range(4)]
    chips = [
        ("SLAM 建图 / Nav2 导航 / 决策", [
            "RPLIDAR /scan ≈6.5Hz；/map + TF",
            "地图 → AMCL → Nav2（待完整地图 / 实车）",
        ]),
        ("时间对齐 / 传感器融合", [
            "fusion_grid 10Hz · 公共栅格 latest + age",
            "scan / vision / radar / csi 四项监控",
        ]),
        ("K230 视觉接收", [
            "/detections ≈8.9Hz（CRC 帧）",
            "检测框归一化 + ticks offset",
        ]),
        ("毫米波检测节点", [
            "/termite/detection ≈0.83Hz",
            "confidence / depth / detected 发布",
        ]),
        ("Wi-Fi CSI 接收（wifi_csi_receiver）", [
            "/wifi/csi ≈50Hz + 数值话题 + /status",
            "mDNS 自动跟随 IP；UDP 5000 触发",
        ]),
        ("RRC 驱动 / cmd_vel 仲裁", [
            "/odom_raw≈42Hz / IMU≈19.6Hz / battery",
            "EKF→/odometry/filtered≈30Hz；1s 保持",
        ]),
        ("Foxglove 只读桥（:8765）", [
            "termite_foxglove_bridge 独立容器 · 只读",
            "PC Foxglove Studio 8 面板实时显示",
        ]),
        ("健康 / 自愈 / 看门狗", [
            "health.sh · rrc_guard · 三层 watchdog",
            "chrony 对时 · 容器自启 · 断电恢复",
        ]),
    ]
    for idx, (title, lines) in enumerate(chips):
        cx = chip_x1 if idx % 2 == 0 else chip_x2
        cy = rows[idx // 2]
        out.append(chip(cx, cy, chip_w, 76, title, lines))

    out.append(
        f'<line x1="{bx + 20}" y1="{by + 478}" x2="{bx + bw - 20}" '
        f'y2="{by + 478}" stroke="#BFDBFE" stroke-width="1.2"/>'
    )
    footer_lines = [
        "宿主机：udev 软链 /dev/esp32_csi · /dev/k230 · /dev/radar_cfg /dev/radar_data · RPLIDAR by-id",
        "独立 Nav2 镜像 termite-nav2:humble：AMCL / SmacHybrid DUBIN / RPP / costmap 已离线验证",
        "health.sh 6s 体检；mapping_session.sh 录 11 话题（含 /wifi/csi、/wifi/csi/status）",
    ]
    for i, line in enumerate(footer_lines):
        out.append(text(bx + 20, by + 500 + i * 20, line, 11.4, MUTED))

    # ===================== 右侧：感知 / 运动控制 / 底盘 =====================
    out.append(box(
        1300, 85, 470, 95, "思岚 RPLIDAR A1 · 2D 激光雷达", [
            "360° 扫描 · 约 12m 量程 · /scan ≈6.5Hz",
            "USB/UART 115200（by-id 固定）→ Jetson",
        ], fill="#FFF7ED", stroke="#D97706", title_color="#B45309",
        title_size=16.5, body_size=12.0, line_h=20,
    ))
    out.append(box(
        1300, 200, 470, 115, "K230 视觉 AI + 云台", [
            "YOLOv8n 320 @19.3 FPS · KPU 端侧推理",
            "USB 串口 /dev/k230 · /detections ≈8.9Hz",
            "固件 v0.9.0 冻结；SD 脚本 MAX_SEC=0（70min 复测）",
        ], fill="#FAF5FF", stroke="#9333EA", title_color="#7E22CE",
        title_size=16.5, body_size=12.0, line_h=20,
    ))
    out.append(box(
        1300, 335, 470, 105, "TI IWR6843AOPEVM · 60GHz 毫米波雷达", [
            "探测载荷 · 白蚁活动微多普勒 / 深度",
            "USB 串口 /dev/radar_cfg + /dev/radar_data",
            "→ /termite/detection ≈0.83Hz",
        ], fill="#FEF2F2", stroke="#DC2626", title_color="#B91C1C",
        title_size=16.5, body_size=12.0, line_h=20,
    ))
    out.append(box(
        1300, 455, 470, 135, "幻尔 RRC-M4 机器人控制器（脊髓 · 运动控制）", [
            "阿克曼运动学 / 里程计 / 云台舵机（K230）/ IMU / 电池",
            "固件补丁 A/B1/B2 · 500ms 失联停电机",
            "USB 串口：/cmd_vel ↓ · /odom_raw≈42Hz ↑",
            "IMU≈19.6Hz · battery · /odometry/filtered≈30Hz",
        ], fill="#F0FDFA", stroke="#0D9488", title_color="#0F766E",
        title_size=16.2, body_size=11.8, line_h=20,
    ))
    out.append(box(
        1300, 610, 230, 90, "幻尔阿克曼大底盘", [
            "转向舵机 + 驱动电机 + 编码器",
            "电池 12V（当前 ~12.23V 待充）",
        ], fill="#F8FAFC", stroke="#475569", title_color="#334155",
        title_size=15.2, body_size=11.4, line_h=19,
    ))
    out.append(box(
        1540, 610, 230, 90, "手柄 B2（XInput）", [
            "直连 RRC-M4 USB Host",
            "manual 直控 · 仲裁 1s 保持",
        ], fill="#F1F5F9", stroke="#64748B", title_color="#334155",
        title_size=15.2, body_size=11.4, line_h=19,
    ))

    # ===================== 底部：预留 / 后期 =====================
    out.append(box(
        500, 720, 285, 105, "超声波补盲（预留）", [
            "HC-SR04P 未到 · 玻璃 / 透明物补盲",
            "GPIO / UART → Jetson costmap",
        ], fill="#F8FAFC", stroke="#94A3B8", title_color="#64748B",
        body_color="#64748B", title_size=15.6, body_size=11.6, line_h=19,
        dashed=True,
    ))
    out.append(box(
        805, 720, 315, 105, "CAN 辅助通道（USB-CAN 未到）", [
            "协议 v1.0 冻结 · 500kbps · RRC-M4 VP230+120R",
            "后期 CAN / CAN FD 直连 Jetson",
        ], fill="#F8FAFC", stroke="#94A3B8", title_color="#64748B",
        body_color="#64748B", title_size=15.4, body_size=11.2, line_h=19,
        dashed=True,
    ))
    out.append(box(
        1300, 720, 470, 110, "机械臂模块（前期独立 · 未上车）", [
            "树莓派5 ↔ UART ↔ STM32 控制器 ↔ 半双工 TTL ↔ 总线舵机×N",
            "前期 Pi5 ↔ Jetson：ROS2 topic 过渡；后期 STM32 → CAN 直连 Jetson",
        ], fill="#F8FAFC", stroke="#94A3B8", title_color="#64748B",
        body_color="#64748B", title_size=15.8, body_size=11.6, line_h=20,
        dashed=True,
    ))

    # ===================== 连线 =====================
    # PC -> Jetson（WebSocket / SSH）
    out.append(arrow(
        [(330, 152), (500, 152)], "#7C3AED", 2.2,
        label="WebSocket :8765 / SSH", label_xy=(415, 140), label_size=11.0,
    ))
    # LM90 <-> Jetson（2.4G Wi-Fi / DHCP + mDNS）
    out.append(arrow(
        [(330, 350), (500, 350)], "#EA580C", 2.2, double=True,
        label="2.4G Wi-Fi · DHCP + mDNS", label_xy=(415, 338), label_size=11.0,
    ))
    # LM90 <-> ESP32-S3（2.4G Wi-Fi）
    out.append(arrow(
        [(180, 440), (180, 475)], "#EA580C", 2.2, double=True,
        label="2.4G Wi-Fi", label_xy=(188, 462), label_size=10.6,
        label_anchor="start",
    ))
    # ESP32-S3 -> Jetson（USB 串口 CSI 帧）
    out.append(arrow(
        [(330, 555), (500, 555)], "#059669", 2.2,
        label="USB 串口 921600 → CSI 帧", label_xy=(415, 543), label_size=10.8,
    ))
    # Jetson -> ESP32-S3（UDP 触发）
    out.append(arrow(
        [(500, 665), (330, 665)], "#0E7490", 2.0, dashed=True,
        label="UDP 5000 触发", label_xy=(415, 653), label_size=10.8,
    ))
    # C5 预留
    out.append(arrow(
        [(180, 700), (180, 735)], "#94A3B8", 2.0, dashed=True,
    ))
    # 右侧传感器 <-> Jetson
    out.append(arrow(
        [(1300, 132), (1120, 132)], "#D97706", 2.2,
        label="/scan≈6.5Hz · USB/UART", label_xy=(1210, 120), label_size=10.6,
    ))
    out.append(arrow(
        [(1300, 258), (1120, 258)], "#9333EA", 2.2,
        label="USB 串口 → /detections≈8.9Hz", label_xy=(1210, 246),
        label_size=10.2,
    ))
    out.append(arrow(
        [(1300, 385), (1120, 385)], "#DC2626", 2.2,
        label="USB 串口 → /termite/detection", label_xy=(1210, 373),
        label_size=10.2,
    ))
    out.append(arrow(
        [(1300, 525), (1120, 525)], "#0D9488", 2.2, double=True,
        label="/cmd_vel ⇄ odom / IMU / battery", label_xy=(1210, 513),
        label_size=10.2,
    ))
    # RRC-M4 <-> 底盘 / 手柄 B2 -> RRC-M4
    out.append(arrow(
        [(1415, 590), (1415, 610)], "#0D9488", 2.2, double=True,
    ))
    out.append(arrow(
        [(1655, 610), (1655, 590)], "#64748B", 2.0,
    ))
    # 预留模块 -> Jetson 虚线
    out.append(arrow(
        [(642, 720), (642, 675)], "#94A3B8", 1.8, dashed=True,
    ))
    out.append(arrow(
        [(962, 720), (962, 675)], "#94A3B8", 1.8, dashed=True,
    ))
    # 机械臂 -> Jetson（虚线，绕底部/右侧示意）
    out.append(arrow(
        [(1535, 720), (1535, 700), (1270, 700), (1140, 690), (1120, 670)],
        "#94A3B8", 1.8, dashed=True,
    ))

    out.append('</svg>')
    return "\n".join(out)


def main() -> None:
    repo = Path(__file__).resolve().parent.parent
    out_path = repo / "docs" / "架构图_当前.svg"
    out_path.write_text(build_svg(), encoding="utf-8")
    print("wrote", out_path)


if __name__ == "__main__":
    main()
