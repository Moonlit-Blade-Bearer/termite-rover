#!/usr/bin/env bash
# 按 K230 自己的 USB 设备节点做 sysfs authorized 0→1 复位（只影响 VID:PID=1209:abd1），
# 供 watchdog.sh 在“重拉 vision_receiver 后仍无 /detections”时升级处理。
# 用法：sudo scripts/reset_k230_usb.sh [--dry-run] [--dev /dev/k230]
set -u

DEV="${K230_DEV:-/dev/k230}"
DRY_RUN=0
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run)
      DRY_RUN=1
      ;;
    --dev)
      shift
      if [ $# -eq 0 ]; then
        echo "缺少 --dev 参数" >&2
        exit 2
      fi
      DEV="$1"
      ;;
    *)
      echo "未知参数：$1（用法：reset_k230_usb.sh [--dry-run] [--dev /dev/k230]）" >&2
      exit 2
      ;;
  esac
  shift
done

if [ ! -e "$DEV" ]; then
  echo "K230 设备不存在：$DEV" >&2
  exit 1
fi
TTY="$(basename "$(readlink -f "$DEV")")"
DEV_DIR="$(readlink -f "/sys/class/tty/$TTY/device" 2>/dev/null || true)"
if [ -z "$DEV_DIR" ] || [ ! -d "$DEV_DIR" ]; then
  echo "找不到 $DEV 的 sysfs 设备目录" >&2
  exit 1
fi
USB_DIR="$DEV_DIR"
while [ "$USB_DIR" != "/" ] && [ ! -f "$USB_DIR/idVendor" ]; do
  USB_DIR="$(dirname "$USB_DIR")"
done
if [ ! -f "$USB_DIR/idVendor" ] || [ ! -f "$USB_DIR/idProduct" ]; then
  echo "找不到 $DEV 的 USB 设备目录" >&2
  exit 1
fi
VID="$(cat "$USB_DIR/idVendor")"
PID="$(cat "$USB_DIR/idProduct")"
if [ "$VID" != "1209" ] || [ "$PID" != "abd1" ]; then
  echo "拒绝复位非 K230 设备：$USB_DIR（$VID:$PID）" >&2
  exit 1
fi
if [ "$DRY_RUN" -eq 1 ]; then
  echo "DRY_RUN K230 $DEV -> $USB_DIR ($VID:$PID)"
  exit 0
fi
if [ ! -w "$USB_DIR/authorized" ]; then
  echo "没有写权限：$USB_DIR/authorized（需 root）" >&2
  exit 1
fi

echo "复位 K230 USB：$USB_DIR ($VID:$PID)"
echo 0 > "$USB_DIR/authorized" || { echo "写 authorized=0 失败" >&2; exit 1; }
sleep 1
echo 1 > "$USB_DIR/authorized" || { echo "写 authorized=1 失败" >&2; exit 1; }
for _ in $(seq 1 20); do
  [ -e "$DEV" ] && break
  sleep 0.5
done
if [ -e "$DEV" ]; then
  echo "K230 USB 已重新枚举：$DEV -> $(readlink -f "$DEV")"
  exit 0
fi
echo "K230 USB 复位后 $DEV 未恢复（请检查物理连接/重插）" >&2
exit 1
