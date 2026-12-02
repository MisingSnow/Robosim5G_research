#!/usr/bin/env python3
"""Diagnose group A endpoint traffic from the archived six-second IPv4 measurement."""
import argparse
from collections import Counter
import hashlib
import ipaddress
import json
from pathlib import Path
import struct

from network import AnyWriter, Cdr, MAGIC, NS, ipv4_header, network_packet, rtps_samples


def packet_records(path):
    with path.open('rb') as stream:
        header = stream.read(24)
        order, tick_ns = MAGIC[header[:4]]
        link = struct.unpack_from(order + 'I', header, 20)[0] & 0xFFFF
        while record := stream.read(16):
            second, fraction, included, _ = struct.unpack(order + 'IIII', record)
            frame = stream.read(included)
            if len(frame) != included:
                raise ValueError('truncated pcap')
            yield second * NS + fraction * tick_ns, network_packet(frame, link)


def participant_entities(data, writer):
    """Decode the local Humble rmw_dds_common/msg/ParticipantEntitiesInfo wire shape."""
    try:
        cdr = Cdr(data)
        participant, = cdr.read('24s', 1)
        if participant != writer[:12] + b'\x00\x00\x01\xc1' + b'\x00' * 8:
            return None
        node_count, = cdr.read('I', 4)
        if not 1 <= node_count <= 1000:
            return None
        nodes = []
        for _ in range(node_count):
            namespace, name = (cdr.string().decode('utf-8') for _ in range(2))
            counts = {}
            for endpoints in ('reader_gids', 'writer_gids'):
                count, = cdr.read('I', 4)
                if count > 5000:
                    return None
                gids, = cdr.read(f'{24 * count}s', 1)
                if any(gids[offset:offset + 12] != participant[:12]
                       for offset in range(0, len(gids), 24)):
                    return None
                counts[endpoints] = count
            nodes.append(dict(namespace=namespace, name=name, **counts))
        tail = cdr.data[cdr.offset:]
        if len(tail) > 3 or any(tail):
            return None
        return nodes
    except (ValueError, struct.error):
        return None


def assembled(fragments, size):
    pieces = []
    cursor = 0
    for offset, payload in sorted(fragments.items()):
        if offset != cursor:
            return None
        cursor += len(payload)
        pieces.append(payload)
    return b''.join(pieces) if size == cursor else None


def explain(path, network):
    start, end = network['traffic_window_wall_ns']
    down_pair = tuple(ipaddress.IPv4Address(network[key]).packed for key in ('rcc_ip', 'ue_ip'))
    packet_counts, ports, participants = Counter(), Counter(), Counter()
    categories, graph_data, writer_retransmissions = Counter(), Counter(), Counter()
    examples, sequence_digests, pending = {}, {}, {}

    for ts, ip in packet_records(path):
        if not start <= ts < end:
            continue
        header = ipv4_header(ip)
        if header is None or header[:2] != down_pair:
            continue
        size = header[2]
        packet_counts['all'] += 1
        if ip[9] != 17:
            categories['non_udp'] += size
            continue
        header_len = (ip[0] & 15) * 4
        payload = ip[header_len:size]
        ip_bytes = size
        tag, flags = struct.unpack_from('!HH', ip, 4)
        offset = (flags & 0x1FFF) * 8
        more = bool(flags & 0x2000)
        if offset or more:
            packet_counts['ipv4_fragments'] += 1
            fragments, total_bytes, final_size = pending.get(tag, ({}, 0, None))
            if offset in fragments:
                raise ValueError('duplicate IPv4 fragment offset in the diagnostic window')
            fragments[offset] = payload
            ip_bytes += total_bytes
            final_size = final_size if more else offset + len(payload)
            payload = assembled(fragments, final_size)
            if payload is None:
                pending[tag] = fragments, ip_bytes, final_size
                continue
            del pending[tag]
            packet_counts['reassembled_udp_datagrams'] += 1

        source, destination, udp_len = struct.unpack_from('!HHH', payload)
        if udp_len != len(payload):
            raise ValueError('reassembled UDP length does not match its header')
        ports[(source, destination)] += ip_bytes
        payload = payload[8:]
        if not payload.startswith(b'RTPS'):
            categories['non_rtps_udp'] += ip_bytes
            continue
        prefix = payload[8:20].hex()
        participants[prefix] += ip_bytes
        graph_writer = None
        for writer, sequence, data, fragment in rtps_samples(payload, AnyWriter(), Counter()):
            if fragment:
                continue
            nodes = participant_entities(data, writer)
            if nodes is None:
                continue
            graph_writer = writer.hex()
            sample_key = graph_writer, sequence
            sample_digest = hashlib.sha256(data).hexdigest()
            if sample_key in sequence_digests:
                if sequence_digests[sample_key] != sample_digest:
                    raise ValueError('conflicting payloads for one DDS writer and sequence')
                writer_retransmissions[graph_writer] += 1
            sequence_digests[sample_key] = sample_digest
            examples.setdefault(graph_writer, {'first_sequence': sequence, 'first_wall_ns': ts,
                                                'nodes': nodes, 'payload_sha256': sample_digest})
        if graph_writer is not None:
            graph_data[graph_writer] += ip_bytes
            categories['ros_graph_data'] += ip_bytes
        else:
            categories['other_rtps'] += ip_bytes

    categories['incomplete_fragments'] = sum(total_bytes for _, total_bytes, _ in pending.values())
    if sum(categories.values()) != network['traffic']['down']['bytes']:
        raise ValueError('diagnostic bytes do not account for the full measured downlink')
    if packet_counts['all'] != network['traffic']['down']['packets']:
        raise ValueError('diagnostic packet count does not match the measured downlink')
    return {'traffic_window_wall_ns': [start, end], 'source_pcap': str(path),
            'source_pcap_sha256': network['captures']['primary']['sha256'],
            'down_ipv4_bytes': network['traffic']['down']['bytes'], 'packet_counts': dict(packet_counts),
            'ipv4_bytes_by_udp_port': {f'{source}->{target}': value for (source, target), value in ports.most_common()},
            'ipv4_bytes_by_rtps_participant_prefix': dict(participants.most_common()),
            'ipv4_bytes_by_payload_class': dict(categories),
            'ros_graph_data': {writer: {'ipv4_bytes': byte_count,
                                       'unique_dds_sequences': sum(guid == writer for guid, _ in sequence_digests),
                                       'additional_observations_of_identical_sequence': writer_retransmissions[writer],
                                       'example': examples[writer]}
                               for writer, byte_count in graph_data.items()},
            'scope': 'Group A primary interface and archived measurement window. Categories use the IPv4 total length of packets carrying the observed payloads, including fragments.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('network_json', type=Path)
    parser.add_argument('pcap', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    network = json.loads(args.network_json.read_text())
    if network['group'] != 'A':
        parser.error('expected group A network metrics')
    digest = hashlib.sha256()
    with args.pcap.open('rb') as stream:
        while chunk := stream.read(1 << 20):
            digest.update(chunk)
    if digest.hexdigest() != network['captures']['primary']['sha256']:
        parser.error('expected the exact primary pcap from the network metrics')
    args.output.write_text(json.dumps(explain(args.pcap, network), indent=2) + '\n')


if __name__ == '__main__':
    main()
