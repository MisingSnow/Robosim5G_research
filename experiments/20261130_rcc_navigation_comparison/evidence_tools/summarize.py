#!/usr/bin/env python3
"""Build the stage-five per-round CSV and descriptive statistics from archived metrics."""
import csv
import json
from pathlib import Path
import re
from statistics import median


STAGE = Path(__file__).resolve().parents[1]
ROUTE_FIELDS = (
    'outcome', 'goals_planned', 'goals_sent', 'goals_accepted', 'goals_succeeded',
    'goals_canceled', 'goals_timed_out', 'goals_aborted', 'goals_rejected', 'recoveries',
    'task_wall_s', 'task_sim_s', 'realtime_factor', 'clock_regressions', 'scans', 'valid_scans',
    'odom_scan_tf_available', 'odom_scan_tf_checked', 'map_scan_tf_available', 'map_scan_tf_checked',
    'last_estimated_position_error_m', 'last_estimated_heading_error_rad',
    'last_settled_position_error_m', 'last_settled_heading_error_rad',
)
RESOURCE_FIELDS = (
    'sample_s', 'sample_shortened', 'max_bracket_s', 'ue_cpu_cores', 'rcc_cpu_cores',
    'ue_rcc_cpu_cores', 'simulation_cpu_cores', 'gnb_cpu_cores', 'upf_cpu_cores',
    'host_busy_fraction', 'up_bytes', 'down_bytes', 'up_mbps', 'down_mbps',
)
OTHER_FIELDS = (
    'a_wall_s', 'c_wall_s', 'scan_age_p95_sim_ms', 'scan_age_max_sim_ms',
    'vehicle_cmd_samples', 'vehicle_cmd_gap_p95_wall_ms', 'vehicle_cmd_gap_max_wall_ms',
    'path_status', 'issues', 'evidence_dir',
)
STATS = (
    'task_wall_s', 'task_sim_s', 'realtime_factor', 'sample_s', 'ue_cpu_cores', 'rcc_cpu_cores',
    'ue_rcc_cpu_cores', 'simulation_cpu_cores', 'gnb_cpu_cores', 'upf_cpu_cores',
    'host_busy_fraction', 'up_mbps', 'down_mbps', 'up_bytes', 'down_bytes',
    'last_estimated_position_error_m', 'last_estimated_heading_error_rad',
    'last_settled_position_error_m', 'last_settled_heading_error_rad',
    'a_wall_s', 'c_wall_s', 'scan_age_p95_sim_ms', 'vehicle_cmd_gap_p95_wall_ms',
)


def optional_json(path):
    return json.loads(path.read_text()) if path.is_file() else {}


def flatten(directory, group):
    data = optional_json(directory / 'metrics.json')
    route = data.get('route', optional_json(directory / 'route-summary.json'))
    resources = data.get('resources', {})
    cpu = resources.get('cpu_logical_cores', {})
    traffic = resources.get('traffic', {})
    row = {key: route.get(key) for key in ROUTE_FIELDS}
    row.update({key: resources.get(key) for key in RESOURCE_FIELDS})
    row.update(run=directory.name, group=group, valid=int(data.get('valid', False)),
               task_valid=int(data.get('task_valid', route.get('collection_complete', False))),
               path_status=data.get('path_status'), evidence_dir=f'rounds/{directory.name}')
    for field, container in (('ue', 'ue_turtlebot'), ('rcc', 'rcc'), ('simulation', 'simulation'),
                             ('gnb', 'oai-gNB1'), ('upf', 'oai-upf')):
        row[f'{field}_cpu_cores'] = cpu.get(container)
    if cpu:
        row['ue_rcc_cpu_cores'] = cpu['ue_turtlebot'] + cpu['rcc']
    for direction in ('up', 'down'):
        for metric in ('bytes', 'mbps'):
            row[f'{direction}_{metric}'] = traffic.get(direction, {}).get(metric)
    for goal in route.get('goals', []):
        label = goal['target']['label'].lower()
        row[f'{label}_wall_s'] = goal['duration_wall_s']
    row['vehicle_cmd_samples'] = route.get('vehicle_cmd_count')
    for stem, collection, label in (
        ('scan_age', 'scan_sim_age_ms', 'sim_ms'),
        ('vehicle_cmd_gap', 'vehicle_cmd_observed_gap_ms', 'wall_ms'),
    ):
        for metric in ('p95', 'max'):
            row[f'{stem}_{metric}_{label}'] = route.get(collection, {}).get(metric)
    issue_log = STAGE / 'rounds' / f'{directory.name}.collect.log'
    failure = issue_log.read_text().splitlines()[-1:] if not data and issue_log.is_file() else []
    row['issues'] = ' | '.join(data.get('issues', []) or route.get('collection_errors', []) or failure)
    if not row['valid'] and not row['issues']:
        row['issues'] = 'Metrics unavailable'
    return row


def write_summary(path, rows):
    with path.open('w', newline='') as output:
        writer = csv.DictWriter(output, fieldnames=('run', 'group', 'valid', 'task_valid', *ROUTE_FIELDS,
                                                    *RESOURCE_FIELDS, *OTHER_FIELDS))
        writer.writeheader()
        writer.writerows(rows)


def by_group(rows):
    groups = {}
    for group in 'ABC':
        tasks = [row for row in rows if row['group'] == group and row['task_valid']]
        resources = [row for row in rows if row['group'] == group and row['valid']]
        full_windows = [row for row in resources if row['sample_shortened'] is False]
        summary = {'valid_rounds': len(resources), 'task_valid_rounds': len(tasks)}
        summary['complete_route_successes'] = sum(row['outcome'] == 'succeeded' for row in tasks)
        summary['full_resource_windows'] = len(full_windows)
        for key in ('goals_planned', 'goals_sent', 'goals_accepted', 'goals_succeeded', 'goals_canceled',
                    'goals_timed_out', 'goals_aborted', 'goals_rejected', 'recoveries', 'valid_scans',
                    'scans', 'odom_scan_tf_available', 'odom_scan_tf_checked', 'map_scan_tf_available',
                    'map_scan_tf_checked'):
            summary[key] = sum(row[key] for row in tasks if row[key] is not None)
        for key in STATS:
            population = tasks
            if key in RESOURCE_FIELDS:
                population = resources if key == 'sample_s' else full_windows
            values = [row[key] for row in population if row.get(key) is not None]
            if values:
                summary[key] = dict(n=len(values), median=median(values), min=min(values), max=max(values))
        groups[group] = summary
    return groups


def main():
    pilots, formal = [], []
    for directory in sorted((STAGE / 'rounds').iterdir()):
        match = re.fullmatch(r'(pilot|R0[1-3])-([ABC])(?:-[A-Za-z0-9-]+)?', directory.name)
        if directory.is_dir() and match:
            (pilots if match[1] == 'pilot' else formal).append(flatten(directory, match[2]))
    write_summary(STAGE / 'pilot-summary.csv', pilots)
    write_summary(STAGE / 'summary.csv', formal)
    groups = by_group(formal)
    (STAGE / 'summary-groups.json').write_text(json.dumps(groups, indent=2) + '\n')


if __name__ == '__main__':
    main()
