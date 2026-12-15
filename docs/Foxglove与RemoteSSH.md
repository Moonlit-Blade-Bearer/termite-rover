# Foxglove 实时可视化 + VS Code Remote-SSH（2026-12-16）

> 目标：PC（Windows）上**不改 WiFi、不装 Linux**，就能远程进 Jetson 开发/排障，
> 并用 Foxglove 实时看 ROS2 话题，且全程**只读、不碰电机、不发 `/cmd_vel`**。

## 1. 已配置内容

### PC 侧（Windows）

| 项 | 状态 |
| --- | --- |
| VS Code | 已装（`D:\Microsoft VS Code`，1.148.0），**Remote-SSH 扩展已装**（`ms-vscode-remote.remote-ssh`） |
| SSH 别名 | `~/.ssh/config` 已追加 `Host jetson`（`HostName chl-desktop.local`、`User chl`、`ServerAliveInterval 20`）；`ssh jetson` 免密验证通过 |
| Foxglove | 已安装 **Foxglove 3.7.0**（官方最新 Windows 安装包，路径 `%LOCALAPPDATA%\Programs\foxglove-studio\Foxglove.exe`，开始菜单 `Foxglove`；原 Foxglove Studio 2.9.0 已被替换） |
| 布局文件 | 仓库 `foxglove/termite_layout.json`（3D `/scan`+`/map`+TF、`/cmd_vel` 曲线、`/termite/detection` 与 `/detections` 原始消息、RosOut 日志） |

使用 Remote-SSH：

```powershell
# 终端直连（已配好别名）
ssh jetson

# 或在 VS Code 左侧 Remote Explorer 选 jetson，打开 /home/chl/termite-rover
code --remote ssh-remote+jetson /home/chl/termite-rover
```

> SSH 只走公钥认证，未保存/索取密码；原 `pi5_team.conf` 配置保留不动。

### Jetson 侧（只读可视化桥）

| 项 | 说明 |
| --- | --- |
| 镜像 | `termite-foxglove:humble`（2.53 GB，基于 `termite-nav2:humble` + `ros-humble-foxglove-bridge` 3.6.3 + `ros-humble-vision-msgs`） |
| Dockerfile | `docker/foxglove.Dockerfile`；仓库根目录重建：`docker build -f docker/foxglove.Dockerfile -t termite-foxglove:humble docker/` |
| 启动脚本 | `scripts/foxglove_bridge.sh`（运行 `bash ~/termite-rover/scripts/foxglove_bridge.sh`，可选端口参数如 `8766`） |
| 运行方式 | 独立容器 `--net host --ipc host --cpus=1`；`ROS_DOMAIN_ID=42`；挂载 `/home/chl/ros2_ws:ro`；不修改/不重启 `termite_ros2` |
| 安全限制 | `capabilities:="[connectionGraph]"`：**客户端只能读话题**，不能发布话题（含 `/cmd_vel`）、不能改参数、不能调用服务 |
| 协议 | `foxglove_bridge` 3.6.3 使用 `foxglove.sdk.v1` 子协议；Foxglove 3.7.0 兼容（旧 Foxglove Studio 2.9.0 只支持 `foxglove.websocket.v1`，会握手失败） |

## 2. 使用步骤

1. **Jetson 起桥**（保持终端开着）：
   ```bash
   ssh jetson
   bash ~/termite-rover/scripts/foxglove_bridge.sh
   ```
   看到 `Server listening on port 8765` 即成功；Ctrl-C 退出后容器自动删除。
2. **PC 打开 Foxglove**（开始菜单 `Foxglove`）。
3. **导入布局**：`Layouts → Import from file…` 选择仓库里的
   `foxglove/termite_layout.json`（不同版本菜单文案略有差异；导入后可按需要拖动保存）。
4. **连接机器人**：数据源选 **Foxglove WebSocket**，地址填：
   ```
   ws://192.168.0.105:8765
   ```
   Jetson IP 可能变化，以 `ssh jetson hostname -I` 的第一个 IPv4（当前 `192.168.0.105`）为准。
   PC 与 Jetson 需在同一局域网（当前 PC `192.168.0.100` / Jetson 连 LM90）。
5. 在 3D 面板确认 `Fixed frame`/TF 能看到 `map → odom → base_footprint` 与 `/scan`、`/map`；
   Plot 看 `/cmd_vel.linear.x`、`/cmd_vel.angular.z`；RawMessages 看 `/termite/detection`、`/detections`。

可订阅的实时话题（实测桥启动后自动广播）：`/scan`、`/map`、`/tf`、`/tf_static`、
`/odometry/filtered`、`/odom_raw`、`/ros_robot_controller/imu_raw`、`/ros_robot_controller/battery`、
`/detections`、`/termite/detection`、`/cmd_vel`、`/fusion/status`、`/time_align/status` 等。

## 3. 验证记录（2026-12-16）

- `termite-foxglove:humble` 构建成功（镜像 2.53 GB）；启动日志出现
  `Server listening on port 8765`，并广播 `/scan`、`/map`、`/detections`、
  `/termite/detection`、`/cmd_vel` 等话题；`ros2 topic info` 确认 `/detections`
  （`vision_msgs/msg/Detection2DArray`）和 `/termite/detection`
  （`termite_interfaces/msg/TermiteDetection`）均可见。
- 从 PC 用 Python `websockets`（子协议 `foxglove.sdk.v1`）连
  `ws://192.168.0.105:8765` 成功，收到 `serverInfo`，`capabilities` 只有
  `["connectionGraph"]`（只读）。
- 停止后 8765 端口关闭、无残留 bridge 容器；`termite_ros2` 全程 healthy 未动，
  未启动导航、未发布 `/cmd_vel`。
- 布局文件已做 JSON 结构与面板引用一致性单测（面板 ID 与布局树一致；
  3D 面板跟随 `base_footprint`，启用 `/scan`、`/map`）；GUI 导入后按现场需要微调即可。

## 4. 常见问题

| 现象 | 处理 |
| --- | --- |
| 提示缺少 `termite-foxglove:humble` | 在 Jetson 仓库根目录执行 `docker build -f docker/foxglove.Dockerfile -t termite-foxglove:humble docker/` |
| 8765 端口被占用 | `bash ~/termite-rover/scripts/foxglove_bridge.sh 8766`，Foxglove 地址同步改 `ws://192.168.0.105:8766` |
| Foxglove 只看到 `/rosout` `/parameter_events` | 确认 `docker ps` 里 `termite_ros2` 在跑且 healthy；确认两边均为 `ROS_DOMAIN_ID=42`、同一局域网 |
| 旧 Foxglove Studio 2.9.0 连不上 | 换用已安装的 Foxglove 3.7.0（桥 3.6.3 用 `foxglove.sdk.v1`） |
| PC 连不上 8765 | 在 Jetson 上 `ss -ltn | grep 8765` 确认在监听；确认 PC 与 Jetson 同网段、Jetson 防火墙未拦截 |
| 想改布局 | 导入 `foxglove/termite_layout.json` 后在 Foxglove 中调整，右键 Layout 导出覆盖即可 |

> 该桥仅用于看数据；不要把它当成控制通道——`connectionGraph` 能力下无法发布命令或调用服务，
> 且脚本本身不启动 Nav2、不动底盘。
