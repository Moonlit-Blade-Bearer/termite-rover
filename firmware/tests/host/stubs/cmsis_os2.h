#ifndef TEST_STUB_CMSIS_OS2_H
#define TEST_STUB_CMSIS_OS2_H

/* 主机测试用：由 test_gamepad_ctrl.cpp 提供假时钟。 */
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

uint32_t osKernelGetTickCount(void);

#ifdef __cplusplus
}
#endif

#endif /* TEST_STUB_CMSIS_OS2_H */
