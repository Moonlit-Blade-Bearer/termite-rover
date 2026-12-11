/*
 * CAN protocol v1.0 host tests.
 *
 * Pure C, no HAL/RTOS. Known byte vectors are the same as
 * ros2_ws/src/termite_bringup/test/test_can_protocol.py.
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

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

static void expect_data(const char *name, const CanFrame *frame,
                        const uint8_t expected[CAN_DLC])
{
    if(memcmp(frame->data, expected, CAN_DLC) != 0) {
        int i;
        printf("FAIL %s data:", name);
        for(i = 0; i < (int)CAN_DLC; ++i) {
            printf(" %02X", frame->data[i]);
        }
        printf(" expected:");
        for(i = 0; i < (int)CAN_DLC; ++i) {
            printf(" %02X", expected[i]);
        }
        printf("\n");
        failures++;
    }
}

static void expect_frame(const char *name, const CanFrame *frame,
                         uint16_t id, const uint8_t expected[CAN_DLC])
{
    CHECK_EQ(frame->id, id);
    CHECK_EQ(frame->dlc, CAN_DLC);
    expect_data(name, frame, expected);
}

static void test_id_layout(void)
{
    uint16_t id = 0;
    uint8_t priority = 0;
    uint8_t type = 0;
    uint8_t dest = 0;

    CHECK_EQ(can_make_id(CAN_PRIO_STATUS, CAN_TYPE_HEARTBEAT,
                         CAN_NODE_BROADCAST, &id), CAN_OK);
    CHECK_EQ(id, CAN_ID_HEARTBEAT);

    CHECK_EQ(can_make_id(CAN_PRIO_COMMAND, CAN_TYPE_COMMAND, CAN_NODE_RRC,
                         &id), CAN_OK);
    CHECK_EQ(id, 0x232);

    CHECK_EQ(can_make_id(CAN_PRIO_COMMAND, CAN_TYPE_ACK, CAN_NODE_JETSON,
                         &id), CAN_OK);
    CHECK_EQ(id, 0x241);

    CHECK_EQ(can_make_id(CAN_PRIO_SENSOR_FAST, CAN_TYPE_MMWAVE,
                         CAN_NODE_JETSON, &id), CAN_OK);
    CHECK_EQ(id, 0x311);

    CHECK_EQ(can_make_id(CAN_PRIO_SENSOR_NORMAL, CAN_TYPE_ENVIRONMENT,
                         CAN_NODE_JETSON, &id), CAN_OK);
    CHECK_EQ(id, 0x421);

    CHECK_EQ(can_make_id(CAN_PRIO_STATUS, CAN_TYPE_EVENT,
                         CAN_NODE_BROADCAST, &id), CAN_OK);
    CHECK_EQ(id, 0x15F);

    CHECK_EQ(can_make_id(CAN_PRIO_CONFIG, CAN_TYPE_TIME_SYNC,
                         CAN_NODE_BROADCAST, &id), CAN_OK);
    CHECK_EQ(id, 0x57F);

    CHECK_EQ(can_parse_id(0x232, &priority, &type, &dest), CAN_OK);
    CHECK_EQ(priority, CAN_PRIO_COMMAND);
    CHECK_EQ(type, CAN_TYPE_COMMAND);
    CHECK_EQ(dest, CAN_NODE_RRC);

    CHECK_EQ(can_id_priority(0x311), CAN_PRIO_SENSOR_FAST);
    CHECK_EQ(can_id_type(0x311), CAN_TYPE_MMWAVE);
    CHECK_EQ(can_id_dest(0x311), CAN_NODE_JETSON);

    CHECK_EQ(can_make_id(8, 0, CAN_NODE_JETSON, &id), CAN_ERR_ARG);
    CHECK_EQ(can_make_id(0, 0x10, CAN_NODE_JETSON, &id), CAN_ERR_ARG);
    CHECK_EQ(can_make_id(0, 0, 0, &id), CAN_ERR_ARG);
    CHECK_EQ(can_make_id(0, 0, 0x10, &id), CAN_ERR_ARG);
    CHECK_EQ(can_make_id(0, 0, CAN_NODE_JETSON, NULL), CAN_ERR_NULL);
    CHECK_EQ(can_parse_id(0x800, &priority, &type, &dest), CAN_ERR_ID);
    CHECK_EQ(can_parse_id(0x100, NULL, &type, &dest), CAN_ERR_NULL);
}

static void test_heartbeat(void)
{
    static const uint8_t expected[CAN_DLC] = {
        0x32, 0x01, 0x00, 0x00, 0x34, 0x12, 0x05, 0x06
    };
    CanHeartbeat hb;
    CanHeartbeat out;
    CanFrame frame;
    CanFrame bad;

    memset(&hb, 0, sizeof(hb));
    hb.src = CAN_NODE_RRC;
    hb.seq = 3;
    hb.state = CAN_STATE_OK;
    hb.uptime_s = 0x1234;
    hb.tec = 5;
    hb.rec = 6;

    CHECK_EQ(can_encode_heartbeat(&hb, &frame), CAN_OK);
    expect_frame("heartbeat", &frame, CAN_ID_HEARTBEAT, expected);

    memset(&out, 0, sizeof(out));
    CHECK_EQ(can_decode_heartbeat(&frame, &out), CAN_OK);
    CHECK_EQ(out.src, CAN_NODE_RRC);
    CHECK_EQ(out.seq, 3);
    CHECK_EQ(out.state, CAN_STATE_OK);
    CHECK_EQ(out.error_code, 0);
    CHECK_EQ(out.flags, 0);
    CHECK_EQ(out.uptime_s, 0x1234);
    CHECK_EQ(out.tec, 5);
    CHECK_EQ(out.rec, 6);

    hb.state = 5;
    CHECK_EQ(can_encode_heartbeat(&hb, &frame), CAN_ERR_ARG);
    hb.state = CAN_STATE_OK;
    hb.src = 0;
    CHECK_EQ(can_encode_heartbeat(&hb, &frame), CAN_ERR_ARG);

    hb.src = CAN_NODE_RRC;
    CHECK_EQ(can_encode_heartbeat(&hb, &frame), CAN_OK);
    bad = frame;
    bad.id = 0x101; /* dest = Jetson, heartbeat must be broadcast */
    CHECK_EQ(can_decode_heartbeat(&bad, &out), CAN_ERR_DEST);
    bad = frame;
    bad.dlc = 7;
    CHECK_EQ(can_decode_heartbeat(&bad, &out), CAN_ERR_DLC);
    bad = frame;
    bad.data[0] = 0x30; /* src = 0 */
    CHECK_EQ(can_decode_heartbeat(&bad, &out), CAN_ERR_ARG);

    CHECK_EQ(can_encode_heartbeat(NULL, &frame), CAN_ERR_NULL);
    CHECK_EQ(can_encode_heartbeat(&hb, NULL), CAN_ERR_NULL);
    CHECK_EQ(can_decode_heartbeat(NULL, &out), CAN_ERR_NULL);
    CHECK_EQ(can_decode_heartbeat(&frame, NULL), CAN_ERR_NULL);
}

static void test_command(void)
{
    static const uint8_t expected[CAN_DLC] = {
        0x01, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
    };
    CanCommand cmd;
    CanCommand out;
    CanFrame frame;
    CanFrame bad;

    memset(&cmd, 0, sizeof(cmd));
    cmd.src = CAN_NODE_JETSON;
    cmd.dest = CAN_NODE_RRC;
    cmd.cmd = CAN_CMD_PING;
    cmd.seq = 0;

    CHECK_EQ(can_encode_command(&cmd, &frame), CAN_OK);
    expect_frame("command ping", &frame, 0x232, expected);

    memset(&out, 0, sizeof(out));
    CHECK_EQ(can_decode_command(&frame, &out), CAN_OK);
    CHECK_EQ(out.src, CAN_NODE_JETSON);
    CHECK_EQ(out.dest, CAN_NODE_RRC);
    CHECK_EQ(out.cmd, CAN_CMD_PING);
    CHECK_EQ(out.seq, 0);
    CHECK_EQ(out.args[0], 0);

    cmd.dest = 0;
    CHECK_EQ(can_encode_command(&cmd, &frame), CAN_ERR_ARG);
    cmd.dest = CAN_NODE_RRC;
    cmd.src = 0;
    CHECK_EQ(can_encode_command(&cmd, &frame), CAN_ERR_ARG);
    cmd.src = CAN_NODE_JETSON;
    cmd.seq = 16;
    CHECK_EQ(can_encode_command(&cmd, &frame), CAN_ERR_ARG);

    cmd.seq = 0;
    CHECK_EQ(can_encode_command(&cmd, &frame), CAN_OK);
    bad = frame;
    bad.id = CAN_ID_HEARTBEAT;
    CHECK_EQ(can_decode_command(&bad, &out), CAN_ERR_TYPE);
    bad = frame;
    bad.id = 0x230; /* dest = 0 */
    CHECK_EQ(can_decode_command(&bad, &out), CAN_ERR_DEST);
}

static void test_ack(void)
{
    static const uint8_t expected[CAN_DLC] = {
        0x02, 0x01, 0x00, 0x04, 0x01, 0x02, 0x03, 0x04
    };
    CanAck ack;
    CanAck out;
    CanFrame frame;

    memset(&ack, 0, sizeof(ack));
    ack.src = CAN_NODE_RRC;
    ack.dest = CAN_NODE_JETSON;
    ack.cmd = CAN_CMD_PING;
    ack.seq = 0;
    ack.result = CAN_RESULT_OK;
    ack.data_len = 4;
    ack.data[0] = 1;
    ack.data[1] = 2;
    ack.data[2] = 3;
    ack.data[3] = 4;

    CHECK_EQ(can_encode_ack(&ack, &frame), CAN_OK);
    expect_frame("ack", &frame, 0x241, expected);

    memset(&out, 0, sizeof(out));
    CHECK_EQ(can_decode_ack(&frame, &out), CAN_OK);
    CHECK_EQ(out.src, CAN_NODE_RRC);
    CHECK_EQ(out.dest, CAN_NODE_JETSON);
    CHECK_EQ(out.cmd, CAN_CMD_PING);
    CHECK_EQ(out.seq, 0);
    CHECK_EQ(out.result, CAN_RESULT_OK);
    CHECK_EQ(out.data_len, 4);
    CHECK_EQ(out.data[0], 1);
    CHECK_EQ(out.data[3], 4);

    ack.data_len = 5;
    CHECK_EQ(can_encode_ack(&ack, &frame), CAN_ERR_ARG);
    ack.data_len = 4;
    ack.result = 8;
    CHECK_EQ(can_encode_ack(&ack, &frame), CAN_ERR_ARG);

    ack.result = CAN_RESULT_OK;
    CHECK_EQ(can_encode_ack(&ack, &frame), CAN_OK);
    frame.data[3] = 5;
    CHECK_EQ(can_decode_ack(&frame, &out), CAN_ERR_ARG);
}

static void test_mmwave(void)
{
    static const uint8_t expected[CAN_DLC] = {
        0x43, 0x12, 0xD2, 0x04, 0xC8, 0xFF, 0xF4, 0x57
    };
    CanMmwaveTarget target;
    CanMmwaveTarget out;
    CanFrame frame;
    CanFrame bad;

    memset(&target, 0, sizeof(target));
    target.src = CAN_NODE_SENSOR;
    target.seq = 4;
    target.sensor_id = 1;
    target.target_id = 2;
    target.range_mm = 1234;
    target.velocity_mm_s = -56;
    target.angle_deg = -12;
    target.confidence = 87;

    CHECK_EQ(can_encode_mmwave(&target, &frame), CAN_OK);
    expect_frame("mmwave", &frame, 0x311, expected);

    memset(&out, 0, sizeof(out));
    CHECK_EQ(can_decode_mmwave(&frame, &out), CAN_OK);
    CHECK_EQ(out.src, CAN_NODE_SENSOR);
    CHECK_EQ(out.seq, 4);
    CHECK_EQ(out.sensor_id, 1);
    CHECK_EQ(out.target_id, 2);
    CHECK_EQ(out.range_mm, 1234);
    CHECK_EQ(out.velocity_mm_s, -56);
    CHECK_EQ(out.angle_deg, -12);
    CHECK_EQ(out.confidence, 87);

    target.angle_deg = 91;
    CHECK_EQ(can_encode_mmwave(&target, &frame), CAN_ERR_ARG);
    target.angle_deg = 0;
    target.confidence = 101;
    CHECK_EQ(can_encode_mmwave(&target, &frame), CAN_ERR_ARG);
    target.confidence = 0;
    target.sensor_id = 16;
    CHECK_EQ(can_encode_mmwave(&target, &frame), CAN_ERR_ARG);

    target.sensor_id = 1;
    CHECK_EQ(can_encode_mmwave(&target, &frame), CAN_OK);
    bad = frame;
    bad.id = 0x312; /* dest = RRC, mmwave must go to Jetson */
    CHECK_EQ(can_decode_mmwave(&bad, &out), CAN_ERR_DEST);
    bad = frame;
    bad.data[6] = 91;
    CHECK_EQ(can_decode_mmwave(&bad, &out), CAN_ERR_ARG);
}

static void test_environment(void)
{
    static const uint8_t expected[CAN_DLC] = {
        0x53, 0x12, 0x2E, 0xFB, 0xD7, 0x11, 0x59, 0x01
    };
    CanEnvironment env;
    CanEnvironment out;
    CanFrame frame;

    memset(&env, 0, sizeof(env));
    env.src = CAN_NODE_SENSOR;
    env.seq = 5;
    env.sensor_id = 1;
    env.channel = 2;
    env.temperature_c_x100 = -1234;
    env.humidity_rh_x100 = 4567;
    env.acoustic_dba_x10 = 345;

    CHECK_EQ(can_encode_environment(&env, &frame), CAN_OK);
    expect_frame("environment", &frame, 0x421, expected);

    memset(&out, 0, sizeof(out));
    CHECK_EQ(can_decode_environment(&frame, &out), CAN_OK);
    CHECK_EQ(out.src, CAN_NODE_SENSOR);
    CHECK_EQ(out.seq, 5);
    CHECK_EQ(out.sensor_id, 1);
    CHECK_EQ(out.channel, 2);
    CHECK_EQ(out.temperature_c_x100, -1234);
    CHECK_EQ(out.humidity_rh_x100, 4567);
    CHECK_EQ(out.acoustic_dba_x10, 345);

    env.sensor_id = 16;
    CHECK_EQ(can_encode_environment(&env, &frame), CAN_ERR_ARG);
    env.sensor_id = 0;
    env.channel = 16;
    CHECK_EQ(can_encode_environment(&env, &frame), CAN_ERR_ARG);
}

static void test_event(void)
{
    static const uint8_t expected[CAN_DLC] = {
        0x62, 0x05, 0x34, 0x12, 0x78, 0x56, 0x34, 0x12
    };
    CanEvent event;
    CanEvent out;
    CanFrame frame;

    memset(&event, 0, sizeof(event));
    event.src = CAN_NODE_RRC;
    event.dest = CAN_NODE_JETSON;
    event.seq = 6;
    event.event_code = CAN_EVENT_CAN_BUS_OFF;
    event.event_data = 0x1234;
    event.timestamp_ms = 0x12345678u;

    CHECK_EQ(can_encode_event(&event, &frame), CAN_OK);
    expect_frame("event to Jetson", &frame, 0x151, expected);

    memset(&out, 0, sizeof(out));
    CHECK_EQ(can_decode_event(&frame, &out), CAN_OK);
    CHECK_EQ(out.src, CAN_NODE_RRC);
    CHECK_EQ(out.dest, CAN_NODE_JETSON);
    CHECK_EQ(out.seq, 6);
    CHECK_EQ(out.event_code, CAN_EVENT_CAN_BUS_OFF);
    CHECK_EQ(out.event_data, 0x1234);
    CHECK_EQ(out.timestamp_ms, 0x12345678u);

    event.dest = CAN_NODE_BROADCAST;
    CHECK_EQ(can_encode_event(&event, &frame), CAN_OK);
    expect_frame("event broadcast", &frame, 0x15F, expected);
    CHECK_EQ(can_decode_event(&frame, &out), CAN_OK);
    CHECK_EQ(out.dest, CAN_NODE_BROADCAST);

    event.dest = 0;
    CHECK_EQ(can_encode_event(&event, &frame), CAN_ERR_ARG);
}

static void test_time_sync(void)
{
    static const uint8_t expected[CAN_DLC] = {
        0x71, 0x01, 0x78, 0x56, 0x34, 0x12, 0xE7, 0x03
    };
    CanTimeSync ts;
    CanTimeSync out;
    CanFrame frame;
    CanFrame bad;

    memset(&ts, 0, sizeof(ts));
    ts.src = CAN_NODE_JETSON;
    ts.seq = 7;
    ts.flags = 1;
    ts.unix_ms = 0x12345678u;
    ts.sub_ms = 999;

    CHECK_EQ(can_encode_time_sync(&ts, &frame), CAN_OK);
    expect_frame("time sync", &frame, 0x57F, expected);

    memset(&out, 0, sizeof(out));
    CHECK_EQ(can_decode_time_sync(&frame, &out), CAN_OK);
    CHECK_EQ(out.src, CAN_NODE_JETSON);
    CHECK_EQ(out.seq, 7);
    CHECK_EQ(out.flags, 1);
    CHECK_EQ(out.unix_ms, 0x12345678u);
    CHECK_EQ(out.sub_ms, 999);

    ts.sub_ms = 1000;
    CHECK_EQ(can_encode_time_sync(&ts, &frame), CAN_ERR_ARG);

    ts.sub_ms = 0;
    CHECK_EQ(can_encode_time_sync(&ts, &frame), CAN_OK);
    bad = frame;
    bad.id = 0x571; /* dest = Jetson, must be broadcast */
    CHECK_EQ(can_decode_time_sync(&bad, &out), CAN_ERR_DEST);
    bad = frame;
    bad.data[6] = 0xE8;
    bad.data[7] = 0x03; /* 1000 ms */
    CHECK_EQ(can_decode_time_sync(&bad, &out), CAN_ERR_ARG);
}

static void test_seq_counter(void)
{
    CanSeqCounter counter;
    unsigned i;

    counter.next = 0;
    for(i = 0; i < 18; ++i) {
        CHECK_EQ(can_seq_next(&counter), i % 16u);
    }
    CHECK_EQ(can_seq_next(NULL), 0);
}

static void test_frame_validation(void)
{
    CanFrame frame;
    CanHeartbeat hb;

    memset(&frame, 0, sizeof(frame));
    frame.id = 0x800;
    frame.dlc = CAN_DLC;
    memset(&hb, 0, sizeof(hb));
    CHECK_EQ(can_decode_heartbeat(&frame, &hb), CAN_ERR_ID);

    frame.id = CAN_ID_HEARTBEAT;
    frame.dlc = 7;
    CHECK_EQ(can_decode_heartbeat(&frame, &hb), CAN_ERR_DLC);
}

/* ---------------- 随机帧解码 fuzz ---------------- */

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
    CanFrame frame;
    CanHeartbeat heartbeat;
    CanCommand command;
    CanAck ack;
    CanMmwaveTarget mmwave;
    CanEnvironment environment;
    CanEvent event;
    CanTimeSync time_sync;
    unsigned i;

    for(i = 0; i < iterations; ++i) {
        size_t j;

        frame.id = (uint16_t)(rng_next() & 0x7FFu);
        if((rng_next() & 0x0Fu) == 0u) {
            frame.id = (uint16_t)(rng_next() & 0xFFFFu);
        }
        frame.dlc = (uint8_t)(rng_next() % 9u);
        for(j = 0; j < CAN_DLC; ++j) {
            frame.data[j] = (uint8_t)rng_next();
        }

        (void)can_decode_heartbeat(&frame, &heartbeat);
        (void)can_decode_command(&frame, &command);
        (void)can_decode_ack(&frame, &ack);
        (void)can_decode_mmwave(&frame, &mmwave);
        (void)can_decode_environment(&frame, &environment);
        (void)can_decode_event(&frame, &event);
        (void)can_decode_time_sync(&frame, &time_sync);
    }

    printf("PASS: can_protocol fuzz (%u iterations)\n", iterations);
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

    test_id_layout();
    test_heartbeat();
    test_command();
    test_ack();
    test_mmwave();
    test_environment();
    test_event();
    test_time_sync();
    test_seq_counter();
    test_frame_validation();

    if(failures) {
        printf("FAIL: %d assertion(s)\n", failures);
        return 1;
    }
    printf("PASS: can_protocol (10 groups)\n");
    return 0;
}
