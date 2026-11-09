#!/usr/bin/env python3
"""Isolated semantic checks for 3D projection and sensor-loss stopping.

Run inside the sourced UE image with --network none and a fresh ROS domain.
Publishes synthetic clouds/scans only; never connects to the live AGV.
"""

import argparse
import json
import math
from pathlib import Path
import subprocess
import time

from ament_index_python.packages import get_package_prefix, get_package_share_directory
import rclpy
from geometry_msgs.msg import Twist
from sensor_msgs.msg import LaserScan
from sensor_msgs.msg import PointCloud2
from sensor_msgs_py.point_cloud2 import create_cloud_xyz32
from std_msgs.msg import Header
from rclpy.qos import qos_profile_sensor_data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report-dir', type=Path, required=True)
    args = parser.parse_args()
    args.report_dir.mkdir(parents=True, exist_ok=True)
    rclpy.init(args=[])
    node = rclpy.create_node('isolated_lidar16_test')
    processes, streams, subscriptions = [], [], []
    result = {'status': 'failed', 'checks': []}

    def launch(name, command):
        stream = (args.report_dir/f'{name}.log').open('w')
        streams.append(stream)
        process = subprocess.Popen(command, stdout=stream, stderr=subprocess.STDOUT)
        processes.append(process)
        return process

    def wait(predicate, timeout, reason):
        deadline = time.monotonic()+timeout
        while time.monotonic() < deadline:
            rclpy.spin_once(node, timeout_sec=0.02)
            if predicate():
                return
        raise TimeoutError(reason)

    def run_for(seconds, action):
        deadline, last = time.monotonic()+seconds, 0.0
        while time.monotonic() < deadline:
            now = time.monotonic()
            if now-last >= 0.05:
                action(); last = now
            rclpy.spin_once(node, timeout_sec=0.01)

    try:
        converter = Path(get_package_prefix('pointcloud_to_laserscan'))/'lib/pointcloud_to_laserscan/pointcloud_to_laserscan_node'
        params = Path(get_package_share_directory('ign_turtlebot'))/'params/pointcloud_to_scan.yaml'
        launch('converter', [str(converter), '--ros-args', '--params-file', str(params),
                             '-p', 'use_sim_time:=false',
                             '-r', 'cloud_in:=/projection_test/cloud', '-r', 'scan:=/projection_test/scan'])
        scans = []
        subscriptions.append(node.create_subscription(LaserScan, '/projection_test/scan', scans.append, qos_profile_sensor_data))
        cloud_pub = node.create_publisher(PointCloud2, '/projection_test/cloud', qos_profile_sensor_data)
        wait(lambda: cloud_pub.get_subscription_count() > 0, 15, 'Converter did not subscribe to its cloud input')
        row = [(3., 0., 0.), (1.5, 0., 0.1), (0.3, 0., 0.),
               (0., 2., 0.2), (0., 0.8, -0.3), (0., 1., 0.6),
               (-2., 0., 0.), (9., 1., 0.), (math.nan, 1., 0.), (math.inf, 1., 0.)]
        # Only the final row contains usable data: verifies all 16 rows are read.
        points = [(math.nan, math.nan, math.nan)]*(15*len(row))+row
        header = Header(); header.frame_id = 'base_scan'; header.stamp = node.get_clock().now().to_msg()
        cloud = create_cloud_xyz32(header, points)
        cloud.height, cloud.width = 16, len(row)
        cloud.row_step = cloud.width*cloud.point_step
        run_for(1.0, lambda: cloud_pub.publish(cloud))
        wait(lambda: bool(scans), 10, 'No projected scan received')
        scan = scans[-1]
        finite = sorted(v for v in scan.ranges if math.isfinite(v))
        assert len(scan.ranges) == 720 and len(finite) == 3, finite
        assert all(abs(a-b) < 1e-4 for a, b in zip(finite, [1.5, 2., 2.])), finite
        assert abs(scan.ranges[-1]-2.) < 1e-4, 'Positive-pi endpoint was lost or indexed out of bounds'
        assert scan.header.stamp == cloud.header.stamp and scan.header.frame_id == 'base_scan'
        assert abs(scan.range_min-0.6) < 1e-5 and scan.range_max == 8.0
        result['checks'] += ['all_16_cloud_rows_read', 'nearest_return_per_bin',
                             'ground_and_high_points_excluded', 'range_and_nonfinite_filter',
                             'positive_pi_boundary_safe', 'scan_timestamp_preserved']
        result['projection'] = {'output_bins': len(scan.ranges), 'finite_ranges': finite}

        drive = Path(get_package_prefix('ign_turtlebot'))/'lib/ign_turtlebot/mapping_drive'
        launch('drive_guard', [str(drive), '--ros-args', '-p', 'use_sim_time:=false',
                               '-p', 'scan_timeout:=0.5', '-p', 'require_scan:=true'])
        commands = []
        subscriptions.append(node.create_subscription(Twist, '/cmd_vel', commands.append, qos_profile_sensor_data))
        command_pub = node.create_publisher(Twist, '/mapping/cmd_vel', 1)
        scan_pub = node.create_publisher(LaserScan, '/scan', qos_profile_sensor_data)
        wait(lambda: command_pub.get_subscription_count() > 0 and scan_pub.get_subscription_count() > 0,
             15, 'Drive guard subscriptions not ready')
        command = Twist(); command.linear.x = 0.1

        def publish(healthy=True, send_scan=True):
            command_pub.publish(command)
            if send_scan:
                m = LaserScan(); m.header.frame_id = 'base_scan'
                m.header.stamp = node.get_clock().now().to_msg()
                m.range_min, m.range_max = 0.6, 8.0
                m.ranges = [2.0 if healthy else math.nan]*720
                scan_pub.publish(m)

        run_for(1.2, publish)
        assert commands and commands[-1].linear.x > 0.05, 'Fresh scan did not permit the command'
        run_for(1.2, lambda: publish(send_scan=False))
        assert abs(commands[-1].linear.x) < 1e-6, 'Loss of scan failed to stop motion while commands continued'
        result['checks'].append('scan_loss_stops_despite_continued_commands')
        run_for(0.8, publish)
        assert commands[-1].linear.x > 0.05, 'Fresh scan did not restore command forwarding'
        run_for(0.9, lambda: publish(healthy=False))
        assert abs(commands[-1].linear.x) < 1e-6, 'All-invalid scan failed to stop motion'
        result['checks'] += ['fresh_scan_restores_forwarding', 'invalid_scan_stops_motion']
        command_pub.publish(Twist())
        result['status'] = 'passed'
    except Exception as exc:
        result['error'] = str(exc)
    finally:
        for process in reversed(processes):
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill(); process.wait(timeout=5)
        for stream in streams:
            stream.close()
        (args.report_dir/'result.json').write_text(json.dumps(result, indent=2)+'\n')
        print(json.dumps(result), flush=True)
        node.destroy_node(); rclpy.shutdown()
    return 0 if result['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
