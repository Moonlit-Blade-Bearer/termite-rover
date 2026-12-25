#ifndef TEST_STUB_PACKET_REPORTS_H
#define TEST_STUB_PACKET_REPORTS_H

/* 主机测试用：只保留 xinput_parse 需要的 Gamepad 上报结构（8 字节，packed）。 */
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#pragma pack(push, 1)
typedef struct {
    uint16_t buttons;
    uint8_t  hat;
    int8_t   lx;
    int8_t   ly;
    int8_t   rx;
    int8_t   ry;
} PacketReportGamepadTypeDef;
#pragma pack(pop)

#ifdef __cplusplus
}
#endif

#endif /* TEST_STUB_PACKET_REPORTS_H */
