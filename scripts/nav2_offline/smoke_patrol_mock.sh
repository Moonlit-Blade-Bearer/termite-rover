#!/bin/bash
# 在 Jetson 宿主机上运行（需要 termite-nav2:humble 镜像 + 已同步的 termite_bringup 源码）：
# 在隔离 ROS_DOMAIN_ID=43 用 mock NavigateToPose action server 验证 T4.3 巡检客户端：
#   1) 主流程（--goals 10 --retries 1 --goal-timeout 1.2）：wp1 首次 abort 重试、
#      wp2 首次挂起超时 cancel 后重试、wp5 永远失败 -> 8/10 成功、总尝试 14、
#      passed=true、rc=0；
#   2) --dry-run --goals 5：只打印航点/计划，rc=0；
#   3) 阈值不达标（--retries 0 --min-success-rate 1.0）：passed=false、rc=1；
#   4) 配置非法（waypoints 为空）：rc=2；
#   5) action server 不存在（domain 44，--server-timeout 2）：rc=2。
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
FAIL_THRESH_LOG="$LOG_DIR/patrol_fail_threshold.log"
FAIL_THRESH_JSON="$LOG_DIR/patrol_fail_threshold.json"
BAD_CFG_LOG="$LOG_DIR/patrol_bad_config.log"
NO_SERVER_LOG="$LOG_DIR/patrol_no_server.log"
RESULT_JSON="$LOG_DIR/patrol_result.json"
BAD_WAYPOINTS="$LOG_DIR/bad_waypoints.yaml"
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
rm -f "$RESULT_JSON" "$FAIL_THRESH_JSON"

cleanup() {
  docker rm -f "$MOCK_NAME" >/dev/null 2>&1 || true
}
trap cleanup EXIT

run_patrol() {
  local domain="$1"
  local out_file="$2"
  shift 2
  docker run --rm --net host --ipc host --cpus=1 \
    -e ROS_DOMAIN_ID="$domain" -e ROS_LOCALHOST_ONLY=0 \
    -e PYTHONDONTWRITEBYTECODE=1 \
    -v "$PKG_HOST:/opt/patrol_pkg/termite_bringup:ro" \
    -v "$CONFIG_HOST:/opt/patrol/waypoints_patrol.yaml:ro" \
    -v "$LOG_DIR:/tmp/nav2_offline_logs" \
    termite-nav2:humble bash -c '
      source /opt/ros/humble/setup.bash
      export PYTHONPATH="/opt/patrol_pkg:${PYTHONPATH:-}"
      exec python3 -m termite_bringup.waypoint_patrol "$@"
    ' bash "$@" > "$out_file" 2>&1
}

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
run_patrol 43 "$CLIENT_LOG" \
  --waypoints-file /opt/patrol/waypoints_patrol.yaml \
  --goals 10 --retries 1 --goal-timeout 1.2 --pause 0.1 \
  --server-timeout 20 \
  --result-json /tmp/nav2_offline_logs/patrol_result.json
CLIENT_RC=$?
cat "$CLIENT_LOG"
echo "PATROL_CLIENT_RC=$CLIENT_RC"

echo "== dry-run =="
run_patrol 43 "$DRYRUN_LOG" \
  --waypoints-file /opt/patrol/waypoints_patrol.yaml --goals 5 --dry-run
DRYRUN_RC=$?
cat "$DRYRUN_LOG"
echo "PATROL_DRYRUN_RC=$DRYRUN_RC"

echo "== threshold fail (expect rc=1) =="
run_patrol 43 "$FAIL_THRESH_LOG" \
  --waypoints-file /opt/patrol/waypoints_patrol.yaml \
  --goals 10 --retries 0 --goal-timeout 1.2 --pause 0.05 \
  --server-timeout 20 --min-success-rate 1.0 \
  --result-json /tmp/nav2_offline_logs/patrol_fail_threshold.json
FAIL_THRESH_RC=$?
tail -6 "$FAIL_THRESH_LOG"
echo "PATROL_FAIL_THRESHOLD_RC=$FAIL_THRESH_RC"

echo "== invalid waypoints config (expect rc=2) =="
printf 'waypoints: []\n' > "$BAD_WAYPOINTS"
run_patrol 43 "$BAD_CFG_LOG" \
  --waypoints-file /tmp/nav2_offline_logs/bad_waypoints.yaml --dry-run
BAD_CFG_RC=$?
cat "$BAD_CFG_LOG"
echo "PATROL_BAD_CONFIG_RC=$BAD_CFG_RC"

echo "== missing action server (expect rc=2) =="
run_patrol 44 "$NO_SERVER_LOG" \
  --waypoints-file /opt/patrol/waypoints_patrol.yaml \
  --goals 1 --goal-timeout 1 --server-timeout 2
NO_SERVER_RC=$?
cat "$NO_SERVER_LOG"
echo "PATROL_NO_SERVER_RC=$NO_SERVER_RC"

echo "== verify results =="
python3 - "$RESULT_JSON" "$CLIENT_LOG" "$DRYRUN_LOG" \
  "$FAIL_THRESH_JSON" "$FAIL_THRESH_LOG" "$BAD_CFG_LOG" "$NO_SERVER_LOG" \
  "$CLIENT_RC" "$DRYRUN_RC" "$FAIL_THRESH_RC" "$BAD_CFG_RC" "$NO_SERVER_RC" <<'PY'
import json
import sys
from pathlib import Path

(result_path, client_log, dryrun_log, fail_json, fail_log, bad_cfg_log,
 no_server_log, client_rc, dryrun_rc, fail_rc, bad_cfg_rc, no_server_rc) = sys.argv[1:]
errors = []

# 1) main flow: rc=0, 8/10, attempts 14, passed=true
if int(client_rc) != 0:
    errors.append('client rc=%s, expected 0' % client_rc)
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

# 2) dry-run rc=0
if int(dryrun_rc) != 0:
    errors.append('dry-run rc=%s, expected 0' % dryrun_rc)
dryrun_text = Path(dryrun_log).read_text(encoding='utf-8', errors='replace')
if 'dry-run' not in dryrun_text:
    errors.append('dry-run log missing dry-run marker')

# 3) threshold fail rc=1, passed=false
if int(fail_rc) != 1:
    errors.append('threshold-fail rc=%s, expected 1' % fail_rc)
fail_path = Path(fail_json)
if not fail_path.is_file():
    errors.append('threshold-fail json missing')
else:
    fail_summary = json.loads(fail_path.read_text(encoding='utf-8'))
    if fail_summary.get('passed') is not False:
        errors.append('threshold-fail passed=%r, expected False' % fail_summary.get('passed'))
    if fail_summary.get('goals') != 10:
        errors.append('threshold-fail goals=%r, expected 10' % fail_summary.get('goals'))
    if fail_summary.get('threshold') != 10:
        errors.append('threshold-fail threshold=%r, expected 10' % fail_summary.get('threshold'))
    if not (fail_summary.get('successes', 99) < fail_summary.get('threshold', 0)):
        errors.append('threshold-fail successes not below threshold: %r' % fail_summary)
    if fail_summary.get('failures', 0) < 1:
        errors.append('threshold-fail failures=%r, expected >=1' % fail_summary.get('failures'))
fail_text = Path(fail_log).read_text(encoding='utf-8', errors='replace')
if 'PATROL_SUMMARY=' not in fail_text:
    errors.append('threshold-fail log missing PATROL_SUMMARY=')

# 4) invalid config rc=2
if int(bad_cfg_rc) != 2:
    errors.append('bad-config rc=%s, expected 2' % bad_cfg_rc)
bad_text = Path(bad_cfg_log).read_text(encoding='utf-8', errors='replace')
if 'FAIL:' not in bad_text:
    errors.append('bad-config log missing FAIL:')

# 5) missing action server rc=2
if int(no_server_rc) != 2:
    errors.append('no-server rc=%s, expected 2' % no_server_rc)
noserver_text = Path(no_server_log).read_text(encoding='utf-8', errors='replace')
if 'FAIL:' not in noserver_text:
    errors.append('no-server log missing FAIL:')

if errors:
    print('FAIL: patrol mock smoke')
    for err in errors:
        print('  - %s' % err)
    sys.exit(1)
print('PASS: patrol mock smoke: 8/10 goals, failures=2, attempts_total=14, passed=true rc=0; '
      'dry-run rc=0; threshold-fail rc=1 passed=false; bad-config rc=2; no-server rc=2; '
      'timeout cancel + abort retry verified')
PY
VERIFY_RC=$?
echo "== mock log tail =="
tail -12 "$MOCK_LOG" || true
exit "$VERIFY_RC"
