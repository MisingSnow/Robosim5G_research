#!/usr/bin/env python3
"""Recompute task metrics, CPU counters, byte rates, and path validity for one round."""
import argparse
from bisect import bisect_left
import json
from pathlib import Path
import subprocess
import sys

from analyze_route import measure_route


NS = 10**9
HERE = Path(__file__).resolve().parent
WINDOW_NS = 6 * NS


def read(path):
    return json.loads(path.read_text())


def jsonl(path):
    with path.open() as stream:
        return [json.loads(row) for row in stream if row.strip()]


def write(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n')


def at(rows, instant):
    points = [r['mono_ns'] for r in rows]
    index = bisect_left(points, instant)
    if index == 0 or index == len(rows):
        raise ValueError('CPU readings do not bracket the traffic window')
    left, right = rows[index - 1:index + 1]
    span = right['mono_ns'] - left['mono_ns']
    if span > 500_000_000:
        raise ValueError(f'CPU boundary sample gap {span / NS:.3f}s exceeds 0.50s')
    weight = (instant - left['mono_ns']) / span

    def lerp(a, b):
        if b < a:
            raise ValueError('CPU counter decreased')
        return a + weight * (b - a)

    usage = {key: lerp(left['usage_usec'][key], right['usage_usec'][key]) for key in left['usage_usec']}
    host_ticks = [lerp(a, b) for a, b in zip(left['host_ticks'], right['host_ticks'])]
    wall_ns = lerp(left['wall_ns'], right['wall_ns'])
    return usage, host_ticks, span, wall_ns


def score(directory):
    capture = read(directory / 'collection.json')
    if capture['status'] != 'captured':
        raise ValueError('Round did not finish data collection')
    if capture.get('containers_unchanged') is False:
        raise ValueError('A sampled container restarted during the round')
    route = measure_route(directory / 'route.jsonl', directory / 'navigation.jsonl', directory / 'vehicle.jsonl')
    write(directory / 'route-summary.json', route)
    if not route['collection_complete']:
        raise ValueError(f"Route evidence incomplete: {route['collection_errors']}")
    if any(code != 0 for code in capture['observer_exit'].values()):
        raise ValueError('Observer terminated without a clean close')

    records = jsonl(directory / 'route.jsonl')
    sends = [row for row in records if row['event'] == 'goal_send']
    first = sends[0]
    first_done = next(row for row in records if row.get('uuid') == first['uuid'] and
                      (row['event'] == 'goal_result' or (row['event'] == 'goal_ack' and not row['accepted'])))
    end_mono = min(first['mono_ns'] + WINDOW_NS, first_done['mono_ns'])
    duration_ns = end_mono - first['mono_ns']
    wall_end = first['wall_ns'] + duration_ns
    if abs((route['end_wall_ns'] - route['start_wall_ns']) -
           (route['end_mono_ns'] - route['start_mono_ns'])) > 2_000_000:
        raise ValueError('Wall and monotonic task windows differ by more than 2 ms')
    cpu_rows = jsonl(directory / 'cpu.jsonl')
    start_usage, start_ticks, start_span, start_wall = at(cpu_rows, first['mono_ns'])
    end_usage, end_ticks, end_span, end_wall = at(cpu_rows, end_mono)
    if max(abs(start_wall - first['wall_ns']), abs(end_wall - wall_end)) > 2_000_000:
        raise ValueError('Wall and monotonic traffic/CPU windows differ by more than 2 ms')
    deltas = {name: end_usage[name] - value for name, value in start_usage.items()}
    if min(deltas.values()) < 0:
        raise ValueError('A container CPU counter reset in the measurement window')
    host = [b - a for a, b in zip(start_ticks, end_ticks)]
    tasks = {name: microseconds / (duration_ns / 1000) for name, microseconds in deltas.items()}

    primary = capture['primary']
    alternates = [name for name in sorted(capture['captures']) if name.startswith('ue-') and name != primary]
    labels = {'primary': primary, 'peer': 'rcc', 'n3': 'n3',
              **{f'alternate_{index}': label for index, label in enumerate(alternates)}}
    lifecycle = {key: {
        'started_wall_ns': capture['captures_ready']['wall_ns'],
        'stopped_wall_ns': capture.get('captures_stopping', cpu_rows[-1])['wall_ns'],
        'returncode': capture['captures'][label]['exit'],
    } for key, label in labels.items()}
    write(directory / 'capture-lifecycle.json', lifecycle)
    pcap = directory / 'captures'
    command = [
        sys.executable, str(HERE / 'network.py'), '--group', capture['group'],
        '--start-ns', str(first['wall_ns']), '--end-ns', str(wall_end),
        '--audit-start-ns', str(route['start_wall_ns']), '--audit-end-ns', str(route['end_wall_ns'] + NS // 2),
        '--graph', str(directory / 'rcc-graph.jsonl'), '--graph', str(directory / 'ue_turtlebot-graph.jsonl'),
        '--primary', str(pcap / f'{primary}.pcap'), '--peer', str(pcap / 'rcc.pcap'),
        '--capture-lifecycle', str(directory / 'capture-lifecycle.json'),
        '--output', str(directory / 'network.json'),
    ]
    if capture['group'] in ('A', 'C'):
        command += ['--n3', str(pcap / 'n3.pcap')]
    for label in alternates:
        command += ['--alternate', str(pcap / f'{label}.pcap')]
    for sent in sends:
        command += ['--goal-uuid', sent['uuid']]
    audit = subprocess.run(command, check=False)
    if audit.returncode not in (0, 1):
        raise RuntimeError('Network analysis failed to run')
    network = read(directory / 'network.json')
    no_loss = all(row.get('exit') == 0 and row.get('dropped') == 0 for row in capture['captures'].values())
    issues = network.get('errors', []) + ([] if no_loss else ['Capture helper exit or capture loss'])
    result = {
        'run': directory.name, 'group': capture['group'], 'valid': not issues, 'issues': issues,
        'task_valid': True,
        'route': route,
        'resources': {'sample_s': duration_ns / NS, 'sample_shortened': duration_ns < WINDOW_NS,
                      'start_mono_ns': first['mono_ns'], 'end_mono_ns': end_mono,
                      'max_bracket_s': max(start_span, end_span) / NS, 'cpu_logical_cores': tasks,
                      'host_busy_fraction': (sum(host) - host[3] - host[4]) / sum(host),
                      'traffic': network['traffic']},
        'path_status': network['status'],
    }
    write(directory / 'metrics.json', result)
    print(f"{directory.name}: {route['outcome']}, capture {'valid' if result['valid'] else issues}")
    return 0 if result['valid'] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('round', type=Path)
    args = parser.parse_args()
    return score(args.round)


if __name__ == '__main__':
    sys.exit(main())
