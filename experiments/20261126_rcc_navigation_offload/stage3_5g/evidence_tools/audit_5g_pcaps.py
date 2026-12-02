#!/usr/bin/env python3
"""Verify RoboSim5G ROS samples against offline TUN, N3 and RCC classic pcaps."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import ipaddress
import json
import math
from pathlib import Path
import re
import struct
import sys


for root in (Path.cwd(), Path.cwd() / 'robosim5g', *Path(__file__).resolve().parents):
    if (root / 'tools/agv/audit_link_pcaps.py').is_file():
        sys.path.insert(0, str(root))
        break
from tools.agv.audit_link_pcaps import MAGIC, MAX_RECORD, gtpu_inner, network_packet, udp_packet


SPECS = {
    'scan': ('/scan', 'ros_gz_bridge', 'up'),
    'odom': ('/odom', 'ros_gz_bridge', 'up'),
    'odom_tf': ('/tf', 'ros_gz_bridge', 'up'),
    'remote_velocity': ('/navigation/cmd_vel', 'rcc_navigation_gate', 'down'),
    'clock': ('/clock', 'ros_gz_bridge', 'up'),
}
REQUIRED = tuple(name for name in SPECS if name != 'clock')
MAX_DDS_SAMPLE = 2 * 1024 * 1024


def graph_writers(path):
    raw = path.read_text(encoding='utf-8')
    try:
        document = json.loads(raw)
    except json.JSONDecodeError:
        rows = [json.loads(line) for line in raw.splitlines() if line.strip()]
        document = next((row for row in reversed(rows) if isinstance(row, dict) and 'publishers' in row), None)
    if not isinstance(document, dict):
        raise ValueError('publisher graph must be a JSON object or end record in JSONL')
    publishers = document.get('publishers', document)
    writers = {}
    for label, (topic, node, direction) in SPECS.items():
        for endpoint in publishers.get(topic, []):
            if endpoint.get('node', '').rsplit('/', 1)[-1] != node:
                continue
            gid = endpoint.get('guid', '')
            hex_gid = re.sub('[^0-9a-fA-F]', '', gid)
            if len(hex_gid) < 32:
                raise ValueError(f'{topic}: invalid DDS writer GUID {gid!r}')
            writer = bytes.fromhex(hex_gid[:32])
            if writer in writers and writers[writer]['label'] != label:
                raise ValueError(f'{topic}: DDS writer maps to multiple target topics')
            writers[writer] = {'label': label, 'topic': topic, 'node': node, 'direction': direction}
    return writers


def inline_end(body, offset, endian):
    while offset + 4 <= len(body):
        parameter, size = struct.unpack_from(endian + 'HH', body, offset)
        offset += 4
        if parameter == 1 and size == 0:
            return offset
        offset += (size + 3) & ~3
    raise ValueError('unterminated RTPS inline QoS')


def rtps_samples(payload, writers, stats):
    if len(payload) < 20 or payload[:4] != b'RTPS':
        return
    prefix = payload[8:20]
    position = 20
    while position + 4 <= len(payload):
        kind, flags = payload[position:position + 2]
        endian = '<' if flags & 1 else '>'
        length = struct.unpack_from(endian + 'H', payload, position + 2)[0]
        start = position + 4
        if length or kind in (1, 9):  # PAD and invalidated INFO_TS can have empty bodies.
            end = start + length
        else:
            end = len(payload)
        if end > len(payload):
            stats['invalid_rtps_submessage_length'] += 1
            return
        position = end
        if kind == 0x0C and end - start >= 20:  # INFO_SRC changes the effective GUID prefix.
            prefix = payload[start + 8:start + 20]
        if kind not in (0x15, 0x16) or end - start < 20:
            continue
        guid = prefix + payload[start + 8:start + 12]
        if guid not in writers:
            continue
        if (kind == 0x15 and not flags & 4) or (kind == 0x16 and flags & 4):
            continue  # No serialized value, or a key-only fragment.
        body = payload[start:end]
        try:
            high, low = struct.unpack_from(endian + 'iI', body, 12)
            seq = (high << 32) | low
            data_offset = 4 + struct.unpack_from(endian + 'H', body, 2)[0]
            minimum = 20 if kind == 0x15 else 32
            if seq <= 0 or not minimum <= data_offset <= len(body):
                raise ValueError('invalid target RTPS sequence number or QoS offset')
            if flags & 2:
                data_offset = inline_end(body, data_offset, endian)
            data = body[data_offset:]
            if kind == 0x15:
                if not 4 <= len(data) <= MAX_DDS_SAMPLE:
                    raise ValueError('invalid target DATA length')
                yield guid, seq, data, None
                continue
            initial, count, size, total = struct.unpack_from(endian + 'IHHI', body, 20)
            if not initial or not count or not size or not 4 <= total <= MAX_DDS_SAMPLE:
                raise ValueError('invalid target DATA_FRAG fields')
            fragments = (total + size - 1) // size
            if initial + count - 1 > fragments:
                raise ValueError('target DATA_FRAG index exceeds sample size')
            needed = min(count * size, total - (initial - 1) * size)
            if len(data) < needed:
                raise ValueError('truncated target DATA_FRAG bytes')
            yield guid, seq, data[:needed], (initial, count, size, total)
        except (ValueError, struct.error):
            stats['invalid_target_rtps_data'] += 1


class Cdr:
    def __init__(self, data):
        if data[:2] not in (b'\x00\x00', b'\x00\x01'):
            raise ValueError('expected plain CDR1 serialization')
        self.endian = '<' if data[1] else '>'
        self.data = data[4:]
        self.offset = 0

    def read(self, fmt, alignment):
        self.offset = (self.offset + alignment - 1) & ~(alignment - 1)
        pattern = self.endian + fmt
        result = struct.unpack_from(pattern, self.data, self.offset)
        self.offset += struct.calcsize(pattern)
        return result

    def string(self):
        length, = self.read('I', 4)
        value = self.data[self.offset:self.offset + length]
        if len(value) != length or not value.endswith(b'\x00'):
            raise ValueError('invalid CDR string')
        self.offset += length
        return value[:-1]


def value_class(label, data):
    if label not in ('odom_tf', 'remote_velocity'):
        return 'sample'
    cdr = Cdr(data)
    if label == 'odom_tf':
        count, = cdr.read('I', 4)
        if count > 4096:
            raise ValueError('invalid TF array length')
        for _ in range(count):
            cdr.read('iI', 4)
            parent, child = cdr.string(), cdr.string()
            cdr.read('7d', 8)
            if (parent, child) == (b'odom', b'base_footprint'):
                return 'sample'
        return 'different_tf'
    cdr.read('iI', 4)
    cdr.string()
    velocities = cdr.read('6d', 8)
    if not all(math.isfinite(value) for value in velocities):
        raise ValueError('non-finite velocity')
    return 'nonzero' if any(abs(value) > 1e-9 for value in velocities) else 'zero'


class SampleStore:
    def __init__(self, writers, stats):
        self.writers = writers
        self.stats = stats
        self.complete = {}
        self.partial = {}
        self.classes = {}
        self.conflicts = set()
        self.sequences = defaultdict(set)
        self.submessages = Counter()
        self.first_observation = {}

    def add(self, key, data, fragment, timestamp, addresses):
        label = self.writers[key[0]]['label']
        self.sequences[label].add(key)
        self.submessages[label] += 1
        existing = self.first_observation.get(key)
        if existing is None or timestamp < existing['wall_ns']:
            self.first_observation[key] = {'wall_ns': timestamp, 'src': addresses[0], 'dst': addresses[1]}
        if key in self.conflicts:
            return
        if fragment is None:
            self.finish(key, data)
            return
        initial, count, size, total = fragment
        prior_size, prior_total, pieces = self.partial.setdefault(key, (size, total, {}))
        if (prior_size, prior_total) != (size, total):
            self.conflict(key)
            return
        before = len(pieces)
        for index in range(initial, initial + count):
            offset = (index - initial) * size
            part = data[offset:offset + size]
            if index in pieces and pieces[index] != part:
                self.conflict(key)
                return
            pieces[index] = part
        if len(pieces) != before and len(pieces) == (total + size - 1) // size:
            # Keep the piece layout so later retransmissions can be checked.
            self.finish(key, b''.join(pieces[index] for index in range(1, len(pieces) + 1)))

    def conflict(self, key):
        self.conflicts.add(key)
        self.partial.pop(key, None)
        self.complete.pop(key, None)
        self.classes.pop(key, None)
        self.stats['conflicting_target_samples'] += 1

    def finish(self, key, data):
        digest = hashlib.sha256(data).hexdigest()
        if key in self.complete:
            if self.complete[key] != digest:
                self.conflict(key)
            return
        try:
            classification = value_class(self.writers[key[0]]['label'], data)
        except (ValueError, struct.error):
            self.stats['target_cdr_decode_failures'] += 1
            return
        self.complete[key] = digest
        self.classes[key] = classification


def audit_capture(path, location, writers, ue_ip, rcc_ip, start, end, upf_ip='192.168.70.134'):
    stats = Counter()
    store = SampleStore(writers, stats)
    sha = hashlib.sha256()
    first = last = None
    with path.open('rb') as stream:
        header = stream.read(24)
        sha.update(header)
        if len(header) != 24 or header[:4] not in MAGIC:
            raise ValueError(f'{path}: expected classic pcap, not pcapng')
        endian, ns_per_tick = MAGIC[header[:4]]
        major, minor, _, _, snaplen, linktype = struct.unpack(endian + 'HHIIII', header[4:])
        linktype &= 0xFFFF
        if (major, minor) != (2, 4) or linktype not in (1, 12, 101, 113, 228, 276):
            raise ValueError(f'{path}: unsupported pcap version or link type {linktype}')
        while record := stream.read(16):
            sha.update(record)
            if len(record) != 16:
                raise ValueError(f'{path}: truncated pcap record header')
            seconds, ticks, included, original = struct.unpack(endian + 'IIII', record)
            if included > MAX_RECORD or included > snaplen or included > original:
                raise ValueError(f'{path}: invalid pcap record length')
            frame = stream.read(included)
            sha.update(frame)
            if len(frame) != included:
                raise ValueError(f'{path}: truncated pcap record payload')
            timestamp = seconds * 1_000_000_000 + ticks * ns_per_tick
            first = timestamp if first is None else min(first, timestamp)
            last = timestamp if last is None else max(last, timestamp)
            stats['packets'] += 1
            if timestamp < start or (end is not None and timestamp >= end):
                continue
            stats['packets_in_window'] += 1
            if included < original:
                stats['snaplen_truncated_packets_in_window'] += 1
            try:
                ip = network_packet(frame, linktype)
                udp = udp_packet(ip, stats) if ip is not None else None
                if udp is not None and location == 'n3':
                    udp = gtpu_inner(udp, stats)
            except ValueError:
                stats['network_decode_failures_in_window'] += 1
                continue
            if udp is None:
                continue
            addresses = udp['src'], udp['dst']
            direction = 'up' if addresses == (ue_ip, rcc_ip) else 'down' if addresses == (rcc_ip, ue_ip) else None
            if location == 'rcc' and addresses == (upf_ip, rcc_ip):
                direction = 'up'
                stats['rcc_upf_source_udp_packets'] += 1
            if direction is None and location != 'ordinary':
                continue
            for guid, seq, data, fragment in rtps_samples(udp['payload'], writers, stats):
                if location == 'ordinary' or direction == writers[guid]['direction']:
                    store.add((guid, seq), data, fragment, timestamp, addresses)
    details = {
        'path': str(path), 'bytes': path.stat().st_size, 'sha256': sha.hexdigest(),
        'linktype': linktype, 'first_packet_wall_ns': first, 'last_packet_wall_ns': last,
        'stats': dict(stats), 'target_data_submessages': dict(store.submessages),
        'target_sequences_seen': {label: len(keys) for label, keys in store.sequences.items()},
        'target_complete_samples': dict(Counter(writers[key[0]]['label'] for key in store.complete
                                                if store.classes[key] != 'different_tf')),
        'incomplete_fragmented_target_samples': sum(key not in store.complete for key in store.partial),
    }
    return details, store


def summarize(paths, writers, ue_ip, rcc_ip, start, end, upf_ip='192.168.70.134'):
    details, stores = {}, {}
    for label, path in paths.items():
        details[label], stores[label] = audit_capture(path, label if label in ('tun', 'n3', 'rcc') else 'ordinary',
                                                      writers, ue_ip, rcc_ip, start, end, upf_ip)
    tun, n3, rcc = (stores[label] for label in ('tun', 'n3', 'rcc'))
    common = tun.complete.keys() & n3.complete.keys() & rcc.complete.keys()
    matched = defaultdict(list)
    cross_point_conflicts = Counter()
    for key in sorted(common):
        if not tun.complete[key] == n3.complete[key] == rcc.complete[key]:
            cross_point_conflicts[writers[key[0]]['label']] += 1
        elif tun.classes[key] != 'different_tf':
            matched[writers[key[0]]['label']].append(key)

    def example(key):
        return {
            'guid': key[0].hex(), 'sequence': key[1], 'sha256': tun.complete[key],
            'first_observation': {point: stores[point].first_observation[key] for point in ('tun', 'n3', 'rcc')},
        }

    evidence = {}
    for label in SPECS:
        keys = matched[label]
        moving = [key for key in keys if tun.classes[key] == 'nonzero']
        evidence[label] = {
            'matched_complete_samples': len(keys),
            'cross_point_payload_conflicts': cross_point_conflicts[label],
            'examples': [example(key) for key in keys[:3]],
        }
        if label == 'remote_velocity':
            evidence[label]['matched_nonzero_velocity_samples'] = len(moving)
            evidence[label]['nonzero_velocity_examples'] = [example(key) for key in moving[:3]]
    errors = []
    for label in REQUIRED:
        if not evidence[label]['matched_complete_samples']:
            errors.append(f'{label}: no identical complete samples at TUN, N3 and RCC')
    if not evidence['remote_velocity']['matched_nonzero_velocity_samples']:
        errors.append('remote_velocity: no identical nonzero speed sample at all three points')
    for label, store in stores.items():
        if label.startswith('ue_ordinary_') and store.submessages:
            errors.append(f'{label}: direct target writer DATA/DATA_FRAG observed')
    return {
        'status': 'verified' if not errors else 'insufficient_or_bypass_detected', 'errors': errors,
        'scope': 'Observed classic pcap IPv4 DDS user data in supplied window',
        'limits': ['IPv4 fragments are excluded and counted per interface.',
                   'DDS fragments are reassembled and compared by full serialized payload SHA-256.',
                   'RCC uplink accepts the UE PDU address or the configured UPF SNAT address, while TUN and N3 use the PDU address.',
                   'A no-bypass claim also requires tcpdump lifecycle and kernel drop evidence.',
                   'Ordinary-interface checks look at plain UDP RTPS and ignore RFsim/other encapsulation.'],
        'window_wall_ns': [start, end], 'ue_pdu_ip': ue_ip, 'rcc_ip': rcc_ip, 'upf_snat_ip': upf_ip,
        'writers': {guid.hex(): spec for guid, spec in writers.items()},
        'captures': details, 'evidence': evidence,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--graph', type=Path, required=True, help='Publisher snapshot JSON or ROS observer JSONL')
    for label in ('tun', 'n3', 'rcc'):
        parser.add_argument(f'--{label}', type=Path, required=True)
    parser.add_argument('--ue-direct', type=Path, action='append', required=True,
                        help='Ordinary UE interface pcap, supply once per interface')
    parser.add_argument('--ue-ip', type=ipaddress.IPv4Address, default=ipaddress.IPv4Address('10.0.0.2'))
    parser.add_argument('--rcc-ip', type=ipaddress.IPv4Address, default=ipaddress.IPv4Address('192.168.70.151'))
    parser.add_argument('--upf-ip', type=ipaddress.IPv4Address, default=ipaddress.IPv4Address('192.168.70.134'),
                        help='UPF SNAT source address accepted for RCC uplink capture (default: %(default)s)')
    parser.add_argument('--start-ns', type=int, default=0)
    parser.add_argument('--end-ns', type=int)
    parser.add_argument('--output', type=Path, help='Write JSON here instead of stdout')
    args = parser.parse_args()
    if len(args.ue_direct) < 2 or len(set(path.resolve() for path in args.ue_direct)) != len(args.ue_direct):
        parser.error('supply distinct ordinary UE-interface captures, at least two')
    if args.start_ns < 0 or (args.end_ns is not None and args.end_ns <= args.start_ns):
        parser.error('expected nonnegative start-ns and end-ns strictly after start-ns')
    try:
        writers = graph_writers(args.graph)
        paths = {'tun': args.tun, 'n3': args.n3, 'rcc': args.rcc}
        paths.update({f'ue_ordinary_{i}': path for i, path in enumerate(args.ue_direct)})
        result = summarize(paths, writers, str(args.ue_ip), str(args.rcc_ip), args.start_ns, args.end_ns, str(args.upf_ip))
        payload = json.dumps(result, indent=2) + '\n'
        if args.output is None:
            sys.stdout.write(payload)
        else:
            args.output.write_text(payload, encoding='utf-8')
    except (OSError, ValueError, AttributeError) as error:
        parser.exit(2, f'pcap audit: {error}\n')
    return 0 if result['status'] == 'verified' else 1


if __name__ == '__main__':
    sys.exit(main())
