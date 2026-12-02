#!/usr/bin/env python3
"""Apply one bounded UDP-direction interruption inside the experiment UE only."""
import json
import os
import re
import signal
import subprocess
import sys
import time

direction, comment, port = sys.argv[1:]
if (os.getenv('NAV_LOCATION'), os.getenv('NAV_LINK')) != ('rcc', '5g'):
    raise SystemExit('Expected the experiment UE in RCC 5G navigation mode')
if not port.isdecimal() or not 1024 <= int(port) <= 65535:
    raise SystemExit('Invalid experiment DDS source port')
if not re.fullmatch(r'robosim-stage4-(up|down)-[0-9a-f]{8}', comment):
    raise SystemExit('Unexpected experiment rule tag')
pair = ['-s', '10.0.0.2/32', '-d', '192.168.70.151/32']
chain, interface = 'OUTPUT', '-o'
if direction == 'down':
    chain, interface = 'INPUT', '-i'
    pair = ['-s', '192.168.70.151/32', '-d', '10.0.0.2/32']
elif direction != 'up':
    raise SystemExit('Unknown direction')
specification = [interface, 'oaitun_ue1', *pair, '-p', 'udp', '--sport', port,
                 '-m', 'comment', '--comment', comment, '-j', 'DROP']


def run(*args, check=True):
    return subprocess.run(['iptables', '-w', '2', *args], text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          check=check, timeout=4)


def emit(name, **fields):
    print(json.dumps(dict(event=name, mono_ns=time.monotonic_ns(), wall_ns=time.time_ns(), **fields)), flush=True)


def stop(*_):
    raise KeyboardInterrupt


signal.signal(signal.SIGTERM, stop)
signal.signal(signal.SIGINT, stop)
assert run('-C', chain, *specification, check=False).returncode == 1
emit('rule_start', chain=chain, spec=specification)
try:
    run('-I', chain, '1', *specification)
    emit('fault_on')
    time.sleep(6.0)
    rules = run('-L', chain, '-nvx').stdout.splitlines()
    emit('fault_counter', rule=next(line.strip() for line in rules if comment in line))
except KeyboardInterrupt:
    pass
finally:
    emit('restore_start')
    if run('-C', chain, *specification, check=False).returncode == 0:
        run('-D', chain, *specification)
    emit('fault_off', present=run('-C', chain, *specification, check=False).returncode == 0)
    assert run('-C', chain, *specification, check=False).returncode == 1
