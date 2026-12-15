#!/bin/bash
# 在 Jetson 宿主机上运行（需要 termite-nav2:humble 镜像 + 已同步的 termite_bringup 源码）：
# 在隔离 ROS_DOMAIN_ID=43 用 mock NavigateToPose action server 验证 T4.3 巡检客户端：
#   - --goals 10 --retries 1 --goal-timeout 1.2：wp1 首次 abort 重试、wp2 首次
#     挂起超时 cancel 后重试、wp5 永远失败 -> 8/10 成功、总尝试 14、passed=true、rc=0；
#   - --dry-run 打印航点并 rc=0；
# 不连真车、不碰 domain 42、不发 /cmd_vel。
set -u

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
SRC_HOST="/home/chl/ros2_ws/src/termite_bringup"
PKG_HOST="$SRC_HOST/termite_bringup"
CONFIG_HOST="$SRC_HOST/config/waypoints_patrol.yaml"
LOG_DIR="${LOG_DIR:-/tmp/nav2_offline_logs}"
MOCK_LOG="$LOG_DIR/mock_patrol_server.log"
CLIENT_LOG="$LOG_DIR/patrol_client.log"
DRYRUN_LOG="$LOG_DIR/patrol_dryrun.log"
RESULT_JSON="$LOG_DIR/patrol_result.json"
MOCK_NAME="termite_mock_patrol_43_$$"

if [ ! -f "$PKG_HOST/waypoint_patrol.py" ] || [ ! -f "$PKG_HOST/waypoint_core.py" ]; then
  echo "FAIL: termite_bringup source not found on Jetson: $PKG_HOST"
  exit 1
fi
if [ ! -f "$CONFIG_HOST" ]; then
  echo "FAIL: waypoints config not found: $CONFIG_HOST"
  exit 1
fi
mkdir -p "$LOG_DIR"
rm -f "$RESULT_JSON"

cleanup() {
  docker rm -f "$MOCK_NAME" >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo "== start mock NavigateToPose (ROS_DOMAIN_ID=43) =="
docker run --rm --name "$MOCK_NAME" --net host --ipc host --cpus=1 \
  -e ROS_DOMAIN_ID=43 -e ROS_LOCALHOST_ONLY=0 \
  -e PYTHONDONTWRITEBYTECODE=1 \
  -v "$SCRIPT_DIR:/opt/nav2_offline:ro" \
  termite-nav2:humble bash -c '
    source /opt/ros/humble/setup.bash
    exec python3 /opt/nav2_offline/mock_patrol_server.py
  ' > "$MOCK_LOG" 2>&1 &
sleep 2

echo "== patrol client: goals=10 retries=1 timeout=1.2s =="
docker run --rm --net host --ipc host --cpus=1 \
  -e ROS_DOMAIN_ID=43 -e ROS_LOCALHOST_ONLY=0 \
  -e PYTHONDONTWRITEBYTECODE=1 \
  -v "$PKG_HOST:/opt/patrol_pkg/termite_bringup:ro" \
  -v "$CONFIG_HOST:/opt/patrol/waypoints_patrol.yaml:ro" \
  -v "$LOG_DIR:/tmp/nav2_offline_logs" \
  termite-nav2:humble bash -c '
    source /opt/ros/humble/setup.bash
    export PYTHONPATH="/opt/patrol_pkg:${PYTHONPATH:-}"
    exec python3 -m termite_bringup.waypoint_patrol \
      --waypoints-file /opt/patrol/waypoints_patrol.yaml \
      --goals 10 --retries 1 --goal-timeout 1.2 --pause 0.1 \
      --server-timeout 20 \
      --result-json /tmp/nav2_offline_logs/patrol_result.json
  ' > "$CLIENT_LOG" 2>&1
CLIENT_RC=$?
cat "$CLIENT_LOG"
echo "PATROL_CLIENT_RC=$CLIENT_RC"

echo "== dry-run =="
docker run --rm --net host --ipc host --cpus=1 \
  -e ROS_DOMAIN_ID=43 -e ROS_LOCALHOST_ONLY=0 \
  -e PYTHONDONTWRITEBYTECODE=1 \
  -v "$PKG_HOST:/opt/patrol_pkg/termite_bringup:ro" \
  -v "$CONFIG_HOST:/opt/patrol/waypoints_patrol.yaml:ro" \
  termite-nav2:humble bash -c '
    source /opt/ros/humble/setup.bash
    export PYTHONPATH="/opt/patrol_pkg:${PYTHONPATH:-}"
    python3 -m termite_bringup.waypoint_patrol \
      --waypoints-file /opt/patrol/waypoints_patrol.yaml --goals 5 --dry-run
  ' > "$DRYRUN_LOG" 2>&1
DRYRUN_RC=$?
cat "$DRYRUN_LOG"
echo "PATROL_DRYRUN_RC=$DRYRUN_RC"

echo "== verify summary =="
python3 - "$RESULT_JSON" "$CLIENT_LOG" "$DRYRUN_LOG" "$CLIENT_RC" "$DRYRUN_RC" <<'PY'
import json
import sys
from pathlib import Path

result_path, client_log, dryrun_log, client_rc, dryrun_rc = sys.argv[1:]
errors = []
if int(client_rc) != 0:
    errors.append('client rc=%s, expected 0' % client_rc)
if int(dryrun_rc) != 0:
    errors.append('dry-run rc=%s, expected 0' % dryrun_rc)

path = Path(result_path)
if not path.is_file():
    errors.append('result json missing: %s' % result_path)
    summary = {}
else:
    summary = json.loads(path.read_text(encoding='utf-8'))
    expected = {
        'goals': 10,
        'successes': 8,
        'failures': 2,
        'threshold': 8,
        'attempts_total': 14,
        'passed': True,
    }
    for key, want in expected.items():
        if summary.get(key) != want:
            errors.append('%s=%r, expected %r' % (key, summary.get(key), want))
    if summary.get('success_rate') != 0.8:
        errors.append('success_rate=%r, expected 0.8' % summary.get('success_rate'))
    results = summary.get('results') or []
    if len(results) != 10:
        errors.append('len(results)=%d, expected 10' % len(results))
    else:
        attempts = [r.get('attempts') for r in results]
        successes = [r.get('success') for r in results]
        if attempts != [2, 2, 1, 1, 2, 1, 1, 1, 1, 2]:
            errors.append('attempts=%r, expected [2,2,1,1,2,1,1,1,1,2]' % attempts)
        if successes != [True, True, True, True, False, True, True, True, True, False]:
            errors.append('success flags=%r' % (successes,))

client_text = Path(client_log).read_text(encoding='utf-8', errors='replace')
if 'timeout_cancelled' not in client_text:
    errors.append('client log missing timeout_cancelled path')
if 'status=6' not in client_text:
    errors.append('client log missing abort status=6 path')
dryrun_text = Path(dryrun_log).read_text(encoding='utf-8', errors='replace')
if 'dry-run' not in dryrun_text:
    errors.append('dry-run log missing dry-run marker')

if errors:
    print('FAIL: patrol mock smoke')
    for err in errors:
        print('  - %s' % err)
    sys.exit(1)
print('PASS: patrol mock smoke: 8/10 goals, failures=2, attempts_total=14, passed=true, rc=0; timeout cancel + abort retry + dry-run verified')
PY
VERIFY_RC=$?
echo "== mock log tail =="
tail -12 "$MOCK_LOG" || true
exit "$VERIFY_RC"
