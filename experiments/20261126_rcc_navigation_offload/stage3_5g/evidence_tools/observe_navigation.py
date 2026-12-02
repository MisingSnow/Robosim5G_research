#!/usr/bin/env python3
"""Read-only UE/RCC topic observation for the RCC navigation acceptance run."""

import argparse
from collections import Counter, deque
import json
import math
import os
from pathlib import Path
import time

import rclpy
from action_msgs.msg import GoalStatusArray
from geometry_msgs.msg import Twist, TwistStamped
from nav_msgs.msg import Odometry
from rclpy.duration import Duration
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, qos_profile_sensor_data
from rclpy.time import Time
from rosgraph_msgs.msg import Clock
from sensor_msgs.msg import LaserScan
from tf2_ros import Buffer, TransformException, TransformListener


GRAPH_TOPICS = (
    '/scan', '/odom', '/tf', '/tf_static', '/clock', '/map',
    '/navigation/cmd_vel_raw', '/navigation/cmd_vel', '/cmd_vel',
    '/navigate_to_pose/_action/status', '/global_costmap/costmap', '/local_costmap/costmap',
)


def stamp_ns(stamp):
    return stamp.sec * 1_000_000_000 + stamp.nanosec


def vector(value):
    return [value.x, value.y, value.z]


def yaw(q):
    return math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y ** 2 + q.z ** 2))


def endpoint(info):
    return {
        'node': info.node_name, 'namespace': info.node_namespace,
        'type': info.topic_type, 'guid': bytes(info.endpoint_gid[:16]).hex(),
    }


class Observer(Node):
    def __init__(self, args, output):
        super().__init__(f'stage3_observe_{args.role}')
        self.args = args
        self.output = output
        self.counts = Counter()
        self.clock_first_ns = self.clock_last_ns = None
        self.clock_advances = self.clock_regressions = 0
        self.scan_tf = Counter()
        self.pending_scans = deque()
        self.goals = {}
        self.emit('start', role=args.role, domain_id=os.getenv('ROS_DOMAIN_ID'),
                  dds_profile=os.getenv('FASTRTPS_DEFAULT_PROFILES_FILE'))
        self.output.flush()

        if args.graph_only:
            return
        self.create_subscription(TwistStamped, '/navigation/cmd_vel', self.remote_cmd, qos_profile_sensor_data)
        self.create_subscription(Odometry, '/odom', self.odom, qos_profile_sensor_data)
        self.create_subscription(
            GoalStatusArray, '/navigate_to_pose/_action/status', self.action_status,
            QoSProfile(depth=10, durability=DurabilityPolicy.TRANSIENT_LOCAL),
        )
        if args.role == 'ue':
            self.create_subscription(Twist, '/cmd_vel', self.local_cmd, qos_profile_sensor_data)
        else:
            self.buffer = Buffer(cache_time=Duration(seconds=10))
            self.listener = TransformListener(self.buffer, self)
            self.create_subscription(LaserScan, '/scan', self.scan, qos_profile_sensor_data)
            self.create_subscription(Clock, '/clock', self.clock, qos_profile_sensor_data)
            self.create_timer(0.05, self.check_scan_transforms)

    def emit(self, event, **data):
        print(json.dumps({'event': event, 'wall_ns': time.time_ns(), 'mono_ns': time.monotonic_ns(), **data},
                         separators=(',', ':')), file=self.output)

    def local_cmd(self, msg):
        self.counts['/cmd_vel'] += 1
        self.emit('twist', topic='/cmd_vel', linear=vector(msg.linear), angular=vector(msg.angular))

    def remote_cmd(self, msg):
        self.counts['/navigation/cmd_vel'] += 1
        self.emit('twist', topic='/navigation/cmd_vel', stamp_ns=stamp_ns(msg.header.stamp),
                  frame=msg.header.frame_id, linear=vector(msg.twist.linear), angular=vector(msg.twist.angular))

    def odom(self, msg):
        self.counts['/odom'] += 1
        self.emit('odom', topic='/odom', stamp_ns=stamp_ns(msg.header.stamp), frame=msg.header.frame_id,
                  child=msg.child_frame_id, position=vector(msg.pose.pose.position), yaw=yaw(msg.pose.pose.orientation),
                  linear=vector(msg.twist.twist.linear), angular=vector(msg.twist.twist.angular))

    def action_status(self, msg):
        self.counts['/navigate_to_pose/_action/status'] += 1
        for status in msg.status_list:
            goal_id = bytes(status.goal_info.goal_id.uuid).hex()
            if self.goals.get(goal_id) == status.status:
                continue
            self.goals[goal_id] = status.status
            self.emit('action_status', topic='/navigate_to_pose/_action/status', uuid=goal_id,
                      status=status.status, stamp_ns=stamp_ns(status.goal_info.stamp))

    def clock(self, msg):
        self.counts['/clock'] += 1
        value = stamp_ns(msg.clock)
        if self.clock_first_ns is None:
            self.clock_first_ns = value
        elif value > self.clock_last_ns:
            self.clock_advances += 1
        elif value < self.clock_last_ns:
            self.clock_regressions += 1
        self.clock_last_ns = value

    def scan(self, msg):
        self.counts['/scan'] += 1
        stamp = Time.from_msg(msg.header.stamp)
        frame = msg.header.frame_id
        valid = sum(math.isfinite(ray) and msg.range_min <= ray <= msg.range_max for ray in msg.ranges)
        self.emit('scan', topic='/scan', frame=frame, stamp_ns=stamp.nanoseconds, valid_rays=valid)
        if not frame or not stamp.nanoseconds:
            self.scan_tf['invalid_header'] += 1
            return
        self.pending_scans.append((stamp, frame, time.monotonic()))

    def check_scan_transforms(self, finishing=False):
        if self.args.role != 'rcc' or self.args.graph_only:
            return
        now = time.monotonic()
        for _ in range(len(self.pending_scans)):
            stamp, frame, received = self.pending_scans.popleft()
            try:
                self.buffer.lookup_transform('odom', frame, stamp)
            except TransformException as error:
                if now - received < self.args.tf_wait:
                    if finishing:
                        self.scan_tf['pending_at_stop'] += 1
                    else:
                        self.pending_scans.append((stamp, frame, received))
                    continue
                self.scan_tf['unavailable'] += 1
                self.emit('scan_tf', stamp_ns=stamp.nanoseconds, parent='odom', child=frame,
                          result='unavailable', reason=str(error))
                continue
            self.scan_tf['available'] += 1
            self.emit('scan_tf', stamp_ns=stamp.nanoseconds, parent='odom', child=frame, result='available',
                      observed_wall_delay_ms=round((now - received) * 1000, 3))

    def finish(self):
        self.check_scan_transforms(finishing=True)
        publishers = {topic: [endpoint(info) for info in self.get_publishers_info_by_topic(topic)]
                      for topic in GRAPH_TOPICS}
        subscribers = {topic: [endpoint(info) for info in self.get_subscriptions_info_by_topic(topic)]
                       for topic in GRAPH_TOPICS}
        self.emit('end', role=self.args.role, counts=self.counts, publishers=publishers, subscribers=subscribers,
                  clock={'first_stamp_ns': self.clock_first_ns, 'last_stamp_ns': self.clock_last_ns,
                         'advances': self.clock_advances, 'regressions': self.clock_regressions},
                  scan_time_odom_tf=self.scan_tf, action_statuses=self.goals)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--role', choices=('ue', 'rcc'), required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--seconds', type=float, default=90, help='maximum wall-clock observation duration')
    parser.add_argument('--stop-file', type=Path, help='stop gracefully when this file exists')
    parser.add_argument('--tf-wait', type=float, default=0.75, help='scan-time lookup retry budget in wall seconds')
    parser.add_argument('--graph-only', action='store_true')
    args = parser.parse_args()
    if not all(math.isfinite(x) and x > 0 for x in (args.seconds, args.tf_wait)):
        parser.error('observation and TF wait durations must be finite and positive')

    rclpy.init(args=[])
    with args.output.open('x', encoding='utf-8', buffering=1) as output:
        node = Observer(args, output)
        deadline = time.monotonic() + args.seconds
        try:
            while rclpy.ok() and time.monotonic() < deadline:
                if args.stop_file and args.stop_file.exists():
                    break
                rclpy.spin_once(node, timeout_sec=0.1)
        except KeyboardInterrupt:
            pass
        finally:
            node.finish()
            node.destroy_node()
            if rclpy.ok():
                rclpy.shutdown()


if __name__ == '__main__':
    main()
