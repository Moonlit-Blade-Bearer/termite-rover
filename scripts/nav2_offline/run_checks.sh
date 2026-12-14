#!/bin/bash
# Nav2 车不动离线检查：AMCL + planner-only + global/local costmap。
# 在 termite-nav2:humble 容器内运行；不启动真实底盘，不发 /cmd_vel。
#
# 用法（Jetson 上）：
#   docker run --rm --net host --ipc host --cpus=2 \
#     -e ROS_DOMAIN_ID=42 -e ROS_LOCALHOST_ONLY=0 \
#     -e CONFIG=/root/ros2_ws/src/termite_bringup/config/nav2_params.yaml \
#     -e MAP_YAML=/root/ros2_ws/maps/termite_map.yaml \
#     -v /home/chl/ros2_ws:/root/ros2_ws \
#     -v /tmp/nav2_offline:/opt/nav2_offline:ro \
#     termite-nav2:humble bash /opt/nav2_offline/run_checks.sh
source /opt/ros/humble/setup.bash
set -u

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
CONFIG="${CONFIG:-/root/ros2_ws/src/termite_bringup/config/nav2_params.yaml}"
MAP_YAML="${MAP_YAML:-/root/ros2_ws/maps/termite_map.yaml}"
LOG_DIR="${LOG_DIR:-/tmp/nav2_offline_logs}"
mkdir -p "$LOG_DIR"
export NAV2_CONFIG="$CONFIG"

python3 - "$CONFIG" "$MAP_YAML" <<'PY'
import copy
import sys
import yaml

config_path, map_yaml = sys.argv[1], sys.argv[2]
with open(config_path, encoding="utf-8") as f:
    base = yaml.safe_load(f)
with open("/tmp/nav2_offline_base_resolved.yaml", "w", encoding="utf-8") as f:
    yaml.safe_dump(base, f, sort_keys=False)

map_params = copy.deepcopy(base["map_server"]["ros__parameters"])
map_params["yaml_filename"] = map_yaml
map_params["use_sim_time"] = False

def lm(nodes):
    return {"ros__parameters": {
        "use_sim_time": False,
        "autostart": True,
        "node_names": nodes,
        "bond_timeout": 4.0,
        "attempt_respawn_reconnection": True,
        "node_respawn_delay": 0.0,
    }}

amcl_params = copy.deepcopy(base["amcl"]["ros__parameters"])
amcl_params.update({
    "use_sim_time": False,
    "tf_broadcast": True,
    "global_frame_id": "map_test",
    "set_initial_pose": True,
    "initial_pose": {"x": 0.0, "y": 0.0, "z": 0.0, "yaw": 0.0},
    "scan_topic": "/scan",
})
amcl_cfg = {
    "map_server_test": {"ros__parameters": map_params},
    "amcl_test": {"ros__parameters": amcl_params},
    "lifecycle_manager_amcl": lm(["map_server_test", "amcl_test"]),
}

planner_cfg = {
    "map_server": {"ros__parameters": copy.deepcopy(map_params)},
    "global_costmap": base["global_costmap"],
    "planner_server": base["planner_server"],
    "lifecycle_manager_planner": lm(["map_server", "planner_server"]),
}

costmap_cfg = {
    "map_server": {"ros__parameters": copy.deepcopy(map_params)},
    "global_costmap": base["global_costmap"],
    "planner_server": base["planner_server"],
    "local_costmap": base["local_costmap"],
    "controller_server": base["controller_server"],
    "lifecycle_manager_costmap": lm(["map_server", "planner_server", "controller_server"]),
}

for path, data in [
    ("/tmp/nav2_offline_amcl.yaml", amcl_cfg),
    ("/tmp/nav2_offline_planner.yaml", planner_cfg),
    ("/tmp/nav2_offline_costmap.yaml", costmap_cfg),
]:
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, sort_keys=False)
    print("wrote", path)
PY

cleanup_pids() {
  for pid in "$@"; do
    if [ -n "$pid" ]; then kill "$pid" 2>/dev/null || true; fi
  done
  for pid in "$@"; do
    if [ -n "$pid" ]; then wait "$pid" 2>/dev/null || true; fi
  done
  # `ros2 run` 可能留下孤儿子进程；每阶段后清掉本容器里的 Nav2 节点
  pkill -TERM -f '/opt/ros/humble/lib/nav2_' 2>/dev/null || true
  pkill -TERM -f 'ros2 run nav2_' 2>/dev/null || true
  sleep 1
  pkill -KILL -f '/opt/ros/humble/lib/nav2_' 2>/dev/null || true
  pkill -KILL -f 'ros2 run nav2_' 2>/dev/null || true
}

FAIL=0

run_amcl() {
  echo
  echo "===== [1/3] map_server + AMCL ====="
  ros2 run nav2_map_server map_server --ros-args \
    --params-file /tmp/nav2_offline_amcl.yaml \
    -r __node:=map_server_test -r map:=/map_saved -r map_metadata:=/map_saved_metadata \
    > "$LOG_DIR/amcl_map_server.log" 2>&1 &
  local map_pid=$!
  ros2 run nav2_amcl amcl --ros-args \
    --params-file /tmp/nav2_offline_amcl.yaml \
    -r __node:=amcl_test -r map:=/map_saved \
    > "$LOG_DIR/amcl_node.log" 2>&1 &
  local amcl_pid=$!
  sleep 1
  ros2 run nav2_lifecycle_manager lifecycle_manager --ros-args \
    --params-file /tmp/nav2_offline_amcl.yaml \
    -r __node:=lifecycle_manager_amcl \
    > "$LOG_DIR/amcl_lifecycle.log" 2>&1 &
  local lm_pid=$!
  if python3 "$SCRIPT_DIR/check_amcl.py"; then
    true
  else
    FAIL=1
    echo "--- AMCL logs ---"
    tail -15 "$LOG_DIR/amcl_node.log" "$LOG_DIR/amcl_lifecycle.log" 2>/dev/null || true
  fi
  cleanup_pids "$lm_pid" "$amcl_pid" "$map_pid"
  sleep 1
}

run_planner() {
  echo
  echo "===== [2/3] planner-only dry run ====="
  ros2 run nav2_map_server map_server --ros-args \
    --params-file /tmp/nav2_offline_planner.yaml \
    -r map:=/map_saved -r map_metadata:=/map_saved_metadata \
    > "$LOG_DIR/planner_map_server.log" 2>&1 &
  local map_pid=$!
  ros2 run nav2_planner planner_server --ros-args \
    --params-file /tmp/nav2_offline_planner.yaml \
    -r map:=/map_saved \
    > "$LOG_DIR/planner_server.log" 2>&1 &
  local planner_pid=$!
  sleep 1
  ros2 run nav2_lifecycle_manager lifecycle_manager --ros-args \
    --params-file /tmp/nav2_offline_planner.yaml \
    -r __node:=lifecycle_manager_planner \
    > "$LOG_DIR/planner_lifecycle.log" 2>&1 &
  local lm_pid=$!
  read -r -a goals <<< "${PLANNER_GOALS:-0.4,0.4,-0.5236 0.5,0.0,0.0}"
  if python3 "$SCRIPT_DIR/check_planner.py" \
      --min-radius "${PLANNER_MIN_RADIUS:-0.45}" \
      --wait-active "${PLANNER_WAIT_ACTIVE:-15}" \
      "${goals[@]}"; then
    true
  else
    FAIL=1
    echo "--- planner logs ---"
    tail -15 "$LOG_DIR/planner_server.log" "$LOG_DIR/planner_lifecycle.log" 2>/dev/null || true
  fi
  cleanup_pids "$lm_pid" "$planner_pid" "$map_pid"
  sleep 1
}

run_costmap() {
  echo
  echo "===== [3/3] global/local costmap ====="
  ros2 run nav2_map_server map_server --ros-args \
    --params-file /tmp/nav2_offline_costmap.yaml \
    -r map:=/map_saved -r map_metadata:=/map_saved_metadata \
    > "$LOG_DIR/costmap_map_server.log" 2>&1 &
  local map_pid=$!
  ros2 run nav2_planner planner_server --ros-args \
    --params-file /tmp/nav2_offline_costmap.yaml \
    -r map:=/map_saved \
    > "$LOG_DIR/costmap_planner.log" 2>&1 &
  local planner_pid=$!
  ros2 run nav2_controller controller_server --ros-args \
    --params-file /tmp/nav2_offline_costmap.yaml \
    > "$LOG_DIR/costmap_controller.log" 2>&1 &
  local ctrl_pid=$!
  sleep 1
  ros2 run nav2_lifecycle_manager lifecycle_manager --ros-args \
    --params-file /tmp/nav2_offline_costmap.yaml \
    -r __node:=lifecycle_manager_costmap \
    > "$LOG_DIR/costmap_lifecycle.log" 2>&1 &
  local lm_pid=$!
  if python3 "$SCRIPT_DIR/check_costmap.py"; then
    true
  else
    FAIL=1
    echo "--- costmap logs ---"
    tail -15 "$LOG_DIR/costmap_controller.log" "$LOG_DIR/costmap_lifecycle.log" 2>/dev/null || true
  fi
  cleanup_pids "$lm_pid" "$ctrl_pid" "$planner_pid" "$map_pid"
  sleep 1
}

PHASES="${PHASES:-amcl,planner,costmap}"
PHASES="${PHASES//,/ }"
for phase in $PHASES; do
  case "$phase" in
    amcl) run_amcl ;;
    planner) run_planner ;;
    costmap) run_costmap ;;
    *) echo "unknown phase: $phase"; FAIL=1 ;;
  esac
done

echo
if [ "$FAIL" -eq 0 ]; then
  echo "NAV2_OFFLINE_CHECKS: PASS"
else
  echo "NAV2_OFFLINE_CHECKS: FAIL (logs in $LOG_DIR)"
fi
exit "$FAIL"
