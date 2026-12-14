# Nav2 参数草案（Ackermann / JetAcker）

> 状态：**独立镜像 `termite-nav2:humble` 已构建；Nav2 栈已启动到 active，尚无导航目标/建图实跑**。  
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
- `map_server` 的 `yaml_filename` 目前是占位 `maps/termite_map.yaml`，建图后要改
  成实际保存路径。
