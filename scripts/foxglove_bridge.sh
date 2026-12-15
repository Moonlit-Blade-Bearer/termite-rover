#!/bin/bash
# 启动 Foxglove WebSocket 桥（在 Jetson 宿主机运行）：
#   - 独立容器 termite-foxglove:humble，只读订阅 ROS_DOMAIN_ID=42 的实时话题
#   - 不动 termite_ros2、不启动导航、不发 /cmd_vel
#   - PC 端 Foxglove Studio 连接 ws://<Jetson IP>:8765
# 首次使用前先构建镜像（仓库根目录）：
#   docker build -f docker/foxglove.Dockerfile -t termite-foxglove:humble docker/
#
# 用法：
#   bash ~/termite-rover/scripts/foxglove_bridge.sh
#   bash ~/termite-rover/scripts/foxglove_bridge.sh 8766
set -u

PORT="${1:-8765}"
IMAGE="${FOXGLOVE_IMAGE:-termite-foxglove:humble}"

if ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
  echo "FAIL: 镜像 $IMAGE 不存在；先在 Jetson 仓库根目录构建："
  echo "  docker build -f docker/foxglove.Dockerfile -t $IMAGE docker/"
  exit 2
fi

exec docker run --rm --net host --ipc host --cpus=1 \
  -e ROS_DOMAIN_ID=42 -e ROS_LOCALHOST_ONLY=0 \
  -e PYTHONDONTWRITEBYTECODE=1 \
  -v /home/chl/ros2_ws:/root/ros2_ws:ro \
  "$IMAGE" bash -lc '
    source /opt/ros/humble/setup.bash
    if [ -f /root/ros2_ws/install/setup.bash ]; then
      source /root/ros2_ws/install/setup.bash 2>/dev/null
    fi
    exec ros2 launch foxglove_bridge foxglove_bridge_launch.xml \
      port:='"$PORT"' \
      capabilities:="[connectionGraph]"
  '
