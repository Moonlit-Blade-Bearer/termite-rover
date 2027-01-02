#!/usr/bin/env bash
# 宿主机一键体检：容器 + ROS 直连探针（不走 ros2 CLI daemon，断电重启后也稳）。
# 用法：~/termite-rover/scripts/health.sh [--strict]
#   --strict：RESULT 为 WARN 时退出码 1（默认 WARN 仍返回 0，兼容现有调用）
set -u

STRICT=0
for arg in "$@"; do
  case "$arg" in
    --strict) STRICT=1 ;;
    -h|--help) echo "用法：$0 [--strict]"; exit 0 ;;
    *) echo "未知参数：$arg（用法：$0 [--strict]）" >&2; exit 2 ;;
  esac
done

C=termite_ros2
ROS='source /opt/ros/humble/install/setup.bash && source /root/ros2_ws/install/setup.bash && export ROS_DOMAIN_ID=42'

echo "=== 容器 ==="
docker ps --filter "name=$C" --format '{{.Names}}  {{.Status}}' || true

if ! docker inspect -f '{{.State.Running}}' "$C" 2>/dev/null | grep -q true; then
  echo "FAIL: $C 未运行"
  exit 1
fi

echo "=== K230 对时脉冲（宿主机） ==="
PULSE_UNIT="${PULSE_UNIT:-termite-k230-pulse.service}"
PULSE_LOG="${PULSE_LOG:-/home/chl/ros2_ws/k230_pulses.log}"
pulse_ok=1
if systemctl is-active --quiet "$PULSE_UNIT" 2>/dev/null; then
  if [ -s "$PULSE_LOG" ]; then
    now_s="$(date +%s)"
    mtime_s="$(stat -c %Y "$PULSE_LOG" 2>/dev/null || echo 0)"
    age_s=$((now_s - mtime_s))
    lines="$(wc -l < "$PULSE_LOG" 2>/dev/null || echo 0)"
    if [ "$age_s" -le 3 ]; then
      echo "K230 脉冲捕获: active（${lines} 行，最后更新 ${age_s}s 前）"
    else
      echo "K230 脉冲捕获: WARN（${age_s}s 未更新，${lines} 行；/detections 会回退旧 OffsetEstimator）"
      pulse_ok=0
    fi
  else
    echo "K230 脉冲捕获: WARN（日志为空/不存在：$PULSE_LOG）"
    pulse_ok=0
  fi
else
  echo "K230 脉冲捕获: WARN（服务未运行：$PULSE_UNIT）"
  pulse_ok=0
fi

echo "=== ROS 直连体检（6s 采样，不依赖 ros2 CLI daemon）==="
docker exec -i -e PULSE_OK="$pulse_ok" -e HEALTH_STRICT="$STRICT" "$C" bash -lc "$ROS && nice -n 19 python3 -" <<'PY'
import os
import sys
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from rclpy.time import Time
from geometry_msgs.msg import Twist
from sensor_msgs.msg import Imu, LaserScan
from nav_msgs.msg import OccupancyGrid, Odometry
from std_msgs.msg import UInt16
from tf2_msgs.msg import TFMessage
from vision_msgs.msg import Detection2DArray
from termite_interfaces.msg import TermiteDetection, WifiCsi
from tf2_ros import Buffer, TransformListener

DUR = 6.0


class Health(Node):
    def __init__(self):
        super().__init__('health_probe')
        self.c = {k: 0 for k in ['scan', 'odom', 'odom_raw', 'imu', 'bat',
                                  'det', 'radar', 'csi', 'tf', 'map', 'cmd']}
        self.bat_mv = None
        self.map_info = None
        tl = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                        durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.create_subscription(LaserScan, '/scan', lambda m: self.inc('scan'), 10)
        self.create_subscription(Odometry, '/odometry/filtered', lambda m: self.inc('odom'), 10)
        self.create_subscription(Odometry, '/odom_raw', lambda m: self.inc('odom_raw'), 10)
        self.create_subscription(Twist, '/cmd_vel', lambda m: self.inc('cmd'), 10)
        self.create_subscription(Imu, '/ros_robot_controller/imu_raw', lambda m: self.inc('imu'), 10)
        self.create_subscription(Detection2DArray, '/detections', lambda m: self.inc('det'), 10)
        self.create_subscription(TermiteDetection, '/termite/detection', lambda m: self.inc('radar'), 10)
        self.create_subscription(WifiCsi, '/wifi/csi', lambda m: self.inc('csi'), 10)
        self.create_subscription(TFMessage, '/tf', lambda m: self.inc('tf'), 10)
        self.create_subscription(OccupancyGrid, '/map', self.on_map, tl)
        self.create_subscription(UInt16, '/ros_robot_controller/battery', self.on_bat, 10)
        self.buffer = Buffer()
        self.listener = TransformListener(self.buffer, self)

    def inc(self, key):
        self.c[key] += 1

    def on_map(self, m):
        self.inc('map')
        self.map_info = (m.info.width, m.info.height, m.info.resolution)

    def on_bat(self, m):
        self.bat_mv = int(m.data)
        self.inc('bat')


rclpy.init()
node = Health()
t0 = time.monotonic()
while time.monotonic() - t0 < DUR:
    rclpy.spin_once(node, timeout_sec=0.05)
dt = max(time.monotonic() - t0, 0.001)
hz = {k: node.c[k] / dt for k in node.c}
bat = ('%.1f mV' % node.bat_mv) if node.bat_mv is not None else '无数据'
if node.bat_mv is not None and node.bat_mv < 12300:
    bat += '（偏低，建图建议 >=12300 mV）'
try:
    tr = node.buffer.lookup_transform('map', 'base_link', Time()).transform.translation
    tf_txt = 'map->base_link (%.3f, %.3f, %.3f)' % (tr.x, tr.y, tr.z)
    tf_ok = True
except Exception as exc:
    tf_txt = '失败：%s' % exc
    tf_ok = False
map_txt = '无数据'
if node.map_info:
    map_txt = '%dx%d res=%.3f' % node.map_info
print('%-32s %.2f Hz' % ('/scan', hz['scan']))
print('%-32s %.2f Hz' % ('/odometry/filtered', hz['odom']))
print('%-32s %.2f Hz' % ('/odom_raw', hz['odom_raw']))
print('%-32s %.2f Hz' % ('/cmd_vel', hz['cmd']))
print('%-32s %.2f Hz' % ('/ros_robot_controller/imu_raw', hz['imu']))
print('%-32s %s' % ('/ros_robot_controller/battery', bat))
print('%-32s %.2f Hz' % ('/detections', hz['det']))
print('%-32s %.2f Hz' % ('/termite/detection', hz['radar']))
print('%-32s %.2f Hz' % ('/wifi/csi', hz['csi']))
print('%-32s %s' % ('/map', map_txt))
print('%-32s %s (tf %.1f Hz)' % ('TF', tf_txt, hz['tf']))
pulse_ok = os.environ.get('PULSE_OK', '1') == '1'
has_all = (hz['scan'] > 0 and hz['odom'] > 0 and hz['odom_raw'] > 0 and
           hz['cmd'] > 0 and hz['imu'] > 0 and hz['bat'] > 0 and hz['det'] > 0 and
           hz['radar'] > 0 and node.map_info is not None and tf_ok and
           pulse_ok)
print('RESULT:', 'PASS' if has_all else 'WARN（有检查项未通过，按上面逐项排查）')
node.destroy_node()
rclpy.shutdown()
if not has_all and os.environ.get('HEALTH_STRICT', '0') == '1':
    sys.exit(10)
PY
rc=$?
if [ "$rc" -eq 10 ]; then
  # --strict 下 WARN → 退出码 1（RESULT 行已输出）
  exit 1
fi
if [ "$rc" -ne 0 ]; then
  echo "（体检探针执行失败 rc=$rc）"
  exit "$rc"
fi
