# Nav2 车不动离线检查

把之前临时跑通的检查收编成可重复脚本；全部在 Jetson 的独立容器
`termite-nav2:humble` 里运行，**不改 `termite_ros2`、不动车、不发真实 `/cmd_vel`**。

## 一键运行（从 PC）

```powershell
# 车不动离线检查（AMCL / planner / costmap）
powershell -ExecutionPolicy Bypass -File scripts\nav2_offline\run_on_jetson.ps1

# 只跑两个 launch 冒烟（domain 43，不同 domain 42 实时栈）
powershell -ExecutionPolicy Bypass -File scripts\nav2_offline\run_on_jetson.ps1 -Mode amcl
powershell -ExecutionPolicy Bypass -File scripts\nav2_offline\run_on_jetson.ps1 -Mode bag

# T4.3 巡检客户端 mock 验证（domain 43，不接真车）
powershell -ExecutionPolicy Bypass -File scripts\nav2_offline\run_on_jetson.ps1 -Mode patrol

# 全套（checks + amcl + bag + patrol）
powershell -ExecutionPolicy Bypass -File scripts\nav2_offline\run_on_jetson.ps1 -Mode all
```

默认 SSH 到 `chl@chl-desktop.local`，检查 Jetson 上：

- `/home/chl/ros2_ws/maps/termite_map.yaml`（保存的原地小图）
- `/home/chl/ros2_ws/src/termite_bringup/config/nav2_params.yaml`

## 检查内容

| 阶段 | 脚本 | 通过条件 |
| --- | --- | --- |
| AMCL | `check_amcl.py` | `map_server` 加载保存地图；AMCL 到 active；500+ 粒子云带非零分布；`/amcl_pose` 与 `map_test→odom` TF 一致；`/cmd_vel` 0 条 |
| Planner-only | `check_planner.py` | `/compute_path_to_pose` 成功；路径起点在地图原点附近；最小半径 ≥ 0.98×配置 R_min；无倒车/异常行进角；`/cmd_vel` 0 条 |
| Costmap | `check_costmap.py` | footprint 0.304×0.268 / padding 后 0.344×0.308；inflation 等参数与配置一致；保存地图障碍全部进入 global lethal；live `/scan` 在 global/local 障碍层正确标记；近墙 scan-map 中位距离 ≤0.10 m；`/cmd_vel` 0 条 |
| Patrol mock | `smoke_patrol_mock.sh` | mock `NavigateToPose`：wp1 首次 abort 重试、wp2 首次挂起超时 cancel 后重试、wp5 永远失败 → 10 目标 8 成功/2 失败/总尝试 14、`passed=true`、rc=0；`--dry-run` rc=0；阈值不达标 rc=1、坏配置/无 server rc=2；不连真车、无 `/cmd_vel` |

## 单独运行 / 自定义

在 Jetson 上：

```bash
# 先同步脚本到 /tmp/nav2_offline 后
docker run --rm --net host --ipc host --cpus=2 \
  -e ROS_DOMAIN_ID=42 -e ROS_LOCALHOST_ONLY=0 \
  -e CONFIG=/root/ros2_ws/src/termite_bringup/config/nav2_params.yaml \
  -e MAP_YAML=/root/ros2_ws/maps/termite_map.yaml \
  -v /home/chl/ros2_ws:/root/ros2_ws \
  -v /tmp/nav2_offline:/opt/nav2_offline:ro \
  termite-nav2:humble bash /opt/nav2_offline/run_checks.sh
```

可用环境变量：

- `PHASES`：逗号/空格分隔，默认 `amcl,planner,costmap`；只跑部分阶段例如
  `-Phases planner`（PowerShell）或 `-e PHASES=planner,costmap`
- `PLANNER_GOALS`：空格分隔的 `x,y,yaw` 目标，默认 `0.4,0.4,-0.5236 0.5,0.0,0.0`
- `PLANNER_MIN_RADIUS`：规划器 R_min，默认 `0.45`
- `LOG_DIR`：日志目录，默认 `/tmp/nav2_offline_logs`（PowerShell 包装会挂载到
  Jetson 同路径，失败时可直接查看）
- 每阶段结束后脚本会清理本容器里的 Nav2 节点（含 `ros2 run` 留下的孤儿子进程），
  避免下一阶段 lifecycle 节点冲突

## 配置校验（CI）

`ros2_ws/src/termite_bringup/test/test_nav2_config.py` 在普通 pytest 里检查：

- RPP 关 `use_rotate_to_heading` / `allow_reversing`
- SmacPlannerHybrid + DUBIN + `smooth_path: false` + R_min
- footprint/膨胀/整数宽高/扫描话题
- 行为树 XML 不含 `Spin`，行为服务器插件不含 `spin`
- 保存地图文件和脚本存在

## RPP 离线跟踪仿真

`rpp_sim.py` 用 `ackermann_core` 做纯运动学仿真，读取 `nav2_params.yaml` 当前
RPP / smoother 参数，不依赖 ROS/硬件：

```powershell
python scripts\nav2_offline\rpp_sim.py            # 当前配置
python scripts\nav2_offline\rpp_sim.py --sweep    # 与旧参数/候选参数对比
```

当前结果（2026-12-15）：S 弯横向误差 P95 从 0.058 m 降到 0.035 m，6/6 场景
到达；详见 `docs/Nav2参数草案.md` 6.5 节。

## nav2_auto 启动冒烟（`-Mode amcl` / `-Mode bag`）

- `-Mode amcl`：`fake_base_tf.py` 发假 TF + 静态 `map->odom`，起
  `nav2_auto.launch.py use_amcl:=true use_mux:=true`（domain 43），要求 lifecycle
  到 `Managed nodes are active`、`map_server` 加载 67×79 保存地图、AMCL 激活、
  必需节点齐全、`/cmd_vel` 由 mux 以零命令发布。
- `-Mode bag`：先在 `termite_ros2` 容器 domain 43 回放
  `static_full_20261215` 的 `/scan` + `--clock`（rate 0.5），再在 nav2 容器
  `USE_SIM_TIME=true` 起同一套 launch（不额外发 `map->odom`，由 AMCL 广播），
  额外要求 `/clock`、`/amcl_pose` 收到且 `/cmd_vel` 全零。
- 脚本：`smoke_amcl_launch.sh`（容器内）、`smoke_bag_replay.sh`（Jetson 宿主机）、
  `fake_base_tf.py`、`probe_auto_launch.py`。默认不触碰 domain 42 的实时 `/cmd_vel`。
- 2026-12-16 实测：`-Mode amcl` PASS（map 67×79、7 节点齐全、`/cmd_vel` 160 条全零）；
  `-Mode bag` PASS（`/clock` 345 条、`/amcl_pose` frame=map (0,0)、7 节点齐全、
  `/cmd_vel` 200 条全零）。

## T4.3 巡检 mock 冒烟（`-Mode patrol`）

`mock_patrol_server.py` 在隔离 `ROS_DOMAIN_ID=43` 扮演 `navigate_to_pose` action server，
`smoke_patrol_mock.sh` 用**已同步到 Jetson 的** `termite_bringup.waypoint_patrol` +
`config/waypoints_patrol.yaml` 跑客户端并校验汇总 JSON：

- `--goals 10 --retries 1 --goal-timeout 1.2 --pause 0.1`：
  wp1 首次 abort → 重试成功；wp2 首次挂起 → 1.2s 超时 `cancel_goal_async` → 重试成功；
  wp5 永远 abort → 失败；期望 **8/10 成功、失败 2、总尝试 14、`passed=true`、rc=0**；
- `--dry-run --goals 5`：正常打印 5 航点、rc=0；
- 退出码边界：
  - 阈值不达标：`--goals 10 --retries 0 --min-success-rate 1.0` → `passed=false`、
    `successes < threshold`、**rc=1**；
  - 配置非法：`waypoints: []` → `FAIL: 配置错误...`、**rc=2**；
  - action server 不存在：隔离 `ROS_DOMAIN_ID=44 --server-timeout 2` → `FAIL: ... 未就绪`、**rc=2**；
- 日志与结果在 Jetson `/tmp/nav2_offline_logs/`（`patrol_client.log`、
  `patrol_result.json`、`patrol_dryrun.log`、`patrol_fail_threshold.log/.json`、
  `patrol_bad_config.log`、`patrol_no_server.log`、`mock_patrol_server.log`）；
- 不启动 Nav2、不连真车、不碰 domain 42、不发 `/cmd_vel`；跑完清理 mock 容器。
- 2026-12-16 实测：`-Mode patrol` PASS（8/10、attempts_total=14、timeout cancel 与
  abort 重试路径均命中、dry-run rc=0；阈值失败 rc=1、坏配置 rc=2、无 server rc=2）。

## cmd_vel_mux 节点冒烟

`check_cmd_vel_mux.py` 在 ROS2 容器里启动 `termite_bringup.cmd_vel_mux`，用假
publisher 验证：auto 限幅 0.20/0.50、manual 非零覆盖 auto、manual 回零立即停并
保持约 1s、auto 0.5s 超时归零。用隔离 `ROS_DOMAIN_ID=43` 运行，不接底盘：

```bash
# 需把 termite_bringup 源码放到 /opt/mux_test/termite_bringup，脚本放 /opt/nav2_offline
source /opt/ros/humble/setup.bash
export PYTHONPATH="/opt/mux_test:${PYTHONPATH:-}"
python3 /opt/nav2_offline/check_cmd_vel_mux.py
```

详见 `docs/cmd_vel仲裁.md`。
