#include "can_protocol.h"

#include <string.h>

static int valid_src(uint8_t src)
{
    return src >= 1u && src <= 0x0Eu;
}

static int valid_dest(uint8_t dest)
{
    return dest == CAN_NODE_BROADCAST || (dest >= 1u && dest <= 0x0Eu);
}

static int valid_seq(uint8_t seq)
{
    return seq <= 0x0Fu;
}

static void put_u16(uint8_t *p, uint16_t value)
{
    p[0] = (uint8_t)(value & 0xFFu);
    p[1] = (uint8_t)((value >> 8) & 0xFFu);
}

static uint16_t get_u16(const uint8_t *p)
{
    return (uint16_t)p[0] | (uint16_t)((uint16_t)p[1] << 8);
}

static void put_u32(uint8_t *p, uint32_t value)
{
    p[0] = (uint8_t)(value & 0xFFu);
    p[1] = (uint8_t)((value >> 8) & 0xFFu);
    p[2] = (uint8_t)((value >> 16) & 0xFFu);
    p[3] = (uint8_t)((value >> 24) & 0xFFu);
}

static uint32_t get_u32(const uint8_t *p)
{
    return (uint32_t)p[0]
         | ((uint32_t)p[1] << 8)
         | ((uint32_t)p[2] << 16)
         | ((uint32_t)p[3] << 24);
}

static uint8_t make_header(uint8_t src, uint8_t seq)
{
    return (uint8_t)(((seq & 0x0Fu) << 4) | (src & 0x0Fu));
}

static CanStatus check_frame(const CanFrame *frame)
{
    if (frame == NULL) {
        return CAN_ERR_NULL;
    }
    if (frame->dlc != CAN_DLC) {
        return CAN_ERR_DLC;
    }
    if (frame->id > CAN_ID_MASK) {
        return CAN_ERR_ID;
    }
    return CAN_OK;
}

static CanStatus check_type_dest(const CanFrame *frame, uint8_t type, uint8_t dest)
{
    CanStatus status = check_frame(frame);
    if (status != CAN_OK) {
        return status;
    }
    if (can_id_type(frame->id) != type) {
        return CAN_ERR_TYPE;
    }
    if (can_id_dest(frame->id) != dest) {
        return CAN_ERR_DEST;
    }
    return CAN_OK;
}

CanStatus can_make_id(uint8_t priority, uint8_t type, uint8_t dest, uint16_t *out_id)
{
    if (out_id == NULL) {
        return CAN_ERR_NULL;
    }
    if (priority > CAN_PRIO_DEBUG || type > 0x0Fu || !valid_dest(dest)) {
        return CAN_ERR_ARG;
    }
    *out_id = (uint16_t)(((uint16_t)priority << 8) | ((uint16_t)type << 4) | dest);
    return CAN_OK;
}

CanStatus can_parse_id(uint16_t id, uint8_t *priority, uint8_t *type, uint8_t *dest)
{
    if (priority == NULL || type == NULL || dest == NULL) {
        return CAN_ERR_NULL;
    }
    if (id > CAN_ID_MASK) {
        return CAN_ERR_ID;
    }
    *priority = can_id_priority(id);
    *type = can_id_type(id);
    *dest = can_id_dest(id);
    return CAN_OK;
}

uint8_t can_id_priority(uint16_t id)
{
    return (uint8_t)((id >> 8) & 0x07u);
}

uint8_t can_id_type(uint16_t id)
{
    return (uint8_t)((id >> 4) & 0x0Fu);
}

uint8_t can_id_dest(uint16_t id)
{
    return (uint8_t)(id & 0x0Fu);
}

CanStatus can_encode_heartbeat(const CanHeartbeat *msg, CanFrame *out)
{
    if (msg == NULL || out == NULL) {
        return CAN_ERR_NULL;
    }
    if (!valid_src(msg->src) || !valid_seq(msg->seq) || msg->state > CAN_STATE_SAFE) {
        return CAN_ERR_ARG;
    }

    memset(out, 0, sizeof(*out));
    out->id = CAN_ID_HEARTBEAT;
    out->dlc = CAN_DLC;
    out->data[0] = make_header(msg->src, msg->seq);
    out->data[1] = msg->state;
    out->data[2] = msg->error_code;
    out->data[3] = msg->flags;
    put_u16(&out->data[4], msg->uptime_s);
    out->data[6] = msg->tec;
    out->data[7] = msg->rec;
    return CAN_OK;
}

CanStatus can_decode_heartbeat(const CanFrame *frame, CanHeartbeat *out)
{
    CanStatus status;
    uint8_t src;
    uint8_t seq;

    if (out == NULL) {
        return CAN_ERR_NULL;
    }
    memset(out, 0, sizeof(*out));
    status = check_type_dest(frame, CAN_TYPE_HEARTBEAT, CAN_NODE_BROADCAST);
    if (status != CAN_OK) {
        return status;
    }

    src = (uint8_t)(frame->data[0] & 0x0Fu);
    seq = (uint8_t)(frame->data[0] >> 4);
    if (!valid_src(src) || !valid_seq(seq) || frame->data[1] > CAN_STATE_SAFE) {
        return CAN_ERR_ARG;
    }

    out->src = src;
    out->seq = seq;
    out->state = frame->data[1];
    out->error_code = frame->data[2];
    out->flags = frame->data[3];
    out->uptime_s = get_u16(&frame->data[4]);
    out->tec = frame->data[6];
    out->rec = frame->data[7];
    return CAN_OK;
}

CanStatus can_encode_command(const CanCommand *msg, CanFrame *out)
{
    CanStatus status;
    uint16_t id = 0;

    if (msg == NULL || out == NULL) {
        return CAN_ERR_NULL;
    }
    if (!valid_src(msg->src) || !valid_seq(msg->seq) || !valid_dest(msg->dest)) {
        return CAN_ERR_ARG;
    }

    status = can_make_id(CAN_PRIO_COMMAND, CAN_TYPE_COMMAND, msg->dest, &id);
    if (status != CAN_OK) {
        return status;
    }
    memset(out, 0, sizeof(*out));
    out->id = id;
    out->dlc = CAN_DLC;
    out->data[0] = make_header(msg->src, msg->seq);
    out->data[1] = msg->cmd;
    memcpy(&out->data[2], msg->args, 6);
    return CAN_OK;
}

CanStatus can_decode_command(const CanFrame *frame, CanCommand *out)
{
    CanStatus status;
    uint8_t src;
    uint8_t seq;
    uint8_t dest;

    if (out == NULL) {
        return CAN_ERR_NULL;
    }
    memset(out, 0, sizeof(*out));
    status = check_frame(frame);
    if (status != CAN_OK) {
        return status;
    }
    if (can_id_type(frame->id) != CAN_TYPE_COMMAND) {
        return CAN_ERR_TYPE;
    }
    dest = can_id_dest(frame->id);
    if (!valid_dest(dest)) {
        return CAN_ERR_DEST;
    }

    src = (uint8_t)(frame->data[0] & 0x0Fu);
    seq = (uint8_t)(frame->data[0] >> 4);
    if (!valid_src(src) || !valid_seq(seq)) {
        return CAN_ERR_ARG;
    }

    out->src = src;
    out->dest = dest;
    out->cmd = frame->data[1];
    out->seq = seq;
    memcpy(out->args, &frame->data[2], 6);
    return CAN_OK;
}

CanStatus can_encode_ack(const CanAck *msg, CanFrame *out)
{
    CanStatus status;

    if (msg == NULL || out == NULL) {
        return CAN_ERR_NULL;
    }
    if (!valid_src(msg->src) || !valid_seq(msg->seq) || !valid_dest(msg->dest)
        || msg->result > CAN_RESULT_INTERNAL || msg->data_len > 4u) {
        return CAN_ERR_ARG;
    }

    memset(out, 0, sizeof(*out));
    status = can_make_id(CAN_PRIO_COMMAND, CAN_TYPE_ACK, msg->dest, &out->id);
    if (status != CAN_OK) {
        return status;
    }
    out->dlc = CAN_DLC;
    out->data[0] = make_header(msg->src, msg->seq);
    out->data[1] = msg->cmd;
    out->data[2] = msg->result;
    out->data[3] = msg->data_len;
    memcpy(&out->data[4], msg->data, msg->data_len);
    return CAN_OK;
}

CanStatus can_decode_ack(const CanFrame *frame, CanAck *out)
{
    CanStatus status;
    uint8_t src;
    uint8_t seq;
    uint8_t dest;

    if (out == NULL) {
        return CAN_ERR_NULL;
    }
    memset(out, 0, sizeof(*out));
    status = check_frame(frame);
    if (status != CAN_OK) {
        return status;
    }
    if (can_id_type(frame->id) != CAN_TYPE_ACK) {
        return CAN_ERR_TYPE;
    }
    dest = can_id_dest(frame->id);
    if (!valid_dest(dest)) {
        return CAN_ERR_DEST;
    }

    src = (uint8_t)(frame->data[0] & 0x0Fu);
    seq = (uint8_t)(frame->data[0] >> 4);
    if (!valid_src(src) || !valid_seq(seq)
        || frame->data[2] > CAN_RESULT_INTERNAL || frame->data[3] > 4u) {
        return CAN_ERR_ARG;
    }

    out->src = src;
    out->dest = dest;
    out->cmd = frame->data[1];
    out->seq = seq;
    out->result = frame->data[2];
    out->data_len = frame->data[3];
    memcpy(out->data, &frame->data[4], out->data_len);
    return CAN_OK;
}

CanStatus can_encode_mmwave(const CanMmwaveTarget *msg, CanFrame *out)
{
    if (msg == NULL || out == NULL) {
        return CAN_ERR_NULL;
    }
    if (!valid_src(msg->src) || !valid_seq(msg->seq)
        || msg->sensor_id > 0x0Fu || msg->target_id > 0x0Fu
        || msg->angle_deg < -90 || msg->angle_deg > 90
        || msg->confidence > 100u) {
        return CAN_ERR_ARG;
    }

    memset(out, 0, sizeof(*out));
    out->id = CAN_ID_MMWAVE;
    out->dlc = CAN_DLC;
    out->data[0] = make_header(msg->src, msg->seq);
    out->data[1] = (uint8_t)((msg->sensor_id << 4) | msg->target_id);
    put_u16(&out->data[2], msg->range_mm);
    put_u16(&out->data[4], (uint16_t)msg->velocity_mm_s);
    out->data[6] = (uint8_t)msg->angle_deg;
    out->data[7] = msg->confidence;
    return CAN_OK;
}

CanStatus can_decode_mmwave(const CanFrame *frame, CanMmwaveTarget *out)
{
    CanStatus status;
    uint8_t src;
    uint8_t seq;

    if (out == NULL) {
        return CAN_ERR_NULL;
    }
    memset(out, 0, sizeof(*out));
    status = check_type_dest(frame, CAN_TYPE_MMWAVE, CAN_NODE_JETSON);
    if (status != CAN_OK) {
        return status;
    }

    src = (uint8_t)(frame->data[0] & 0x0Fu);
    seq = (uint8_t)(frame->data[0] >> 4);
    if (!valid_src(src) || !valid_seq(seq)
        || (int8_t)frame->data[6] < -90 || (int8_t)frame->data[6] > 90
        || frame->data[7] > 100u) {
        return CAN_ERR_ARG;
    }

    out->src = src;
    out->seq = seq;
    out->sensor_id = (uint8_t)((frame->data[1] >> 4) & 0x0Fu);
    out->target_id = (uint8_t)(frame->data[1] & 0x0Fu);
    out->range_mm = get_u16(&frame->data[2]);
    out->velocity_mm_s = (int16_t)get_u16(&frame->data[4]);
    out->angle_deg = (int8_t)frame->data[6];
    out->confidence = frame->data[7];
    return CAN_OK;
}

CanStatus can_encode_environment(const CanEnvironment *msg, CanFrame *out)
{
    if (msg == NULL || out == NULL) {
        return CAN_ERR_NULL;
    }
    if (!valid_src(msg->src) || !valid_seq(msg->seq)
        || msg->sensor_id > 0x0Fu || msg->channel > 0x0Fu) {
        return CAN_ERR_ARG;
    }

    memset(out, 0, sizeof(*out));
    out->id = CAN_ID_ENVIRONMENT;
    out->dlc = CAN_DLC;
    out->data[0] = make_header(msg->src, msg->seq);
    out->data[1] = (uint8_t)((msg->sensor_id << 4) | msg->channel);
    put_u16(&out->data[2], (uint16_t)msg->temperature_c_x100);
    put_u16(&out->data[4], msg->humidity_rh_x100);
    put_u16(&out->data[6], msg->acoustic_dba_x10);
    return CAN_OK;
}

CanStatus can_decode_environment(const CanFrame *frame, CanEnvironment *out)
{
    CanStatus status;
    uint8_t src;
    uint8_t seq;

    if (out == NULL) {
        return CAN_ERR_NULL;
    }
    memset(out, 0, sizeof(*out));
    status = check_type_dest(frame, CAN_TYPE_ENVIRONMENT, CAN_NODE_JETSON);
    if (status != CAN_OK) {
        return status;
    }

    src = (uint8_t)(frame->data[0] & 0x0Fu);
    seq = (uint8_t)(frame->data[0] >> 4);
    if (!valid_src(src) || !valid_seq(seq)) {
        return CAN_ERR_ARG;
    }

    out->src = src;
    out->seq = seq;
    out->sensor_id = (uint8_t)((frame->data[1] >> 4) & 0x0Fu);
    out->channel = (uint8_t)(frame->data[1] & 0x0Fu);
    out->temperature_c_x100 = (int16_t)get_u16(&frame->data[2]);
    out->humidity_rh_x100 = get_u16(&frame->data[4]);
    out->acoustic_dba_x10 = get_u16(&frame->data[6]);
    return CAN_OK;
}

CanStatus can_encode_event(const CanEvent *msg, CanFrame *out)
{
    CanStatus status;

    if (msg == NULL || out == NULL) {
        return CAN_ERR_NULL;
    }
    if (!valid_src(msg->src) || !valid_seq(msg->seq) || !valid_dest(msg->dest)) {
        return CAN_ERR_ARG;
    }

    memset(out, 0, sizeof(*out));
    status = can_make_id(CAN_PRIO_STATUS, CAN_TYPE_EVENT, msg->dest, &out->id);
    if (status != CAN_OK) {
        return status;
    }
    out->dlc = CAN_DLC;
    out->data[0] = make_header(msg->src, msg->seq);
    out->data[1] = msg->event_code;
    put_u16(&out->data[2], msg->event_data);
    put_u32(&out->data[4], msg->timestamp_ms);
    return CAN_OK;
}

CanStatus can_decode_event(const CanFrame *frame, CanEvent *out)
{
    CanStatus status;
    uint8_t src;
    uint8_t seq;
    uint8_t dest;

    if (out == NULL) {
        return CAN_ERR_NULL;
    }
    memset(out, 0, sizeof(*out));
    status = check_frame(frame);
    if (status != CAN_OK) {
        return status;
    }
    if (can_id_type(frame->id) != CAN_TYPE_EVENT) {
        return CAN_ERR_TYPE;
    }
    dest = can_id_dest(frame->id);
    if (!valid_dest(dest)) {
        return CAN_ERR_DEST;
    }

    src = (uint8_t)(frame->data[0] & 0x0Fu);
    seq = (uint8_t)(frame->data[0] >> 4);
    if (!valid_src(src) || !valid_seq(seq)) {
        return CAN_ERR_ARG;
    }

    out->src = src;
    out->dest = dest;
    out->seq = seq;
    out->event_code = frame->data[1];
    out->event_data = get_u16(&frame->data[2]);
    out->timestamp_ms = get_u32(&frame->data[4]);
    return CAN_OK;
}

CanStatus can_encode_time_sync(const CanTimeSync *msg, CanFrame *out)
{
    if (msg == NULL || out == NULL) {
        return CAN_ERR_NULL;
    }
    if (!valid_src(msg->src) || !valid_seq(msg->seq) || msg->sub_ms > 999u) {
        return CAN_ERR_ARG;
    }

    memset(out, 0, sizeof(*out));
    out->id = CAN_ID_TIME_SYNC;
    out->dlc = CAN_DLC;
    out->data[0] = make_header(msg->src, msg->seq);
    out->data[1] = msg->flags;
    put_u32(&out->data[2], msg->unix_ms);
    put_u16(&out->data[6], msg->sub_ms);
    return CAN_OK;
}

CanStatus can_decode_time_sync(const CanFrame *frame, CanTimeSync *out)
{
    CanStatus status;
    uint8_t src;
    uint8_t seq;

    if (out == NULL) {
        return CAN_ERR_NULL;
    }
    memset(out, 0, sizeof(*out));
    status = check_type_dest(frame, CAN_TYPE_TIME_SYNC, CAN_NODE_BROADCAST);
    if (status != CAN_OK) {
        return status;
    }

    src = (uint8_t)(frame->data[0] & 0x0Fu);
    seq = (uint8_t)(frame->data[0] >> 4);
    if (!valid_src(src) || !valid_seq(seq) || get_u16(&frame->data[6]) > 999u) {
        return CAN_ERR_ARG;
    }

    out->src = src;
    out->seq = seq;
    out->flags = frame->data[1];
    out->unix_ms = get_u32(&frame->data[2]);
    out->sub_ms = get_u16(&frame->data[6]);
    return CAN_OK;
}

uint8_t can_seq_next(CanSeqCounter *counter)
{
    uint8_t value;

    if (counter == NULL) {
        return 0u;
    }
    value = (uint8_t)(counter->next & 0x0Fu);
    counter->next = (uint8_t)((value + 1u) & 0x0Fu);
    return value;
}
