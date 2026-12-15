#!/bin/bash
# 在 termite-nav2:humble 容器里运行：
#   假底盘 TF + nav2_auto.launch.py use_amcl:=true use_mux:=true
# USE_SIM_TIME=false：无 bag，额外发静态 map->odom（仅冒烟启动）
# USE_SIM_TIME=true ：配合外部 bag 回放 /scan + /clock，AMCL 自己发 map->odom
source /opt/ros/humble/setup.bash
set -u

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
USE_SIM_TIME="${USE_SIM_TIME:-false}"
SRC="${TERMITE_SRC:-/root/ros2_ws/src/termite_bringup}"
PARAMS="${NAV2_PARAMS:-$SRC/config/nav2_params.yaml}"
MUX_PARAMS="${MUX_PARAMS:-$SRC/config/cmd_vel_mux.yaml}"
LOG="/tmp/smoke_nav2_auto.log"
PROBE_DURATION="${PROBE_DURATION:-8}"

TF_ARGS="--map-odom"
if [ "$USE_SIM_TIME" = "true" ]; then
  TF_ARGS=""
fi

python3 "$SCRIPT_DIR/fake_base_tf.py" $TF_ARGS > /tmp/smoke_fake_tf.log 2>&1 &
TFPID=$!
ros2 launch "$SRC/launch/nav2_auto.launch.py" \
  params_file:="$PARAMS" \
  mux_params:="$MUX_PARAMS" \
  termite_src:="$SRC" \
  use_sim_time:="$USE_SIM_TIME" \
  use_amcl:=true use_mux:=true > "$LOG" 2>&1 &
LPID=$!

cleanup() {
  kill -INT "$LPID" 2>/dev/null || true
  sleep 2
  kill -KILL "$LPID" 2>/dev/null || true
  kill "$TFPID" 2>/dev/null || true
  wait "$LPID" "$TFPID" 2>/dev/null || true
}
trap cleanup EXIT

WAIT_TRIES="${WAIT_TRIES:-30}"
for _ in $(seq 1 "$WAIT_TRIES"); do
  if [ -f "$LOG" ] && grep -q "Managed nodes are active" "$LOG"; then
    break
  fi
  sleep 2
done

if [ ! -f "$LOG" ] || ! grep -q "Managed nodes are active" "$LOG"; then
  echo "FAIL: lifecycle did not reach active in ${WAIT_TRIES}x2s"
  echo "== launch log tail =="
  tail -80 "$LOG"
  exit 1
fi

echo "== active line =="
grep -n "Managed nodes are active" "$LOG" || true
ERRORS=$(awk '/Managed nodes are active/{exit} {print}' "$LOG" |
  grep -E "ERROR|Failed" || true)
if [ -n "$ERRORS" ]; then
  echo "FAIL: errors before active:"
  echo "$ERRORS"
  exit 1
fi

PROBE_ARGS=(--duration "$PROBE_DURATION" --expect-mux-zero)
if [ "$USE_SIM_TIME" = "true" ]; then
  PROBE_ARGS+=(--expect-pose --expect-clock)
fi
python3 "$SCRIPT_DIR/probe_auto_launch.py" "${PROBE_ARGS[@]}"
RC=$?

echo "== launch log tail =="
grep -E "map_server|amcl|AMCL|cmd_vel_mux|Managed nodes|ERROR" "$LOG" | tail -20 || true
exit "$RC"
