#!/usr/bin/env python3
"""radar_iq 解析/组帧/CSV 的单测（合成数据，不需要 TI 雷达硬件）。

覆盖与数据集格式强相关的约定：
  - 4 个天线各自独立的 8 字节 magic
  - 每包 8B magic + 4B 设备时间戳 + 20 bin x (Q,I) int16
  - 帧尾可选 "f\\r\\n" 分隔符，且允许跨串口读边界
  - CSV 列数 = 167（frame_id + 3 时间列 + 4 设备时间戳 + 4x20x2 I/Q）

运行：
    PYTHONPATH=ros2_ws/src/termite_bringup python -m pytest ros2_ws/src/termite_bringup/test -q
"""
import csv
import struct

import pytest

from termite_bringup.radar_iq import (
    MAGIC_WORDS,
    TRANSPORT_SEPARATOR,
    CaptureMetadata,
    FrameAssembler,
    PacketStreamParser,
    WideCsvFrameWriter,
    create_session_directory,
)

RANGE_BINS = 20
ANTENNAS = 4


def make_packet(antenna, device_ts, start=0):
    """构造一个雷达包：Q=start+bin, I=-(start+bin)。"""
    payload = bytearray()
    for b in range(RANGE_BINS):
        payload += struct.pack('<hh', start + b, -(start + b))
    return MAGIC_WORDS[antenna] + struct.pack('<I', device_ts) + bytes(payload)


def parse_one(data):
    parser = PacketStreamParser(range_bins=RANGE_BINS)
    packets = parser.feed(data, host_time_ns=123)
    assert len(packets) == 1
    return packets[0]


def complete_frame(ts0=100):
    assembler = FrameAssembler(antenna_count=ANTENNAS, range_bins=RANGE_BINS)
    frame = None
    for antenna in range(ANTENNAS):
        frame = assembler.add(parse_one(make_packet(antenna, ts0 + antenna)))
    assert frame is not None
    return frame


def test_parse_packet_fields_and_iq_order():
    packet = parse_one(make_packet(2, 987654, start=100))
    assert packet.antenna_id == 2
    assert packet.device_timestamp == 987654
    assert packet.iq.shape == (RANGE_BINS, 2)
    # 固件存的是 [Q, I]，解析后要还原成 [I, Q]
    assert packet.iq[0].tolist() == [-100, 100]
    assert packet.iq[19].tolist() == [-119, 119]


def test_stream_split_at_every_byte():
    data = make_packet(3, 42, start=5)
    parser = PacketStreamParser(range_bins=RANGE_BINS)
    packets = []
    for byte in data:
        packets.extend(parser.feed(bytes([byte])))
    assert len(packets) == 1
    assert parser.discarded_bytes == 0
    assert parser.parsed_packets == 1


def test_transport_separator_is_consumed():
    data = make_packet(0, 1) + TRANSPORT_SEPARATOR + make_packet(1, 2)
    parser = PacketStreamParser(range_bins=RANGE_BINS)
    packets = parser.feed(data)
    assert len(packets) == 2
    assert parser.transport_separator_bytes == len(TRANSPORT_SEPARATOR)
    assert parser.discarded_bytes == 0


def test_transport_separator_split_across_reads():
    parser = PacketStreamParser(range_bins=RANGE_BINS)
    first = parser.feed(make_packet(0, 1) + b'f')
    second = parser.feed(b'\r\n' + make_packet(1, 2))
    assert len(first) == 1
    assert len(second) == 1
    assert parser.transport_separator_bytes == len(TRANSPORT_SEPARATOR)
    assert parser.discarded_bytes == 0


def test_garbage_prefix_is_counted_and_skipped():
    parser = PacketStreamParser(range_bins=RANGE_BINS)
    packets = parser.feed(b'\xde\xad\xbe\xef' + make_packet(0, 7))
    assert len(packets) == 1
    assert parser.discarded_bytes == 4


def test_invalid_range_bins_rejected():
    with pytest.raises(ValueError):
        PacketStreamParser(range_bins=0)


def test_frame_assembler_builds_complete_frame():
    frame = complete_frame(ts0=100)
    assert frame.frame_id == 0
    assert frame.device_timestamps == (100, 101, 102, 103)
    assert frame.iq.shape == (ANTENNAS, RANGE_BINS, 2)
    # 各天线数据按 1..4 顺序堆叠
    assert frame.iq[0, 0].tolist() == [0, 0]
    assert frame.iq[3, 0].tolist() == [0, 0]


def test_frame_ids_increment():
    assembler = FrameAssembler(antenna_count=ANTENNAS, range_bins=RANGE_BINS)
    frames = []
    for _ in range(2):
        for antenna in range(ANTENNAS):
            frame = assembler.add(parse_one(make_packet(antenna, 1)))
            if frame is not None:
                frames.append(frame)
    assert [f.frame_id for f in frames] == [0, 1]


def test_incomplete_frame_counted_when_antenna0_restarts():
    assembler = FrameAssembler(antenna_count=ANTENNAS, range_bins=RANGE_BINS)
    assert assembler.add(parse_one(make_packet(0, 1))) is None
    # 第二帧的 antenna0 到来，上一帧不完整
    assert assembler.add(parse_one(make_packet(0, 2))) is None
    assert assembler.incomplete_frames == 1

    frame = None
    for antenna in (1, 2, 3):
        frame = assembler.add(parse_one(make_packet(antenna, 10 + antenna)))
    assert frame is not None
    assert frame.device_timestamps[0] == 2


def test_out_of_order_packets_do_not_complete_frame():
    assembler = FrameAssembler(antenna_count=ANTENNAS, range_bins=RANGE_BINS)
    assembler.add(parse_one(make_packet(0, 1)))
    assert assembler.add(parse_one(make_packet(2, 3))) is None
    assert assembler.out_of_order_packets == 1
    assert assembler.incomplete_frames == 0


def test_finish_accounts_partial_frame():
    assembler = FrameAssembler(antenna_count=ANTENNAS, range_bins=RANGE_BINS)
    assembler.add(parse_one(make_packet(0, 1)))
    assembler.finish()
    assert assembler.incomplete_frames == 1


def test_csv_header_has_167_columns(tmp_path):
    metadata = CaptureMetadata('session', range_bins=RANGE_BINS, antenna_count=ANTENNAS)
    writer = WideCsvFrameWriter(tmp_path, metadata, flush_every_frames=1)
    assert len(writer.header) == 167
    assert writer.header[:3] == ['frame_id', 'host_time_ns', 'host_time_iso_utc']

    writer.write(complete_frame())
    writer.close()

    path = tmp_path / 'range_fft_iq_part_0000.csv'
    with path.open(newline='', encoding='utf-8') as fh:
        rows = list(csv.reader(fh))
    assert len(rows) == 2
    assert all(len(row) == 167 for row in rows)
    assert rows[1][0] == '0'


def test_csv_rotation(tmp_path):
    metadata = CaptureMetadata('session', range_bins=RANGE_BINS, antenna_count=ANTENNAS)
    writer = WideCsvFrameWriter(
        tmp_path, metadata, flush_every_frames=100, rotate_every_frames=2)
    for _ in range(3):
        writer.write(complete_frame())
    writer.close()

    def count_rows(name):
        with (tmp_path / name).open(newline='', encoding='utf-8') as fh:
            return sum(1 for _ in csv.reader(fh))

    # 每个文件都有 1 行表头；2 帧后轮转
    assert count_rows('range_fft_iq_part_0000.csv') == 3
    assert count_rows('range_fft_iq_part_0001.csv') == 2


def test_session_directory_sanitizes_name(tmp_path):
    session_dir = create_session_directory(tmp_path, 'a b/c')
    assert session_dir.is_dir()
    assert session_dir.name.endswith('_a_b_c')
