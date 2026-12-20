# 白蚁探测无人车 —— 执行清单（todo）

> 详细验收标准/验证命令见同目录 `plan.md`；完成一项勾一项；每个里程碑结束建议录一段演示视频 + `ros2 bag` 存档。

## Phase 0：启动（它们可以先做）
- [x] T0.1 ✅ 全部完成（2026-11-09）：公开仓库 https://github.com/Moonlit-Blade-Bearer/termite-rover ，main 已含骨架提交 5827633 + 53c0513
- [x] T0.2 采购清单定稿（盘点完成：白蚁来源 D4 已落实；**待下单 A8**［12V→5V 同步整流 ×2 双轨，选型已定稿 2026-11-11］/B3/F1/F5/F6；B1（K230）已到货并完成 T5.1/T5.2，见 docs/盘点清单.md「盘点结论」）
- [ ] T0.3 上板开发环境：VS Code Remote-SSH 进 Jetson/Pi5 + Foxglove Studio 看话题 + 容器内 colcon helloworld（PC 只留 VMware 备刷机恢复）——🟡 **2026-12-16 Jetson/PC 侧已配好**：VS Code 1.148 + Remote-SSH 扩展已有，`~/.ssh/config` 加 `Host jetson`（`ssh jetson` 验证通过）；PC 装 **Foxglove Studio 1.87.0**（最后开源免登录版；新版 2.x/3.x 启动强制登录）；Jetson 构建 `termite-foxglove:humble` 只读桥镜像（**foxglove_bridge 0.8.5 legacy** + vision_msgs，`capabilities=[connectionGraph]`，独立容器不碰 `termite_ros2`）；布局已直接写入 Foxglove 本地布局库并选中 **`Termite 现场`**（`foxglove/termite_layout.json`），GUI 已实际连接 `ws://chl-desktop.local:8765`（20:08 主机重启后重连）并显示实时 `/termite/detection` 与 `/detections`；bridge 后台容器 `termite_foxglove_bridge` 已起（脚本 `--detach/--stop`）。详见 `docs/Foxglove与RemoteSSH.md`。**剩余**：Pi5 Remote-SSH 未配（本机仍有 `pi5_team.conf`）。
- [ ] T0.4 手柄 + 工具到位（PC 上能发 /teleop/cmd_vel）

### Checkpoint A
- [ ] 硬件全部到齐或明确到货时间

## Phase 1：底盘（脊髓）
- [x] T1.1 幻尔控制器上电自检（✅ 用户完成 2026-11-09，舵机/急停正常；2026-11-11 用户确认无异常）
- [x] T1.2 ✅ 2026-11-23 验收：官方 ROS2 驱动栈（`ros_robot_controller` + `controller`）在 **Jetson 容器内**跑通；`/odom_raw` ≈42 Hz（要求 30–50 Hz）、IMU ≈19.5 Hz、battery ≈0.95 Hz
- [ ] T1.3 手柄遥控：10m 往返 ×3 无碰撞，急停 < 0.2s
- [ ] T1.4 里程计标定 + 实测最小转弯半径 R_min，出《标定记录.md》

## Phase 2：Jetson 大脑
- [x] T2.1 ✅ L4T 检查完成（2026-11-12）：**R32.7.6 = JetPack 4.6.6（官方最新）→ 免刷机**；r32.7.1 容器可直接跑（同 32.7 线，CUDA 10.2 不变）。下一步 T2.2 起容器
- [x] T2.2 Docker + `dustynv/ros:humble-ros-base-l4t-r32.7.1` + compose.yaml（开机自启）——✅ 初验通过（2026-11-13）：镜像已拉、容器内 `ros2 topic list` 正常（/parameter_events /rosout）；ROS 为源码编译安装于 `/opt/ros/humble/install/`（bash 启动已自动 source）。
  - ✅ **完成（2026-11-25）**：派生镜像 `termite-ros:humble-l4t-r32.7.1`（`docker/Dockerfile`）补齐 libgeographic17 / boost / TBB / ceres / pyserial；容器 `restart: unless-stopped` + `entrypoint.sh` 开机直接起建图栈；串口 `/dev` 全挂 + udev `/dev/rrc` 可见。详见 `docs/系统固化与运维.md`。
- [x] T2.3 幻尔驱动包容器内 colcon build，遥控链路复现——✅ 编译完成（2026-11-17）：官方 JetAcker 仓 commit 80639fd 六包在 `dustynv/ros:humble-ros-base-l4t-r32.7.1` 容器内 colcon build 全过（1min44s，纯警告），`ros2 pkg list` 识别正常；udev 规则 `/dev/rrc` 已装板上（99-rrc.rules，SYMLINK ttyACM0→rrc，MODE 0777）。
  - 🔴 **卡点（2026-11-22）：插错 USB 口**。RRC-M4 板有两个独立 USB 串口（各自一颗 CH9102F）：
    - **USB 串口 1 / UART1**（Type-C，115200）= 烧录 + 调试口。当前接的就是它 → 只能收到固件 `LOG_DEBUG` 文本（`Start...` / `position:-23131` / `duration:23631`，每次开串口复位后打印一次），1M 下全是误码（`00/f8/80`）。
    - **USB 串口 2 / UART3**（1000000）= RRC 协议口，官方 `ros_robot_controller` 驱动要的就是它（`Board(device="/dev/rrc", baudrate=1000000)`）。官方 FAQ 明确建议「通信走串口 2，串口 1 留给烧录」。
  - ✅ **运行时验收通过（2026-11-23 晚，板子已救活，无需换硬件）**：
    - 根因链：① 板上原固件是"总线舵机示教"demo（非 ROS）；② 首刷的 `JETACKER.hex` IMU 上报被注释且**启动时自锁 RDP**，导致刷后静默+SWD 失联；③ 白色原装 ST-Link 个体故障，换 **U盘式 clone（带 RST 脚）** 后 SWD 恢复。
    - 救活关键：用 clone + OpenOCD（`stm32f407ve_custom.cfg` 强制 512KiB），**保持 halt 不让旧固件运行**，`unlock 0 → mass_erase → flash write_image Acker_12V.hex` 一气呵成，独立会话 `verify_image` 通过（109,024 bytes）。
    - 正确固件 = `RosRobotControllerM4_阿克曼_12V.hex`（IMU 上报激活）。协议口 = CH9102 `...3600`（UART3，1M）。
    - 实测：`/ros_robot_controller/imu_raw` ≈19.5Hz、`battery` ≈0.95Hz、**`/odom_raw` ≈42Hz（达标 30–50Hz）**。
    - 完整踩坑/工具链/救活命令见《RRC-M4刷机与解锁排障记录.md》。
- [x] T2.4 robot_localization EKF（odom_raw+imu→odom）+ TF 树，rviz 检查贴合无漂移（官方 controller 包自带 ekf.yaml 可作起点）
  - ✅ **编译通过（2026-11-25）**：`robot_localization`（humble-devel 3.5.5）+ `geographic_msgs` + `diagnostic_updater` + `angles` 源码编译成功。踩坑：① Jetson Nano 内存不足，`ros_filter.cpp` 编译被 OOM kill → 加 3GB swap + `CMAKE_CXX_FLAGS_RELEASE=-O0`（注意 `-O1` 会被 Release 的 `-O3` 覆盖）；② 测试代码与容器 rclcpp API 不兼容 → `-DBUILD_TESTING=OFF`。
  - ✅ **运行时验收（部分）**：EKF 输出 `/odom` ≈30Hz，TF 链 `odom→base_footprint→base_link→imu_link` 完整（Humble 自带 `static_transform_publisher` 只发一次，改用持续发布的 `config/static_tf_pub.py`）。
  - ✅ **完整验收（2026-11-25）**：板子 `...3600` 口接回 Jetson 后，`/ros_robot_controller/imu_raw` ≈19.6Hz、`battery` ≈0.96Hz；单发布者/单订阅者（EKF）；EKF 输出 `/odom` ≈30Hz，TF 链 `odom→base_footprint→base_link→imu_link` 完整。**T2.4 完成**。配置与启动脚本见 `config/`。
  - 经验：Jetson Nano 编译大 C++ 文件必须加 swap + `-DCMAKE_CXX_FLAGS_RELEASE=-O0`（`-O1` 会被 Release 的 `-O3` 覆盖）；测试代码用 `-DBUILD_TESTING=OFF` 跳过；Humble 的 `static_transform_publisher` 只发一次，后启动监听者收不到，改用 `config/static_tf_pub.py` 持续锁存发布。

## Phase 3：建图
- [x] T3.0 手柄遥控链路（2026-11-25）：飞智八爪鱼5 + 2.4G 接收器插 **Jetson** USB 口。内核 xpad 是内置驱动但白名单缺飞智 `37d7:2501`，接口 0（ff/5d/01 = XInput）无人接管 → 用 `new_id` 绑定，已做持久化（`termite-xpad.service` + `99-flydigi-xpad.rules`，热插拔自动生效）。容器内无 `joy` 包，自写 `linux_joy`（读 `/dev/input/jsX` → `/joy`，50Hz）与 `joy_teleop`（`/joy` → `/cmd_vel`，死区 0.08、限速 ±0.15 m/s / ±0.4 rad/s、0.5s 超时归零、可配死手键）。实测 8 轴 11 键：axis1=左摇杆Y（上推=-1）、axis3=右摇杆X（右推=+1），四方向合成消息验证通过（前 +0.15 / 后 -0.15 / 右 -0.4 / 左 +0.4）。启动：`ros2 launch termite_bringup teleop.launch.py source:=js`。
  - 注意：**控制板固件不认该接收器**——插 RRC-M4 的 USB HOST 口时 IMU 正常但 `/ros_robot_controller/joy` 完全无数据（固件只解析幻尔自家手柄报文），故走 Jetson 路线。
- [x] T3.0b 固件 B1：飞智 XInput 直连 RRC-M4（2026-12-09）——新增 `usbh_xinput` 主机类（认领 FF/5D/01 接口），补齐工程里缺失的 `USBH_Process` 调用，修复 UART DMA 失败死锁，10ms 限流。实测：设备 `37d7:2501` 枚举成功，GAMEPAD 帧约 34Hz，左摇杆前 ly=+127 / 后 -128 / 右 lx=+127，A→0x0100、LT→0x0001、RT→0x0002。**2026-12-10 报文解析拆成纯函数 `xinput_parse.c`，主机测试 9 组通过**。文档 `docs/固件补丁B1-XInput手柄.md`。**注意：ST-Link 插着时接收器会把 CH9102 串口拖死，烧录后必须拔掉 ST-Link。**
- [x] T3.0c 固件 B2：手柄直控底盘 + ROS 仲裁（2026-12-09，**代码完成、未上车**）——新增 `gamepad_ctrl.c/.h`，HID/XInput 双路径共用；仲裁规则「摇杆有动作接管、松开 1 秒交还 ROS、300ms 失联停车」，手柄接管时补丁A 看门狗跳过；死手键 LB=0x4000（幻尔 L1 / 飞智 LB 均实测）。编译 0 Error / 0 Warning。**2026-12-10 主机仿真 16 项全部通过**（`firmware/tests/host/`，CI 自动跑）。上路后需核对后退转向符号。文档 `docs/固件补丁B2-手柄直控底盘.md`。
- [x] T3.0d 固件协议入口加固（2026-12-10）——`packet_handle.c` 增加 `data_length`、`motor_id`、`servo_id`、`servo_num` 边界检查，修复畸形帧越界读写风险。Keil 0 Error / 0 Warning（Code 117,752 B），cppcheck 无新增问题，`0003` 补丁 14 文件复验一致。文档 `docs/固件协议入口加固.md`。
- [x] T3.0e 固件工程化（2026-12-11）——失联看门狗抽成纯函数并加 8 项主机测试；电机速度改走 `encoder_motor_set_speed()` 限幅；新增 `scripts/build_firmware.ps1`（全量/增量构建 + manifest/SHA256）；整理 `docs/RRC-M4串口协议.md`。Code 117,824 B，补丁 16 文件复验一致。
- [x] T3.0f 固件完整性收尾（2026-12-11）——可复现构建验证（干净源码+补丁重建 hex 一致，修复 `apply_patches.ps1` 在仓库内静默跳过补丁的 bug）；FreeRTOS 栈溢出/堆耗尽钩子；Keil map 内存分析（`scripts/analyze_keil_map.py`）；`packet_handle` 边界回归 18 项。Code 117,984 B，补丁 17 文件复验一致。
- [x] T3.0g ROS2 节点静态审查（2026-12-11）——修复 `vision_receiver` 的 deque 并发迭代/零尺寸/非列表 detections，`termite_detector` 的 `stride=0`、cfg 文件与串口关闭、锁外读计数；新增 `rrc_protocol.py` 纯 Python 协议工具与 17 项测试。运行时验证待 Jetson。
- [x] T3.0h 烧录脚本与节点收尾（2026-12-11）——`flash_firmware.ps1` 校验 manifest/SHA256、检测 ST-Link、支持 dry-run；`linux_joy` 补 EOF/拔出处理；`static_tf` 零偏移与 TF_REPEATED_DATA 风险记录在静态审查文档。
- [x] T3.0i 基线冻结（2026-12-11）——`v0.9.0-firmware` tag/release，hex SHA256 `BA112EF3…3902AE`；`docs/上车测试计划.md`（烧录→架空→static_tf→路试→建图→失联→回滚）；`joy_input_core`/`fusion_core` 纯逻辑测试，pytest 共 58 项。
- [x] T3.0j 主机侧加固（2026-12-11）——`packet_handle` 增加 20 万帧随机畸形帧 fuzz（确定性 xorshift）；`run_host_test.py --analyze` 跑 `gcc -fanalyzer`；CI `firmware-host` 带 `--analyze`，另有 `firmware-sanitize` 用 ASan/UBSan 重跑；Python CI 加 3.10/3.12 矩阵 + coverage（137 项，纯逻辑行覆盖约 96.1%、分支覆盖约 94.6%；3.9 本地 venv 也验证过）；另加 `ruff`、全包 17 个模块的 `mypy`、`pip check`、全脚本语法检查；分支覆盖门槛 93%。
- [x] T3.1 A1 驱动 → /scan 稳定输出（2026-11-25）：`rplidar_ros`(ros2 分支) 编译通过，`/dev/serial/by-id/...CP2102...` 稳定口，health OK、固件 1.27，Standard/Express 均 **≈6.7Hz**（A1 在 2kHz 采样下硬件上限，**未达原定 ≥8Hz 指标**，但足以建图；若必须 ≥8Hz 需换雷达或降采样角度数）。
- [x] T3.2 slam_toolbox online_async + mapping.launch.py（2026-11-25）：源码编译成功（humble 分支，裁掉 RViz 插件依赖；补 `interactive_markers`；修 TBB CMake、rclcpp client.hpp GCC7 转换构造、头文件双层目录）。`/map` 已发布（83×69 栅格），TF 树 `map→odom→base_footprint→base_link→{imu_link,laser}` 完整。启动入口：`ros2 launch termite_bringup mapping.launch.py`。
- [ ] T3.3 遥控低速绕场建图 ×3 次一致性达标 → map_saver 入库 maps/（待现场操作：车动起来后地图才会扩展）。🟡 2026-12-15 已保存原地小图快照 `maps/termite_map.*`（67×79，0.05m，50 占据 / 404 自由 / 4839 unknown），仅用于 Nav2 离线验证，**不能当完整导航地图**。🟡 2026-12-16 一键建图会话脚本 `scripts/mapping_session.sh` 已就绪并冒烟（K230 恢复后）：预检全绿无 WARN，`--duration 5` 录 5.27s/1031 条、9/9 话题有数据（`/detections` 47）+ 自动存地图；Enter/Ctrl-C 交互结束路径均 PASS（rc=0、bag+地图落盘）；测试产物已清理。
- [ ] T3.4 建图全程录包

### Checkpoint B（核心：自主导航闭环）
- [ ] T4.1 AMCL 定位误差达标——🟡 **2026-12-15 离线管道通过**：`map_server` 加载保存地图，AMCL 在隔离帧 `map_test` 下发 `/amcl_pose` + 501 粒子云（std 0.074/0.104 与协方差一致）和 `map_test→odom` TF（避免抢现有 `slam_toolbox` 的 `map→odom`）。**剩余**：行驶中定位误差/重定位，需完整地图。
- [ ] T4.2 Nav2 阿克曼参数（SmacPlannerHybrid DUBIN + RPP + 关 rotate_to_heading + inflation ≥ R_min×1.2）——🟡 **2026-12-15 独立镜像 + 启动 + 车不动离线验证 + 脚本收编**：`termite-nav2:humble`（2.48GB，Nav2 1.1.20）；`config/nav2_params.yaml` + 去 Spin BT。**规划干跑**：目标 `(0.4,0.4,-30°)` 成功，47 点/3.397m，最小半径 **0.449m**、全程前进、0 `/cmd_vel`；修掉 `smooth_path: true` 导致 R≈0.28m，改 `false`。**costmap**：footprint 0.304×0.268（padding 后 0.344×0.308）、inflation **0.54m**（按 R_min×1.2 从 0.45 上调）、global/local 障碍层标记 live `/scan` 正常、50/50 保存障碍进 global lethal；scan 到地图最近墙中位 0.039m（小图不完整，P90 1.4m）。**Ackermann/配置测试**：`ackermann_core.py` 9 项 + `test_nav2_config.py` 7 项。**RPP 离线仿真**：`scripts/nav2_offline/rpp_sim.py`，lookahead 收紧为 min 0.25 / t 1.2 / max 0.75 / dist 0.45，S 弯 P95 0.058→0.035m、6/6 到达。**脚本**：`scripts/nav2_offline/run_on_jetson.ps1` 三阶段复跑 PASS。**剩余**：完整绕场地图、实车低速闭环、RPP 实车复核。
- [ ] T4.3 5 航点脚本：10 次目标 ≥ 8 次全自动——🟡 **2026-12-16 脚本/离线验证完成**：`config/waypoints_patrol.yaml`（5 占位航点）+ `waypoint_core.py` + `waypoint_patrol.py` + `scripts/nav2_patrol.sh`；支持 `--goals 10`、单目标超时 `cancel_goal_async`、`--retries 1`、汇总/JSON、`--dry-run`。隔离 domain 43 mock action server 验证：wp1 首次 abort 重试成功、wp2 首次挂起 1.23s 超时 cancel 后重试成功、wp5 永远 abort；结果 **8/10 成功**、失败 2、总尝试 14、`passed=true`、rc=0；dry-run PASS；纯逻辑 21 项测试；mock server + 自动校验已收编 `scripts/nav2_offline/`（`run_on_jetson.ps1 -Mode patrol` PASS；并补齐退出码边界：阈值不达标 rc=1、坏配置 rc=2、无 action server rc=2）。**剩余**：现场按地图填坐标、实车跑 ≥8/10。详见 `docs/航点巡检脚本.md`。
- [ ] T4.4 调参笔记 + bag 复现闭环
- [x] T4.6 自动导航 launch 集成离线冒烟（2026-12-16）——`nav2_auto.launch.py` + `scripts/nav2_auto.sh`：domain 42 `use_mux:=false` 到 active；domain 43 假 TF + `use_amcl:=true` 验证 map_server 读 67×79 地图、AMCL 激活、9 节点 active；domain 43 静止 bag + `use_sim_time:=true` 回放验证 map_server/amcl/planner/controller/mux 全链路 active、`/cmd_vel` 由 mux 发 20Hz 零命令（12s 243 条），未碰 domain 42。另 `deploy.ps1` 加 UTF-8 BOM 修 PS5.1 解析问题并复测完整部署/构建通过。
- [ ] T4.5 ROS 侧 `/cmd_vel` 仲裁（manual/auto + 超时 + 限幅）——🟡 **2026-12-15 代码/单测/节点冒烟完成**：`cmd_vel_core.py` + `cmd_vel_mux.py` + `config/cmd_vel_mux.yaml`，12 项单测；隔离 domain 43 节点冒烟 PASS（auto 限幅 0.9/-0.9→0.2/-0.5、manual 覆盖、回零 1s 保持、auto 0.5s 超时归零）。**剩余**：实车联调（自动导航 vs B2 直控切换）。**2026-12-15 已统一限幅**：Nav2 `desired 0.20`、`velocity_smoother [0.20,0,0.50]`、`behavior max_rotational_vel 0.5`，与底盘 `odom_publisher` 的 `/cmd_vel` 0.2/0.5 一致。**2026-12-16 集成完成**：`launch/nav2_auto.launch.py` + `scripts/nav2_auto.sh`（velocity_smoother→`/cmd_vel_nav_smoothed`→mux→`/cmd_vel`，可选 map_server+AMCL），`use_mux:=false` 在 domain 42 冒烟到 `Managed nodes are active`，mux 链路在 domain 43 验证 `/cmd_vel` 由 mux 发布。详见 `docs/cmd_vel仲裁.md`。

## Phase 5：视觉（可与 Phase4 并行）
- [x] T5.1 K230（CanMV）摄像头 + KPU YOLO demo——✅ **2026-11-26 完成**：CanMV v1.5 / GC2093，无屏方案（`Display.VIRT` + chn0 绑层），YOLOv8n 320 实测 **19.3 FPS**，COCO person 连续检出。踩坑与做法见 `docs/K230视觉链路.md`。
- [x] T5.2 帧协议（`$D,seq,json,crc16`）+ Jetson 解析 → `/detections`——✅ **2026-11-26 链路打通并完成 30 分钟验收**：K230 约 9.4 帧/秒、Jetson 发布 `vision_msgs/Detection2DArray`；30 分钟实测 **16955 帧 / bad_crc=0 / bad_json=0，丢帧率 0.00%**（要求 <0.5%），`/detections` 稳定 8.9Hz。K230 已做开机自启（CRC 校验 main.py；2026-12-17 起 `MAX_SEC=0` 永不退出）。
- [x] T5.3 K230 桌面串口冒烟（2026-12-12）——`main.py` CRC 门核对通过（detector 当前 CRC 0x4A53）；COM13：空场景 90 帧/0 dets、人像复测 89 帧/**89 dets**、person score 0.818–0.855、主机 9.0 FPS/K230 内部 17.9 FPS、bad_crc/bad_json=0。相机→YOLO→CRC→USB CDC 全链路正常。脚本 `scripts/k230_serial_smoke.py`。
- [x] T5.4 K230 5 分钟长稳/延迟（2026-12-12）——COM13 300s：2,639 帧、host 8.795 FPS、内部 17.7 FPS、bad_crc/bad_json=0，每分钟 527–529 帧稳定；帧间隔 P50/P95 105/207ms，age P50/P95 52.5/99.7ms。脚本 `scripts/k230_long_soak.py`。
- [ ] T5.3 云台 2 轴 /gimbal_cmd 顺滑 + 限位保护
- [ ] T5.4（可选）深度相机 + RTAB-Map

## Phase 6：超声波补盲
- [ ] T6.1 HC-SR04P 单路 3.3V 验证（玻璃 1.2m 稳定）
- [ ] T6.2 接入 costmap（nav2_range_sensor_layer / 转点云），玻璃绕行实拍
- [ ] T6.3 前向 3 路扇形标定

## Phase 7：机械臂独立（与 3–6 并行）——2026-11-11 改版：ArmPi Ultra 整机方案
- [ ] T7.0 开箱自检：官方 demo——舵机角度读写、深度相机 RGB+深度流、拖动示教→复现（录视频留档）
- [ ] T7.1 ROS2 版本确认（厂家镜像）+ 与 Jetson Humble 同域联调（talker/listener 联通）
- [ ] T7.2 关节控制节点映射 `/arm/joint_cmd` + 深度相机话题并入 M5；急停 < 0.5s（暂不引入 MoveIt2）
- [ ] T7.3 上车固定 + 供电：3S→7.4V/≥5A buck（独立于 5V 双轨）+ 急停按钮联动
- [ ] T7.4 安全姿态序列（断电自由位、收拢位）+ 工作包络表（避开激光/毫米波视场）

## Phase 8：机械臂并入
- [ ] T8.0（如需）Humble↔Jazzy 通信验证
- [ ] T8.1 Jetson↔Pi5 有线直连 + 静态 IP + multicast 通过；50Hz 不抖
- [ ] T8.2 chrony 对时（offset < 5ms）
- [ ] T8.3 协同任务链：探测点→导航→云台对准→机械臂动作 ×3 全自动

### Checkpoint C（全车协同）
- [ ] 车 + 云台 + 机械臂联合作业演示成功

## Phase 9：白蚁探测（各小块应提前穿插启动）
- [x] T9.0 选型定稿：IWR6843AOPEVM 已到手 + 白蚁来源 D4 已落实（DCA1000EVM：没有 → 暂缓补购，三轮预实验后决定）
- [x] T9.1 采集链路 + 环境箱——✅ 用户已自建 44GB/747 会话数据集（2026-10-18 审计通过）；✅ **Jetson 接收器（2026-11-26）**：`scripts/radar_receiver.py` 用数据集同款 cfg 启动 IWR6843，读 921600 数据口解析 384 字节帧（4 天线 × 20 bin Q/I），输出与数据集完全一致的 167 列 CSV + 原始流；实测 99.5–99.9 fps、0 坏块；串口固定为 `/dev/radar_cfg` / `/dev/radar_data`。详见 `docs/毫米波接收器.md`。
- [ ] T9.2 信号链：SVD 去静杂波→特征→CNN 已有雏形（厚度回归 MAE 5.3mm/R²0.74）；剩余：STFT 微多普勒谱 + 分类任务解耦（用户 2026-11-09 决定暂缓）
- [x] T9.3 对照实验数据积累——✅ 厚度/湿度/木种网格已铺满（缺格 5 处、深度真值未标、140 会话时钟失效，详见 docs/白蚁数据集审计报告.md）
- [x] T9.4 检测模型：规则版→轻量CNN——✅ **2026-11-27 完成多任务版**：`MultiTaskCNN`（共享骨干 + 板厚回归 + 白蚁二分类），测试集 **AUC 0.9418**、敏感度 0.8078、特异度 0.9240（虚警 7.6%）、深度 MAE 5.497mm；session-held-out 110 个会话/25,846 窗口。产物 `checkpoints/best_multitask.pth`，流程见 `docs/T9.4-白蚁分类模型.md`。**2026-11-29 概率校准**：温度缩放 T=3.671，test NLL 1.179→0.402、ECE 0.130→0.095；已部署到节点。**待补**：真实活体实测。
- [ ] T9.5 /termite/detection 上车融合——🟡 **2026-11-26 管道打通**：`termite_detector` 节点（雷达→256帧窗口→CNN→自定义消息 @0.73Hz，推理 150ms），容器内 torch 1.10 装于挂载卷，随 `mapping.launch.py` 自启。**2026-11-27 接入 T9.4 多任务模型**，**2026-11-29 已部署到 Jetson（IP 改为 192.168.0.107）并实测**：模型 task=multitask（218,946 参数），`/termite/detection` 输出 `detected=false, confidence=2.0e-05, depth=17.85mm, infer_ms=177`（雷达对空房间，低置信度符合预期）。**剩余**：活体/木板实测（时间对齐已由 T10.3 完成）。
- [x] T9.6 雷达单路回放（2026-12-11）——`scripts/radar_replay.py` 把 `raw_uart_*.bin` 过 `PacketStreamParser` + `FrameAssembler`，对照同会话 167 列 CSV 的帧数/首末帧时间戳/首帧 I/Q。**全量批跑**：607 个会话有 raw，604 个有效、36,233,689 帧，604/604 与 `capture_summary.completed_frames` 一致；3 个空 raw、140 个只有 CSV（RTC 失效）；4 进程 181 秒。详见 `docs/雷达单路回放.md`。
- [x] T9.7 数据集 manifest（2026-12-11）——747 行：604 `ok_raw` + 140 `csv_only_ok`（167 列/行数全过）+ 3 `empty_raw`（`exclude=1`）；生成 `E:\白蚁\白蚁数据集\manifest.csv`。`scripts/build_dataset_manifest.py` 4 进程 19.6 秒。
- [x] T9.8 数据集划分审计（2026-12-12）——`split.json` 会话级 521/113/110、**0 重叠**；窗口总数 122,401 / 26,545 / 25,846 与 T9.4 完全一致；3 个不在 split 的会话正好是空 raw。`windows_per_session=4` 为旧字段（实际 233–235），已在审计报告标注。详见 `docs/数据集划分审计.md`。
- [x] T9.9 CSV-only 深检（2026-12-12）——140 会话 / 8,400,000 行：167 列、frame_id 连续、host_time_ns 单调、device_ts 可解析、IQ 抽样 int16 范围，0 错误；`scripts/audit_csv_only.py` 4 进程 45.7 秒。详见 `docs/雷达单路回放.md`。
- [x] T9.10 雷达预处理离线回放（2026-12-12）——CSV → 256 帧窗口 → `pipeline.svd_step/feature_step` → 20×80 float32；CSV-only 与 raw 各抽 5 窗，与 `all_x.npy` / `all_feats.npy` 逐窗口完全一致（max abs diff 0）；PC SVD ≈71–73 ms/窗。详见 `docs/雷达预处理回放.md`。
- [x] T9.11 端到端离线推理回放（2026-12-12）——加载 `best_multitask.pth` + 温度缩放，CSV→SVD→特征→detected/confidence/depth；正样本 50mm 5/5 检出、负样本 5mm 0/5 误报，prob 0.94/0.03，深度 47.91/7.92mm；PC CUDA 稳态 135–161ms/窗。详见 `docs/端到端离线推理.md`。
- [x] T9.12 全量 test split 复现（2026-12-12）——110 会话 / 25,846 窗：AUC 0.9418、acc 0.8500、sens 0.8078、spec 0.9239；depth MAE 5.498mm/RMSE 7.998/R²0.7200；温度缩放 NLL 0.4015/Brier 0.1139/ECE 0.0952，与 checkpoint 差异 ≤0.001。详见 `docs/全量测试集复现.md`。
- [x] T9.13 全量 CSV 重算（2026-12-12）——完全不读 `all_feats` 缓存，110 会话逐个 CSV→SVD→特征→模型；4 进程 121s，指标与 T9.12 完全一致。Windows 长线程池改用进程池稳定。详见 `docs/全量测试集复现.md`。
- [x] T9.14 test 误差分析（2026-12-12）——按厚度/木种/湿度/地点/会话拆分：45/50mm 深度 bias -10.4/-11.6mm；35/40mm 胡桃木正样本整会话漏检（FN 1471/1534）；50mm 榉木负样本 FP 396；榉木 MAE 7.94/acc≤5mm 0.33。详见 `docs/测试误差分析.md`。
- [x] T9.15 误差后处理落地（2026-12-12）——`depth_calibration.py` 薄板偏移（6≤raw<12 减 3.5mm）+ 保守区间（raw<12 ±10、12–35 ±15、≥35 ±15），节点输出 `debug_json` 带区间/置信度；test MAE 5.498→5.290，5mm 6.19→3.86，区间覆盖 0.992/0.853/0.979。阈值保持 0.5：val 中胡桃木 35/40mm 无正样本，分组阈值在 test 上反而降敏感度。湿度命名按采样原样保留。

## Phase 10：对齐与融合
- [x] T10.1 统一时基（Jetson chrony 服务端）——✅ **2026-11-26 完成**：chrony 替换 timesyncd（Aliyun 主源，Stratum 3，偏差 15µs），`allow 192.168.0.0/24` 对全网段授时，UDP 123 已监听；`entrypoint.sh` 增加开机时间守卫（年份正常才起栈，最多等 60s）。踩坑记录：`maxupdateskew 100` 太严会退回本地时钟；`local stratum 10` 会阻止上游同步。详见 `docs/时间同步.md`。**剩余**：PC 实测慢 12.27s 待配置、Pi5/K230 上线时指向 Jetson。
- [ ] T10.2 每条链路延迟标定表（误差 < 20ms）
- [x] T10.4 全传感器 15 分钟静止浸泡（2026-12-15）——PASS：954s/11 采样，scan 6.08–6.38、vision 8.83–8.99、radar 0.72–0.81 Hz，内存 1.55–1.62 GB、50 °C、0 dead/0 restart。详见 `docs/全传感器静止浸泡.md`。
- [x] T10.8 K230 2 小时长稳 + 电池静置监测（2026-12-16 20:19–22:19，`DUR=7200`，含 dmesg/udev + 电池电压）——**FAIL（复现静默离线）+ 定位 60min 规律**：718 个 10s 窗口；`/scan` 6.48–6.80 中位 6.67、`/termite/detection` 0.5–0.9 中位 0.80 全程稳定；`/detections` 约 50 分钟后归零（50 非零分钟行 / 69 零分钟行），最后有效帧约 **21:09:46**（`frames=31981` 冻结、bad_crc/json=0、last=4239.8s），而 `/dev/k230 -> ttyACM0` 全程在、device_watch 无变化、内核 USB/ACM **0 行**、udev **0 事件**、lsusb 无差异、容器 120 次状态全 running/0 重启。两次事件均符合 **枚举后约 60 分 04–05 秒**停帧（20:09:42→21:09:46=60m04s；00:49:38→01:49:43=60m05s），高度指向 K230 板端约 1 小时静默卡死（非 USB/主机/容器），`v0.9.0-firmware` 冻结期间现场长时需每约 1 小时重插或后续排期排查 K230 端。电池：first 12464 / last 12339 / min 12324 / max 12471 mV（n=6344≈0.9Hz，2h 掉压约 125mV，结束 12.34V ≥12.3V）。20:08 断电重启后已验证 K230 ttyACM0/RRC ttyACM1/RPLIDAR ttyUSB0 与 udev 软链；RRC 节点开机后 IMU/battery 无数据，单独 `pkill` 重拉 `ros_robot_controller`（respawn 2s，不重启容器）后恢复 IMU 19.69Hz、电池 12459mV。日志 `/tmp/k230_monitor_20261216_201936/`；详见 `docs/全传感器静止浸泡.md`。**根因 2026-12-17 已定位并修复：K230 `detector.py` 的 `MAX_SEC=3600` 定时退出（非硬件卡死），改 0 写卡后 70 分钟复测 PASS（见 T10.9）。**
- [x] T10.9 K230 SD 卡更新 + ≥1 小时复测（2026-12-17）——**PASS**：00:46 写卡（备份 `k230_sd_backup_20261217_004632\`，detector CRC 0x4A53/`MAX_SEC=0`、main.py `EXPECT=0x4A53` 回读校验通过，G: 已弹出）；00:52:17 上电；00:54:10–02:04:21 跑 `DUR=4200`（419 个 10s 窗）覆盖旧 60 分钟退出点（01:52:22）：`/detections` **8.76–9.09 Hz 中位 8.89、0 零窗口**；全程无 `$TIMEOUT/$STOP/$BOOT_*` 行；`/dev/k230` 无变化、内核 USB **0 行**、udev **0 事件**、容器 0 重启、结束后 frames=39994 仍增长；`/scan` 6.47–6.77 中位 6.60、`/termite/detection` 0.7–0.9 中位 0.80；电池 12247→12232（min 12219）mV，结束约 12.22V。日志 `/tmp/k230_monitor_20261217_005410/`；详见 `docs/全传感器静止浸泡.md`。
- [x] T10.10 冷启动 RRC 遥测自愈 + health.sh 直连体检（2026-12-17）——`docker/rrc_guard.py`（开机约 35s 宽限；IMU+battery 连续 20s 无数据且 `/dev/rrc` 在 → 自动重拉 `ros_robot_controller`，间隔 45s、最多 3 次）；entrypoint 后台启动，**2026-12-17 02:24 `docker restart termite_ros2` 实测生效**：日志 `[entrypoint] 启动 RRC 遥测自愈守护`/`[rrc_guard] started grace=35s stale=20s cooldown=45s max_attempts=3 dry_run=False`/`[rrc_guard] data OK: imu=1`，guard PID 95 常驻无误拉；dry-run 域 99 触发验证 + 真实域 42 不触发。同时修 `deploy.ps1` 的远端 sed 删行尾 r 问题（改 PC 侧 LF 统一 + tar 原子同步），health.sh 重启后实测 RESULT PASS（battery 12218mV 偏低）。`scripts/health.sh` 改 6s rclpy 直连探针（去掉 CLI daemon 依赖），重启后实测 scan 6.67/odom_filt 30.16/odom_raw 47.66/IMU 20.00/detections 8.83/radar 1.00Hz、battery 12218mV（<12.3V 提示偏低，现场前补电）、map 89×73@0.05、TF 0.000/0.000/0.000、RESULT PASS。Foxglove 布局加电池/IMU/里程计曲线（7 面板）并已重连验证。
- [x] T10.7 K230 30 分钟静止监测 + dmesg/USB 掉线日志（2026-12-16）——**PASS**：02:47 预检曾发现 K230 静默离线（`/dev/k230` 仍在、USB 无断开、frames=57426 冻结、bad_crc/json=0，最后有效帧约 01:49:43，距 00:49 重插约 60 分钟）；03:00:16 第 3 次重插恢复后跑 `DUR=1800`（03:01:30–03:31:38，179 个 10s 窗/31 次状态采样）：`/detections` **8.76–9.07 Hz 中位 8.89**（0 零窗）、`/scan` 6.07–6.30 中位 6.18、`/termite/detection` 0.4–0.9 中位 0.80；设备无变化、`journalctl -k` USB/tty/acm 过滤 **0 行**、udev 0 事件、lsusb 无差异、容器 0 重启、结束后仍收帧 last=0.1s。偶发静默卡死风险仍在（本次 30min 未复现）。日志 `/tmp/k230_monitor_20261216_030130/`；详见 `docs/全传感器静止浸泡.md`。
- [x] T10.6 K230 第二次重插后 15 分钟静止复测（2026-12-16）——PASS：893s/15 采样/89 频率窗口，scan 6.27–6.50（中位 6.38）、vision 8.76–9.00（中位 8.89）、radar 0.70–0.90（中位 0.80）Hz，内存 487.6–515.1 MB（中位 509.5），50.0 °C，0 重启且结束 healthy。详见 `docs/全传感器静止浸泡.md`。
- [x] T10.5 静止全链路 bag 基线（2026-12-15，K230 恢复后补录）——Jetson `~/ros2_ws/bags/static_full_20261215`：58.40s / 11,281 条 / 6.2MB，含 `/scan` 363、`/tf` 4655、`/tf_static` 69、`/odometry/filtered` 1737、`/odom_raw` 2714、`/map` 30、`/ros_robot_controller/imu_raw` 1145、`/termite/detection` 46、**`/detections` 522（≈8.94Hz）**。已在 domain 43 做 `ros2 bag play --clock` 冒烟。录制前检查电池 12165mV；手柄走 RRC-M4 直控（B2），Jetson 无 `/dev/input/js*` 属正常。详见 `docs/静止bag基线.md`。
- [x] T10.3 时间对齐——✅ **2026-11-29 完成（指标改为 age P95）**：雷达用窗口结束帧时刻、视觉用 K230 `ticks_ms`+最小延迟估计、激光按 `scan_time` 修正到扫描结束；10Hz 公共栅格 `fusion_grid` 实测 **age P95：视觉 174–183ms、激光 152–157ms、雷达 1.34–1.35s**，全部达标。自由运行传感器下原定 10ms 严格对齐物理不可达（相位差 55–80ms），架构建议见 `docs/T10.3-时间对齐.md`。**2026-12-11 纯逻辑抽取**：`time_align_core.py` + 11 项测试，节点只留订阅/发布；`slop` 文档同步为 3.0s。
- [x] T10.12 ESP32-S3 Wi-Fi CSI 接入（2026-12-17）——新板确认 ESP32-S3（单 2.4GHz，8MB Flash/PSRAM）非 C5；`csi_send` 原固件已备份 `firmware/backup/esp32s3_csi_send_stock_20261217.bin`。编写并烧录二进制 CSI 固件（921600，A5 5A 头+CRC16，UDP 5000 触发；IO38 拉低修掉感应亮白灯；DHCP hostname `termite-esp32s3`），PC COM15 实测 8.01s/327 帧/**40.81Hz**、0 坏 CRC、0 序号缺口、384B CSI。Jetson 侧新增 `WifiCsi.msg`、`wifi_csi_core.py`（10 单测）、`wifi_csi_receiver.py`（`/wifi/csi` + `/wifi/csi/status`，串口打开后自动 50Hz UDP 触发）；容器内 PTY 注入 80 帧实测 80/80、40Hz、字段一致；`fusion_grid` 增加 `csi` age（上限 250ms，合成 40Hz 实测 P50/P95 13.4/32.1ms；`/fusion/state` 带 `wifi_csi` 摘要）；`mapping_session.sh` 录 11 话题；`scripts/99-esp32-csi.rules` 按 USB 序列号固定 `/dev/esp32_csi`（sudo 需密码尚未安装）；`health.sh` 增 `/wifi/csi` 显示。主容器重启后 healthy、health PASS（板子未接时 csi 0Hz 不挡三路）。**2026-12-17 晚真机接入完成**：板子移到 Jetson，udev 规则已安装（重启后枚举变为 esp32_csi→ttyUSB0、radar_cfg/data→ttyUSB1/2、RPLIDAR→ttyUSB3，软链保持）；发现固件 `setHostname()` 写在 `mode()` 之后导致自定义主机名未写入 STA netif，改为先 setHostname 再 mode 并加 mDNS，重刷后启动日志回读 `host=termite-esp32s3 ip=192.168.0.107`、`mdns=termite-esp32s3.local`（PC ping `.local` 解析到 `.107`）；手动 esptool 需 `--flash_mode dio`（误用 qio 会 TG0WDT 复位循环）。真机稳态 `/wifi/csi` 50.0Hz、bad_crc=0、skip=0、seq_drop=0、len=384、RSSI -44..-46；`fusion_grid` 实测 csi age P50 9.8/P95 10.5–13.3ms，scan/vision/radar/csi 四项全 pass；`health.sh` PASS（csi 49.81Hz、battery 12483mV）；`mapping_session.sh --duration 3 --no-save-map` 预检 wifi_csi_hz=50.38、bag 817 条含 WifiCsi 167 条（测试 bag 已清理）。**23:54 解决 LM90 终端表不显示**：对照旧 STM32/ESP8266 工程（`KnockGateway`），给 ESP32-S3 固件加入入网后 TCP 连网关 80 再关闭（及重连补叩）；启动日志 `gateway_knock=ok`，LM90 `/lan_clients.asp` 的 `ipmonitor_last` 已出现 `.107 / 80:b5:4e:e3:20:0c / termite-esp32s3 / LM90-2.4G-8EE3`。**12-18 新增**：`wifi_csi_receiver` 默认 mDNS 解析 `termite-esp32s3.local`，板子保持 DHCP 自动 IP、换 IP 后 <1s 自动更新 `trigger_ip`；新增 `csi_export`（60s bag 导出 3019 行≈50.3Hz）；30 分钟 CSI 静止浸泡 PASS（57 采样、49.6–51.2Hz、0 零窗/坏 CRC/丢序/掉设备，日志 `/tmp/csi_soak_20261218_003336/csi_soak.log`）。**12-18 01:5x 补**：板子硬复位后 DHCP `.100` + `gateway_knock=ok` + mDNS + CSI 50Hz 自愈 PASS；LM90 租约/信道变化（`.107→.100`、ch4→6）实机验证 mDNS 自动更新触发 IP；新增 `/wifi/csi/rssi|amp_mean|rate_hz|age_ms` 数值话题 + Foxglove 第 8 面板 `Plot!csi`（数值探针 rssi 153 条/3s、amp 152、rate 50.4、age 3ms；布局库已更新，重开 Foxglove 生效）；5 分钟长录包 `map_20261218_014853` 41MB / `/wifi/csi` 15049 条，2× 回放导出 15049 行 0 丢；`csi_analyze.py` 分析 300.04s/50.15Hz/0 缺口、RSSI -43.47±1.45 dBm、166/192 活跃子载波、最稳幅度 CV 5.4–6.3%、原始相位 std 169–199°（未校准）；图/summary 在 `out/csi_analysis_20261218/`，详见 `docs/CSI离线分析.md`。纯逻辑单测 225 项通过。详见 `docs/WiFi_CSI接入.md`。
- [x] T10.14 CSI 窗口特征向量与双模相关性基线（2026-12-18）——新增 `csi_radar_features`（从 bag 输出 235×192 幅度/相位 cos/sin 向量 + 标量 + 雷达字段 NPZ/CSV）与 `scripts/csi_feature_analyze.py`；5 分钟静止 bag：234 有效窗口，幅度 z-score PCA 前 5 主成分解释 98.07%（PC1 78.49%）；corr(confidence): PC1 +0.206 / RSSI -0.171，corr(depth): frame_amp_std +0.239 / RSSI -0.218，PC1 vs 时间 -0.426（慢漂移）；active_subcarriers=166 恒定、原始相位 resultant 0.205；输出 `out/csi_feature_analysis_20261218/`（NPZ 577KB + CSV + JSON + 2 图），详见 `docs/CSI双模特征分析.md`。
- [x] T10.15 CSI 异常恢复/长稳（2026-12-18）——LM90 重启受控测试：板子重连 `.100`、mDNS 自动解析、`ipmonitor` 重新上榜（gateway_knock 重发）PASS；但 Jetson wlan0 DHCP `.106→.103` 后容器内 FastDDS 仍绑旧 IP，所有话题 0Hz，`docker restart termite_ros2` 后恢复（CSI 50.2Hz、health PASS，Foxglove 桥也重启）；后续可改 DDS loopback 或自动检测 IP 变化重启。**2 小时 CSI 浸泡（03:00:42–05:00:31）**：227 采样，速率 min 10.2 / P50 50.2 / P95 50.8 / max 51.0Hz，0 零速率窗口/0 设备缺失/0 unhealthy；累计 bad_crc=1、skip=3367B、seq_drop=35/约37万帧（瞬态串口噪声/短时丢帧：03:08、03:31–03:32、03:41、04:18、04:27、04:32），容器内存 441.9→506.5 MiB；按判据 PASS，结束 health PASS（`/wifi/csi 49.46Hz`，电池 12230mV 偏低）；日志/汇总在 `out/csi_soak_2h_20261218/`。
- [x] T10.16 DDS 自动恢复（LM90 重启 / wlan0 IP 变化，2026-12-21）——根因：Jetson wlan0 DHCP IP 变化后容器内 DDS 仍绑旧 IP 掉 0Hz。**根因修复**：主栈 CycloneDDS 固定绑 `docker0`（`docker/cyclonedds_docker0.xml` + `compose.yaml` `CYCLONEDDS_URI`；`docker compose up -d` 重建后 `health.sh` PASS，/wifi/csi 50.30Hz、scan 6.66、odom_raw 47.14、detection 8.83、radar 0.83、map 90×78；Foxglove 桥 FastDDS 能看到全部话题、8765 监听）。**兜底**：`scripts/watchdog.sh` 检测 wlan0 IP 变化（`/var/lib/termite-watchdog.wlan0_ip`，开机 5 分钟宽限）自动重启 `termite_ros2` + 重启 Foxglove 桥（若在跑）；假 IP 测试 `10.0.0.1/24→192.168.0.103/24` 实测触发，35s 后 health PASS（csi 49.82Hz、radar 0.83Hz）。文档 `docs/系统固化与运维.md` 第八节、`docs/操作卡片.md`。另：重建容器后毫米波检测从 0Hz 恢复 0.83Hz（此前开机未恢复）。
- [x] T10.17 CSI 2h 浸泡瞬态根因与诊断增强（2026-12-21）——复盘：触发增量全程 46.9–56.5/s（触发线程未停）；低速率窗口（03:08 16.8Hz、03:31 10.2Hz/age 0.349s、03:41 37.6Hz）为 LM90/WiFi 空口回包短时卡顿；`seq_drop`（3+27+3+2=35）时 `skip/bad_crc` 不变 → 板端队列满（`xQueueSend` 失败）；`skip+1332+bad_crc+1`（04:32，seq 无缺口）为串口/USB 突发损坏。**固件**：队列 8→48（降级 24/8）+ type=2 统计帧（5s：callbacks/dropped/udp_packets/q_high_water/q_capacity/max_tx_us，738,992B SHA256 `85E73BC1…79AA4`，Jetson esptool 3.3.2 `--flash_mode dio` 刷写）。**接收端**：`wifi_csi_core` 支持统计帧 + `counter_deltas`；`/wifi/csi/status` 与日志追加 `d_seq/d_skip/d_crc/d_trig/tgap/bdrop/bdrop_d/bcb/bqhw/btx_us`、`board_*`、`[wifi_csi_anomaly]`。刷后实测 `/wifi/csi` 50.2Hz、`bdrop=0`、`bqhw 1–8/48`、`btx_us≈3.9–5.2ms`、health PASS；**新固件 2 小时浸泡（12-21 01:33:13–03:33:01）全清 PASS**：227 采样、速率 P50 50.2Hz（min 27.2）、0 零窗/0 坏 CRC/0 skip/0 seq_drop/0 板端丢弃，队列高水位 11/48、`btx_us` max 5192、`tgap` max 50ms，1,785 条 5s 状态日志 0 条 anomaly；日志/汇总 `out/csi_soak_2h_20261221/`。单测 238 项通过。详见 `docs/WiFi_CSI接入.md`、`firmware/esp32s3-csi/README.md`。
- [x] T10.18 LM90 真重启全链路复测（2026-12-21 03:42，新固件 + DDS docker0）——管理页 `/apply.cgi action_mode= Reboot ` 触发：03:42:38 网关/板子 ping 失败，03:42:44 CSI 0Hz（`d_skip=135`），03:43:05 wlan0 IP 暂时消失，03:43:38 板子先恢复（CSI 0.2→1.6Hz），03:44:11 Jetson wlan0 回到同一 `.103/24` 网关恢复，03:44:18 CSI 恢复 50.2Hz；断网 ~93s、CSI 50Hz ~100s 恢复，全程自动。`termite_ros2` StartedAt 未变/restarts=0/healthy，Foxglove 桥全程 up 未重启（IP 未变未触发 watchdog；IP 变化分支已由假 IP 测试覆盖）；mDNS 自动 `->192.168.0.100`、信道 4→9、`ipmonitor_last` 重新出现 `termite-esp32s3`；`[wifi_csi_anomaly]` 记录 `d_skip=135/88`（bad_crc/seq_drop/bdrop 全 0）；结束 `health.sh` PASS（scan 6.66/odom_raw 45.64/imu 19.99/detections 9.16/radar 0.83/csi 48.97Hz/map 91×78，电池 12274mV 偏低）。详见 `docs/系统固化与运维.md` 第八节。
- [x] T10.19 CSI 场景实验录制/分析/对比工具链（2026-12-21）——新增 `scripts/csi_scene_record.sh`（Jetson 只录 `/wifi/csi` `/wifi/csi/status` `/termite/detection`，带预检/优雅停包）、`scripts/csi_scene_pipeline.py`（PC 一键：SSH 录包/处理已有 bag → 容器 csi_export/align/features → 拉回 `out/csi_scenes/<label>/` → PC csi_analyze/csi_feature_analyze → 自动对比）、`scripts/csi_scene_compare.py`（多场景对比表 MD/CSV/JSON + 3 张图：bars/PCA/逐窗口 boxplots，支持缺失文件与 `--no-plots`）；`scripts/csi_scene_compare.py` 单测 3 项（总计 241 项）；用 12-18 基线 bag 实跑管线生成 `out/csi_scenes/empty/`（300s/15049 帧/50.15Hz/PC1 78.49%/234 窗口）与 `out/csi_scene_compare/`；文档 `docs/CSI场景对比实验.md`。剩余：真实遮挡/移动场景录制。
- [ ] T10.13 毫米波 + Wi-Fi CSI 双模特征融合（PPT MB-CFNet 路线）——🟡 已做离线对齐骨架（2026-12-18）：新增 `csi_radar_align`（rosbag2_py 直接读 bag，无需播放/domain）+ `csi_radar_align_core` 单测；5 分钟真机 bag（`map_20261218_014853`）对齐 235 个毫米波消息（2.56s 窗），234 个窗口有 CSI（首窗前 0.485s 无 CSI），每窗 CSI 帧数 127.33±10.72、最后帧距雷达 stamp 10.48±5.86ms（max 30.54ms），窗口 CSI RSSI -43.47±1.03 dBm / amp 32.83±0.23 / 雷达 confidence 0.881±0.100 / depth 29.25±3.08mm；CSV/summary/图在 `out/csi_radar_align_20261218/`，详见 `docs/CSI雷达离线对齐.md`。**剩余**：遮挡/移动场景对比筛选 CSI 特征、特征级融合实验；2.4GHz 单频与 PPT C5 双频差异需注明。**12-18 特征基线**：新增 `csi_radar_features`（235×192 幅度/相位向量 NPZ/CSV）+ `csi_feature_analyze.py`，幅度 z-score PCA 前 5 成分解释 98.07%，静止基线相关性弱（confidence vs PC1 +0.206，depth vs frame_amp_std +0.239，PC1 vs 时间 -0.426 慢漂移；active 166 恒定、相位 resultant 0.205），输出 `out/csi_feature_analysis_20261218/`，详见 `docs/CSI双模特征分析.md`。

## Phase 11：CAN 融合与去树莓派
- [ ] T11.1 Jetson CAN up：USB-CAN（CANable/SLCAN，SocketCAN）——🟡 2026-12-11 硬件已锁定：RRC-M4 V1.2 **板载 VP230 + 120R（实物与原理图一致）**，F407 侧无需另购收发器；Jetson 侧 USB-CAN 需用户自购，优先 **SLCAN 兼容 + 120R 跳线**（L4T 4.9 内核对 `slcan` 最稳），型号待定
- [ ] T11.2 《CAN 协议.md》：ID 表、心跳、错误码；3 节点 24h 0 错帧——🟢 **协议 v1.0 已冻结（2026-12-11）**：`docs/CAN协议.md`（经典 CAN 2.0、500 kbps、11 位 ID、心跳/命令/传感器/事件/错误码）；Python `can_protocol.py`（27 项）+ `can_node.py`（27 项）+ `scripts/can_virtual_smoke.py` + `scripts/can_virtual_bus.py`（3 节点 600s 压缩模拟，1172 心跳/125 命令/0 bad）+ `can/termite.dbc`（9 条报文，cantools 逐字节校验）+ C host 副本 `firmware/tests/host/can_codec/`（编解码 10 组 + 节点 8 组 + 20 万帧解码 fuzz；`0004` 补丁同步到固件树）+ `docs/CAN接线与上电checklist.md`；全量 pytest 137 项。**2026-12-12 24h 压缩模拟 PASS**：协议时间 86,400s/实际 13.38s，172,772 心跳、17,285 命令、17,284 OK+1 REJECTED、0 bad；**剩余**：真 3 节点 24h 台架（需 USB-CAN）
- [x] T11.3 F407 板 CAN 节点固件（bxCAN，板载 VP230，PD0/PD1 = AF9），承担 CAN 网络辅助通道（毫米波/声学等；ArmPi Ultra 臂本身不走此线）；`0x3` 传感器节点固件另做，首版用模拟节点
  - ✅ **2026-12-12 集成完成（未烧板）**：`Core/Src/can.c`（MX_CAN1_Init/HAL_CAN_MspInit/双 bank 滤波器）、`Hiwonder/Peripherals/can_node.c`（纯逻辑状态机）、`Hiwonder/Portings/can_porting.c`（FreeRTOS 任务/16 帧 RX 队列/1 Hz 心跳/ACK/Bus-Off 事件）；CAN1_RX0/SCE 优先级 6，任务栈 1KB 静态；Keil 重编译 **0 error / 0 warning**，hex/axf 已生成。**剩余**：USB-CAN 真实总线联调、板上跑通 PING/心跳、Bus-Off 拔线测试。
- [x] T11.4 ✅ 定案（2026-12-11 修正）：**底盘仍走 UART**；板载 CAN 只做辅助通道。V1.2 原理图第 2 页：U2 VP230（PD1→D、PD0→R、RS 接地、VREF 悬空）、R23 120R 跨接 CANH/CANL、CAN 引到 26 pin 扩展口 H1 的 **pin23=CANL / pin24=CANH**。当前固件 PD0/PD1 为 analog、未占用，加 CAN 无引脚冲突。**实物已确认与原理图一致**。
- [ ] T11.5 臂端 Pi5 保留（ArmPi Ultra 自带主控，不摘除）；臂端官方栈随车 24h 稳定性达标
- [x] T11.6 ❌ 关闭（2026-12-11）：板载 VP230 只支持经典 CAN 2.0（≤1 Mbps），**CAN FD 不可用**

### Checkpoint D（最终架构）
- [ ] 无 Pi5 状态下全功能稳定

## Phase 12：收官
- [x] T12.1 全链自启 + watchdog + 断电恢复测试
  - ✅ **自启 + 看门狗（2026-11-25）**：统一启动包 `ros2_ws/src/termite_bringup`（`robot.launch.py` / `mapping.launch.py`，全部节点 `respawn=True`）；容器 entrypoint 自动起栈；宿主 `termite-watchdog.timer` 每 2 分钟查容器与 `/odom_raw`，`/dev/rrc` 未接时跳过。实测：容器重建后 entrypoint 自动起栈、雷达崩溃 2s 自动重启、看门狗正确跳过未接硬件。
  - ✅ **看门狗话题名修正（2026-11-26）**：原脚本查 `/odom`（该话题不存在，实际是 `/odom_raw`），硬件接上后每 6 分钟误重启容器一次；已改为 `/odom_raw` 并实测不再误触发。`health.sh` 同步修正。
  - ✅ **断电/重启恢复验收（2026-11-26）**：`sudo reboot` 后 20s SSH 恢复、约 60s 全栈就绪，`health.sh` 全绿：`/scan` 7.09Hz、`/odom_raw` 47Hz、IMU 19.5Hz、`/map` 85×67、`map→base_link` TF 通、容器 healthy；看门狗定时器 02:02 运行无日志（未误重启）；入口时间守卫打印「系统时间正常 2026-11-25 18:00:03 UTC」后才起栈。
- [ ] T12.2 30 分钟无人值守演示：巡检 → 白蚁探测 → 机械臂作业，成功率 ≥ 90%
- [ ] T12.3 代码/文档提交 GitHub 公开仓库；博客同步 chaihonglei.com；接线表与故障对策归档
  - 🟡 2026-12-10：README 状态表与文档导航已更新；接线表、上电顺序、故障对策归档到 `docs/接线与上电checklist.md`；新增纯逻辑回归测试（26 项，`ros2_ws/src/termite_bringup/test`）+ GitHub Actions（`.github/workflows/python-tests.yml`）；B1/B2 固件用 cppcheck 2.22 做静态分析并修复 5 处（`docs/固件静态分析.md`）。剩余：博客同步。
- [ ] T12.4 下位机固件补丁A：上位机失联 500ms 停电机（2026-11-26 已烧录，待现场验收）
  - 源码：`firmware/rrc-m4-src/`（厂商第16节工程，已打补丁；不入库），补丁：`firmware/patches/0001-host-link-watchdog.patch`、`0002-enable-imu-report.patch`
  - 文档：`docs/固件补丁A-上位机失联看门狗.md`
  - 依据：原厂 ROS 固件无通信超时保护；手柄直控+超时停车的代码在 ROS 版被整段注释
  - ✅ 编译 + 烧录：Keil 0 Error，pyocd 烧写 117760 字节，回读 116904 字节 0 差异；原固件已备份 `firmware/backup/rrc_m4_stock_20261126.bin`
  - ✅ 烧录后验证：IMU 19.7Hz、电池 12.36V、全栈健康
  - ⏳ **待现场**（需轮子转动）：架起车 → 持续发速度 10s 不抖 → 停发指令 0.6s 内停转 → 重发可恢复

- [x] T10.11 整机断电冷启动复核（2026-12-17 02:35）——**PASS**：`termite_ros2` 自启 healthy/0 重启；`rrc_guard` 随 entrypoint 自动拉起（PID 95，18:35 UTC），18:35:50 日志 `[rrc_guard] data OK: imu=1 battery=0`、未触发重拉；串口顺序再次变化（`/dev/rrc -> ttyACM0`、`/dev/k230 -> ttyACM1`、RPLIDAR by-id -> ttyUSB0、雷达 ttyUSB2/3）udev 软链正确；`health.sh` PASS（scan6.50/odom_filt30.31/odom_raw46.96/IMU19.82/detections8.99/radar0.83Hz、map89×72@0.05、TF0、battery12212mV 偏低提示）；Foxglove 桥 `--detach` 重启后 02:37:29 恢复实时刷新（布局保留）。
