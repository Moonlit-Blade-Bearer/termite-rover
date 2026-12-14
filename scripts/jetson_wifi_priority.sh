#!/bin/bash
# 让 Jetson 优先连指定 WiFi，并把校园网配置设为手动。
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

# 同时处理 CCSU-Student 和 CCSU-Student 1 这类重复配置
for c in "$CAMPUS" "$CAMPUS 1"; do
    if nmcli -t -f NAME connection show | grep -Fxq "$c"; then
        nmcli connection modify "$c" connection.autoconnect no connection.autoconnect-priority 0
        echo "已关闭自动连接：$c"
    fi
done

# 当前不在首选 WiFi 时，主动切过去
ACTIVE=$(nmcli -t -f NAME,DEVICE connection show --active | awk -F: -v w="$WANT" '$1==w {print "yes"}')
if [ "${ACTIVE:-}" != "yes" ]; then
    nmcli connection up "$WANT"
fi

echo "== 当前优先级 =="
nmcli -f NAME,AUTOCONNECT,AUTOCONNECT-PRIORITY connection show
echo "== 当前连接 =="
nmcli -t -f NAME,DEVICE connection show --active
