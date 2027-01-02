# ROS 侧 `/cmd_vel` 仲裁（2027-01-02 单写者改造）

> 代码：`termite_bringup/cmd_vel_core.py`（纯逻辑）+ `cmd_vel_mux.py`（ROS 节点）  
> 配置：`config/cmd_vel_mux.yaml`；测试：`test/test_cmd_vel_core.py`（12 项）

## 和固件 B2 的分工

| 层 | 负责什么 |
| --- | --- |
| RRC-M4 固件 B2 | **实车唯一手柄入口**：接收器直接插 RRC-M4 USB HOST；手柄摇杆非零即接管，松开 1s 交还 ROS，300ms 失联停车；接管时丢弃 ROS 电机/总线舵机/PWM 舵机帧（补丁 0006），Jetson 断开仍可由手柄控车 |
| ROS `cmd_vel_mux` | **基础栈常驻（`robot.launch.py`，respawn）**，是 `/cmd_vel` 的唯一发布者；手动 `/cmd_vel_manual` 优先于自动 `/cmd_vel_nav_smoothed`，统一做超时归零和限幅 |

所以：

- **B2 直控建图**：固件层直接控底盘，ROS 侧 mux 继续发零命令，不会和手柄打架；
- **自动导航**：Nav2 输出经 mux；B2 手柄接管时固件层优先，Jetson 断开也不影响；
- **Jetson 手柄**：`teleop.launch.py`/`joy_teleop` 仅台架调试用，不接实车；
  所有 ROS 来源仍必须经过 mux，禁止任何节点再直接写 `/cmd_vel`；
- **故障安全**：mux 节点挂掉时 launch 1s 内重启；这期间没有 `/cmd_vel`，`odom_publisher` 停发上位机帧，固件 500ms 失联看门狗停电机。

## 话题与参数

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `manual_topic` | `/cmd_vel_manual` | 手动输入（`joy_teleop` 缺省发这里） |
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

## 启动与接线

- **基础栈**（容器默认 `mapping.launch.py` → `robot.launch.py`）已包含 cmd_vel_mux，不需要再单独启动：
  ```bash
  ros2 launch termite_bringup robot.launch.py
  ```
- **ROS 手柄（仅台架调试，实车手柄固定插 RRC-M4）**：`teleop.launch.py` 的
  `joy_teleop` 默认输出 `/cmd_vel_manual`，经基础栈 mux 到 `/cmd_vel`：
  ```bash
  ros2 launch termite_bringup teleop.launch.py source:=js   # 台架 only
  ```
- **自动导航**（`scripts/nav2_auto.sh` / `nav2_auto.launch.py`）：`velocity_smoother` 输出 `/cmd_vel_nav_smoothed`，由基础栈 mux 订阅并输出 `/cmd_vel`。`use_mux` 默认 `false`；只有隔离离线测试（没有基础栈）才显式传 `use_mux:=true`，车上不要开第二个 mux。
- **不要**让任何节点直接发布 `/cmd_vel`（包括调试脚本）；统一发 `/cmd_vel_manual` 或 `/cmd_vel_nav_smoothed`。

## 速度限幅已统一（2026-12-15）

`odom_publisher_node.py` 的 `app_cmd_vel_callback()` 会把 `/cmd_vel` 限到
**±0.20 m/s / ±0.50 rad/s**。Nav2 参数已按此统一：

- `desired_linear_vel: 0.20`
- `velocity_smoother.max_velocity: [0.20, 0.0, 0.50]`
- `velocity_smoother.min_velocity: [-0.20, 0.0, -0.50]`
- `behavior_server.max_rotational_vel: 0.5`

mux 默认限幅也是 0.20/0.50，三层一致。想放开到硬件 0.4 m/s 时，先明确改
`odom_publisher` 的限幅（或换 `/controller/cmd_vel` 路径）并实测后再一起改。

## 验证状态

- 纯逻辑 12 项单测通过（100% 行/分支覆盖，已进 CI）；
- ROS 节点在 `termite-nav2:humble` + `ROS_DOMAIN_ID=43` 用假 publisher 冒烟
  **PASS**（2026-12-15）：
  - auto `(0.9, -0.9)` → 限幅 `(0.2, -0.5)`
  - manual `(0.12, 0.1)` 覆盖 auto → `(0.12, 0.1)`
  - manual 回零 → 立即 `(0, 0)`，保持约 1s 后自动恢复 `(0.15, 0)`
  - auto 超时 0.5s → `(0, 0)`
- `nav2_auto.launch.py` 集成冒烟（2026-12-16）：隔离测试 `use_mux:=false` 到
  `Managed nodes are active`；`use_mux:=true` 时到 active，静止 bag + `use_sim_time:=true`
  回放下 `/cmd_vel` 由 mux 以 ~20 Hz 发布零命令（12 s 243 条），未触碰 domain 42 实时栈。
- `health.sh` 现在也检查 `/cmd_vel` 是否持续有输出（基础栈 mux 存活）。
- 真正上车切换（B2 直控 vs mux 自动）仍按 `docs/上车测试计划.md` 现场验证。
