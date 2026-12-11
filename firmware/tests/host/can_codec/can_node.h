#ifndef CAN_NODE_H
#define CAN_NODE_H

/*
 * Portable CAN node state machine for the RRC-M4 (protocol v1.0).
 *
 * No HAL, no RTOS, no dynamic allocation. The HAL task feeds frames in,
 * sends the returned ACK/heartbeat/event frames, and updates status counters.
 */

#include "can_protocol.h"

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define CAN_NODE_HEARTBEAT_MS 1000u
#define CAN_NODE_BOOT_MS 100u
#define CAN_NODE_DEFAULT_REPORT_MS 100u
#define CAN_NODE_CAN_BITRATE 500000u

typedef struct {
    uint8_t node_id;
    uint8_t state;
    uint8_t error_code;
    uint8_t flags;
    uint8_t tec;
    uint8_t rec;
    uint16_t uptime_s;
    uint16_t report_period_ms;
    uint16_t sensor_enable_mask;
    uint32_t start_ms;
    uint32_t boot_ms;
    CanSeqCounter seq;
} CanNode;

CanStatus can_node_init(CanNode *node, uint8_t node_id, uint32_t now_ms);

/* Advance BOOT -> OK and update uptime; call once per task tick. */
void can_node_tick(CanNode *node, uint32_t now_ms);

/* Build the next heartbeat (seq increments). */
CanStatus can_node_heartbeat(CanNode *node, CanFrame *out);

/*
 * Handle one received frame. Returns 1 and fills ack_out when the frame is a
 * command for this node; returns 0 for non-command/foreign frames.
 */
int can_node_handle_command(CanNode *node, const CanFrame *in, CanFrame *ack_out);

/* Build an event frame (seq increments). */
CanStatus can_node_event(CanNode *node, uint8_t event_code, uint16_t event_data,
                         uint32_t now_ms, CanFrame *out);

void can_node_set_status(CanNode *node, uint8_t state, uint8_t error_code, uint8_t flags);
void can_node_set_error_counters(CanNode *node, uint8_t tec, uint8_t rec);
void can_node_clear_error(CanNode *node);

#ifdef __cplusplus
}
#endif

#endif /* CAN_NODE_H */
