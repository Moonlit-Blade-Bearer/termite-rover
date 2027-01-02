#!/usr/bin/env python3
"""静态 TF 布局（纯数据，不依赖 ROS，便于 PC 单测）。

坐标约定（REP-103）：x 向前、y 向左、z 向上，yaw 绕 z 逆时针为正。
所有传感器偏移目前都是 0 占位；装车后必须用卷尺/卡尺实测，再更新这里：

  base_footprint -> base_link    底盘基准面到车体
  base_link      -> imu_link     板载 IMU 安装位（/ros_robot_controller/imu_raw）
  base_link      -> laser        RPLIDAR A1 安装位（/scan）
  base_link      -> k230_camera  K230 视觉安装位（/detections）
  base_link      -> radar        检测雷达安装位（/termite/detection）
  base_link      -> esp32_csi    ESP32-S3 板安装位（/wifi/csi，仅作空间参考）

每个传感器发布 header.frame_id 都必须能通过 TF 树追到 base_footprint，
否则 Foxglove / 下游投影只能看到孤立坐标系。
"""

# (parent, child, x, y, z, yaw)
STATIC_TRANSFORMS = (
    ('base_footprint', 'base_link', 0.0, 0.0, 0.0, 0.0),
    ('base_link', 'imu_link', 0.0, 0.0, 0.0, 0.0),
    ('base_link', 'laser', 0.0, 0.0, 0.0, 0.0),
    ('base_link', 'k230_camera', 0.0, 0.0, 0.0, 0.0),
    ('base_link', 'radar', 0.0, 0.0, 0.0, 0.0),
    ('base_link', 'esp32_csi', 0.0, 0.0, 0.0, 0.0),
)

__all__ = ['STATIC_TRANSFORMS']
