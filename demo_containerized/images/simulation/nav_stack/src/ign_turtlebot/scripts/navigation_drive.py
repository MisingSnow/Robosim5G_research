#!/usr/bin/env python3
"""Gate RCC navigation commands and stop the simulated AGV on the UE."""

import math
import signal
import time
from functools import partial

import rclpy
from action_msgs.msg import GoalStatus, GoalStatusArray
from geometry_msgs.msg import Twist, TwistStamped
from nav_msgs.msg import Odometry
from rclpy.clock import Clock, ClockType
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, qos_profile_sensor_data
from rclpy.signals import SignalHandlerOptions
from rclpy.time import Time
from rosgraph_msgs.msg import Clock as ClockMessage
from sensor_msgs.msg import LaserScan
from tf2_ros import Buffer, TransformException, TransformListener


NANOSECONDS = 1_000_000_000
ACTIVE_STATUSES = (
    GoalStatus.STATUS_ACCEPTED, GoalStatus.STATUS_EXECUTING, GoalStatus.STATUS_CANCELING,
)
NAVIGATION_ACTIONS = ('navigate_to_pose', 'navigate_through_poses')


def stamp_ns(stamp):
    return stamp.sec * NANOSECONDS + stamp.nanosec


class NavigationDrive(Node):
    def __init__(self):
        super().__init__('navigation_drive')
        self.role = self.declare_parameter('role', 'ue').value
        if self.role not in ('rcc', 'ue'):
            raise ValueError('role must be rcc or ue')
        self.command_timeout = self.positive_parameter('command_timeout', 0.75)
        self.linear_limit = self.positive_parameter('max_linear_speed', 0.35)
        self.angular_limit = self.positive_parameter('max_angular_speed', 0.60)
        self.goal_states = {}
        self.goal_id = None
        self.inhibited_goals = set()
        self.goal_started_wall_ns = None
        self.goal_started_at = None
        self.command = None
        self.command_received_at = None
        self.command_stamp_ns = None

        command_qos = QoSProfile(depth=1)
        status_qos = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        for action in NAVIGATION_ACTIONS:
            self.create_subscription(
                GoalStatusArray, f'/{action}/_action/status',
                partial(self.receive_status, action), status_qos,
            )
        if self.role == 'rcc':
            self.state_timeout = self.positive_parameter('state_timeout', 1.0)
            self.perception = {}
            self.tf_buffer = Buffer()
            self.tf_listener = TransformListener(self.tf_buffer, self)
            self.publisher = self.create_publisher(
                TwistStamped, '/navigation/cmd_vel', command_qos,
            )
            self.create_subscription(Twist, '/navigation/cmd_vel_raw', self.receive_raw, command_qos)
            self.create_subscription(LaserScan, '/scan', self.receive_scan, qos_profile_sensor_data)
            self.create_subscription(
                Odometry, '/odom',
                lambda msg: self.receive_sensor('odom', msg.header.stamp), qos_profile_sensor_data,
            )
            self.create_subscription(
                ClockMessage, '/clock', lambda msg: self.receive_sensor('clock', msg.clock),
                qos_profile_sensor_data,
            )
        else:
            self.publisher = self.create_publisher(Twist, '/cmd_vel', command_qos)
            self.create_subscription(
                TwistStamped, '/navigation/cmd_vel', self.receive_remote, command_qos,
            )
        self.create_timer(0.05, self.forward, clock=Clock(clock_type=ClockType.STEADY_TIME))

    def positive_parameter(self, name, default):
        value = float(self.declare_parameter(name, default).value)
        if not math.isfinite(value) or value <= 0:
            raise ValueError(f'{name} must be finite and positive')
        return value

    def receive_status(self, action, message):
        self.goal_states[action] = {
            bytes(status.goal_info.goal_id.uuid): status.status
            for status in message.status_list if status.status in ACTIVE_STATUSES
        }
        active = {
            (name, uuid): status
            for name, statuses in self.goal_states.items() for uuid, status in statuses.items()
        }
        self.inhibited_goals.intersection_update(active)
        executing = [goal for goal, status in active.items() if status == GoalStatus.STATUS_EXECUTING]
        goal = executing[0] if len(active) == 1 and executing else None
        if goal == self.goal_id:
            return
        # An overlap or a canceled goal cannot authorize a return to the previous command stream.
        if self.goal_id in active:
            self.inhibited_goals.add(self.goal_id)
        self.goal_id = goal
        self.goal_started_wall_ns = time.time_ns()
        self.goal_started_at = time.monotonic()
        self.command = None
        self.command_received_at = None
        self.command_stamp_ns = None
        self.publish(Twist())

    def goal_can_move(self):
        return self.goal_id is not None and self.goal_id not in self.inhibited_goals

    def inhibit(self, reason):
        if self.goal_can_move():
            self.inhibited_goals.add(self.goal_id)
            self.get_logger().warning(
                f'Holding zero velocity for goal {self.goal_id[1].hex()}: {reason}. '
                'Send a new goal to resume.'
            )
        self.command = None
        self.command_received_at = None
        self.publish(Twist())

    def receive_sensor(self, name, stamp):
        value = stamp_ns(stamp)
        previous, _ = self.perception.get(name, (0, 0))
        if value > previous:
            self.perception[name] = value, time.monotonic()
        elif name == 'clock' and value < previous:
            self.perception.clear()
            self.inhibit('simulation clock moved backwards')

    def receive_scan(self, scan):
        valid = sum(math.isfinite(ray) and scan.range_min <= ray <= scan.range_max for ray in scan.ranges)
        if valid >= 10:
            self.receive_sensor('scan', scan.header.stamp)

    def perception_problem(self, now):
        for name in ('scan', 'odom', 'clock'):
            if name not in self.perception or now - self.perception[name][1] > self.state_timeout:
                return f'{name} has no fresh data'
        current_sim_ns = self.perception['clock'][0]
        for name in ('scan', 'odom'):
            if current_sim_ns - self.perception[name][0] > self.state_timeout * NANOSECONDS:
                return f'{name} timestamp is too old'
        for parent, child in (('odom', 'base_footprint'), ('map', 'odom')):
            try:
                transform = self.tf_buffer.lookup_transform(parent, child, Time())
            except TransformException:
                return f'{parent} to {child} transform is unavailable'
            if current_sim_ns - stamp_ns(transform.header.stamp) > self.state_timeout * NANOSECONDS:
                return f'{parent} to {child} transform is too old'
        return None

    def bounded_command(self, command):
        if not all(math.isfinite(getattr(vector, axis))
                   for vector in (command.linear, command.angular) for axis in ('x', 'y', 'z')):
            return None
        bounded = Twist()
        bounded.linear.x = max(-self.linear_limit, min(self.linear_limit, command.linear.x))
        bounded.angular.z = max(-self.angular_limit, min(self.angular_limit, command.angular.z))
        return bounded

    def receive_raw(self, command):
        if self.goal_can_move():
            self.accept_command(command, time.monotonic())

    def receive_remote(self, message):
        if not self.goal_can_move():
            return
        now = time.monotonic()
        if self.remote_has_timed_out(now):
            self.inhibit('remote command stream timed out')
            return
        sent_at = stamp_ns(message.header.stamp)
        # The onboard and RCC containers share the host's system clock. Ignore commands
        # stamped before the current GOAL_EXECUTING was observed locally or out of order.
        if sent_at < self.goal_started_wall_ns:
            return
        if self.command_stamp_ns is not None and sent_at <= self.command_stamp_ns:
            return
        elapsed = time.time_ns() - sent_at
        if (message.header.frame_id != 'base_footprint'
                or not 0 <= elapsed <= self.command_timeout * NANOSECONDS):
            return
        self.command_stamp_ns = sent_at
        self.accept_command(message.twist, now)

    def accept_command(self, command, now):
        bounded = self.bounded_command(command)
        if bounded is None:
            self.inhibit('invalid velocity')
            return
        self.command = bounded
        self.command_received_at = now

    def remote_has_timed_out(self, now):
        last = self.command_received_at if self.command_received_at is not None else self.goal_started_at
        if now - last > self.command_timeout:
            return True
        if self.command_stamp_ns is None:
            return False
        age = time.time_ns() - self.command_stamp_ns
        return not 0 <= age <= self.command_timeout * NANOSECONDS

    def forward(self):
        now = time.monotonic()
        if not self.goal_can_move():
            self.publish(Twist())
            return
        if self.role == 'ue' and self.remote_has_timed_out(now):
            self.inhibit('remote command stream timed out')
            return
        if self.role == 'rcc':
            problem = self.perception_problem(now)
            if problem:
                self.inhibit(problem)
                return
        fresh = self.command_received_at is not None and now - self.command_received_at <= self.command_timeout
        self.publish(self.command if fresh else Twist())

    def publish(self, command):
        if self.role == 'ue':
            self.publisher.publish(command)
            return
        message = TwistStamped()
        message.header.stamp.sec, message.header.stamp.nanosec = divmod(time.time_ns(), NANOSECONDS)
        message.header.frame_id = 'base_footprint'
        message.twist = command
        self.publisher.publish(message)


def stop(_signal, _frame):
    raise KeyboardInterrupt


def main():
    # Publish the final zero before the ROS context is closed on a normal process stop.
    rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
    signal.signal(signal.SIGTERM, stop)
    node = NavigationDrive()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        if rclpy.ok():
            node.publish(Twist())
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
