#!/bin/bash
# 一键建图会话（在 Jetson 宿主机运行）：
#   1) 检查 termite_ros2 容器 / 三路传感器 / 里程计 / TF / 地图 / 电池 / 磁盘
#   2) 自动录 11 话题 bag（含 /wifi/csi、/wifi/csi/status）到 ~/ros2_ws/bags/map_<时间戳>/
#   3) 按 Enter（或 Ctrl-C，或 --duration N）结束并正常落盘
#   4) 自动用 termite-nav2:humble 的 map_saver_cli 保存地图到
#      ~/ros2_ws/maps/termite_map_<时间戳>.yaml/.pgm
#
# 用法：
#   bash mapping_session.sh                  # 交互：绕场后按 Enter / Ctrl-C
#   bash mapping_session.sh --duration 5     # 自动录 5 秒（测试用）
#   bash mapping_session.sh --no-save-map    # 只录包不存地图
set -u

HOST_WS="${HOST_WS:-/home/chl/ros2_ws}"
DURATION=""
SAVE_MAP=1
PREFLIGHT=1

usage() {
  cat <<'EOF'
用法: bash mapping_session.sh [选项]
  --duration N     自动录制 N 秒后结束（默认交互等待 Enter/Ctrl-C）
  --no-save-map    结束时只停 bag，不保存地图
  --no-preflight   跳过 ROS 话题自检（不建议）
  -h, --help       显示本帮助
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --duration)
      DURATION="${2:-}"
      shift 2
      ;;
    --duration=*)
      DURATION="${1#*=}"
      shift
      ;;
    --no-save-map)
      SAVE_MAP=0
      shift
      ;;
    --no-preflight)
      PREFLIGHT=0
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "未知参数：$1"
      usage
      exit 2
      ;;
  esac
done

if [ -n "$DURATION" ]; then
  case "$DURATION" in
    ''|*[!0-9]*)
      echo "FAIL: --duration 需要非负整数秒"
      exit 2
      ;;
  esac
fi

STAMP="$(date +%Y%m%d_%H%M%S)"
BAG_HOST="$HOST_WS/bags/map_$STAMP"
BAG_CONTAINER="/root/ros2_ws/bags/map_$STAMP"
MAP_HOST_BASE="$HOST_WS/maps/termite_map_$STAMP"
BAG_LOG="/tmp/mapping_bag_$STAMP.log"
MAP_LOG="/tmp/mapping_map_$STAMP.log"
BAG_EXEC_PID=""
BAG_STARTED=0
INTERRUPTED=0

# ---------- 前置检查 ----------
echo "===== 建图会话 $STAMP ====="
if ! command -v docker >/dev/null 2>&1; then
  echo "FAIL: 找不到 docker"
  exit 1
fi

if ! docker inspect termite_ros2 >/dev/null 2>&1; then
  echo "FAIL: 容器 termite_ros2 不存在"
  exit 1
fi
RUNNING="$(docker inspect -f '{{.State.Running}}' termite_ros2 2>/dev/null || echo false)"
if [ "$RUNNING" != "true" ]; then
  echo "FAIL: 容器 termite_ros2 未运行"
  exit 1
fi
HEALTH="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' termite_ros2 2>/dev/null || echo unknown)"
echo "[preflight] container=running health=$HEALTH"
if [ "$HEALTH" != "healthy" ] && [ "$HEALTH" != "none" ]; then
  echo "[preflight] WARN: 容器健康状态=$HEALTH（仍继续）"
fi

if docker exec termite_ros2 pgrep -f "ros2 bag record" >/dev/null 2>&1; then
  echo "FAIL: 容器里已经有 ros2 bag record 在运行，先停掉再建图"
  exit 1
fi

mkdir -p "$HOST_WS/bags" "$HOST_WS/maps"
FREE_MB="$(df -Pm "$HOST_WS" | awk 'NR==2 {print $4}')"
if [ -z "$FREE_MB" ] || [ "$FREE_MB" -lt 1024 ]; then
  echo "FAIL: 磁盘剩余不足 1GB（free=${FREE_MB:-?}MB）"
  exit 1
elif [ "$FREE_MB" -lt 2048 ]; then
  echo "[preflight] WARN: 磁盘剩余 ${FREE_MB}MB（建议 >2GB）"
else
  echo "[preflight] disk_free=${FREE_MB}MB"
fi

if [ "$PREFLIGHT" -eq 1 ]; then
  echo "[preflight] 5s ROS 话题采样中 ..."
  docker exec -i termite_ros2 bash -c '
    source /opt/ros/humble/install/setup.bash 2>/dev/null || source /opt/ros/humble/setup.bash
    source /root/ros2_ws/install/setup.bash 2>/dev/null || true
    export ROS_DOMAIN_ID=42
    python3 -
  ' <<'PY'
import json
import sys
import time
import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, DurabilityPolicy, ReliabilityPolicy
from sensor_msgs.msg import LaserScan, Imu
from nav_msgs.msg import Odometry, OccupancyGrid
from tf2_msgs.msg import TFMessage
from std_msgs.msg import UInt16
from vision_msgs.msg import Detection2DArray
from termite_interfaces.msg import TermiteDetection, WifiCsi

class Preflight(Node):
    def __init__(self):
        super().__init__('mapping_preflight')
        self.c = {k: 0 for k in ['scan', 'vision', 'radar', 'csi', 'odom', 'odom_raw', 'tf', 'map', 'imu', 'bat']}
        self.bat = None
        self.map_info = None
        tl = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                        durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.create_subscription(LaserScan, '/scan', lambda m: self.inc('scan'), 10)
        self.create_subscription(Detection2DArray, '/detections', lambda m: self.inc('vision'), 10)
        self.create_subscription(TermiteDetection, '/termite/detection', lambda m: self.inc('radar'), 10)
        self.create_subscription(WifiCsi, '/wifi/csi', lambda m: self.inc('csi'), 10)
        self.create_subscription(Odometry, '/odometry/filtered', lambda m: self.inc('odom'), 10)
        self.create_subscription(Odometry, '/odom_raw', lambda m: self.inc('odom_raw'), 10)
        self.create_subscription(TFMessage, '/tf', lambda m: self.inc('tf'), 10)
        self.create_subscription(OccupancyGrid, '/map', self.on_map, tl)
        self.create_subscription(Imu, '/ros_robot_controller/imu_raw', lambda m: self.inc('imu'), 10)
        self.create_subscription(UInt16, '/ros_robot_controller/battery', self.on_bat, 10)

    def inc(self, key):
        self.c[key] += 1

    def on_map(self, m):
        self.inc('map')
        self.map_info = (m.header.frame_id, m.info.width, m.info.height)

    def on_bat(self, m):
        self.inc('bat')
        self.bat = int(m.data)

def main():
    window = 5.0
    rclpy.init()
    node = Preflight()
    t0 = time.time()
    while time.time() - t0 < window:
        rclpy.spin_once(node, timeout_sec=0.05)
    dt = time.time() - t0
    hz = {k: node.c[k] / dt for k in node.c}
    fails = []
    warns = []
    if hz['scan'] < 3.0:
        fails.append('/scan %.2fHz < 3Hz' % hz['scan'])
    if hz['odom'] < 5.0:
        fails.append('/odometry/filtered %.2fHz < 5Hz' % hz['odom'])
    if hz['tf'] <= 0.0:
        fails.append('/tf 0Hz')
    if node.c['map'] < 1 or node.map_info is None:
        fails.append('/map 未收到')
    if hz['vision'] < 2.0:
        warns.append('/detections %.2fHz 偏低（K230 未出帧？）' % hz['vision'])
    if hz['radar'] < 0.2:
        warns.append('/termite/detection %.2fHz 偏低（雷达未出数？）' % hz['radar'])
    if hz['csi'] < 10.0:
        warns.append('/wifi/csi %.2fHz 偏低/无数据（ESP32-S3 未接或未连 LM90？）' % hz['csi'])
    if hz['imu'] < 5.0:
        warns.append('/ros_robot_controller/imu_raw %.2fHz 偏低' % hz['imu'])
    if node.bat is None:
        warns.append('未收到 /ros_robot_controller/battery')
    elif node.bat < 12000:
        warns.append('电池电压 %dmV 偏低，绕场建图前建议充电' % node.bat)
    result = {
        'scan_hz': round(hz['scan'], 2),
        'vision_hz': round(hz['vision'], 2),
        'radar_hz': round(hz['radar'], 2),
        'wifi_csi_hz': round(hz['csi'], 2),
        'odom_hz': round(hz['odom'], 2),
        'odom_raw_hz': round(hz['odom_raw'], 2),
        'tf_hz': round(hz['tf'], 2),
        'map_msgs': node.c['map'],
        'map_info': node.map_info,
        'imu_hz': round(hz['imu'], 2),
        'battery_mv': node.bat,
    }
    print('[preflight] ' + json.dumps(result, sort_keys=True), flush=True)
    for w in warns:
        print('[preflight] WARN: ' + w, flush=True)
    for f in fails:
        print('[preflight] FAIL: ' + f, flush=True)
    node.destroy_node()
    rclpy.shutdown()
    sys.exit(1 if fails else 0)


if __name__ == '__main__':
    main()
PY
  PRE_RC=$?
  if [ "$PRE_RC" -ne 0 ]; then
    echo "FAIL: 建图前自检未通过，未开始录包"
    exit 1
  fi
else
  echo "[preflight] skipped"
fi

# ---------- 开始录包 ----------
echo
echo "===== 开始录包 ====="
echo "bag: $BAG_HOST"
echo "手柄接收器应插 RRC-M4 USB HOST；按住 LB，左摇杆低速绕场（≤0.15 m/s）"
echo "Jetson 上不要启动 joy_teleop / teleop.launch.py"
docker exec termite_ros2 bash -c "
  source /opt/ros/humble/install/setup.bash 2>/dev/null || source /opt/ros/humble/setup.bash
  source /root/ros2_ws/install/setup.bash 2>/dev/null || true
  export ROS_DOMAIN_ID=42
  exec ros2 bag record -o $BAG_CONTAINER \
    /scan /tf /tf_static /odometry/filtered /odom_raw /map \
    /ros_robot_controller/imu_raw /detections /termite/detection \
    /wifi/csi /wifi/csi/status
" > "$BAG_LOG" 2>&1 &
BAG_EXEC_PID=$!
BAG_STARTED=1
# 等待 rosbag2 真正建立 .db3 再开始计时（docker exec/python 启动可能要 2~4s）
BAG_READY=0
for _ in $(seq 1 40); do
  if ls "$BAG_HOST"/*.db3 >/dev/null 2>&1; then
    BAG_READY=1
    break
  fi
  if ! kill -0 "$BAG_EXEC_PID" 2>/dev/null; then
    break
  fi
  sleep 0.25
done
if [ "$BAG_READY" -ne 1 ]; then
  echo "FAIL: ros2 bag record 未能开始写包"
  tail -20 "$BAG_LOG"
  kill "$BAG_EXEC_PID" 2>/dev/null || true
  exit 1
fi
echo "[bag] 录制中（pid=$BAG_EXEC_PID，日志=$BAG_LOG）"

trap 'INTERRUPTED=1' INT TERM
if [ -n "$DURATION" ]; then
  echo "[session] 自动录制 ${DURATION}s ..."
  sleep "$DURATION" 2>/dev/null || true
else
  echo "[session] 绕场建图；结束后按 Enter（或 Ctrl-C）停止并保存地图 ..."
  read -r _ || true
fi

# ---------- 停止录包 ----------
echo
echo "===== 停止录包 ====="
docker exec termite_ros2 pkill -INT -f "ros2 bag record -o $BAG_CONTAINER" 2>/dev/null || true
for _ in $(seq 1 30); do
  if ! kill -0 "$BAG_EXEC_PID" 2>/dev/null; then
    break
  fi
  sleep 0.5
done
if kill -0 "$BAG_EXEC_PID" 2>/dev/null; then
  echo "[bag] SIGINT 未及时结束，发送 SIGTERM"
  docker exec termite_ros2 pkill -TERM -f "ros2 bag record -o $BAG_CONTAINER" 2>/dev/null || true
  sleep 1
fi
wait "$BAG_EXEC_PID" 2>/dev/null || true
BAG_STARTED=0

if [ ! -f "$BAG_HOST/metadata.yaml" ]; then
  echo "FAIL: bag metadata.yaml 未生成（录制可能异常）"
  tail -20 "$BAG_LOG"
  exit 1
fi
BAG_SIZE="$(du -sh "$BAG_HOST" | awk '{print $1}')"
echo "[bag] OK: $BAG_HOST（$BAG_SIZE）"

# ---------- 保存地图 ----------
SAVE_RC=0
if [ "$SAVE_MAP" -eq 1 ]; then
  echo
  echo "===== 保存地图 ====="
  docker run --rm --net host --ipc host --cpus=2 \
    -e ROS_DOMAIN_ID=42 -e ROS_LOCALHOST_ONLY=0 \
    -v "$HOST_WS:/root/ros2_ws" \
    termite-nav2:humble bash -c "
      source /opt/ros/humble/setup.bash
      ros2 run nav2_map_server map_saver_cli \
        -f /root/ros2_ws/maps/termite_map_$STAMP --mode trinary
    " > "$MAP_LOG" 2>&1 || SAVE_RC=$?
  if [ "$SAVE_RC" -ne 0 ] || [ ! -f "${MAP_HOST_BASE}.yaml" ] || [ ! -f "${MAP_HOST_BASE}.pgm" ]; then
    echo "FAIL: 地图保存失败（rc=$SAVE_RC）"
    tail -20 "$MAP_LOG"
    exit 1
  fi
  echo "[map] OK: ${MAP_HOST_BASE}.yaml / .pgm"
fi

echo
echo "===== 建图会话结束 ====="
echo "bag: $BAG_HOST"
if [ "$SAVE_MAP" -eq 1 ]; then
  echo "map: ${MAP_HOST_BASE}.yaml (+ .pgm)"
  echo "下一步：确认地图后把 nav2_params.yaml 的 map_server.yaml_filename 指到新图，"
  echo "        再跑 scripts/nav2_offline/run_on_jetson.ps1 复检完整地图。"
fi
exit 0
