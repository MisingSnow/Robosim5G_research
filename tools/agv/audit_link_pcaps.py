#!/usr/bin/env python3
"""Correlate an E2 probe's CSV records with classic tcpdump pcap evidence.

Uses only the Python standard library; does not contact Docker or change services.
Example: python3 tools/agv/audit_link_pcaps.py --round-dir experiments/.../E2/R02
The result concerns this probe and capture window, not every ROS topic. Fragmented
IP/DDS payloads are not reassembled: incomplete target evidence cannot pass.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from decimal import Decimal, InvalidOperation
import hashlib
import ipaddress
import json
from pathlib import Path
import re
import struct
import sys


TAIL_NS = 2_000_000_000
MAX_RECORD = 64 * 1024 * 1024
MARKER = b'{"v":1,"kind":'
ROLE = {"up": "ue", "down": "rcc"}
PEER = {"up": "rcc", "down": "ue"}
MAGIC = {
    b"\xd4\xc3\xb2\xa1": ("<", 1000), b"\xa1\xb2\xc3\xd4": (">", 1000),
    b"\x4d\x3c\xb2\xa1": ("<", 1), b"\xa1\xb2\x3c\x4d": (">", 1),
}


def load_csv(path: Path, role: str) -> tuple[dict, list[dict]]:
    with path.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    if not rows:
        raise ValueError(f"{role}: empty CSV")
    names = ("run_id", "domain_id", "start_wall_ns", "duration_ns", "rate_hz", "padding_bytes")
    metadata = {name: rows[0][name] for name in names}
    for row in rows:
        if row["role"] != role or any(row[name] != metadata[name] for name in names):
            raise ValueError(f"{role}: inconsistent CSV metadata")
        row["local_wall_ns"] = int(row["local_wall_ns"])
        if row["event"] in ("send", "receive", "echo_send", "echo_receive"):
            for name in ("seq", "source_wall_ns", "source_mono_ns"):
                row[name] = int(row[name])
    metadata["start_wall_ns"] = int(metadata["start_wall_ns"])
    metadata["duration_ns"] = int(metadata["duration_ns"])
    if metadata["start_wall_ns"] <= 0 or metadata["duration_ns"] <= 0:
        raise ValueError(f"{role}: invalid CSV measurement window")
    start, end = metadata["start_wall_ns"], metadata["start_wall_ns"] + metadata["duration_ns"]
    if not any(r["event"] == "start" and r["local_wall_ns"] <= start for r in rows):
        raise ValueError(f"{role}: no start record before formal window")
    if not any(r["event"] == "end" and r["local_wall_ns"] >= end + TAIL_NS for r in rows):
        raise ValueError(f"{role}: no end record after receive tail")
    return metadata, rows


def csv_keys(rows: list[dict], event: str, direction: str, start: int, end: int) -> set[tuple]:
    return {
        (row["seq"], row["source_wall_ns"], row["source_mono_ns"])
        for row in rows if row["event"] == event and row["direction"] == direction
        and row["phase"] == "measurement" and start <= row["source_wall_ns"] < end
    }


def network_packet(frame: bytes, linktype: int) -> bytes | None:
    if linktype == 1:  # Ethernet, optionally with stacked VLAN tags.
        if len(frame) < 14:
            raise ValueError("short Ethernet header")
        protocol, offset = struct.unpack_from("!H", frame, 12)[0], 14
        while protocol in (0x8100, 0x88A8, 0x9100):
            if len(frame) < offset + 4:
                raise ValueError("short VLAN header")
            protocol, offset = struct.unpack_from("!H", frame, offset + 2)[0], offset + 4
    elif linktype in (12, 101, 228):  # BSD/Linux raw IP / explicit IPv4.
        return frame
    elif linktype == 113:  # Linux cooked v1: tcpdump -i any on older libpcap.
        if len(frame) < 16:
            raise ValueError("short Linux cooked SLL header")
        protocol, offset = struct.unpack_from("!H", frame, 14)[0], 16
    elif linktype == 276:  # Linux cooked v2.
        if len(frame) < 20:
            raise ValueError("short Linux cooked SLL2 header")
        protocol, offset = struct.unpack_from("!H", frame, 0)[0], 20
    else:
        raise ValueError(f"unsupported pcap linktype {linktype}")
    return frame[offset:] if protocol == 0x0800 else None


def udp_packet(packet: bytes, stats: Counter) -> dict | None:
    if not packet or packet[0] >> 4 != 4:
        return None
    if len(packet) < 20:
        raise ValueError("short IPv4 header")
    ihl, total = (packet[0] & 15) * 4, struct.unpack_from("!H", packet, 2)[0]
    if ihl < 20 or total < ihl or len(packet) < total:
        raise ValueError("invalid or truncated IPv4 packet")
    if struct.unpack_from("!H", packet, 6)[0] & 0x3FFF:
        stats["ipv4_fragment_packets_not_reassembled"] += 1
        return None
    if packet[9] != 17:
        return None
    if total < ihl + 8:
        raise ValueError("short UDP header")
    sport, dport, length = struct.unpack_from("!HHH", packet, ihl)
    if length < 8 or ihl + length > total:
        raise ValueError("invalid UDP length")
    return {"src": str(ipaddress.IPv4Address(packet[12:16])),
            "dst": str(ipaddress.IPv4Address(packet[16:20])),
            "src_port": sport, "dst_port": dport,
            "payload": packet[ihl + 8:ihl + length]}


def gtpu_inner(outer: dict, stats: Counter) -> dict | None:
    if 2152 not in (outer["src_port"], outer["dst_port"]):
        return None
    data = outer["payload"]
    if len(data) < 8:
        raise ValueError("short GTP header")
    flags, message_type, length = struct.unpack_from("!BBH", data)
    if flags >> 5 != 1 or message_type != 255:  # Only v1 G-PDU user data.
        return None
    if len(data) < length + 8:
        raise ValueError("truncated GTP user packet")
    data, offset = data[:length + 8], 8
    if flags & 7:  # Any of E/S/PN makes the four optional bytes present.
        if len(data) < 12:
            raise ValueError("short GTP optional header")
        offset, extension = 12, data[11] if flags & 4 else 0
        for _ in range(32):
            if not extension:
                break
            if offset >= len(data) or not data[offset]:
                raise ValueError("invalid GTP extension header")
            extension_length = data[offset] * 4
            if offset + extension_length > len(data):
                raise ValueError("truncated GTP extension header")
            extension, offset = data[offset + extension_length - 1], offset + extension_length
        else:
            raise ValueError("too many GTP extension headers")
    stats["gtpu_user_packets"] += 1
    return udp_packet(data[offset:], stats)


def probe_messages(payload: bytes, run_id: str, start: int, end: int):
    if not payload.startswith(b"RTPS") or run_id.encode("ascii") not in payload:
        return
    index = payload.find(MARKER)
    while index >= 0:
        try:
            data, _ = json.JSONDecoder().raw_decode(payload[index:].decode("utf-8", errors="replace"))
        except (ValueError, TypeError):
            data = None
        if isinstance(data, dict) and data.get("run_id") == run_id and data.get("v") == 1:
            kind, direction = data.get("kind"), data.get("direction")
            if (kind in ("sample", "echo") and direction in ROLE
                    and data.get("phase") == "measurement"
                    and data.get("origin_role") == ROLE[direction]
                    and all(type(data.get(k)) is int for k in ("seq", "sent_wall_ns", "sent_mono_ns"))
                    and data["seq"] >= 0 and start <= data["sent_wall_ns"] < end
                    and (kind != "echo" or data.get("echo_role") == PEER[direction])):
                yield kind, direction, (data["seq"], data["sent_wall_ns"], data["sent_mono_ns"])
        index = payload.find(MARKER, index + 1)


def load_capture_lifecycle(round_dir: Path) -> tuple[dict, list[str]]:
    """Accept explicit capture process timing, including a legitimately idle pcap.

    capture_timing.json can contain a direct label mapping or capture_lifecycle;
    execution.json uses capture_lifecycle. Labels accept both file stems and the
    short tun/gtp/public names. Successful SIGINT-handled tcpdump exits with 0.
    """
    aliases = {"tun": "tun", "ue_tun": "tun", "public": "public",
               "ue_public": "public", "gtp": "gtp", "gnb_gtpu": "gtp"}
    records, errors = {}, []
    for name in ("execution.json", "capture_timing.json"):
        path = round_dir / name
        if not path.exists():
            continue
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
            lifecycle = document.get("capture_lifecycle", document if name == "capture_timing.json" else {})
            if not isinstance(lifecycle, dict):
                raise ValueError("capture_lifecycle must be a label mapping")
            for label, value in lifecycle.items():
                if label not in aliases:
                    continue
                if not isinstance(value, dict):
                    raise ValueError(f"invalid capture timing record: {label}")
                record = {key: value.get(key) for key in
                          ("started_wall_ns", "stopped_wall_ns", "returncode")}
                if record["returncode"] is None:
                    record["returncode"] = document.get("capture_returncodes", {}).get(label)
                record["source"] = name
                records[aliases[label]] = record
        except (OSError, ValueError, AttributeError, TypeError) as exc:
            errors.append(f"{name}: invalid capture lifecycle metadata: {exc}")
    return records, errors


def audit_capture(path: Path, location: str, metadata: dict, stop_ns: int,
                  lifecycle: dict | None = None) -> tuple[dict, dict]:
    result = {"file": path.name, "bytes": path.stat().st_size if path.exists() else None,
              "errors": [], "stats": {}, "first_packet_wall_ns": None,
              "last_packet_wall_ns": None, "covers_formal_window_and_tail": False,
              "matches": {}, "examples": []}
    found = defaultdict(set)
    counts, stats, pairs = Counter(), Counter(), Counter()
    start, end = metadata["start_wall_ns"], metadata["start_wall_ns"] + metadata["duration_ns"]
    digest = hashlib.sha256()
    try:
        with path.open("rb") as stream:
            header = stream.read(24)
            digest.update(header)
            if len(header) != 24 or header[:4] not in MAGIC:
                raise ValueError("not a supported classic pcap (pcapng is not supported)")
            endian, ns_per_tick = MAGIC[header[:4]]
            major, minor, _, _, snaplen, linktype = struct.unpack(endian + "HHIIII", header[4:])
            if (major, minor) != (2, 4):
                raise ValueError(f"unsupported pcap version {major}.{minor}")
            linktype &= 0xFFFF
            result.update(linktype=linktype, snaplen=snaplen)
            if linktype not in (1, 12, 101, 113, 228, 276):
                raise ValueError(f"unsupported pcap linktype {linktype}")
            while record := stream.read(16):
                digest.update(record)
                if len(record) != 16:
                    raise ValueError("truncated pcap record header")
                seconds, fraction, included, original = struct.unpack(endian + "IIII", record)
                if included > MAX_RECORD or included > snaplen or included > original:
                    raise ValueError("invalid pcap record length")
                frame = stream.read(included)
                digest.update(frame)
                if len(frame) != included:
                    raise ValueError("truncated pcap record payload")
                stats["packets"] += 1
                if included < original:
                    stats["snaplen_truncated_packets"] += 1
                timestamp = seconds * 1_000_000_000 + fraction * ns_per_tick
                if result["first_packet_wall_ns"] is None:
                    result["first_packet_wall_ns"] = timestamp
                result["last_packet_wall_ns"] = timestamp
                if not start <= timestamp <= stop_ns:
                    continue
                try:
                    network = network_packet(frame, linktype)
                    outer = udp_packet(network, stats) if network is not None else None
                    if outer is None:
                        continue
                    packet = gtpu_inner(outer, stats) if location == "gtp" else outer
                    if packet is None:
                        continue
                    # Public GTP packets are tunnelled user data, not direct DDS bypass.
                    if location == "public" and 2152 in (outer["src_port"], outer["dst_port"]):
                        continue
                    for kind, direction, key in probe_messages(packet["payload"], metadata["run_id"], start, end):
                        label = f"{direction}_{kind}"
                        counts[label] += 1
                        is_new = key not in found[label]
                        found[label].add(key)
                        pairs[(label, packet["src"], packet["dst"])] += 1
                        if is_new and not any(e["kind"] == kind and e["direction"] == direction
                                              for e in result["examples"]):
                            example = {"frame": stats["packets"], "wall_ns": timestamp,
                                       "kind": kind, "direction": direction, "seq": key[0],
                                       "source_wall_ns": key[1], "src": packet["src"],
                                       "dst": packet["dst"], "src_port": packet["src_port"],
                                       "dst_port": packet["dst_port"]}
                            if location == "gtp":
                                example["outer_src"], example["outer_dst"] = outer["src"], outer["dst"]
                            result["examples"].append(example)
                except (ValueError, IndexError, struct.error) as exc:
                    stats["packet_parse_errors"] += 1
                    if len(result["errors"]) < 5:
                        result["errors"].append(str(exc))
        result["sha256"] = digest.hexdigest()
    except (OSError, ValueError, struct.error) as exc:
        result["errors"].append(str(exc))
    first, last = result["first_packet_wall_ns"], result["last_packet_wall_ns"]
    timestamp_coverage = first is not None and first <= start and last >= stop_ns
    result["packet_timestamps_cover_formal_window_and_tail"] = timestamp_coverage
    result["coverage_basis"] = "packet_timestamps" if timestamp_coverage else "insufficient"
    result["covers_formal_window_and_tail"] = timestamp_coverage
    if lifecycle is not None:
        result["capture_lifecycle"] = lifecycle
        started, stopped, returncode = (lifecycle.get(key) for key in
                                       ("started_wall_ns", "stopped_wall_ns", "returncode"))
        valid = (type(started) is int and type(stopped) is int and type(returncode) is int
                 and 0 < started <= start and stopped >= stop_ns and returncode == 0)
        if valid:
            result["covers_formal_window_and_tail"] = True
            if not timestamp_coverage:
                result["coverage_basis"] = "capture_lifecycle"
        else:
            result["covers_formal_window_and_tail"] = False
            result["coverage_basis"] = "invalid_capture_lifecycle"
            result["errors"].append("capture process timing/exit status is incomplete, unsuccessful, or outside the required window")
    if not result["covers_formal_window_and_tail"]:
        result["errors"].append("neither packet timestamps nor valid process evidence establish full formal-window and receive-tail coverage")
    if stats["snaplen_truncated_packets"]:
        result["errors"].append("one or more packets were shortened by capture snaplen")
    result["stats"] = dict(stats)
    for label in (f"{d}_{k}" for d in ROLE for k in ("sample", "echo")):
        result["matches"][label] = {"packet_occurrences": counts[label],
                                      "unique_sequence_count": len({k[0] for k in found[label]}),
                                      "unique_sample_key_count": len(found[label])}
    result["ip_pairs"] = [{"stream": label, "src": src, "dst": dst, "packet_occurrences": count}
                          for (label, src, dst), count in sorted(pairs.items())]
    return result, found


def compare(expected: set[tuple], actual: set[tuple]) -> dict:
    missing, unexpected = expected - actual, actual - expected
    return {"expected_unique_sample_keys": len(expected), "matched_unique_sample_keys": len(expected & actual),
            "missing_count": len(missing), "unexpected_count": len(unexpected),
            "missing_seq_examples": sorted(k[0] for k in missing)[:10],
            "unexpected_seq_examples": sorted(k[0] for k in unexpected)[:10],
            "complete": bool(expected) and not missing and not unexpected}


def audit(round_dir: Path) -> dict:
    errors, capture_results, matches, comparisons = [], {}, {}, {}
    metadata, logs = {}, {}
    try:
        for role in ("ue", "rcc"):
            current, logs[role] = load_csv(round_dir / f"{role}.csv", role)
            if metadata and current != metadata:
                raise ValueError("CSV endpoints have different measurement metadata")
            metadata = current
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", metadata["run_id"]):
            raise ValueError("invalid run_id")
        summary_path = round_dir / "summary.json"
        if summary_path.exists():
            common = json.loads(summary_path.read_text(encoding="utf-8"))["common"]
            for key in ("run_id", "start_wall_ns", "duration_ns"):
                if common[key] != metadata[key]:
                    raise ValueError(f"summary/CSV mismatch: {key}")
        env_path = round_dir / "run.env"
        if env_path.exists():
            env = dict(re.findall(r"^\s*(?:export\s+)?(AGV_RUN_ID|AGV_START_AT)=[\"']?([^\"'\s]+)",
                                  env_path.read_text(encoding="utf-8"), re.MULTILINE))
            if env.get("AGV_RUN_ID", metadata["run_id"]) != metadata["run_id"]:
                raise ValueError("run.env/CSV run_id mismatch")
            if "AGV_START_AT" in env and int(Decimal(env["AGV_START_AT"]) * 1_000_000_000) != metadata["start_wall_ns"]:
                raise ValueError("run.env/CSV start timestamp mismatch")
    except (OSError, ValueError, KeyError, TypeError, csv.Error, InvalidOperation) as exc:
        return {"schema_version": "1", "status": "failed", "path_evidence_complete": False,
                "round_dir": str(round_dir), "errors": [str(exc)]}
    start, end = metadata["start_wall_ns"], metadata["start_wall_ns"] + metadata["duration_ns"]
    lifecycles, lifecycle_errors = load_capture_lifecycle(round_dir)
    errors.extend(lifecycle_errors)
    for location, filename in (("tun", "ue_tun.pcap"), ("gtp", "gnb_gtpu.pcap"), ("public", "ue_public.pcap")):
        capture_results[location], matches[location] = audit_capture(round_dir / filename, location, metadata,
                                                                    end + TAIL_NS, lifecycles.get(location))
        errors.extend(f"{location}: {e}" for e in capture_results[location]["errors"])
    for direction in ROLE:
        comparisons[direction] = {}
        for kind in ("sample", "echo"):
            sender = ROLE[direction] if kind == "sample" else PEER[direction]
            receiver = PEER[direction] if kind == "sample" else ROLE[direction]
            send_event, receive_event = ("send", "receive") if kind == "sample" else ("echo_send", "echo_receive")
            expected = csv_keys(logs[sender], send_event, direction, start, end)
            received = csv_keys(logs[receiver], receive_event, direction, start, end)
            label = f"{direction}_{kind}"
            evidence = {"csv_sender": sender, "csv_receiver": receiver,
                        "csv_sent_unique": len(expected), "csv_received_unique": len(received),
                        "csv_delivery": compare(expected, received),
                        "tun": compare(expected, matches["tun"][label]),
                        "gtp": compare(expected, matches["gtp"][label]),
                        "public_direct_udp_rtps_unique": len(matches["public"][label])}
            comparisons[direction][kind] = evidence
            if not all(evidence[name]["complete"] for name in ("csv_delivery", "tun", "gtp")):
                errors.append(f"{label}: CSV delivery or TUN/GTP correspondence is incomplete")
            if matches["public"][label]:
                errors.append(f"{label}: targeted direct UDP/RTPS data found on UE public interface")
    # Capture IP pairing must agree across TUN and GTP; valid CSV correlation alone
    # is not sufficient if the surrounding network headers show different paths.
    inferred_endpoints = {}
    base_pairs = {(r["src"], r["dst"]) for r in capture_results["tun"]["ip_pairs"]
                  if r["stream"] == "up_sample"}
    if len(base_pairs) == 1:
        ue_ip, rcc_ip = next(iter(base_pairs))
        inferred_endpoints = {"ue_ip": ue_ip, "rcc_ip": rcc_ip}
        if (ue_ip == rcc_ip or any(ipaddress.ip_address(addr).is_loopback
                                  or ipaddress.ip_address(addr).is_multicast
                                  or ipaddress.ip_address(addr).is_unspecified
                                  for addr in (ue_ip, rcc_ip))):
            errors.append("TUN endpoint IPs are equal, loopback, multicast, or unspecified")
    for direction in ROLE:
        for kind in ("sample", "echo"):
            label = f"{direction}_{kind}"
            pairs = [{(r["src"], r["dst"]) for r in capture_results[loc]["ip_pairs"] if r["stream"] == label}
                     for loc in ("tun", "gtp")]
            if len(pairs[0]) != 1 or pairs[0] != pairs[1]:
                errors.append(f"{label}: TUN/GTP inner IP pairs are missing, ambiguous, or inconsistent")
            if inferred_endpoints:
                up = (direction == "up") == (kind == "sample")
                expected_pair = (ue_ip, rcc_ip) if up else (rcc_ip, ue_ip)
                if pairs[0] != {expected_pair}:
                    errors.append(f"{label}: inner IP direction does not match the inferred UE/RCC endpoints")
    capture_log_notes = []
    for path in sorted(round_dir.glob("*.log")):
        # Inspect only aggregate tcpdump loss counters; never include raw log text.
        if path.stat().st_size > 4 * 1024 * 1024:
            continue
        content = path.read_text(encoding="utf-8", errors="replace")
        drops = [int(n) for n in re.findall(r"(\d+) packets? dropped by kernel", content)]
        if drops:
            capture_log_notes.append({"file": path.name, "kernel_drop_counters": drops})
            if any(drops):
                errors.append(f"{path.name}: tcpdump reports kernel packet drops")
    return {"schema_version": "1", "status": "passed" if not errors else "failed",
            "path_evidence_complete": not errors, "round_dir": str(round_dir),
            "common": metadata, "receive_tail_seconds": TAIL_NS / 1e9,
            "inferred_endpoints": inferred_endpoints,
            "directions": comparisons, "captures": capture_results,
            "capture_log_counters": capture_log_notes, "errors": errors,
            "interpretation": [
                "Only this run_id and its formal-window sample/echo data are audited; other ROS topics are not proven.",
                "Sample keys match sequence, source wall timestamp and source monotonic timestamp to both endpoint CSVs.",
                "Public bypass means matching direct UDP/RTPS application data; RFsim TCP and GTP tunnel traffic are not classified as bypass.",
                "Coverage requires the formal window plus receive tail, from packet timestamps or explicit successful capture-process lifecycle evidence; an empty pcap alone is insufficient.",
                "Classic pcap only. Ethernet/VLAN, raw IPv4, Linux cooked SLL/SLL2 supported; no IPv6, IP or DDS fragment reassembly.",
                "No reported kernel drops is weaker evidence if capture stderr logs were not saved; absence of target packets is limited to these captures.",
            ]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--round-dir", required=True, type=Path)
    parser.add_argument("--output", type=Path, help="default: ROUND_DIR/path_evidence.json")
    args = parser.parse_args()
    result = audit(args.round_dir.resolve())
    output = args.output or args.round_dir / "path_evidence.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({"status": result["status"], "output": str(output), "errors": result["errors"]}, ensure_ascii=False))
    return 0 if result["path_evidence_complete"] else 1


if __name__ == "__main__":
    sys.exit(main())
