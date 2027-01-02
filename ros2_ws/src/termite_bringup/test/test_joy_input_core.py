#!/usr/bin/env python3
"""joy_input_core 纯逻辑测试（不需要 ROS / 手柄设备）。"""
import struct

from termite_bringup.joy_input_core import (
    EVENT_FMT,
    EVENT_SIZE,
    JS_EVENT_AXIS,
    JS_EVENT_BUTTON,
    JS_EVENT_INIT,
    JoyEventParser,
    apply_event,
    reset_state,
)


def make_event(etype, number, value):
    return struct.pack(EVENT_FMT, 0, value, etype, number)


def test_event_size():
    assert EVENT_SIZE == 8


def test_axis_range():
    axes = [0.0] * 4
    buttons = [0] * 2

    assert apply_event(axes, buttons, JS_EVENT_AXIS, 1, 32767)
    assert axes[1] == 1.0

    assert apply_event(axes, buttons, JS_EVENT_AXIS, 1, -32768)
    assert axes[1] == -1.0

    assert apply_event(axes, buttons, JS_EVENT_AXIS, 1, 0)
    assert axes[1] == 0.0


def test_button():
    axes = [0.0] * 4
    buttons = [0] * 4

    assert apply_event(axes, buttons, JS_EVENT_BUTTON, 2, 1)
    assert buttons[2] == 1
    assert apply_event(axes, buttons, JS_EVENT_BUTTON, 2, 0)
    assert buttons[2] == 0


def test_init_flag_stripped():
    axes = [0.0] * 4
    buttons = [0] * 4

    assert apply_event(axes, buttons, JS_EVENT_AXIS | JS_EVENT_INIT, 0, 32767)
    assert axes[0] == 1.0
    assert apply_event(axes, buttons, JS_EVENT_BUTTON | JS_EVENT_INIT, 1, 1)
    assert buttons[1] == 1


def test_out_of_range_ignored():
    axes = [0.0] * 2
    buttons = [0] * 2

    assert not apply_event(axes, buttons, JS_EVENT_AXIS, 5, 123)
    assert not apply_event(axes, buttons, JS_EVENT_BUTTON, 5, 1)
    assert axes == [0.0, 0.0]
    assert buttons == [0, 0]


def test_parser_split_and_multiple():
    data = (
        make_event(JS_EVENT_AXIS, 0, 32767)
        + make_event(JS_EVENT_BUTTON, 1, 1)
        + make_event(JS_EVENT_AXIS, 3, -32768)
    )

    parser = JoyEventParser()
    events = []
    for b in data:
        events.extend(parser.feed(bytes([b])))

    assert len(events) == 3
    assert events[0] == (JS_EVENT_AXIS, 0, 32767)
    assert events[1] == (JS_EVENT_BUTTON, 1, 1)
    assert events[2] == (JS_EVENT_AXIS, 3, -32768)


def test_parser_partial_event_not_emitted():
    parser = JoyEventParser()
    assert parser.feed(make_event(JS_EVENT_AXIS, 0, 1)[:3]) == []
    events = parser.feed(make_event(JS_EVENT_AXIS, 0, 1)[3:])
    assert events == [(JS_EVENT_AXIS, 0, 1)]


def test_reset_state_returns_neutral():
    axes = [0.25, -1.0, 0.0, 0.5]
    buttons = [1, 0, 1, 1]
    reset_state(axes, buttons)
    assert axes == [0.0, 0.0, 0.0, 0.0]
    assert buttons == [0, 0, 0, 0]
