# can_protocol v1.0（host 跟踪副本）

对应 [docs/CAN协议.md](../../../docs/CAN协议.md) v1.0：

- 经典 CAN 2.0A，11 位 ID，500 kbps；
- 心跳、命令、应答、毫米波、环境量、事件、时间同步；
- 小端字节序，`CanFrame` 固定 8 字节；
- 无 HAL / RTOS / 动态分配，只用 `stdint.h` + `string.h`。

## 两处副本

本目录是 **host 测试的跟踪副本**，CI 直接编译这里（不依赖厂商固件树）：

- `can_protocol.c/.h`
- `can_bxcan.c/.h`
- `can_node.c/.h`

`0004-can-firmware.patch` 会把同样 6 个文件加到固件树：

- `firmware/rrc-m4-src/Hiwonder/Peripherals/`

HAL/FreeRTOS 胶水 `can_porting.c/.h` 只在固件树，由 `0004` 补丁加入。

本地两处都存在时，`run_host_test.py` 会逐字节比较；不一致直接报错。
修改协议实现时，先改本目录，再同步到 `Hiwonder/Peripherals/`。

## 主机测试

C 编解码（未改 C++）；CMake 工程入口：

```bash
cmake -S firmware/tests/host -B build/host
cmake --build build/host -j
ctest --test-dir build/host -R can --output-on-failure
```

兼容入口（Python runner，单套件 / 与固件树比对）：

```bash
python firmware/tests/host/run_host_test.py --suite can
python firmware/tests/host/run_host_test.py --suite bxcan
```

已知字节向量与 `ros2_ws/src/termite_bringup/test/test_can_protocol.py` 一致：

- 心跳 `0x10F`：`32 01 00 00 34 12 05 06`
- PING 命令 `0x232`：`01 01 00 00 00 00 00 00`
- 应答 `0x241`：`02 01 00 04 01 02 03 04`
- 毫米波 `0x311`：`43 12 d2 04 c8 ff f4 57`
- 环境量 `0x421`：`53 12 2e fb d7 11 59 01`
- 事件 `0x151`：`62 05 34 12 78 56 34 12`
- 时间同步 `0x57F`：`71 01 78 56 34 12 e7 03`
