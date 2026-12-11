#ifndef CAN_PROTOCOL_H
#define CAN_PROTOCOL_H

/*
 * Termite CAN protocol v1.0 (classic CAN 2.0A, 11-bit ID, 500 kbps).
 *
 * Reference: docs/CAN协议.md
 * This module is portable C99: no HAL, no RTOS, no dynamic allocation.
 * It is currently exercised by firmware/tests/host; copy into the firmware
 * source tree when the bxCAN driver is integrated.
 */

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define CAN_DLC 8u
#define CAN_ID_MASK 0x7FFu

/* Priority (ID bits 10..8) */
#define CAN_PRIO_SAFETY 0u
#define CAN_PRIO_STATUS 1u
#define CAN_PRIO_COMMAND 2u
#define CAN_PRIO_SENSOR_FAST 3u
#define CAN_PRIO_SENSOR_NORMAL 4u
#define CAN_PRIO_CONFIG 5u
#define CAN_PRIO_LOG 6u
#define CAN_PRIO_DEBUG 7u

/* Message type (ID bits 7..4) */
#define CAN_TYPE_HEARTBEAT 0x0u
#define CAN_TYPE_MMWAVE 0x1u
#define CAN_TYPE_ENVIRONMENT 0x2u
#define CAN_TYPE_COMMAND 0x3u
#define CAN_TYPE_ACK 0x4u
#define CAN_TYPE_EVENT 0x5u
#define CAN_TYPE_TIME_SYNC 0x7u

/* Node ID (ID bits 3..0) */
#define CAN_NODE_JETSON 0x01u
#define CAN_NODE_RRC 0x02u
#define CAN_NODE_SENSOR 0x03u
#define CAN_NODE_PI5 0x04u
#define CAN_NODE_BROADCAST 0x0Fu

/* Heartbeat state */
#define CAN_STATE_BOOT 0u
#define CAN_STATE_OK 1u
#define CAN_STATE_WARN 2u
#define CAN_STATE_ERROR 3u
#define CAN_STATE_SAFE 4u

/* Ack result */
#define CAN_RESULT_OK 0u
#define CAN_RESULT_UNKNOWN_CMD 1u
#define CAN_RESULT_BAD_ARG 2u
#define CAN_RESULT_BUSY 3u
#define CAN_RESULT_NOT_READY 4u
#define CAN_RESULT_REJECTED 5u
#define CAN_RESULT_TIMEOUT 6u
#define CAN_RESULT_INTERNAL 7u

/* Command */
#define CAN_CMD_PING 0x01u
#define CAN_CMD_SET_REPORT_PERIOD 0x02u
#define CAN_CMD_SENSOR_START 0x03u
#define CAN_CMD_SENSOR_STOP 0x04u
#define CAN_CMD_SET_PARAM 0x05u
#define CAN_CMD_GET_PARAM 0x06u
#define CAN_CMD_CLEAR_ERROR 0x07u

/* Event */
#define CAN_EVENT_OVERCURRENT 0x01u
#define CAN_EVENT_LOW_VOLTAGE 0x02u
#define CAN_EVENT_OVER_TEMP 0x03u
#define CAN_EVENT_SENSOR_TIMEOUT 0x04u
#define CAN_EVENT_CAN_BUS_OFF 0x05u
#define CAN_EVENT_CAN_RX_OVERFLOW 0x06u
#define CAN_EVENT_COMMAND_REJECTED 0x07u
#define CAN_EVENT_WATCHDOG_RESET 0x08u
#define CAN_EVENT_ESTOP 0x09u
#define CAN_EVENT_NODE_ONLINE 0x0Au
#define CAN_EVENT_NODE_OFFLINE 0x0Bu

/* Heartbeat error code */
#define CAN_ERROR_NONE 0x00u
#define CAN_ERROR_CAN_BUS_OFF 0x01u
#define CAN_ERROR_CAN_ERROR_PASSIVE 0x02u
#define CAN_ERROR_CAN_RX_OVERFLOW 0x03u
#define CAN_ERROR_CAN_TX_TIMEOUT 0x04u
#define CAN_ERROR_SENSOR_TIMEOUT 0x05u
#define CAN_ERROR_SENSOR_INVALID 0x06u
#define CAN_ERROR_UNKNOWN_CMD 0x07u
#define CAN_ERROR_PARAM_OUT_OF_RANGE 0x08u
#define CAN_ERROR_STATE_NOT_ALLOWED 0x09u
#define CAN_ERROR_INTERNAL 0x0Au
#define CAN_ERROR_WATCHDOG_RESET 0x0Bu
#define CAN_ERROR_LOW_VOLTAGE 0x0Cu
#define CAN_ERROR_OVER_TEMP 0x0Du

/* Heartbeat flags */
#define CAN_FLAG_BUS_OFF 0x01u
#define CAN_FLAG_ERROR_PASSIVE 0x02u
#define CAN_FLAG_RX_OVERFLOW 0x04u
#define CAN_FLAG_TX_FAILURE 0x08u
#define CAN_FLAG_SENSOR_TIMEOUT 0x10u
#define CAN_FLAG_LOW_VOLTAGE 0x20u
#define CAN_FLAG_WATCHDOG_RESET 0x40u

/* Parameter ID */
#define CAN_PARAM_REPORT_PERIOD 0x0001u
#define CAN_PARAM_SENSOR_ENABLE 0x0002u
#define CAN_PARAM_FW_VERSION 0x0003u
#define CAN_PARAM_NODE_ID 0x0004u
#define CAN_PARAM_CAN_BITRATE 0x0005u

/* Fixed IDs */
#define CAN_ID_HEARTBEAT 0x10Fu
#define CAN_ID_MMWAVE 0x311u
#define CAN_ID_ENVIRONMENT 0x421u
#define CAN_ID_EVENT_BROADCAST 0x15Fu
#define CAN_ID_EVENT_JETSON 0x151u
#define CAN_ID_TIME_SYNC 0x57Fu

#define CAN_FW_VERSION 0x01000000u

typedef enum {
    CAN_OK = 0,
    CAN_ERR_NULL = -1,
    CAN_ERR_ARG = -2,
    CAN_ERR_ID = -3,
    CAN_ERR_DLC = -4,
    CAN_ERR_TYPE = -5,
    CAN_ERR_DEST = -6,
    CAN_ERR_RANGE = -7
} CanStatus;

typedef struct {
    uint16_t id;
    uint8_t dlc;
    uint8_t data[CAN_DLC];
} CanFrame;

typedef struct {
    uint8_t src;
    uint8_t seq;
    uint8_t state;
    uint8_t error_code;
    uint8_t flags;
    uint16_t uptime_s;
    uint8_t tec;
    uint8_t rec;
} CanHeartbeat;

typedef struct {
    uint8_t src;
    uint8_t dest;
    uint8_t cmd;
    uint8_t seq;
    uint8_t args[6];
} CanCommand;

typedef struct {
    uint8_t src;
    uint8_t dest;
    uint8_t cmd;
    uint8_t seq;
    uint8_t result;
    uint8_t data_len;
    uint8_t data[4];
} CanAck;

typedef struct {
    uint8_t src;
    uint8_t seq;
    uint8_t sensor_id;
    uint8_t target_id;
    uint16_t range_mm;
    int16_t velocity_mm_s;
    int8_t angle_deg;
    uint8_t confidence;
} CanMmwaveTarget;

typedef struct {
    uint8_t src;
    uint8_t seq;
    uint8_t sensor_id;
    uint8_t channel;
    int16_t temperature_c_x100;
    uint16_t humidity_rh_x100;
    uint16_t acoustic_dba_x10;
} CanEnvironment;

typedef struct {
    uint8_t src;
    uint8_t dest;
    uint8_t seq;
    uint8_t event_code;
    uint16_t event_data;
    uint32_t timestamp_ms;
} CanEvent;

typedef struct {
    uint8_t src;
    uint8_t seq;
    uint8_t flags;
    uint32_t unix_ms;
    uint16_t sub_ms;
} CanTimeSync;

typedef struct {
    uint8_t next;
} CanSeqCounter;

CanStatus can_make_id(uint8_t priority, uint8_t type, uint8_t dest, uint16_t *out_id);
CanStatus can_parse_id(uint16_t id, uint8_t *priority, uint8_t *type, uint8_t *dest);
uint8_t can_id_priority(uint16_t id);
uint8_t can_id_type(uint16_t id);
uint8_t can_id_dest(uint16_t id);

CanStatus can_encode_heartbeat(const CanHeartbeat *msg, CanFrame *out);
CanStatus can_decode_heartbeat(const CanFrame *frame, CanHeartbeat *out);
CanStatus can_encode_command(const CanCommand *msg, CanFrame *out);
CanStatus can_decode_command(const CanFrame *frame, CanCommand *out);
CanStatus can_encode_ack(const CanAck *msg, CanFrame *out);
CanStatus can_decode_ack(const CanFrame *frame, CanAck *out);
CanStatus can_encode_mmwave(const CanMmwaveTarget *msg, CanFrame *out);
CanStatus can_decode_mmwave(const CanFrame *frame, CanMmwaveTarget *out);
CanStatus can_encode_environment(const CanEnvironment *msg, CanFrame *out);
CanStatus can_decode_environment(const CanFrame *frame, CanEnvironment *out);
CanStatus can_encode_event(const CanEvent *msg, CanFrame *out);
CanStatus can_decode_event(const CanFrame *frame, CanEvent *out);
CanStatus can_encode_time_sync(const CanTimeSync *msg, CanFrame *out);
CanStatus can_decode_time_sync(const CanFrame *frame, CanTimeSync *out);

uint8_t can_seq_next(CanSeqCounter *counter);

#ifdef __cplusplus
}
#endif

#endif /* CAN_PROTOCOL_H */
