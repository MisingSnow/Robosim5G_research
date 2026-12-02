#!/usr/bin/env python3
"""Observe the installed RCC gate with one missing input per synthetic ROS trial."""

from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

import rclpy
from action_msgs.msg import GoalStatus, GoalStatusArray
from geometry_msgs.msg import TransformStamped, Twist, TwistStamped
from nav_msgs.msg import Odometry
from rclpy.qos import DurabilityPolicy, QoSProfile, qos_profile_sensor_data
from rosgraph_msgs.msg import Clock
from sensor_msgs.msg import LaserScan
from tf2_ros import TransformBroadcaster


GATE = Path('/app/rviz_rcc/install/rviz_launch/lib/rviz_launch/navigation_drive')
ORIGIN_MONO_NS = time.monotonic_ns()
SECOND = 10**9
ACTIVE_SPEED = [0.21, 0.11]
REASON = {
    'scan': 'scan has no fresh data',
    'odom': 'odom has no fresh data',
    'clock': 'clock has no fresh data',
    'odom_tf': 'odom to base_footprint transform is too old',
}


def sim_ns(mono_ns):
    return 20 * SECOND + (mono_ns - ORIGIN_MONO_NS) // 2


def main():
    rclpy.init(args=[])
    node = rclpy.create_node('stage4_isolated_rcc_inputs')
    status = node.create_publisher(GoalStatusArray, '/navigate_to_pose/_action/status',
                                   QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
    raw = node.create_publisher(Twist, '/navigation/cmd_vel_raw', 1)
    clock_pub = node.create_publisher(Clock, '/clock', qos_profile_sensor_data)
    scan_pub = node.create_publisher(LaserScan, '/scan', qos_profile_sensor_data)
    odom_pub = node.create_publisher(Odometry, '/odom', qos_profile_sensor_data)
    broadcaster = TransformBroadcaster(node)
    outputs = []

    def observe(message):
        outputs.append({'mono_ns': time.monotonic_ns(),
                        'value': [message.twist.linear.x, message.twist.angular.z]})

    node.create_subscription(TwistStamped, '/navigation/cmd_vel', observe, 10)
    sent = Counter()
    last = {}

    def tick(stopped=None):
        now = time.monotonic_ns()
        clock = Clock()
        clock.clock.sec, clock.clock.nanosec = divmod(sim_ns(now), SECOND)
        if stopped != 'clock':
            clock_pub.publish(clock)
            last['clock'] = now
            sent['clock'] += 1
        if stopped != 'scan':
            scan = LaserScan()
            scan.header.stamp = clock.clock
            scan.header.frame_id = 'base_scan'
            scan.range_min, scan.range_max = 0.1, 8.0
            scan.ranges = [2.0] * 64
            scan_pub.publish(scan)
            last['scan'] = now
            sent['scan'] += 1
        if stopped != 'odom':
            odom = Odometry()
            odom.header.stamp = clock.clock
            odom.header.frame_id = 'odom'
            odom.child_frame_id = 'base_footprint'
            odom.pose.pose.orientation.w = 1.0
            odom_pub.publish(odom)
            last['odom'] = now
            sent['odom'] += 1
        frames = []
        for key, parent, child in (('map_tf', 'map', 'odom'),
                                   ('odom_tf', 'odom', 'base_footprint')):
            if stopped == key:
                continue
            frame = TransformStamped()
            frame.header.stamp = clock.clock
            frame.header.frame_id = parent
            frame.child_frame_id = child
            frame.transform.rotation.w = 1.0
            frames.append(frame)
            last[key] = now
            sent[key] += 1
        broadcaster.sendTransform(frames)
        twist = Twist()
        twist.linear.x, twist.angular.z = ACTIVE_SPEED
        raw.publish(twist)
        sent['raw_cmd'] += 1

    def spin(seconds, stopped=None):
        duration_ns = int(seconds * SECOND)
        start = time.monotonic_ns()
        until = start + duration_ns
        next_tick = start
        while time.monotonic_ns() < until:
            if time.monotonic_ns() >= next_tick:
                tick(stopped)
                next_tick = time.monotonic_ns() + 20_000_000
            rclpy.spin_once(node, timeout_sec=0.005)

    def set_status(identifier, state):
        entry = GoalStatus()
        entry.status = state
        entry.goal_info.goal_id.uuid = list(identifier.bytes)
        message = GoalStatusArray()
        message.status_list = [entry]
        status.publish(message)

    child = subprocess.Popen(
        [sys.executable, str(GATE), '--ros-args', '-r', '__node:=stage4_isolated_rcc_gate',
         '-p', 'role:=rcc', '-p', 'use_sim_time:=false'],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    try:
        deadline = time.monotonic() + 6.0
        while (not outputs or raw.get_subscription_count() != 1
               or status.get_subscription_count() != 1
               or any(pub.get_subscription_count() != 1 for pub in (clock_pub, scan_pub, odom_pub))):
            assert child.poll() is None and time.monotonic() < deadline, 'isolated gate discovery timed out'
            spin(0.06)
        spin(0.30)
        trials = []
        for source, expected_reason in REASON.items():
            spin(0.25)
            identifier = uuid.uuid4()
            set_status(identifier, GoalStatus.STATUS_EXECUTING)
            spin(0.35)
            assert len(outputs) >= 3 and all(row['value'] == ACTIVE_SPEED for row in outputs[-3:]), source
            baseline = sent.copy()
            effective_mono_ns = time.monotonic_ns()
            last_sent_mono_ns = last[source]
            spin(2.40 if source == 'odom_tf' else 1.45, stopped=source)
            window = [row for row in outputs if row['mono_ns'] >= effective_mono_ns]
            zero_index = next(index for index, row in enumerate(window) if row['value'] == [0.0, 0.0])
            moving, stopped = window[:zero_index], window[zero_index:]
            assert moving and all(row['value'] == ACTIVE_SPEED for row in moving), source
            assert len(stopped) >= 3 and all(row['value'] == [0.0, 0.0] for row in stopped), source
            counts = {name: count - baseline[name] for name, count in sent.items()}
            assert counts[source] == 0 and all(value > 0 for name, value in counts.items()
                                               if name != source), (source, counts)
            first_zero_ns = stopped[0]['mono_ns']
            wall_delay = (first_zero_ns - last_sent_mono_ns) / SECOND
            if source == 'odom_tf':
                assert 1.90 < wall_delay < 2.20, (source, wall_delay)
            else:
                assert 0.95 < wall_delay < 1.20, (source, wall_delay)
            set_status(identifier, GoalStatus.STATUS_CANCELED)
            spin(0.25)
            trials.append({
                'stopped_source': source,
                'goal_id': identifier.hex,
                'expected_guard_log_reason': expected_reason,
                'last_publication_mono_ns': last_sent_mono_ns,
                'fault_window_start_mono_ns': effective_mono_ns,
                'first_zero_mono_ns': first_zero_ns,
                'last_publication_to_first_zero_wall_s': wall_delay,
                'last_publication_to_first_zero_sim_s': (
                    sim_ns(first_zero_ns) - sim_ns(last_sent_mono_ns)) / SECOND,
                'continued_publications_in_fault_window': counts,
                'observed_nonzero_before_first_zero': moving,
                'observed_zero_output': stopped,
            })
    finally:
        child.terminate()
        stdout, stderr = child.communicate(timeout=10)
        node.destroy_node()
        rclpy.shutdown()
    assert child.returncode == 0, (child.returncode, stdout, stderr)
    for trial in trials:
        exact_record = f"Holding zero velocity for goal {trial['goal_id']}: {trial['expected_guard_log_reason']}."
        lines = [line for line in (stdout + stderr).splitlines() if exact_record in line]
        assert len(lines) == 1, (trial, stdout, stderr)
        trial['observed_guard_log'] = lines[0]
    print(json.dumps({
        'passed': True,
        'method': 'Installed RCC ROS gate in isolated Docker loopback. Synthetic ROS sources only, no UE, Gazebo or physical vehicle.',
        'docker_network': 'none',
        'ros_domain_id': os.environ['ROS_DOMAIN_ID'],
        'ros_localhost_only': os.environ['ROS_LOCALHOST_ONLY'],
        'image_id': os.environ.get('ROBOSIM_TEST_IMAGE_ID'),
        'installed_gate': str(GATE),
        'installed_gate_sha256': hashlib.sha256(GATE.read_bytes()).hexdigest(),
        'synthetic_rtf': 0.5,
        'clock_note': 'Scan, odom and clock receive timeout is a steady wall-time interval. TF expiry is measured against synthetic simulation time.',
        'trials': trials,
        'gate_exit': {'returncode': child.returncode, 'stdout': stdout, 'stderr': stderr},
    }, indent=2))


if __name__ == '__main__':
    main()
