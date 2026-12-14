#!/bin/bash
# 让 Jetson 优先连指定 WiFi；其他 WiFi 保留自动连接但优先级更低。
# 用法：sudo bash jetson_wifi_priority.sh [首选SSID] [校园SSID]
set -euo pipefail

WANT="${1:-LM90-2.4G-8EE3}"
CAMPUS="${2:-CCSU-Student}"

if [ "$(id -u)" -ne 0 ]; then
    echo "请用 sudo 运行：sudo bash $0 \"$WANT\" \"$CAMPUS\""
    exit 1
fi

if ! command -v nmcli >/dev/null 2>&1; then
    echo "找不到 nmcli，Jetson 可能不是 NetworkManager 管理"
    exit 1
fi

if ! nmcli -t -f NAME connection show | grep -Fxq "$WANT"; then
    echo "没有保存的 WiFi 配置：$WANT"
    echo "请先手动连接一次，或运行：sudo nmcli device wifi connect \"$WANT\" password '<密码>'"
    exit 1
fi

nmcli connection modify "$WANT" connection.autoconnect yes connection.autoconnect-priority 100

# 保留校园网的自动连接，但优先级低于首选 WiFi：
# LM90 可见时优先进 LM90；LM90 找不到时仍可自动回落到 CCSU。
# 如果想彻底禁止 CCSU 自动连接，再手动执行：
#   sudo nmcli connection modify "CCSU-Student" connection.autoconnect no
for c in "$CAMPUS" "$CAMPUS 1"; do
    if nmcli -t -f NAME connection show | grep -Fxq "$c"; then
        nmcli connection modify "$c" connection.autoconnect yes connection.autoconnect-priority 10
        echo "已设为低优先级自动连接：$c"
    fi
done

# 当前不在首选 WiFi 时，只有它可见才主动切过去；不可见时保持当前网络。
ACTIVE=$(nmcli -t -f NAME,DEVICE connection show --active | awk -F: -v w="$WANT" '$1==w {print "yes"}')
if [ "${ACTIVE:-}" != "yes" ]; then
    if nmcli -t -f SSID dev wifi list | grep -Fxq "$WANT"; then
        nmcli connection up "$WANT"
    else
        echo "当前看不到 $WANT，保持现有连接"
    fi
fi

echo "== 当前优先级 =="
nmcli -f NAME,AUTOCONNECT,AUTOCONNECT-PRIORITY connection show
echo "== 当前连接 =="
nmcli -t -f NAME,DEVICE connection show --active
