# ROS2 节点静态审查（2026-12-11）

> 没有 Jetson/ROS 运行环境，本轮只做**静态审查 + 纯逻辑测试**；
> 运行时验证（话题频率、线程/队列行为、延迟）等 Jetson 回来后补。

## 范围

- `termite_bringup/vision_receiver.py`（K230 串口 → `/detections`）
- `termite_bringup/termite_detector.py`（雷达 → 窗口 → CNN → `/termite/detection`）

## 发现并修复

| 文件 | 问题 | 修法 |
| --- | --- | --- |
| `vision_receiver.py` | `offsets` deque 在 reader 线程 append、timer 线程 `min/max` 迭代；并发修改可能抛 `deque mutated during iteration` | `_handle` 的 append+min、`_report` 的 max/min 都放进 `self.lock` |
| `vision_receiver.py` | K230 若上报 `w=0`/`h=0`，归一化坐标会 `ZeroDivisionError`，整帧被丢弃 | `w/h <= 0` 时回退到 640×360 |
| `vision_receiver.py` | `d` 为 `null` 或非列表时 `for item in dets` 抛异常 | `dets = data.get('d') or []`，非 list 直接当空 |
| `termite_detector.py` | `stride=0` 时 `frames % stride` 除零 | `max(1, int(...))` |
| `termite_detector.py` | 雷达 cfg 文件用 `open()` 未关闭；配置异常时串口也可能不关 | `with open(...)`；串口配置包在 `try/finally` 里关闭 |
| `termite_detector.py` | `debug_json` 在锁外读 `windows_done` | 在锁内快照后再用 |
| `time_align_monitor.py` / `mapping.launch.py` | `slop=0.2s`，但雷达时间戳是窗口结束时刻（约 1.3s 前），三路永远配不上，`matched` 恒为 0 | 默认 `slop=3.0s`；10s 窗口无配对时打印告警 |

## 其他节点（静态审查）

| 文件 | 结论 |
| --- | --- |
| `fusion_grid.py` | age 计算、10Hz 栅格、P95 统计逻辑正确；用 `time.time()` 与 header 时间戳比较，`use_sim_time=false` 下没问题，回放 bag 时要改 |
| `static_tf.py` | TF 树正确；但 `base_link→laser` / `base_link→imu_link` 全是 0 偏移，**雷达/IMU 实际安装位置未测**，会影响建图精度。周期重发 `/tf_static` 可能触发 `TF_REPEATED_DATA` 警告，需运行时观察 |
| `linux_joy.py` | 8 字节 `js_event` 解析、轴/按键边界检查正确；已补 EOF/拔出处理（非阻塞 read 返回 0 时关闭并等待重开） |

> `static_tf` 的零偏移是当前最大的“隐性误差源”：建图前应量一下雷达到 base_link 的
> x/y/z 和 IMU 的安装位置，填进 `STATIC_TRANSFORMS`。

## 未覆盖 / 需要运行时验证

- 串口热插拔、线程退出、`destroy_node` 时串口是否及时释放；
- `termite_detector` 的 `win_queue` 满时丢窗口是否符合预期（当前静默丢弃）；
- 推理耗时与 1.28 s 窗口节拍是否匹配；
- 实际任务栈/堆水位（静态分析见 `docs/固件内存与栈分析.md`）；
- 视觉/雷达时间戳在真实负载下的 age。

## 纯逻辑补充（2026-12-12）

`vision_receiver.py` 里的 CRC、`$D` 行解析、检测框归一化、ticks offset 已抽到
`termite_bringup/vision_core.py`，节点只留串口线程和 ROS 发布：

- `test_vision_core.py`：14 项测试（CRC 已知向量、含逗号 JSON、坏 CRC/JSON、w/h 回退、
  非 list `d`、短检测项、offset 最小值/窗口/jitter、stale 判定）；
- `vision_core` 覆盖率 100%；节点行为保持一致，额外把非 list 检测项改成跳过而不是抛异常。

## 验证

- `python -m compileall`：通过；
- `pytest`：137 项全过（`rrc_protocol`、`joy_input_core`、`fusion_core`、`vision_core` 等）；
- 未启动 ROS 节点。

## 建议的运行时检查（Jetson 回来后）

```bash
ros2 topic hz /detections
ros2 topic hz /termite/detection
ros2 topic echo /termite/detection --once
# 观察 vision_receiver 的 frames/bad_crc/bad_json、termite_detector 的 fps/windows
docker logs -f termite_ros2
```

重点看：

1. `bad_crc`/`bad_json` 是否长期为 0；
2. `offset_jitter` 是否稳定（K230 ticks 回绕时会有一次跳变）；
3. 推理是否跟得上窗口节拍，`win_queue` 是否长期满；
4. `/time_align/status` 的 `matched` 是否大于 0（为 0 说明 slop/时间戳仍有问题）；
5. `docker logs` 是否出现 `TF_REPEATED_DATA`；建图前先实测 `static_tf` 的雷达/IMU 安装偏移。
