# 独立 Nav2 容器：不修改现有 termite_ros2 镜像/容器。
# 构建（Jetson 上）：
#   docker build -f docker/nav2.Dockerfile -t termite-nav2:humble .
# 运行（只共享 ROS 图，不接设备）：
#   docker run --rm -it --net host --ipc host \
#     -e ROS_DOMAIN_ID=42 \
#     -v /home/chl/ros2_ws:/root/ros2_ws \
#     termite-nav2:humble
FROM ros:humble-ros-base

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ros-humble-navigation2 \
      ros-humble-nav2-bringup \
 && rm -rf /var/lib/apt/lists/*

# 保持和现有栈一致的 DDS 环境；实际运行时可用 -e 覆盖。
ENV ROS_DOMAIN_ID=42
ENV ROS_LOCALHOST_ONLY=0

CMD ["bash"]
