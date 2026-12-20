#!/usr/bin/env bash
# 录一段 CSI 场景 bag（只录 /wifi/csi、/wifi/csi/status、/termite/detection）。
# 在 Jetson 宿主机运行；PC 侧一般通过 scripts/csi_scene_pipeline.py 调用。
# 用法：bash ~/termite-rover/scripts/csi_scene_record.sh <label> <duration_s>
set -u

LABEL="${1:-}"
DUR="${2:-90}"
case "$LABEL" in
  ''|*[!A-Za-z0-9_-]*)
    echo "用法: $0 <label> <duration_s>（label 仅字母/数字/下划线/横线）"
    exit 2
    ;;
esac
case "$DUR" in
  ''|*[!0-9]*)
    echo "FAIL: duration 必须为正整数秒"
    exit 2
    ;;
esac
if [ "$DUR" -lt 5 ] || [ "$DUR" -gt 600 ]; then
  echo "FAIL: duration 需在 5..600 秒"
  exit 2
fi

C=termite_ros2
HOST_WS=/home/chl/ros2_ws
STAMP="$(date +%Y%m%d_%H%M%S)"
BAG_NAME="csi_scene_${LABEL}_${STAMP}"
BAG_HOST="$HOST_WS/bags/$BAG_NAME"
BAG_CONTAINER="/root/ros2_ws/bags/$BAG_NAME"
BAG_LOG="/tmp/csi_scene_record_${STAMP}.log"

if [ ! -e /dev/esp32_csi ]; then
  echo "FAIL: /dev/esp32_csi 不存在（检查 ESP32-S3 USB）"
  exit 1
fi
if ! docker inspect -f '{{.State.Running}}' "$C" 2>/dev/null | grep -q true; then
  echo "FAIL: 容器 $C 未运行"
  exit 1
fi
if docker exec "$C" pgrep -f "ros2 bag record" >/dev/null 2>&1; then
  echo "FAIL: 容器内已有 ros2 bag record 在运行，先停掉再录"
  exit 1
fi

# 预检：/wifi/csi 有数据（失败只告警，结束后由导出结果校验）
if ! timeout 12 docker exec "$C" bash -lc '
  source /opt/ros/humble/install/setup.bash 2>/dev/null || true
  source /root/ros2_ws/install/setup.bash 2>/dev/null || true
  timeout 5 ros2 topic hz /wifi/csi 2>/dev/null | grep -q average' ; then
  echo "WARN: /wifi/csi 预检未看到数据，继续录（结束后检查导出帧数）"
fi

mkdir -p "$HOST_WS/bags"
docker exec "$C" bash -c "
  source /opt/ros/humble/install/setup.bash 2>/dev/null || source /opt/ros/humble/setup.bash
  source /root/ros2_ws/install/setup.bash 2>/dev/null || true
  export ROS_DOMAIN_ID=42
  exec ros2 bag record -o $BAG_CONTAINER \
    /wifi/csi /wifi/csi/status /termite/detection
" > "$BAG_LOG" 2>&1 &
BAG_EXEC_PID=$!

BAG_READY=0
for _ in $(seq 1 40); do
  if ls "$BAG_HOST"/*.db3 >/dev/null 2>&1; then
    BAG_READY=1
    break
  fi
  if ! kill -0 "$BAG_EXEC_PID" 2>/dev/null; then
    break
  fi
  sleep 0.25
done
if [ "$BAG_READY" -ne 1 ]; then
  echo "FAIL: ros2 bag record 未能开始写包"
  tail -20 "$BAG_LOG"
  kill "$BAG_EXEC_PID" 2>/dev/null || true
  exit 1
fi
echo "[csi_scene] recording label=$LABEL dur=${DUR}s bag=$BAG_HOST"

stop_bag() {
  docker exec "$C" pkill -INT -f "ros2 bag record -o $BAG_CONTAINER" 2>/dev/null || true
  for _ in $(seq 1 30); do
    if ! kill -0 "$BAG_EXEC_PID" 2>/dev/null; then
      break
    fi
    sleep 0.5
  done
  if kill -0 "$BAG_EXEC_PID" 2>/dev/null; then
    echo "[csi_scene] SIGINT 未及时结束，发送 SIGTERM"
    docker exec "$C" pkill -TERM -f "ros2 bag record -o $BAG_CONTAINER" 2>/dev/null || true
    sleep 1
  fi
  wait "$BAG_EXEC_PID" 2>/dev/null || true
}

trap 'stop_bag; exit 130' INT TERM
sleep "$DUR"
stop_bag
trap - INT TERM

if [ ! -f "$BAG_HOST/metadata.yaml" ]; then
  echo "FAIL: bag metadata.yaml 未生成（录制可能异常）"
  tail -20 "$BAG_LOG"
  exit 1
fi
SIZE="$(du -sh "$BAG_HOST" | awk '{print $1}')"
echo "[csi_scene] done bag=$BAG_HOST size=$SIZE"
echo "BAG=$BAG_HOST"
