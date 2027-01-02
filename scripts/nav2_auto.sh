#!/bin/bash
# Nav2 自动导航一键启动（Jetson 上运行）。
# /cmd_vel 由 termite_ros2 基础栈常驻的 cmd_vel_mux 独占；这里不再起 mux
# （只有隔离离线测试才手动传 use_mux:=true）。
# 默认 use_amcl:=false（用现有 slam_toolbox 的 /map + map->odom），
# 需要 AMCL 定位时加参数 use_amcl:=true（先停掉 slam_toolbox）。
#
# 用法：
#   bash ~/termite-rover/scripts/nav2_auto.sh
#   bash ~/termite-rover/scripts/nav2_auto.sh use_amcl:=true initial_pose_x:=1.2 initial_pose_yaw:=-1.57
set -u

docker run --rm -it --net host --ipc host --cpus=2 \
  -e ROS_DOMAIN_ID=42 -e ROS_LOCALHOST_ONLY=0 \
  -v /home/chl/ros2_ws:/root/ros2_ws \
  termite-nav2:humble bash -lc '
    source /opt/ros/humble/setup.bash
    exec ros2 launch /root/ros2_ws/src/termite_bringup/launch/nav2_auto.launch.py \
      params_file:=/root/ros2_ws/src/termite_bringup/config/nav2_params.yaml \
      mux_params:=/root/ros2_ws/src/termite_bringup/config/cmd_vel_mux.yaml \
      termite_src:=/root/ros2_ws/src/termite_bringup \
      use_sim_time:=false "$@"
  ' -- "$@"
