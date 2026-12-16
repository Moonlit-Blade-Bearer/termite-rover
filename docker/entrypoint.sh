#!/usr/bin/env bash
# 容器入口：补齐补丁 → 等串口 → 启动建图栈。
# 该进程是容器 PID 1（exec），launch 挂掉容器就退出，由 restart: unless-stopped 拉起。
# 注意：不能开 set -u，ROS 的 setup.bash 会引用未定义的 COLCON_TRACE。
set -o pipefail

source /opt/ros/humble/install/setup.bash
source /root/ros2_ws/install/setup.bash
export ROS_DOMAIN_ID="${ROS_DOMAIN_ID:-42}"

# 毫米波检测节点需要 torch：装在挂载卷 vendor/ 下，并借用宿主的 CUDA/cuDNN 库
export LD_LIBRARY_PATH="/usr/local/cuda-10.2/lib64:/root/ros2_ws/vendor/torch_libs${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export PYTHONPATH="/root/ros2_ws/vendor/torch_pkgs${PYTHONPATH:+:$PYTHONPATH}"

bash /root/docker/fixes.sh

# Jetson 无 RTC 电池：开机瞬间系统时间是 2000-01-01，NTP 要几十秒才校正。
# 不校时直接起节点，rosbag / TF / 传感器时间戳全是错的，所以先等年份正常（最多 60s）。
for _ in $(seq 1 60); do
  year=$(date +%Y)
  [ "$year" -ge 2025 ] && break
  sleep 1
done
if [ "$(date +%Y)" -ge 2025 ]; then
  echo "[entrypoint] 系统时间正常：$(date '+%F %T %Z')"
else
  echo "[entrypoint] 警告：60s 内未完成对时（当前 $(date '+%F %T')），继续启动"
fi

# 开机时 udev 可能还没建好 /dev/rrc 软链，最多等 30s
for _ in $(seq 1 30); do
  [ -e /dev/rrc ] && break
  sleep 1
done
[ -e /dev/rrc ] || echo "[entrypoint] 警告：/dev/rrc 未就绪，驱动会自行重试"

# 后台启动 RRC 遥测自愈守护：冷启动串口枚举竞态时，若 /dev/rrc 在但 IMU+battery
# 一直无数据，自动重拉 ros_robot_controller 节点（launch respawn 2s 重新开串口），
# 不需要重启整个容器。默认最多 3 次，数据恢复后计数清零。
if [ -f /root/docker/rrc_guard.py ]; then
  echo "[entrypoint] 启动 RRC 遥测自愈守护（rrc_guard.py）"
  python3 /root/docker/rrc_guard.py &
else
  echo "[entrypoint] 警告：/root/docker/rrc_guard.py 不存在，跳过 RRC 自愈守护"
fi

echo "[entrypoint] 启动 termite_bringup/mapping.launch.py"
exec ros2 launch termite_bringup mapping.launch.py
