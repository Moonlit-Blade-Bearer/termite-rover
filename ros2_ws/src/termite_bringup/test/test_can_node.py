#!/usr/bin/env python3
"""can_node 纯逻辑测试：心跳、命令/应答、参数、状态机、心跳监控。"""
import pytest

from termite_bringup import can_node
from termite_bringup import can_protocol as can


def ready_node(**kwargs) -> can_node.CanNode:
    """boot_ms=0，直接进入 OK，但不提前消耗第一个心跳。"""
    kwargs.setdefault("boot_ms", 0)
    node = can_node.CanNode(can.NODE_RRC, **kwargs)
    node.state = can.STATE_OK
    return node


def send(node: can_node.CanNode, command: can.Command) -> list[can.CanFrame]:
    return node.handle_frame(can.encode_command(command))


def decode_ack(frames: list[can.CanFrame]) -> can.Ack:
    assert len(frames) == 1
    return can.decode_ack(frames[0])


# ---------------------------------------------------------------- 心跳


def test_boot_to_ok():
    node = can_node.CanNode(can.NODE_RRC, boot_ms=100)
    assert node.state == can.STATE_BOOT

    frames = node.tick(0)
    assert len(frames) == 1
    assert can.decode_heartbeat(frames[0]).state == can.STATE_BOOT

    assert node.tick(99) == []
    assert node.tick(100) == []  # 已转 OK，但下一个心跳在 1000
    assert node.state == can.STATE_OK

    frames = node.tick(1000)
    assert len(frames) == 1
    assert can.decode_heartbeat(frames[0]).state == can.STATE_OK


def test_heartbeat_period_and_uptime():
    node = ready_node()
    frames = node.tick(0)
    assert len(frames) == 1
    hb = can.decode_heartbeat(frames[0])
    assert hb.src == can.NODE_RRC
    assert hb.seq == 0
    assert hb.uptime_s == 0

    assert node.tick(999) == []
    frames = node.tick(1000)
    hb = can.decode_heartbeat(frames[0])
    assert hb.seq == 1
    assert hb.uptime_s == 1


def test_heartbeat_catch_up_skips_missed_frames():
    node = ready_node()
    node.tick(0)

    frames = node.tick(5000)
    assert len(frames) == 1
    # 5000 时补一帧，下一个应在 6000，而不是 2000
    assert node.tick(5999) == []
    assert len(node.tick(6000)) == 1


def test_heartbeat_fields():
    node = ready_node()
    node.tick(0)
    node.set_error_counters(3, 4)
    node.set_warning(can.ERROR_SENSOR_TIMEOUT, can.FLAG_SENSOR_TIMEOUT)

    hb = can.decode_heartbeat(node.tick(1000)[0])
    assert hb.state == can.STATE_WARN
    assert hb.error_code == can.ERROR_SENSOR_TIMEOUT
    assert hb.flags == can.FLAG_SENSOR_TIMEOUT
    assert hb.uptime_s == 1
    assert hb.tec == 3
    assert hb.rec == 4


def test_heartbeat_seq_wrap():
    node = ready_node()
    seqs = []
    for i in range(17):
        hb = can.decode_heartbeat(node.tick(i * 1000)[0])
        seqs.append(hb.seq)
    assert seqs == list(range(16)) + [0]


# ---------------------------------------------------------------- 命令


def test_ping_ack():
    node = ready_node()
    ack = decode_ack(send(node, can.ping(seq=5)))

    assert ack.src == can.NODE_RRC
    assert ack.dest == can.NODE_JETSON
    assert ack.cmd == can.CMD_PING
    assert ack.seq == 5  # 复制请求 seq
    assert ack.result == can.RESULT_OK
    assert can.ack_u32(ack) == can_node.FW_VERSION


def test_ping_allowed_in_boot():
    node = can_node.CanNode(can.NODE_RRC, boot_ms=100)
    node.tick(0)
    ack = decode_ack(send(node, can.ping(seq=0)))
    assert ack.result == can.RESULT_OK


def test_unknown_command():
    node = ready_node()
    cmd = can.Command(src=can.NODE_JETSON, dest=can.NODE_RRC, cmd=0x42, seq=1)
    ack = decode_ack(send(node, cmd))
    assert ack.cmd == 0x42
    assert ack.result == can.RESULT_UNKNOWN_CMD


def test_wrong_dest_ignored():
    node = ready_node()
    cmd = can.ping(dest=can.NODE_SENSOR)
    assert send(node, cmd) == []


def test_wrong_src_ignored():
    node = ready_node()
    cmd = can.Command(src=can.NODE_SENSOR, dest=can.NODE_RRC, cmd=can.CMD_PING)
    assert send(node, cmd) == []


def test_broadcast_command_acked():
    node = ready_node()
    cmd = can.ping(dest=can.NODE_BROADCAST)
    ack = decode_ack(send(node, cmd))
    assert ack.result == can.RESULT_OK


def test_set_report_period():
    node = ready_node()
    ack = decode_ack(send(node, can.set_report_period(50)))
    assert ack.result == can.RESULT_OK
    assert node.params[can.PARAM_REPORT_PERIOD] == 50

    assert decode_ack(send(node, can.set_report_period(0))).result == can.RESULT_BAD_ARG
    assert decode_ack(send(node, can.set_report_period(1001))).result == can.RESULT_BAD_ARG


def test_sensor_start_stop():
    node = ready_node()
    ack = decode_ack(send(node, can.sensor_start(3)))
    assert ack.result == can.RESULT_OK
    assert node.sensor_enabled == frozenset({3})
    assert node.params[can.PARAM_SENSOR_ENABLE] == (1 << 3)

    ack = decode_ack(send(node, can.sensor_stop(3)))
    assert ack.result == can.RESULT_OK
    assert node.sensor_enabled == frozenset()
    assert node.params[can.PARAM_SENSOR_ENABLE] == 0

    bad = can.Command(
        src=can.NODE_JETSON, dest=can.NODE_RRC,
        cmd=can.CMD_SENSOR_START, seq=2, args=bytes([16]),
    )
    assert decode_ack(send(node, bad)).result == can.RESULT_BAD_ARG


def test_set_get_param():
    node = ready_node()
    assert decode_ack(send(node, can.set_param(can.PARAM_REPORT_PERIOD, 250))).result == can.RESULT_OK

    ack = decode_ack(send(node, can.get_param(can.PARAM_REPORT_PERIOD)))
    assert ack.result == can.RESULT_OK
    assert can.ack_u32(ack) == 250

    # 只读参数
    assert decode_ack(send(node, can.set_param(can.PARAM_FW_VERSION, 1))).result == can.RESULT_BAD_ARG
    # 未知参数
    assert decode_ack(send(node, can.set_param(0x1234, 1))).result == can.RESULT_BAD_ARG
    assert decode_ack(send(node, can.get_param(0x1234))).result == can.RESULT_BAD_ARG


def test_sensor_mask_via_param():
    node = ready_node()
    assert decode_ack(send(node, can.set_param(can.PARAM_SENSOR_ENABLE, 0b1010))).result == can.RESULT_OK
    assert node.sensor_enabled == frozenset({1, 3})
    assert node.params[can.PARAM_SENSOR_ENABLE] == 0b1010

    assert decode_ack(send(node, can.set_param(can.PARAM_SENSOR_ENABLE, 0x10000))).result == can.RESULT_BAD_ARG


def test_clear_error():
    node = ready_node()
    node.report_bus_off()
    hb = can.decode_heartbeat(node.tick(1000)[0])
    assert hb.state == can.STATE_ERROR
    assert hb.error_code == can.ERROR_CAN_BUS_OFF
    assert hb.flags & can.FLAG_BUS_OFF

    ack = decode_ack(send(node, can.clear_error()))
    assert ack.result == can.RESULT_OK

    hb = can.decode_heartbeat(node.tick(2000)[0])
    assert hb.state == can.STATE_OK
    assert hb.error_code == 0
    assert hb.flags == 0


def test_safe_mode_rejects_commands():
    node = ready_node()
    node.enter_safe()

    assert decode_ack(send(node, can.set_report_period(50))).result == can.RESULT_REJECTED
    assert decode_ack(send(node, can.sensor_start(0))).result == can.RESULT_REJECTED
    assert decode_ack(send(node, can.ping())).result == can.RESULT_OK
    assert decode_ack(send(node, can.clear_error())).result == can.RESULT_OK


def test_error_mode_rejects_commands():
    node = ready_node()
    node.report_bus_off()

    assert decode_ack(send(node, can.set_report_period(50))).result == can.RESULT_REJECTED
    assert decode_ack(send(node, can.clear_error())).result == can.RESULT_OK


def test_watchdog_and_counters():
    node = ready_node()
    node.report_rx_overflow()
    node.report_tx_failure()
    node.report_watchdog_reset()
    node.set_error_counters(255, 255)

    hb = can.decode_heartbeat(node.tick(1000)[0])
    assert hb.error_code == can.ERROR_WATCHDOG_RESET
    assert hb.flags & can.FLAG_WATCHDOG_RESET
    assert hb.flags & can.FLAG_RX_OVERFLOW
    assert hb.flags & can.FLAG_TX_FAILURE
    assert hb.tec == 255
    assert hb.rec == 255

    with pytest.raises(ValueError):
        node.set_error_counters(256, 0)


def test_low_voltage_warning():
    node = ready_node()
    node.report_low_voltage()

    hb = can.decode_heartbeat(node.tick(1000)[0])
    assert hb.state == can.STATE_WARN
    assert hb.error_code == can.ERROR_LOW_VOLTAGE
    assert hb.flags & can.FLAG_LOW_VOLTAGE


# ---------------------------------------------------------------- 心跳监控


def heartbeat_frame(src: int, state: int = can.STATE_OK, error_code: int = 0) -> can.CanFrame:
    return can.encode_heartbeat(can.Heartbeat(
        src=src, state=state, error_code=error_code,
    ))


def test_peer_online():
    monitor = can_node.PeerMonitor(timeout_ms=3000)
    events = monitor.on_frame(heartbeat_frame(can.NODE_RRC), now_ms=100)

    assert len(events) == 1
    event = can.decode_event(events[0])
    assert event.src == can.NODE_JETSON
    assert event.dest == can.NODE_BROADCAST
    assert event.event_code == can.EVENT_NODE_ONLINE
    assert event.event_data == can.NODE_RRC
    assert event.timestamp_ms == 100
    assert monitor.is_online(can.NODE_RRC)


def test_peer_duplicate_heartbeat_no_event():
    monitor = can_node.PeerMonitor(timeout_ms=3000)
    monitor.on_frame(heartbeat_frame(can.NODE_RRC), now_ms=0)
    assert monitor.on_frame(heartbeat_frame(can.NODE_RRC), now_ms=1000) == []
    assert monitor.status()[can.NODE_RRC].last_seen_ms == 1000


def test_peer_offline_once():
    monitor = can_node.PeerMonitor(timeout_ms=3000)
    monitor.on_frame(heartbeat_frame(can.NODE_RRC), now_ms=0)

    assert monitor.poll(3000) == []  # 恰好 3 s 不判离线
    events = monitor.poll(3001)
    assert len(events) == 1
    event = can.decode_event(events[0])
    assert event.event_code == can.EVENT_NODE_OFFLINE
    assert event.event_data == can.NODE_RRC
    assert not monitor.is_online(can.NODE_RRC)

    # 不重复发离线事件
    assert monitor.poll(5000) == []


def test_peer_reonline():
    monitor = can_node.PeerMonitor(timeout_ms=3000)
    monitor.on_frame(heartbeat_frame(can.NODE_RRC), now_ms=0)
    monitor.poll(3001)

    events = monitor.on_frame(heartbeat_frame(can.NODE_RRC), now_ms=4000)
    assert len(events) == 1
    assert can.decode_event(events[0]).event_code == can.EVENT_NODE_ONLINE
    assert monitor.is_online(can.NODE_RRC)


def test_peer_ignores_self_and_non_heartbeat():
    monitor = can_node.PeerMonitor(timeout_ms=3000)
    assert monitor.on_frame(heartbeat_frame(can.NODE_JETSON), now_ms=0) == []
    assert monitor.on_frame(can.encode_command(can.ping()), now_ms=0) == []


def test_peer_status_fields():
    monitor = can_node.PeerMonitor(timeout_ms=3000)
    monitor.on_frame(heartbeat_frame(can.NODE_RRC, can.STATE_WARN, 5), now_ms=10)

    peer = monitor.status()[can.NODE_RRC]
    assert peer.node_id == can.NODE_RRC
    assert peer.online
    assert peer.last_seen_ms == 10
    assert peer.state == can.STATE_WARN
    assert peer.error_code == 5
    assert monitor.online_ids() == [can.NODE_RRC]


def test_peer_bad_heartbeat_ignored():
    monitor = can_node.PeerMonitor(timeout_ms=3000)
    bad = can.CanFrame(can.ID_HEARTBEAT, b"\x00" * 7)
    assert monitor.on_frame(bad, now_ms=0) == []
