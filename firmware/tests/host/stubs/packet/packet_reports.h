#ifndef TEST_PACKET_PACKET_REPORTS_H
#define TEST_PACKET_PACKET_REPORTS_H

/* 主机测试用：只保留 packet_handle.c 里构造响应用到的两个结构。 */
#include <stdint.h>

typedef struct {
    uint8_t servo_id;
    uint8_t sub_command;
    uint8_t success;
    uint8_t args[8];
} PacketReportSerialServoTypeDef;

typedef struct {
    uint8_t servo_id;
    uint8_t sub_command;
    uint8_t args[8];
} PacketReportPWMServoTypeDef;

#endif /* TEST_PACKET_PACKET_REPORTS_H */
