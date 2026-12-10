#ifndef TEST_PACKET_PACKET_H
#define TEST_PACKET_PACKET_H

/* 主机测试用的最小 packet.h 桩。 */
#include <stddef.h>
#include <stdint.h>

enum PACKET_FUNCTION {
    PACKET_FUNC_SYS = 0,
    PACKET_FUNC_LED,
    PACKET_FUNC_BUZZER,
    PACKET_FUNC_MOTOR,
    PACKET_FUNC_PWM_SERVO,
    PACKET_FUNC_BUS_SERVO,
    PACKET_FUNC_KEY,
    PACKET_FUNC_IMU,
    PACKET_FUNC_GAMEPAD,
    PACKET_FUNC_SBUS,
    PACKET_FUNC_NONE,
};

struct PacketRawFrame {
    uint8_t start_byte1;
    uint8_t start_byte2;
    uint8_t function;
    uint8_t data_length;
    uint8_t data_and_checksum[257];
};

typedef void (*packet_handle)(struct PacketRawFrame *);

struct PacketController {
    packet_handle handles[PACKET_FUNC_NONE];
};

extern struct PacketController packet_controller;

void packet_register_callback(struct PacketController *self,
                              enum PACKET_FUNCTION func,
                              packet_handle handler);

int packet_transmit(struct PacketController *self, uint8_t func,
                    void *data, size_t data_len);

#endif /* TEST_PACKET_PACKET_H */
