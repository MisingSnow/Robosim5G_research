#!/usr/bin/env python3
"""Protocol / measurement checks independent of Docker and Gazebo."""
import socket
import struct
import subprocess
import unittest
from unittest.mock import Mock, patch

from collector import Capture, Rates, pair_addresses
from capture_worker import decode_gtpu


def ipv4(src, dst, payload, protocol=17, fragment=0):
    return struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(payload), 0, fragment,
                       64, protocol, 0, socket.inet_aton(src), socket.inet_aton(dst)) + payload


def udp(src, dst, payload):
    return struct.pack("!HHHH", src, dst, len(payload) + 8, 0) + payload


def packet(extension=False, kind=255, fragment=0):
    inner = ipv4("10.0.0.2", "192.168.70.151", udp(7410, 7410, b"RTPS" + b"test"))
    optional = b"\x00\x00\x00\x85\x01\x10\x00\x00" if extension else b""
    gtp = struct.pack("!BBHI", 0x34 if extension else 0x30, kind, len(inner) + len(optional), 123) + optional + inner
    outer = ipv4("192.168.70.160", "192.168.70.134", udp(2152, 2152, gtp), fragment=fragment)
    return b"\x00" * 12 + b"\x08\x00" + outer


class CaptureTests(unittest.TestCase):
    def test_inner_addresses_and_rtps(self):
        result = decode_gtpu(packet())
        self.assertEqual((result["src"], result["dst"]), ("10.0.0.2", "192.168.70.151"))
        self.assertTrue(result["rtps"])
        self.assertEqual(result["size"], 36)

    def test_5g_pdu_session_extension(self):
        result = decode_gtpu(packet(extension=True))
        self.assertTrue(result["rtps"])
        self.assertEqual(result["outer_dst"], "192.168.70.134")

    def test_gtp_echo_and_later_fragment_are_not_user_samples(self):
        self.assertIsNone(decode_gtpu(packet(kind=1)))
        self.assertIsNone(decode_gtpu(packet(fragment=1)))
        self.assertIsNone(decode_gtpu(packet(fragment=0x2000)))

    def test_truncated_and_malformed_frames(self):
        data = packet(extension=True)
        for end in range(14 + 20 + 8 + 8 + 8 + 20):
            self.assertIsNone(decode_gtpu(data[:end]))
        corrupt = bytearray(data)
        corrupt[14 + 20 + 8 + 8 + 4] = 0  # invalid zero-length extension
        self.assertIsNone(decode_gtpu(corrupt))

    def test_tcp_is_not_gtpu(self):
        data = bytearray(packet())
        data[14 + 9] = 6
        self.assertIsNone(decode_gtpu(data))


class MetricsTests(unittest.TestCase):
    def test_rates_use_actual_elapsed_time_and_reset(self):
        rates = Rates()
        self.assertIsNone(rates.update("a", {"bytes": 100}, 10, "container1"))
        self.assertEqual(rates.update("a", {"bytes": 250}, 12, "container1"), {"bytes": 75})
        self.assertEqual(rates.update("a", {"bytes": 250}, 12, "container1"), {"bytes": 75})
        self.assertIsNone(rates.update("a", {"bytes": 1}, 13, "container1"))
        self.assertIsNone(rates.update("a", {"bytes": 100}, 14, "container2"))

    def test_shared_network_pair(self):
        left = {"NetworkSettings": {"Networks": {"rf": {"IPAddress": "192.168.73.1"},
                                                "public": {"IPAddress": "192.168.70.160"}}}}
        right = {"NetworkSettings": {"Networks": {"public": {"IPAddress": "192.168.70.134"}}}}
        self.assertEqual(pair_addresses(left, right), ("192.168.70.160", "192.168.70.134"))
        self.assertEqual(pair_addresses(left, {}), (None, None))

    def make_observer(self):
        observer = Capture("unused-image", "ip_capture_worker.py", "test")
        observer.identity = ("container", "started", "10.0.0.2")
        observer.interface = "eth0"
        observer.process = Mock()
        observer.process.poll.return_value = None
        observer.latest = {
            "time": 1000, "monotonic": 10,
            "counters": {direction: {"packets": 3, "bytes": 120,
                                    "ue_packets": 2, "nat_candidate_packets": 1}
                         for direction in ("up", "down")},
            "last_seen": {"up": 999, "down": 999},
            "capture_dropped": 0, "unknown_fragment_packets": 2}
        return observer

    @patch("collector.time.time", return_value=1001)
    def test_observer_freshness_and_identity(self, _clock):
        observer = self.make_observer()
        rates = Rates()
        current = observer.view(rates, "upf_", observer.identity)
        self.assertTrue(current["available"])
        self.assertEqual(current["interface"], "eth0")
        self.assertEqual(current["unknown_fragment_packets"], 2)
        self.assertIsNone(current["directions"]["up"]["rates"])
        self.assertFalse(observer.view(rates, "upf_", ("replacement",))["available"])
        observer.latest["time"] = 990
        self.assertFalse(observer.view(rates, "upf_", observer.identity)["available"])
        observer.latest["time"] = 1000
        observer.process.poll.return_value = 1
        self.assertFalse(observer.view(rates, "upf_", observer.identity)["available"])

    @patch("collector.time.time", return_value=1001)
    def test_observer_restart_never_turns_old_totals_into_a_rate(self, _clock):
        observer = self.make_observer()
        rates = Rates()
        observer.view(rates, "upf_", observer.identity)
        observer.latest["monotonic"] = 11
        observer.latest["counters"]["up"]["packets"] = 5
        measured = observer.view(rates, "upf_", observer.identity)
        self.assertEqual(measured["directions"]["up"]["rates"]["packets"], 2)
        # A restarted observer may already exceed the old total before the next
        # poll. Its first heartbeat still cannot be differenced against old data.
        observer.generation += 1
        observer.latest["monotonic"] = 12
        observer.latest["counters"]["up"]["packets"] = 20
        restarted = observer.view(rates, "upf_", observer.identity)
        self.assertIsNone(restarted["directions"]["up"]["rates"])

    @patch("collector.subprocess.run")
    def test_stop_timeout_falls_back_to_removing_only_its_own_observer(self, run):
        observer = self.make_observer()
        process = observer.process
        run.side_effect = [subprocess.TimeoutExpired("docker stop", 4),
                           subprocess.CompletedProcess([], 0)]
        observer.stop()
        self.assertEqual(run.call_args_list[0].args[0],
                         ["docker", "stop", "-t", "1", observer.name])
        self.assertEqual(run.call_args_list[1].args[0],
                         ["docker", "rm", "-f", observer.name])
        process.wait.assert_called_once_with(timeout=2)
        self.assertIsNone(observer.process)
        self.assertIsNone(observer.identity)


if __name__ == "__main__":
    unittest.main()
