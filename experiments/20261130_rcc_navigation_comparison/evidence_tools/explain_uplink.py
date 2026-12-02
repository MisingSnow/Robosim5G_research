#!/usr/bin/env python3
"""Attribute B/C uplink IPv4 packets using DDS writers from each round's ROS graph."""
import argparse
from collections import Counter, defaultdict
import hashlib
import ipaddress
import json
from pathlib import Path
import struct

from explain_a_downlink import packet_records
from network import AnyWriter, ipv4_header, rtps_samples, udp_packet


def explain(path, network):
    group = network['group']
    if group not in ('B', 'C'):
        raise ValueError('B or C network metrics required')
    primary = network['captures']['primary']
    sha256 = hashlib.sha256()
    with path.open('rb') as stream:
        while chunk := stream.read(1 << 20):
            sha256.update(chunk)
    digest = sha256.hexdigest()
    if digest != primary['sha256']:
        raise ValueError('The input does not match the audited primary pcap')

    start, end = network['traffic_window_wall_ns']
    endpoints = tuple(ipaddress.IPv4Address(network[field]).packed for field in ('ue_ip', 'rcc_ip'))
    writers = {bytes.fromhex(guid): description['label'] for guid, description in network['writers'].items()
               if description['direction'] == 'up'}
    label_bytes, label_packets = Counter(), Counter()
    category_bytes, category_packets = Counter(), Counter()
    seen_samples = defaultdict(set)
    parse_stats = Counter()

    for timestamp, packet in packet_records(path):
        if not start <= timestamp < end:
            continue
        header = ipv4_header(packet)
        if header is None or header[:2] != endpoints:
            continue
        total = header[2]
        if struct.unpack_from('!H', packet, 6)[0] & 0x3FFF:
            category = ('ipv4_fragment_not_attributed',)
        elif packet[9] != 17:
            category = ('non_udp_ipv4',)
        else:
            payload = udp_packet(packet, parse_stats)['payload']
            labels = set()
            other_writer = False
            for guid, sequence, _data, _fragment in rtps_samples(payload, AnyWriter(), parse_stats):
                label = writers.get(guid)
                if label is None:
                    other_writer = True
                    continue
                labels.add(label)
                seen_samples[label].add((guid, sequence))

            for label in labels:
                label_bytes[label] += total
                label_packets[label] += 1
            if other_writer:
                labels.add('unknown_dds_writer')
            if not labels:
                labels.add('rtps_without_sample_data' if payload.startswith(b'RTPS') else 'non_rtps_udp')
            category = tuple(sorted(labels))

        category_bytes[category] += total
        category_packets[category] += 1

    traffic = network['traffic']['up']
    if sum(category_bytes.values()) != traffic['bytes'] or sum(category_packets.values()) != traffic['packets']:
        raise ValueError('Diagnostic totals differ from the audited uplink traffic')

    return {
        'group': group,
        'traffic_window_wall_ns': [start, end],
        'source_pcap': str(path),
        'source_pcap_sha256': digest,
        'up_ipv4_bytes': traffic['bytes'],
        'up_ipv4_packets': traffic['packets'],
        'exclusive_packet_categories': [
            {'labels': labels, 'ipv4_bytes': count, 'packets': category_packets[labels]}
            for labels, count in category_bytes.most_common()
        ],
        'packets_carrying_each_known_writer_label': {
            label: {'ipv4_bytes': label_bytes[label], 'packets': label_packets[label],
                    'unique_dds_writer_sequence_pairs': len(seen_samples[label])}
            for label in sorted(set(writers.values()))
        },
        'rtps_decode_stats': dict(parse_stats),
        'scope': [
            'The audited UE to RCC endpoint pair and the archived resource window.',
            'Categories are mutually exclusive. A packet carrying multiple labels is counted in one combined category.',
            'Per-label counts may overlap. Packet bytes include headers, control submessages and repeated observations.',
            'Unique writer and sequence pairs count observed DATA or DATA_FRAG. This diagnostic does not reassemble IP fragments.',
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('network_json', type=Path)
    parser.add_argument('pcap', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    network = json.loads(args.network_json.read_text())
    args.output.write_text(json.dumps(explain(args.pcap, network), indent=2) + '\n')


if __name__ == '__main__':
    main()
