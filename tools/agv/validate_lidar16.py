#!/usr/bin/env python3
"""Observe the UE's real 16-line cloud -> scan pipeline without moving the AGV."""

import argparse
from collections import Counter, OrderedDict
import json
import math
from pathlib import Path
import time

import numpy as np
import rclpy
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import LaserScan, PointCloud2
from sensor_msgs_py import point_cloud2


def stamp(msg):
    return msg.header.stamp.sec * 1_000_000_000 + msg.header.stamp.nanosec


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seconds', type=float, default=240)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    rclpy.init(args=[])
    node = rclpy.create_node('lidar16_pipeline_validation')
    counts, clouds, scans = Counter(), OrderedDict(), OrderedDict()
    last, max_gap, details, pairs, errors = {}, {}, {}, [], []
    last_pair = -1.0
    start = time.monotonic()

    def received(kind):
        now = time.monotonic()
        if kind in last:
            max_gap[kind] = max(max_gap.get(kind, 0.0), now-last[kind])
        last[kind] = now
        counts[kind] += 1

    def compare():
        nonlocal last_pair
        if time.monotonic()-last_pair < 1.0:
            return
        common = clouds.keys() & scans.keys()
        if not common:
            return
        key = max(common)
        cloud, scan = clouds[key], scans[key]
        last_pair = time.monotonic()
        # Gazebo also includes uint16 ring / float intensity fields. Humble's
        # read_points_numpy rejects mixed datatypes even when XYZ is selected.
        structured = point_cloud2.read_points(cloud, field_names=('x', 'y', 'z'),
                                              skip_nans=False).reshape(-1)
        xyz = np.column_stack([structured[name] for name in ('x', 'y', 'z')]).astype(np.float64)
        finite = np.isfinite(xyz).all(axis=1)
        points = xyz[finite]
        distances = np.hypot(points[:, 0], points[:, 1])
        heights = points[:, 2]
        angles = np.arctan2(points[:, 1], points[:, 0])
        accepted = ((heights >= -0.15) & (heights <= 0.35)
                    & (distances >= 0.6) & (distances <= 8.0))
        indices = ((angles[accepted] + math.pi)/(math.pi/360)).astype(np.int64)
        indices[indices == 720] = 719
        valid = (indices >= 0) & (indices < 720)
        expected = np.full(720, np.inf)
        np.minimum.at(expected, indices[valid], distances[accepted][valid])
        actual = np.asarray(scan.ranges)
        matches = len(actual) == 720 and bool(np.allclose(actual, expected, atol=2e-4, rtol=1e-5))
        elevation = np.rad2deg(np.arctan2(points[:, 2], distances))
        rounded_elevation = sorted(set(np.round(elevation, 1).tolist()))
        row = {'wall_s': round(time.monotonic()-start, 3), 'stamp_ns': key,
               'cloud_height': cloud.height, 'cloud_width': cloud.width,
               'cloud_points': len(xyz), 'finite_points': int(finite.sum()),
               'elevation_degrees': rounded_elevation,
               'rejected_below_height': int((heights < -0.15).sum()),
               'rejected_above_height': int((heights > 0.35).sum()),
               'height_and_range_accepted_points': int(accepted.sum()),
               'valid_scan_bins': int(np.isfinite(actual).sum()),
               'projection_matches': matches}
        pairs.append(row)
        if not matches and len(errors) < 5:
            errors.append({'stamp_ns': key, 'error': 'Scan differs from independent XYZ projection'})
        details.update({'cloud_frame': cloud.header.frame_id, 'scan_frame': scan.header.frame_id,
                        'scan_bins': len(scan.ranges), 'scan_range_min': scan.range_min,
                        'scan_range_max': scan.range_max})
        if len(pairs) % 15 == 1:
            print(json.dumps(row), flush=True)

    def on_cloud(msg):
        received('cloud')
        clouds[stamp(msg)] = msg
        while len(clouds) > 20:
            clouds.popitem(last=False)
        compare()

    def on_scan(msg):
        received('scan')
        scans[stamp(msg)] = msg
        while len(scans) > 20:
            scans.popitem(last=False)
        compare()

    subscriptions = [node.create_subscription(PointCloud2, '/rslidar_points', on_cloud,
                                               qos_profile_sensor_data),
                     node.create_subscription(LaserScan, '/scan', on_scan, qos_profile_sensor_data)]
    try:
        while time.monotonic()-start < args.seconds:
            rclpy.spin_once(node, timeout_sec=0.05)
        now = time.monotonic()
        for kind, latest in last.items():
            max_gap[kind] = max(max_gap.get(kind, 0.0), now-latest)
        publishers = sorted(info.node_name for info in node.get_publishers_info_by_topic('/scan'))
        checks = {
            'received_cloud_and_scan': counts['cloud'] >= 10 and counts['scan'] >= 10,
            'organized_16_line_cloud': bool(pairs) and all(p['cloud_height'] == 16 for p in pairs),
            'all_16_elevations': bool(pairs) and all(
                len(p['elevation_degrees']) == 16
                and abs(p['elevation_degrees'][0]+15) < 0.2
                and abs(p['elevation_degrees'][-1]-15) < 0.2 for p in pairs),
            'scan_is_independent_xyz_projection': len(pairs) >= 5 and all(p['projection_matches'] for p in pairs),
            'height_filter_removes_ground_returns': bool(pairs) and any(p['rejected_below_height'] > 100 for p in pairs),
            'usable_scan_every_sample': bool(pairs) and min(p['valid_scan_bins'] for p in pairs) >= 30,
            'same_sensor_frame': details.get('cloud_frame') == details.get('scan_frame') == 'base_scan',
            'only_converter_publishes_scan': publishers == ['pointcloud_to_laserscan'],
            'no_observed_data_gap_over_2_wall_seconds': bool(max_gap) and max(max_gap.values()) < 2.0,
        }
        result = {'status': 'passed' if all(checks.values()) else 'failed', 'checks': checks,
                  'wall_seconds': round(now-start, 3), 'counts': dict(counts),
                  'max_wall_gap_seconds': max_gap, 'details': details,
                  'scan_publishers': publishers, 'matched_frame_samples': pairs, 'errors': errors}
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2)+'\n')
        print(json.dumps({k: v for k, v in result.items() if k != 'matched_frame_samples'}), flush=True)
        return 0 if result['status'] == 'passed' else 1
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    raise SystemExit(main())
