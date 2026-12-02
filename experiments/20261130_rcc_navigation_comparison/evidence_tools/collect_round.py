#!/usr/bin/env python3
"""Collect one sanctioned RoboSim5G navigation comparison round on the local host."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from threading import Event, Thread
import time
from uuid import uuid4


STAGE = Path(__file__).resolve().parents[1]
ROOT = STAGE.parents[1]
sys.path.insert(0, str(ROOT))
from tools.agv.run_e2_rounds import DOCKER, capture_args, tcpdump_mounts


CONTAINERS = ('ue_turtlebot', 'rcc', 'simulation', 'oai-gNB1', 'oai-upf', 'oai-smf', 'oai-amf')
MODES = {'A': ('ue', '5g'), 'B': ('rcc', 'direct'), 'C': ('rcc', '5g')}
OVERLAYS = {'ue_turtlebot': '/app/robot_logic/install/setup.bash', 'rcc': '/app/rviz_rcc/install/setup.bash'}
GRAPH = ROOT / 'experiments/20261126_rcc_navigation_offload/stage3_5g/evidence_tools/observe_navigation.py'
DDS = '''
set -e
source /opt/ros/humble/setup.bash
source "$1"
profile=$2
shift 2
export RMW_IMPLEMENTATION=rmw_fastrtps_cpp ROS_LOCALHOST_ONLY=0
export ROS_DISCOVERY_SERVER=192.168.70.159:11811 FASTRTPS_DEFAULT_PROFILES_FILE="$profile"
exec "$@"
'''


def docker(*args, check=True, timeout=12):
    return subprocess.run(DOCKER + list(args), text=True, capture_output=True, timeout=timeout, check=check)


def ros(container, *args, navigation_profile=False):
    profile = '/app/dds_navigation.xml' if navigation_profile else '/app/dds.xml'
    return DOCKER + ['exec', container, 'bash', '-c', DDS, 'stage5', OVERLAYS[container], profile, *map(str, args)]


def event_time():
    return dict(mono_ns=time.monotonic_ns(), wall_ns=time.time_ns())


def save(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n')


def wait_for(check, label, timeout, interval=0.15):
    ready = time.monotonic() + timeout
    while time.monotonic() < ready:
        result = check()
        if result:
            return result
        time.sleep(interval)
    raise RuntimeError(f'Timed out waiting for {label}')


def stream_event(path, name):
    with path.open() as source:
        for line in source:
            if f'"{name}"' in line and line.endswith('\n'):
                row = json.loads(line)
                if row['event'] == name:
                    return row
    return None


def prepare(options, directory):
    if not options.attached:
        previous = docker('inspect', '-f', '{{.State.StartedAt}}', 'rcc', check=False).stdout.strip()
        location, link = MODES[options.group]
        env = os.environ | dict(CORE_NETWORK='oai', ROBOT_MODEL='agv', GPU_RUNTIME='runc',
                                NAV_LOCATION=location, NAV_LINK=link, ROS_DOMAIN_ID='10',
                                IGN_PARTITION='domain1', MAP_FILE='', RESET_5G_SESSION='1')
        if options.restart_discovery:
            discovery = docker('inspect', '-f', '{{.State.Running}}', 'discovery-server', check=False)
            if discovery.stdout.strip() == 'true':
                docker('stop', '-t', '2', 'discovery-server')
        with (directory / 'launch.log').open('wb') as output:
            subprocess.run([str(ROOT / 'demo_containerized/mapping.sh'), 'navigation'], cwd=ROOT,
                           env=env, stdout=output, stderr=subprocess.STDOUT, timeout=130, check=True)
    else:
        previous = ''

    def ready():
        started = docker('inspect', '-f', '{{.State.StartedAt}}', 'rcc', check=False).stdout.strip()
        if started and started != previous:
            logs = docker('logs', '--since', started, 'rcc', check=False)
            text = logs.stdout + logs.stderr
            if 'ROBOT IS FULLY READY' in text:
                return text
            if 'Failed to bring up all requested nodes. Aborting bringup.' in text:
                (directory / 'rcc-ready.log').write_text(text)
                raise RuntimeError('Nav2 lifecycle bringup aborted before the experiment')
        return None

    def archive_startup(path):
        started = docker('inspect', '-f', '{{.State.StartedAt}}', 'rcc', check=False).stdout.strip()
        logs = docker('logs', '--since', started, 'rcc', check=False)
        path.write_text(logs.stdout + logs.stderr)
        return started

    # Start the measurement only after a fresh RCC client can join a settled
    # vehicle session if the initial Nav2 localization or lifecycle stalls.
    may_recover = options.group != 'A' and not options.attached
    try:
        ready_log = wait_for(ready, 'RCC navigation startup', 65 if may_recover else 140, interval=1.0)
    except RuntimeError:
        if not may_recover:
            archive_startup(directory / 'rcc-ready.log')
            raise
        previous = archive_startup(directory / 'rcc-before-rejoin.log')
        save(directory / 'rcc-startup-recovery.json',
             {'action': 'restart RCC only, before goals and capture', 'previous_started': previous, **event_time()})
        docker('restart', '-t', '5', 'rcc', timeout=20)
        try:
            ready_log = wait_for(ready, 'RCC navigation after rejoining', 85, interval=1.0)
        except RuntimeError:
            archive_startup(directory / 'rcc-ready.log')
            raise
    (directory / 'rcc-ready.log').write_text(ready_log)
    for role in OVERLAYS:
        actual = tuple(docker('exec', role, 'printenv', 'ROBOT_APP', 'NAV_LOCATION', 'NAV_LINK').stdout.splitlines())
        if actual != ('navigation', *MODES[options.group]):
            raise RuntimeError(f'{role} is running {actual}')
    return docker('inspect', *CONTAINERS).stdout


def collect_topology(group, directory, containers):
    for role in CONTAINERS:
        (directory / f'{role}-processes.txt').write_text(docker('top', role, '-eo', 'pid,args').stdout)
    topology = {}
    for role in ('ue_turtlebot', 'rcc', 'oai-gNB1'):
        rows = json.loads(docker('exec', role, 'ip', '-j', '-4', 'addr', 'show').stdout)
        topology[role] = {row['ifname']: [addr['local'] for addr in row['addr_info']] for row in rows}
    ue = topology['ue_turtlebot']
    rcc_ip, upf_ip, direct_ip, pdu_ip = '192.168.70.151', '192.168.70.134', '192.168.70.150', '10.0.0.2'
    primary_ip = direct_ip if group == 'B' else pdu_ip
    ue_link = next((dev for dev, addresses in ue.items() if primary_ip in addresses), None)
    if ue_link is None or pdu_ip not in ue.get('oaitun_ue1', []):
        raise RuntimeError('UE is missing the expected Docker or PDU address')
    rcc_link = next(dev for dev, values in topology['rcc'].items() if rcc_ip in values)
    ue_route = json.loads(docker('exec', 'ue_turtlebot', 'ip', '-j', 'route', 'get', rcc_ip, 'from', primary_ip).stdout)[0]
    rcc_route = json.loads(docker('exec', 'rcc', 'ip', '-j', 'route', 'get', primary_ip, 'from', rcc_ip).stdout)[0]
    gnb_route = json.loads(docker('exec', 'oai-gNB1', 'ip', '-j', 'route', 'get', upf_ip).stdout)[0]
    if ue_route['dev'] != ue_link or rcc_route['dev'] != rcc_link:
        raise RuntimeError('UE or RCC route differs from expected capture interface')
    if group in ('A', 'C') and rcc_route.get('gateway') != upf_ip:
        raise RuntimeError('RCC return route to PDU address does not use UPF')
    if group == 'B' and 'gateway' in rcc_route:
        raise RuntimeError('RCC return route in group B is not directly connected')

    topology.update(ue_route=ue_route, rcc_route=rcc_route, gnb_route=gnb_route,
                    containers={row['Name'].lstrip('/'): dict(image=row['Image'], id=row['Id'],
                                                            pid=row['State']['Pid'], started=row['State']['StartedAt'])
                                for row in containers})
    topology['discovery_started'] = docker('inspect', '-f', '{{.State.StartedAt}}', 'discovery-server').stdout.strip()
    save(directory / 'topology.json', topology)
    for role in OVERLAYS:
        (directory / f'{role}-dds.xml').write_text(docker('exec', role, 'cat', '/app/dds.xml').stdout)
    if group != 'A':
        (directory / 'rcc-dds-navigation.xml').write_text(docker('exec', 'rcc', 'cat', '/app/dds_navigation.xml').stdout)
    captures = {}
    for dev, addresses in ue.items():
        if dev == 'lo' or not addresses:
            continue
        bpf = f'ip and host {rcc_ip}'
        if dev == ue_link:
            bpf += f' and host {primary_ip}'
        captures[f'ue-{dev}'] = ('ue_turtlebot', dev, bpf)
    peer_addresses = f'host {direct_ip}' if group == 'B' else f'( host {pdu_ip} or host {upf_ip} )'
    captures['rcc'] = ('rcc', rcc_link, f'ip and host {rcc_ip} and {peer_addresses}')
    captures['n3'] = ('oai-gNB1', gnb_route['dev'], f'udp port 2152 and host {upf_ip}')
    return captures, f'ue-{ue_link}'


def stage_observers(directory, paths):
    def stage(role):
        destination = docker('exec', role, 'mktemp', '-d', '/tmp/robosim-stage5-XXXXXX').stdout.strip()
        for source in paths:
            docker('cp', str(source), f'{role}:{destination}/{source.name}')
        graph_log = f'{destination}/graph.jsonl'
        ros_role = 'rcc' if role == 'rcc' else 'ue'
        subprocess.run(ros(role, 'python3', f'{destination}/{GRAPH.name}', '--role', ros_role,
                           '--seconds', '4', '--graph-only', '--output', graph_log),
                       stdout=subprocess.DEVNULL, check=True, timeout=13)
        docker('cp', f'{role}:{graph_log}', str(directory / f'{role}-graph.jsonl'))
        return role, destination

    with ThreadPoolExecutor(max_workers=2) as pool:
        return dict(pool.map(stage, OVERLAYS))


def fingerprints(directory, navigation):
    owner = 'rviz_launch' if navigation == 'rcc' else 'ign_turtlebot'
    package = subprocess.run(ros(navigation, 'ros2', 'pkg', 'prefix', '--share', owner),
                             text=True, capture_output=True, check=True, timeout=10).stdout.strip()
    paths = ('maps/map.yaml', 'maps/map_rotated.png', 'params/agv.yaml')
    result = docker('exec', navigation, 'sh', '-c', 'cd "$1"; shift; sha256sum "$@"', 'stage5', package, *paths)
    (directory / 'runtime.sha256').write_text(result.stdout)
    expected = (STAGE / 'preflight/expected-runtime.sha256').read_text()
    if sorted(result.stdout.splitlines()) != sorted(expected.splitlines()):
        raise RuntimeError('Running map or navigation parameters differ from the frozen versions')


def cgroups(containers):
    paths = {}
    for row in containers:
        pid = row['State']['Pid']
        relative = next(line.split('::', 1)[1] for line in Path(f'/proc/{pid}/cgroup').read_text().splitlines()
                        if line.startswith('0::'))
        paths[row['Name'].lstrip('/')] = Path('/sys/fs/cgroup') / relative.lstrip('/') / 'cpu.stat'
    return paths


def sample_cpu(paths, file, stop):
    try:
        with file.open('w') as output:
            while not stop.is_set():
                before = event_time()
                usage = {name: int(path.read_text().splitlines()[0].split()[1]) for name, path in paths.items()}
                cpu = list(map(int, Path('/proc/stat').read_text().splitlines()[0].split()[1:9]))
                elapsed = time.monotonic_ns() - before['mono_ns']
                row = dict(mono_ns=before['mono_ns'] + elapsed // 2, wall_ns=before['wall_ns'] + elapsed // 2,
                           spread_ns=elapsed, usage_usec=usage, host_ticks=cpu)
                print(json.dumps(row, separators=(',', ':')), file=output, flush=True)
                stop.wait(0.1)
    except OSError as error:
        file.with_suffix('.error').write_text(str(error))


def collection(options, directory):
    containers = json.loads(prepare(options, directory))
    captures, primary = collect_topology(options.group, directory, containers)
    save(directory / 'collection.json', {'group': options.group, 'status': 'preflight', 'primary': primary})
    navigation = 'ue_turtlebot' if options.group == 'A' else 'rcc'
    fingerprints(directory, navigation)
    paths = stage_observers(directory, (GRAPH, STAGE / 'route.json', STAGE / 'evidence_tools/route.py'))
    capture_root = directory / 'captures'
    capture_root.mkdir()
    helper_image = next(row['Image'] for row in containers if row['Name'] == '/ue_turtlebot')
    mounts = tcpdump_mounts()
    watchers = []
    helpers = {}
    token = uuid4().hex[:8]
    stop_cpu = Event()
    cpu = Thread(target=sample_cpu, args=(cgroups(containers), directory / 'cpu.jsonl', stop_cpu), daemon=True)
    metadata = {'group': options.group, 'status': 'collecting', 'primary': primary,
                'discovery_reset_requested': options.restart_discovery,
                'rcc_probe_profile': 'dds.xml' if options.group == 'A' else 'dds_navigation.xml',
                'captures': {label: dict(container=container, interface=dev, bpf=bpf)
                             for label, (container, dev, bpf) in captures.items()}}
    save(directory / 'collection.json', metadata)
    goal = None
    with ExitStack() as files:
        def spawn(cmd, data, log):
            return subprocess.Popen(cmd, stdout=files.enter_context(data.open('wb')),
                                    stderr=files.enter_context(log.open('wb')))

        try:
            for label, (container, dev, bpf) in captures.items():
                name = f'robosim-stage5-{token}-{label}'
                command = DOCKER + capture_args(helper_image, mounts, container, name, dev, bpf.split())
                helper = spawn(command, capture_root / f'{label}.pcap', capture_root / f'{label}.log')
                helpers[label] = (name, helper)
            for label, (name, helper) in helpers.items():
                log = capture_root / f'{label}.log'
                if not wait_for(lambda: helper.poll() is not None or 'listening on' in log.read_text(),
                                name, 15) or helper.poll() is not None:
                    raise RuntimeError(f'Capture failed: {log.read_text()}')
            metadata['captures_ready'] = event_time()
            save(directory / 'collection.json', metadata)
            for role, container in (('navigation', navigation), ('vehicle', 'ue_turtlebot')):
                location = paths[container]
                stop = f'{location}/{role}.stop'
                path = directory / f'{role}.jsonl'
                watcher = spawn(ros(container, 'python3', f'{location}/route.py', 'observe', '--role', role,
                                    '--seconds', '200', '--stop-file', stop,
                                    navigation_profile=container == 'rcc' and options.group != 'A'),
                                path, directory / f'{role}.stderr')
                watchers.append((container, stop, watcher, path))
            readiness = [wait_for(lambda: stream_event(path, 'ready') or (watcher.poll() is not None and 'exit'),
                                  path.name, 20)
                         for _, _, watcher, path in watchers]
            if not all(isinstance(row, dict) for row in readiness):
                raise RuntimeError('An ROS observer exited before readiness')
            nav, vehicle = readiness
            start = vehicle['position']
            if abs(start[0]) > 0.025 or abs(start[1]) > 0.025:
                raise RuntimeError(f'Unexpected vehicle start in odom: {start}')
            pose = nav['map_pose']
            if any(abs(pose[axis]) > 0.10 for axis in ('x', 'y', 'yaw')):
                raise RuntimeError(f'Unexpected AMCL initial alignment: {pose}')
            metadata['readiness'] = readiness
            cpu.start()
            time.sleep(5)
            location = paths['rcc']
            goal = spawn(ros('rcc', 'python3', f'{location}/route.py', 'run', '--goals', f'{location}/route.json',
                             '--goal-timeout', '60', '--inter-goal', '2', navigation_profile=options.group != 'A'),
                         directory / 'route.jsonl', directory / 'route.stderr')
            metadata['goal_exit'] = goal.wait(timeout=156)
            time.sleep(3)
            metadata['status'] = 'captured'
        finally:
            stop_cpu.set()
            if cpu.is_alive():
                cpu.join(timeout=3)
            if goal is not None and goal.poll() is None:
                goal.wait(timeout=15)
            for container, stop, watcher, path in watchers:
                docker('exec', container, 'touch', stop, check=False)
                metadata.setdefault('observer_exit', {})[path.stem] = watcher.wait(timeout=10)
            metadata['captures_stopping'] = event_time()
            for name, helper in helpers.values():
                if helper.poll() is None:
                    docker('kill', '--signal=INT', name, check=False)
            for label, (_name, helper) in helpers.items():
                code = helper.wait(timeout=12)
                log = (capture_root / f'{label}.log').read_text()
                dropped = re.search(r'(\d+) packets dropped by kernel', log)
                metadata['captures'][label].update(exit=code, dropped=int(dropped[1]) if dropped else None)
            current = json.loads(docker('inspect', *CONTAINERS).stdout)
            started = {row['Id']: row['State']['StartedAt'] for row in containers}
            metadata['containers_unchanged'] = started == {row['Id']: row['State']['StartedAt'] for row in current}
            save(directory / 'collection.json', metadata)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('group', choices=MODES)
    parser.add_argument('run')
    parser.add_argument('--attached', action='store_true', help='Use the startup already begun for this round')
    parser.add_argument('--restart-discovery', action='store_true', help='Clean the local DDS discovery state on startup')
    options = parser.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9-]+', options.run):
        parser.error('Invalid run ID')
    directory = STAGE / 'rounds' / options.run
    directory.mkdir(parents=True, exist_ok=options.attached)
    if (directory / 'collection.json').exists():
        parser.error('Run already has archive data')
    collection(options, directory)


if __name__ == '__main__':
    main()
