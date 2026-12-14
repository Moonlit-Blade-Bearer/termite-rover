# Nav2 参数草案（Ackermann / JetAcker）

> 状态：**参数草案，未在 Nav2 上实跑验证**。  
> 当前容器没有安装 `nav2_*`，`apt` 里也没有 Humble 的 Nav2 包；本文件先把尺寸、
> Ackermann 约束和插件选型固化下来，等 Nav2 装好后再逐项验证。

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

## 3. 当前安装阻塞

容器内检查结果：

```text
ros2 pkg list | grep nav2   -> 无
/opt/ros/humble/install/share  -> 无 nav2
apt-cache policy ros-humble-navigation2 -> 无候选
```

也就是说，**参数可以先写，但 Nav2 还跑不起来**。要真正安装，需要解决：

1. `apt` 依赖：当前容器没有 ROS Humble 的 apt 源，`nav2` 的 C++ 依赖需要
   `bondcpp`、`behavior_tree_cpp_v3`、`ompl`、`ceres`、`opencv` 等；
2. 源码编译：`navigation2` Humble 分支 + `nav2_msgs` 等，Jetson Nano 4 GB
   内存需要 swap、`-j1`，耗时较长；
3. 或者换一个自带 Nav2 的 L4T Humble 镜像。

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
