# ROS 侧 `/cmd_vel` 仲裁（2026-12-15）

> 代码：`termite_bringup/cmd_vel_core.py`（纯逻辑）+ `cmd_vel_mux.py`（ROS 节点）  
> 配置：`config/cmd_vel_mux.yaml`；测试：`test/test_cmd_vel_core.py`（12 项）

## 和固件 B2 的分工

| 层 | 负责什么 |
| --- | --- |
| RRC-M4 固件 B2 | 接收器直接插 RRC-M4 USB HOST；手柄摇杆非零即接管，松开 1s 交还 ROS，300ms 失联停车；接管时丢弃 ROS 电机帧 |
| ROS `cmd_vel_mux` | ROS 内部多来源：手动 `/cmd_vel_manual` 优先于自动 `/cmd_vel_nav`，统一做超时归零和限幅，输出 `/cmd_vel` 给 `odom_publisher` |

所以：

- **B2 直控建图**：不需要 ROS mux，也不需要 Jetson 手柄节点；
- **自动导航 + 可选 ROS 手动源**：用 mux 防止手动桥和 Nav2 同时往 `/cmd_vel` 写。

## 话题与参数

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `manual_topic` | `/cmd_vel_manual` | 手动输入（如 `joy_teleop` 改发这里） |
| `auto_topic` | `/cmd_vel_nav_smoothed` | 自动输入（Nav2 `velocity_smoother` 输出，`nav2_auto.launch.py` 已重映射） |
| `output_topic` | `/cmd_vel` | 最终到底盘 `odom_publisher` |
| `publish_rate` | 20 Hz | 持续发 `/cmd_vel`，没有来源时发 0 |
| `max_linear` | 0.20 m/s | 与 `odom_publisher` 的 `/cmd_vel` 硬限幅一致 |
| `max_angular` | 0.50 rad/s | 同上 |
| `manual_hold` | 1.0 s | 摇杆回零/松开后保持手动占用 1s 再交还自动 |
| `manual_timeout` | 0.5 s | 手动消息超时后输出 0（故障安全），不会误落到自动 |
| `auto_timeout` | 0.5 s | 自动消息超时后输出 0 |

### 仲裁规则

1. 手动非零命令到达 → 立即接管，并持续续期 `manual_hold`；
2. 手动零命令（摇杆回中）→ 立即输出 0，但手动占用保持到 `manual_hold` 到期；
3. 手动占用期间手动消息超过 `manual_timeout` → 输出 0（`manual_stale`），不落回自动；
4. hold 到期后，自动消息 fresh → 交还自动；自动也 stale → 输出 0（`none`）；
5. 自动未 fresh 或手动未接管时，自动零/手动零不会抢占对方；
6. NaN/Inf 按 0；所有输出先限幅到 ±0.20 m/s / ±0.50 rad/s。

## 启动

```bash
ros2 run termite_bringup cmd_vel_mux --ros-args \
  --params-file /root/ros2_ws/install/termite_bringup/share/termite_bringup/config/cmd_vel_mux.yaml
```

接入方式（自动导航时，推荐直接用 `scripts/nav2_auto.sh` + `launch/nav2_auto.launch.py`）：

```bash
# Jetson 上；默认 use_amcl:=false（沿用 slam_toolbox 的 /map + map->odom）
bash ~/termite-rover/scripts/nav2_auto.sh
# 用 map_server + AMCL（先停 slam_toolbox），可带初始位姿
bash ~/termite-rover/scripts/nav2_auto.sh use_amcl:=true initial_pose_x:=0.0 initial_pose_yaw:=0.0
```

- Nav2：`nav2_auto.launch.py` 已把 `controller_server`/`behavior_server` 输出接到
  `cmd_vel_nav`，`velocity_smoother` 最终输出重映射到 `/cmd_vel_nav_smoothed`，
  mux 订阅该话题后输出 `/cmd_vel`；
- 可选 ROS 手动源：`joy_teleop` 把 `cmd_vel_topic` 改到 `/cmd_vel_manual`；
- `odom_publisher` 继续订阅默认 `/cmd_vel`，不用改。

## 速度限幅已统一（2026-12-15）

`odom_publisher_node.py` 的 `app_cmd_vel_callback()` 会把 `/cmd_vel` 限到
**±0.20 m/s / ±0.50 rad/s**。2026-12-15 已把 Nav2 参数统一到这一档：

- `desired_linear_vel: 0.20`
- `velocity_smoother.max_velocity: [0.20, 0.0, 0.50]`
- `velocity_smoother.min_velocity: [-0.20, 0.0, -0.50]`
- `behavior_server.max_rotational_vel: 0.5`

mux 默认限幅也是 0.20/0.50，三层一致。想放开到硬件 0.4 m/s 时，先明确改
`odom_publisher` 的限幅（或换 `/controller/cmd_vel` 路径）并实测后再一起改。

## 验证状态

- 纯逻辑 12 项单测通过（100% 行/分支覆盖，已进 CI，全套 175 项）；
- ROS 节点在 `termite-nav2:humble` + `ROS_DOMAIN_ID=43` 用假 publisher 冒烟
  **PASS**（2026-12-15）：
  - auto `(0.9, -0.9)` → 限幅 `(0.2, -0.5)`
  - manual `(0.12, 0.1)` 覆盖 auto → `(0.12, 0.1)`
  - manual 回零 → 立即 `(0, 0)`，保持约 1s 后自动恢复 `(0.15, 0)`
  - auto 超时 0.5s → `(0, 0)`
- `nav2_auto.launch.py` 集成冒烟（2026-12-16）：domain 42 `use_mux:=false` 到
  `Managed nodes are active`；domain 43 `use_amcl:=true use_mux:=true` 到
  `Managed nodes are active`；静止 bag + `use_sim_time:=true` 回放下 `/cmd_vel`
  由 mux 以 ~20 Hz 发布零命令（12 s 243 条），未触碰 domain 42 实时栈。
- 真正上车切换（B2 直控 vs mux 自动）仍按 `docs/上车测试计划.md` 现场验证。
