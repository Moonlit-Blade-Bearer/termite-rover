# 静止全链路 bag 基线（2026-12-15）

> 目的：在不扩展地图、不动车的前提下，把当前静止场景的 ROS 话题录成可回放基线。
> 位置：Jetson `~/ros2_ws/bags/static_full_20261215/`（`metadata.yaml` + `static_full_20261215_0.db3`，约 6.3 MB）。

## 录制结果

| 项 | 值 |
| --- | --- |
| 时长 | **58.46 s** |
| 消息总数 | **10,793** |
| 容器/域 | `termite_ros2`，`ROS_DOMAIN_ID=42`（只读订阅，未改服务） |
| 结束方式 | `timeout -s INT 60`，metadata 正常落盘 |
| 回放冒烟 | 在 `ROS_DOMAIN_ID=43` 用 `ros2 bag play ... --clock` 启动正常，4 秒后手动中止（无枚举/解码报错） |

### 各话题消息数

| 话题 | 类型 | 条数 | 约频率/说明 |
| --- | --- | ---: | --- |
| `/scan` | `sensor_msgs/msg/LaserScan` | 368 | ≈6.3 Hz |
| `/tf` | `tf2_msgs/msg/TFMessage` | 4,671 | ≈80 Hz（多坐标系合帧） |
| `/tf_static` | `tf2_msgs/msg/TFMessage` | 68 | 静态 TF 周期重发 |
| `/odometry/filtered` | `nav_msgs/msg/Odometry` | 1,747 | ≈29.9 Hz（EKF 输出） |
| `/odom_raw` | `nav_msgs/msg/Odometry` | 2,715 | ≈46.4 Hz |
| `/ros_robot_controller/imu_raw` | `sensor_msgs/msg/Imu` | 1,147 | ≈19.6 Hz（注意实际话题名，不是 `/imu_raw`） |
| `/map` | `nav_msgs/msg/OccupancyGrid` | 31 | slam_toolbox 周期发布 |
| `/termite/detection` | `termite_interfaces/msg/TermiteDetection` | 46 | ≈0.79 Hz；含自定义消息类型 |
| `/detections` | `vision_msgs/msg/Detection2DArray` | **0** | K230 当前无有效帧（见下） |

### 已知缺口：K230 当前离线

录制期间 `/detections` 为 0 条，不是 rosbag QoS/类型问题：

- `vision_receiver` 日志：`frames=27419 dets=0 bad_crc=0 bad_json=0 last=9881.4s`；
  并持续提示 `K230 超过 988x s 无有效帧`。
- `/dev/k230 -> ttyACM1` 设备节点存在，USB 串口在，但 K230 端没有输出有效帧。
- 现有 `termite_ros2` 未重启/未动；`/termite/detection`、`/scan`、`/odometry/filtered`、
  `/tf`、`/map`、`/ros_robot_controller/imu_raw` 都正常录到。
- 待 K230 恢复（现场检查/必要时重新插拔）后需补录一条带视觉的静止 bag；当前
  bag 可用于 Nav2 / SLAM / 雷达 / 里程计离线回放。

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

## 限制

- 静止 bag 里里程计几乎不动，不能验证定位漂移、转弯/打滑、动态避障；
- 地图是原地小图快照，主要给离线回归/接口联调用；
- 后续实车绕场建图后建议再录一条运动 bag 做闭环回归。
