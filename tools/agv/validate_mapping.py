#!/usr/bin/env python3
"""Validate live RCC mapping data; --drive performs a short bounded move."""

import argparse
import hashlib
import json
import math
from pathlib import Path
import time

import rclpy
from geometry_msgs.msg import Twist
from nav_msgs.msg import OccupancyGrid, Odometry
from rclpy.node import Node
from rclpy.parameter import Parameter
from rclpy.qos import QoSProfile, ReliabilityPolicy, DurabilityPolicy, qos_profile_sensor_data
from rclpy.time import Time
from rosgraph_msgs.msg import Clock
from sensor_msgs.msg import LaserScan
from tf2_ros import Buffer, TransformListener


class MappingProbe(Node):
    def __init__(self):
        super().__init__('mapping_function_probe', parameter_overrides=[Parameter('use_sim_time', value=True)])
        self.map = self.odom = self.scan = self.cmd = None
        self.clock_ns = None
        self.counts = {'map': 0, 'scan': 0, 'odom': 0, 'cmd': 0}
        self.zero_after_silence = None
        self.silence_start = None
        self.scan_valid_rays = []
        qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.subs = [self.create_subscription(OccupancyGrid, '/map', self.on_map, qos),
                     self.create_subscription(Odometry, '/odom', self.on_odom, qos_profile_sensor_data),
                     self.create_subscription(LaserScan, '/scan', self.on_scan, qos_profile_sensor_data),
                     self.create_subscription(Clock, '/clock', self.on_clock, qos_profile_sensor_data),
                     self.create_subscription(Twist, '/cmd_vel', self.on_cmd, qos_profile_sensor_data)]
        drive_qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE, durability=DurabilityPolicy.VOLATILE)
        self.publisher = self.create_publisher(Twist, '/mapping/cmd_vel', drive_qos)
        self.tf = Buffer()
        self.listener = TransformListener(self.tf, self)

    def on_map(self, m):
        self.map = m
        self.counts['map'] += 1

    def on_odom(self, m):
        self.odom = m
        self.counts['odom'] += 1

    def on_scan(self, m):
        self.scan = m
        self.counts['scan'] += 1
        self.scan_valid_rays.append(sum(math.isfinite(v) and m.range_min <= v <= m.range_max for v in m.ranges))

    def on_clock(self, m):
        self.clock_ns = m.clock.sec*1_000_000_000+m.clock.nanosec

    def on_cmd(self, m):
        self.cmd = m
        self.counts['cmd'] += 1
        if (self.silence_start is not None and self.zero_after_silence is None
                and abs(m.linear.x) < 1e-5 and abs(m.angular.z) < 1e-5):
            self.zero_after_silence = time.monotonic()-self.silence_start

    def wait(self, predicate, timeout, description):
        end = time.monotonic()+timeout
        while rclpy.ok() and time.monotonic() < end:
            rclpy.spin_once(self, timeout_sec=0.05)
            if predicate():
                return
        raise TimeoutError(description)

    def snapshot(self):
        m = self.map
        p = self.odom.pose.pose.position
        t = self.tf.lookup_transform('map', 'base_footprint', Time())
        return {'map': {'frame': m.header.frame_id, 'width': m.info.width, 'height': m.info.height,
                        'resolution': m.info.resolution, 'known_cells': sum(v >= 0 for v in m.data),
                        'occupied_cells': sum(v > 50 for v in m.data),
                        'sha256': hashlib.sha256(bytes(v+1 for v in m.data)).hexdigest()},
                'odom': {'x': p.x, 'y': p.y},
                'map_base': {'x': t.transform.translation.x, 'y': t.transform.translation.y},
                'clock_ns': self.clock_ns}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--drive', action='store_true', help='Drive forward at 0.10 m/s for 3 simulation seconds')
    parser.add_argument('--turn-radians', type=float, default=0.0,
                        help='Also test a left turn of up to 2*pi radians at 0.30 rad/s (mapping mode only)')
    args = parser.parse_args()
    if not math.isfinite(args.turn_radians) or not 0 <= args.turn_radians <= 2*math.pi:
        parser.error('Use 0 <= turn-radians <= 2*pi')
    rclpy.init(args=[])
    node = MappingProbe()
    result = {'status': 'failed', 'checks': [], 'drive_requested': args.drive,
              'turn_requested_rad': args.turn_radians}
    try:
        node.wait(lambda: node.map is not None and node.odom is not None and node.scan is not None
                  and bool(node.scan_valid_rays) and node.scan_valid_rays[-1] >= 30
                  and node.clock_ns is not None and node.tf.can_transform('map', 'base_footprint', Time()),
                  60, 'Map/scan with valid ranges/odom/clock/TF not ready at RCC')
        initial = node.snapshot()
        if initial['map']['known_cells'] < 100 or initial['map']['occupied_cells'] < 10:
            raise RuntimeError('Generated map has too little observed structure')
        result['initial'] = initial
        result['checks'].append('rcc_receives_generated_map_scan_odom_and_map_tf')
        if args.drive:
            node.wait(lambda: node.publisher.get_subscription_count() > 0, 15, 'No UE mapping command subscriber')
            start_sim, start_wall, last_publish = node.clock_ns, time.monotonic(), 0.0
            while (node.clock_ns-start_sim)/1e9 < 3.0 and time.monotonic()-start_wall < 30:
                now = time.monotonic()
                if now-last_publish >= 0.05:
                    msg = Twist(); msg.linear.x = 0.10
                    node.publisher.publish(msg)
                    last_publish = now
                rclpy.spin_once(node, timeout_sec=0.02)
            if node.cmd is None or node.cmd.linear.x < 0.05:
                raise RuntimeError('UE did not forward the RCC mapping command')
            result['drive_sim_seconds'] = (node.clock_ns-start_sim)/1e9
            result['drive_wall_seconds'] = time.monotonic()-start_wall
            result['checks'].append('rcc_command_forwarded_by_ue')
            node.silence_start = time.monotonic()
            node.wait(lambda: node.zero_after_silence is not None, 3, 'UE watchdog did not stop the silent command')
            result['watchdog_observed_zero_after_wall_s'] = node.zero_after_silence
            if node.zero_after_silence > 1.5:
                raise RuntimeError('Observed watchdog stop exceeds 1.5 wall seconds including transport')
            result['checks'].append('ue_watchdog_stops_after_rcc_silence')
            node.wait(lambda: abs(node.odom.twist.twist.linear.x) < 0.02, 5, 'AGV did not settle after watchdog stop')
            node.wait(lambda: node.snapshot()['map']['sha256'] != initial['map']['sha256'], 25, 'SLAM map did not change after motion')
            final = node.snapshot()
            result['motion_m'] = math.hypot(final['odom']['x']-initial['odom']['x'], final['odom']['y']-initial['odom']['y'])
            if result['motion_m'] < 0.20:
                raise RuntimeError('AGV displacement is insufficient for the mapping check')
            result['checks'].append('agv_moved_and_slam_map_changed')
        if args.turn_radians > 0:
            node.wait(lambda: node.publisher.get_subscription_count() > 0, 15, 'No UE mapping command subscriber')
            before_turn = node.snapshot()
            def yaw():
                q = node.odom.pose.pose.orientation
                return math.atan2(2*(q.w*q.z+q.x*q.y), 1-2*(q.y*q.y+q.z*q.z))
            previous_yaw, rotation = yaw(), 0.0
            start_wall, last_publish = time.monotonic(), 0.0
            scan_start = len(node.scan_valid_rays)
            try:
                while rotation < args.turn_radians and time.monotonic()-start_wall < 150:
                    now = time.monotonic()
                    if now-last_publish >= 0.05:
                        msg = Twist(); msg.angular.z = 0.30
                        node.publisher.publish(msg); last_publish = now
                    rclpy.spin_once(node, timeout_sec=0.02)
                    current_yaw = yaw()
                    rotation += math.atan2(math.sin(current_yaw-previous_yaw), math.cos(current_yaw-previous_yaw))
                    previous_yaw = current_yaw
            finally:
                node.publisher.publish(Twist())
            result['turn_measured_rad'] = rotation
            if rotation < args.turn_radians-0.05:
                raise RuntimeError('Rotation did not reach the requested angle')
            node.wait(lambda: abs(node.odom.twist.twist.angular.z) < 0.02, 5, 'AGV did not stop turning')
            node.wait(lambda: node.snapshot()['map']['sha256'] != before_turn['map']['sha256'], 25,
                      'SLAM map did not change during an in-place turn')
            samples = node.scan_valid_rays[scan_start:]
            result['turn_scan_frames'] = len(samples)
            result['turn_scan_valid_rays_min'] = min(samples) if samples else 0
            if not samples or min(samples) < 30:
                raise RuntimeError('Lidar lost valid obstacle returns during rotation')
            result['checks'].append('full_turn_keeps_valid_lidar_and_updates_slam_map')
        result['final'] = node.snapshot()
        result['topic_counts'] = node.counts
        result['scan_valid_rays_min'] = min(node.scan_valid_rays) if node.scan_valid_rays else 0
        result['scan_valid_rays_max'] = max(node.scan_valid_rays) if node.scan_valid_rays else 0
        result['status'] = 'passed'
    except Exception as exc:
        result['error'] = str(exc)
    finally:
        if (args.drive or args.turn_radians > 0) and rclpy.ok():
            node.publisher.publish(Twist())
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2)+'\n')
        print(json.dumps(result), flush=True)
        node.destroy_node()
        if rclpy.ok(): rclpy.shutdown()
    return 0 if result['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
