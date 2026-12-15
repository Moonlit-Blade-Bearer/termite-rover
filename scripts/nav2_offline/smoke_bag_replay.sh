#!/bin/bash
# 在 Jetson 宿主机上运行（需要 termite_ros2 + termite-nav2:humble 镜像）：
# 1) 在隔离 domain 43 回放静止 bag 的 /scan + /clock（rate 0.5）
# 2) 在另一个容器里用 USE_SIM_TIME=true 起假 TF + nav2_auto use_amcl:=true use_mux:=true
# 3) 校验 map_server/AMCL/planner/controller/mux 全链路启动；不触碰 domain 42
set -u

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
BAG_NAME="${BAG_NAME:-static_full_20261215}"
BAG_CONTAINER_PATH="/root/ros2_ws/bags/$BAG_NAME"
BAG_LOG="/tmp/nav2_bag_play_smoke.log"

if [ ! -f "/home/chl/ros2_ws/bags/$BAG_NAME/metadata.yaml" ]; then
  echo "FAIL: bag not found: /home/chl/ros2_ws/bags/$BAG_NAME"
  exit 1
fi

docker exec termite_ros2 bash -lc "
source /opt/ros/humble/install/setup.bash 2>/dev/null || source /opt/ros/humble/setup.bash
source /root/ros2_ws/install/setup.bash 2>/dev/null || true
export ROS_DOMAIN_ID=43
timeout -s INT 110 ros2 bag play $BAG_CONTAINER_PATH \
  --topics /scan --clock -r 0.5 --disable-keyboard-controls" > "$BAG_LOG" 2>&1 &
BAGPID=$!
sleep 2

docker run --rm --net host --ipc host --cpus=2 \
  -e ROS_DOMAIN_ID=43 -e ROS_LOCALHOST_ONLY=0 \
  -e USE_SIM_TIME=true -e PROBE_DURATION="${PROBE_DURATION:-10}" \
  -v /home/chl/ros2_ws:/root/ros2_ws \
  -v "$SCRIPT_DIR:/opt/nav2_offline:ro" \
  termite-nav2:humble bash /opt/nav2_offline/smoke_amcl_launch.sh
RC=$?

docker exec termite_ros2 pkill -INT -f "ros2 bag play $BAG_CONTAINER_PATH" 2>/dev/null || true
wait "$BAGPID" 2>/dev/null || true
echo "== bag play log tail =="
tail -8 "$BAG_LOG"
exit "$RC"
