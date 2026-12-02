#!/usr/bin/env python3
"""Count IPv4 user-plane bytes and correlate real ROS DDS samples across captures."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import ipaddress
import json
from pathlib import Path
import re
import struct
import sys
import uuid


EXPERIMENTS = Path(__file__).resolve().parents[2]
STAGE3 = EXPERIMENTS / '20261126_rcc_navigation_offload' / 'stage3_5g' / 'evidence_tools'
sys.path.insert(0, str(STAGE3))
from audit_5g_pcaps import Cdr, MAGIC, MAX_RECORD, SPECS, SampleStore, gtpu_inner, network_packet, rtps_samples, udp_packet


NS = 1_000_000_000
STATUS_TOPIC = '/navigate_to_pose/_action/status'
GOAL_TOPIC = '/navigate_to_pose/_action/send_goal'


def publisher_graphs(paths, specs):
    writers = {}
    for path in paths:
        raw = path.read_text(encoding='utf-8')
        try:
            graph = json.loads(raw)
        except json.JSONDecodeError:
            graph = next((record for record in (json.loads(line) for line in reversed(raw.splitlines()) if line.strip())
                          if 'publishers' in record), None)
        if not isinstance(graph, dict):
            raise ValueError(f'{path}: missing DDS publisher graph')
        publishers = graph.get('publishers', graph)
        for label, (topic, node, direction) in specs.items():
            for endpoint in publishers.get(topic, []):
                if endpoint.get('node', '').rsplit('/', 1)[-1] != node:
                    continue
                guid_text = re.sub('[^0-9a-fA-F]', '', endpoint.get('guid', ''))
                if len(guid_text) < 32:
                    raise ValueError(f'{path}: invalid writer GUID for {topic}')
                guid = bytes.fromhex(guid_text[:32])
                if guid in writers and writers[guid]['label'] != label:
                    raise ValueError(f'{path}: GUID for multiple audited topics')
                writers[guid] = {'label': label, 'topic': topic, 'node': node, 'direction': direction,
                                 'identification': 'ROS graph'}
    return writers


def ipv4_header(packet):
    if not packet or packet[0] >> 4 != 4:
        return None
    if len(packet) < 20:
        raise ValueError('short IPv4 header')
    header_len = (packet[0] & 15) * 4
    total = struct.unpack_from('!H', packet, 2)[0]
    if header_len < 20 or total < header_len or len(packet) < header_len:
        raise ValueError('invalid IPv4 length')
    return packet[12:16], packet[16:20], total


class AnyWriter:
    def __contains__(self, _):
        return True


def goal_request(data, expected_uuids):
    """Identify a goal-specific CDR payload using the UUID and following map PoseStamped header."""
    if data[:2] not in (b'\x00\x00', b'\x00\x01'):
        return None
    endian = '<' if data[1] else '>'
    for goal in expected_uuids:
        at = data.find(goal, 4)
        if at < 0 or at + 32 > len(data):
            continue
        _, nanosecond, size = struct.unpack_from(endian + 'iII', data, at + 16)
        if nanosecond < NS and size == 4 and data[at + 28:at + 32] == b'map\x00':
            return goal.hex()
    return None


def action_statuses(data, expected_uuids):
    if not expected_uuids:
        return {}
    try:
        value = Cdr(data)
        count, = value.read('I', 4)
        if count > 1000:
            return {}
        found = {}
        for _ in range(count):
            goal, = value.read('16s', 1)
            value.read('iI', 4)
            status, = value.read('b', 1)
            if goal in expected_uuids and 0 <= status <= 6:
                found[goal.hex()] = status
        return found
    except (ValueError, struct.error):
        return {}


def capture_stats(path, log_path, lifecycle, start, end):
    result = {'coverage': 'unverified', 'tcpdump_stats': None}
    if log_path.is_file():
        stats = {}
        for key, pattern in {
            'captured': r'(?m)^(\d+) packets? captured\b',
            'received_by_filter': r'(?m)^(\d+) packets? received by filter\b',
            'dropped_by_kernel': r'(?m)^(\d+) packets? dropped by kernel\b',
        }.items():
            matches = re.findall(pattern, log_path.read_text(encoding='utf-8', errors='replace'))
            if matches:
                stats[key] = int(matches[-1])
        result['tcpdump_stats'] = stats or None
    if lifecycle is not None:
        result['lifecycle'] = lifecycle
        before, after = lifecycle.get('started_wall_ns'), lifecycle.get('stopped_wall_ns')
        result['coverage'] = ('verified' if type(before) is type(after) is int
                              and before <= start < end <= after and lifecycle.get('returncode') == 0 else 'incomplete')
    result['bytes'] = path.stat().st_size
    return result


def capture(path, label, writers, goals, pairs, windows, lifecycle, log_path):
    measure_start, measure_end, audit_start, audit_end = windows
    primary_pair, nat_pair = pairs
    primary_ips = tuple(str(ipaddress.IPv4Address(ip)) for ip in primary_pair)
    nat_ips = tuple(str(ipaddress.IPv4Address(ip)) for ip in nat_pair) if nat_pair else None
    details = capture_stats(path, log_path, lifecycle, min(measure_start, audit_start), max(measure_end, audit_end))
    stats = Counter()
    store = SampleStore(writers, stats)
    action_data = {}
    amount = Counter()
    counts = Counter()
    digest = hashlib.sha256()
    first = last = None
    any_writer = AnyWriter()
    alternate = label.startswith('alternate_')

    with path.open('rb') as stream:
        header = stream.read(24)
        digest.update(header)
        if len(header) != 24 or header[:4] not in MAGIC:
            raise ValueError(f'{path}: expected a classic pcap')
        order, ns_per_tick = MAGIC[header[:4]]
        major, minor, _, _, snaplen, linktype = struct.unpack(order + 'HHIIII', header[4:])
        linktype &= 0xFFFF
        if (major, minor) != (2, 4) or linktype not in (1, 12, 101, 113, 228, 276):
            raise ValueError(f'{path}: unsupported pcap version or link type {linktype}')

        while record := stream.read(16):
            digest.update(record)
            if len(record) != 16:
                raise ValueError(f'{path}: truncated packet record header')
            sec, fraction, included, original = struct.unpack(order + 'IIII', record)
            if fraction * ns_per_tick >= NS or included > min(MAX_RECORD, snaplen, original):
                raise ValueError(f'{path}: invalid packet record')
            frame = stream.read(included)
            digest.update(frame)
            if len(frame) != included:
                raise ValueError(f'{path}: truncated packet record payload')
            timestamp = sec * NS + fraction * ns_per_tick
            first = timestamp if first is None else min(first, timestamp)
            last = timestamp if last is None else max(last, timestamp)
            stats['packets'] += 1
            measure = label == 'primary' and measure_start <= timestamp < measure_end
            audit = audit_start <= timestamp < audit_end
            if not (measure or audit):
                continue
            if included < original:
                stats['snaplen_truncated_packets'] += 1
            try:
                packet = network_packet(frame, linktype)
                header_fields = ipv4_header(packet)
                if measure and header_fields is not None:
                    source, target, total = header_fields
                    if (source, target) == primary_pair:
                        direction = 'up'
                    elif (target, source) == primary_pair:
                        direction = 'down'
                    else:
                        direction = None
                    if direction:
                        amount[direction] += total
                        counts[direction] += 1
                if not audit or header_fields is None:
                    continue
                udp = udp_packet(packet, stats)
                if udp is not None and label == 'n3':
                    udp = gtpu_inner(udp, stats)
            except ValueError:
                stats['network_decode_failures'] += 1
                continue
            if udp is None:
                continue
            addresses = udp['src'], udp['dst']
            if addresses == primary_ips or (label == 'peer' and addresses == nat_ips):
                direction = 'up'
            elif addresses == primary_ips[::-1]:
                direction = 'down'
            elif not alternate:
                continue
            else:
                direction = None
            payload = udp['payload']
            for guid, sequence, data, fragment in rtps_samples(payload, writers, stats):
                spec = writers[guid]
                if spec['label'] == 'action_goal' or (not alternate and direction != spec['direction']):
                    continue
                key = guid, sequence
                store.add(key, data, fragment, timestamp, addresses)
                if spec['label'] == 'action_status' and not fragment:
                    found = action_statuses(data, goals)
                    if found:
                        action_data[key] = found
            if goals and (alternate or direction == 'down') and any(goal in payload for goal in goals):
                for guid, sequence, data, fragment in rtps_samples(payload, any_writer, stats):
                    found = goal_request(data, goals) if fragment is None else None
                    if found:
                        description = {'label': 'action_goal', 'topic': GOAL_TOPIC, 'direction': 'down',
                                       'identification': 'known action UUID followed by serialized map pose header'}
                        if guid in writers and writers[guid] != description:
                            raise ValueError(f'{path}: writer {guid.hex()} maps to multiple audited topics')
                        writers[guid] = description
                        key = guid, sequence
                        store.add(key, data, fragment, timestamp, addresses)
                        action_data[key] = found
    details.update(path=str(path), linktype=linktype, sha256=digest.hexdigest(),
                   first_packet_wall_ns=first, last_packet_wall_ns=last, stats=dict(stats),
                   target_data_submessages=dict(store.submessages),
                   target_complete_samples=dict(Counter(writers[key[0]]['label'] for key in store.complete
                                                        if store.classes[key] != 'different_tf')))
    return details, store, action_data, amount, counts


def analyze(args):
    addresses = tuple(ipaddress.IPv4Address(value).packed for value in (args.ue_ip, args.rcc_ip, args.upf_ip))
    pairs = (addresses[:2], (addresses[2], addresses[1]) if args.group != 'B' else None)
    windows = args.start_ns, args.end_ns, args.audit_start_ns, args.audit_end_ns
    required = ('scan', 'odom', 'odom_tf', 'remote_velocity')
    specs = SPECS
    goals = {value.bytes for value in args.goal_uuid} if args.group == 'A' else set()
    if args.group == 'A':
        specs = {'action_status': (STATUS_TOPIC, 'bt_navigator', 'up')}
        required = ('action_status',)
    paths = {'primary': args.primary, 'peer': args.peer}
    if args.n3 is not None:
        paths['n3'] = args.n3
    paths.update({f'alternate_{index}': path for index, path in enumerate(args.alternate)})
    conditions = json.loads(args.capture_lifecycle.read_text()) if args.capture_lifecycle else {}
    conditions = conditions.get('capture_lifecycle', conditions)
    writers = publisher_graphs(args.graph, specs)
    captures, stores, action_data = {}, {}, {}
    traffic = None
    errors = []
    for label, path in paths.items():
        lifecycle = conditions.get(label) if args.capture_lifecycle else None
        details, store, action, amount, counts = capture(path, label, writers, goals, pairs, windows,
                                                        lifecycle, path.with_suffix('.log'))
        captures[label], stores[label], action_data[label] = details, store, action
        if label == 'primary':
            duration = (args.end_ns - args.start_ns) / NS
            traffic = {direction: {'bytes': amount[direction], 'packets': counts[direction],
                                   'mbps': amount[direction] * 8 / duration / 1_000_000}
                       for direction in ('up', 'down')}
        logstats = details['tcpdump_stats'] or {}
        if logstats.get('dropped_by_kernel', 0):
            errors.append(f'{label}: tcpdump reported kernel drops')
        if ('captured' in logstats and logstats['captured'] != details['stats'].get('packets', 0)):
            errors.append(f'{label}: pcap packet count differs from tcpdump closeout')
        if args.capture_lifecycle and details['coverage'] != 'verified':
            errors.append(f'{label}: capture lifecycle does not prove window coverage')
        if label == 'primary' and details['stats'].get('network_decode_failures', 0):
            errors.append('primary: invalid packet headers observed in measured or audited window')
        if label.startswith('alternate_') and store.submessages:
            errors.append(f'{label}: target RTPS data seen on the alternate interface')
    if not args.alternate:
        errors.append('no alternate-interface pcap supplied')
    if args.group == 'C' and args.n3 is None:
        errors.append('no current N3 capture supplied for group C')
    if not all(traffic[direction]['packets'] for direction in ('up', 'down')):
        errors.append('primary: no measured IPv4 traffic in one or both directions')

    points = ('primary', 'peer', 'n3') if args.n3 is not None else ('primary', 'peer')
    common = stores['primary'].complete.keys() & stores['peer'].complete.keys()
    if 'n3' in stores:
        common &= stores['n3'].complete.keys()
    keys_by_label = defaultdict(list)
    conflicts = Counter()
    for key in sorted(common):
        spec = writers[key[0]]
        if len({stores[name].complete[key] for name in points}) != 1:
            conflicts[spec['label']] += 1
        elif stores['primary'].classes[key] != 'different_tf':
            keys_by_label[spec['label']].append(key)

    def example(key):
        return {'guid': key[0].hex(), 'sequence': key[1], 'sha256': stores['primary'].complete[key],
                'first_observation': {name: stores[name].first_observation[key] for name in points},
                'observed_action': action_data['primary'].get(key)}

    evidence = {}
    labels = (*specs, 'action_goal') if goals else tuple(specs)
    for label in labels:
        keys = keys_by_label[label]
        evidence[label] = {'matched_complete_samples': len(keys), 'cross_point_payload_conflicts': conflicts[label],
                           'examples': [example(key) for key in keys[:3]]}
        if label == 'remote_velocity':
            nonzero = [key for key in keys if stores['primary'].classes[key] == 'nonzero']
            evidence[label]['matched_nonzero_samples'] = len(nonzero)
            evidence[label]['nonzero_examples'] = [example(key) for key in nonzero[:3]]
            if not nonzero:
                errors.append(f'{label}: no matched nonzero velocity payload')
        if label == 'action_status':
            states = defaultdict(set)
            for key in keys:
                for target, status in action_data['primary'].get(key, {}).items():
                    states[target].add(status)
            evidence[label]['matched_goal_statuses'] = {target: sorted(statuses) for target, statuses in states.items()}
            if goals and not all(states[goal.hex()] for goal in goals):
                errors.append(f'{label}: no matched status payload for one or more requested goal UUIDs')
        if label == 'action_goal':
            goal_keys = {}
            for key in keys:
                goal_keys.setdefault(action_data['primary'][key], key)
            evidence[label]['matched_goal_uuids'] = sorted(goal_keys)
            evidence[label]['uuid_examples'] = {target: example(key) for target, key in goal_keys.items()}
        if label in required and not keys:
            errors.append(f'{label}: no identical full DDS payload across measured path')
    return {
        'group': args.group, 'status': 'verified' if not errors else 'insufficient_or_bypass_detected',
        'errors': errors, 'traffic': traffic, 'traffic_window_wall_ns': list(windows[:2]),
        'traffic_window_seconds': (args.end_ns - args.start_ns) / NS, 'audit_window_wall_ns': list(windows[2:]),
        'traffic_definition': 'IPv4 Total Length on primary UE interface, exact endpoint pair, fragments included',
        'ue_ip': args.ue_ip, 'rcc_ip': args.rcc_ip, 'matched_points': points,
        'captures': captures, 'evidence': evidence,
        'writers': {guid.hex(): definition for guid, definition in writers.items()},
        'limits': ['IPv4 fragments contribute to byte totals; they are excluded from DDS reconstruction.',
                   'DDS payload matching uses writer GUID, sequence number and complete payload SHA-256.',
                   'A goal-request identification by UUID and map PoseStamped header is supplemental to known status writers.',
                   'No-bypass evidence applies to the monitored interfaces, capture filters, audited writers and time window.'],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--group', choices=('A', 'B', 'C'), required=True)
    parser.add_argument('--start-ns', type=int, required=True)
    parser.add_argument('--end-ns', type=int, required=True)
    parser.add_argument('--audit-start-ns', type=int)
    parser.add_argument('--audit-end-ns', type=int)
    parser.add_argument('--graph', type=Path, action='append', required=True)
    parser.add_argument('--primary', type=Path, required=True)
    parser.add_argument('--peer', type=Path, required=True)
    parser.add_argument('--n3', type=Path)
    parser.add_argument('--alternate', type=Path, action='append', default=[])
    parser.add_argument('--capture-lifecycle', type=Path)
    parser.add_argument('--goal-uuid', type=uuid.UUID, action='append', default=[])
    parser.add_argument('--ue-ip')
    parser.add_argument('--rcc-ip', default='192.168.70.151')
    parser.add_argument('--upf-ip', default='192.168.70.134')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    args.audit_start_ns = args.start_ns if args.audit_start_ns is None else args.audit_start_ns
    args.audit_end_ns = args.end_ns if args.audit_end_ns is None else args.audit_end_ns
    args.ue_ip = args.ue_ip or ('192.168.70.150' if args.group == 'B' else '10.0.0.2')
    if not (0 <= args.start_ns < args.end_ns and 0 <= args.audit_start_ns < args.audit_end_ns):
        parser.error('expected nonnegative, increasing windows')
    paths = [args.primary, args.peer, *args.alternate] + ([args.n3] if args.n3 else [])
    if len({path.resolve() for path in paths}) != len(paths):
        parser.error('supply a distinct pcap for each capture point')
    try:
        result = analyze(args)
        payload = json.dumps(result, indent=2) + '\n'
        if args.output:
            args.output.write_text(payload, encoding='utf-8')
        else:
            sys.stdout.write(payload)
    except (OSError, ValueError, AttributeError, struct.error) as error:
        parser.exit(2, f'network audit: {error}\n')
    return 0 if result['status'] == 'verified' else 1


if __name__ == '__main__':
    sys.exit(main())
