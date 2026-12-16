#!/bin/bash
# 启动 Foxglove 只读 WebSocket 桥（在 Jetson 宿主机运行）：
#   - 独立容器 termite-foxglove:humble，只读订阅 ROS_DOMAIN_ID=42 的实时话题
#   - 不动 termite_ros2、不启动导航、不发 /cmd_vel
#   - 能力限制 capabilities=[connectionGraph]：客户端只能看，不能发布命令/调服务
#   - PC 端 Foxglove Studio 连接 ws://<Jetson IP>:8765（见 docs/Foxglove与RemoteSSH.md）
# 首次使用前先构建镜像（0.8.5 legacy 桥，配 Foxglove Studio 1.87.0 离线免登录）：
#   docker build -f docker/foxglove.Dockerfile -t termite-foxglove:humble docker/
#
# 用法：
#   bash ~/termite-rover/scripts/foxglove_bridge.sh            # 前台启动（Ctrl-C 停止）
#   bash ~/termite-rover/scripts/foxglove_bridge.sh 8766       # 指定端口
#   bash ~/termite-rover/scripts/foxglove_bridge.sh --detach   # 后台常驻（供 GUI 连接）
#   bash ~/termite-rover/scripts/foxglove_bridge.sh --stop     # 停止后台容器
set -u

NAME="${FOXGLOVE_CONTAINER:-termite_foxglove_bridge}"
IMAGE="${FOXGLOVE_IMAGE:-termite-foxglove:humble}"

if [ "${1:-}" = "--stop" ]; then
  if docker rm -f "$NAME" >/dev/null 2>&1; then
    echo "已停止 Foxglove 桥容器：$NAME"
  else
    echo "没有找到运行中的 Foxglove 桥容器：$NAME"
  fi
  exit 0
fi

DETACH=0
if [ "${1:-}" = "--detach" ]; then
  DETACH=1
  shift
fi
PORT="${1:-8765}"

if ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
  echo "FAIL: 镜像 $IMAGE 不存在；先在 Jetson 仓库根目录构建："
  echo "  docker build -f docker/foxglove.Dockerfile -t $IMAGE docker/"
  exit 2
fi

if docker ps --format '{{.Names}}' | grep -qx "$NAME"; then
  echo "Foxglove 桥已在运行：$NAME（端口 8765；停止：bash $0 --stop）"
  exit 0
fi

# 主机断电重启后旧容器可能停在 Exited 状态，同名会冲突；先清掉（不碰 termite_ros2）
docker rm -f "$NAME" >/dev/null 2>&1 || true

DOCKER_OPTS=(--rm --name "$NAME" --net host --ipc host --cpus=1
  -e ROS_DOMAIN_ID=42 -e ROS_LOCALHOST_ONLY=0
  -e PYTHONDONTWRITEBYTECODE=1
  -v /home/chl/ros2_ws:/root/ros2_ws:ro)
IMAGE_CMD=("$IMAGE" bash -lc '
    source /opt/ros/humble/setup.bash
    if [ -f /root/ros2_ws/install/setup.bash ]; then
      source /root/ros2_ws/install/setup.bash 2>/dev/null
    fi
    exec ros2 launch foxglove_bridge foxglove_bridge_launch.xml \
      port:='"$PORT"' \
      capabilities:="[connectionGraph]"
  ')

if [ "$DETACH" -eq 1 ]; then
  docker rm -f "$NAME" >/dev/null 2>&1 || true
  docker run -d "${DOCKER_OPTS[@]}" "${IMAGE_CMD[@]}" >/dev/null || exit $?
  sleep 2
  if docker ps --format '{{.Names}}' | grep -qx "$NAME"; then
    echo "Foxglove 桥已后台启动：$NAME（端口 $PORT；停止：bash $0 --stop）"
    exit 0
  fi
  echo "FAIL: 后台容器未能保持运行，查看 docker logs $NAME"
  exit 1
fi

exec docker run "${DOCKER_OPTS[@]}" "${IMAGE_CMD[@]}"
