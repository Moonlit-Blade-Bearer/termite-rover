#!/usr/bin/env python3
"""mDNS 单发单收解析器（零依赖，用于发现 CSI 板自动获取的 IP）。"""
import socket
import struct
import time
from typing import List, Optional, Tuple

MDNS_ADDR = '224.0.0.251'
MDNS_PORT = 5353
QU_BIT = 0x8000  # 置位时要求应答方单播回源端口，避免必须绑定 5353/加入组播组


def build_a_query(hostname: str, txid: int = 0) -> bytes:
    """构造一条 mDNS A 查询（单问题、QU 置位）。"""
    if not hostname.endswith('.'):
        hostname += '.'
    qname = b''.join(
        bytes([len(p)]) + p.encode('utf-8') for p in hostname.split('.')
    )
    if not qname.endswith(b'\x00'):
        qname += b'\x00'
    header = struct.pack('!HHHHHH', int(txid) & 0xFFFF, QU_BIT, 1, 0, 0, 0)
    return header + qname + struct.pack('!HH', 1, 1)  # TYPE A, CLASS IN


def _decode_name(data: bytes, pos: int, max_jumps: int = 20) -> Tuple[str, int]:
    """解码 DNS 名称（支持 0xC0 压缩指针）。"""
    labels = []
    end = -1
    jumps = 0
    while jumps <= max_jumps:
        if pos >= len(data):
            raise ValueError('name out of range')
        length = data[pos]
        if length == 0:
            pos += 1
            break
        if length & 0xC0 == 0xC0:
            if pos + 1 >= len(data):
                raise ValueError('compression pointer out of range')
            ptr = ((length & 0x3F) << 8) | data[pos + 1]
            if end < 0:
                end = pos + 2
            pos = ptr
            jumps += 1
            continue
        pos += 1
        if pos + length > len(data):
            raise ValueError('label out of range')
        labels.append(data[pos:pos + length].decode('utf-8', 'replace'))
        pos += length
    name = '.'.join(labels)
    if not name.endswith('.'):
        name += '.'
    return name, (end if end >= 0 else pos)


def parse_a_reply(data: bytes, expected_hostname: str) -> List[str]:
    """从 mDNS 应答包中解析 expected_hostname 的 A 记录，返回 IPv4 列表。"""
    if len(data) < 12:
        return []
    try:
        _txid, _flags, qd, an, _ns, _ar = struct.unpack('!HHHHHH', data[:12])
    except struct.error:
        return []
    pos = 12
    try:
        for _ in range(qd):
            _, pos = _decode_name(data, pos)
            if pos + 4 > len(data):
                return []
            pos += 4  # qtype + qclass
    except ValueError:
        return []

    expected = expected_hostname
    if not expected.endswith('.'):
        expected += '.'
    expected = expected.lower()

    ips: List[str] = []
    for _ in range(an):
        try:
            name, pos = _decode_name(data, pos)
            if pos + 10 > len(data):
                break
            rtype, _rclass, _ttl, rdlen = struct.unpack('!HHIH', data[pos:pos + 10])
            pos += 10
            rdata = data[pos:pos + rdlen]
            pos += rdlen
        except (ValueError, struct.error):
            break
        if name.lower() == expected and rtype == 1 and rdlen == 4:
            ips.append(socket.inet_ntoa(rdata))
    return ips


def resolve_a(hostname: str, timeout: float = 2.0) -> Optional[str]:
    """发送一次 mDNS A 查询并返回第一个 IPv4；没有应答返回 None。

    用临时源端口 + QU 位：ESP32 Arduino 的 mDNS 应答器会单播回源端口，
    因此不需要 root、也不需要绑定 5353 或加入组播组。
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    ips: List[str] = []
    try:
        sock.settimeout(0.8)
        sock.sendto(build_a_query(hostname), (MDNS_ADDR, MDNS_PORT))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            sock.settimeout(max(0.05, deadline - time.monotonic()))
            try:
                data, _addr = sock.recvfrom(4096)
            except socket.timeout:
                break
            got = parse_a_reply(data, hostname)
            if got:
                ips = got
                break
    except OSError:
        pass
    finally:
        sock.close()
    return sorted(set(ips))[0] if ips else None


__all__ = [
    'MDNS_ADDR', 'MDNS_PORT', 'QU_BIT',
    'build_a_query', 'parse_a_reply', 'resolve_a',
]
