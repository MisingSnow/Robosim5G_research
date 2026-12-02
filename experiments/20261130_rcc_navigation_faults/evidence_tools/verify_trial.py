#!/usr/bin/env python3
"""Derive stage-four timing, motion, and recovery from captured monotonic events."""
import json
import math
from pathlib import Path
import sys


NS = 10**9
REMOTE = '/navigation/cmd_vel'
LOCAL = '/cmd_vel'


def rows(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def event(records, name):
    return next(record for record in records if record['event'] == name)


def topic(records, name):
    return [record for record in records if record.get('topic') == name]


def between(records, start, end):
    return [record for record in records if start <= record['mono_ns'] < end]


def moving(record, tolerance):
    return max(math.hypot(*record['linear']), math.hypot(*record['angular'])) >= tolerance


def state_at(records, uuid, time_ns):
    return next((record['status'] for record in reversed(records)
                 if record['event'] == 'action_status' and record['uuid'] == uuid
                 and record['mono_ns'] <= time_ns), None)


def main():
    directory, direction = Path(sys.argv[1]), sys.argv[2]
    ue, rcc, old = (rows(directory / f'{role}.jsonl') for role in ('ue', 'rcc', 'old-goal'))
    timeline = json.loads((directory / 'timeline.json').read_text())
    old_id = event(old, 'goal_ack')['uuid']
    request = event(old, 'cancel_request')
    assert event(old, 'goal_result')['status'] == 5 and event(old, 'cancel_ack')['accepted']
    assert ue[-1]['event'] == rcc[-1]['event'] == 'end'
    assert (directory / 'iptables-before.txt').read_bytes() == (directory / 'iptables-after.txt').read_bytes()
    odom, local, transmitted, received = (
        topic(data, name) for data, name in ((ue, '/odom'), (ue, LOCAL), (rcc, REMOTE), (ue, REMOTE))
    )
    scans, rcc_odom, clock = (topic(rcc, name) for name in ('/scan', '/odom', '/clock'))
    baseline = event(timeline, 'baseline_confirmed')
    assert baseline['realtime_factor'] >= 0.35
    measurements = {'mode': direction, 'uuid': old_id, 'terminal_status': 5,
                    'baseline_realtime_factor': baseline['realtime_factor']}
    if direction != 'cancel':
        interruption = rows(directory / 'interruption.jsonl')
        on, off = event(interruption, 'fault_on'), event(interruption, 'fault_off')
        start, finish = on['mono_ns'], off['mono_ns']
        body_end = finish
        assert not off['present']
        counter = int(event(interruption, 'fault_counter')['rule'].split()[0])
        assert counter > 0
        left, right = start + 200_000_000, finish - 200_000_000
        got_scan = [row for row in between(scans, left, right) if row['valid_rays'] >= 10]
        got_odom = between(rcc_odom, left, right)
        got_clock = between(clock, left, right)
        got_speed = [row for row in between(received, left, right) if row['stamp_ns'] > on['wall_ns']]
        in_fault = between(transmitted if direction == 'up' else local, start, finish)
        zeros = next(row for index, row in enumerate(in_fault)
                     if all(not moving(later, 1e-8) for later in in_fault[index:]))
        signal = scans if direction == 'up' else received
        last = next(row for row in reversed(signal) if row['mono_ns'] <= zeros['mono_ns'] and
                    (row.get('valid_rays', 999) >= 10 if direction == 'up'
                     else 0 <= row['wall_ns'] - row['stamp_ns'] <= 750_000_000))
        react = (zeros['mono_ns'] - last['mono_ns']) / NS
        if direction == 'up':
            assert react <= 1.20 and not (got_scan or got_odom or got_clock) and len(got_speed) >= 5
            guarded_side, reason = 'rcc', 'scan has no fresh data'
        else:
            assert react <= 0.95 and not got_speed and len(got_scan) >= 5 and len(got_odom) >= 5
            assert any(moving(row, 0.01) for row in between(transmitted, left, right))
            guarded_side, reason = 'ue', 'remote command stream timed out'
        guard_log = (directory / f'{guarded_side}-gate.log').read_text()
        assert f'Holding zero velocity for goal {old_id}: {reason}.' in guard_log
        restored = event(timeline, 'both_streams_restored')['mono_ns']
        observed = event(timeline, 'old_target_observation_end')['mono_ns']
        last_scan_stamp = next(row['stamp_ns'] for row in reversed(scans) if row['mono_ns'] < start)
        fresh_scan = next(row for row in scans if row['mono_ns'] >= finish and row['stamp_ns'] > last_scan_stamp)
        fresh_speed = next(row for row in received if row['mono_ns'] >= finish and row['stamp_ns'] > off['wall_ns'])
        wait_start = max(restored, fresh_scan['mono_ns'], fresh_speed['mono_ns'])
        assert observed - wait_start >= 2 * NS
        assert state_at(rcc, old_id, wait_start) == state_at(rcc, old_id, observed) == 2
        recovered = between(odom, wait_start, observed)
        assert len(recovered) > 10 and all(not moving(row, 0.01) for row in recovered)
        recovered_commands = between(local, wait_start, observed)
        assert len(recovered_commands) > 10 and all(not moving(row, 1e-8) for row in recovered_commands)
        drift = math.dist(recovered[0]['position'], recovered[-1]['position'])
        assert drift <= 0.01
        new = rows(directory / 'new-goal.jsonl')
        new_result = event(new, 'goal_result')
        new_id = event(new, 'goal_ack')['uuid']
        assert new_id != old_id and new_result['status'] == 4
        assert any(moving(row, 0.05) for row in between(odom, event(new, 'goal_ack')['mono_ns'], new_result['mono_ns']))
        measurements.update(fault_seconds=(finish-start)/NS, dropped_udp=counter,
                            first_persistent_zero_mono_ns=zeros['mono_ns'], last_observed_input_mono_ns=last['mono_ns'],
                            last_input_to_zero_s=react, fault_to_zero_s=(zeros['mono_ns']-start)/NS,
                            fault_window_scan=len(got_scan), fault_window_rcc_odom=len(got_odom),
                            fault_window_clock=len(got_clock), fault_window_new_ue_speed=len(got_speed),
                            guard_reason=reason,
                            recovery_observation_s=(observed-wait_start)/NS, recovery_drift_m=drift,
                            new_uuid=new_id, new_result=new_result['status'])
    else:
        start = request['mono_ns']
        body_end = ue[-1]['mono_ns']
        commands = between(local, start, body_end)
        last_nonzero = max((i for i, row in enumerate(commands) if moving(row, 1e-8)), default=-1)
        measurements.update(cancel_to_local_zero_s=(commands[last_nonzero + 1]['mono_ns'] - start) / NS,
                            cancel_to_result_s=(event(old, 'goal_result')['mono_ns'] - start) / NS)
    before = next(row for row in reversed(odom) if row['mono_ns'] < start)
    speed, turn = (math.hypot(*before[key]) for key in ('linear', 'angular'))
    assert state_at(rcc, old_id, start) == 2
    assert speed >= 0.18 or (direction == 'cancel' and turn >= 0.20)
    post = between(odom, start, body_end)
    last_moving = max((index for index, row in enumerate(post) if moving(row, 0.01)), default=-1)
    settled = post[last_moving + 1]
    confirmed = next(row for row in post[last_moving + 1:] if row['mono_ns'] - settled['mono_ns'] >= NS / 2)
    assert (confirmed['mono_ns'] - start) / NS <= 6.0
    first = post[0]
    weight = (start - before['mono_ns']) / (first['mono_ns'] - before['mono_ns'])
    interpolated = [before_pos + weight * (after_pos - before_pos)
                    for before_pos, after_pos in zip(before['position'], first['position'])]
    assert math.dist(interpolated, baseline['odom_origin']) <= 0.35
    trajectory = [interpolated] + [row['position'] for row in post[:last_moving + 2]]
    distance = sum(math.dist(a, b) for a, b in zip(trajectory, trajectory[1:]))
    assert distance <= 0.50
    measurements.update(physical_stop_s=(settled['mono_ns']-start)/NS,
                        physical_confirmation_s=(confirmed['mono_ns']-start)/NS,
                        stop_distance_m=distance, trigger_mono_ns=start,
                        trigger_linear_mps=speed, trigger_angular_radps=turn)
    (directory / 'verification.json').write_text(json.dumps(measurements, indent=2) + '\n')
    print(json.dumps(measurements, indent=2))


if __name__ == '__main__':
    main()
