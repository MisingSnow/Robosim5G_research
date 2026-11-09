#!/usr/bin/env python3
"""Passive IPv4 GTP-U observer; runs in a disposable, NET_RAW-only container.

One Ethernet interface is observed, avoiding the duplicates from `-i any`.
No packet contents are written to disk. Only counters leave this process.
"""

import ctypes
import json
import select
import signal
import socket
import struct
import sys
import time


def decode_ipv4(data, offset):
    if len(data) < offset + 20 or data[offset] >> 4 != 4:
        return None
    size = (data[offset] & 15) * 4
    total = struct.unpack_from("!H", data, offset + 2)[0]
    if size < 20 or total < size or len(data) < offset + size:
        return None
    return {
        "src": socket.inet_ntoa(data[offset + 12:offset + 16]),
        "dst": socket.inet_ntoa(data[offset + 16:offset + 20]),
        "protocol": data[offset + 9], "size": total,
        "payload": offset + size,
        "fragment_offset": struct.unpack_from("!H", data, offset + 6)[0] & 0x1fff,
        "more_fragments": bool(struct.unpack_from("!H", data, offset + 6)[0] & 0x2000),
    }


def decode_gtpu(frame):
    """Return a G-PDU's inner IPv4 metadata, including optional GTP extensions."""
    if len(frame) < 14 or frame[12:14] != b"\x08\x00":
        return None
    outer = decode_ipv4(frame, 14)
    if not outer or outer["protocol"] != 17 or outer["fragment_offset"] or outer["more_fragments"]:
        return None
    udp = outer["payload"]
    if len(frame) < udp + 16:
        return None
    sport, dport = struct.unpack_from("!HH", frame, udp)
    if 2152 not in (sport, dport):
        return None
    gtp = udp + 8
    flags, kind = frame[gtp:gtp + 2]
    if flags >> 5 != 1 or not flags & 0x10 or kind != 255:
        return None  # excludes GTP echo / control messages
    end = gtp + 8 + struct.unpack_from("!H", frame, gtp + 2)[0]
    position = gtp + 8
    if flags & 7:
        if len(frame) < position + 4 or end < position + 4:
            return None
        extension = frame[position + 3] if flags & 4 else 0
        position += 4
        for _ in range(32):
            if not extension:
                break
            if position >= min(len(frame), end):
                return None
            length = frame[position] * 4
            if length < 4 or position + length > min(len(frame), end):
                return None
            extension = frame[position + length - 1]
            position += length
        else:
            return None
    if position + 20 > min(len(frame), end):
        return None
    inner = decode_ipv4(frame, position)
    if not inner or position + inner["size"] > end:
        return None
    payload = inner["payload"]
    inner["rtps"] = bool(
        inner["protocol"] == 17 and not inner["fragment_offset"]
        and payload + 12 <= min(len(frame), end)
        and frame[payload + 8:payload + 12] == b"RTPS"
    )
    inner["outer_src"] = outer["src"]
    inner["outer_dst"] = outer["dst"]
    return inner


def attach_filter(sock):
    """Classic BPF: Ethernet / IPv4 / unfragmented UDP / either port 2152."""
    class Filter(ctypes.Structure):
        _fields_ = [("code", ctypes.c_ushort), ("jt", ctypes.c_ubyte),
                    ("jf", ctypes.c_ubyte), ("k", ctypes.c_uint)]

    class Program(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ushort), ("filters", ctypes.POINTER(Filter))]

    instructions = [
        (0x28, 0, 0, 12), (0x15, 0, 10, 0x0800),
        (0x30, 0, 0, 23), (0x15, 0, 8, 17),
        (0x28, 0, 0, 20), (0x45, 6, 0, 0x3fff),
        (0xb1, 0, 0, 14), (0x48, 0, 0, 14), (0x15, 2, 0, 2152),
        (0x48, 0, 0, 16), (0x15, 0, 1, 2152),
        (0x06, 0, 0, 512), (0x06, 0, 0, 0),
    ]
    filters = (Filter * len(instructions))(*(Filter(*row) for row in instructions))
    program = Program(len(instructions), filters)
    sock.setsockopt(socket.SOL_SOCKET, 26, bytes(program))  # SO_ATTACH_FILTER


def observe(interface, ue_ip, rcc_ip, gnb_ip, upf_ip):
    running = True

    def stop(*_):
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    counters = {name: {"packets": 0, "bytes": 0, "rtps_packets": 0}
                for name in ("up", "down")}
    last_seen = {"up": None, "down": None}
    other = 0
    dropped = 0
    # ETH_P_ALL is required for both ingress and locally transmitted packets;
    # a protocol-specific ETH_P_IP socket misses the gNB's outgoing uplink.
    # The attached kernel filter still admits only IPv4 UDP/2152 traffic.
    with socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x0003)) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2 * 1024 * 1024)
        attach_filter(sock)
        sock.bind((interface, 0))
        sock.setblocking(False)
        next_report = time.monotonic()
        while running:
            if select.select([sock], [], [], max(0, next_report - time.monotonic()))[0]:
                # Bound each batch so a busy link cannot starve heartbeat reports.
                for _ in range(256):
                    try:
                        frame = sock.recv(65535)
                    except BlockingIOError:
                        break
                    packet = decode_gtpu(frame)
                    if not packet:
                        continue
                    if (packet["src"], packet["dst"], packet["outer_src"], packet["outer_dst"]) == (
                            ue_ip, rcc_ip, gnb_ip, upf_ip):
                        direction = "up"
                    elif (packet["src"], packet["dst"], packet["outer_src"], packet["outer_dst"]) == (
                            rcc_ip, ue_ip, upf_ip, gnb_ip):
                        direction = "down"
                    else:
                        other += 1
                        continue
                    counters[direction]["packets"] += 1
                    counters[direction]["bytes"] += packet["size"]
                    counters[direction]["rtps_packets"] += int(packet["rtps"])
                    last_seen[direction] = time.time()
            if time.monotonic() >= next_report:
                try:
                    _, lost = struct.unpack("II", sock.getsockopt(263, 6, 8))
                    dropped += lost  # PACKET_STATISTICS resets on every read
                except OSError:
                    pass
                print(json.dumps({"type": "capture", "time": time.time(),
                                  "monotonic": time.monotonic(), "counters": counters,
                                  "last_seen": last_seen, "other_packets": other,
                                  "capture_dropped": dropped}), flush=True)
                next_report = time.monotonic() + 1.0


if __name__ == "__main__":
    try:
        observe(*sys.argv[1:])
    except Exception as exc:
        print(json.dumps({"type": "error", "message": str(exc)}), flush=True)
        sys.exit(1)
