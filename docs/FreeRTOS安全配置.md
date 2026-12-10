# FreeRTOS 安全配置（2026-12-11）

## 审查发现

| 项 | 原值 | 判断 |
| --- | --- | --- |
| `configCHECK_FOR_STACK_OVERFLOW` | 未定义（=0） | 栈溢出不会被发现，可能已踩坏内存还继续跑 |
| `configUSE_MALLOC_FAILED_HOOK` | 未定义（=0） | FreeRTOS heap 耗尽时直接返回 NULL，调用方可能继续用空指针 |
| `configTOTAL_HEAP_SIZE` | 20,480 B | 8 个任务的动态栈合计 14,704 B，加 TCB/队列后余量偏紧 |
| `configTIMER_TASK_STACK_DEPTH` | 6,144 words（24,576 B） | 明显偏大，是 RAM 第二大占用 |
| `configUSE_IDLE_HOOK` / `configUSE_TICK_HOOK` | 1 | 已有实现，正常 |
| `configASSERT` | 关中断死循环 | 保留（调试用，量产前可再评估） |

## 本次改动

`Core/Inc/FreeRTOSConfig.h`：

```c
#define configCHECK_FOR_STACK_OVERFLOW           2
#define configUSE_MALLOC_FAILED_HOOK             1
```

`Core/Src/freertos.c` 增加两个钩子：

```c
void vApplicationStackOverflowHook(TaskHandle_t xTask, char *pcTaskName)
{
    (void)xTask; (void)pcTaskName;
    NVIC_SystemReset();
}

void vApplicationMallocFailedHook(void)
{
    NVIC_SystemReset();
}
```

### 为什么选择复位

- 栈溢出/堆耗尽都是**不可恢复**的固件故障；继续跑可能写坏更多内存；
- 复位后 `motors_init()` 会把 PWM 重新置零，比让异常任务继续控制电机安全；
- 没有引入 IWDG（独立看门狗），避免没有硬件验证时增加复位风险。

## 代价与后续

- Code 从 117,824 B 增至 **117,984 B**（+160 B），RAM 不变；
- 如果上电/运行中出现反复复位，优先检查任务栈或 heap：说明某个任务实际用量超过分配值；
- 建议后续用 `uxTaskGetStackHighWaterMark()` 打印各任务栈余量，再决定是否调整栈大小/堆大小；
- 本次只编译验证，**未上车/长时间运行验证**。

## 相关文档

- `docs/固件内存与栈分析.md`（heap/栈占用明细）
- `docs/固件补丁A-上位机失联看门狗.md`
