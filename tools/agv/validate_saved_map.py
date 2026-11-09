#!/usr/bin/env python3
"""Load a saved map with Nav2 in an isolated ROS domain (no driving)."""

import argparse
import json
import subprocess
import time

import rclpy
from lifecycle_msgs.srv import ChangeState
from nav_msgs.msg import OccupancyGrid
from rclpy.qos import QoSProfile, ReliabilityPolicy, DurabilityPolicy


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('map_yaml')
    parser.add_argument('--expect-unknown', action='store_true',
                        help='Require unknown cells to survive saving a partial map')
    args = parser.parse_args()
    rclpy.init(args=[])
    node = rclpy.create_node('saved_map_validation')
    received = []
    qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                     durability=DurabilityPolicy.TRANSIENT_LOCAL)
    subscription = node.create_subscription(OccupancyGrid, '/map', received.append, qos)
    server = subprocess.Popen([
        '/opt/ros/humble/lib/nav2_map_server/map_server', '--ros-args',
        '-r', '__node:=saved_map_server', '-p', f'yaml_filename:={args.map_yaml}',
        '-p', 'use_sim_time:=false',
    ])
    try:
        client = node.create_client(ChangeState, '/saved_map_server/change_state')
        if not client.wait_for_service(timeout_sec=20):
            raise TimeoutError('Map server lifecycle service unavailable')
        for transition in (1, 3):  # configure, activate
            request = ChangeState.Request()
            request.transition.id = transition
            future = client.call_async(request)
            rclpy.spin_until_future_complete(node, future, timeout_sec=20)
            if not future.done() or not future.result().success:
                raise RuntimeError(f'Map server lifecycle transition {transition} failed')
        deadline = time.monotonic()+10
        while not received and time.monotonic() < deadline:
            rclpy.spin_once(node, timeout_sec=0.1)
        if not received:
            raise TimeoutError('Activated map server did not publish /map')
        m = received[-1]
        known = sum(v >= 0 for v in m.data)
        occupied = sum(v > 50 for v in m.data)
        unknown = sum(v < 0 for v in m.data)
        if known < 100 or occupied < 10:
            raise RuntimeError('Reloaded map contains insufficient observed structure')
        if args.expect_unknown and unknown == 0:
            raise RuntimeError('Partial map lost all unknown cells during save/load')
        print(json.dumps({'status': 'passed', 'yaml': args.map_yaml, 'frame': m.header.frame_id,
                          'width': m.info.width, 'height': m.info.height,
                          'resolution': m.info.resolution, 'known_cells': known,
                          'occupied_cells': occupied, 'unknown_cells': unknown,
                          'lifecycle': 'active'}), flush=True)
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait(timeout=5)
        node.destroy_subscription(subscription)
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
