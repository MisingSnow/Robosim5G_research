#!/usr/bin/env python3
"""Passive RCC-side IPv4 observer, runnable from its source with python -c.

The worker observes one Ethernet interface with NET_RAW, never sends packets,
and exports counters only. UE-address matches and possible UPF-NAT traffic are
separate categories: a packet with the UPF's address is not proof of its UE.
No local project modules are required in the disposable observer container.
"""

import collections
import ctypes
import json
import select
import signal
import socket
import struct
import sys
import time


def decode_ip_packet(frame):
    """Decode one complete Ethernet/IPv4 packet, without retaining its payload.

    IP bytes exclude Ethernet headers/padding. Fragments count as IP packets,
    not reassembled messages. Only a first fragment can contain a UDP header.
    """
    offset = 14
    if len(frame) < offset + 20 or frame[12:14] != b"\x08\x00":
        return None
    if frame[offset] >> 4 != 4:
        return None
    header_size = (frame[offset] & 15) * 4
    total = struct.unpack_from("!H", frame, offset + 2)[0]
    if header_size < 20 or total < header_size or len(frame) < offset + total:
        return None
    fragment = struct.unpack_from("!H", frame, offset + 6)[0]
    packet = {
        "src": socket.inet_ntoa(frame[offset + 12:offset + 16]),
        "dst": socket.inet_ntoa(frame[offset + 16:offset + 20]),
        "protocol": frame[offset + 9],
        "size": total,
        "id": struct.unpack_from("!H", frame, offset + 4)[0],
        "fragment_offset": fragment & 0x1fff,
        "more_fragments": bool(fragment & 0x2000),
        "udp_ports": None,
        "rtps": False,
    }
    if packet["protocol"] == 17 and not packet["fragment_offset"]:
        udp = offset + header_size
        end = offset + total
        if udp + 8 > end:
            return None
        sport, dport, udp_size = struct.unpack_from("!HHH", frame, udp)
        if udp_size < 8 or (not packet["more_fragments"] and udp + udp_size > end):
            return None
        packet["udp_ports"] = (sport, dport)
        packet["rtps"] = bool(
            udp_size >= 12 and udp + 12 <= end
            and frame[udp + 8:udp + 12] == b"RTPS"
        )
    return packet


def classify_addresses(packet, ue_ip, rcc_ip, upf_ip):
    """Return (direction, address evidence), or None for other RCC traffic."""
    endpoints = (packet["src"], packet["dst"])
    if endpoints == (ue_ip, rcc_ip):
        return "up", "ue"
    if endpoints == (rcc_ip, ue_ip):
        return "down", "ue"
    if endpoints == (upf_ip, rcc_ip):
        return "up", "nat_candidate"
    if endpoints == (rcc_ip, upf_ip):
        return "down", "nat_candidate"
    return None


class CaptureCounters:
    """Accumulate evidence while excluding GTP-U and ambiguous UDP fragments.

    The bounded TTL cache remembers only a fragmented UDP datagram's tuple,
    IP ID, expiry and whether its first fragment used port 2152. It neither
    stores payload nor reassembles packets. Unknown later UDP fragments are
    counted separately, never presented as target traffic or capture drops.
    """

    def __init__(self, ue_ip, rcc_ip, upf_ip, fragment_ttl=30.0, max_fragments=4096):
        self.ue_ip, self.rcc_ip, self.upf_ip = ue_ip, rcc_ip, upf_ip
        self.fragment_ttl = fragment_ttl
        self.max_fragments = max_fragments
        self.counters = {
            direction: {"packets": 0, "bytes": 0, "rtps_packets": 0,
                        "ue_packets": 0, "nat_candidate_packets": 0}
            for direction in ("up", "down")
        }
        self.last_seen = {"up": None, "down": None}
        self.other_packets = 0
        self.unknown_fragment_packets = 0
        self._udp_fragments = collections.OrderedDict()

    def _remember_fragment(self, key, now, excluded):
        self._udp_fragments.pop(key, None)
        self._udp_fragments[key] = (now + self.fragment_ttl, excluded)
        while self._udp_fragments:
            _, (expiry, _) = next(iter(self._udp_fragments.items()))
            if expiry > now and len(self._udp_fragments) <= self.max_fragments:
                break
            self._udp_fragments.popitem(last=False)

    def add(self, frame, monotonic=None, wall_time=None):
        """Count one frame; return its (direction, category) when accepted."""
        packet = decode_ip_packet(frame)
        category = classify_addresses(packet, self.ue_ip, self.rcc_ip, self.upf_ip) if packet else None
        if not category:
            self.other_packets += 1
            return None
        now = time.monotonic() if monotonic is None else monotonic
        if packet["protocol"] == 17:
            key = (packet["src"], packet["dst"], 17, packet["id"])
            if packet["fragment_offset"]:
                known = self._udp_fragments.get(key)
                if known is None or known[0] <= now:
                    self._udp_fragments.pop(key, None)
                    self.unknown_fragment_packets += 1
                    return None
                excluded = known[1]
            else:
                excluded = 2152 in packet["udp_ports"]
                if packet["more_fragments"]:
                    self._remember_fragment(key, now, excluded)
            if excluded:
                self.other_packets += 1
                return None
        direction, evidence = category
        counts = self.counters[direction]
        counts["packets"] += 1
        counts["bytes"] += packet["size"]
        counts["rtps_packets"] += int(packet["rtps"])
        counts[evidence + "_packets"] += 1
        self.last_seen[direction] = time.time() if wall_time is None else wall_time
        return category


def attach_filter(sock, rcc_ip):
    """Classic BPF: Ethernet/IPv4 with source or destination equal to RCC."""
    class Filter(ctypes.Structure):
        _fields_ = [("code", ctypes.c_ushort), ("jt", ctypes.c_ubyte),
                    ("jf", ctypes.c_ubyte), ("k", ctypes.c_uint)]

    class Program(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ushort), ("filters", ctypes.POINTER(Filter))]

    address = struct.unpack("!I", socket.inet_aton(rcc_ip))[0]
    instructions = [
        (0x28, 0, 0, 12), (0x15, 0, 5, 0x0800),
        (0x20, 0, 0, 26), (0x15, 2, 0, address),
        (0x20, 0, 0, 30), (0x15, 0, 1, address),
        (0x06, 0, 0, 65549), (0x06, 0, 0, 0),
    ]
    filters = (Filter * len(instructions))(*(Filter(*row) for row in instructions))
    program = Program(len(instructions), filters)
    sock.setsockopt(socket.SOL_SOCKET, 26, bytes(program))  # SO_ATTACH_FILTER


def observe(interface, ue_ip, rcc_ip, upf_ip):
    running = True

    def stop(*_):
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    state = CaptureCounters(ue_ip, rcc_ip, upf_ip)
    dropped = 0
    # ETH_P_ALL observes ingress AND locally transmitted packets. Restricting
    # the socket to ETH_P_IP loses outgoing traffic; the BPF filter narrows it.
    with socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x0003)) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2 * 1024 * 1024)
        attach_filter(sock, rcc_ip)
        sock.bind((interface, 0))
        sock.setblocking(False)

        def report():
            nonlocal dropped
            try:
                _, lost = struct.unpack("II", sock.getsockopt(263, 6, 8))
                dropped += lost  # PACKET_STATISTICS resets after each read.
            except OSError:
                pass
            print(json.dumps({"type": "capture", "time": time.time(),
                              "monotonic": time.monotonic(), "counters": state.counters,
                              "last_seen": state.last_seen,
                              "other_packets": state.other_packets,
                              "unknown_fragment_packets": state.unknown_fragment_packets,
                              "capture_dropped": dropped}), flush=True)

        next_report = time.monotonic()
        while running:
            if select.select([sock], [], [], max(0, next_report - time.monotonic()))[0]:
                # Bound batches so busy links cannot starve heartbeat updates.
                for _ in range(256):
                    try:
                        frame = sock.recv(65549)
                    except BlockingIOError:
                        break
                    state.add(frame)
            if time.monotonic() >= next_report:
                report()
                next_report = time.monotonic() + 1.0
        report()


if __name__ == "__main__":
    try:
        observe(*sys.argv[1:])
    except Exception as exc:
        print(json.dumps({"type": "error", "message": str(exc)}), flush=True)
        sys.exit(1)
