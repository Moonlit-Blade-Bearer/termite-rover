/*
 * host_watchdog.c 的主机测试：补丁 A 失联看门狗 + B2 手柄接管交互。
 *
 * 纯逻辑，不需要板子 / FreeRTOS / ROS。
 */
#include <stdio.h>

#include "host_watchdog.h"

#define TIMEOUT_MS 500U

static int failures;

#define CHECK(cond) do {                                                     \
    if(!(cond)) {                                                            \
        printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond);               \
        failures++;                                                          \
    }                                                                        \
} while(0)

#define CHECK_EQ(actual, expected) do {                                      \
    long _a = (long)(actual);                                                \
    long _e = (long)(expected);                                              \
    if(_a != _e) {                                                           \
        printf("FAIL %s:%d: %s = %ld, expected %ld\n",                       \
               __FILE__, __LINE__, #actual, _a, _e);                         \
        failures++;                                                          \
    }                                                                        \
} while(0)

static int step(HostWatchdogTypeDef *wd, uint32_t now, uint32_t last_rx, uint8_t override)
{
    return host_watchdog_step(wd, now, last_rx, override, TIMEOUT_MS);
}

static void test_no_host(void)
{
    HostWatchdogTypeDef wd = {0};

    CHECK_EQ(step(&wd, 100000, 0, 0), 0);
    CHECK_EQ(wd.locked, 0);
}

static void test_alive(void)
{
    HostWatchdogTypeDef wd = {0};

    CHECK_EQ(step(&wd, 1300, 1000, 0), 0);
    CHECK_EQ(wd.locked, 0);
}

static void test_exact_timeout_does_not_trigger(void)
{
    HostWatchdogTypeDef wd = {0};

    CHECK_EQ(step(&wd, 1500, 1000, 0), 0);   /* 500ms，条件要求 > 500 */
    CHECK_EQ(wd.locked, 0);
}

static void test_timeout_triggers_once(void)
{
    HostWatchdogTypeDef wd = {0};

    CHECK_EQ(step(&wd, 1501, 1000, 0), 1);
    CHECK_EQ(wd.locked, 1);

    CHECK_EQ(step(&wd, 1600, 1000, 0), 0);   /* 后续周期不再重复清零 */
    CHECK_EQ(wd.locked, 1);
}

static void test_recover_and_retrigger(void)
{
    HostWatchdogTypeDef wd = {0};

    CHECK_EQ(step(&wd, 1501, 1000, 0), 1);
    CHECK_EQ(step(&wd, 2000, 2000, 0), 0);   /* 心跳恢复 */
    CHECK_EQ(wd.locked, 0);
    CHECK_EQ(step(&wd, 2601, 2000, 0), 1);   /* 再次失联 */
}

static void test_override_skips_but_keeps_state(void)
{
    HostWatchdogTypeDef wd = {0};

    /* 手柄接管：即使上位机已失联也不清零 */
    CHECK_EQ(step(&wd, 2000, 1000, 1), 0);
    CHECK_EQ(wd.locked, 0);

    /* 手柄松开，仍失联：立即清零 */
    CHECK_EQ(step(&wd, 2001, 1000, 0), 1);
    CHECK_EQ(wd.locked, 1);
}

static void test_override_keeps_locked(void)
{
    HostWatchdogTypeDef wd = {0};

    /* 先失联并清零 */
    CHECK_EQ(step(&wd, 1501, 1000, 0), 1);
    CHECK_EQ(wd.locked, 1);

    /* 手柄接管期间 locked 不变 */
    CHECK_EQ(step(&wd, 2000, 1000, 1), 0);
    CHECK_EQ(wd.locked, 1);

    /* 手柄松开仍失联：不重复清零（电机已由手柄 stop 清零） */
    CHECK_EQ(step(&wd, 2001, 1000, 0), 0);
    CHECK_EQ(wd.locked, 1);
}

static void test_tick_wraparound(void)
{
    HostWatchdogTypeDef wd = {0};

    /* 0xFFFFFF00 -> 0x00000100，差 512ms，应当触发 */
    CHECK_EQ(step(&wd, 0x00000100U, 0xFFFFFF00U, 0), 1);
}

int main(void)
{
    test_no_host();
    test_alive();
    test_exact_timeout_does_not_trigger();
    test_timeout_triggers_once();
    test_recover_and_retrigger();
    test_override_skips_but_keeps_state();
    test_override_keeps_locked();
    test_tick_wraparound();

    if(failures) {
        printf("FAIL: %d assertion(s)\n", failures);
        return 1;
    }
    printf("PASS: host_watchdog (8 cases)\n");
    return 0;
}
