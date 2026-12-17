#!/usr/bin/env bash
# ESP32-S3 Wi-Fi CSI 静止浸泡监测（Jetson 宿主机运行）。
# 每 30s 采样一次：设备软链、容器健康、内存、最新 [wifi_csi] 状态行。
# 用法：bash csi_soak.sh [秒数]   （默认 1800s=30 分钟）
set -u

C=termite_ros2
DUR="${1:-1800}"
STAMP="$(date +%Y%m%d_%H%M%S)"
OUT="/tmp/csi_soak_$STAMP"
mkdir -p "$OUT"
LOG="$OUT/csi_soak.log"
echo "[csi_soak] start $STAMP dur=${DUR}s log=$LOG" | tee "$LOG"

START="$(date +%s)"
N=0
while [ "$(( $(date +%s) - START ))" -lt "$DUR" ]; do
  N=$((N+1))
  TS="$(date '+%F %T')"
  DEV="$(readlink -f /dev/esp32_csi 2>/dev/null || echo MISSING)"
  HEALTH="$(docker inspect -f '{{.State.Health.Status}}' "$C" 2>/dev/null || echo unknown)"
  MEM="$(docker stats --no-stream --format '{{.MemUsage}}' "$C" 2>/dev/null || echo '-')"
  CSI="$(timeout 10 docker logs --tail 400 "$C" 2>&1 | grep -E '\[wifi_csi\]' | tail -1 || true)"
  echo "$TS sample=$N dev=$DEV health=$HEALTH mem=$MEM $CSI" >> "$LOG"
  echo "$TS sample=$N dev=$DEV health=$HEALTH $CSI"
  sleep 30
done

ZEROS="$(grep -c 'rate=0.0Hz' "$LOG" || true)"
DEVMISS="$(grep -c 'dev=MISSING' "$LOG" || true)"
UNHEALTHY="$(grep -c 'health=unhealthy' "$LOG" || true)"
echo "[csi_soak] done samples=$N zero_rate_windows=$ZEROS dev_missing=$DEVMISS unhealthy=$UNHEALTHY log=$LOG"
