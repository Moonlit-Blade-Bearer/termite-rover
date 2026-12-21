#!/usr/bin/env python3
"""vision_core 纯逻辑测试（不需要 ROS/串口/K230）。"""
import pytest

from termite_bringup import vision_core as core


# ---------------------------------------------------------------- CRC / 行解析


def test_crc16_known_vector():
    assert core.crc16(b"123456789") == 0x29B1


def test_parse_line_ok_with_commas():
    payload = b'{"w":640,"h":360,"d":[["person",320,180,64,36,0.9]],"t":12345}'
    line = b"$D,7," + payload + b",c089"
    parsed = core.parse_line(line)

    assert parsed.status == core.LINE_OK
    assert parsed.seq == b"7"
    assert parsed.data["w"] == 640
    assert parsed.data["d"][0][0] == "person"


def test_parse_line_bad_crc():
    payload = b'{"w":640,"h":360,"d":[]}'
    assert core.parse_line(b"$D,1," + payload + b",0000").status == core.LINE_BAD_CRC
    assert core.parse_line(b"$D,1," + payload + b",zzzz").status == core.LINE_BAD_CRC


def test_parse_line_bad_json():
    payload = b"{bad"
    line = b"$D,2," + payload + b",3998"
    assert core.parse_line(line).status == core.LINE_BAD_JSON


def test_parse_line_non_object_json():
    payload = b"[]"
    line = b"$D,3," + payload + b"," + ("%04x" % core.crc16(payload)).encode()
    assert core.parse_line(line).status == core.LINE_BAD_JSON


def test_parse_line_ignore():
    assert core.parse_line(b"$READY").status == core.LINE_IGNORE
    assert core.parse_line(b"$D,7,not-enough").status == core.LINE_IGNORE
    assert core.parse_line(b"random").status == core.LINE_IGNORE


# ---------------------------------------------------------------- 检测框归一化


def test_parse_frame_normalizes():
    data = {
        "w": 640,
        "h": 360,
        "d": [["person", 320, 180, 64, 36, 0.9]],
        "t": 12345,
    }
    frame = core.parse_frame(data)

    assert frame.width == 640
    assert frame.height == 360
    assert frame.tick_ms == 12345.0
    assert len(frame.detections) == 1
    det = frame.detections[0]
    assert det.class_id == "person"
    assert det.center_x == pytest.approx(0.55)
    assert det.center_y == pytest.approx(0.55)
    assert det.size_x == pytest.approx(0.1)
    assert det.size_y == pytest.approx(0.1)
    assert det.score == pytest.approx(0.9)


def test_parse_frame_defaults_and_filters():
    data = {
        "w": 0,
        "h": -1,
        "d": [
            ["short"],
            "not-a-list",
            ["cat", 10, 20, 30, 40],
            ["dog", 0, 0, 64, 36, 0.5],
        ],
    }
    frame = core.parse_frame(data)

    assert frame.width == core.DEFAULT_WIDTH
    assert frame.height == core.DEFAULT_HEIGHT
    assert frame.tick_ms is None
    assert [d.class_id for d in frame.detections] == ["cat", "dog"]
    assert frame.detections[0].score == 1.0
    assert frame.detections[1].center_x == pytest.approx(0.05)
    assert frame.detections[1].center_y == pytest.approx(0.05)


def test_parse_frame_bad_inputs():
    with pytest.raises(ValueError):
        core.parse_frame([])

    with pytest.raises(ValueError):
        core.parse_frame({"d": [["person", "x", 0, 10, 10]]})


def test_parse_frame_non_list_dets():
    frame = core.parse_frame({"w": 100, "h": 50, "d": "bad"})
    assert frame.detections == ()
    assert frame.width == 100
    assert frame.height == 50


# ---------------------------------------------------------------- offset / stale


def test_offset_estimator_uses_minimum():
    est = core.OffsetEstimator(maxlen=200)
    assert est.update(1000, 10_000_000_000) == 10_000_000_000
    assert est.update(1010, 10_020_000_000) == 10_010_000_000
    assert est.jitter_ms() == pytest.approx(10.0)
    assert est.values == [9_000_000_000, 9_010_000_000]


def test_offset_estimator_maxlen_and_clear():
    est = core.OffsetEstimator(maxlen=2)
    est.update(1, 1_000_000)
    est.update(2, 2_000_000)
    est.update(3, 3_000_000)
    assert len(est.values) == 2
    est.clear()
    assert est.values == []
    assert est.jitter_ms() == 0.0


def test_offset_estimator_validation():
    with pytest.raises(ValueError):
        core.OffsetEstimator(maxlen=0)


def test_is_stale():
    assert not core.is_stale(0.0, 100.0, 3.0)
    assert not core.is_stale(100.0, 103.0, 3.0)
    assert core.is_stale(100.0, 103.001, 3.0)


# ---------------------------------------------------------------- pulse mapper


def test_pulse_mapper_pairs_and_maps():
    mapper = core.PulseMapper()
    mapper.add_edges([100.10, 101.02])
    assert mapper.map(1, 1000, 1200, 100.2) is None          # 只有 1 对
    assert mapper.pair_count == 1
    # 同一 pn 不重复配对
    mapper.map(1, 1000, 1500, 100.3)
    assert mapper.pair_count == 1
    assert mapper.map(2, 2000, 1500, 101.1) == int(round((100.10 + 0.92 * 0.5) * 1e9))
    assert mapper.pair_count == 2
    # 配对过旧（>2s）的边沿不参与配对，但不影响用已有两对做映射
    mapper.add_edges([110.0])
    assert mapper.map(3, 3000, 3000, 115.0) is not None
    assert mapper.pair_count == 2


def test_pulse_mapper_reset_edges_and_guards():
    mapper = core.PulseMapper(max_pairs=2)
    mapper.add_edges([1.0, 2.0, 3.0])
    mapper.map(1, 100, 100, 1.1)
    mapper.map(2, 200, 200, 2.1)
    assert mapper.pair_count == 2
    # 非法 pn/p 不产生新配对
    cnt = mapper.pair_count
    assert mapper.map(None, 300, 300, 3.1) is not None      # 仍可用已有最近两对映射
    assert mapper.map(3, None, 300, 3.1) is not None
    assert mapper.pair_count == cnt
    # 重置边沿后仍保留历史配对
    mapper.reset_edges()
    mapper.add_edge(10.0)
    mapper.map(4, 400, 350, 10.1)
    assert mapper.pair_count == 2
    # 超过 max_pairs 只保留最近两对
    mapper.add_edge(11.0)
    mapper.map(5, 500, 450, 11.1)
    assert mapper.pair_count == 2


def test_pulse_mapper_resets_when_pn_rewinds():
    mapper = core.PulseMapper()
    mapper.add_edges([10.0, 11.0])
    mapper.map(10, 10000, 10000, 10.1)
    mapper.map(11, 11000, 11000, 11.1)
    assert mapper.pair_count == 2
    # K230 重启：旧边沿超窗丢弃，新脉冲序号归零后重新攒两对
    mapper.add_edges([20.0])
    assert mapper.map(0, 50, 60, 20.1) is None
    assert mapper.pair_count == 0
    mapper.add_edges([21.0])
    assert mapper.map(1, 1050, 200, 21.1) is None
    assert mapper.pair_count == 1
    mapper.add_edges([22.0])
    assert mapper.map(2, 2050, 1500, 22.1) == int(round(21.45 * 1e9))
    assert mapper.pair_count == 2
