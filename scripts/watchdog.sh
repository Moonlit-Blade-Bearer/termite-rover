#!/usr/bin/env bash
# 宿主机看门狗（systemd timer 每 2 分钟调用一次）：
#   0) wlan0 DHCP IP 变化 → docker restart termite_ros2 + 重启 Foxglove 桥（若在跑）
#      （主栈 CycloneDDS 已固定绑 docker0，此项是兜底：保证 DDS/桥始终按新网络重新就绪）
#   1) 容器没跑 → docker start
#   2) /odom_raw 连续 3 次无数据 → docker restart（对付"进程活着但 ROS 卡死"）
#   注意：odom_publisher 实际发布的原始里程计话题是 /odom_raw，
#        EKF 融合后的结果是 /odometry/filtered，不存在 /odom 这个话题。
set -u

C=termite_ros2
STATE_DIR="${STATE_DIR:-/var/lib}"
STATE="$STATE_DIR/termite-watchdog.fail"
IP_STATE="$STATE_DIR/termite-watchdog.wlan0_ip"
FOXGLOVE_SCRIPT="${FOXGLOVE_SCRIPT:-/home/chl/termite-rover/scripts/foxglove_bridge.sh}"
ROS='source /opt/ros/humble/install/setup.bash && source /root/ros2_ws/install/setup.bash && export ROS_DOMAIN_ID=42'

log() { logger -t termite-watchdog "$*"; }

# ---- 0) wlan0 IP 变化检测 ----
CUR_IP="$(ip -4 -o addr show dev wlan0 2>/dev/null | awk '{print $4}' | head -1)"
if [ -n "$CUR_IP" ]; then
  PREV_IP="$(cat "$IP_STATE" 2>/dev/null || true)"
  if [ "$PREV_IP" != "$CUR_IP" ]; then
    echo "$CUR_IP" > "$IP_STATE"
    UP_S="$(cut -d. -f1 /proc/uptime 2>/dev/null || echo 0)"
    if [ -n "$PREV_IP" ] && [ "${UP_S:-0}" -ge 300 ]; then
      log "wlan0 IP 变化：$PREV_IP → $CUR_IP，重启容器和 Foxglove 桥"
      docker restart "$C" >/dev/null 2>&1 || docker start "$C" >/dev/null 2>&1
      echo 0 > "$STATE"
      if docker ps --format '{{.Names}}' | grep -qx termite_foxglove_bridge; then
        bash "$FOXGLOVE_SCRIPT" --stop >/dev/null 2>&1 || true
        bash "$FOXGLOVE_SCRIPT" --detach >/dev/null 2>&1 || true
        log "Foxglove 桥已随 IP 变化重启"
      fi
      exit 0
    elif [ -n "$PREV_IP" ]; then
      log "开机早期检测到 wlan0 IP 变化：$PREV_IP → $CUR_IP（不额外重启，等待栈自行就绪）"
    else
      log "首次记录 wlan0 IP：$CUR_IP"
    fi
  fi
fi

if ! docker inspect -f '{{.State.Running}}' "$C" 2>/dev/null | grep -q true; then
  log "容器未运行，执行 docker start"
  docker start "$C" >/dev/null 2>&1
  echo 0 > "$STATE"
  exit 0
fi

# 控制板没插（/dev/rrc 不存在）时，/odom_raw 必然没有，重启容器也没用，跳过
if [ ! -e /dev/rrc ]; then
  log "控制板 /dev/rrc 未就绪，跳过心跳检查"
  echo 0 > "$STATE"
  exit 0
fi

if docker exec "$C" bash -lc "$ROS && timeout 8 ros2 topic hz /odom_raw 2>/dev/null | grep -q average"; then
  echo 0 > "$STATE"
else
  n=$(cat "$STATE" 2>/dev/null || echo 0)
  n=$((n + 1))
  echo "$n" > "$STATE"
  log "/odom_raw 无数据（连续 $n 次）"
  if [ "$n" -ge 3 ]; then
    log "连续 3 次无数据，重启容器"
    docker restart "$C" >/dev/null 2>&1
    echo 0 > "$STATE"
  fi
fi

# ---- 雷达/激光雷达断流自愈（USB Hub 重枚举后节点进程仍在但串口 fd 失效）----
# 连续 2 轮无数据就 pkill 对应节点，launch 的 respawn=True 会自动拉起并重开串口。
check_topic() {
  local topic="$1" state="$2" pat="$3" timeout_s="${4:-12}"
  if docker exec "$C" bash -lc "$ROS && timeout $timeout_s ros2 topic hz $topic 2>/dev/null | grep -q average"; then
    rm -f "$state"
    return 0
  fi
  local cnt=0
  [ -f "$state" ] && cnt="$(cat "$state" 2>/dev/null || echo 0)"
  cnt=$((cnt + 1))
  echo "$cnt" > "$state"
  log "$topic 无数据（连续 $cnt 次）"
  if [ "$cnt" -ge 2 ]; then
    log "$topic 连续 2 次无数据，重启节点 $pat"
    docker exec "$C" bash -lc "pkill -TERM -f '$pat' >/dev/null 2>&1 || true" >/dev/null 2>&1 || true
    rm -f "$state"
  fi
}

check_topic /termite/detection "$STATE_DIR/termite-watchdog.radar_fail" 'termite_detector --ros-[a]rgs' 12
check_topic /scan "$STATE_DIR/termite-watchdog.lidar_fail" 'rplidar_node --ros-[a]rgs' 12
