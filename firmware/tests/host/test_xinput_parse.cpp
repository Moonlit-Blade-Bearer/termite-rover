/*
 * xinput_parse.c 的主机测试：20 字节 XInput 报文 → PacketReportGamepadTypeDef。
 *
 * 纯函数，不需要 USB / 板子 / ROS。
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "xinput_parse.hpp"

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

static void base_packet(uint8_t *b)
{
    memset(b, 0, 20);
    b[0] = 0x00;
    b[1] = 0x14;
}

static void parse(const uint8_t *b, PacketReportGamepadTypeDef *rep)
{
    termite::xinput::ParseReport(b, *rep);
}

static void test_zero(void)
{
    uint8_t b[20];
    PacketReportGamepadTypeDef rep;

    base_packet(b);
    parse(b, &rep);
    CHECK_EQ(rep.buttons, 0);
    CHECK_EQ(rep.hat, 0);
    CHECK_EQ(rep.lx, 0);
    CHECK_EQ(rep.ly, 0);
    CHECK_EQ(rep.rx, 0);
    CHECK_EQ(rep.ry, 0);
}

static void test_face_buttons(void)
{
    static const struct { uint8_t bit; uint16_t mask; const char *name; } cases[] = {
        {0x10, 0x0100, "A/Cross"},
        {0x20, 0x0200, "B/Circle"},
        {0x40, 0x0800, "X/Square"},
        {0x80, 0x1000, "Y/Triangle"},
    };
    uint8_t b[20];
    PacketReportGamepadTypeDef rep;
    size_t i;

    for(i = 0; i < sizeof(cases) / sizeof(cases[0]); ++i) {
        base_packet(b);
        b[3] = cases[i].bit;
        parse(b, &rep);
        if(rep.buttons != cases[i].mask) {
            printf("FAIL face button %s: 0x%04X\n", cases[i].name, rep.buttons);
            failures++;
        }
    }
}

static void test_shoulders(void)
{
    uint8_t b[20];
    PacketReportGamepadTypeDef rep;

    base_packet(b); b[3] = 0x01; parse(b, &rep);
    CHECK_EQ(rep.buttons, 0x4000);   /* LB */

    base_packet(b); b[3] = 0x02; parse(b, &rep);
    CHECK_EQ(rep.buttons, 0x8000);   /* RB */
}

static void test_system_buttons(void)
{
    static const struct { uint8_t bit; uint16_t mask; } cases[] = {
        {0x10, 0x0008},   /* Start */
        {0x20, 0x0004},   /* Back */
        {0x40, 0x0020},   /* L3 */
        {0x80, 0x0040},   /* R3 */
    };
    uint8_t b[20];
    PacketReportGamepadTypeDef rep;
    size_t i;

    for(i = 0; i < sizeof(cases) / sizeof(cases[0]); ++i) {
        base_packet(b);
        b[2] = cases[i].bit;
        parse(b, &rep);
        CHECK_EQ(rep.buttons, cases[i].mask);
    }
}

static void test_triggers(void)
{
    uint8_t b[20];
    PacketReportGamepadTypeDef rep;

    base_packet(b); b[4] = 128; parse(b, &rep);
    CHECK_EQ(rep.buttons & 0x0001, 0);   /* 阈值是 >128 */

    base_packet(b); b[4] = 129; parse(b, &rep);
    CHECK_EQ(rep.buttons & 0x0001, 0x0001);

    base_packet(b); b[5] = 200; parse(b, &rep);
    CHECK_EQ(rep.buttons & 0x0002, 0x0002);

    base_packet(b); b[4] = 255; b[5] = 255; parse(b, &rep);
    CHECK_EQ(rep.buttons & 0x0003, 0x0003);
}

static void test_hat(void)
{
    static const struct { uint8_t b1; uint8_t hat; } cases[] = {
        {0x08, 9},    /* 右 */
        {0x04, 13},   /* 左 */
        {0x01, 15},   /* 上 */
        {0x02, 11},   /* 下 */
        {0x00, 0},    /* 中 */
    };
    uint8_t b[20];
    PacketReportGamepadTypeDef rep;
    size_t i;

    for(i = 0; i < sizeof(cases) / sizeof(cases[0]); ++i) {
        base_packet(b);
        b[2] = cases[i].b1;
        parse(b, &rep);
        if(rep.hat != cases[i].hat) {
            printf("FAIL hat b1=0x%02X: %u\n", cases[i].b1, rep.hat);
            failures++;
        }
    }
}

static void test_axes(void)
{
    uint8_t b[20];
    PacketReportGamepadTypeDef rep;

    base_packet(b);
    b[6] = 0x00; b[7] = 0x7F;    /* lx = +127 (0x7F00 >> 8) */
    b[8] = 0x00; b[9] = 0x80;    /* ly = -128 (0x8000 >> 8) */
    b[10] = 0x00; b[11] = 0x01;  /* rx = +1   (0x0100 >> 8) */
    b[12] = 0x00; b[13] = 0xFF;  /* ry = -1   (0xFF00 >> 8) */
    parse(b, &rep);
    CHECK_EQ(rep.lx, 127);
    CHECK_EQ(rep.ly, -128);
    CHECK_EQ(rep.rx, 1);
    CHECK_EQ(rep.ry, -1);
}

static void test_combined(void)
{
    uint8_t b[20];
    PacketReportGamepadTypeDef rep;

    base_packet(b);
    b[2] = 0x01;                 /* hat 上 */
    b[3] = 0x11;                 /* A + LB */
    b[4] = 200;                  /* LT */
    b[6] = 0x00; b[7] = 0x7F;    /* lx = +127 */
    parse(b, &rep);

    CHECK_EQ(rep.buttons, 0x0100 | 0x4000 | 0x0001);
    CHECK_EQ(rep.hat, 15);
    CHECK_EQ(rep.lx, 127);
}

/* ---------------- 随机 20 字节报文 fuzz ---------------- */

static uint32_t rng_state = 0x9E3779B9u;

static uint32_t rng_next(void)
{
    uint32_t x = rng_state;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    rng_state = x;
    return x;
}

static void run_fuzz(unsigned iterations)
{
    uint8_t b[20];
    PacketReportGamepadTypeDef rep;
    unsigned i;

    for(i = 0; i < iterations; ++i) {
        size_t j;
        for(j = 0; j < sizeof(b); ++j) {
            b[j] = (uint8_t)rng_next();
        }
        memset(&rep, 0, sizeof(rep));
        parse(b, &rep);
    }

    printf("PASS: xinput_parse fuzz (%u iterations)\n", iterations);
}

int main(int argc, char **argv)
{
    if(argc > 1 && strcmp(argv[1], "fuzz") == 0) {
        unsigned iterations = 200000;
        if(argc > 2) {
            iterations = (unsigned)strtoul(argv[2], NULL, 0);
        }
        run_fuzz(iterations);
        if(failures) {
            printf("FAIL: %d assertion(s)\n", failures);
            return 1;
        }
        return 0;
    }

    test_zero();
    test_face_buttons();
    test_shoulders();
    test_system_buttons();
    test_triggers();
    test_hat();
    test_axes();
    test_combined();

    if(failures) {
        printf("FAIL: %d assertion(s)\n", failures);
        return 1;
    }
    printf("PASS: xinput_parse (9 groups)\n");
    return 0;
}
