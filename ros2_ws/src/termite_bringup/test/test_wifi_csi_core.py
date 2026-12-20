#!/usr/bin/env python3
"""wifi_csi_core 纯逻辑单测。"""
import math
import struct

import pytest

from termite_bringup.wifi_csi_core import (
    MAGIC,
    STATS_LENGTH,
    TYPE_CSI,
    TYPE_STATS,
    WifiCsiFrame,
    WifiCsiStats,
    FrameParser,
    build_frame,
    build_stats_frame,
    counter_deltas,
    crc16_ccitt,
    csi_amplitude_phase,
    csi_iq_pairs,
    csi_mean_amplitude,
    csi_to_int8_list,
    format_mac,
    parse_mac,
    parse_stats,
    seq_gap_dropped,
)


def _frame(seq=1, ts=123456, csi=b'\x01\x02\x03\x04', rssi=-42):
    return build_frame(seq, ts, '3c:67:c9:36:8e:e3', 4, rssi, rate=11,
                       sig_mode=1, mcs=3, noise_floor=-90, agc_gain=7,
                       ant=0, csi=csi)


def test_crc16_ccitt_known_value():
    assert crc16_ccitt(b'123456789') == 0x29B1
    assert crc16_ccitt(b'') == 0xFFFF


def test_mac_helpers():
    raw = parse_mac('3C:67:C9:36:8E:E3')
    assert raw == bytes([0x3C, 0x67, 0xC9, 0x36, 0x8E, 0xE3])
    assert format_mac(raw) == '3c:67:c9:36:8e:e3'
    assert parse_mac('3c-67-c9-36-8e-e3') == raw
    with pytest.raises(ValueError):
        parse_mac('3c:67:c9')
    with pytest.raises(ValueError):
        parse_mac('zz:67:c9:36:8e:e3')
    with pytest.raises(ValueError):
        format_mac([1, 2, 3])


def test_build_and_parse_roundtrip():
    raw = _frame(seq=77, ts=0x12345678, csi=b'\x00' * 384)
    assert raw[:2] == MAGIC
    assert len(raw) == 28 + 384 + 2
    parser = FrameParser()
    frames = parser.feed(raw)
    assert len(frames) == 1
    f = frames[0]
    assert isinstance(f, WifiCsiFrame)
    assert f.seq == 77
    assert f.timestamp == 0x12345678
    assert f.mac == '3c:67:c9:36:8e:e3'
    assert f.channel == 4
    assert f.rssi == -42
    assert f.rate == 11
    assert f.sig_mode == 1
    assert f.mcs == 3
    assert f.noise_floor == -90
    assert f.agc_gain == 7
    assert f.ant == 0
    assert f.csi == b'\x00' * 384
    assert parser.frames == 1
    assert parser.bad_crc == 0
    assert parser.bad_length == 0


def test_build_frame_accepts_bytes_mac_and_limits():
    raw = build_frame(1, 2, bytes([1, 2, 3, 4, 5, 6]), 1, -1)
    assert FrameParser().feed(raw)[0].mac == '01:02:03:04:05:06'
    with pytest.raises(ValueError):
        build_frame(1, 2, '01:02:03', 1, -1)
    with pytest.raises(ValueError):
        build_frame(1, 2, '01:02:03:04:05:06', 1, -1, csi=b'x' * 2049)


def test_parser_handles_chunks_and_multiple_frames():
    a = _frame(seq=1, csi=b'\x10' * 16)
    b = _frame(seq=2, csi=b'\x20' * 32)
    parser = FrameParser()
    frames = []
    for i in range(0, len(a) + len(b), 7):
        frames.extend(parser.feed((a + b)[i:i + 7]))
    assert [f.seq for f in frames] == [1, 2]
    assert [len(f.csi) for f in frames] == [16, 32]


def test_parser_skips_garbage_and_resyncs():
    a = _frame(seq=1)
    b = _frame(seq=2)
    parser = FrameParser()
    frames = parser.feed(b'hello\x00\xff' + a + b'\xa5' + b + b'trailing')
    assert [f.seq for f in frames] == [1, 2]
    assert parser.skipped_bytes >= 8


def test_parser_bad_crc_and_bad_length():
    raw = bytearray(_frame(seq=1))
    raw[-1] ^= 0xFF
    parser = FrameParser(max_csi_length=100)
    assert parser.feed(bytes(raw)) == []
    assert parser.bad_crc == 1
    # 长度超上限（在 header 里把 csi_len 写成 0xFFFF）
    bad = bytearray(_frame(seq=2))
    struct.pack_into('<H', bad, 26, 0xFFFF)
    assert parser.feed(bytes(bad)) == []
    assert parser.bad_length == 1
    # 错误 version / type
    bad2 = bytearray(_frame(seq=3))
    bad2[2] = 9
    assert parser.feed(bytes(bad2)) == []
    assert parser.bad_length == 2
    bad3 = bytearray(_frame(seq=4))
    bad3[3] = 9
    assert parser.feed(bytes(bad3)) == []
    assert parser.bad_length == 3
    assert parser.feed(_frame(seq=5))[0].seq == 5


def test_parser_reset_and_keep_magic_prefix():
    parser = FrameParser()
    assert parser.feed(b'\xa5') == []
    assert parser.buf == bytearray(b'\xa5')
    assert parser.feed(b'junk') == []
    assert parser.buf == bytearray()
    parser.feed(b'abc')
    parser.reset()
    assert parser.buf == bytearray()


def test_csi_feature_helpers():
    assert csi_to_int8_list(b'\x00\x7f\x80\xff') == [0, 127, -128, -1]
    pairs = csi_iq_pairs(b'\x01\x02\xff\xfe\x7f')
    assert pairs == [(1, 2), (-1, -2)]
    amps, phases = csi_amplitude_phase(b'\x03\x04\x00\x00')
    assert amps == [pytest.approx(5.0), 0.0]
    assert phases[0] == pytest.approx(math.atan2(3.0, 4.0))
    assert phases[1] == 0.0


def test_csi_mean_amplitude():
    # (imag, real): (0,4)->4, (3,0)->3, (0,-4)->4
    assert csi_mean_amplitude(bytes([0, 4, 3, 0, 0, 0xFC])) == pytest.approx(11.0 / 3.0)
    assert csi_mean_amplitude(b'') == 0.0


def test_seq_gap_dropped():
    assert seq_gap_dropped(1, 2) == 0
    assert seq_gap_dropped(5, 5) == 0
    assert seq_gap_dropped(5, 4) == 0
    assert seq_gap_dropped(5, 9) == 3
    assert seq_gap_dropped(0xFFFFFFFE, 2) == 3
    assert seq_gap_dropped(100, 0) == 0


def test_stats_frame_roundtrip_and_interleave():
    stats = build_stats_frame(500, 1234, 500, 3, 501, 7, 48, 5123)
    assert stats[3] == TYPE_STATS
    assert len(stats) == 28 + STATS_LENGTH + 2
    csi = _frame(seq=500)
    parser = FrameParser()
    frames = parser.feed(csi + stats + _frame(seq=501))
    assert len(frames) == 3
    assert isinstance(frames[0], WifiCsiFrame)
    assert isinstance(frames[1], WifiCsiStats)
    assert isinstance(frames[2], WifiCsiFrame)
    st = frames[1]
    assert (st.seq, st.timestamp) == (500, 1234)
    assert (st.callbacks, st.dropped, st.udp_packets) == (500, 3, 501)
    assert (st.queue_high_water, st.queue_capacity, st.max_tx_us) == (7, 48, 5123)
    assert parser.frames == 3
    assert parser.bad_crc == 0
    assert parser.bad_length == 0
    assert parser.skipped_bytes == 0


def test_stats_frame_chunked_and_bad_length():
    stats = build_stats_frame(1, 2, 3, 4, 5, 6, 7, 8)
    parser = FrameParser()
    got = []
    for i in range(len(stats)):
        got.extend(parser.feed(stats[i:i + 1]))
    assert len(got) == 1
    assert isinstance(got[0], WifiCsiStats)
    assert got[0].max_tx_us == 8

    # 统计帧 csi_len 不是 STATS_LENGTH → bad_length 并重新同步
    # 构造一个总长正确的坏统计帧（type=2 但长度 4）
    payload = b'\x01\x02\x03\x04'
    hdr = bytearray(MAGIC + bytes([1, TYPE_STATS]) + struct.pack('<II', 1, 2)
                     + b'\x00' * 6 + struct.pack('<BbBBBbBBH', 0, 0, 0, 0, 0, 0, 0, 0, 4)
                     + payload)
    raw = bytes(hdr) + struct.pack('<H', crc16_ccitt(bytes(hdr[2:])))
    p2 = FrameParser()
    assert p2.feed(raw) == []
    assert p2.bad_length == 1
    assert p2.feed(_frame(seq=9))[0].seq == 9


def test_parse_stats_and_build_validation():
    with pytest.raises(ValueError):
        parse_stats(1, 2, b'\x00' * 19)
    with pytest.raises(ValueError):
        build_stats_frame(1, 2, -1, 0, 0, 0, 8, 0)
    with pytest.raises(ValueError):
        build_stats_frame(1, 2, 0, 0, 0, 0x10000, 8, 0)


def test_type_csi_constant():
    assert TYPE_CSI == 1


def test_counter_deltas():
    prev = {'a': 10, 'b': 5, 'c': 100}
    curr = {'a': 13, 'b': 5, 'c': 2}
    assert counter_deltas(prev, curr) == {'a': 3, 'b': 0, 'c': 0}
    # 第一次上报 prev 为空：以 curr 自身为基准（增量为 0）
    assert counter_deltas({}, {'a': 7}) == {'a': 0}
    assert counter_deltas({'x': 1}, {'x': 2, 'y': 4}) == {'x': 1, 'y': 0}
