#!/usr/bin/env python3
"""Offline tests for evidence accounting; no ROS, Docker, or network changes."""

import argparse
import contextlib
import csv
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest


SPEC = importlib.util.spec_from_file_location("ros_link_probe", Path(__file__).with_name("ros_link_probe.py"))
probe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(probe)

START = 1_000_000_000_000
SECOND = 1_000_000_000


def row(role, event, direction="", seq="", source_s=None, local_s=0, rtt=""):
    return {
        "schema_version": "1", "run_id": "offline-test", "role": role,
        "domain_id": "0", "start_wall_ns": str(START), "duration_ns": str(10 * SECOND),
        "rate_hz": "10.0", "padding_bytes": "256", "event": event,
        "phase": "measurement" if source_s is not None else "", "direction": direction,
        "seq": seq, "origin_role": probe.DIRECTION_ROLE.get(direction, ""),
        "source_wall_ns": START + int(source_s * SECOND) if source_s is not None else "",
        "source_mono_ns": 1 if source_s is not None else "", "peer_wall_ns": "",
        "local_wall_ns": START + int(local_s * SECOND), "local_mono_ns": 1,
        "rtt_ms": rtt, "note": "",
    }


def write_log(path, rows):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=probe.FIELDS)
        writer.writeheader()
        writer.writerows(rows)


class SummaryTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def summary(self, ue_rows, rcc_rows, events=None):
        ue, rcc, output = self.root / "ue.csv", self.root / "rcc.csv", self.root / "summary.json"
        if ue_rows is not None:
            write_log(ue, ue_rows)
        if rcc_rows is not None:
            write_log(rcc, rcc_rows)
        events_path = None
        if events is not None:
            events_path = self.root / "events.jsonl"
            events_path.write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")
        args = argparse.Namespace(ue=ue, rcc=rcc, events=events_path, output=output)
        with contextlib.redirect_stdout(io.StringIO()):
            code = probe.summarize(args)
        return code, json.loads(output.read_text(encoding="utf-8"))

    def test_actual_sends_duplicates_late_tail_and_fresh_recovery(self):
        ue = [row("ue", "start")]
        for seq, seconds in enumerate((0.1, 1, 3, 6, 9), 1):
            ue.append(row("ue", "send", "up", seq, seconds, seconds))
        # Warmup traffic is deliberately not part of the denominator.
        warmup = row("ue", "send", "up", 0, -1, -1)
        warmup["phase"] = "warmup"
        ue.append(warmup)
        ue += [row("ue", "echo_receive", "up", 1, 0.1, 0.3, "20"),
               row("ue", "echo_receive", "up", 1, 0.1, 0.4, "90"),
               row("ue", "echo_receive", "up", 4, 6, 6.2, "40"),
               row("ue", "echo_receive", "up", 5, 9, 11.1, "60"),
               row("ue", "receive", "down", 8, 6, 6.4), row("ue", "end", local_s=12)]
        rcc = [row("rcc", "start"),
               row("rcc", "receive", "up", 1, 0.1, 0.2),
               row("rcc", "receive", "up", 1, 0.1, 0.3),
               row("rcc", "receive", "up", 2, 1, 12.1),  # after the 2s tail
               row("rcc", "receive", "up", 3, 3, 5.5),   # old sample after recovery
               row("rcc", "receive", "up", 4, 6, 6.1),
               row("rcc", "receive", "up", 5, 9, 11),    # accepted tail sample
               row("rcc", "receive", "up", 99, 7, 7.1),  # no corresponding send
               row("rcc", "send", "down", 8, 6, 6),
               row("rcc", "echo_receive", "down", 8, 6, 6.8, "800"),
               row("rcc", "end", local_s=12)]
        code, result = self.summary(ue, rcc, [{"event": "gnb_start_request", "wall_ns": START + 5 * SECOND}])
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "collected")
        up = result["directions"]["up"]
        self.assertEqual(up["sent_samples"], 5)
        self.assertEqual(up["received_unique_samples"], 4)
        self.assertEqual(up["receive_ratio"], 0.8)
        self.assertEqual(up["missing_sample_count"], 1)
        self.assertEqual(up["duplicate_receive_events"], 1)
        self.assertEqual(up["maximum_receive_gap_ms"], 5300)
        self.assertEqual(up["rtt_count"], 3)
        self.assertEqual(up["rtt_ms"]["p50"], 40)
        self.assertAlmostEqual(up["rtt_ms"]["p95"], 58)
        self.assertEqual(up["recovery_ms"], 1100)
        self.assertEqual(up["first_fresh_recovery_seq"], 4)
        self.assertEqual(result["directions"]["down"]["recovery_ms"], 1400)

    def test_boundary_gaps_and_absent_echo_are_not_zero(self):
        ue = [row("ue", "start"), row("ue", "send", "up", 1, 1, 1),
              row("ue", "receive", "down", 2, 1, 1), row("ue", "end", local_s=12)]
        rcc = [row("rcc", "start"), row("rcc", "receive", "up", 1, 1, 2),
               row("rcc", "send", "down", 2, 1, 1), row("rcc", "end", local_s=12)]
        _, result = self.summary(ue, rcc)
        up = result["directions"]["up"]
        self.assertEqual(up["maximum_receive_gap_ms"], 8000)
        self.assertIsNone(up["rtt_ms"]["p50"])
        self.assertIsNone(up["recovery_ms"])

    def test_no_recovery_from_old_queued_sample(self):
        ue = [row("ue", "start"), row("ue", "send", "up", 1, 1, 1),
              row("ue", "end", local_s=12)]
        rcc = [row("rcc", "start"), row("rcc", "receive", "up", 1, 1, 6),
               row("rcc", "send", "down", 2, 1, 1), row("rcc", "end", local_s=12)]
        code, result = self.summary(ue, rcc, [{"event": "gnb_start_request", "wall_ns": START + 5 * SECOND}])
        self.assertEqual(code, 2)
        self.assertFalse(result["evidence_complete"])
        self.assertIsNone(result["directions"]["up"]["recovery_ms"])
        self.assertEqual(result["directions"]["down"]["receive_ratio"], 0)

    def test_zero_sends_and_missing_log_are_not_success(self):
        rows = [row("ue", "start"), row("ue", "end", local_s=12)]
        code, result = self.summary(rows, None)
        self.assertEqual(code, 2)
        self.assertIsNone(result["directions"]["up"])
        rcc = [row("rcc", "start"), row("rcc", "end", local_s=12)]
        code, result = self.summary(rows, rcc)
        self.assertEqual(code, 2)
        self.assertIsNone(result["directions"]["up"]["receive_ratio"])
        self.assertIsNone(result["directions"]["up"]["maximum_receive_gap_ms"])

    def test_different_windows_refuse_comparison(self):
        ue = [row("ue", "start"), row("ue", "end", local_s=12)]
        rcc = [row("rcc", "start"), row("rcc", "end", local_s=12)]
        for item in rcc:
            item["start_wall_ns"] = str(START + SECOND)
        code, result = self.summary(ue, rcc)
        self.assertEqual(code, 2)
        self.assertIsNone(result["common"])
        self.assertIsNone(result["directions"]["down"])

    def test_interrupted_log_is_reported(self):
        code, result = self.summary([row("ue", "start")], [row("rcc", "start")])
        self.assertEqual(code, 2)
        self.assertTrue(any("no end record" in error for error in result["errors"]))


class MessageTests(unittest.TestCase):
    def test_unrelated_and_malformed_payloads_are_rejected(self):
        valid = {"v": 1, "run_id": "r1", "kind": "sample", "direction": "up",
                 "origin_role": "ue", "phase": "measurement", "seq": 1,
                 "sent_wall_ns": 20, "sent_mono_ns": 30, "padding": "x"}
        self.assertEqual(probe.validate_message(valid, run_id="r1", kind="sample", direction="up"), valid)
        for change in ({"run_id": "other"}, {"seq": True}, {"origin_role": "rcc"},
                       {"sent_wall_ns": "20"}, {"phase": "tail"}, {"padding": None}):
            with self.subTest(change=change):
                self.assertIsNone(probe.validate_message({**valid, **change}, run_id="r1", kind="sample", direction="up"))


if __name__ == "__main__":
    unittest.main()
