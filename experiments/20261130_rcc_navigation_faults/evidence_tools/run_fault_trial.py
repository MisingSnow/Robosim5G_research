#!/usr/bin/env python3
"""Collect one bounded, repeatable run in the prepared RoboSim5G simulation."""
from collections import Counter, defaultdict
from contextlib import ExitStack
import importlib.util
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import time
import uuid

sys.path.insert(0, str(Path.cwd()))
from tools.agv.run_e2_rounds import DOCKER, capture_args, tcpdump_mounts

root = Path('experiments/20261130_rcc_navigation_faults')
reference = Path('experiments/20261126_rcc_navigation_offload/stage3_5g/evidence_tools')
direction, name = sys.argv[1:]
if direction not in ('up', 'down', 'cancel'):
    raise SystemExit('Expected up, down, or cancel')
stage_dir = root / 'rounds' / name
stage_dir.mkdir()
programs = root / 'evidence_tools'
roles = {'ue': ('ue_turtlebot', '/app/robot_logic/install/setup.bash'),
         'rcc': ('rcc', '/app/rviz_rcc/install/setup.bash')}
locations = {}
runner = '''
source /opt/ros/humble/setup.bash
source "$1"
shift
export RMW_IMPLEMENTATION=rmw_fastrtps_cpp ROS_LOCALHOST_ONLY=0 ROS_DISCOVERY_SERVER=192.168.70.159:11811 FASTRTPS_DEFAULT_PROFILES_FILE=/app/dds.xml
exec "$@"
'''


def docker(*args, **kwargs):
    options = dict(text=True, capture_output=True, check=True, timeout=8)
    options.update(kwargs)
    return subprocess.run(DOCKER + list(args), **options)


def ros(role, *args):
    container, overlay = roles[role]
    return DOCKER + ['exec', container, 'bash', '-c', runner, '_', overlay, *args]


def save(name, obj):
    (stage_dir / name).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + '\n')


def events(name):
    return [json.loads(line) for line in (stage_dir / f'{name}.jsonl').read_text().splitlines(keepends=True)
            if line.endswith('\n')]


def await_value(check, description, seconds):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        result = check()
        if result:
            return result
        time.sleep(0.09)
    raise RuntimeError('Timed out: ' + description)


def pilot_ports():
    path = reference / 'audit_5g_pcaps.py'
    spec = importlib.util.spec_from_file_location('stage3_audit', path)
    parser = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(parser)
    logs = stage_dir / 'pilot-graph.jsonl'
    rcc = locations['rcc']
    subprocess.run(ros('rcc', 'python3', f'{rcc}/graph.py', '--role', 'rcc', '--seconds', '4',
                       '--graph-only', '--output', f'{rcc}/graph.jsonl'), check=True, timeout=10)
    docker('cp', f'rcc:{rcc}/graph.jsonl', str(logs))
    writers = parser.graph_writers(logs)
    image = docker('image', 'inspect', 'ue_amr:latest', '--format', '{{.Id}}').stdout.strip()
    trace = stage_dir / 'ue-pilot.pcap'
    command = DOCKER + capture_args(image, tcpdump_mounts(), 'ue_turtlebot', f'robosim-stage4-pilot-{token}',
                                    'oaitun_ue1', [])
    command += ['-c', '18000', 'udp', 'and', 'host', '10.0.0.2', 'and', 'host', '192.168.70.151']
    with trace.open('wb') as output, (stage_dir / 'ue-pilot.log').open('wb') as log:
        subprocess.run(command, check=True, stdout=output, stderr=log, timeout=18)
    counts = defaultdict(Counter)
    with trace.open('rb') as stream:
        header = stream.read(24)
        endian = parser.MAGIC[header[:4]][0]
        linktype = struct.unpack(endian + 'I', header[20:24])[0] & 0xFFFF
        while record := stream.read(16):
            capture_length = struct.unpack(endian + 'IIII', record)[2]
            stats = Counter()
            udp = parser.udp_packet(parser.network_packet(stream.read(capture_length), linktype), stats)
            if udp is None:
                continue
            for guid, *_ in parser.rtps_samples(udp['payload'], writers, stats):
                writer = writers[guid]
                pair = (udp['src'], udp['dst'])
                expected = ('10.0.0.2', '192.168.70.151')
                if pair == (expected if writer['direction'] == 'up' else expected[::-1]):
                    counts[writer['label']][udp['src_port']] += 1
    labels = ('scan', 'odom', 'odom_tf', 'clock', 'remote_velocity')
    assert all(len(counts[label]) == 1 for label in labels), counts
    assert len({next(iter(counts[label])) for label in labels[:-1]}) == 1, counts
    save('pilot-ports.json', {label: dict(counts[label]) for label in labels})
    return next(iter(counts['scan' if direction == 'up' else 'remote_velocity']))


token = uuid.uuid4().hex[:8]
for role, (container, _overlay) in roles.items():
    assert docker('exec', container, 'printenv', 'NAV_LOCATION', 'NAV_LINK').stdout.splitlines() == ['rcc', '5g']
    path = docker('exec', container, 'mktemp', '-d', '/tmp/robosim-stage4-XXXXXX').stdout.strip()
    locations[role] = path
    docker('cp', str(programs / 'watch.py'), f'{container}:{path}/watch.py')
    if role == 'rcc':
        docker('cp', str(programs / 'goal.py'), f'{container}:{path}/goal.py')
        docker('cp', str(reference / 'observe_navigation.py'), f'{container}:{path}/graph.py')
    else:
        docker('cp', str(programs / 'cut.py'), f'{container}:{path}/cut.py')
before = docker('exec', 'ue_turtlebot', 'iptables', '-w', '2', '-S').stdout
assert 'robosim-stage4-' not in before
(stage_dir / 'iptables-before.txt').write_text(before)
port = pilot_ports() if direction != 'cancel' else None
goal_processes = []
watchers = []
trace = []


def mark(name, **fields):
    row = dict(event=name, mono_ns=time.monotonic_ns(), wall_ns=time.time_ns(), **fields)
    trace.append(row)
    save('timeline.json', trace)
    print(name, fields, flush=True)


def start_goal(label, target):
    location = locations['rcc']
    cancel = f'{location}/{label}.cancel'
    command = ros('rcc', 'python3', f'{location}/goal.py', *map(str, target), '--cancel', cancel)
    file = files.enter_context((stage_dir / f'{label}.jsonl').open('wb'))
    error = files.enter_context((stage_dir / f'{label}.stderr').open('wb'))
    process = subprocess.Popen(command, stdout=file, stderr=error)
    goal_processes.append((process, cancel))
    ack = await_value(lambda: next((item for item in events(label) if item['event'] == 'goal_ack'), None),
                      'goal acknowledgement', 12)
    if not ack['accepted']:
        raise RuntimeError('Unexpected rejected goal')
    mark('accepted', goal=label, uuid=ack['uuid'])
    return process, cancel, ack


def snapshot_odom():
    return [row for row in events('ue') if row.get('topic') == '/odom']


def trigger(ack, origin):
    latest = snapshot_odom()[-1]
    if latest['mono_ns'] < ack['mono_ns']:
        return None
    if math.dist(origin, latest['position']) > 0.35:
        raise RuntimeError('Vehicle exceeded the pre-injection corridor')
    speed, turn = (math.hypot(*latest[key]) for key in ('linear', 'angular'))
    if speed >= 0.18 or (direction == 'cancel' and turn >= 0.20):
        return latest
    return None


with ExitStack() as files:
    fault_tag = f'robosim-stage4-{direction}-{token}'
    try:
        for role, (container, _overlay) in roles.items():
            path = locations[role]
            stop = f'{path}/watch.stop'
            output = files.enter_context((stage_dir / f'{role}.jsonl').open('wb'))
            error = files.enter_context((stage_dir / f'{role}.stderr').open('wb'))
            process = subprocess.Popen(ros(role, 'python3', f'{path}/watch.py', '--role', role, '--output', '-',
                                           '--seconds', '112', '--stop-file', stop), stdout=output, stderr=error)
            watchers.append((container, process, stop))
        time.sleep(4)
        odom = snapshot_odom()
        assert len(odom) >= 20 and len(events('rcc')) > 20
        assert all(math.hypot(*odom[-1][key]) < 0.01 for key in ('linear', 'angular'))
        multiplier = (odom[-1]['stamp_ns'] - odom[0]['stamp_ns']) / (odom[-1]['mono_ns'] - odom[0]['mono_ns'])
        assert multiplier >= 0.35, multiplier
        mark('baseline_confirmed', realtime_factor=multiplier, odom_origin=odom[-1]['position'])
        target = (1.20, 0.80, math.pi / 2) if direction == 'cancel' else (1.20, 0.0, 0.0)
        old, cancel, ack = start_goal('old-goal', target)
        at = await_value(lambda: trigger(ack, odom[-1]['position']), 'actual motion', 10)
        mark('motion_confirmed', observation=at)
        if direction != 'cancel':
            command = ['exec', 'ue_turtlebot', 'python3', f'{locations["ue"]}/cut.py', direction, fault_tag, str(port)]
            with (stage_dir / 'interruption.jsonl').open('w') as data, (stage_dir / 'interruption.stderr').open('w') as errors:
                docker(*command, capture_output=False, stdout=data, stderr=errors, timeout=14)
            restored = next(item for item in events('interruption') if item['event'] == 'fault_off')
            assert not restored['present']
            counter = next(item for item in events('interruption') if item['event'] == 'fault_counter')
            assert int(counter['rule'].split()[0]) > 0, 'The scoped interruption rule did not match any packets'
            received = await_value(lambda: any(row.get('topic') == '/scan' and row['mono_ns'] > restored['mono_ns']
                                               for row in events('rcc')) and any(row.get('topic') == '/navigation/cmd_vel'
                                               and row['mono_ns'] > restored['mono_ns'] for row in events('ue')),
                                   'fresh messages after link restoration', 5)
            mark('both_streams_restored', verified=received, old_active=old.poll() is None)
            time.sleep(2.25)
            mark('old_target_observation_end', old_active=old.poll() is None)
        docker('exec', 'rcc', 'touch', cancel)
        assert old.wait(timeout=10) == 0
        ending = next(item for item in events('old-goal') if item['event'] == 'goal_result')
        mark('old_terminal', result=ending)
        assert ending['status'] == 5
        if direction != 'cancel':
            new, new_cancel, new_ack = start_goal('new-goal', target)
            assert new_ack['uuid'] != ack['uuid']
            assert new.wait(timeout=33) == 0
            ending = next(item for item in events('new-goal') if item['event'] == 'goal_result')
            mark('new_terminal', result=ending)
            assert ending['status'] == 4
        time.sleep(6 if direction == 'cancel' else 2.5)
    finally:
        if (stage_dir / 'interruption.jsonl').exists():
            definition = next((row for row in events('interruption') if row['event'] == 'rule_start'), None)
            if definition:
                predicate = ['exec', 'ue_turtlebot', 'iptables', '-w', '2']
                check = docker(*predicate, '-C', definition['chain'], *definition['spec'], check=False)
                if check.returncode == 0:
                    docker(*predicate, '-D', definition['chain'], *definition['spec'])
        for process, cancel in goal_processes:
            if process.poll() is None:
                docker('exec', 'rcc', 'touch', cancel, check=False)
                process.wait(timeout=12)
        for container, process, stop in watchers:
            docker('exec', container, 'touch', stop, check=False)
            process.wait(timeout=10)
        after = docker('exec', 'ue_turtlebot', 'iptables', '-w', '2', '-S').stdout
        (stage_dir / 'iptables-after.txt').write_text(after)
        assert before == after
        mark('iptables_restored')
