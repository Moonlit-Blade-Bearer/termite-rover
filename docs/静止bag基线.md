# 静止全链路 bag 基线（2026-12-15）

> 目的：在不扩展地图、不动车的前提下，把当前静止场景的 ROS 话题录成可回放基线。
> 位置：Jetson `~/ros2_ws/bags/static_full_20261215/`（`metadata.yaml` + `static_full_20261215_0.db3`，约 6.2 MB）。

## 录制结果

| 项 | 值 |
| --- | --- |
| 时长 | **58.40 s** |
| 消息总数 | **11,281** |
| 容器/域 | `termite_ros2`，`ROS_DOMAIN_ID=42`（只读订阅，未改服务） |
| 结束方式 | `timeout -s INT 60`，metadata 正常落盘 |
| 回放冒烟 | 在 `ROS_DOMAIN_ID=43` 用 `ros2 bag play ... --clock` 启动正常，4 秒后手动中止（无枚举/解码报错） |

### 各话题消息数

| 话题 | 类型 | 条数 | 约频率/说明 |
| --- | --- | ---: | --- |
| `/scan` | `sensor_msgs/msg/LaserScan` | 363 | ≈6.2 Hz |
| `/tf` | `tf2_msgs/msg/TFMessage` | 4,655 | ≈79.7 Hz（多坐标系合帧） |
| `/tf_static` | `tf2_msgs/msg/TFMessage` | 69 | 静态 TF 周期重发 |
| `/odometry/filtered` | `nav_msgs/msg/Odometry` | 1,737 | ≈29.7 Hz（EKF 输出） |
| `/odom_raw` | `nav_msgs/msg/Odometry` | 2,714 | ≈46.5 Hz |
| `/ros_robot_controller/imu_raw` | `sensor_msgs/msg/Imu` | 1,145 | ≈19.6 Hz（注意实际话题名，不是 `/imu_raw`） |
| `/map` | `nav_msgs/msg/OccupancyGrid` | 30 | slam_toolbox 周期发布 |
| `/termite/detection` | `termite_interfaces/msg/TermiteDetection` | 46 | ≈0.79 Hz；含自定义消息类型 |
| `/detections` | `vision_msgs/msg/Detection2DArray` | **522** | ≈8.94 Hz；K230 已恢复，消息流正常（当时视野内 dets=0） |

## K230 恢复记录

- 2026-12-15 首次录制时 K230 无有效帧，`/detections` 为 0 条；后来重新插拔
  K230 并重启 `termite_ros2` 后恢复（`/detections` ≈8.9 Hz、视觉 age P95≈180 ms）。
- 本文件为恢复后的**补录版本**：所有 9 个话题都有数据，可直接回放。
- 2026-12-15 录制前检查：电池 `12165 mV` 正常。
- 手柄方案是接收器插 **RRC-M4 USB HOST** 由固件 B2 直控底盘；Jetson 上没有
  `/dev/input/js*` 属正常，`linux_joy`/`joy_teleop` 不是建图必需。建图前只需
  在 RRC-M4 侧验证 B2（方向/死手键/失联停车）。

## 回放方式

建议用**独立 domain**，避免和实时栈（42）抢话题。完整 bag 含自定义
`termite_interfaces`，在 `termite_ros2` 容器里回放：

```bash
docker exec -it termite_ros2 bash -lc '
  source /opt/ros/humble/install/setup.bash
  source /root/ros2_ws/install/setup.bash
  export ROS_DOMAIN_ID=43
  ros2 bag play /root/ros2_ws/bags/static_full_20261215 --clock --disable-keyboard-controls
'
```

注意这个版本的 `ros2 bag play` 要把 `--clock` 放在 bag 路径**后面**，否则会把
路径吃掉当成 clock 参数值。

若只在 `termite-nav2:humble` 里回放 Nav2 相关话题（不包含
`termite/detection` 自定义类型），可加 `--topics` 只选：

```text
/scan /tf /tf_static /odometry/filtered /odom_raw /map /ros_robot_controller/imu_raw
```

需要模拟时间时给 Nav2 节点加 `use_sim_time:=true`（bag 会发布 `/clock`）。

## 回放验证结果（2026-12-15）

在 `ROS_DOMAIN_ID=43` 以 `-r 2` 回放完整 bag，订阅端 9 个话题接收数与 metadata
**逐项完全一致**：

```text
scan=363  tf=4655  tf_static=69  odom=1737  odom_raw=2714
imu=1145  map=30  detections=522  termite=46
```

解码样本正常：

- `/scan`：`frame_id=laser`，360 点
- `/tf_static`：base_footprint→base_link、base_link→imu_link、base_link→laser
- `/odometry/filtered`、`/odom_raw`：`odom→base_footprint`
- `/detections`：`frame_id=k230_camera`（首帧为空检测）
- `/termite/detection`：`frame_id=radar`，`valid=true`，`frames=256`
- `/map`：`frame_id=map`，0.05 m 栅格

## 限制

- 静止 bag 里里程计几乎不动，不能验证定位漂移、转弯/打滑、动态避障；
- 地图是原地小图快照，主要给离线回归/接口联调用；
- 后续实车绕场建图后建议再录一条运动 bag 做闭环回归。
