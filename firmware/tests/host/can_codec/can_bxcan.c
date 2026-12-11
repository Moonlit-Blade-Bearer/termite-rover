#include "can_bxcan.h"
#include "can_protocol.h"

#include <stddef.h>

#define CAN_BXCAN_BITRATE 500000u
#define CAN_BXCAN_TOTAL_TQ 12u
#define CAN_BXCAN_BS1_TQ 8u
#define CAN_BXCAN_BS2_TQ 3u
#define CAN_BXCAN_SJW_TQ 1u
#define CAN_BXCAN_PRESCALER_MAX 1024u

CanBxCanStatus can_bxcan_timing_500k(uint32_t apb1_hz, CanBxCanTiming *out)
{
    uint32_t divisor;
    uint32_t prescaler;

    if (out == NULL || apb1_hz == 0u) {
        return CAN_BXCAN_ERR_ARG;
    }

    divisor = CAN_BXCAN_BITRATE * CAN_BXCAN_TOTAL_TQ;
    if ((apb1_hz % divisor) != 0u) {
        return CAN_BXCAN_ERR_DIV;
    }

    prescaler = apb1_hz / divisor;
    if (prescaler < 1u || prescaler > CAN_BXCAN_PRESCALER_MAX) {
        return CAN_BXCAN_ERR_RANGE;
    }

    out->apb1_hz = apb1_hz;
    out->bitrate = CAN_BXCAN_BITRATE;
    out->prescaler = (uint16_t)prescaler;
    out->bs1 = CAN_BXCAN_BS1_TQ;
    out->bs2 = CAN_BXCAN_BS2_TQ;
    out->sjw = CAN_BXCAN_SJW_TQ;
    out->sample_point_permille =
        (uint16_t)(((1u + CAN_BXCAN_BS1_TQ) * 1000u) /
                   (1u + CAN_BXCAN_BS1_TQ + CAN_BXCAN_BS2_TQ));
    return CAN_BXCAN_OK;
}

CanBxCanStatus can_bxcan_filter_std(uint16_t id, uint16_t mask, CanBxCanFilter *out)
{
    if (out == NULL || id > 0x7FFu || mask > 0x7FFu) {
        return CAN_BXCAN_ERR_ARG;
    }

    /*
     * bxCAN 32-bit filter register layout (standard ID):
     *   FilterIdHigh  = STID[10:0] << 5 | EXID[17:13]
     *   FilterIdLow   = EXID[12:0] | IDE | RTR
     * For a standard data frame IDE=0, RTR=0; low half is zero.
     */
    out->id_high = (uint16_t)((id << 5) & 0xFFFFu);
    out->id_low = 0u;
    out->mask_high = (uint16_t)((mask << 5) & 0xFFFFu);
    out->mask_low = 0u;
    return CAN_BXCAN_OK;
}

CanBxCanStatus can_bxcan_filters_for_dest(uint8_t node_id, CanBxCanFilter out[2])
{
    CanBxCanStatus status;

    if (out == NULL || node_id < CAN_NODE_JETSON || node_id > 0x0Eu) {
        return CAN_BXCAN_ERR_ARG;
    }

    /* Accept any priority/type with dest == node_id. */
    status = can_bxcan_filter_std(node_id, 0x00Fu, &out[0]);
    if (status != CAN_BXCAN_OK) {
        return status;
    }

    /* Accept broadcast 0xF. */
    status = can_bxcan_filter_std(CAN_NODE_BROADCAST, 0x00Fu, &out[1]);
    if (status != CAN_BXCAN_OK) {
        return status;
    }
    return CAN_BXCAN_OK;
}
