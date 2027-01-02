# firmware —— RRC-M4 下位机固件

板上控制器是 STM32F407VET6（幻尔 RosRobotControllerM4），跑 FreeRTOS + USB Host。

## 目录

| 路径 | 是否入库 | 说明 |
| --- | --- | --- |
| `rrc-m4-src/` | ❌ 不入库（约 128MB，见 `.gitignore`） | 厂商《第16节 与上位机通信》工程源码，已打补丁A |
| `patches/` | ✅ 入库 | 相对厂商原版的 unified diff，可在 `rrc-m4-src/` 根目录 `git apply` |
| `backup/*.bin` | ✅ 入库（512KB ×2） | 整片固件备份，救砖/回滚用；其余 `*.bin` 仍被忽略 |

## 源码来源

`G:\学习\百度网盘\STM32机器人控制器\3.RosRobot Controller程序分析\第16节 RRC 与上位机通信接收处理源码分析\第16节 RRC 与上位机通信例程\RosRobotControllerM4-armclang.rar`

解压后即为 `rrc-m4-src/`。

## 补丁列表

| 补丁 | 内容 | 文档 |
| --- | --- | --- |
| `0001-host-link-watchdog.patch` | 上位机 500ms 无合法帧 → 停电机 | `docs/固件补丁A-上位机失联看门狗.md` |
| `0002-enable-imu-report.patch` | 第16节工程默认注释了 IMU 上报，开启它（上位机 EKF 依赖） | 同上 |
| `0003-xinput-and-gamepad-chassis.patch` | B1 + B2（自研模块为 C++ `.cpp/.hpp`）：新增 XInput 主机类（飞智直连，按 ST HID 标准 SOF 节拍重提 + 唤醒、打开 SOF 中断、修复 USBH_Process 双线程竞态）与纯函数报文解析 `xinput_parse.hpp`、UART TX 失败恢复；新增 `gamepad_ctrl`（手柄直控底盘 + ROS 仲裁 + 300ms 失联 + USB 拔线立即停车）与 `host_watchdog` 失联看门狗；协议入口边界检查与电机限幅；FreeRTOS 栈溢出/堆耗尽钩子 | `docs/固件补丁B1-XInput手柄.md`、`docs/固件补丁B2-手柄直控底盘.md`、`docs/固件协议入口加固.md`、`docs/RRC-M4串口协议.md`、`docs/FreeRTOS安全配置.md` |
| `0004-can-firmware.patch` | CAN v1.0 固件节点：PD0/PD1 AF9、bxCAN 500 kbps/双 bank 滤波器、FreeRTOS RX 队列、1 Hz 心跳、命令/应答、参数、Bus-Off 恢复与事件；新增 `can_protocol`/`can_bxcan`/`can_node`/`can_porting` | `docs/CAN协议.md`、`docs/CAN接线与上电checklist.md` |
| `0005-ackermann-right-turn-direction.patch` | 修复厂商 `ackermann_chassis.c` 右转（`r<0`）时驱动轮整体反号：右转前进/倒退两驱动轮方向与直行一致，左轮按外轮加速；仅改 `ackermann_chassis_move()` 的 `set_motors` 参数，不改转向舵机符号 | `docs/固件补丁B2-手柄直控底盘.md` |
| `0006-gamepad-override-blocks-servos.patch` | B2 手柄接管期间同时丢弃 ROS 的 BUS_SERVO / PWM_SERVO 帧，避免自动导航或 ROS 手动源与手柄抢转向舵机/执行器 | `docs/固件补丁B2-手柄直控底盘.md` |

> `0003` 是 B1 与 B2 的合并补丁（两个功能都改到 `app.c` / `.uvprojx`，拆开意义不大）；
> 2026-12-25 起自研模块改为 C++（厂商 Keil 工程保持 Keil/C，自研模块用 armclang 编译 C++）。
> `0001`–`0003` 已在干净的厂商源码上验证：17 个文件与本机工作树逐字节一致。
> `0004` 是 CAN 集成补丁，在打完 `0001`–`0003` 的源码上应用；
> `0005` 是右转方向修复补丁，在打完 `0001`–`0004` 的源码上应用；
> 已用补丁基线做 `git apply --check`，应用后 2302 个文件与当前工作树逐字节一致。
> B1/B2 文件已用 cppcheck 2.22 做过静态分析，见 `docs/固件静态分析.md`。

## 应用补丁

```powershell
# 推荐：脚本会强制 core.autocrlf=false
.\firmware\apply_patches.ps1
```

手动应用时必须带 `-c core.autocrlf=false`：

```bash
cd firmware/rrc-m4-src
git -c core.autocrlf=false apply ../patches/0001-host-link-watchdog.patch
git -c core.autocrlf=false apply ../patches/0002-enable-imu-report.patch
git -c core.autocrlf=false apply ../patches/0003-xinput-and-gamepad-chassis.patch
git -c core.autocrlf=false apply ../patches/0004-can-firmware.patch
git -c core.autocrlf=false apply ../patches/0005-ackermann-right-turn-direction.patch
git -c core.autocrlf=false apply ../patches/0006-gamepad-override-blocks-servos.patch
```

> 厂商源码是 CRLF，补丁里也保留 CRLF。Windows 上 `core.autocrlf=true` 时
> 直接 `git apply` 会给新增文件每行再补一个 CR（`\r\r\n`），虽然还能编译，
> 但已经不是原样。脚本里已固定 `core.autocrlf=false`。

## 构建与发布

推荐用脚本（全量重编 + 产物 + manifest）：

```powershell
.\scripts\build_firmware.ps1              # 全量重编
.\scripts\build_firmware.ps1 -Incremental # 增量
```

输出到 `firmware/build/<时间>_<git短哈希>/`：

- `RosRobotControllerM4.hex` / `.axf` / `.map`
- `manifest.json`：commit、patch SHA256、Code/RO/RW/ZI、文件 SHA256

烧录（校验 manifest/SHA256 + 检测 ST-Link）：

```powershell
.\scripts\flash_firmware.ps1 -DryRun   # 只校验
.\scripts\flash_firmware.ps1           # 烧录
```

烧完拔 ST-Link，再插手柄（有线数据线或接收器均可）。自研模块（`gamepad_ctrl` /
`host_watchdog` / `usbh_xinput` / `xinput_parse`）为 C++（`.cpp/.hpp`，`.cpp` 在 Keil 工程中
`FileType=8` 由 armclang 按 C++ 编译，C 调用方通过 `extern "C"` 不变）；厂商 Keil 工程保持
Keil 工程，不迁移 CubeIDE。

## 主机逻辑测试

独立 CMake 工程 `firmware/tests/host`（27 个 ctest 用例，configure 时从 `0003` 补丁提取自研源码；厂商 `ackermann_chassis.c` 用 fixtures）：

```bash
cmake -S firmware/tests/host -B build/host
cmake --build build/host -j
ctest --test-dir build/host --output-on-failure
```

静态分析加 `-DFIRMWARE_HOST_ANALYZE=ON`，ASan/UBSan 加 `-DFIRMWARE_HOST_SANITIZE=ON`。
兼容入口与单套件用法见 `firmware/tests/host/README.md`。

## 可复现构建验证

在干净厂商源码上应用补丁、重建并与当前 hex 对比：

```powershell
.\scripts\verify_reproducible_build.ps1 -VendorSource <厂商源码目录>
```

结果应与 `firmware/build/<最新>_<commit>/RosRobotControllerM4.hex` 的 SHA256 一致。

## 备份（已入库）

| 文件 | 内容 | SHA-256 |
| --- | --- | --- |
| `backup/rrc_m4_stock_20261126.bin` | 补丁A 之前的厂商原始固件（512KB 整片） | `36EE27B7553C90CD2A331EE8AE7DD74A90C42D4AFCAE06AE6181C58FC4C9B35C` |
| `backup/rrc_m4_patchA_imu_20261126.bin` | 救砖后确认可用的基线：补丁A + IMU 上报（B1/B2 之前，512KB 整片） | `0063C61FC3C79B77323F1237459267D8BA751B0EFD080703B7B7F9F7B0FA77E7` |

回滚到厂商原版：

```powershell
pyocd flash -t stm32f407vetx firmware/backup/rrc_m4_stock_20261126.bin
```

回滚到「补丁A + IMU」基线（B1/B2 之前）：

```powershell
pyocd flash -t stm32f407vetx firmware/backup/rrc_m4_patchA_imu_20261126.bin
```

> 校验：`Get-FileHash firmware/backup/*.bin -Algorithm SHA256`。
> `.gitignore` 里 `*.bin` 仍然全局忽略，只对 `firmware/backup/*.bin` 开了例外。

## 重建源码目录

```powershell
# 1) 解压厂商 rar（Windows 自带 tar 可读 rar）
mkdir C:\Windows\Temp\opencode\rrc16
tar -xf "<厂商 rar 路径>" -C C:\Windows\Temp\opencode\rrc16

# 2) 拷到本目录，再打补丁
robocopy C:\Windows\Temp\opencode\rrc16\RosRobotControllerM4-armclang firmware\rrc-m4-src /E

# 3) 依次应用全部补丁（0001–0005）
.\firmware\apply_patches.ps1
```
