#!/bin/bash
# 让 Jetson 按“首选 WiFi > 热点 > 校园网”的顺序自动连接。
#
# 优先级（NetworkManager 数字越大越优先）：
#   LM90-2.4G-8EE3（或指定首选）  100
#   其他已保存热点（自动发现）      50
#   CCSU-Student / CCSU-*           -100
#
# 校园网保持 autoconnect=yes，仍可在只有校园网时自动回落到它；
# 只是任何热点（默认优先级 0）都会比校园网先尝试。
#
# 用法：
#   sudo bash jetson_wifi_priority.sh
#   sudo bash jetson_wifi_priority.sh "LM90-2.4G-8EE3" "CCSU-Student"
set -euo pipefail

WANT="${1:-LM90-2.4G-8EE3}"
CAMPUS="${2:-CCSU-Student}"
# 校园网可能保存成 CCSU-Student 1 / CCSU-Student 5G 等，用前缀识别。
CAMPUS_PREFIX="${CAMPUS%% *}"

WANT_PRIO=100
HOTSPOT_PRIO=50
CAMPUS_PRIO=-100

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
    echo "请先手动连接一次，或运行：nmcli device wifi connect \"$WANT\" password '<密码>'"
    exit 1
fi

# 列出所有已保存的 WiFi profile（NAME 里一般不含冒号；热点名也支持）
mapfile -t WIFI_NAMES < <(
    nmcli -t -f NAME,TYPE connection show |
        awk -F: '$2 == "802-11-wireless" {print $1}'
)

for name in "${WIFI_NAMES[@]}"; do
    [ -n "$name" ] || continue
    if [ "$name" = "$WANT" ]; then
        prio="$WANT_PRIO"
        label="首选"
    elif [[ "$name" == "$CAMPUS_PREFIX"* ]]; then
        prio="$CAMPUS_PRIO"
        label="校园网"
    else
        prio="$HOTSPOT_PRIO"
        label="热点/其他"
    fi
    nmcli connection modify "$name" \
        connection.autoconnect yes \
        connection.autoconnect-priority "$prio"
    printf '%-8s %4d  %s\n' "$label" "$prio" "$name"
done

# 当前不在首选 WiFi 时，只有它可见才主动切过去；不可见时保持当前网络，
# 避免正在使用的热点/校园网被无谓断开。
ACTIVE=$(nmcli -t -f NAME,DEVICE connection show --active |
    awk -F: -v w="$WANT" '$1 == w {print "yes"}')
if [ "${ACTIVE:-}" != "yes" ]; then
    if nmcli -t -f SSID device wifi list | grep -Fxq "$WANT"; then
        echo "检测到 $WANT，主动切换过去"
        nmcli connection up "$WANT"
    else
        echo "当前看不到 $WANT，保持现有连接"
    fi
fi

echo
echo "== 当前 WiFi 优先级 =="
nmcli -f NAME,AUTOCONNECT,AUTOCONNECT-PRIORITY connection show
echo "== 当前连接 =="
nmcli -t -f NAME,DEVICE connection show --active
