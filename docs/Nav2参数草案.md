# Nav2 参数草案（Ackermann / JetAcker）

> 状态：**独立镜像 `termite-nav2:humble` 已构建；车不动离线验证通过（启动、AMCL、规划干跑、costmap、Ackermann 单测），尚无实车导航/完整建图**。  
> 现有 `termite_ros2` 容器没有安装 `nav2_*`，也不去改它；Nav2 放在独立容器里，
> 只通过 host network + `ROS_DOMAIN_ID=42` 共享话题/TF。

## 1. 尺寸来源

来自固件 `firmware/rrc-m4-src/Hiwonder/Chassis/chassis.h` 的 `JETACKER_*`：

| 参数 | 值 |
| --- | --- |
| 轴距 wheelbase | **0.22492 m** |
| 轮距 / shaft_length | **0.21333 m** |
| 轮径 | **0.100 m** |
| 整车尺寸 | **0.304 × 0.268 × 0.104 m** |
| 最大速度 | 硬件 **0.4 m/s**；底盘 `odom_publisher` 对 `/cmd_vel` 硬限 **0.20 m/s / 0.50 rad/s**，Nav2 参数按此统一（2026-12-15） |
| 理论最小转弯半径 | **0.39 m**（`0.22492 / tan30°`） |
| Nav2 使用 R_min | **0.45 m**（留余量） |

footprint 按整车 0.304 × 0.268 取半宽：

```text
[[-0.152, -0.134], [-0.152, 0.134], [0.152, 0.134], [0.152, -0.134]]
```

## 2. 插件选型

| 模块 | 选择 | 原因 |
| --- | --- | --- |
| 全局规划 | `nav2_smac_planner/SmacPlannerHybrid` | 支持 Ackermann 最小转弯半径 |
| 运动模型 | `DUBIN` | 先只允许前进；确认倒车后再换 `REEDS_SHEPP` |
| 局部跟踪 | `nav2_regulated_pure_pursuit_controller::RegulatedPurePursuitController` | 官方支持 Ackermann |
| 原地旋转 | `use_rotate_to_heading: false` | 阿克曼不能原地自转 |
| 恢复行为 | `backup` / `drive_on_heading` / `wait` / `assisted_teleop` | 不放 `spin`，避免原地旋转 |
| 定位 | `nav2_amcl` + `DifferentialMotionModel` | 低速近似差速；后续可换 Ackermann 模型 |
| 速度平滑 | `nav2_velocity_smoother` | 限制线速度/角速度/加速度 |

参数文件：`ros2_ws/src/termite_bringup/config/nav2_params.yaml`

## 3. 独立 Nav2 镜像（2026-12-15）

现有 `termite_ros2` 容器内：

```text
ros2 pkg list | grep nav2   -> 无
/opt/ros/humble/install/share  -> 无 nav2
apt-cache policy ros-humble-navigation2 -> 无候选
```

所以不去动现有容器，另建独立镜像：

```dockerfile
# docker/nav2.Dockerfile
FROM ros:humble-ros-base
RUN apt-get update && apt-get install -y \
      ros-humble-navigation2 ros-humble-nav2-bringup \
 && rm -rf /var/lib/apt/lists/*
```

Jetson 上构建结果：

```text
termite-nav2:humble   2.48 GB
ros-humble-navigation2  1.1.20
ros-humble-nav2-bringup 1.1.20
```

兼容性测试（官方 `ros:humble-ros-base` 跑在 Jetson 4.9 内核上）已通过：

- 用 `--net host --ipc host -e ROS_DOMAIN_ID=42` 能发现现有栈的
  `/scan`、`/tf`、`/map`、`/odometry/filtered`、`/detections`、`/termite/detection`；
- `/scan` 约 6.29 Hz；
- 镜像内 `nav2_amcl`、`nav2_behaviors`、`nav2_bt_navigator`、`nav2_map_server`、
  `nav2_smac_planner`、`nav2_regulated_pure_pursuit_controller`、
  `nav2_velocity_smoother` 等都在。

运行方式（只在需要时手动起，不加入 compose 自启）：

```bash
docker run --rm -it --net host --ipc host --cpus=2 \
  -e ROS_DOMAIN_ID=42 \
  -v /home/chl/ros2_ws:/root/ros2_ws \
  termite-nav2:humble
```

启动量力而行：现有整机 CPU 约 190%，Nav2 测试时建议加 `--cpus=2`，跑完即停。

### 启动验证（2026-12-15）

用 `navigation_launch.py` + 本参数启动，**未发导航目标、未发 `/cmd_vel`**：

```text
Managed nodes are active
```

在 active 之前无 `ERROR/WARN/Failed`；`controller_server`、`smoother_server`、
`planner_server`、`behavior_server`、`bt_navigator`、`waypoint_follower`、
`velocity_smoother`、`lifecycle_manager` 全部正常 lifecycle 激活，停止时干净退出。

踩到并修掉的两个问题：

1. `local_costmap.width/height` 必须是整数，写成 `3.0` 会触发
   `InvalidParameterTypeException`；
2. 默认行为树含 `Spin`，Ackermann 已从 `behavior_server` 去掉 `spin`，所以新增
   `config/nav2_bt/navigate_to_pose_no_spin.xml` 和
   `navigate_through_poses_no_spin.xml`，通过 `bt_navigator` 参数指定。

当前仍未做：给导航目标、AMCL 定位、地图加载、实际 `/cmd_vel` 闭环。
（2026-12-15 已补车不动离线验证，见第 6 节。）

## 4. 建议的验证顺序（装好后）

1. `map_server` + `amcl`：加载保存的地图，确认 `map→odom→base_footprint`；
2. 只开 `planner_server`：在 RViz 里点目标，确认 Smac 生成的路径满足 R_min；
3. 开 `controller_server`，但先不发 `/cmd_vel`，看跟踪输出；
4. 架空车轮，低速验证前进/转向方向；
5. 地面低速 0.15 m/s，空场地；
6. 最后再开行为树恢复和 `backup`。

## 5. 已知风险

- `static_tf` 的 `base_link→laser` / `base_link→imu_link` 仍是 0 偏移，建图会有
  小误差；Nav2 参数不受影响，但地图精度会受影响。
- 默认行为树里可能包含 `spin` 恢复；Ackermann 不能原地旋转，需要自定义 BT 去掉
  `spin`，否则恢复阶段会失败。
- 当前保存的 `maps/termite_map.*` 只是原地小图快照（67×79，大部分 unknown），
  不能当完整导航地图；绕场建图后要替换。

## 6. 车不动离线验证（2026-12-15）

全部在 Jetson 上的 `termite-nav2:humble` 容器里跑，不启动车体，不碰现有
`termite_ros2`；`/cmd_vel` 全程 0 条消息。

### 6.1 地图保存 + map_server + AMCL

- 用 `map_saver_cli` 保存现有 `/map` 到 Jetson `/home/chl/ros2_ws/maps/termite_map.*`，
  并复制到仓库 `maps/termite_map.yaml` / `.pgm`。
- 地图：**67 × 79**，分辨率 0.05 m，origin `(-0.525, -0.636, 0)`；
  50 个占据格、404 个自由格、4839 个 unknown（原地小图，未绕场）。
- `map_server` 加载保存的 yaml 并 remap 到 `/map_saved`，lifecycle 到 active。
- AMCL 用 `map_test` 作为 global frame（`tf_broadcast=true` 只发 `map_test→odom`，
  避免和现有 `slam_toolbox` 的 `map→odom` 抢发布）；订阅 `/map_saved` + `/scan`，
  发带协方差的 `/initialpose`（x/y 方差 0.01、yaw 方差 0.005），并调用
  `/request_nomotion_update` 强制静止更新：

```text
/amcl_pose: frame=map_test x=0.0139 y=0.0095 yaw=-0.0026
            cov_xx=0.005529 cov_yy=0.010879 cov_aa=0.004610
/particle_cloud: n=501 mean=(0.0139, 0.0095) std=(0.0744, 0.1043)
TF map_test->odom: translation=(0.014, 0.010, 0) yaw=-0.0026 rad (-0.149°)
```

粒子云 std 与协方差 sqrt 一致（√0.005529≈0.0744、√0.010879≈0.1043），
`map_test→odom` 正常广播；现有 `map→odom` 未被触碰。
限制：只验证管道/静态初始位姿，行驶中的定位误差和重定位还没测。

### 6.2 Planner-only 干跑（不启动 controller）

只起 `map_server + planner_server + lifecycle_manager`，调用
`/compute_path_to_pose`（GridBased = `SmacPlannerHybrid` + `DUBIN`），
全程无 `/cmd_vel` / `/cmd_vel_nav`：

| 目标（map 帧） | 结果 |
| --- | --- |
| `(0.4, 0.4, yaw=-30°)` | **成功**：47 点，长 3.397 m，最小半径 **0.449 m**，最大相邻朝向差 10°，行进方向与朝向最大偏差 6.85°（全程前进），终点位置误差 0.011 m，终点朝向误差 4.61°，规划 3.8 ms |
| `(0.5, 0.0, yaw=0°)` | **成功**：8 点，直线 0.500 m |
| 朝向不可达的近目标 | 返回空路径 / action aborted（例如 0.45 m 膨胀时 `(0.4,0.4,0°)`），不是崩溃 |

说明：路径点数/长度会随 live `/scan` 障碍层和膨胀半径轻微变化，关键是
R_min→0.449 m、全程前进、0 `/cmd_vel`。膨胀已从 0.45 调到 0.54 m（见 6.3），
上表为 0.54 m 下的复跑结果。

发现并修复的参数问题：原 `smooth_path: true` 会平滑出 **R≈0.28 m**（低于理论
最小半径 0.39 m，实车转不出来），且把路径起点朝向改成 25.86°；改为
**`smooth_path: false`** 后最小半径回到 0.449 m、起点朝向保持 0°。
代价是路径点较密（间距约 0.07 m）且可能绕大圈；后续实车跟踪时继续观察。

### 6.3 Costmap 静态检查（global + local）

用保存地图 + live `/scan` 起 `map_server + planner_server + controller_server`
（不发 `/follow_path`，`/cmd_vel` 消息数 0），等 global costmap 1 Hz 更新稳定后检查：

| 项 | 实测 |
| --- | --- |
| footprint 参数 | `[[-0.152,-0.134],[-0.152,0.134],[0.152,0.134],[0.152,-0.134]]` = **0.304 × 0.268 m** |
| footprint_padding | 0.02，`published_footprint` 为 0.344 × 0.308 m |
| inflation_radius | **0.54 m**（按计划 `R_min×1.2=0.45×1.2`，2026-12-15 从 0.45 上调并复跑通过），cost_scaling_factor 3.0（global/local 一致） |
| obstacle layer | topic `/scan`，obstacle_max_range 3.0 m，raytrace_max_range 6.0 m |
| global costmap | frame `map`，67×79，0.05 m；free 1025 / inflated 1094 / inscribed 485 / lethal 123 / unknown 2566 |
| local costmap | frame `odom`，60×60 rolling 3×3 m；free 1745 / inflated 1357 / inscribed 430 / lethal 68 / unknown 0 |
| 保存地图障碍 | 50/50 个 occupied 格都进入 global costmap 的 lethal；global lethal 123 = 50 保存障碍 + 73 live scan 新增（随实时 scan 略有波动） |

- **障碍层工作正常**：local costmap 内 149 个 `/scan` 端点中 147 个落在 lethal、
  2 个 inscribed，最近 lethal 距离中位 0.018 m / P90 0.026 m；global costmap 中
  205 个有限 scan 端点 164 个 lethal、1 个 inscribed、2 个 inflated、9 个在
  costmap 外（3 m 内 `obstacle_max_range` 生效；更远点只参与 raytrace 清除/
  不标记障碍）。
- **scan 与 saved map 对齐**：`/scan` 端点（map 帧）到地图最近 occupied 格距离
  **中位 0.039 m**（约 1 格，近处墙体对齐），161/205 个点在 0.10 m 内；P90
  1.41 m、max 2.15 m，是因为保存地图只有 3.35×3.95 m 且 4839 格 unknown，
  scan 能看到图外/未建图区域。没有发现整体旋转/平移错位，但**这张小图不能当
  完整导航地图**。

### 6.4 Ackermann 离线运动学单测

新增纯 Python 模块 `ros2_ws/src/termite_bringup/termite_bringup/ackermann_core.py`
（不依赖 ROS/硬件）和 `test/test_ackermann_core.py`：

- `twist_to_ackermann(vx, omega)` 返回前轮转角 `steer_deg/steer_rad`、后轮
  `left/right_rps` 与 `left/right_mps`、`saturated`、`in_place_blocked`；
- 参数：L=0.22492 m、T=0.21333 m、D=0.100 m、最大转角 ±30°，
  `R_MIN = L/tan30° = 0.3896 m`；
- 覆盖：30° 限幅、最小半径边界、左右转方向（左转左后轮慢、右转右后轮慢）、
  倒车方向（倒车 + 正 omega 前轮向右、两轮反转）、原地旋转拦截、非法参数；
- 例：`vx=0.30, omega=0.50` → 前轮 20.55°（左），左后轮 0.2467 m/s、
  右后轮 0.3533 m/s（差 0.1067 m/s = omega × track）。
- 注意：这是目标运动学；舵机脉宽方向、电机正反转、实际 30° 限位仍需上车架空确认。

### 6.5 RPP 离线跟踪仿真（2026-12-15）

`scripts/nav2_offline/rpp_sim.py` 用 `ackermann_core` 做纯 Python 运动学仿真：
pure pursuit + RPP 曲率降速/接近降速 + `velocity_smoother` 加速度限幅
（0.50 m/s²、1.00 rad/s²）+ Ackermann 30° 限幅 + 0.08 s 转向执行器一阶滞后。
场景：1 m 直线、R=0.45 m 90°/270° 弯、R=0.45 m S 弯、R=0.45 m 弯 + 起点
5 cm/5° 偏移、R=0.60 m 弯；目标容差 0.15 m / 0.20 rad。

对比旧参数与调参后（读取 `nav2_params.yaml` 当前值）：

| 场景 | 旧参数 lookahead (min 0.30 / t 1.5 / max 0.90) | 现参数 (min 0.25 / t 1.2 / max 0.75 / dist 0.45) |
| --- | --- | --- |
| 1 m 直线 | CTE 0，6.34 s | CTE 0，6.34 s |
| R=0.45 90° 弯 | P95 0.003 m，6.36 s，最大转角 27.5° | P95 0.002 m，6.38 s，最大转角 27.8° |
| R=0.45 270° 弯 | P95 0.002 m，15.84 s | P95 0.002 m，15.84 s |
| R=0.45 S 弯 | P95 **0.036 m**，11.10 s | P95 **0.024 m**，10.84 s |
| R=0.45 弯 + 5 cm/5° 偏移 | P95 0.051 m，饱和 39% | P95 0.049 m，饱和 74%（仅初始纠偏阶段） |
| R=0.60 弯 | P95 0.001 m，7.34 s | P95 0.001 m，7.34 s |
| 全部场景到达 | 6/6，最大 P95 0.051 m | 6/6，最大 P95 0.049 m |

结论与参数选择：

- 收紧 lookahead（`min_lookahead_dist: 0.25`、`lookahead_time: 1.2`、
  `max_lookahead_dist: 0.75`、`lookahead_dist: 0.45`）后，S 弯横向误差下降约
  1/3，正常跟弯仍不触发 30° 饱和；只有起点带 5 cm/5° 偏差时初始纠偏更积极
  （饱和比例升高，但更快收敛）。
- 速度 **0.20 m/s / 0.50 rad/s**：已与底盘 `odom_publisher` 的 `/cmd_vel`
  硬限幅统一（2026-12-15，见文件头说明）；R=0.45 弯通过
  `regulated_linear_scaling_min_radius=0.9` 自动降到 0.15 m/s。
- `regulated_linear_scaling_min_radius` 保持 0.9，`regulated_linear_scaling_min_speed`
  保持 0.15；参数已写入 `nav2_params.yaml`。
- 局限：这是运动学近似，不含真实轮胎打滑、舵机非线性和定位噪声；
  实车低速阶段仍要复核（尤其是 0.45 m 弯和 5 cm 初始偏差）。

### 6.6 可重复脚本（2026-12-15 收编）

- `scripts/nav2_offline/run_on_jetson.ps1`：从 PC 一键同步脚本到 Jetson，
  在独立 `termite-nav2:humble` 容器里依次跑 AMCL / planner-only / costmap 三个
  阶段；本次最终配置复跑 **PASS**（`/cmd_vel` 全程 0）。
- 单独阶段：`-Phases planner` 或 `-Phases amcl,costmap`；日志落在 Jetson
  `/tmp/nav2_offline_logs/`。
- 配置静态校验：`ros2_ws/src/termite_bringup/test/test_nav2_config.py` 检查
  RPP 关原地旋转/倒车、Smac DUBIN/关平滑、footprint、`inflation ≥ R_min×1.2`、
  BT 不含 Spin、maps 文件与 `map_server` 路径；已接入 CI。
- 说明：`run_checks.sh` 每阶段后会清掉 `ros2 run` 的孤儿子进程，避免下一阶段
  端口/节点冲突（脚本编排踩坑，已修）。

### 6.7 自动导航启动集成与离线冒烟（2026-12-16）

新增 `launch/nav2_auto.launch.py` + `scripts/nav2_auto.sh`：

- 启动 controller/smoother/planner/behavior/bt_navigator/waypoint_follower/
  velocity_smoother + lifecycle_manager + `cmd_vel_mux`；
- `controller_server`/`behavior_server` 输出 `cmd_vel_nav`，`velocity_smoother`
  输出重映射到 `/cmd_vel_nav_smoothed`，mux 再输出 `/cmd_vel` 到底盘驱动；
- `use_amcl:=false`（默认）用现有 slam_toolbox 的 `/map` + `map→odom`；
  `use_amcl:=true` 启用 `map_server + AMCL`（先停 slam_toolbox），可带
  `initial_pose_x/y/z/yaw`；`use_mux:=false` 可调试时关掉 mux。

隔离冒烟结果：

1. **domain 42，`use_mux:=false`**：25 s 内 lifecycle 到达
   `Managed nodes are active`，active 前无 ERROR；
2. **domain 43，假 TF + `use_amcl:=true use_mux:=true`（无 bag）**：
   - `map_server` 读取保存地图 `67×79 @ 0.05 m`；
   - AMCL configure/activate、设置初始位姿 `(0,0,0)`；
   - lifecycle 管理 9 个节点（map_server、amcl + 7 个 Nav2 节点）到
     `Managed nodes are active`，active 前无 ERROR/WARN；
3. **domain 43，静止 bag 回放（`/scan` + `--clock`，rate 0.5，`use_sim_time:=true`）**：
   - 同配置到 `Managed nodes are active`，active 前无 ERROR；
   - 节点列表含 `map_server`、`amcl`、`planner_server`、`controller_server`、
     `bt_navigator`、`velocity_smoother`、`cmd_vel_mux`；
   - `/map` 为保存地图 67×79；`/amcl_pose` frame=`map`、`(0,0)`；
   - `/cmd_vel` 由 mux 以约 20 Hz 发布，12 s 收到 243 条、内容全为 0；
   - 全程在 domain 43，未触碰实时栈 domain 42 的 `/cmd_vel`。

另修复 `scripts/deploy.ps1`：Windows PowerShell 5.1 会把无 BOM 的 UTF-8
中文脚本解析乱，已改为 UTF-8 with BOM 并用 `deploy.ps1 -SkipBuild` /
完整构建各验证一次通过（colcon build 9 s，0 error）。

上述两个冒烟已收编到 `scripts/nav2_offline/`：

- `run_on_jetson.ps1 -Mode amcl`：`fake_base_tf.py` + `smoke_amcl_launch.sh` +
  `probe_auto_launch.py`，测 `use_amcl:=true` 假 TF 启动；
- `run_on_jetson.ps1 -Mode bag`：`smoke_bag_replay.sh` 在 domain 43 回放
  `/scan + /clock`，再起 `USE_SIM_TIME=true` 的同一 launch，测 map_server + AMCL +
  planner/controller + cmd_vel_mux 全链路；
- `-Mode all` 连同原 `checks` 一起跑；默认 logs 仍只写隔离 domain 43/42 测试话题。
- 2026-12-16 复跑：`amcl` PASS（map 67×79、7 节点齐全、`/cmd_vel` 160 条全零）；
  `bag` PASS（`/clock` 345 条、`/amcl_pose` frame=map (0,0)、7 节点齐全、`/cmd_vel`
  200 条全零）。
