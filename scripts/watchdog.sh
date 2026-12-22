#!/usr/bin/env bash
# 宿主机看门狗（systemd timer 每 2 分钟调用一次）：
#   0) K230 脉冲捕获服务自检：服务没跑就 systemctl start；日志长时间不更新只记日志告警
#       （可能是 K230 没接/脉冲停止，不盲目重启；/detections 会自动回退旧 OffsetEstimator）
#   1) wlan0 DHCP IP 变化 → docker restart termite_ros2 + 重启 Foxglove 桥（若在跑）
#      （主栈 CycloneDDS 已固定绑 docker0，此项是兜底：保证 DDS/桥始终按新网络重新就绪）
#   2) 容器没跑 → docker start
#   3) 一次 6s 轻量 rclpy 探针同时看 /odom_raw、/termite/detection、/scan、/detections
#      （探针用 nice -n 19；旧版每轮串行起 3 个 ros2 CLI/topic hz 进程，每次 ~30s，
#        在 4 核 Jetson 上会明显抢占 CPU，导致检测雷达推理延迟尖峰）
#   4) /odom_raw 连续 3 轮无数据 → docker restart 容器
#      /termite/detection、/scan 连续 2 轮无数据 → pkill 对应节点，launch respawn 重开串口
#      /detections 连续 2 轮无数据：/dev/k230 存在先重拉 vision_receiver；仍无数据（再 2 轮）
#      则调用 reset_k230_usb.sh 按 1209:abd1 USB 设备节点复位；再不行只记日志等人工；设备不在只记日志
#   注意：odom_publisher 实际发布的原始里程计话题是 /odom_raw，
#        EKF 融合后的结果是 /odometry/filtered，不存在 /odom 这个话题。
set -u

C=termite_ros2
STATE_DIR="${STATE_DIR:-/var/lib}"
STATE="$STATE_DIR/termite-watchdog.fail"
IP_STATE="$STATE_DIR/termite-watchdog.wlan0_ip"
RADAR_STATE="$STATE_DIR/termite-watchdog.radar_fail"
LIDAR_STATE="$STATE_DIR/termite-watchdog.lidar_fail"
VISION_STATE="$STATE_DIR/termite-watchdog.vision_fail"
VISION_RESTART_MARK="$STATE_DIR/termite-watchdog.vision_restarted"
K230_DEV="${K230_DEV:-/dev/k230}"
K230_RESET_SCRIPT="${K230_RESET_SCRIPT:-/home/chl/termite-rover/scripts/reset_k230_usb.sh}"
PULSE_UNIT="${PULSE_UNIT:-termite-k230-pulse.service}"
PULSE_LOG="${PULSE_LOG:-/home/chl/ros2_ws/k230_pulses.log}"
PULSE_STALE_SEC="${PULSE_STALE_SEC:-5}"
FOXGLOVE_SCRIPT="${FOXGLOVE_SCRIPT:-/home/chl/termite-rover/scripts/foxglove_bridge.sh}"
ROS='source /opt/ros/humble/install/setup.bash && source /root/ros2_ws/install/setup.bash && export ROS_DOMAIN_ID=42'

log() { logger -t termite-watchdog "$*"; }

reset_topic_states() {
  rm -f "$RADAR_STATE" "$LIDAR_STATE" "$VISION_STATE" "$VISION_RESTART_MARK"
}

check_k230_pulse() {
  if ! systemctl is-active --quiet "$PULSE_UNIT" 2>/dev/null; then
    log "K230 脉冲捕获服务未运行（$PULSE_UNIT），尝试 systemctl start"
    if systemctl start "$PULSE_UNIT" >/dev/null 2>&1; then
      log "K230 脉冲捕获服务已启动"
    else
      log "K230 脉冲捕获服务启动失败（$PULSE_UNIT）"
    fi
    return 0
  fi
  if [ ! -f "$PULSE_LOG" ]; then
    log "K230 脉冲日志不存在：$PULSE_LOG（K230 未接或服务异常？）"
    return 0
  fi
  local now_s mtime_s age_s
  now_s="$(date +%s)"
  mtime_s="$(stat -c %Y "$PULSE_LOG" 2>/dev/null || echo 0)"
  case "$mtime_s" in ''|*[!0-9]*) mtime_s=0 ;; esac
  age_s=$((now_s - mtime_s))
  if [ "$age_s" -gt "$PULSE_STALE_SEC" ]; then
    log "K230 脉冲日志已 ${age_s}s 未更新（$PULSE_LOG；K230 未接或脉冲停止？不自动重启，/detections 会回退 OffsetEstimator）"
  fi
}

# ---- 0) K230 脉冲捕获服务自检 ----
check_k230_pulse

# ---- 1) wlan0 IP 变化检测 ----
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
      reset_topic_states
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
  reset_topic_states
  exit 0
fi

# 控制板没插（/dev/rrc 不存在）时，/odom_raw 必然没有，重启容器也没用，跳过
if [ ! -e /dev/rrc ]; then
  log "控制板 /dev/rrc 未就绪，跳过心跳检查"
  echo 0 > "$STATE"
  exit 0
fi

# ---- 单次轻量探针：四路话题计数（最多 6s，全部见过即提前结束）----
odom_raw=0
radar=0
scan=0
vision=0
probe_out="$(timeout 25 docker exec -i "$C" bash -lc "$ROS && nice -n 19 python3 -" <<'PY'
import time


def _make_counter(counts, key):
    def _cb(_msg):
        counts[key] += 1
    return _cb


def main():
    import rclpy
    from rclpy.node import Node
    from nav_msgs.msg import Odometry
    from sensor_msgs.msg import LaserScan
    from vision_msgs.msg import Detection2DArray
    from termite_interfaces.msg import TermiteDetection

    counts = {'odom_raw': 0, 'radar': 0, 'scan': 0, 'vision': 0}
    rclpy.init()
    node = Node('watchdog_probe')
    node.create_subscription(Odometry, '/odom_raw',
                             _make_counter(counts, 'odom_raw'), 10)
    node.create_subscription(TermiteDetection, '/termite/detection',
                             _make_counter(counts, 'radar'), 10)
    node.create_subscription(LaserScan, '/scan',
                             _make_counter(counts, 'scan'), 10)
    node.create_subscription(Detection2DArray, '/detections',
                             _make_counter(counts, 'vision'), 10)
    t0 = time.monotonic()
    while time.monotonic() - t0 < 6.0 and rclpy.ok():
        rclpy.spin_once(node, timeout_sec=0.05)
        if all(v > 0 for v in counts.values()):
            break
    node.destroy_node()
    rclpy.shutdown()
    for key in ('odom_raw', 'radar', 'scan', 'vision'):
        print('%s=%d' % (key, counts[key]))


if __name__ == '__main__':
    main()
PY
)"
probe_rc=$?
if [ "$probe_rc" -ne 0 ]; then
  log "看门狗探针异常（rc=$probe_rc），本轮按四路无数据处理"
fi
while IFS='=' read -r key val; do
  case "${val:-0}" in
    ''|*[!0-9]*) val=0 ;;
  esac
  case "$key" in
    odom_raw) odom_raw="$val" ;;
    radar) radar="$val" ;;
    scan) scan="$val" ;;
    vision) vision="$val" ;;
  esac
done <<< "$probe_out"

# ---- /odom_raw：连续 3 轮无数据重启容器 ----
if [ "$odom_raw" -gt 0 ]; then
  echo 0 > "$STATE"
else
  n="$(cat "$STATE" 2>/dev/null || echo 0)"
  case "$n" in ''|*[!0-9]*) n=0 ;; esac
  n=$((n + 1))
  echo "$n" > "$STATE"
  log "/odom_raw 无数据（连续 $n 次）"
  if [ "$n" -ge 3 ]; then
    log "连续 3 次无数据，重启容器"
    docker restart "$C" >/dev/null 2>&1
    echo 0 > "$STATE"
    reset_topic_states
    exit 0
  fi
fi

# ---- 雷达/激光雷达：连续 2 轮无数据 pkill 节点，launch respawn 重开串口 ----
check_topic_fail() {
  local topic="$1" state="$2" count="$3" pattern="$4"
  if [ "$count" -gt 0 ]; then
    rm -f "$state"
    return 0
  fi
  local cnt=0
  [ -f "$state" ] && cnt="$(cat "$state" 2>/dev/null || echo 0)"
  case "$cnt" in ''|*[!0-9]*) cnt=0 ;; esac
  cnt=$((cnt + 1))
  echo "$cnt" > "$state"
  log "$topic 无数据（连续 $cnt 次）"
  if [ "$cnt" -ge 2 ]; then
    log "$topic 连续 2 次无数据，重启节点 $pattern"
    docker exec "$C" bash -lc "pkill -TERM -f '$pattern' >/dev/null 2>&1 || true" >/dev/null 2>&1 || true
    rm -f "$state"
  fi
}

check_topic_fail /termite/detection "$RADAR_STATE" "$radar" 'termite_detector --ros-[a]rgs'
check_topic_fail /scan "$LIDAR_STATE" "$scan" 'rplidar_node --ros-[a]rgs'

# ---- K230 视觉升级策略：连续 2 轮无数据 → 重拉 vision_receiver → 仍无数据 → 复位 K230 USB → 再不行只告警 ----
if [ "$vision" -gt 0 ]; then
  rm -f "$VISION_STATE" "$VISION_RESTART_MARK"
else
  vcnt=0
  [ -f "$VISION_STATE" ] && vcnt="$(cat "$VISION_STATE" 2>/dev/null || echo 0)"
  case "$vcnt" in ''|*[!0-9]*) vcnt=0 ;; esac
  vcnt=$((vcnt + 1))
  echo "$vcnt" > "$VISION_STATE"
  log "/detections 无数据（连续 $vcnt 次）"
  if [ "$vcnt" -ge 2 ]; then
    if [ -e "$K230_DEV" ]; then
      stage=0
      [ -f "$VISION_RESTART_MARK" ] && stage="$(cat "$VISION_RESTART_MARK" 2>/dev/null || echo 0)"
      case "$stage" in ''|*[!0-9]*) stage=0 ;; esac
      if [ "$stage" -eq 0 ]; then
        log "/detections 连续 2 次无数据，重启节点 vision_receiver --ros-[a]rgs"
        docker exec "$C" bash -lc "pkill -TERM -f 'vision_receiver --ros-[a]rgs' >/dev/null 2>&1 || true" >/dev/null 2>&1 || true
        echo 1 > "$VISION_RESTART_MARK"
      elif [ "$stage" -eq 1 ]; then
        log "vision_receiver 重启后 /detections 仍无数据，尝试复位 K230 USB（$K230_DEV）"
        reset_out="$(bash "$K230_RESET_SCRIPT" --dev "$K230_DEV" 2>&1)"
        reset_rc=$?
        if [ "$reset_rc" -eq 0 ]; then
          log "K230 USB 复位完成：$reset_out"
        else
          log "K230 USB 复位失败（rc=$reset_rc）：$reset_out"
        fi
        echo 2 > "$VISION_RESTART_MARK"
      else
        log "/detections 仍无数据（已重启 vision_receiver 并尝试复位 K230 USB，等待人工检查/重插）"
      fi
    else
      log "/detections 连续 2 次无数据，但 K230 设备 $K230_DEV 不存在，跳过重启/复位（等待枚举/重插）"
      rm -f "$VISION_RESTART_MARK"
    fi
    rm -f "$VISION_STATE"
  fi
fi
