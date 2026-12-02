#!/usr/bin/env python3
"""Run a fixed RCC action route and passively observe navigation and vehicle state."""
import argparse
from collections import deque
import json
import math
from pathlib import Path
import signal
import time
from uuid import uuid4

import rclpy
from action_msgs.msg import GoalStatus, GoalStatusArray
from action_msgs.srv import CancelGoal
from geometry_msgs.msg import Twist
from nav2_msgs.action import NavigateToPose
from nav_msgs.msg import Odometry
from rclpy.action import ActionClient
from rclpy.duration import Duration
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, qos_profile_sensor_data
from rclpy.signals import SignalHandlerOptions
from rclpy.time import Time
from rosgraph_msgs.msg import Clock
from sensor_msgs.msg import LaserScan
from tf2_ros import Buffer, TransformException, TransformListener
from unique_identifier_msgs.msg import UUID


NS = 10**9
ACTION = '/navigate_to_pose'
ACTIVE = (GoalStatus.STATUS_ACCEPTED, GoalStatus.STATUS_EXECUTING, GoalStatus.STATUS_CANCELING)


def emit(event, **fields):
    print(json.dumps(dict(event=event, mono_ns=time.monotonic_ns(), wall_ns=time.time_ns(),
                          **fields), separators=(',', ':')), flush=True)


def yaw(q):
    return math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))


def posture(position, orientation):
    return dict(x=position.x, y=position.y, yaw=yaw(orientation))


def vector(value):
    return [value.x, value.y, value.z]


def stamp(message):
    return message.sec * NS + message.nanosec


def spin_for(node, seconds, should_stop):
    deadline = time.monotonic() + seconds
    while rclpy.ok() and time.monotonic() < deadline and not should_stop():
        rclpy.spin_once(node, timeout_sec=0.05)


def run(node, args, stopping):
    if not args.goals.is_file():
        raise ValueError('A file with frozen route goals is required')
    targets = json.loads(args.goals.read_text())
    if not targets or not all(math.isfinite(float(target[key])) for target in targets
                              for key in ('x', 'y', 'yaw')):
        raise ValueError('The route needs finite x, y and yaw for each target')
    action = ActionClient(node, NavigateToPose, ACTION)
    if not action.wait_for_server(timeout_sec=10):
        raise RuntimeError('NavigateToPose server unavailable in RCC')
    # ActionClient already subscribes to status. Observe it before sending a goal.
    active = set()

    def status(message):
        active.clear()
        active.update(bytes(item.goal_info.goal_id.uuid).hex() for item in message.status_list
                      if item.status in ACTIVE)

    subscription = node.create_subscription(GoalStatusArray, ACTION + '/_action/status', status,
                                            QoSProfile(depth=10, durability=DurabilityPolicy.TRANSIENT_LOCAL))
    spin_for(node, 1.0, stopping)
    if active:
        raise RuntimeError('An active goal is already present')
    sent = succeeded = 0
    outcome = 'interrupted'
    try:
        for index, target in enumerate(targets, start=1):
            if stopping():
                break
            if active:
                raise RuntimeError(f'Another goal is active before route target {index}')
            ident = uuid4()
            goal_uuid = UUID(uuid=list(ident.bytes))
            goal = NavigateToPose.Goal()
            goal.pose.header.frame_id = 'map'
            # The zero stamp requests the latest transform without subscribing in RCC to /clock in A.
            goal.pose.pose.position.x = float(target['x'])
            goal.pose.pose.position.y = float(target['y'])
            angle = float(target['yaw'])
            goal.pose.pose.orientation.z, goal.pose.pose.orientation.w = math.sin(angle / 2), math.cos(angle / 2)

            def feedback(message):
                info = message.feedback
                emit('feedback', index=index, uuid=bytes(message.goal_id.uuid).hex(),
                     pose=posture(info.current_pose.pose.position, info.current_pose.pose.orientation),
                     pose_stamp_ns=stamp(info.current_pose.header.stamp),
                     navigation_time_ns=stamp(info.navigation_time), distance_remaining=info.distance_remaining,
                     recovery_count=info.number_of_recoveries)

            emit('goal_send', index=index, uuid=ident.hex, target=target)
            requested = time.monotonic()
            sent += 1
            reply = action.send_goal_async(goal, feedback_callback=feedback, goal_uuid=goal_uuid)
            spin_for(node, 15, reply.done)
            if not reply.done():
                emit('goal_ack_timeout', index=index, uuid=ident.hex)
                # The server might have accepted a goal whose reply was lost. Cancel its exact UUID.
                cancel_client = node.create_client(CancelGoal, ACTION + '/_action/cancel_goal')
                cancel = CancelGoal.Request()
                cancel.goal_info.goal_id = goal_uuid
                cancellation = cancel_client.call_async(cancel)
                spin_for(node, 8, cancellation.done)
                if cancellation.done():
                    emit('cancel_ack', index=index, uuid=ident.hex,
                         accepted=bool(cancellation.result().goals_canceling))
                raise RuntimeError('Goal acknowledgment unavailable after targeted cancellation request')
            handle = reply.result()
            emit('goal_ack', index=index, uuid=ident.hex, accepted=handle.accepted)
            if not handle.accepted:
                outcome = 'rejected'
                break
            finished = handle.get_result_async()
            try:
                spin_for(node, max(0.0, args.goal_timeout - (time.monotonic() - requested)),
                         lambda: stopping() or finished.done())
            finally:
                canceled = not finished.done()
                if canceled:
                    emit('cancel_request', index=index, uuid=ident.hex,
                         reason='interrupted' if stopping() else 'goal_timeout')
                    cancellation = handle.cancel_goal_async()
                    spin_for(node, 8, cancellation.done)
                    if cancellation.done():
                        emit('cancel_ack', index=index, uuid=ident.hex,
                             accepted=bool(cancellation.result().goals_canceling))
                    spin_for(node, 8, finished.done)
            if not finished.done():
                raise RuntimeError(f'Terminal action status unavailable for {ident.hex}')
            result = finished.result()
            emit('goal_result', index=index, uuid=ident.hex, status=result.status, timed_out=canceled and not stopping())
            active.discard(ident.hex)
            if result.status != GoalStatus.STATUS_SUCCEEDED:
                outcome = 'interrupted' if stopping() else ('timeout' if canceled else 'terminal_failure')
                break
            succeeded += 1
            if index < len(targets):
                spin_for(node, args.inter_goal, stopping)
        if succeeded == len(targets):
            outcome = 'succeeded'
    finally:
        emit('route_finished', goals_requested=len(targets), goals_sent=sent,
             goals_succeeded=succeeded, outcome=outcome)
        node.destroy_subscription(subscription)
        action.destroy()


class Observer:
    def __init__(self, node, role):
        self.node, self.role = node, role
        self.ready = False
        self.latest = {}
        self.logged = {}
        self.parked_since = None
        self.clock_ns = None
        self.clock_regressions = 0
        self.pending_scans = deque()
        self.actions = {}
        node.create_subscription(Odometry, '/odom', self.odom, qos_profile_sensor_data)
        if role == 'vehicle':
            node.create_subscription(Twist, '/cmd_vel', self.command, qos_profile_sensor_data)
        else:
            self.tf = Buffer(cache_time=Duration(seconds=10))
            self.listener = TransformListener(self.tf, node)
            node.create_subscription(Clock, '/clock', self.clock, qos_profile_sensor_data)
            node.create_subscription(LaserScan, '/scan', self.scan, qos_profile_sensor_data)
            node.create_subscription(GoalStatusArray, ACTION + '/_action/status', self.status,
                                     QoSProfile(depth=10, durability=DurabilityPolicy.TRANSIENT_LOCAL))

    def note(self, topic, interval_ns=0):
        now = time.monotonic_ns()
        self.latest[topic] = now
        previous = self.logged.get(topic)
        if previous is not None and now - previous < interval_ns:
            return False
        self.logged[topic] = now
        return True

    def odom(self, message):
        t = message.twist.twist
        p = message.pose.pose
        fields = dict(stamp_ns=stamp(message.header.stamp), frame=message.header.frame_id,
                      position=vector(p.position), yaw=yaw(p.orientation),
                      linear_speed=math.hypot(*vector(t.linear)), angular_speed=math.hypot(*vector(t.angular)))
        if self.note('odom', NS // 10):
            emit('odom', role=self.role, **fields)
        if self.role == 'vehicle' and not self.ready:
            now = self.latest['odom']
            if fields['linear_speed'] >= 0.01 or fields['angular_speed'] >= 0.01:
                self.parked_since = None
            elif self.parked_since is None:
                self.parked_since = now
            elif now - self.parked_since >= NS / 2:
                self.ready = True
                emit('ready', role=self.role, **fields)

    def command(self, message):
        emit('cmd_vel', role=self.role, linear=vector(message.linear), angular=vector(message.angular))

    def clock(self, message):
        value = stamp(message.clock)
        if self.clock_ns is not None and value < self.clock_ns:
            self.clock_regressions += 1
            emit('clock_regression', role=self.role, previous_ns=self.clock_ns, stamp_ns=value)
        self.clock_ns = value
        if self.note('clock', NS // 10):
            emit('clock', role=self.role, stamp_ns=value)

    def scan(self, message):
        source = message.header.stamp
        received = time.monotonic_ns()
        value = stamp(source)
        frame = message.header.frame_id
        rays = sum(math.isfinite(ray) and message.range_min <= ray <= message.range_max for ray in message.ranges)
        emit('scan', role=self.role, stamp_ns=value, clock_ns=self.clock_ns, valid_rays=rays, frame=frame,
             scan_received_mono_ns=received)
        if frame and value and rays >= 10:
            self.latest['scan'] = received
            self.pending_scans.append((Time.from_msg(source), frame, received, set()))

    def status(self, message):
        for item in message.status_list:
            ident = bytes(item.goal_info.goal_id.uuid).hex()
            if self.actions.get(ident) != item.status:
                self.actions[ident] = item.status
                emit('action_status', role=self.role, uuid=ident, status=item.status)

    def tick(self):
        if self.role == 'vehicle':
            return
        now = time.monotonic_ns()
        if self.note('scan_tf_poll', NS // 20):
            for _ in range(len(self.pending_scans)):
                target, frame, received, found = self.pending_scans.popleft()
                for parent in ('odom', 'map'):
                    if parent in found:
                        continue
                    try:
                        self.tf.lookup_transform(parent, frame, target)
                    except TransformException:
                        continue
                    found.add(parent)
                if len(found) < 2 and now - received < 750_000_000:
                    self.pending_scans.append((target, frame, received, found))
                    continue
                if len(found) == 2:
                    self.latest['scan_tf'] = now
                emit('scan_tf', role=self.role, parent='odom', child=frame, stamp_ns=target.nanoseconds,
                     scan_received_mono_ns=received, available='odom' in found, map_available='map' in found)
        if self.note('pose_poll', NS // 10):
            try:
                sample = self.tf.lookup_transform('map', 'base_footprint', Time())
            except TransformException:
                return
            p = posture(sample.transform.translation, sample.transform.rotation)
            emit('pose', role=self.role, frame='map', child='base_footprint',
                 stamp_ns=stamp(sample.header.stamp), map_pose=p)
            pose_stamp = stamp(sample.header.stamp)
            if (not self.ready and self.clock_ns is not None
                    and abs(self.clock_ns - pose_stamp) <= NS
                    and all(now - self.latest.get(key, 0) <= NS for key in ('clock', 'scan', 'odom', 'scan_tf'))):
                self.ready = True
                emit('ready', role=self.role, map_pose=p, clock_ns=self.clock_ns, pose_stamp_ns=pose_stamp)


def observe(node, args, stopping):
    observer = Observer(node, args.role)
    stop_file = args.stop_file
    deadline = time.monotonic() + args.seconds
    emit('started', role=args.role)
    while rclpy.ok() and time.monotonic() < deadline and not stopping():
        if stop_file and stop_file.exists():
            break
        rclpy.spin_once(node, timeout_sec=0.05)
        observer.tick()
    emit('finished', role=args.role, ready=observer.ready, clock_regressions=observer.clock_regressions,
         action_statuses=observer.actions, pending_scan_tf=len(observer.pending_scans))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='operation', required=True)
    command = commands.add_parser('run')
    command.add_argument('--goals', required=True, type=Path)
    command.add_argument('--goal-timeout', type=float, default=60)
    command.add_argument('--inter-goal', type=float, default=2)
    command = commands.add_parser('observe')
    command.add_argument('--role', choices=('navigation', 'vehicle'), required=True)
    command.add_argument('--seconds', type=float, default=255)
    command.add_argument('--stop-file', type=Path)
    args = parser.parse_args()
    rclpy.init(args=[], signal_handler_options=SignalHandlerOptions.NO)
    role = args.role if args.operation == 'observe' else 'client'
    node = Node(f'stage5_{role}')
    interrupted = False

    def interrupt(_signal, _frame):
        nonlocal interrupted
        interrupted = True

    signal.signal(signal.SIGINT, interrupt)
    signal.signal(signal.SIGTERM, interrupt)
    try:
        (run if args.operation == 'run' else observe)(node, args, lambda: interrupted)
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
