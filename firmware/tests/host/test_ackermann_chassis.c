/*
 * ackermann_chassis.c host tests (vendor C kinematics, no HAL/RTOS).
 *
 * Replays the fixed driver into a fake set_motors callback that mirrors
 * jetacker_set_motors() in Hiwonder/Portings/chassis_porting.c:
 *   motor[1] (right drive wheel) <- first arg  (rps_lh)
 *   motor[0] (left  drive wheel) <- second arg (rps_lt)
 *
 * Sign conventions on JetAcker:
 *   motor[0] forward = +, motor[1] forward = - (mirrored mounting)
 *   steering servo > 500 = left, < 500 = right, 500 = centre
 *
 * Regression: original ackermann_chassis_move() passed (rps_l, -rps_r)
 * for r < 0, so forward-right / reverse-right ran both drive wheels
 * opposite to straight/left. All four turn quadrants must keep wheel
 * direction consistent with the requested linear velocity sign.
 */
#include <math.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>

#include "ackermann_chassis.h"

static int failures;

#define CHECK(cond) do {                                                     \
    if(!(cond)) {                                                            \
        printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond);               \
        failures++;                                                          \
    }                                                                        \
} while(0)

#define CHECK_NEAR(actual, expected, eps) do {                               \
    double _a = (double)(actual);                                            \
    double _e = (double)(expected);                                          \
    if(fabs(_a - _e) > (eps)) {                                              \
        printf("FAIL %s:%d: %s = %.6f, expected %.6f\n",                     \
               __FILE__, __LINE__, #actual, _a, _e);                         \
        failures++;                                                          \
    }                                                                        \
} while(0)

static float motor1_cmd; /* right wheel command (first arg) */
static float motor0_cmd; /* left wheel command (second arg) */
static int position_cmd;
static int set_motors_calls;

static void fake_set_motors(void *self, float rps_lh, float rps_lt, int position)
{
    (void)self;
    motor1_cmd = rps_lh;
    motor0_cmd = rps_lt;
    position_cmd = position;
    set_motors_calls++;
}

static void init_chassis(AckermannChassisTypeDef *c)
{
    memset(c, 0, sizeof(*c));
    c->wheelbase = JETACKER_WHEELBASE;
    c->shaft_length = JETACKER_SHAFT_LENGTH;
    c->wheel_diameter = JETACKER_WHEEL_DIAMETER;
    c->correction_factor = JETACKER_CORRECITION_FACTOR;
    c->set_motors = fake_set_motors;
    ackermann_chassis_object_init(c);
    motor1_cmd = 0.0f;
    motor0_cmd = 0.0f;
    position_cmd = 0;
    set_motors_calls = 0;
}

static void drive(AckermannChassisTypeDef *c, float vx, float r)
{
    c->base.set_velocity(c, vx, 0.0f, r);
}

/* Both drive wheels must turn in the direction implied by vx:
 * forward (vx > 0): motor0 > 0, motor1 < 0
 * reverse (vx < 0): motor0 < 0, motor1 > 0 */
static void check_wheel_directions(int forward)
{
    if(forward) {
        CHECK(motor0_cmd > 0.0f);
        CHECK(motor1_cmd < 0.0f);
    } else {
        CHECK(motor0_cmd < 0.0f);
        CHECK(motor1_cmd > 0.0f);
    }
}

static void test_straight(void)
{
    AckermannChassisTypeDef c;
    const float base = 300.0f / (3.141592654f * JETACKER_WHEEL_DIAMETER);

    init_chassis(&c);
    drive(&c, 300.0f, 0.0f);
    CHECK(position_cmd == 500);
    check_wheel_directions(1);
    CHECK_NEAR(motor0_cmd, base, 0.001);
    CHECK_NEAR(motor1_cmd, -base, 0.001);

    init_chassis(&c);
    drive(&c, -300.0f, 0.0f);
    CHECK(position_cmd == 500);
    check_wheel_directions(0);
    CHECK_NEAR(motor0_cmd, -base, 0.001);
    CHECK_NEAR(motor1_cmd, base, 0.001);
}

static void test_turns(float radius)
{
    AckermannChassisTypeDef c;

    /* forward-left: servo > 500, right wheel (outer) faster */
    init_chassis(&c);
    drive(&c, 300.0f, radius);
    CHECK(position_cmd > 500);
    CHECK(position_cmd <= 625);
    check_wheel_directions(1);
    CHECK(fabsf(motor1_cmd) > fabsf(motor0_cmd));
    CHECK(motor0_cmd > 0.0f);

    /* forward-right: servo < 500, left wheel (outer) faster, both still forward */
    init_chassis(&c);
    drive(&c, 300.0f, -radius);
    CHECK(position_cmd < 500);
    CHECK(position_cmd >= 375);
    check_wheel_directions(1);
    CHECK(fabsf(motor0_cmd) > fabsf(motor1_cmd));
    CHECK(motor1_cmd < 0.0f);

    /* reverse-left: servo > 500, both reverse, right wheel (outer) faster */
    init_chassis(&c);
    drive(&c, -300.0f, radius);
    CHECK(position_cmd > 500);
    check_wheel_directions(0);
    CHECK(fabsf(motor1_cmd) > fabsf(motor0_cmd));

    /* reverse-right: servo < 500, both reverse, left wheel (outer) faster */
    init_chassis(&c);
    drive(&c, -300.0f, -radius);
    CHECK(position_cmd < 500);
    check_wheel_directions(0);
    CHECK(fabsf(motor0_cmd) > fabsf(motor1_cmd));
}

static void test_stop(void)
{
    AckermannChassisTypeDef c;

    init_chassis(&c);
    drive(&c, 300.0f, -300.0f);
    CHECK(set_motors_calls == 1);
    c.base.stop(&c);
    CHECK(set_motors_calls == 2);
    CHECK(position_cmd == 500);
    CHECK_NEAR(motor0_cmd, 0.0, 0.0001);
    CHECK_NEAR(motor1_cmd, 0.0, 0.0001);
}

int main(void)
{
    test_straight();
    test_turns(300.0f);
    test_turns(625.0f);
    test_stop();
    if(failures != 0) {
        printf("ackermann: FAIL (%d)\n", failures);
        return 1;
    }
    printf("ackermann: PASS\n");
    return 0;
}
