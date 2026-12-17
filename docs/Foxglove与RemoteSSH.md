# Foxglove 实时可视化 + VS Code Remote-SSH（2026-12-16）

> 目标：PC（Windows）上**不改 WiFi、不装 Linux、免登录**，就能远程进 Jetson 开发/排障，
> 并用 Foxglove 实时看 ROS2 话题，且全程**只读、不碰电机、不发 `/cmd_vel`**。

## 1. 当前配置状态（已直接配好）

### PC 侧（Windows）

| 项 | 状态 |
| --- | --- |
| VS Code | 已装（`D:\Microsoft VS Code`，1.148.0），Remote-SSH 扩展已装（`ms-vscode-remote.remote-ssh`） |
| SSH 别名 | `~/.ssh/config` 已加 `Host jetson`（`HostName chl-desktop.local`、`User chl`、`ServerAliveInterval 20`）；`ssh jetson` 免密验证通过 |
| Foxglove | 已装 **Foxglove Studio 1.87.0**（最后一个开源免登录版，路径 `%LOCALAPPDATA%\Programs\foxglove-studio\Foxglove Studio.exe`，开始菜单 `Foxglove Studio`） |
| 说明 | 官方新版 Foxglove 3.7.0 / Studio 2.9.0 启动即要求创建账号或登录；本机改用 **1.87.0 离线免登录** + 支持 legacy 协议的桥 0.8.5 |
| 布局 | 已写入 Foxglove 本地布局库并选中：名称 **`Termite 现场`**（ID `7e3b1b0e-6d0a-4a5b-9f64-7b6d8f2a1c01`），仓库副本 `foxglove/termite_layout.json` |
| 当前会话 | 2026-12-16 20:08 Jetson 断电重启后（IP 变为 `192.168.0.106`、PC `192.168.0.103`）已重启桥并重新连上 **`ws://chl-desktop.local:8765`**；窗口标题 `ws://chl-desktop.local:8765 foxglove_bridge – Foxglove Studio`，RawMessages 实时显示 `/termite/detection` 与 `/detections` |

Remote-SSH：

```powershell
ssh jetson
# 或用 VS Code Remote Explorer 选 jetson；或：
code --remote ssh-remote+jetson /home/chl/termite-rover
```

> SSH 只走公钥认证，未保存/索取密码；原 `pi5_team.conf` 配置保留不动。

### Jetson 侧（只读可视化桥）

| 项 | 说明 |
| --- | --- |
| 镜像 | `termite-foxglove:humble`（基于 `termite-nav2:humble` + **foxglove_bridge 0.8.5** + `vision_msgs` 4.1.1） |
| Dockerfile | `docker/foxglove.Dockerfile`：从 ROS snapshot 拉取 0.8.5 arm64 deb（构建时校验 SHA256 `154d3fdf…4187`）；重建：`docker build -f docker/foxglove.Dockerfile -t termite-foxglove:humble docker/` |
| 启动脚本 | `scripts/foxglove_bridge.sh`；当前后台容器名 `termite_foxglove_bridge`（已运行） |
| 脚本用法 | 前台：`bash ~/termite-rover/scripts/foxglove_bridge.sh`；后台：`... --detach`；停止：`... --stop`；可选端口参数如 `8766` |
| 运行方式 | 独立容器 `--net host --ipc host --cpus=1`；`ROS_DOMAIN_ID=42`；挂载 `/home/chl/ros2_ws:ro`；不修改/不重启 `termite_ros2` |
| 安全限制 | `capabilities:="[connectionGraph]"`：**客户端只能读话题**，不能发布 `/cmd_vel` 等话题、不能改参数、不能调用服务 |
| 协议 | 桥 0.8.5 使用 legacy `foxglove.websocket.v1`（`serverInfo` 实测 `capabilities=["connectionGraph"]`）；Foxglove Studio 1.87.0 原生兼容 |

## 2. 使用步骤

1. **确认桥在跑**（当前已在跑，可跳过；Jetson 重启后再执行）：
   ```bash
   bash ~/termite-rover/scripts/foxglove_bridge.sh --detach
   # 查看日志：docker logs --tail 20 termite_foxglove_bridge
   # 停止：bash ~/termite-rover/scripts/foxglove_bridge.sh --stop
   ```
   看到 `Server listening on port 8765` 即成功。
2. **打开 PC 上的 Foxglove Studio**（开始菜单 `Foxglove Studio`）；布局默认/可在左上 `LAYOUT` 选 **`Termite 现场`**。
3. 若重开 App 后没有自动连上：点「打开连接」→ 选 **Foxglove WebSocket** →
   填 **`ws://chl-desktop.local:8765`** → Open（推荐用 mDNS 主机名，重启后 IP 会变：当前 Jetson
   `192.168.0.106`、PC `192.168.0.103`，同一 LM90 局域网；也可用 `ssh jetson hostname -I` 查到的 IP）。
4. 布局内容（**8 个面板**，2026-12-18 增加 CSI 图表）：
   - **3D**：跟随 `base_footprint`，显示 `/scan`、`/map`、TF（`map → odom → base_footprint → base_link`）
   - **图表 · 速度/里程计**：`/cmd_vel.linear.x`、`/cmd_vel.angular.z`、`/odometry/filtered.twist.twist.linear.x`、`/odometry/filtered.twist.twist.angular.z`
   - **图表 · 电池**：`/ros_robot_controller/battery.data`（mV，现场直接看掉压）
   - **图表 · IMU**：`/ros_robot_controller/imu_raw.linear_acceleration.x/y/z`、`/ros_robot_controller/imu_raw.angular_velocity.z`
   - **图表 · CSI**：`/wifi/csi/rssi.data`、`/wifi/csi/amp_mean.data`、`/wifi/csi/rate_hz.data`（ESP32-S3 CSI 链路质量/速率）
   - **RawMessages**：`/termite/detection`、`/detections`
   - **日志**：RosOut
5. 想重新导入布局：`foxglove/termite_layout.json` 可经 `LAYOUT → Import from file…` 导入；
   当前已直接写入用户布局库，无需手动导入。

## 3. 验证记录（2026-12-16）

- 镜像构建成功：安装 `ros-humble-foxglove-bridge 0.8.5` + `ros-humble-vision-msgs 4.1.1`，
  启动 `Server listening on port 8765`，广播 `/scan /map /tf /tf_static /odometry/filtered
  /detections /termite/detection /cmd_vel` 等话题。
- PC 用 Python `websockets`（子协议 `foxglove.websocket.v1`）连 `ws://chl-desktop.local:8765`
  成功，收到 `serverInfo`，`capabilities` 仅 `["connectionGraph"]`（只读）。
- 布局已写入本地布局库并选中 `Termite 现场`；Foxglove Studio GUI 已实际连接并显示实时数据：
  `RawMessages` 收到 `termite_interfaces/msg/TermiteDetection`（frame `radar`）和
  `vision_msgs/msg/Detection2DArray`（frame `k230_camera`）；RosOut 显示桥订阅
  `/tf_static`、`/termite/detection`、`/detections`、`/map`、`/scan`。
- 全程未启动导航、未发布 `/cmd_vel`、`termite_ros2` 未动且 healthy。

## 4. 常见问题

| 现象 | 处理 |
| --- | --- |
| 提示缺少 `termite-foxglove:humble` | 在 Jetson 仓库根目录执行 `docker build -f docker/foxglove.Dockerfile -t termite-foxglove:humble docker/` |
| 8765 端口被占用 | 停掉旧容器 `bash ~/termite-rover/scripts/foxglove_bridge.sh --stop`；或换端口 `--detach 8766` 并把连接 URL 改为 `ws://chl-desktop.local:8766` |
| Foxglove 要求登录/创建账号 | 必须用本机已装的 **Foxglove Studio 1.87.0**（开始菜单 `Foxglove Studio`）；更新版 2.x/3.x 会强制登录 |
| 连不上 8765 | Jetson 上 `docker ps | grep foxglove`、`ss -ltn | grep 8765`；确认 PC 与 Jetson 同网段、Jetson 防火墙未拦 |
| 只看到 `/rosout` `/parameter_events` | 确认 `termite_ros2` 在跑且 healthy、两边均为 `ROS_DOMAIN_ID=42` |
| 重开 App 没自动连 | 点「打开连接」→ Foxglove WebSocket → `ws://chl-desktop.local:8765`（布局 `Termite 现场` 仍在） |
| 主机重启后桥容器残留 | 脚本 `--detach`/前台启动会自动 `docker rm -f termite_foxglove_bridge` 清掉 Exited 旧容器；若旧容器仍在，先 `--stop` |
| 想现场看别的面板 | 在 Foxglove 里添加面板并保存布局即可；仓库副本 `foxglove/termite_layout.json` 可同步更新 |

> 该桥仅用于看数据；`connectionGraph` 能力下客户端无法发布命令或调用服务，脚本不启动 Nav2、不动底盘。


## 5. 2026-12-16 20:08 断电重启后复核

- Jetson 重新上电后 IP 由 `192.168.0.105` 变为 `192.168.0.106`（PC 为 `192.168.0.103`）；`~/.ssh/config` 的 `Host jetson` 用 `chl-desktop.local` 不受影响。
- 桥容器随主机断电停止且残留 Exited 记录；`foxglove_bridge.sh` 已加自动清理旧容器，`--detach` 重新启动后 8765 监听正常。
- Foxglove 用 `ws://chl-desktop.local:8765` 重连成功，布局 `Termite 现场` 仍在，RawMessages 实时显示 `/termite/detection` 和 `/detections`；桥日志显示 `Client 192.168.0.103 connected` 并订阅 `/scan /map /tf /tf_static /detections /termite/detection` 等。
- 串口顺序因重启变化（K230 `ttyACM0`、RRC `ttyACM1`、RPLIDAR by-id 到 `ttyUSB0`），`/dev/k230`、`/dev/rrc`、`/dev/radar_*` udev 软链均正确。


## 6. 2026-12-17 布局增强（电池/IMU/里程计曲线）

- 更新 `foxglove/termite_layout.json` 并同步写入本机布局库 `layouts-local/7e3b1b0e-...`（名称仍 `Termite 现场`）；Foxglove Studio 1.87.0 重开后 7 个面板全部加载：
  `3D!termite`、`Plot!speed`、`Plot!battery`、`Plot!imu`、`RawMessages!radar`、`RawMessages!vision`、`RosOut!logs`
- 新增曲线：`/odometry/filtered.twist.twist.linear.x`、`/odometry/filtered.twist.twist.angular.z`（并入速度/里程计图）、
  `/ros_robot_controller/battery.data`（电池图）、`/ros_robot_controller/imu_raw.linear_acceleration.x/y/z` 与
  `angular_velocity.z`（IMU 图）
- 实测已重新连接 `ws://chl-desktop.local:8765`：RawMessages 实时刷新 `/termite/detection`、`/detections`，7 个面板均在页面中；布局单测同步更新。
- 注：当前电池静置约 **12.22V**，低于建图建议 12.3V，现场前补电；电池曲线在桥连上时会实时刷新。
- 2026-12-17 02:24 `docker restart termite_ros2` 后，Foxglove 桥独立容器不受影响，Studio 保持连接，RawMessages 在节点恢复后继续刷新（`/termite/detection` 02:28:29 恢复更新）。
- 2026-12-17 02:35 主机整机断电重启后桥容器被停止；执行 `bash ~/termite-rover/scripts/foxglove_bridge.sh --detach` 重新拉起（8765 监听恢复），Foxglove Studio 自动恢复实时刷新（`/termite/detection` 02:37:29 更新），布局/连接 URL/曲线均保留。

## 7. 2026-12-18 CSI 面板（第 8 个面板）

- `wifi_csi_receiver` 新增数值话题（`std_msgs/Float32`）：
  - `/wifi/csi/rssi`（每帧，约 50 Hz）
  - `/wifi/csi/amp_mean`（每帧平均幅度）
  - `/wifi/csi/rate_hz`（每 5 s 报告窗口速率）
  - `/wifi/csi/age_ms`（last_age 毫秒，无数据时不发）
- `foxglove/termite_layout.json` 增加 `Plot!csi`（RSSI / 平均幅度 / 速率）并写入布局树底部三列
  （`Plot!imu | Plot!csi | RosOut!logs`）；本地布局库已同步更新（备份 `...bak_csi`）。
  本轮未重启 Foxglove Studio（进程未运行）；下次打开 App 会加载 8 个面板。
- 容器内实测数值话题 3 s：`/wifi/csi/rssi` 153 条（≈51 Hz）、`amp_mean` 152 条、`rate_hz` 1 条 50.4、`age_ms` 1 条 3.0 ms；
  `fusion_grid` 四项 pass；桥容器保持只读，不需要改镜像。
