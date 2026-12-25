#ifndef TEST_STUB_GLOBAL_H
#define TEST_STUB_GLOBAL_H

/* 主机测试用的最小 global.h 桩：只提供 gamepad_ctrl.cpp 用到的类型和全局变量。 */
#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct ChassisTypeDef {
    void (*set_velocity)(void *self, float vx, float vy, float angular_rate);
    void (*set_velocity_radius)(void *self, float linear, float r, bool insitu);
    void (*stop)(void *self);
} ChassisTypeDef;

extern ChassisTypeDef *chassis;

#ifdef __cplusplus
}
#endif

#endif /* TEST_STUB_GLOBAL_H */
