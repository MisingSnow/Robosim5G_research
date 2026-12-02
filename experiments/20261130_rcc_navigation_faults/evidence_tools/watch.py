#!/usr/bin/env python3
"""Passively log AGV navigation and motion against the host monotonic clock."""

import argparse
from collections import Counter
from contextlib import nullcontext
import json
import math
import os
from pathlib import Path
import signal
import sys
import time

import rclpy
from action_msgs.msg import GoalStatusArray
from geometry_msgs.msg import Twist, TwistStamped
from nav_msgs.msg import Odometry
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, qos_profile_sensor_data
from rclpy.signals import SignalHandlerOptions
from rosgraph_msgs.msg import Clock
from sensor_msgs.msg import LaserScan


NANOSECONDS = 1_000_000_000
REMOTE_CMD = '/navigation/cmd_vel'
LOCAL_CMD = '/cmd_vel'
ACTION_STATUS = '/navigate_to_pose/_action/status'


def stamp_ns(stamp):
    return stamp.sec * NANOSECONDS + stamp.nanosec


def vector(value):
    return [value.x, value.y, value.z]


def yaw(q):
    return math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y ** 2 + q.z ** 2))


class Observer(Node):
    def __init__(self, args, output):
        super().__init__(f'stage4_watch_{args.role}_{os.getpid()}')
        self.role = args.role
        self.output = output
        self.state_interval_ns = int(NANOSECONDS / args.state_log_hz)
        self.streams = {}
        self.logged_counts = Counter()
        self.goals = {}

        self.create_subscription(TwistStamped, REMOTE_CMD, self.remote_cmd, qos_profile_sensor_data)
        self.create_subscription(Odometry, '/odom', self.odom, qos_profile_sensor_data)
        self.create_subscription(
            GoalStatusArray, ACTION_STATUS, self.action_status,
            QoSProfile(depth=10, durability=DurabilityPolicy.TRANSIENT_LOCAL),
        )
        if self.role == 'ue':
            self.create_subscription(Twist, LOCAL_CMD, self.local_cmd, qos_profile_sensor_data)
        else:
            self.create_subscription(LaserScan, '/scan', self.scan, qos_profile_sensor_data)
            self.create_subscription(Clock, '/clock', self.clock, qos_profile_sensor_data)

        self.emit('start', pid=os.getpid(), domain_id=os.getenv('ROS_DOMAIN_ID'),
                  dds_profile=os.getenv('FASTRTPS_DEFAULT_PROFILES_FILE'), state_log_hz=args.state_log_hz)

    def emit(self, event, now=None, **data):
        record = {'event': event, 'role': self.role,
                  'mono_ns': time.monotonic_ns() if now is None else now,
                  'wall_ns': time.time_ns(), **data}
        print(json.dumps(record, separators=(',', ':')), file=self.output, flush=True)

    def observe(self, topic, now, stamp=None):
        stream = self.streams.setdefault(topic, {
            'count': 0, 'first_mono_ns': now, 'last_mono_ns': now, 'max_gap_ns': 0,
            'first_stamp_ns': stamp, 'last_stamp_ns': stamp,
            'stamp_advances': 0, 'stamp_repeats': 0, 'stamp_regressions': 0,
            'last_logged_mono_ns': None,
        })
        stream['max_gap_ns'] = max(stream['max_gap_ns'], now - stream['last_mono_ns'])
        stream['last_mono_ns'] = now
        if stamp is not None and stream['count']:
            previous = stream['last_stamp_ns']
            if stamp > previous:
                stream['stamp_advances'] += 1
            elif stamp == previous:
                stream['stamp_repeats'] += 1
            else:
                stream['stamp_regressions'] += 1
        stream['last_stamp_ns'] = stamp
        stream['count'] += 1
        return stream

    def sample(self, topic, now, stamp=None, *, throttle=False):
        stream = self.observe(topic, now, stamp)
        previous = stream['last_logged_mono_ns']
        if throttle and previous is not None and now - previous < self.state_interval_ns:
            return False
        stream['last_logged_mono_ns'] = now
        self.logged_counts[topic] += 1
        return True

    def local_cmd(self, msg):
        now = time.monotonic_ns()
        self.sample(LOCAL_CMD, now)
        self.emit('twist', now, topic=LOCAL_CMD, linear=vector(msg.linear), angular=vector(msg.angular))

    def remote_cmd(self, msg):
        now = time.monotonic_ns()
        stamp = stamp_ns(msg.header.stamp)
        self.sample(REMOTE_CMD, now, stamp)
        self.emit('twist', now, topic=REMOTE_CMD, stamp_ns=stamp, frame=msg.header.frame_id,
                  linear=vector(msg.twist.linear), angular=vector(msg.twist.angular))

    def odom(self, msg):
        now = time.monotonic_ns()
        stamp = stamp_ns(msg.header.stamp)
        if not self.sample('/odom', now, stamp, throttle=self.role == 'rcc'):
            return
        self.emit('odom', now, topic='/odom', stamp_ns=stamp, frame=msg.header.frame_id,
                  child=msg.child_frame_id, position=vector(msg.pose.pose.position), yaw=yaw(msg.pose.pose.orientation),
                  linear=vector(msg.twist.twist.linear), angular=vector(msg.twist.twist.angular))

    def action_status(self, msg):
        now = time.monotonic_ns()
        self.observe(ACTION_STATUS, now)
        for status in msg.status_list:
            goal_id = bytes(status.goal_info.goal_id.uuid).hex()
            if self.goals.get(goal_id) == status.status:
                continue
            self.goals[goal_id] = status.status
            self.logged_counts[ACTION_STATUS] += 1
            self.emit('action_status', now, topic=ACTION_STATUS, uuid=goal_id,
                      status=status.status, stamp_ns=stamp_ns(status.goal_info.stamp))

    def scan(self, msg):
        now = time.monotonic_ns()
        stamp = stamp_ns(msg.header.stamp)
        if self.sample('/scan', now, stamp, throttle=True):
            valid = sum(math.isfinite(ray) and msg.range_min <= ray <= msg.range_max for ray in msg.ranges)
            self.emit('scan', now, topic='/scan', frame=msg.header.frame_id, stamp_ns=stamp, valid_rays=valid)

    def clock(self, msg):
        now = time.monotonic_ns()
        stamp = stamp_ns(msg.clock)
        if self.sample('/clock', now, stamp, throttle=True):
            self.emit('clock', now, topic='/clock', stamp_ns=stamp)

    def finish(self, reason):
        self.emit('end', reason=reason, counts={topic: stream['count'] for topic, stream in self.streams.items()},
                  logged_counts=self.logged_counts, streams=self.streams, action_statuses=self.goals)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--role', choices=('ue', 'rcc'), required=True)
    parser.add_argument('--output', required=True, help='new JSONL file or - for stdout')
    parser.add_argument('--seconds', type=float, default=90, help='maximum wall-clock observation duration')
    parser.add_argument('--stop-file', type=Path, help='stop gracefully when this file exists')
    parser.add_argument('--state-log-hz', type=float, default=10, help='maximum RCC log rate per state stream')
    args = parser.parse_args()
    if not all(math.isfinite(value) and value > 0 for value in (args.seconds, args.state_log_hz)):
        parser.error('duration and RCC state log rate must be finite and positive')

    stopping = False

    def mark_stop(_number, _frame):
        nonlocal stopping
        stopping = True

    output = nullcontext(sys.stdout) if args.output == '-' else Path(args.output).open('x', encoding='utf-8')
    with output as stream:
        rclpy.init(args=[], signal_handler_options=SignalHandlerOptions.NO)
        for number in (signal.SIGINT, signal.SIGTERM):
            signal.signal(number, mark_stop)
        node = Observer(args, stream)
        deadline = time.monotonic() + args.seconds
        reason = 'duration'
        try:
            while rclpy.ok() and time.monotonic() < deadline:
                if stopping:
                    reason = 'signal'
                    break
                if args.stop_file and args.stop_file.exists():
                    reason = 'stop_file'
                    break
                rclpy.spin_once(node, timeout_sec=0.1)
        except BaseException:
            reason = 'observer_error'
            raise
        finally:
            node.finish(reason)
            node.destroy_node()
            if rclpy.ok():
                rclpy.shutdown()


if __name__ == '__main__':
    main()
