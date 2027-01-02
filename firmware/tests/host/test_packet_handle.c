/*
 * packet_handle.c 的边界回归测试。
 *
 * 目标：畸形帧（长度不够、motor_id/servo_id 越界、servo_num 超长）必须被丢弃，
 * 不能触碰 motors[] / pwm_servos[] / 回调。
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "global.h"
#include "packet.h"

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

/* ---------------- 假对象 ---------------- */

static EncoderMotorObjectTypeDef motor_objs[4];
static PWMServoObjectTypeDef pwm_objs[4];
static LEDObjectTypeDef led_obj;
static BuzzerObjectTypeDef buzzer_obj;

EncoderMotorObjectTypeDef *motors[4] = {
    &motor_objs[0], &motor_objs[1], &motor_objs[2], &motor_objs[3],
};
PWMServoObjectTypeDef *pwm_servos[4] = {
    &pwm_objs[0], &pwm_objs[1], &pwm_objs[2], &pwm_objs[3],
};
LEDObjectTypeDef *leds[1] = { &led_obj };
BuzzerObjectTypeDef *buzzers[1] = { &buzzer_obj };
SerialServoControllerTypeDef serial_servo_controller;

struct PacketController packet_controller;

static uint8_t override_flag;
static int encoder_calls;
static int pwm_position_calls;
static int pwm_offset_calls;
static int led_calls;
static int buzzer_calls;
static int serial_position_calls;
static EncoderMotorObjectTypeDef *last_motor;
static float last_speed;

void packet_register_callback(struct PacketController *self,
                              enum PACKET_FUNCTION func,
                              packet_handle handler)
{
    self->handles[func] = handler;
}

int packet_transmit(struct PacketController *self, uint8_t func,
                    void *data, size_t data_len)
{
    (void)self; (void)func; (void)data; (void)data_len;
    return 0;
}

void encoder_motor_set_speed(EncoderMotorObjectTypeDef *self, float rps)
{
    encoder_calls++;
    last_motor = self;
    last_speed = rps;
}

void pwm_servo_set_position(PWMServoObjectTypeDef *self, uint32_t duty, uint32_t duration)
{
    (void)self; (void)duty; (void)duration;
    pwm_position_calls++;
}

void pwm_servo_set_offset(PWMServoObjectTypeDef *self, int offset)
{
    (void)self; (void)offset;
    pwm_offset_calls++;
}

int led_flash(LEDObjectTypeDef *self, uint32_t ticks_on, uint32_t ticks_off, uint32_t repeat)
{
    (void)self; (void)ticks_on; (void)ticks_off; (void)repeat;
    led_calls++;
    return 0;
}

int buzzer_didi(BuzzerObjectTypeDef *self, uint32_t freq, uint32_t ticks_on,
                uint32_t ticks_off, uint32_t repeat)
{
    (void)self; (void)freq; (void)ticks_on; (void)ticks_off; (void)repeat;
    buzzer_calls++;
    return 0;
}

void serial_servo_set_position(SerialServoControllerTypeDef *self, uint32_t servo_id,
                               int position, uint32_t duration)
{
    (void)self; (void)servo_id; (void)position; (void)duration;
    serial_position_calls++;
}

void serial_servo_stop(SerialServoControllerTypeDef *self, uint32_t servo_id)
{
    (void)self; (void)servo_id;
}

int serial_servo_read_position(SerialServoControllerTypeDef *self, uint32_t servo_id,
                               int16_t *position)
{
    (void)self; (void)servo_id;
    if(position) *position = 0;
    return 0;
}

int serial_servo_read_vin(SerialServoControllerTypeDef *self, uint32_t servo_id, uint16_t *vin)
{
    (void)self; (void)servo_id;
    if(vin) *vin = 0;
    return 0;
}

int serial_servo_read_temp(SerialServoControllerTypeDef *self, uint32_t servo_id, uint8_t *temp)
{
    (void)self; (void)servo_id;
    if(temp) *temp = 0;
    return 0;
}

void serial_servo_load_unload(SerialServoControllerTypeDef *self, uint32_t servo_id, uint32_t load)
{
    (void)self; (void)servo_id; (void)load;
}

int serial_servo_read_load_unload(SerialServoControllerTypeDef *self, uint32_t servo_id,
                                  uint8_t *load_unload)
{
    (void)self; (void)servo_id;
    if(load_unload) *load_unload = 0;
    return 0;
}

void serial_servo_set_id(SerialServoControllerTypeDef *self, uint32_t old_id, uint32_t new_id)
{
    (void)self; (void)old_id; (void)new_id;
}

int serial_servo_read_id(SerialServoControllerTypeDef *self, uint32_t servo_id,
                         uint8_t *ret_servo_id)
{
    (void)self; (void)servo_id;
    if(ret_servo_id) *ret_servo_id = 1;
    return 0;
}

void serial_servo_set_deviation(SerialServoControllerTypeDef *self, uint32_t servo_id,
                                int new_deviation)
{
    (void)self; (void)servo_id; (void)new_deviation;
}

int serial_servo_read_deviation(SerialServoControllerTypeDef *self, uint32_t servo_id,
                                int8_t *deviation)
{
    (void)self; (void)servo_id;
    if(deviation) *deviation = 0;
    return 0;
}

void serial_servo_save_deviation(SerialServoControllerTypeDef *self, uint32_t servo_id)
{
    (void)self; (void)servo_id;
}

void serial_servo_set_angle_limit(SerialServoControllerTypeDef *self, uint32_t servo_id,
                                  uint32_t limit_l, uint32_t limit_h)
{
    (void)self; (void)servo_id; (void)limit_l; (void)limit_h;
}

int serial_servo_read_angle_limit(SerialServoControllerTypeDef *self, uint32_t servo_id,
                                  uint16_t limit[2])
{
    (void)self; (void)servo_id;
    if(limit) { limit[0] = 0; limit[1] = 0; }
    return 0;
}

void serial_servo_set_vin_limit(SerialServoControllerTypeDef *self, uint32_t servo_id,
                                uint32_t limit_l, uint32_t limit_h)
{
    (void)self; (void)servo_id; (void)limit_l; (void)limit_h;
}

int serial_servo_read_vin_limit(SerialServoControllerTypeDef *self, uint32_t servo_id,
                                uint16_t limit[2])
{
    (void)self; (void)servo_id;
    if(limit) { limit[0] = 0; limit[1] = 0; }
    return 0;
}

void serial_servo_set_temp_limit(SerialServoControllerTypeDef *self, uint32_t servo_id,
                                 uint32_t limit)
{
    (void)self; (void)servo_id; (void)limit;
}

int serial_servo_read_temp_limit(SerialServoControllerTypeDef *self, uint32_t servo_id,
                                 uint8_t *limit)
{
    (void)self; (void)servo_id;
    if(limit) *limit = 0;
    return 0;
}

uint8_t gamepad_ctrl_is_override(void)
{
    return override_flag;
}

/* ---------------- 测试工具 ---------------- */

void packet_handle_init(void);

static struct PacketRawFrame frame;

static void reset_counts(void)
{
    override_flag = 0;
    encoder_calls = 0;
    pwm_position_calls = 0;
    pwm_offset_calls = 0;
    led_calls = 0;
    buzzer_calls = 0;
    serial_position_calls = 0;
    last_motor = NULL;
    last_speed = 0.0f;
    memset(&frame, 0, sizeof(frame));
}

static void make_frame(uint8_t func, const void *payload, uint8_t len)
{
    memset(&frame, 0, sizeof(frame));
    frame.function = func;
    frame.data_length = len;
    if(len > 0) {
        memcpy(frame.data_and_checksum, payload, len);
    }
}

static void call(uint8_t func)
{
    packet_controller.handles[func](&frame);
}

/* ---------------- 用例 ---------------- */

static void test_motor_bad_id(void)
{
    uint8_t payload[] = {0, 200, 0x00, 0x00, 0x80, 0x3F};  /* 1.0f */

    reset_counts();
    make_frame(PACKET_FUNC_MOTOR, payload, sizeof(payload));
    call(PACKET_FUNC_MOTOR);
    CHECK_EQ(encoder_calls, 0);
}

static void test_motor_valid(void)
{
    uint8_t payload[] = {0, 1, 0x00, 0x00, 0x80, 0x3F};  /* motor 1, 1.0 rps */

    reset_counts();
    make_frame(PACKET_FUNC_MOTOR, payload, sizeof(payload));
    call(PACKET_FUNC_MOTOR);
    CHECK_EQ(encoder_calls, 1);
    CHECK(last_motor == &motor_objs[1]);
    CHECK(last_speed > 0.99f && last_speed < 1.01f);
}

static void test_motor_multi_too_many(void)
{
    uint8_t payload[] = {1, 5};  /* motor_num = 5 > 4 */

    reset_counts();
    make_frame(PACKET_FUNC_MOTOR, payload, sizeof(payload));
    call(PACKET_FUNC_MOTOR);
    CHECK_EQ(encoder_calls, 0);
}

static void test_motor_multi_truncated(void)
{
    /* motor_num = 4，但只给了 1 个元素（7 字节） */
    uint8_t payload[] = {1, 4, 0, 0x00, 0x00, 0x80, 0x3F};

    reset_counts();
    make_frame(PACKET_FUNC_MOTOR, payload, sizeof(payload));
    call(PACKET_FUNC_MOTOR);
    CHECK_EQ(encoder_calls, 0);
}

static void test_motor_multi_valid(void)
{
    /* 2 个元素：motor0=1.0, motor1=2.0 */
    uint8_t payload[] = {
        1, 2,
        0, 0x00, 0x00, 0x80, 0x3F,
        1, 0x00, 0x00, 0x00, 0x40,
    };

    reset_counts();
    make_frame(PACKET_FUNC_MOTOR, payload, sizeof(payload));
    call(PACKET_FUNC_MOTOR);
    CHECK_EQ(encoder_calls, 2);
}

static void test_pwm_zero_id(void)
{
    /* cmd 0x03, duration 100, id 0, pulse 500 */
    uint8_t payload[] = {0x03, 0x64, 0x00, 0x00, 0xF4, 0x01};

    reset_counts();
    make_frame(PACKET_FUNC_PWM_SERVO, payload, sizeof(payload));
    call(PACKET_FUNC_PWM_SERVO);
    CHECK_EQ(pwm_position_calls, 0);
}

static void test_pwm_valid(void)
{
    uint8_t payload[] = {0x03, 0x64, 0x00, 0x01, 0xF4, 0x01};  /* id 1 */

    reset_counts();
    make_frame(PACKET_FUNC_PWM_SERVO, payload, sizeof(payload));
    call(PACKET_FUNC_PWM_SERVO);
    CHECK_EQ(pwm_position_calls, 1);
}

static void test_pwm_multi_huge(void)
{
    uint8_t payload[] = {0x01, 0x64, 0x00, 100};  /* servo_num = 100 */

    reset_counts();
    make_frame(PACKET_FUNC_PWM_SERVO, payload, sizeof(payload));
    call(PACKET_FUNC_PWM_SERVO);
    CHECK_EQ(pwm_position_calls, 0);
}

static void test_serial_multi_huge(void)
{
    uint8_t payload[] = {0x01, 0x64, 0x00, 100};  /* servo_num = 100 */

    reset_counts();
    make_frame(PACKET_FUNC_BUS_SERVO, payload, sizeof(payload));
    call(PACKET_FUNC_BUS_SERVO);
    CHECK_EQ(serial_position_calls, 0);
}

static void test_serial_multi_valid(void)
{
    /* cmd 0x01, duration 100, 1 个舵机：id 1, position 1500 */
    uint8_t payload[] = {0x01, 0x64, 0x00, 0x01, 0x01, 0xDC, 0x05};

    reset_counts();
    make_frame(PACKET_FUNC_BUS_SERVO, payload, sizeof(payload));
    call(PACKET_FUNC_BUS_SERVO);
    CHECK_EQ(serial_position_calls, 1);
}

static void test_led_short(void)
{
    uint8_t payload[] = {1, 0, 0};  /* 需要 7 字节 */

    reset_counts();
    make_frame(PACKET_FUNC_LED, payload, sizeof(payload));
    call(PACKET_FUNC_LED);
    CHECK_EQ(led_calls, 0);
}

static void test_led_valid(void)
{
    uint8_t payload[] = {1, 0x64, 0x00, 0x64, 0x00, 0x01, 0x00};

    reset_counts();
    make_frame(PACKET_FUNC_LED, payload, sizeof(payload));
    call(PACKET_FUNC_LED);
    CHECK_EQ(led_calls, 1);
}

static void test_buzzer_short(void)
{
    uint8_t payload[] = {0x10, 0x27, 0, 0};  /* 需要 8 字节 */

    reset_counts();
    make_frame(PACKET_FUNC_BUZZER, payload, sizeof(payload));
    call(PACKET_FUNC_BUZZER);
    CHECK_EQ(buzzer_calls, 0);
}

static void test_buzzer_valid(void)
{
    uint8_t payload[] = {0x10, 0x27, 0x64, 0x00, 0x64, 0x00, 0x01, 0x00};

    reset_counts();
    make_frame(PACKET_FUNC_BUZZER, payload, sizeof(payload));
    call(PACKET_FUNC_BUZZER);
    CHECK_EQ(buzzer_calls, 1);
}

static void test_motor_short(void)
{
    reset_counts();
    make_frame(PACKET_FUNC_MOTOR, NULL, 0);
    call(PACKET_FUNC_MOTOR);
    CHECK_EQ(encoder_calls, 0);
}

static void test_override_blocks_motor(void)
{
    uint8_t payload[] = {0, 1, 0x00, 0x00, 0x80, 0x3F};

    reset_counts();
    override_flag = 1;
    make_frame(PACKET_FUNC_MOTOR, payload, sizeof(payload));
    call(PACKET_FUNC_MOTOR);
    CHECK_EQ(encoder_calls, 0);
}

static void test_override_blocks_servos(void)
{
    uint8_t bus_payload[] = {0x01, 0x64, 0x00, 0x01, 0x01, 0xDC, 0x05};
    uint8_t pwm_payload[] = {0x03, 0x64, 0x00, 0x01, 0xF4, 0x01};

    reset_counts();
    override_flag = 1;
    make_frame(PACKET_FUNC_BUS_SERVO, bus_payload, sizeof(bus_payload));
    call(PACKET_FUNC_BUS_SERVO);
    make_frame(PACKET_FUNC_PWM_SERVO, pwm_payload, sizeof(pwm_payload));
    call(PACKET_FUNC_PWM_SERVO);
    CHECK_EQ(serial_position_calls, 0);
    CHECK_EQ(pwm_position_calls, 0);

    /* 解除接管后 ROS 舵机指令恢复执行 */
    override_flag = 0;
    make_frame(PACKET_FUNC_BUS_SERVO, bus_payload, sizeof(bus_payload));
    call(PACKET_FUNC_BUS_SERVO);
    CHECK_EQ(serial_position_calls, 1);
}

static void test_pwm_short(void)
{
    reset_counts();
    make_frame(PACKET_FUNC_PWM_SERVO, NULL, 0);
    call(PACKET_FUNC_PWM_SERVO);
    CHECK_EQ(pwm_position_calls, 0);
}

static void test_serial_short(void)
{
    uint8_t payload[] = {0x05};  /* 读位置至少需要 cmd + servo_id */

    reset_counts();
    make_frame(PACKET_FUNC_BUS_SERVO, payload, sizeof(payload));
    call(PACKET_FUNC_BUS_SERVO);
    CHECK_EQ(serial_position_calls, 0);
}

/* ---------------- 随机畸形帧 fuzz ---------------- */

static uint32_t rng_state = 0x12345678u;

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
    static const uint8_t funcs[] = {
        PACKET_FUNC_MOTOR,
        PACKET_FUNC_PWM_SERVO,
        PACKET_FUNC_BUS_SERVO,
        PACKET_FUNC_LED,
        PACKET_FUNC_BUZZER,
    };
    uint8_t payload[256];
    unsigned i;

    for(i = 0; i < iterations; ++i) {
        uint8_t func = funcs[rng_next() % (sizeof(funcs) / sizeof(funcs[0]))];
        uint8_t len = (uint8_t)(rng_next() & 0xFF);
        uint8_t j;

        for(j = 0; j < len; ++j) {
            payload[j] = (uint8_t)rng_next();
        }

        reset_counts();
        make_frame(func, payload, len);
        call(func);
    }

    printf("PASS: packet_handle fuzz (%u iterations)\n", iterations);
}

int main(int argc, char **argv)
{
    packet_handle_init();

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

    test_motor_bad_id();
    test_motor_valid();
    test_motor_multi_too_many();
    test_motor_multi_truncated();
    test_motor_multi_valid();
    test_pwm_zero_id();
    test_pwm_valid();
    test_pwm_multi_huge();
    test_serial_multi_huge();
    test_serial_multi_valid();
    test_led_short();
    test_led_valid();
    test_buzzer_short();
    test_buzzer_valid();
    test_motor_short();
    test_override_blocks_motor();
    test_override_blocks_servos();
    test_pwm_short();
    test_serial_short();

    if(failures) {
        printf("FAIL: %d assertion(s)\n", failures);
        return 1;
    }
    printf("PASS: packet_handle bounds (19 cases)\n");
    return 0;
}
