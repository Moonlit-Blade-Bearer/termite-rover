/*
 * can_node state machine host tests (no HAL/RTOS).
 */
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "can_node.h"
#include "can_protocol.h"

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

static CanFrame make_command(uint8_t dest, uint8_t cmd, uint8_t seq,
                             const uint8_t args[6])
{
    CanCommand command;
    CanFrame frame;

    memset(&command, 0, sizeof(command));
    command.src = CAN_NODE_JETSON;
    command.dest = dest;
    command.cmd = cmd;
    command.seq = seq;
    if(args != NULL) {
        memcpy(command.args, args, 6);
    }
    CHECK(can_encode_command(&command, &frame) == CAN_OK);
    return frame;
}

static CanAck decode_ack(const CanFrame *frame)
{
    CanAck ack;
    memset(&ack, 0, sizeof(ack));
    CHECK(can_decode_ack(frame, &ack) == CAN_OK);
    return ack;
}

static void expect_data(const char *name, const CanFrame *frame,
                        const uint8_t expected[CAN_DLC])
{
    if(memcmp(frame->data, expected, CAN_DLC) != 0) {
        int i;
        printf("FAIL %s data:", name);
        for(i = 0; i < (int)CAN_DLC; ++i) {
            printf(" %02X", frame->data[i]);
        }
        printf("\n");
        failures++;
    }
}

static void test_init_and_tick(void)
{
    CanNode node;

    CHECK(can_node_init(NULL, CAN_NODE_RRC, 0) == CAN_ERR_ARG);
    CHECK(can_node_init(&node, 0, 0) == CAN_ERR_ARG);
    CHECK(can_node_init(&node, CAN_NODE_BROADCAST, 0) == CAN_ERR_ARG);

    CHECK(can_node_init(&node, CAN_NODE_RRC, 1000) == CAN_OK);
    CHECK_EQ(node.state, CAN_STATE_BOOT);
    CHECK_EQ(node.report_period_ms, CAN_NODE_DEFAULT_REPORT_MS);

    can_node_tick(&node, 1099);
    CHECK_EQ(node.state, CAN_STATE_BOOT);
    can_node_tick(&node, 1100);
    CHECK_EQ(node.state, CAN_STATE_OK);
    CHECK_EQ(node.uptime_s, 0);
    can_node_tick(&node, 3100);
    CHECK_EQ(node.uptime_s, 2);
}

static void test_heartbeat(void)
{
    CanNode node;
    CanFrame frame;
    CanHeartbeat heartbeat;

    CHECK(can_node_init(&node, CAN_NODE_RRC, 0) == CAN_OK);
    can_node_tick(&node, CAN_NODE_BOOT_MS);
    node.tec = 3;
    node.rec = 4;
    node.flags = CAN_FLAG_ERROR_PASSIVE;
    node.error_code = CAN_ERROR_CAN_ERROR_PASSIVE;

    CHECK(can_node_heartbeat(&node, &frame) == CAN_OK);
    CHECK_EQ(frame.id, CAN_ID_HEARTBEAT);
    CHECK_EQ(frame.dlc, CAN_DLC);
    {
        const uint8_t expected[CAN_DLC] = {0x02, 0x01, 0x02, 0x02, 0x00, 0x00, 0x03, 0x04};
        expect_data("heartbeat", &frame, expected);
    }
    CHECK(can_decode_heartbeat(&frame, &heartbeat) == CAN_OK);
    CHECK_EQ(heartbeat.src, CAN_NODE_RRC);
    CHECK_EQ(heartbeat.seq, 0);
    CHECK_EQ(heartbeat.state, CAN_STATE_OK);
    CHECK_EQ(heartbeat.error_code, CAN_ERROR_CAN_ERROR_PASSIVE);
    CHECK_EQ(heartbeat.flags, CAN_FLAG_ERROR_PASSIVE);
    CHECK_EQ(heartbeat.tec, 3);
    CHECK_EQ(heartbeat.rec, 4);

    CHECK(can_node_heartbeat(&node, &frame) == CAN_OK);
    CHECK(can_decode_heartbeat(&frame, &heartbeat) == CAN_OK);
    CHECK_EQ(heartbeat.seq, 1);
}

static void test_ping_and_foreign_frames(void)
{
    CanNode node;
    CanFrame command;
    CanFrame ack_frame;
    CanHeartbeat heartbeat;
    CanAck ack;

    CHECK(can_node_init(&node, CAN_NODE_RRC, 0) == CAN_OK);
    can_node_tick(&node, CAN_NODE_BOOT_MS);

    command = make_command(CAN_NODE_RRC, CAN_CMD_PING, 7, NULL);
    CHECK(can_node_handle_command(&node, &command, &ack_frame) == 1);
    CHECK_EQ(ack_frame.id, 0x241);
    {
        const uint8_t expected[CAN_DLC] = {0x72, 0x01, 0x00, 0x04, 0x00, 0x00, 0x00, 0x01};
        expect_data("ping_ack", &ack_frame, expected);
    }
    ack = decode_ack(&ack_frame);
    CHECK_EQ(ack.src, CAN_NODE_RRC);
    CHECK_EQ(ack.dest, CAN_NODE_JETSON);
    CHECK_EQ(ack.cmd, CAN_CMD_PING);
    CHECK_EQ(ack.seq, 7);
    CHECK_EQ(ack.result, CAN_RESULT_OK);
    CHECK_EQ(ack.data_len, 4);
    CHECK_EQ(ack.data[0], 0);
    CHECK_EQ(ack.data[1], 0);
    CHECK_EQ(ack.data[2], 0);
    CHECK_EQ(ack.data[3], 1);

    /* 非命令帧 / 别的目标 / 非 Jetson 源都不应答 */
    memset(&heartbeat, 0, sizeof(heartbeat));
    heartbeat.src = CAN_NODE_JETSON;
    CHECK(can_encode_heartbeat(&heartbeat, &command) == CAN_OK);
    CHECK_EQ(can_node_handle_command(&node, &command, &ack_frame), 0);

    command = make_command(CAN_NODE_SENSOR, CAN_CMD_PING, 1, NULL);
    CHECK_EQ(can_node_handle_command(&node, &command, &ack_frame), 0);

    command = make_command(CAN_NODE_RRC, CAN_CMD_PING, 1, NULL);
    command.data[0] = (uint8_t)((1u << 4) | CAN_NODE_SENSOR);
    CHECK_EQ(can_node_handle_command(&node, &command, &ack_frame), 0);

    /* 广播命令仍应答 */
    command = make_command(CAN_NODE_BROADCAST, CAN_CMD_PING, 2, NULL);
    CHECK_EQ(can_node_handle_command(&node, &command, &ack_frame), 1);
    ack = decode_ack(&ack_frame);
    CHECK_EQ(ack.seq, 2);
}

static void test_boot_restrictions_and_unknown(void)
{
    CanNode node;
    CanFrame command;
    CanFrame ack_frame;
    CanAck ack;
    uint8_t args[6] = {0};

    CHECK(can_node_init(&node, CAN_NODE_RRC, 0) == CAN_OK);

    command = make_command(CAN_NODE_RRC, CAN_CMD_SET_REPORT_PERIOD, 1, args);
    CHECK(can_node_handle_command(&node, &command, &ack_frame) == 1);
    ack = decode_ack(&ack_frame);
    CHECK_EQ(ack.result, CAN_RESULT_REJECTED);

    command = make_command(CAN_NODE_RRC, CAN_CMD_PING, 2, NULL);
    CHECK(can_node_handle_command(&node, &command, &ack_frame) == 1);
    ack = decode_ack(&ack_frame);
    CHECK_EQ(ack.result, CAN_RESULT_OK);

    can_node_tick(&node, CAN_NODE_BOOT_MS);
    command = make_command(CAN_NODE_RRC, 0x7F, 3, NULL);
    CHECK(can_node_handle_command(&node, &command, &ack_frame) == 1);
    ack = decode_ack(&ack_frame);
    CHECK_EQ(ack.result, CAN_RESULT_UNKNOWN_CMD);
}

static void test_report_period_and_params(void)
{
    CanNode node;
    CanFrame command;
    CanFrame ack_frame;
    CanAck ack;
    uint8_t args[6];

    CHECK(can_node_init(&node, CAN_NODE_RRC, 0) == CAN_OK);
    can_node_tick(&node, CAN_NODE_BOOT_MS);

    memset(args, 0, sizeof(args));
    args[0] = 250;
    args[1] = 0;
    command = make_command(CAN_NODE_RRC, CAN_CMD_SET_REPORT_PERIOD, 1, args);
    CHECK(can_node_handle_command(&node, &command, &ack_frame) == 1);
    ack = decode_ack(&ack_frame);
    CHECK_EQ(ack.result, CAN_RESULT_OK);
    CHECK_EQ(node.report_period_ms, 250);

    memset(args, 0, sizeof(args));
    args[0] = (uint8_t)(CAN_PARAM_REPORT_PERIOD & 0xFFu);
    args[1] = (uint8_t)(CAN_PARAM_REPORT_PERIOD >> 8);
    command = make_command(CAN_NODE_RRC, CAN_CMD_GET_PARAM, 2, args);
    CHECK(can_node_handle_command(&node, &command, &ack_frame) == 1);
    ack = decode_ack(&ack_frame);
    CHECK_EQ(ack.result, CAN_RESULT_OK);
    CHECK_EQ(ack.data_len, 4);
    CHECK_EQ(ack.data[0], 250);
    CHECK_EQ(ack.data[1], 0);

    memset(args, 0, sizeof(args));
    args[0] = 0;
    args[1] = 0;
    command = make_command(CAN_NODE_RRC, CAN_CMD_SET_REPORT_PERIOD, 3, args);
    CHECK(can_node_handle_command(&node, &command, &ack_frame) == 1);
    ack = decode_ack(&ack_frame);
    CHECK_EQ(ack.result, CAN_RESULT_BAD_ARG);

    memset(args, 0, sizeof(args));
    args[0] = (uint8_t)(CAN_PARAM_FW_VERSION & 0xFFu);
    args[1] = (uint8_t)(CAN_PARAM_FW_VERSION >> 8);
    command = make_command(CAN_NODE_RRC, CAN_CMD_GET_PARAM, 4, args);
    CHECK(can_node_handle_command(&node, &command, &ack_frame) == 1);
    ack = decode_ack(&ack_frame);
    CHECK_EQ(ack.result, CAN_RESULT_OK);
    CHECK_EQ(ack.data[3], 1);

    /* 只读参数写入应拒绝 */
    args[0] = (uint8_t)(CAN_PARAM_FW_VERSION & 0xFFu);
    args[1] = (uint8_t)(CAN_PARAM_FW_VERSION >> 8);
    args[2] = 1;
    args[3] = 0;
    args[4] = 0;
    args[5] = 0;
    command = make_command(CAN_NODE_RRC, CAN_CMD_SET_PARAM, 5, args);
    CHECK(can_node_handle_command(&node, &command, &ack_frame) == 1);
    ack = decode_ack(&ack_frame);
    CHECK_EQ(ack.result, CAN_RESULT_BAD_ARG);
}

static void test_sensor_mask_and_clear(void)
{
    CanNode node;
    CanFrame command;
    CanFrame ack_frame;
    CanAck ack;
    uint8_t args[6];

    CHECK(can_node_init(&node, CAN_NODE_RRC, 0) == CAN_OK);
    can_node_tick(&node, CAN_NODE_BOOT_MS);

    memset(args, 0, sizeof(args));
    args[0] = 3;
    command = make_command(CAN_NODE_RRC, CAN_CMD_SENSOR_START, 1, args);
    CHECK(can_node_handle_command(&node, &command, &ack_frame) == 1);
    ack = decode_ack(&ack_frame);
    CHECK_EQ(ack.result, CAN_RESULT_OK);
    CHECK_EQ(node.sensor_enable_mask, 0x0008);

    args[0] = (uint8_t)(CAN_PARAM_SENSOR_ENABLE & 0xFFu);
    args[1] = (uint8_t)(CAN_PARAM_SENSOR_ENABLE >> 8);
    command = make_command(CAN_NODE_RRC, CAN_CMD_GET_PARAM, 2, args);
    CHECK(can_node_handle_command(&node, &command, &ack_frame) == 1);
    ack = decode_ack(&ack_frame);
    CHECK_EQ(ack.data[0], 0x08);

    args[0] = 3;
    command = make_command(CAN_NODE_RRC, CAN_CMD_SENSOR_STOP, 3, args);
    CHECK(can_node_handle_command(&node, &command, &ack_frame) == 1);
    CHECK_EQ(node.sensor_enable_mask, 0);

    memset(args, 0, sizeof(args));
    args[0] = (uint8_t)(CAN_PARAM_SENSOR_ENABLE & 0xFFu);
    args[1] = (uint8_t)(CAN_PARAM_SENSOR_ENABLE >> 8);
    args[2] = 0x34;
    args[3] = 0x12;
    command = make_command(CAN_NODE_RRC, CAN_CMD_SET_PARAM, 4, args);
    CHECK(can_node_handle_command(&node, &command, &ack_frame) == 1);
    ack = decode_ack(&ack_frame);
    CHECK_EQ(ack.result, CAN_RESULT_OK);
    CHECK_EQ(node.sensor_enable_mask, 0x1234);

    node.state = CAN_STATE_ERROR;
    node.error_code = CAN_ERROR_CAN_BUS_OFF;
    node.flags = CAN_FLAG_BUS_OFF;
    command = make_command(CAN_NODE_RRC, CAN_CMD_CLEAR_ERROR, 5, NULL);
    CHECK(can_node_handle_command(&node, &command, &ack_frame) == 1);
    ack = decode_ack(&ack_frame);
    CHECK_EQ(ack.result, CAN_RESULT_OK);
    CHECK_EQ(node.error_code, 0);
    CHECK_EQ(node.flags, 0);
    CHECK_EQ(node.state, CAN_STATE_OK);
}

static void test_events_and_seq_wrap(void)
{
    CanNode node;
    CanFrame frame;
    CanEvent event;
    CanHeartbeat heartbeat;
    int i;

    CHECK(can_node_init(&node, CAN_NODE_RRC, 0) == CAN_OK);
    CHECK(can_node_event(&node, CAN_EVENT_NODE_ONLINE, CAN_NODE_RRC, 1234, &frame) == CAN_OK);
    CHECK_EQ(frame.id, CAN_ID_EVENT_BROADCAST);
    CHECK(can_decode_event(&frame, &event) == CAN_OK);
    CHECK_EQ(event.src, CAN_NODE_RRC);
    CHECK_EQ(event.dest, CAN_NODE_BROADCAST);
    CHECK_EQ(event.event_code, CAN_EVENT_NODE_ONLINE);
    CHECK_EQ(event.event_data, CAN_NODE_RRC);
    CHECK_EQ(event.timestamp_ms, 1234);
    CHECK_EQ(event.seq, 0);

    for(i = 0; i < 16; ++i) {
        CHECK(can_node_heartbeat(&node, &frame) == CAN_OK);
    }
    CHECK(can_node_heartbeat(&node, &frame) == CAN_OK);
    CHECK(can_decode_heartbeat(&frame, &heartbeat) == CAN_OK);
    CHECK_EQ(heartbeat.seq, 1);
}

static void test_invalid_sensor_id(void)
{
    CanNode node;
    CanFrame command;
    CanFrame ack_frame;
    CanAck ack;
    uint8_t args[6] = {0};

    CHECK(can_node_init(&node, CAN_NODE_RRC, 0) == CAN_OK);
    can_node_tick(&node, CAN_NODE_BOOT_MS);
    args[0] = 0x10;
    command = make_command(CAN_NODE_RRC, CAN_CMD_SENSOR_START, 1, args);
    CHECK(can_node_handle_command(&node, &command, &ack_frame) == 1);
    ack = decode_ack(&ack_frame);
    CHECK_EQ(ack.result, CAN_RESULT_BAD_ARG);
}

int main(void)
{
    test_init_and_tick();
    test_heartbeat();
    test_ping_and_foreign_frames();
    test_boot_restrictions_and_unknown();
    test_report_period_and_params();
    test_sensor_mask_and_clear();
    test_events_and_seq_wrap();
    test_invalid_sensor_id();

    if(failures) {
        printf("FAIL: %d assertion(s)\n", failures);
        return 1;
    }
    printf("PASS: can_node (8 groups)\n");
    return 0;
}
