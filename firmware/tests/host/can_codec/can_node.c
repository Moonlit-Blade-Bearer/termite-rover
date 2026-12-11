#include "can_node.h"

#include <string.h>

#define CAN_NODE_SENSOR_MAX 0x0Fu

static uint16_t get_u16(const uint8_t *p)
{
    return (uint16_t)((uint16_t)p[0] | ((uint16_t)p[1] << 8));
}

static uint32_t get_u32(const uint8_t *p)
{
    return (uint32_t)p[0] |
           ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) |
           ((uint32_t)p[3] << 24);
}

static CanStatus make_ack(const CanNode *node, const CanCommand *command,
                          uint8_t result, const uint8_t *data, uint8_t data_len,
                          CanFrame *out)
{
    CanAck ack;

    memset(&ack, 0, sizeof(ack));
    ack.src = node->node_id;
    ack.dest = command->src;
    ack.cmd = command->cmd;
    ack.seq = command->seq;
    ack.result = result;
    ack.data_len = data_len;
    if (data != NULL && data_len > 0u) {
        memcpy(ack.data, data, data_len);
    }
    return can_encode_ack(&ack, out);
}

static CanStatus get_param(const CanNode *node, uint16_t param_id, uint32_t *value)
{
    switch (param_id) {
    case CAN_PARAM_REPORT_PERIOD:
        *value = node->report_period_ms;
        return CAN_OK;
    case CAN_PARAM_SENSOR_ENABLE:
        *value = node->sensor_enable_mask;
        return CAN_OK;
    case CAN_PARAM_FW_VERSION:
        *value = CAN_FW_VERSION;
        return CAN_OK;
    case CAN_PARAM_NODE_ID:
        *value = node->node_id;
        return CAN_OK;
    case CAN_PARAM_CAN_BITRATE:
        *value = CAN_NODE_CAN_BITRATE;
        return CAN_OK;
    default:
        return CAN_ERR_ARG;
    }
}

static int command_allowed_in_state(uint8_t state, uint8_t command)
{
    if (state == CAN_STATE_BOOT || state == CAN_STATE_ERROR || state == CAN_STATE_SAFE) {
        return command == CAN_CMD_PING ||
               command == CAN_CMD_GET_PARAM ||
               command == CAN_CMD_CLEAR_ERROR;
    }
    return 1;
}

CanStatus can_node_init(CanNode *node, uint8_t node_id, uint32_t now_ms)
{
    if (node == NULL || node_id == 0u || node_id == CAN_NODE_BROADCAST) {
        return CAN_ERR_ARG;
    }

    memset(node, 0, sizeof(*node));
    node->node_id = node_id;
    node->state = CAN_STATE_BOOT;
    node->report_period_ms = CAN_NODE_DEFAULT_REPORT_MS;
    node->start_ms = now_ms;
    node->boot_ms = CAN_NODE_BOOT_MS;
    return CAN_OK;
}

void can_node_tick(CanNode *node, uint32_t now_ms)
{
    if (node == NULL) {
        return;
    }
    if (node->state == CAN_STATE_BOOT &&
        (uint32_t)(now_ms - node->start_ms) >= node->boot_ms) {
        node->state = CAN_STATE_OK;
    }
    node->uptime_s = (uint16_t)(((now_ms - node->start_ms) / 1000u) & 0xFFFFu);
}

CanStatus can_node_heartbeat(CanNode *node, CanFrame *out)
{
    CanHeartbeat heartbeat;

    if (node == NULL || out == NULL) {
        return CAN_ERR_NULL;
    }
    memset(&heartbeat, 0, sizeof(heartbeat));
    heartbeat.src = node->node_id;
    heartbeat.seq = can_seq_next(&node->seq);
    heartbeat.state = node->state;
    heartbeat.error_code = node->error_code;
    heartbeat.flags = node->flags;
    heartbeat.uptime_s = node->uptime_s;
    heartbeat.tec = node->tec;
    heartbeat.rec = node->rec;
    return can_encode_heartbeat(&heartbeat, out);
}

int can_node_handle_command(CanNode *node, const CanFrame *in, CanFrame *ack_out)
{
    CanCommand command;
    uint8_t result;
    uint8_t data[4];
    uint8_t data_len = 0u;
    uint16_t param_id;
    uint32_t value;
    CanStatus status;

    if (node == NULL || in == NULL || ack_out == NULL) {
        return 0;
    }
    if (can_decode_command(in, &command) != CAN_OK) {
        return 0;
    }
    if (command.src != CAN_NODE_JETSON) {
        return 0;
    }
    if (command.dest != node->node_id && command.dest != CAN_NODE_BROADCAST) {
        return 0;
    }

    if (!command_allowed_in_state(node->state, command.cmd)) {
        return make_ack(node, &command, CAN_RESULT_REJECTED, NULL, 0u, ack_out) == CAN_OK;
    }

    switch (command.cmd) {
    case CAN_CMD_PING:
        data[0] = (uint8_t)(CAN_FW_VERSION & 0xFFu);
        data[1] = (uint8_t)((CAN_FW_VERSION >> 8) & 0xFFu);
        data[2] = (uint8_t)((CAN_FW_VERSION >> 16) & 0xFFu);
        data[3] = (uint8_t)((CAN_FW_VERSION >> 24) & 0xFFu);
        data_len = 4u;
        result = CAN_RESULT_OK;
        break;

    case CAN_CMD_SET_REPORT_PERIOD:
        value = get_u16(command.args);
        if (value < 1u || value > 1000u) {
            result = CAN_RESULT_BAD_ARG;
        } else {
            node->report_period_ms = (uint16_t)value;
            result = CAN_RESULT_OK;
        }
        break;

    case CAN_CMD_SENSOR_START:
    case CAN_CMD_SENSOR_STOP:
        if (command.args[0] > CAN_NODE_SENSOR_MAX) {
            result = CAN_RESULT_BAD_ARG;
        } else {
            uint16_t bit = (uint16_t)(1u << command.args[0]);
            if (command.cmd == CAN_CMD_SENSOR_START) {
                node->sensor_enable_mask |= bit;
            } else {
                node->sensor_enable_mask &= (uint16_t)~bit;
            }
            result = CAN_RESULT_OK;
        }
        break;

    case CAN_CMD_SET_PARAM:
        param_id = get_u16(&command.args[0]);
        value = get_u32(&command.args[2]);
        if (param_id == CAN_PARAM_REPORT_PERIOD) {
            if (value < 1u || value > 1000u) {
                result = CAN_RESULT_BAD_ARG;
            } else {
                node->report_period_ms = (uint16_t)value;
                result = CAN_RESULT_OK;
            }
        } else if (param_id == CAN_PARAM_SENSOR_ENABLE) {
            if (value > 0xFFFFu) {
                result = CAN_RESULT_BAD_ARG;
            } else {
                node->sensor_enable_mask = (uint16_t)value;
                result = CAN_RESULT_OK;
            }
        } else {
            result = CAN_RESULT_BAD_ARG;
        }
        break;

    case CAN_CMD_GET_PARAM:
        param_id = get_u16(&command.args[0]);
        status = get_param(node, param_id, &value);
        if (status != CAN_OK) {
            result = CAN_RESULT_BAD_ARG;
        } else {
            data[0] = (uint8_t)(value & 0xFFu);
            data[1] = (uint8_t)((value >> 8) & 0xFFu);
            data[2] = (uint8_t)((value >> 16) & 0xFFu);
            data[3] = (uint8_t)((value >> 24) & 0xFFu);
            data_len = 4u;
            result = CAN_RESULT_OK;
        }
        break;

    case CAN_CMD_CLEAR_ERROR:
        can_node_clear_error(node);
        result = CAN_RESULT_OK;
        break;

    default:
        result = CAN_RESULT_UNKNOWN_CMD;
        break;
    }

    if (make_ack(node, &command, result, data, data_len, ack_out) != CAN_OK) {
        return 0;
    }
    return 1;
}

CanStatus can_node_event(CanNode *node, uint8_t event_code, uint16_t event_data,
                         uint32_t now_ms, CanFrame *out)
{
    CanEvent event;

    if (node == NULL || out == NULL) {
        return CAN_ERR_NULL;
    }
    memset(&event, 0, sizeof(event));
    event.src = node->node_id;
    event.dest = CAN_NODE_BROADCAST;
    event.seq = can_seq_next(&node->seq);
    event.event_code = event_code;
    event.event_data = event_data;
    event.timestamp_ms = now_ms;
    return can_encode_event(&event, out);
}

void can_node_set_status(CanNode *node, uint8_t state, uint8_t error_code, uint8_t flags)
{
    if (node == NULL) {
        return;
    }
    node->state = state;
    node->error_code = error_code;
    node->flags = flags;
}

void can_node_set_error_counters(CanNode *node, uint8_t tec, uint8_t rec)
{
    if (node == NULL) {
        return;
    }
    node->tec = tec;
    node->rec = rec;
}

void can_node_clear_error(CanNode *node)
{
    if (node == NULL) {
        return;
    }
    node->error_code = 0u;
    node->flags = 0u;
    if (node->state == CAN_STATE_WARN ||
        node->state == CAN_STATE_ERROR ||
        node->state == CAN_STATE_SAFE) {
        node->state = CAN_STATE_OK;
    }
}
