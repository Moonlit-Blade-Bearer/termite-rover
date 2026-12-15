# Foxglove WebSocket 桥镜像：在 termite-nav2:humble 上补 foxglove_bridge / vision_msgs
# 只给 PC 端 Foxglove Studio 远程看实时话题；不启动导航、不发 /cmd_vel、不动底盘。
# 构建（Jetson 上，仓库根目录；只在首次或升级时需要）：
#   docker build -f docker/foxglove.Dockerfile -t termite-foxglove:humble docker/
# 运行：
#   bash ~/termite-rover/scripts/foxglove_bridge.sh
FROM termite-nav2:humble

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ros-humble-foxglove-bridge \
      ros-humble-vision-msgs \
 && rm -rf /var/lib/apt/lists/*

ENV ROS_DOMAIN_ID=42
ENV ROS_LOCALHOST_ONLY=0

EXPOSE 8765
CMD ["bash"]
