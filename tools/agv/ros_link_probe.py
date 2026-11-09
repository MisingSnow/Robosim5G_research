#!/usr/bin/env python3
"""Measure ROS application delivery without changing network or service settings.

Only ``run`` imports ROS. ``mark`` and ``summarize`` also work on a host without
ROS installed. A successful summary is evidence collection, not proof of a 5G
path: correlate it with TUN/GTP captures and the controlled gNB interruption.
"""

from __future__ import annotations

import argparse
import csv
from decimal import Decimal, InvalidOperation
import json
import math
import os
from pathlib import Path
import re
import sys
import time


SCHEMA_VERSION = "1"
TAIL_NS = 2_000_000_000
MAX_PADDING = 4 * 1024 * 1024
FIELDS = (
    "schema_version", "run_id", "role", "domain_id", "start_wall_ns",
    "duration_ns", "rate_hz", "padding_bytes", "event", "phase",
    "direction", "seq", "origin_role", "source_wall_ns", "source_mono_ns",
    "peer_wall_ns", "local_wall_ns", "local_mono_ns", "rtt_ms", "note",
)
ROLE_DIRECTION = {"ue": "up", "rcc": "down"}
DIRECTION_ROLE = {value: key for key, value in ROLE_DIRECTION.items()}


def ascii_id(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", value):
        raise argparse.ArgumentTypeError("use 1-80 ASCII letters, digits, _, . or -")
    return value


def positive_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError("must be a finite positive number")
    return number


def unix_ns(value: str) -> int:
    try:
        number = Decimal(value)
        if not number.is_finite() or number <= 0:
            raise ValueError()
        return int(number * 1_000_000_000)
    except (InvalidOperation, ValueError, OverflowError):
        raise argparse.ArgumentTypeError("must be positive UNIX seconds") from None


def padding_size(value: str) -> int:
    number = int(value)
    if not 0 <= number <= MAX_PADDING:
        raise argparse.ArgumentTypeError(f"must be between 0 and {MAX_PADDING}")
    return number


def write_json(path: Path | None, value: dict) -> None:
    content = json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    if path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    print(content, end="")


def mark(args: argparse.Namespace) -> int:
    event = {"event": args.event, "wall_ns": time.time_ns(), "mono_ns": time.monotonic_ns()}
    if args.run_id:
        event["run_id"] = args.run_id
    args.events.parent.mkdir(parents=True, exist_ok=True)
    with args.events.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(event, separators=(",", ":")) + "\n")
        stream.flush()
    print(json.dumps(event))
    return 0


def validate_message(data: object, *, run_id: str, kind: str, direction: str) -> dict | None:
    """Reject unrelated or malformed traffic before acknowledging or measuring it."""
    if not isinstance(data, dict):
        return None
    if (data.get("v") != 1 or data.get("run_id") != run_id
            or data.get("kind") != kind or data.get("direction") != direction
            or data.get("origin_role") != DIRECTION_ROLE[direction]
            or data.get("phase") not in ("warmup", "measurement")):
        return None
    for name in ("seq", "sent_wall_ns", "sent_mono_ns"):
        value = data.get(name)
        if type(value) is not int or value < (0 if name == "seq" else 1):
            return None
    if not isinstance(data.get("padding"), str) or len(data["padding"]) > MAX_PADDING:
        return None
    if kind == "echo":
        if (data.get("echo_role") != ("rcc" if direction == "up" else "ue")
                or type(data.get("echo_wall_ns")) is not int
                or data["echo_wall_ns"] <= 0):
            return None
    return data


def run(args: argparse.Namespace) -> int:
    # Lazy imports keep --help, mark, and summarize usable outside ROS images.
    try:
        import rclpy
        from rclpy.parameter import Parameter
        from rclpy.qos import DurabilityPolicy, HistoryPolicy, QoSProfile, ReliabilityPolicy
        from std_msgs.msg import String
    except ImportError as exc:
        print(f"ROS is required for run; source the ROS setup first: {exc}", file=sys.stderr)
        return 2

    duration_ns = int(args.duration * 1_000_000_000)
    end_ns = args.start_at + duration_ns
    if time.time_ns() >= end_ns:
        print("the measurement window has already ended; choose a future --start-at", file=sys.stderr)
        return 2
    direction = ROLE_DIRECTION[args.role]
    peer_direction = "down" if direction == "up" else "up"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    # Refuse accidental overwrite: each role and trial needs its own evidence file.
    try:
        stream = args.output.open("x", newline="", encoding="utf-8")
    except FileExistsError:
        print(f"output already exists: {args.output}; choose a new run directory", file=sys.stderr)
        return 2
    writer = csv.DictWriter(stream, fieldnames=FIELDS)
    writer.writeheader()
    base = {
        "schema_version": SCHEMA_VERSION, "run_id": args.run_id, "role": args.role,
        "domain_id": os.environ.get("ROS_DOMAIN_ID", "0"),
        "start_wall_ns": args.start_at, "duration_ns": duration_ns,
        "rate_hz": args.rate, "padding_bytes": args.padding_bytes,
    }

    def record(event: str, data: dict | None = None, *, received_ns: tuple | None = None,
               rtt_ms: float | None = None, note: str = "") -> None:
        wall_ns, mono_ns = received_ns or (time.time_ns(), time.monotonic_ns())
        row = {**base, "event": event, "local_wall_ns": wall_ns,
               "local_mono_ns": mono_ns, "note": note}
        if data:
            row.update(phase=data["phase"], direction=data["direction"], seq=data["seq"],
                       origin_role=data["origin_role"], source_wall_ns=data["sent_wall_ns"],
                       source_mono_ns=data["sent_mono_ns"])
            if event == "receive":
                row["peer_wall_ns"] = data["sent_wall_ns"]
            elif event == "echo_receive":
                row["peer_wall_ns"] = data["echo_wall_ns"]
        if rtt_ms is not None:
            row["rtt_ms"] = f"{rtt_ms:.6f}"
        writer.writerow(row)
        stream.flush()

    sent = {}
    invalid_messages = 0
    node = None
    initialized = False
    interrupted = False
    try:
        rclpy.init(args=[])
        initialized = True
        node = rclpy.create_node(
            f"agv_link_probe_{args.role}_{os.getpid()}",
            parameter_overrides=[Parameter("use_sim_time", value=False)],
        )
        qos = QoSProfile(history=HistoryPolicy.KEEP_LAST, depth=10,
                         reliability=ReliabilityPolicy.BEST_EFFORT,
                         durability=DurabilityPolicy.VOLATILE)
        sample_pub = node.create_publisher(String, f"/agv_link_test/{direction}", qos)
        echo_pub = node.create_publisher(String, f"/agv_link_test/{peer_direction}_echo", qos)

        def parse(message, kind: str, expected_direction: str) -> dict | None:
            nonlocal invalid_messages
            try:
                data = None if len(message.data) > MAX_PADDING + 4096 else validate_message(
                    json.loads(message.data), run_id=args.run_id, kind=kind,
                    direction=expected_direction,
                )
            except (ValueError, TypeError):
                data = None
            if data is None:
                invalid_messages += 1
            return data

        def receive_sample(message) -> None:
            received_ns = (time.time_ns(), time.monotonic_ns())
            data = parse(message, "sample", peer_direction)
            if data is None:
                return
            record("receive", data, received_ns=received_ns)
            echo = {**data, "kind": "echo", "echo_role": args.role,
                    "echo_wall_ns": time.time_ns()}
            echo_pub.publish(String(data=json.dumps(echo, separators=(",", ":"))))
            record("echo_send", echo)

        def receive_echo(message) -> None:
            received_ns = (time.time_ns(), time.monotonic_ns())
            data = parse(message, "echo", direction)
            if data is None:
                return
            original = sent.get(data["seq"])
            if original != (data["sent_wall_ns"], data["sent_mono_ns"]):
                return
            rtt_ms = (received_ns[1] - original[1]) / 1_000_000
            record("echo_receive", data, received_ns=received_ns, rtt_ms=rtt_ms)

        # Retain subscriptions for the node lifetime, even if rclpy implementations
        # differ in how they retain their Python callback wrapper references.
        subscriptions = [
            node.create_subscription(String, f"/agv_link_test/{peer_direction}", receive_sample, qos),
            node.create_subscription(String, f"/agv_link_test/{direction}_echo", receive_echo, qos),
        ]
        record("start", note="use_sim_time=false; qos=best_effort/volatile/keep_last:10; tail_seconds=2")
        print(f"{args.role}: {args.run_id}, start={args.start_at / 1e9:.6f}, "
              f"duration={args.duration}s, output={args.output}", flush=True)
        interval_ns = max(1, int(1_000_000_000 / args.rate))
        next_send_mono_ns = time.monotonic_ns()
        seq = 0
        padding = "x" * args.padding_bytes
        while rclpy.ok() and time.time_ns() < end_ns + TAIL_NS:
            now_wall_ns = time.time_ns()
            now_mono_ns = time.monotonic_ns()
            if now_wall_ns < end_ns and now_mono_ns >= next_send_mono_ns:
                data = {"v": 1, "kind": "sample", "run_id": args.run_id,
                        "direction": direction, "origin_role": args.role,
                        "phase": "warmup" if now_wall_ns < args.start_at else "measurement",
                        "seq": seq, "sent_wall_ns": now_wall_ns,
                        "sent_mono_ns": now_mono_ns, "padding": padding}
                sample_pub.publish(String(data=json.dumps(data, separators=(",", ":"))))
                sent[seq] = (now_wall_ns, now_mono_ns)
                record("send", data)
                seq += 1
                # Never burst to catch up after a stall: the CSV denominator is
                # actual publishes, not a hypothetical rate * duration count.
                next_send_mono_ns = now_mono_ns + interval_ns
            remaining_ns = end_ns + TAIL_NS - time.time_ns()
            timeout = min(0.02, max(0.0, remaining_ns / 1e9))
            if time.time_ns() < end_ns:
                timeout = min(timeout, max(0.0, (next_send_mono_ns - time.monotonic_ns()) / 1e9))
            rclpy.spin_once(node, timeout_sec=timeout)
        record("end", note=f"invalid_messages={invalid_messages}")
        _ = subscriptions
    except KeyboardInterrupt:
        interrupted = True
        record("interrupted", note=f"invalid_messages={invalid_messages}")
    finally:
        if node is not None:
            node.destroy_node()
        if initialized and rclpy.ok():
            rclpy.shutdown()
        stream.close()
    return 130 if interrupted else 0


def percentile(values: list[float], quantile: float) -> float | None:
    if not values:
        return None
    values = sorted(values)
    position = (len(values) - 1) * quantile
    lower = math.floor(position)
    upper = math.ceil(position)
    return values[lower] + (values[upper] - values[lower]) * (position - lower)


def load_log(path: Path, expected_role: str) -> tuple[dict | None, list[dict], list[str]]:
    errors = []
    try:
        with path.open(newline="", encoding="utf-8") as stream:
            reader = csv.DictReader(stream)
            if not reader.fieldnames or not set(FIELDS).issubset(reader.fieldnames):
                return None, [], [f"{expected_role}: missing required CSV columns"]
            rows = list(reader)
    except (OSError, csv.Error, UnicodeError) as exc:
        return None, [], [f"{expected_role}: cannot read {path}: {exc}"]
    if not rows:
        return None, [], [f"{expected_role}: empty CSV"]
    first = rows[0]
    try:
        metadata = {key: first[key] for key in (
            "schema_version", "run_id", "role", "domain_id", "start_wall_ns",
            "duration_ns", "rate_hz", "padding_bytes",
        )}
        if metadata["schema_version"] != SCHEMA_VERSION or metadata["role"] != expected_role:
            raise ValueError("schema version or role does not match")
        metadata["start_wall_ns"] = int(metadata["start_wall_ns"])
        metadata["duration_ns"] = int(metadata["duration_ns"])
        metadata["rate_hz"] = float(metadata["rate_hz"])
        metadata["padding_bytes"] = int(metadata["padding_bytes"])
        if metadata["start_wall_ns"] <= 0 or metadata["duration_ns"] <= 0:
            raise ValueError("invalid measurement window")
        for row in rows:
            for key in ("schema_version", "run_id", "role", "domain_id", "start_wall_ns",
                        "duration_ns", "rate_hz", "padding_bytes"):
                if row[key] != first[key]:
                    raise ValueError(f"metadata changes within log: {key}")
            row["local_wall_ns"] = int(row["local_wall_ns"])
            if row["event"] in ("send", "receive", "echo_send", "echo_receive"):
                row["seq"] = int(row["seq"])
                row["source_wall_ns"] = int(row["source_wall_ns"])
                if row["seq"] < 0 or row["source_wall_ns"] <= 0:
                    raise ValueError("invalid sample key")
    except (ValueError, TypeError, KeyError) as exc:
        return None, [], [f"{expected_role}: malformed CSV: {exc}"]
    if not any(row["event"] == "end" for row in rows):
        errors.append(f"{expected_role}: no end record; collection was interrupted or incomplete")
    start_records = [row for row in rows if row["event"] == "start"]
    end_records = [row for row in rows if row["event"] == "end"]
    if not start_records or start_records[0]["local_wall_ns"] > metadata["start_wall_ns"]:
        errors.append(f"{expected_role}: endpoint was not collecting before the formal window")
    if end_records and end_records[-1]["local_wall_ns"] < (
            metadata["start_wall_ns"] + metadata["duration_ns"] + TAIL_NS):
        errors.append(f"{expected_role}: endpoint ended before the 2-second receive tail completed")
    return metadata, rows, errors


def read_events(path: Path | None, run_id: str | None) -> tuple[list[dict], list[str]]:
    if path is None:
        return [], []
    events = []
    try:
        with path.open(encoding="utf-8") as stream:
            for line_number, line in enumerate(stream, 1):
                if not line.strip():
                    continue
                event = json.loads(line)
                if (not isinstance(event, dict) or not isinstance(event.get("event"), str)
                        or type(event.get("wall_ns")) is not int or event["wall_ns"] <= 0):
                    raise ValueError(f"invalid event at line {line_number}")
                if event.get("run_id", run_id) == run_id:
                    events.append(event)
    except (OSError, ValueError, UnicodeError) as exc:
        return [], [f"events: cannot read {path}: {exc}"]
    return sorted(events, key=lambda item: item["wall_ns"]), []


def direction_metrics(direction: str, sender: list[dict], receiver: list[dict],
                      start: int, end: int, recovery_command_ns: int | None) -> dict:
    sends = {}
    for row in sender:
        if (row["event"] == "send" and row["direction"] == direction
                and row["phase"] == "measurement" and start <= row["source_wall_ns"] < end):
            sends.setdefault(row["seq"], row)
    receives = {}
    receive_events = 0
    for row in receiver:
        original = sends.get(row["seq"]) if row["event"] == "receive" else None
        if (original is not None and row["direction"] == direction
                and row["source_wall_ns"] == original["source_wall_ns"]
                and start <= row["local_wall_ns"] <= end + TAIL_NS):
            receive_events += 1
            previous = receives.get(row["seq"])
            if previous is None or row["local_wall_ns"] < previous["local_wall_ns"]:
                receives[row["seq"]] = row
    echoes = {}
    for row in sender:
        original = sends.get(row["seq"]) if row["event"] == "echo_receive" else None
        if (original is not None and row["direction"] == direction
                and row["source_wall_ns"] == original["source_wall_ns"]
                and start <= row["local_wall_ns"] <= end + TAIL_NS):
            try:
                rtt = float(row["rtt_ms"])
            except (ValueError, TypeError):
                continue
            if not math.isfinite(rtt) or rtt < 0:
                continue
            previous = echoes.get(row["seq"])
            if previous is None or row["local_wall_ns"] < previous[0]:
                echoes[row["seq"]] = (row["local_wall_ns"], rtt)
    rtts = [value[1] for value in echoes.values()]
    # The gap is a wall-clock observation within the formal window. Tail samples
    # count toward delivery, but do not erase an outage at the window boundary.
    points = [start] + sorted(row["local_wall_ns"] for row in receives.values()
                              if row["local_wall_ns"] <= end) + [end]
    maximum_gap = max(b - a for a, b in zip(points, points[1:])) / 1e6 if sends else None
    fresh_recovery = sorted((row for row in receives.values()
                             if recovery_command_ns is not None
                             and row["source_wall_ns"] >= recovery_command_ns
                             and row["local_wall_ns"] >= recovery_command_ns),
                            key=lambda row: row["local_wall_ns"])
    return {
        "sent_samples": len(sends), "received_unique_samples": len(receives),
        "receive_ratio": len(receives) / len(sends) if sends else None,
        "missing_sample_count": len(sends) - len(receives) if sends else None,
        "duplicate_receive_events": receive_events - len(receives),
        "maximum_receive_gap_ms": maximum_gap,
        "rtt_count": len(rtts),
        "rtt_ms": {"p50": percentile(rtts, 0.50), "p95": percentile(rtts, 0.95),
                   "max": max(rtts) if rtts else None},
        "recovery_ms": ((fresh_recovery[0]["local_wall_ns"] - recovery_command_ns) / 1e6
                        if fresh_recovery else None),
        "first_fresh_recovery_seq": fresh_recovery[0]["seq"] if fresh_recovery else None,
    }


def summarize(args: argparse.Namespace) -> int:
    ue_meta, ue_rows, ue_errors = load_log(args.ue, "ue")
    rcc_meta, rcc_rows, rcc_errors = load_log(args.rcc, "rcc")
    errors = ue_errors + rcc_errors
    common = None
    if ue_meta and rcc_meta:
        keys = ("run_id", "domain_id", "start_wall_ns", "duration_ns", "rate_hz", "padding_bytes")
        mismatched = [key for key in keys if ue_meta[key] != rcc_meta[key]]
        if mismatched:
            errors.append("UE/RCC metadata differs: " + ", ".join(mismatched))
        else:
            common = {key: ue_meta[key] for key in keys}
    events, event_errors = read_events(args.events, common["run_id"] if common else None)
    errors.extend(event_errors)
    starts = [event["wall_ns"] for event in events if event["event"] == "gnb_start_request"]
    recovery_command_ns = starts[-1] if starts else None
    if args.events is not None and not starts:
        errors.append("events: no gnb_start_request; recovery cannot be measured")
    directions = {"up": None, "down": None}
    if common:
        start = common["start_wall_ns"]
        end = start + common["duration_ns"]
        directions["up"] = direction_metrics("up", ue_rows, rcc_rows, start, end, recovery_command_ns)
        directions["down"] = direction_metrics("down", rcc_rows, ue_rows, start, end, recovery_command_ns)
        for name, metrics in directions.items():
            if metrics["sent_samples"] == 0:
                errors.append(f"{name}: no actual send samples in the formal window")
        if recovery_command_ns is not None and not start <= recovery_command_ns < end:
            errors.append("gnb_start_request is outside the formal measurement window")
        if recovery_command_ns is not None:
            for name, metrics in directions.items():
                if metrics["recovery_ms"] is None:
                    errors.append(f"{name}: no fresh received sample after gnb_start_request")
    result = {
        "schema_version": SCHEMA_VERSION, "status": "collected", "evidence_complete": not errors,
        "common": common, "receive_tail_seconds": TAIL_NS / 1e9,
        "recovery_reference_wall_ns": recovery_command_ns, "directions": directions,
        "events": events, "errors": errors,
        "interpretation": [
            "Application sample delivery is not IP packet loss; QoS is best_effort/volatile/keep_last:10.",
            "Receive ratios use unique samples matched to actual sends in the shared formal window.",
            "RTT uses the originating process monotonic clock and includes both ROS directions and echo handling.",
            "Maximum receive gap includes both formal-window boundaries and is not excess delay above the send period.",
            "Recovery counts only samples generated after the last gnb_start_request; old queued samples do not count.",
            "Wall-clock gap/recovery assumes both containers share a stable host clock; do not mix simulated ROS time.",
            "No metric or status here proves a 5G route; correlate with TUN/GTP captures and controlled interruption.",
        ],
    }
    write_json(args.output, result)
    return 0 if not errors else 2


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    commands = result.add_subparsers(dest="command", required=True)
    measure = commands.add_parser("run", help="run one ROS endpoint (requires sourced ROS)")
    measure.add_argument("--role", choices=("ue", "rcc"), required=True)
    measure.add_argument("--run-id", type=ascii_id, required=True)
    measure.add_argument("--start-at", type=unix_ns, required=True, help="common future UNIX seconds")
    measure.add_argument("--duration", type=positive_float, default=120.0)
    measure.add_argument("--rate", type=positive_float, default=10.0)
    measure.add_argument("--padding-bytes", type=padding_size, default=256,
                         help="ASCII padding only; JSON/DDS/IP overhead is additional")
    measure.add_argument("--output", type=Path, required=True)
    measure.set_defaults(action=run)
    event = commands.add_parser("mark", help="append a wall-clock event; does not change services")
    event.add_argument("--events", type=Path, required=True)
    event.add_argument("--event", type=ascii_id, required=True)
    event.add_argument("--run-id", type=ascii_id)
    event.set_defaults(action=mark)
    summary = commands.add_parser("summarize", help="combine UE/RCC CSV logs without ROS installed")
    summary.add_argument("--ue", type=Path, required=True)
    summary.add_argument("--rcc", type=Path, required=True)
    summary.add_argument("--events", type=Path)
    summary.add_argument("--output", type=Path)
    summary.set_defaults(action=summarize)
    return result


def main() -> int:
    args = parser().parse_args()
    return args.action(args)


if __name__ == "__main__":
    raise SystemExit(main())
