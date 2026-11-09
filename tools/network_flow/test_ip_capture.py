#!/usr/bin/env python3
"""IPv4 evidence checks that run without Docker, Gazebo or root privileges."""

import socket
import struct
import unittest

from ip_capture_worker import CaptureCounters, decode_ip_packet


UE = "10.0.0.2"
RCC = "192.168.70.151"
UPF = "192.168.70.134"
OTHER_UE = "10.0.0.3"


def udp(payload=b"RTPSsample", sport=7410, dport=7411, length=None):
    return struct.pack("!HHHH", sport, dport, len(payload) + 8 if length is None else length, 0) + payload


def frame(src=UE, dst=RCC, payload=None, protocol=17, fragment=0, ip_id=123, options=b""):
    payload = udp() if payload is None else payload
    header_length = 20 + len(options)
    header = struct.pack("!BBHHHBBH4s4s", 0x40 | (header_length // 4), 0,
                         header_length + len(payload), ip_id, fragment,
                         64, protocol, 0, socket.inet_aton(src), socket.inet_aton(dst))
    return b"\x00" * 12 + b"\x08\x00" + header + options + payload


class IPv4CaptureTests(unittest.TestCase):
    def setUp(self):
        self.state = CaptureCounters(UE, RCC, UPF)

    def test_direct_ue_addresses_are_bidirectional_and_ip_bytes_only(self):
        up = frame()
        down = frame(src=RCC, dst=UE)
        self.assertEqual(self.state.add(up + b"\x00" * 20, wall_time=100), ("up", "ue"))
        self.assertEqual(self.state.add(down, wall_time=101), ("down", "ue"))
        for direction in ("up", "down"):
            self.assertEqual(self.state.counters[direction], {
                "packets": 1, "bytes": len(up) - 14, "rtps_packets": 1,
                "ue_packets": 1, "nat_candidate_packets": 0,
            })
        self.assertEqual(self.state.last_seen, {"up": 100, "down": 101})

    def test_upf_addresses_remain_nat_candidates_not_confirmed_ue(self):
        self.assertEqual(self.state.add(frame(src=UPF)), ("up", "nat_candidate"))
        self.assertEqual(self.state.add(frame(src=RCC, dst=UPF)), ("down", "nat_candidate"))
        for direction in ("up", "down"):
            counts = self.state.counters[direction]
            self.assertEqual(counts["nat_candidate_packets"], 1)
            self.assertEqual(counts["ue_packets"], 0)
            self.assertEqual(counts["packets"], 1)

    def test_tcp_and_icmp_are_ordinary_ip_packets_and_not_rtps(self):
        for protocol in (6, 1):
            self.state.add(frame(protocol=protocol, payload=b"RTPS" + b"\0" * 20))
        self.assertEqual(self.state.counters["up"]["packets"], 2)
        self.assertEqual(self.state.counters["up"]["rtps_packets"], 0)

    def test_rtps_magic_is_only_at_udp_payload_start_with_ipv4_options(self):
        self.assertTrue(decode_ip_packet(frame(options=b"\x01" * 12))["rtps"])
        self.assertFalse(decode_ip_packet(frame(payload=udp(b"xxxRTPS")))["rtps"])
        self.assertFalse(decode_ip_packet(frame(payload=udp(b"RTP")))["rtps"])
        self.assertFalse(decode_ip_packet(frame(payload=udp(b"RTPS", length=8)))["rtps"])

    def test_every_truncated_frame_is_rejected(self):
        data = frame(options=b"\x01" * 12)
        for end in range(len(data)):
            with self.subTest(end=end):
                self.assertIsNone(decode_ip_packet(data[:end]))
        self.assertIsNotNone(decode_ip_packet(data))

    def test_invalid_ipv4_and_udp_headers_are_rejected(self):
        original = frame()
        for index, value in ((12, 0x86), (14, 0x65), (14, 0x44)):
            data = bytearray(original)
            data[index] = value
            self.assertIsNone(decode_ip_packet(data))
        data = bytearray(original)
        struct.pack_into("!H", data, 16, 19)  # total length shorter than IP header
        self.assertIsNone(decode_ip_packet(data))
        self.assertIsNone(decode_ip_packet(frame(payload=b"\x00" * 7)))
        self.assertIsNone(decode_ip_packet(frame(payload=udp(length=7))))
        self.assertIsNone(decode_ip_packet(frame(payload=udp(length=100))))

    def test_non_target_traffic_does_not_illuminate_the_link(self):
        self.assertIsNone(self.state.add(frame(src=OTHER_UE)))
        self.assertIsNone(self.state.add(frame(dst=UPF)))
        self.assertIsNone(self.state.add(frame(src=RCC, dst="8.8.8.8")))
        self.assertEqual(self.state.other_packets, 3)
        self.assertEqual(self.state.counters["up"]["packets"], 0)
        self.assertEqual(self.state.counters["down"]["packets"], 0)

    def test_gtpu_is_excluded_with_either_udp_port(self):
        self.state.add(frame(payload=udp(sport=2152)))
        self.state.add(frame(src=RCC, dst=UPF, payload=udp(dport=2152)))
        self.assertEqual(self.state.other_packets, 2)
        self.assertEqual(self.state.counters["up"]["packets"], 0)
        self.assertEqual(self.state.counters["down"]["packets"], 0)

    def test_known_udp_fragments_count_ip_packets_without_false_rtps(self):
        # The first IP fragment holds only part of the original UDP datagram.
        first = frame(payload=udp(b"RTPS1234", length=32), fragment=0x2000)
        # The later fragment's bytes resemble a UDP header + RTPS, but aren't one.
        later = frame(payload=udp(b"RTPSxxxx"), fragment=2)
        self.state.add(first, monotonic=10)
        self.state.add(later, monotonic=11)
        counts = self.state.counters["up"]
        self.assertEqual(counts["packets"], 2)
        self.assertEqual(counts["bytes"], len(first) + len(later) - 28)
        self.assertEqual(counts["rtps_packets"], 1)
        self.assertEqual(self.state.unknown_fragment_packets, 0)

    def test_fragmented_gtpu_excludes_later_fragments_too(self):
        first = frame(payload=udp(b"12345678", sport=2152, length=32), fragment=0x2000)
        self.state.add(first, monotonic=10)
        self.state.add(frame(payload=b"\0" * 16, fragment=2), monotonic=11)
        self.assertEqual(self.state.counters["up"]["packets"], 0)
        self.assertEqual(self.state.other_packets, 2)
        self.assertEqual(self.state.unknown_fragment_packets, 0)

    def test_unknown_udp_fragments_are_separate_from_target_and_drops(self):
        self.state.add(frame(payload=b"\0" * 16, fragment=2), monotonic=10)
        self.assertEqual(self.state.unknown_fragment_packets, 1)
        self.assertEqual(self.state.other_packets, 0)
        self.assertEqual(self.state.counters["up"]["packets"], 0)

    def test_fragment_cache_uses_datagram_tuple_not_just_ip_id(self):
        first = frame(payload=udp(b"12345678", length=32), fragment=0x2000)
        self.state.add(first, monotonic=10)
        self.state.add(frame(src=RCC, dst=UE, payload=b"\0" * 16, fragment=2), monotonic=11)
        self.state.add(frame(payload=b"\0" * 16, fragment=2, ip_id=124), monotonic=11)
        self.assertEqual(self.state.unknown_fragment_packets, 2)
        self.assertEqual(self.state.counters["up"]["packets"], 1)
        self.assertEqual(self.state.counters["down"]["packets"], 0)

    def test_fragment_cache_expires_and_is_bounded(self):
        state = CaptureCounters(UE, RCC, UPF, fragment_ttl=5, max_fragments=2)
        for ip_id in (1, 2, 3):
            state.add(frame(payload=udp(b"12345678", length=32), fragment=0x2000, ip_id=ip_id),
                      monotonic=10)
        self.assertEqual(len(state._udp_fragments), 2)
        state.add(frame(payload=b"\0" * 16, fragment=2, ip_id=1), monotonic=11)
        state.add(frame(payload=b"\0" * 16, fragment=2, ip_id=3), monotonic=16)
        self.assertEqual(state.unknown_fragment_packets, 2)

    def test_tcp_and_icmp_later_fragments_do_not_require_udp_cache(self):
        for protocol in (6, 1):
            self.state.add(frame(protocol=protocol, fragment=2, payload=b"\0" * 16))
        self.assertEqual(self.state.counters["up"]["packets"], 2)
        self.assertEqual(self.state.unknown_fragment_packets, 0)


if __name__ == "__main__":
    unittest.main()
