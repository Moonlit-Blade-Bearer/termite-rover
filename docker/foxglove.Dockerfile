# Foxglove WebSocket 桥镜像（离线兼容版）：在 termite-nav2:humble 上安装
# foxglove_bridge 0.8.5（支持 legacy foxglove.websocket.v1，配免登录的 Foxglove Studio 1.87.0）
# 与 vision_msgs；只给 PC 端远程看实时话题，不启动导航、不发 /cmd_vel、不动底盘。
# 构建（Jetson 上，仓库根目录；只在首次或升级时需要）：
#   docker build -f docker/foxglove.Dockerfile -t termite-foxglove:humble docker/
# 运行：
#   bash ~/termite-rover/scripts/foxglove_bridge.sh
FROM termite-nav2:humble

# 2025-08-15 ROS snapshot 里的 0.8.5 arm64 deb（仓库根目录未存二进制，构建时下载并校验 SHA256）
ADD http://snapshots.ros.org/humble/2025-08-15/ubuntu/pool/main/r/ros-humble-foxglove-bridge/ros-humble-foxglove-bridge_0.8.5-1jammy.20250722.023443_arm64.deb /tmp/foxglove-bridge.deb

RUN echo "154d3fdf18ad00f2e448a44427507cd7ec11ee59564791fd214cfa53e4fa4187  /tmp/foxglove-bridge.deb" | sha256sum -c - \
 && apt-get update \
 && apt-get install -y --no-install-recommends \
      /tmp/foxglove-bridge.deb \
      ros-humble-vision-msgs \
 && rm -f /tmp/foxglove-bridge.deb \
 && rm -rf /var/lib/apt/lists/*

ENV ROS_DOMAIN_ID=42
ENV ROS_LOCALHOST_ONLY=0

EXPOSE 8765
CMD ["bash"]
