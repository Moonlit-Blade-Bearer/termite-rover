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
| 最大速度 | **0.4 m/s** |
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
| `(0.4, 0.4, yaw=-30°)` | **成功**：53 点，长 3.799 m，最小半径 **0.449 m**，最大相邻朝向差 10°，行进方向与朝向最大偏差 6.95°（全程前进），起点 `(0,-0.011,0°)`，终点 `(0.400,0.389,-30°)`，位置误差 0.011 m，规划 9.3 ms |
| `(0.5, 0.0, yaw=0°)` | **成功**：8 点，直线 0.500 m |
| `(0.4, 0.4, yaw=0°)` | **无路径（action aborted，status 6）**：当前小图 + 0.45 m 膨胀下该朝向不可达，不是崩溃 |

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
| inflation_radius | **0.45 m**，cost_scaling_factor 3.0（global/local 一致） |
| obstacle layer | topic `/scan`，obstacle_max_range 3.0 m，raytrace_max_range 6.0 m |
| global costmap | frame `map`，67×79，0.05 m；free 1362 / inflated 800 / inscribed 485 / lethal 114 / unknown 2532 |
| local costmap | frame `odom`，60×60 rolling 3×3 m；free 2100 / inflated 1019 / inscribed 420 / lethal 61 / unknown 0 |
| 保存地图障碍 | 50/50 个 occupied 格都进入 global costmap 的 lethal；global lethal 114 = 50 保存障碍 + 64 live scan 新增 |

- **障碍层工作正常**：local costmap 内 141 个 `/scan` 端点中 139 个落在 lethal、
  2 个 inscribed，最近 lethal 距离中位 0.017 m / P90 0.025 m；global costmap 中
  196 个有限 scan 端点 152 个 lethal、7 个 inscribed（3 m 内 `obstacle_max_range`
  生效；更远点只参与 raytrace 清除/不标记障碍）。
- **scan 与 saved map 对齐**：`/scan` 端点（map 帧）到地图最近 occupied 格距离
  **中位 0.039 m**（约 1 格，近处墙体对齐）；P90 1.21 m、max 2.18 m，是因为
  保存地图只有 3.35×3.95 m 且 4839 格 unknown，scan 能看到图外/未建图区域。
  没有发现整体旋转/平移错位，但**这张小图不能当完整导航地图**。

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
