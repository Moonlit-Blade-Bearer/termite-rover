/*
 * bxCAN pure configuration tests: 500 kbps bit timing and standard-ID filters.
 */
#include <stdint.h>
#include <stdio.h>

#include "can_bxcan.h"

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

static void test_timing_42mhz(void)
{
    CanBxCanTiming timing;

    CHECK_EQ(can_bxcan_timing_500k(42000000u, &timing), CAN_BXCAN_OK);
    CHECK_EQ(timing.apb1_hz, 42000000);
    CHECK_EQ(timing.bitrate, 500000);
    CHECK_EQ(timing.prescaler, 7);
    CHECK_EQ(timing.bs1, 8);
    CHECK_EQ(timing.bs2, 3);
    CHECK_EQ(timing.sjw, 1);
    CHECK_EQ(timing.sample_point_permille, 750);
}

static void test_timing_other_apb1(void)
{
    CanBxCanTiming timing;

    CHECK_EQ(can_bxcan_timing_500k(36000000u, &timing), CAN_BXCAN_OK);
    CHECK_EQ(timing.prescaler, 6);
    CHECK_EQ(timing.sample_point_permille, 750);

    CHECK_EQ(can_bxcan_timing_500k(24000000u, &timing), CAN_BXCAN_OK);
    CHECK_EQ(timing.prescaler, 4);

    CHECK_EQ(can_bxcan_timing_500k(6000000u, &timing), CAN_BXCAN_OK);
    CHECK_EQ(timing.prescaler, 1);
}

static void test_timing_invalid(void)
{
    CanBxCanTiming timing;

    CHECK_EQ(can_bxcan_timing_500k(45000000u, &timing), CAN_BXCAN_ERR_DIV);
    CHECK_EQ(can_bxcan_timing_500k(0u, &timing), CAN_BXCAN_ERR_ARG);
    CHECK_EQ(can_bxcan_timing_500k(42000000u, NULL), CAN_BXCAN_ERR_ARG);
}

static void test_filter_std(void)
{
    CanBxCanFilter filter;

    CHECK_EQ(can_bxcan_filter_std(0x002u, 0x00Fu, &filter), CAN_BXCAN_OK);
    CHECK_EQ(filter.id_high, 0x0040);
    CHECK_EQ(filter.id_low, 0);
    CHECK_EQ(filter.mask_high, 0x01E0);
    CHECK_EQ(filter.mask_low, 0);

    CHECK_EQ(can_bxcan_filter_std(0x7FFu, 0x7FFu, &filter), CAN_BXCAN_OK);
    CHECK_EQ(filter.id_high, 0xFFE0);
    CHECK_EQ(filter.mask_high, 0xFFE0);

    CHECK_EQ(can_bxcan_filter_std(0x800u, 0x00Fu, &filter), CAN_BXCAN_ERR_ARG);
    CHECK_EQ(can_bxcan_filter_std(0x002u, 0x800u, &filter), CAN_BXCAN_ERR_ARG);
    CHECK_EQ(can_bxcan_filter_std(0x002u, 0x00Fu, NULL), CAN_BXCAN_ERR_ARG);
}

static void test_filters_for_dest(void)
{
    CanBxCanFilter filters[2];

    CHECK_EQ(can_bxcan_filters_for_dest(2u, filters), CAN_BXCAN_OK);
    CHECK_EQ(filters[0].id_high, 0x0040);   /* node 2 */
    CHECK_EQ(filters[0].mask_high, 0x01E0); /* dest mask 0x00F */
    CHECK_EQ(filters[1].id_high, 0x01E0);   /* broadcast 0x0F */
    CHECK_EQ(filters[1].mask_high, 0x01E0);
    CHECK_EQ(filters[0].id_low, 0);
    CHECK_EQ(filters[0].mask_low, 0);

    CHECK_EQ(can_bxcan_filters_for_dest(0u, filters), CAN_BXCAN_ERR_ARG);
    CHECK_EQ(can_bxcan_filters_for_dest(0x0Fu, filters), CAN_BXCAN_ERR_ARG);
    CHECK_EQ(can_bxcan_filters_for_dest(0x10u, filters), CAN_BXCAN_ERR_ARG);
    CHECK_EQ(can_bxcan_filters_for_dest(2u, NULL), CAN_BXCAN_ERR_ARG);
}

int main(void)
{
    test_timing_42mhz();
    test_timing_other_apb1();
    test_timing_invalid();
    test_filter_std();
    test_filters_for_dest();

    if(failures) {
        printf("FAIL: %d assertion(s)\n", failures);
        return 1;
    }
    printf("PASS: can_bxcan (5 groups)\n");
    return 0;
}
