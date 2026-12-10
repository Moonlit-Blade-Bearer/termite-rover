#ifndef TEST_PACKET_GLOBAL_H
#define TEST_PACKET_GLOBAL_H

/* 主机测试用的最小 global.h 桩：只提供 packet_handle.c 用到的类型和函数。 */
#include <stdint.h>
#include <string.h>

#include "packet.h"

typedef struct {
    float set_point;
} PIDControllerTypeDef;

typedef struct {
    PIDControllerTypeDef pid_controller;
    float rps_limit;
} EncoderMotorObjectTypeDef;

typedef struct {
    uint16_t current_duty;
    int offset;
} PWMServoObjectTypeDef;

typedef struct {
    int unused;
} LEDObjectTypeDef;

typedef struct {
    int unused;
} BuzzerObjectTypeDef;

typedef struct {
    int unused;
} SerialServoControllerTypeDef;

extern EncoderMotorObjectTypeDef *motors[4];
extern PWMServoObjectTypeDef *pwm_servos[4];
extern LEDObjectTypeDef *leds[1];
extern BuzzerObjectTypeDef *buzzers[1];
extern SerialServoControllerTypeDef serial_servo_controller;

int led_flash(LEDObjectTypeDef *self, uint32_t ticks_on, uint32_t ticks_off, uint32_t repeat);
int buzzer_didi(BuzzerObjectTypeDef *self, uint32_t freq, uint32_t ticks_on,
                uint32_t ticks_off, uint32_t repeat);
void encoder_motor_set_speed(EncoderMotorObjectTypeDef *self, float rps);
void pwm_servo_set_position(PWMServoObjectTypeDef *self, uint32_t duty, uint32_t duration);
void pwm_servo_set_offset(PWMServoObjectTypeDef *self, int offset);

void serial_servo_set_position(SerialServoControllerTypeDef *self, uint32_t servo_id,
                               int position, uint32_t duration);
void serial_servo_stop(SerialServoControllerTypeDef *self, uint32_t servo_id);
int serial_servo_read_position(SerialServoControllerTypeDef *self, uint32_t servo_id,
                               int16_t *position);
int serial_servo_read_vin(SerialServoControllerTypeDef *self, uint32_t servo_id,
                          uint16_t *vin);
int serial_servo_read_temp(SerialServoControllerTypeDef *self, uint32_t servo_id,
                           uint8_t *temp);
void serial_servo_load_unload(SerialServoControllerTypeDef *self, uint32_t servo_id,
                              uint32_t load);
int serial_servo_read_load_unload(SerialServoControllerTypeDef *self, uint32_t servo_id,
                                  uint8_t *load_unload);
void serial_servo_set_id(SerialServoControllerTypeDef *self, uint32_t old_id,
                         uint32_t new_id);
int serial_servo_read_id(SerialServoControllerTypeDef *self, uint32_t servo_id,
                         uint8_t *ret_servo_id);
void serial_servo_set_deviation(SerialServoControllerTypeDef *self, uint32_t servo_id,
                                int new_deviation);
int serial_servo_read_deviation(SerialServoControllerTypeDef *self, uint32_t servo_id,
                                int8_t *deviation);
void serial_servo_save_deviation(SerialServoControllerTypeDef *self, uint32_t servo_id);
void serial_servo_set_angle_limit(SerialServoControllerTypeDef *self, uint32_t servo_id,
                                  uint32_t limit_l, uint32_t limit_h);
int serial_servo_read_angle_limit(SerialServoControllerTypeDef *self, uint32_t servo_id,
                                  uint16_t limit[2]);
void serial_servo_set_vin_limit(SerialServoControllerTypeDef *self, uint32_t servo_id,
                                uint32_t limit_l, uint32_t limit_h);
int serial_servo_read_vin_limit(SerialServoControllerTypeDef *self, uint32_t servo_id,
                                uint16_t limit[2]);
void serial_servo_set_temp_limit(SerialServoControllerTypeDef *self, uint32_t servo_id,
                                 uint32_t limit);
int serial_servo_read_temp_limit(SerialServoControllerTypeDef *self, uint32_t servo_id,
                                 uint8_t *limit);

uint8_t gamepad_ctrl_is_override(void);

#endif /* TEST_PACKET_GLOBAL_H */
