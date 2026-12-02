#!/usr/bin/env python3
"""Exercise the installed UE gate from an isolated Docker ROS graph."""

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
from geometry_msgs.msg import Twist, TwistStamped
from rclpy.qos import DurabilityPolicy, QoSProfile


GATE = Path('/app/robot_logic/install/ign_turtlebot/lib/ign_turtlebot/navigation_drive')
SECOND = 1_000_000_000


def as_pair(message):
    return [message.linear.x, message.angular.z]


def main():
    rclpy.init(args=[])
    node = rclpy.create_node('stage4_isolated_stale_probe')
    status_pub = node.create_publisher(
        GoalStatusArray,
        '/navigate_to_pose/_action/status',
        QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL),
    )
    input_pub = node.create_publisher(TwistStamped, '/navigation/cmd_vel', 1)
    input_events = []
    output_events = []

    def observe_input(message):
        input_events.append({
            'seen_at_mono_ns': time.monotonic_ns(),
            'header_wall_ns': message.header.stamp.sec * SECOND + message.header.stamp.nanosec,
            'value': as_pair(message.twist),
        })

    def observe_output(message):
        output_events.append({'mono_ns': time.monotonic_ns(), 'value': as_pair(message)})

    node.create_subscription(TwistStamped, '/navigation/cmd_vel', observe_input, 10)
    node.create_subscription(Twist, '/cmd_vel', observe_output, 10)

    def spin_for(seconds):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            rclpy.spin_once(node, timeout_sec=min(0.02, max(0, until - time.monotonic())))

    identifier = uuid.uuid4()

    def publish_status(state):
        entry = GoalStatus()
        entry.status = state
        entry.goal_info.goal_id.uuid = list(identifier.bytes)
        message = GoalStatusArray()
        message.status_list = [entry]
        status_pub.publish(message)

    def send(value, stamp):
        message = TwistStamped()
        message.header.frame_id = 'base_footprint'
        message.header.stamp.sec, message.header.stamp.nanosec = divmod(stamp, SECOND)
        message.twist.linear.x, message.twist.angular.z = value
        sent_at = time.monotonic_ns()
        sent_wall = time.time_ns()
        input_pub.publish(message)
        return {'sent_at_mono_ns': sent_at, 'sent_at_wall_ns': sent_wall,
                'header_wall_ns': stamp, 'value': value,
                'age_at_send_s': (sent_wall - stamp) / SECOND}

    def record(phase, value, stamp, expected, duration, *, response_changes=False):
        sent = send(value, stamp)
        spin_for(duration)
        received = [event for event in input_events
                    if event['seen_at_mono_ns'] >= sent['sent_at_mono_ns']
                    and event['value'] == value
                    and event['header_wall_ns'] == stamp]
        assert received, (phase, 'input not observed')
        outputs = [event for event in output_events if event['mono_ns'] >= sent['sent_at_mono_ns']]
        if response_changes:
            matched = next((index for index, event in enumerate(outputs)
                            if event['value'] == expected), len(outputs))
            outputs = outputs[matched:]
        assert len(outputs) >= 2, (phase, 'too few output samples', outputs)
        assert all(event['value'] == expected for event in outputs), (phase, outputs)
        return {'phase': phase, 'test_input': sent, 'observed_input': received,
                'expected_output': expected, 'observed_output': outputs, 'passed': True}

    process = subprocess.Popen(
        [sys.executable, str(GATE), '--ros-args', '-r', '__node:=isolated_ue_navigation_gate',
         '-p', 'role:=ue', '-p', 'use_sim_time:=false'],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    try:
        discovery_deadline = time.monotonic() + 6.0
        while (input_pub.get_subscription_count() != 2 or status_pub.get_subscription_count() != 1
               or len(output_events) < 3):
            assert process.poll() is None, 'installed gate exited before discovery'
            assert time.monotonic() < discovery_deadline, 'isolated discovery timed out'
            spin_for(0.03)
        assert all(event['value'] == [0.0, 0.0] for event in output_events[-3:])
        active_status_wall_ns = time.time_ns()
        publish_status(GoalStatus.STATUS_EXECUTING)
        spin_for(0.12)

        original = [0.11, -0.04]
        initial = record('initial_fresh', original, time.time_ns(), original, 0.14,
                         response_changes=True)
        for _ in range(10):
            original_stamp = time.time_ns()
            send(original, original_stamp)
            spin_for(0.10)
        phases = [
            initial,
            record('expired', [0.23, 0.25], time.time_ns() - SECOND, original, 0.14),
            record('equal_stamp', [0.27, 0.22], original_stamp, original, 0.14),
            record('decreasing_stamp', [0.33, 0.37], original_stamp - 1_000_000, original, 0.14),
        ]
        for phase in ('equal_stamp', 'decreasing_stamp'):
            row = next(item for item in phases if item['phase'] == phase)
            assert 0 < row['test_input']['age_at_send_s'] < 0.65
        assert phases[1]['test_input']['age_at_send_s'] > 0.75
        assert phases[1]['test_input']['header_wall_ns'] > active_status_wall_ns

        next_command = [0.18, 0.08]
        phases.append(record('subsequent_fresh', next_command, time.time_ns(),
                             next_command, 0.14, response_changes=True))
        cancel_mono_ns = time.monotonic_ns()
        publish_status(GoalStatus.STATUS_CANCELED)
        spin_for(0.25)
        after_cancel = [event for event in output_events if event['mono_ns'] >= cancel_mono_ns]
        first_zero = next(index for index, event in enumerate(after_cancel)
                          if event['value'] == [0.0, 0.0])
        zeros = after_cancel[first_zero:]
        assert len(zeros) >= 3 and all(event['value'] == [0.0, 0.0] for event in zeros)
        result = {
            'passed': True,
            'method': 'Synthetic executing UUID and recorded UE Twist output. No Gazebo, only loopback ROS nodes.',
            'docker_network': 'none',
            'ros_domain_id': os.environ['ROS_DOMAIN_ID'],
            'ros_localhost_only': os.environ['ROS_LOCALHOST_ONLY'],
            'image_id': os.environ.get('ROBOSIM_TEST_IMAGE_ID'),
            'installed_gate': str(GATE),
            'installed_gate_sha256': hashlib.sha256(GATE.read_bytes()).hexdigest(),
            'goal_id': identifier.hex,
            'goal_status': GoalStatus.STATUS_EXECUTING,
            'active_status_wall_ns': active_status_wall_ns,
            'preceding_valid_stamp_for_rejections_ns': original_stamp,
            'input_topic_subscribers': input_pub.get_subscription_count(),
            'phases': phases,
            'closeout': {'synthetic_status': GoalStatus.STATUS_CANCELED,
                         'sent_at_mono_ns': cancel_mono_ns, 'observed_zero': zeros},
        }
    finally:
        process.terminate()
        stdout, stderr = process.communicate(timeout=10)
        node.destroy_node()
        rclpy.shutdown()
    assert process.returncode == 0, (process.returncode, stdout, stderr)
    result['gate_exit'] = {'returncode': process.returncode, 'stdout': stdout, 'stderr': stderr}
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
