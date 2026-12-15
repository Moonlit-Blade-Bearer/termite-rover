#!/usr/bin/env python3
"""waypoint_core 纯逻辑单测。"""
import math

import pytest

from termite_bringup.waypoint_core import (
    Waypoint,
    acceptance_threshold,
    mission_passed,
    parse_waypoints,
    plan_goal_sequence,
)


def test_parse_waypoints_defaults_and_custom_frame():
    data = {
        'waypoints': [
            {'x': 0.5, 'y': 0.0},
            {'name': 'b', 'x': 1, 'y': -0.5, 'yaw': 1.57},
        ]
    }
    frame, wps = parse_waypoints(data)
    assert frame == 'map'
    assert len(wps) == 2
    assert wps[0] == Waypoint('wp1', 0.5, 0.0, 0.0)
    assert wps[1] == Waypoint('b', 1.0, -0.5, 1.57)
    assert isinstance(wps[0].x, float)

    frame, wps = parse_waypoints({
        'frame_id': '  map_test  ',
        'waypoints': [{'name': 'a', 'x': 0, 'y': 0, 'yaw': 0}],
    })
    assert frame == 'map_test'
    assert wps[0].name == 'a'


@pytest.mark.parametrize('bad', [
    None,
    [],
    {},
    {'frame_id': '', 'waypoints': [{'x': 0, 'y': 0}]},
    {'frame_id': 123, 'waypoints': [{'x': 0, 'y': 0}]},
    {'waypoints': []},
    {'waypoints': 'not-list'},
    {'waypoints': [1]},
    {'waypoints': [{'y': 0}]},
    {'waypoints': [{'x': 0}]},
    {'waypoints': [{'x': '1', 'y': 0}]},
    {'waypoints': [{'x': True, 'y': 0}]},
    {'waypoints': [{'x': 0, 'y': float('nan')}]},
    {'waypoints': [{'x': 0, 'y': float('inf')}]},
    {'waypoints': [{'name': '', 'x': 0, 'y': 0}]},
    {'waypoints': [{'name': 1, 'x': 0, 'y': 0}]},
    {'waypoints': [{'x': 0, 'y': 0}, {'name': 'wp1', 'x': 1, 'y': 1}]},
])
def test_parse_waypoints_rejects_invalid(bad):
    with pytest.raises(ValueError):
        parse_waypoints(bad)


def test_plan_goal_sequence_cycles_waypoints():
    wps = tuple(Waypoint('wp%d' % i, float(i), 0.0, 0.0) for i in range(5))
    plan = plan_goal_sequence(wps, 10)
    assert len(plan) == 10
    assert [w.name for w in plan] == ['wp0', 'wp1', 'wp2', 'wp3', 'wp4'] * 2
    assert len(plan_goal_sequence(wps, 3)) == 3
    with pytest.raises(ValueError):
        plan_goal_sequence((), 1)
    with pytest.raises(ValueError):
        plan_goal_sequence(wps, 0)
    with pytest.raises(ValueError):
        plan_goal_sequence(wps, -1)
    with pytest.raises(ValueError):
        plan_goal_sequence(wps, True)


def test_acceptance_thresholds():
    assert acceptance_threshold(10) == 8
    assert acceptance_threshold(10, 0.8) == 8
    assert acceptance_threshold(5, 0.8) == 4
    assert acceptance_threshold(9, 0.8) == 8
    assert acceptance_threshold(1, 0.8) == 1
    assert acceptance_threshold(10, 1.0) == 10
    assert acceptance_threshold(3, 0.01) == 1
    with pytest.raises(ValueError):
        acceptance_threshold(0)
    with pytest.raises(ValueError):
        acceptance_threshold(10, 0.0)
    with pytest.raises(ValueError):
        acceptance_threshold(10, 1.1)
    with pytest.raises(ValueError):
        acceptance_threshold(10, math.nan)
    with pytest.raises(ValueError):
        acceptance_threshold(True)


def test_mission_passed():
    assert mission_passed(8, 10) is True
    assert mission_passed(7, 10) is False
    assert mission_passed(4, 5) is True
    assert mission_passed(3, 5) is False
    assert mission_passed(10, 10, 1.0) is True
    with pytest.raises(ValueError):
        mission_passed(-1, 10)
    with pytest.raises(ValueError):
        mission_passed(True, 10)
