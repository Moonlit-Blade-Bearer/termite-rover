/*
 * gamepad_ctrl.c 的主机测试（不接板子、不接 ROS）。
 *
 * 用假时钟 + 假底盘记录 gamepad_ctrl 的调用，覆盖：
 *   - 8 个方向的速度/半径映射
 *   - 死区
 *   - 死手键
 *   - 松手 1 秒交还 ROS
 *   - 流式 HID 手柄 300ms 失联停车
 *   - USB 断开回调立即停车
 *   - 速度按键与 50–450 限幅
 *
 * 每个用例在独立进程里跑，避免静态状态互相污染。
 */
#include <math.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>

#include "global.h"
#include "gamepad_ctrl.h"
#include "cmsis_os2.h"

#define LB        0x4000U
#define TRIANGLE  0x1000U
#define CROSS     0x0100U

#define SPEED_DEFAULT 300.0f

static uint32_t now_ms = 1000U;
static int last_call;            /* 0 = 无, 1 = set_velocity, 2 = stop */
static float last_vx;
static float last_vy;
static float last_az;
static int stop_count;
static int failures;

uint32_t osKernelGetTickCount(void)
{
    return now_ms;
}

static void fake_set_velocity(void *self, float vx, float vy, float az)
{
    (void)self;
    last_call = 1;
    last_vx = vx;
    last_vy = vy;
    last_az = az;
}

static void fake_stop(void *self)
{
    (void)self;
    last_call = 2;
    last_vx = 0.0f;
    last_vy = 0.0f;
    last_az = 0.0f;
    stop_count++;
}

static ChassisTypeDef fake_chassis = {
    fake_set_velocity,
    NULL,
    fake_stop,
};

ChassisTypeDef *chassis = &fake_chassis;

#define CHECK(cond) do {                                                     \
    if(!(cond)) {                                                            \
        printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond);               \
        failures++;                                                          \
    }                                                                        \
} while(0)

#define CHECK_NEAR(actual, expected, eps) do {                               \
    double _a = (double)(actual);                                            \
    double _e = (double)(expected);                                          \
    if(fabs(_a - _e) > (eps)) {                                              \
        printf("FAIL %s:%d: %s = %.3f, expected %.3f\n",                     \
               __FILE__, __LINE__, #actual, _a, _e);                         \
        failures++;                                                          \
    }                                                                        \
} while(0)

static void feed(int8_t lx, int8_t ly, uint16_t buttons)
{
    gamepad_ctrl_feed(lx, ly, 0, 0, buttons);
}

static void step(uint32_t ms)
{
    now_ms += ms;
    gamepad_ctrl_task();
}

/* ---------------- 用例 ---------------- */

static int case_no_frames(void)
{
    gamepad_ctrl_task();
    CHECK(gamepad_ctrl_is_override() == 0U);
    CHECK(last_call == 0);
    return failures;
}

static int case_forward(void)
{
    feed(0, 127, LB);
    step(0);

    CHECK(gamepad_ctrl_is_override() == 1U);
    CHECK(last_call == 1);
    CHECK_NEAR(last_vx, SPEED_DEFAULT, 0.01);
    CHECK_NEAR(last_az, 0.0, 0.01);
    return failures;
}

static int case_backward(void)
{
    feed(0, -128, LB);
    step(0);

    CHECK(gamepad_ctrl_is_override() == 1U);
    CHECK(last_call == 1);
    CHECK_NEAR(last_vx, -SPEED_DEFAULT, 0.01);
    CHECK_NEAR(last_az, 0.0, 0.01);
    return failures;
}

static int case_turn_left(void)
{
    feed(-127, 0, LB);
    step(0);

    CHECK(last_call == 1);
    CHECK_NEAR(last_vx, SPEED_DEFAULT, 0.01);
    CHECK_NEAR(last_az, 300.0, 0.01);
    return failures;
}

static int case_turn_right(void)
{
    feed(127, 0, LB);
    step(0);

    CHECK(last_call == 1);
    CHECK_NEAR(last_vx, SPEED_DEFAULT, 0.01);
    CHECK_NEAR(last_az, -300.0, 0.01);
    return failures;
}

static int case_diag_b(void)
{
    feed(-127, 127, LB);
    step(0);

    CHECK(last_call == 1);
    CHECK_NEAR(last_vx, SPEED_DEFAULT, 0.01);
    CHECK_NEAR(last_az, 625.0, 0.01);
    return failures;
}

static int case_diag_h(void)
{
    feed(127, 127, LB);
    step(0);

    CHECK(last_call == 1);
    CHECK_NEAR(last_vx, SPEED_DEFAULT, 0.01);
    CHECK_NEAR(last_az, -625.0, 0.01);
    return failures;
}

static int case_diag_d(void)
{
    feed(-127, -127, LB);
    step(0);

    CHECK(last_call == 1);
    CHECK_NEAR(last_vx, -SPEED_DEFAULT, 0.01);
    CHECK_NEAR(last_az, 300.0, 0.01);
    return failures;
}

static int case_diag_f(void)
{
    feed(127, -127, LB);
    step(0);

    CHECK(last_call == 1);
    CHECK_NEAR(last_vx, -SPEED_DEFAULT, 0.01);
    CHECK_NEAR(last_az, -300.0, 0.01);
    return failures;
}

static int case_deadzone(void)
{
    feed(30, 30, 0);
    step(0);

    CHECK(gamepad_ctrl_is_override() == 0U);
    CHECK(last_call == 0);
    return failures;
}

static int case_deadman(void)
{
    /* 没按 LB：推杆也不接管 */
    feed(0, 127, 0);
    step(0);
    CHECK(gamepad_ctrl_is_override() == 0U);
    CHECK(last_call == 0);

    /* 按住 LB：接管 */
    feed(0, 127, LB);
    step(0);
    CHECK(gamepad_ctrl_is_override() == 1U);
    CHECK(last_call == 1);

    /* 松开 LB：立即停车并交还 */
    feed(0, 127, 0);
    step(0);
    CHECK(gamepad_ctrl_is_override() == 0U);
    CHECK(last_call == 2);
    return failures;
}

static int case_release_timeout(void)
{
    int i;

    feed(0, 127, LB);
    step(0);
    CHECK(gamepad_ctrl_is_override() == 1U);

    /* 松开摇杆：先停车，但 1 秒内仍保持接管 */
    feed(0, 0, LB);
    step(0);
    CHECK(gamepad_ctrl_is_override() == 1U);
    CHECK(last_call == 2);

    /* 持续喂中立帧（保持链路），超过 1 秒后交还 */
    for(i = 0; i < 11; ++i) {
        feed(0, 0, LB);
        step(100);
    }
    CHECK(gamepad_ctrl_is_override() == 0U);
    return failures;
}

static int case_link_loss(void)
{
    feed(0, 127, LB);
    step(0);
    CHECK(gamepad_ctrl_is_override() == 1U);

    /* 300ms 内没有新帧：立即停车 */
    step(350);
    CHECK(gamepad_ctrl_is_override() == 0U);
    CHECK(last_call == 2);
    return failures;
}

static int case_usb_disconnect(void)
{
    uint32_t dc;

    gamepad_ctrl_feed(127, 0, 0, 0, LB);
    step(0);
    CHECK(gamepad_ctrl_is_override() == 1U);
    CHECK(last_call == 1);

    /* USB 断开回调：清空手柄状态，下一个 20ms 周期立即停车 */
    dc = gamepad_dbg_disconnect;
    gamepad_ctrl_disconnect();
    CHECK(gamepad_dbg_disconnect == dc + 1U);
    step(20);
    CHECK(gamepad_ctrl_is_override() == 0U);
    CHECK(last_call == 2);

    /* 重新插上后收到新帧应能恢复接管 */
    gamepad_ctrl_feed(0, 127, 0, 0, LB);
    step(20);
    CHECK(gamepad_ctrl_is_override() == 1U);
    CHECK(last_call == 1);
    return failures;
}

static int case_speed_set(void)
{
    /* △ 加速到 350 */
    feed(0, 0, TRIANGLE);
    step(0);
    CHECK_NEAR(gamepad_dbg_speed, 350.0, 0.01);

    /* 松开按键，再前进：应使用新速度 */
    feed(0, 0, 0);
    step(0);
    feed(0, 127, LB);
    step(0);
    CHECK_NEAR(last_vx, 350.0, 0.01);
    return failures;
}

static int case_speed_down_clamp(void)
{
    int i;

    for(i = 0; i < 10; ++i) {
        feed(0, 0, CROSS);
        step(0);
        feed(0, 0, 0);
        step(0);
    }
    CHECK_NEAR(gamepad_dbg_speed, 50.0, 0.01);
    return failures;
}

static int case_speed_up_clamp(void)
{
    int i;

    for(i = 0; i < 10; ++i) {
        feed(0, 0, TRIANGLE);
        step(0);
        feed(0, 0, 0);
        step(0);
    }
    CHECK_NEAR(gamepad_dbg_speed, 450.0, 0.01);
    return failures;
}

/* ---------------- 调度 ---------------- */

typedef struct {
    const char *name;
    int (*fn)(void);
} TestCase;

static const TestCase CASES[] = {
    {"no_frames", case_no_frames},
    {"forward", case_forward},
    {"backward", case_backward},
    {"turn_left", case_turn_left},
    {"turn_right", case_turn_right},
    {"diag_b", case_diag_b},
    {"diag_h", case_diag_h},
    {"diag_d", case_diag_d},
    {"diag_f", case_diag_f},
    {"deadzone", case_deadzone},
    {"deadman", case_deadman},
    {"release_timeout", case_release_timeout},
    {"link_loss", case_link_loss},
    {"usb_disconnect", case_usb_disconnect},
    {"speed_set", case_speed_set},
    {"speed_down_clamp", case_speed_down_clamp},
    {"speed_up_clamp", case_speed_up_clamp},
};

int main(int argc, char **argv)
{
    size_t i;

    if(argc < 2) {
        printf("usage: %s <case>\n", argv[0]);
        for(i = 0; i < sizeof(CASES) / sizeof(CASES[0]); ++i) {
            printf("  %s\n", CASES[i].name);
        }
        return 0;
    }

    for(i = 0; i < sizeof(CASES) / sizeof(CASES[0]); ++i) {
        if(strcmp(argv[1], CASES[i].name) == 0) {
            failures = 0;
            (void)CASES[i].fn();
            printf("%s: %s\n", failures ? "FAIL" : "PASS", CASES[i].name);
            return failures ? 1 : 0;
        }
    }

    fprintf(stderr, "unknown case: %s\n", argv[1]);
    return 2;
}
