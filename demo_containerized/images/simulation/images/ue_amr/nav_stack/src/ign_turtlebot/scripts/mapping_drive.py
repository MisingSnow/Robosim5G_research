#!/usr/bin/env python3
"""Forward remote mapping commands with limits and a wall-time watchdog."""

import math
import time
import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy, DurabilityPolicy
from geometry_msgs.msg import Twist
from sensor_msgs.msg import LaserScan
from rclpy.qos import qos_profile_sensor_data


class MappingDrive(Node):
    def __init__(self):
        super().__init__('mapping_drive_watchdog')
        self.timeout = float(self.declare_parameter('command_timeout', 0.75).value)
        self.linear_limit = float(self.declare_parameter('max_linear_speed', 0.20).value)
        self.angular_limit = float(self.declare_parameter('max_angular_speed', 0.50).value)
        self.require_scan = self.declare_parameter('require_scan', True).value
        self.scan_timeout = float(self.declare_parameter('scan_timeout', 2.0).value)
        self.min_valid_rays = int(self.declare_parameter('min_valid_rays', 10).value)
        if not math.isfinite(self.scan_timeout) or self.scan_timeout <= 0 or self.min_valid_rays < 1:
            raise ValueError('Scan timeout and minimum valid ray count must be positive')
        if not all(math.isfinite(v) and v > 0 for v in (self.timeout, self.linear_limit, self.angular_limit)):
            raise ValueError('Drive limits and timeout must be finite and positive')
        self.last_command = None
        self.last_good_scan = None
        self.scan_stamp_ns = None
        self.command = Twist()
        qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE, durability=DurabilityPolicy.VOLATILE)
        self.publisher = self.create_publisher(Twist, '/cmd_vel', qos)
        self.subscription = self.create_subscription(Twist, '/mapping/cmd_vel', self.receive, qos)
        self.scan_subscription = self.create_subscription(LaserScan, '/scan', self.receive_scan, qos_profile_sensor_data)
        self.create_timer(0.05, self.forward)

    def receive_scan(self, msg):
        stamp_ns = msg.header.stamp.sec*1_000_000_000 + msg.header.stamp.nanosec
        valid = sum(math.isfinite(v) and msg.range_min <= v <= msg.range_max for v in msg.ranges)
        if valid >= self.min_valid_rays and stamp_ns != self.scan_stamp_ns:
            self.last_good_scan = time.monotonic()
        self.scan_stamp_ns = stamp_ns

    def receive(self, msg):
        if not all(math.isfinite(v) for v in (msg.linear.x, msg.angular.z)):
            self.last_command = None
            return
        self.command = Twist()
        self.command.linear.x = max(-self.linear_limit, min(self.linear_limit, msg.linear.x))
        self.command.angular.z = max(-self.angular_limit, min(self.angular_limit, msg.angular.z))
        self.last_command = time.monotonic()

    def forward(self):
        fresh = self.last_command is not None and time.monotonic() - self.last_command <= self.timeout
        scan_ready = (not self.require_scan or (self.last_good_scan is not None
                      and time.monotonic()-self.last_good_scan <= self.scan_timeout))
        if fresh and not scan_ready:
            self.get_logger().warning('Holding zero velocity: projected /scan has no fresh usable ranges.',
                                      throttle_duration_sec=5.0)
        self.publisher.publish(self.command if fresh and scan_ready else Twist())


def main():
    rclpy.init()
    node = MappingDrive()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        if rclpy.ok():
            node.publisher.publish(Twist())
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
