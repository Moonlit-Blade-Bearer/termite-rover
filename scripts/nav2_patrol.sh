#!/bin/bash
# T4.3 巡检航点脚本（在 Jetson 上跑，需已启动 Nav2 栈，ROS_DOMAIN_ID=42）。
# 用法：
#   bash ~/termite-rover/scripts/nav2_patrol.sh
#   bash ~/termite-rover/scripts/nav2_patrol.sh --goals 10 --retries 1 --goal-timeout 45
#   bash ~/termite-rover/scripts/nav2_patrol.sh --dry-run
set -u

docker run --rm --net host --ipc host --cpus=1 \
  -e ROS_DOMAIN_ID=42 -e ROS_LOCALHOST_ONLY=0 \
  -v /home/chl/ros2_ws:/root/ros2_ws \
  termite-nav2:humble bash -c '
    source /opt/ros/humble/setup.bash
    export PYTHONPATH="/root/ros2_ws/src/termite_bringup:${PYTHONPATH:-}"
    exec python3 -m termite_bringup.waypoint_patrol "$@"
  ' bash "$@"
