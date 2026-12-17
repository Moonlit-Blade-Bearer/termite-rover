#!/usr/bin/env python3
"""wifi_csi_core 纯逻辑单测。"""
import math
import struct

import pytest

from termite_bringup.wifi_csi_core import (
    MAGIC,
    WifiCsiFrame,
    FrameParser,
    build_frame,
    crc16_ccitt,
    csi_amplitude_phase,
    csi_iq_pairs,
    csi_mean_amplitude,
    csi_to_int8_list,
    format_mac,
    parse_mac,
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
