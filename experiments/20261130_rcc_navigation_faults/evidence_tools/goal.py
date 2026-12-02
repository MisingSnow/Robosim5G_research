#!/usr/bin/env python3
"""Send one bounded local RCC simulation goal and cancel its exact handle on request."""
import argparse
import json
import math
from pathlib import Path
import signal
import time

import rclpy
from nav2_msgs.action import NavigateToPose
from rclpy.action import ActionClient
from rclpy.node import Node
from rclpy.parameter import Parameter
from rclpy.signals import SignalHandlerOptions


def emit(name, **fields):
    print(json.dumps(dict(event=name, mono_ns=time.monotonic_ns(), wall_ns=time.time_ns(), **fields)), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('x', type=float)
    parser.add_argument('y', type=float)
    parser.add_argument('yaw', type=float)
    parser.add_argument('--cancel', type=Path, required=True)
    options = parser.parse_args()
    rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
    node = Node('stage4_goal_client', parameter_overrides=[Parameter('use_sim_time', value=True)])
    client = ActionClient(node, NavigateToPose, '/navigate_to_pose')
    stopping = False

    def stop(*_):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    try:
        if not client.wait_for_server(timeout_sec=8):
            raise RuntimeError('NavigateToPose unavailable')
        target = NavigateToPose.Goal()
        target.pose.header.frame_id = 'map'
        target.pose.header.stamp = node.get_clock().now().to_msg()
        target.pose.pose.position.x, target.pose.pose.position.y = options.x, options.y
        target.pose.pose.orientation.z = math.sin(options.yaw / 2)
        target.pose.pose.orientation.w = math.cos(options.yaw / 2)
        emit('goal_send', target=[options.x, options.y, options.yaw])
        response = client.send_goal_async(target)
        rclpy.spin_until_future_complete(node, response, timeout_sec=6)
        if not response.done():
            raise RuntimeError('Goal receipt timed out')
        handle = response.result()
        uuid = bytes(handle.goal_id.uuid).hex()
        emit('goal_ack', uuid=uuid, accepted=handle.accepted)
        if not handle.accepted:
            raise RuntimeError('Goal rejected')
        result = handle.get_result_async()
        cancel = None
        acknowledged = False
        deadline = time.monotonic() + 55
        while not result.done():
            if cancel is None and (stopping or options.cancel.exists() or time.monotonic() >= deadline):
                emit('cancel_request', uuid=uuid, deadline_reached=time.monotonic() >= deadline)
                cancel = handle.cancel_goal_async()
                deadline = time.monotonic() + 8
            if cancel is not None and cancel.done() and not acknowledged:
                emit('cancel_ack', uuid=uuid, accepted=bool(cancel.result().goals_canceling))
                acknowledged = True
            if cancel is not None and time.monotonic() >= deadline:
                raise RuntimeError('Canceled goal still has no result')
            rclpy.spin_once(node, timeout_sec=0.05)
        if cancel is not None and cancel.done() and not acknowledged:
            emit('cancel_ack', uuid=uuid, accepted=bool(cancel.result().goals_canceling))
        emit('goal_result', uuid=uuid, status=result.result().status)
    finally:
        client.destroy()
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
