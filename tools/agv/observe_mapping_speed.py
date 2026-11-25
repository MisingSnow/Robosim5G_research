#!/usr/bin/env python3
"""Read-only wall/simulation speed and mapping health sample on the SLAM host."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import time

import rclpy
from geometry_msgs.msg import Twist
from nav_msgs.msg import OccupancyGrid, Odometry
from rclpy.qos import (QoSProfile, ReliabilityPolicy, DurabilityPolicy,
                      qos_profile_sensor_data)
from rosgraph_msgs.msg import Clock
from sensor_msgs.msg import LaserScan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seconds', type=float, default=20)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    rclpy.init(args=[])
    node = rclpy.create_node('mapping_speed_observer')
    counts, latest, last, gaps = Counter(), {}, {}, {}
    first_clock, last_clock = None, None
    clock_steps = []
    scans, velocities = [], []
    known, first_pose, last_pose = [], None, None

    def received(key):
        now = time.monotonic()
        if key in last:
            gaps[key] = max(gaps.get(key, 0.0), now-last[key])
        counts[key] += 1
        last[key] = now

    def clock(msg):
        nonlocal first_clock, last_clock
        received('clock')
        row = (time.monotonic(), msg.clock.sec+msg.clock.nanosec/1e9)
        if first_clock is None:
            first_clock = row
        elif row[1] > last_clock[1]:
            clock_steps.append(row[1]-last_clock[1])
        last_clock = row

    def command(msg, key):
        received(key)
        latest[key] = {'linear_x': msg.linear.x, 'angular_z': msg.angular.z}

    def odom(msg):
        nonlocal first_pose, last_pose
        received('odom')
        latest['odom'] = {'linear_x': msg.twist.twist.linear.x,
                          'angular_z': msg.twist.twist.angular.z}
        velocities.append(latest['odom'])
        p = msg.pose.pose.position
        last_pose = {'x': p.x, 'y': p.y}
        if first_pose is None:
            first_pose = last_pose

    def scan(msg):
        received('scan')
        scans.append(sum(math.isfinite(v) and msg.range_min <= v <= msg.range_max
                         for v in msg.ranges))

    def on_map(msg):
        received('map')
        known.append(sum(v >= 0 for v in msg.data))

    clock_qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.BEST_EFFORT)
    map_qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                         durability=DurabilityPolicy.TRANSIENT_LOCAL)
    subs = [node.create_subscription(Clock, '/clock', clock, clock_qos),
            node.create_subscription(Odometry, '/odom', odom, qos_profile_sensor_data),
            node.create_subscription(LaserScan, '/scan', scan, qos_profile_sensor_data),
            node.create_subscription(OccupancyGrid, '/map', on_map, map_qos),
            node.create_subscription(Twist, '/mapping/cmd_vel',
                                     lambda msg: command(msg, 'requested'), qos_profile_sensor_data),
            node.create_subscription(Twist, '/cmd_vel',
                                     lambda msg: command(msg, 'forwarded'), qos_profile_sensor_data)]
    start = time.monotonic()
    while time.monotonic()-start < args.seconds:
        rclpy.spin_once(node, timeout_sec=0.05)
    end = time.monotonic()
    elapsed = last_clock[0]-first_clock[0] if first_clock and last_clock else 0.0
    simulated = last_clock[1]-first_clock[1] if first_clock and last_clock else 0.0
    result = {
        'wall_seconds': end-start,
        'clock_sample_wall_seconds': elapsed,
        'sim_seconds': simulated,
        'real_time_factor': simulated/elapsed if elapsed > 0 else None,
        'clock_min_step_sim_seconds': round(min(clock_steps), 9) if clock_steps else None,
        'counts': dict(counts), 'latest': latest,
        'final_data_age_wall_s': {key: end-t for key, t in last.items()},
        'max_interarrival_gap_wall_s': gaps,
        'scan_valid_bins_min': min(scans) if scans else None,
        'scan_valid_bins_max': max(scans) if scans else None,
        'map_known_cells_first': known[0] if known else None,
        'map_known_cells_last': known[-1] if known else None,
        'odom_linear_abs_max': max((abs(v['linear_x']) for v in velocities), default=None),
        'odom_angular_abs_max': max((abs(v['angular_z']) for v in velocities), default=None),
        'first_pose': first_pose, 'last_pose': last_pose,
    }
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps(result, indent=2), flush=True)
    node.destroy_node()
    rclpy.shutdown()
    return 0 if elapsed > 0 and scans and min(scans) >= 10 and known else 1


if __name__ == '__main__':
    raise SystemExit(main())
