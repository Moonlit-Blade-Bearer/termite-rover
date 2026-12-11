#ifndef CAN_BXCAN_H
#define CAN_BXCAN_H

/*
 * STM32 bxCAN pure configuration helpers (no HAL dependency).
 *
 * Protocol reference: docs/CAN协议.md v1.0
 *   - 500 kbps, APB1 = 42 MHz
 *   - 12 TQ: BS1=8, BS2=3, SJW=1, sample point 75%
 *   - 11-bit standard IDs, 32-bit mask filter mode
 *
 * The HAL wrapper later just copies these values into CAN_InitTypeDef /
 * CAN_FilterTypeDef. Host tests cover the arithmetic without a board.
 */

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef enum {
    CAN_BXCAN_OK = 0,
    CAN_BXCAN_ERR_ARG = -1,
    CAN_BXCAN_ERR_DIV = -2,
    CAN_BXCAN_ERR_RANGE = -3
} CanBxCanStatus;

typedef struct {
    uint32_t apb1_hz;
    uint32_t bitrate;
    uint16_t prescaler;
    uint8_t bs1;
    uint8_t bs2;
    uint8_t sjw;
    uint16_t sample_point_permille;
} CanBxCanTiming;

typedef struct {
    uint16_t id_high;
    uint16_t id_low;
    uint16_t mask_high;
    uint16_t mask_low;
} CanBxCanFilter;

CanBxCanStatus can_bxcan_timing_500k(uint32_t apb1_hz, CanBxCanTiming *out);

CanBxCanStatus can_bxcan_filter_std(uint16_t id, uint16_t mask, CanBxCanFilter *out);

/* Two filter banks: (1) any frame whose dest == node_id, (2) broadcast 0xF. */
CanBxCanStatus can_bxcan_filters_for_dest(uint8_t node_id, CanBxCanFilter out[2]);

#ifdef __cplusplus
}
#endif

#endif /* CAN_BXCAN_H */
