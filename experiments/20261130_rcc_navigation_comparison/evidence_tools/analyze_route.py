#!/usr/bin/env python3
"""Summarize archived Stage 5 action, navigation, and local odometry records."""
import argparse
from bisect import bisect_left
import json
import math
from pathlib import Path
import statistics


NS = 10**9
POSE_LIMIT_NS = 300_000_000
CLOCK_GAP_NS = 500_000_000


def read_jsonl(path):
    with Path(path).open() as stream:
        return [json.loads(line) for line in stream if line.strip()]


def records(items, kind):
    return [item for item in items if item['event'] == kind]


def clock_at(samples, when):
    i = bisect_left([row['mono_ns'] for row in samples], when)
    if i < len(samples) and samples[i]['mono_ns'] == when:
        return samples[i]['stamp_ns']
    if i == 0 or i >= len(samples):
        return None
    a, b = samples[i - 1], samples[i]
    gap = b['mono_ns'] - a['mono_ns']
    if not 0 < gap <= CLOCK_GAP_NS or b['stamp_ns'] < a['stamp_ns']:
        return None
    return round(a['stamp_ns'] + (b['stamp_ns'] - a['stamp_ns']) * (when - a['mono_ns']) / gap)


def nearby(samples, when):
    if not samples:
        return None
    row = min(samples, key=lambda item: abs(item['mono_ns'] - when))
    return row if abs(row['mono_ns'] - when) <= POSE_LIMIT_NS else None


def angular_error(a, b):
    return abs(math.atan2(math.sin(a - b), math.cos(a - b)))


def span(samples, key, start, end):
    return [row for row in samples if start <= row[key] <= end]


def settled_at(odometry, result_ns, end_ns):
    quiet_since = None
    previous = None
    for item in span(odometry, 'mono_ns', result_ns, end_ns):
        now = item['mono_ns']
        if previous is not None and now - previous > POSE_LIMIT_NS:
            quiet_since = None
        previous = now
        if item['linear_speed'] >= 0.01 or item['angular_speed'] >= 0.01:
            quiet_since = None
        elif quiet_since is None:
            quiet_since = now
        elif now - quiet_since >= NS // 2:
            return quiet_since
    return None


def distribution(values):
    if not values:
        return {'count': 0, 'p50': None, 'p95': None, 'max': None}
    p95 = sorted(values)[math.ceil(0.95 * len(values)) - 1]
    return {'count': len(values), 'p50': statistics.median(values), 'p95': p95, 'max': max(values)}


def measure_route(client_log, navigation_log, vehicle_log):
    actions, nav, vehicle = map(read_jsonl, (client_log, navigation_log, vehicle_log))
    send = records(actions, 'goal_send')
    route_finished = next(iter(records(actions, 'route_finished')), None)
    faults = []
    if not send:
        faults.append('no goals sent')
    if route_finished is None:
        faults.append('client missing completion event')
    for stream, role in ((nav, 'navigation'), (vehicle, 'vehicle')):
        if not records(stream, 'finished') or not records(stream, 'ready'):
            faults.append(f'{role} observer missing ready or completion marker')
    poses, clock = (records(nav, kind) for kind in ('pose', 'clock'))
    odom = records(vehicle, 'odom')
    velocity = records(vehicle, 'cmd_vel')
    vehicle_end = vehicle[-1]['mono_ns'] if vehicle else 0
    goals = []
    for ordinal, start in enumerate(send):
        ident = start['uuid']
        target = start['target']
        events = [item for item in actions if item.get('uuid') == ident]
        ack = next(iter(records(events, 'goal_ack')), None)
        result = next(iter(records(events, 'goal_result')), None)
        terminal = ack if ack is not None and not ack['accepted'] else result
        if terminal is None:
            faults.append(f'{ident} has no terminal goal observation')
        end = terminal or route_finished or start
        starting_pose, final_pose = (nearby(poses, moment['mono_ns']) for moment in (start, end))
        initial_sim, final_sim = (clock_at(clock, moment['mono_ns']) for moment in (start, end))
        feedback = records(events, 'feedback')
        map_final = final_pose['map_pose'] if final_pose else None
        position_error = math.hypot(map_final['x'] - target['x'], map_final['y'] - target['y']) if map_final else None
        heading_error = angular_error(map_final['yaw'], target['yaw']) if map_final else None
        observation_end = send[ordinal + 1]['mono_ns'] if ordinal + 1 < len(send) else vehicle_end
        settled_ns = settled_at(odom, end['mono_ns'], observation_end) if result is not None else None
        settled_pose = nearby(poses, settled_ns) if settled_ns is not None else None
        map_settled = settled_pose['map_pose'] if settled_pose else None
        goals.append({
            'index': start['index'], 'uuid': ident, 'target': target,
            'accepted': ack['accepted'] if ack else None,
            'status': result['status'] if result else None,
            'timed_out': result.get('timed_out', False) if result else None,
            'sent_wall_ns': start['wall_ns'], 'sent_mono_ns': start['mono_ns'],
            'terminal_wall_ns': end['wall_ns'], 'terminal_mono_ns': end['mono_ns'],
            'duration_wall_s': (end['mono_ns'] - start['mono_ns']) / NS if terminal else None,
            'duration_sim_s': (final_sim - initial_sim) / NS
            if terminal and initial_sim is not None and final_sim is not None else None,
            'start_sim_ns': initial_sim, 'terminal_sim_ns': final_sim,
            'feedback_count': len(feedback),
            'recoveries': max((item['recovery_count'] for item in feedback), default=None),
            'start_pose_estimate': starting_pose,
            'terminal_pose_estimate': final_pose,
            'position_error_m': position_error,
            'heading_error_rad': heading_error,
            'within_nav_tolerance': position_error <= 0.25 and heading_error <= 0.25 if map_final else None,
            'settled_pose_estimate': settled_pose,
            'settled_after_result_wall_s': (settled_ns - end['mono_ns']) / NS if settled_ns is not None else None,
            'settled_position_error_m': math.hypot(map_settled['x'] - target['x'], map_settled['y'] - target['y'])
            if map_settled else None,
            'settled_heading_error_rad': angular_error(map_settled['yaw'], target['yaw']) if map_settled else None,
        })

    summary = {'collection_complete': False, 'collection_errors': faults, 'goals': goals,
               'outcome': route_finished['outcome'] if route_finished else 'unknown',
               'goals_planned': route_finished['goals_requested'] if route_finished else None,
               'goals_sent': len(goals), 'goals_accepted': sum(goal['accepted'] is True for goal in goals),
               'goals_succeeded': sum(goal['status'] == 4 for goal in goals),
               'goals_canceled': sum(goal['status'] == 5 for goal in goals),
               'goals_timed_out': sum(goal['timed_out'] is True for goal in goals),
               'goals_aborted': sum(goal['status'] == 6 for goal in goals),
               'goals_rejected': sum(goal['accepted'] is False for goal in goals)}
    if not goals:
        return summary

    start = goals[0]['sent_mono_ns']
    end = goals[-1]['terminal_mono_ns']
    for stream, role in ((nav, 'navigation'), (vehicle, 'vehicle')):
        if not stream or stream[0]['mono_ns'] > start or stream[-1]['mono_ns'] < end:
            faults.append(f'{role} observer does not cover the task window')
    gaps = []
    duration = (end - start) / NS
    start_sim, end_sim = goals[0]['start_sim_ns'], goals[-1]['terminal_sim_ns']
    elapsed_sim = (end_sim - start_sim) / NS if start_sim is not None and end_sim is not None else None
    poses_complete = all(goal['start_pose_estimate'] is not None and goal['terminal_pose_estimate'] is not None
                         for goal in goals)
    if elapsed_sim is None or elapsed_sim < 0:
        gaps.append('missing or regressing task clock at route boundary')
    if not poses_complete:
        gaps.append('missing map pose near goal boundary')

    all_scan = span(records(nav, 'scan'), 'mono_ns', start, end)
    valid_scan = [row for row in all_scan if row['valid_rays'] >= 10 and row['frame'] and row['stamp_ns']]
    tf = span(records(nav, 'scan_tf'), 'scan_received_mono_ns', start, end)
    tf_map = [row for row in tf if 'map_available' in row]
    ages = [(row['clock_ns'] - row['stamp_ns']) / 1e6 for row in valid_scan if row['clock_ns'] is not None]
    speeds = span(velocity, 'mono_ns', start, end)
    local_odom = span(odom, 'mono_ns', start, end)
    command_gaps = [(b['mono_ns'] - a['mono_ns']) / 1e6 for a, b in zip(speeds, speeds[1:])]
    summary.update(
        collection_complete=not faults,
        metric_gaps=gaps,
        start_wall_ns=goals[0]['sent_wall_ns'], end_wall_ns=goals[-1]['terminal_wall_ns'],
        start_mono_ns=start, end_mono_ns=end, start_sim_ns=start_sim, end_sim_ns=end_sim,
        task_wall_s=duration, task_sim_s=elapsed_sim,
        realtime_factor=elapsed_sim / duration if elapsed_sim is not None and duration > 0 else None,
        clock_regressions=len(span(records(nav, 'clock_regression'), 'mono_ns', start, end)),
        valid_scans=len(valid_scan), scans=len(all_scan), scan_sim_age_ms=distribution(ages),
        scan_negative_age_count=sum(age < 0 for age in ages),
        odom_scan_tf_available=sum(row['available'] for row in tf), odom_scan_tf_checked=len(tf),
        map_scan_tf_available=sum(row['map_available'] for row in tf_map), map_scan_tf_checked=len(tf_map),
        vehicle_odom_count=len(local_odom), vehicle_cmd_count=len(speeds),
        vehicle_cmd_observed_gap_ms=distribution(command_gaps),
        last_estimated_position_error_m=goals[-1]['position_error_m'],
        last_estimated_heading_error_rad=goals[-1]['heading_error_rad'],
        last_settled_position_error_m=goals[-1]['settled_position_error_m'],
        last_settled_heading_error_rad=goals[-1]['settled_heading_error_rad'],
        recoveries=sum(goal['recoveries'] for goal in goals) if all(goal['recoveries'] is not None for goal in goals) else None,
    )
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('client', type=Path)
    parser.add_argument('navigation', type=Path)
    parser.add_argument('vehicle', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    result = json.dumps(measure_route(args.client, args.navigation, args.vehicle), indent=2, ensure_ascii=False) + '\n'
    if args.output:
        args.output.write_text(result)
    else:
        print(result, end='')


if __name__ == '__main__':
    main()
