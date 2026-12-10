#ifndef TEST_STUB_CMSIS_OS2_H
#define TEST_STUB_CMSIS_OS2_H

/* 主机测试用：由 test_gamepad_ctrl.c 提供假时钟。 */
#include <stdint.h>

uint32_t osKernelGetTickCount(void);

#endif /* TEST_STUB_CMSIS_OS2_H */
