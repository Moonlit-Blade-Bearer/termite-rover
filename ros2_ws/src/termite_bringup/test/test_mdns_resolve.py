#!/usr/bin/env python3
"""mdns_resolve 纯逻辑单测（不依赖网络）。"""
import socket
import struct

from termite_bringup.mdns_resolve import build_a_query, parse_a_reply


def _encode_name(name):
    return b''.join(bytes([len(p)]) + p.encode() for p in name.split('.'))


def _make_reply(hostname, ips, answers_extra=()):
    """构造最小 mDNS 应答：1 个问题 + N 个答案（A 记录，名字用压缩指针 0xC00C）。"""
    qname = _encode_name(hostname) + b'\x00'
    answers = b''
    for ip in answers_extra:
        rdata = socket.inet_aton(ip)
        answers += b'\xc0\x0c' + struct.pack('!HHIH', 1, 1, 60, 4) + rdata
    header = struct.pack('!HHHHHH', 0x1234, 0x8400, 1, len(answers_extra), 0, 0)
    return header + qname + struct.pack('!HH', 1, 1) + answers


def test_build_query_layout():
    data = build_a_query('termite-esp32s3.local', txid=0xAB12)
    tid, flags, qd, an, ns, ar = struct.unpack('!HHHHHH', data[:12])
    assert tid == 0xAB12
    assert flags & 0x8000  # QU 位
    assert (qd, an, ns, ar) == (1, 0, 0, 0)
    # 问题段：名字 + A + IN
    assert data[12:12 + len(_encode_name('termite-esp32s3.local'))] == \
        _encode_name('termite-esp32s3.local')
    tail = data[-4:]
    assert struct.unpack('!HH', tail) == (1, 1)


def test_build_query_appends_root_dot():
    a = build_a_query('foo.local')
    b = build_a_query('foo.local.')
    assert a == b


def test_parse_a_reply_matches_hostname():
    reply = _make_reply('termite-esp32s3.local', [], answers_extra=('192.168.0.107',))
    ips = parse_a_reply(reply, 'termite-esp32s3.local')
    assert ips == ['192.168.0.107']


def test_parse_a_reply_ignores_other_names_and_types():
    # 答案里混入别的名字（PTR/别的 A）和别的类型，只取目标 A 记录
    qname = _encode_name('a.local') + b'\x00'
    other = _encode_name('other.local')
    ans = b''
    ans += b'\xc0\x0c' + struct.pack('!HHIH', 1, 1, 60, 4) + socket.inet_aton('192.168.0.1')
    ans += other + b'\x00' + struct.pack('!HHIH', 1, 1, 60, 4) + socket.inet_aton('10.0.0.9')
    ans += b'\xc0\x0c' + struct.pack('!HHIH', 16, 1, 60, 6) + b'\x04test\x00\x00'
    header = struct.pack('!HHHHHH', 0x1234, 0x8400, 1, 3, 0, 0)
    reply = header + qname + struct.pack('!HH', 1, 1) + ans
    assert parse_a_reply(reply, 'a.local') == ['192.168.0.1']


def test_parse_a_reply_trailing_dot_variants():
    reply = _make_reply('b.local', [], answers_extra=('192.168.0.50',))
    assert parse_a_reply(reply, 'b.local') == ['192.168.0.50']
    assert parse_a_reply(reply, 'b.local.') == ['192.168.0.50']
    assert parse_a_reply(reply, 'B.LOCAL') == ['192.168.0.50']


def test_parse_a_reply_no_match_returns_empty():
    reply = _make_reply('c.local', [], answers_extra=('192.168.0.1',))
    assert parse_a_reply(reply, 'missing.local') == []


def test_parse_a_reply_malformed_returns_empty():
    assert parse_a_reply(b'', 'a.local') == []
    assert parse_a_reply(b'\x00' * 8, 'a.local') == []
    # 压缩指针循环
    loop = struct.pack('!HHHHHH', 0, 0x8400, 1, 1, 0, 0) + b'\xc0\x0c\x00\x01' \
        + struct.pack('!HH', 1, 1) + b'\xc0\x0c' + struct.pack('!HHIH', 1, 1, 60, 4) + b'\x01\x02\x03\x04'
    assert parse_a_reply(loop, 'x.local') == []
