#!/usr/bin/env python3
"""Hold-key manual mapping control from RCC. Release keys to stop."""

import argparse
import math
import os
import select
import sys
import termios
import time
import tty

import rclpy
from geometry_msgs.msg import Twist
from rclpy.qos import QoSProfile, ReliabilityPolicy, DurabilityPolicy


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--speed', type=float, default=0.20)
    parser.add_argument('--turn', type=float, default=0.35)
    args = parser.parse_args()
    if not (math.isfinite(args.speed) and 0 < args.speed <= 0.20 and math.isfinite(args.turn) and 0 < args.turn <= 0.50):
        parser.error('Use 0 < speed <= 0.20 m/s and 0 < turn <= 0.50 rad/s')
    if not sys.stdin.isatty():
        parser.error('This command needs an interactive terminal (docker exec -it)')
    rclpy.init(args=[])
    node = rclpy.create_node('rcc_mapping_teleop')
    qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE, durability=DurabilityPolicy.VOLATILE)
    publisher = node.create_publisher(Twist, '/mapping/cmd_vel', qos)
    settings = termios.tcgetattr(sys.stdin)
    commands = {'w': (1, 0), 's': (-1, 0), 'a': (0, 1), 'd': (0, -1),
                'i': (1, 0), ',': (-1, 0), 'j': (0, 1), 'l': (0, -1)}
    motion, last_key = (0, 0), 0.0
    print('Hold W/S: forward/back; A/D: turn; SPACE/K: stop; Q or Ctrl+C: exit.', flush=True)
    print(f'RCC -> /mapping/cmd_vel -> UE watchdog -> /cmd_vel. Speed {args.speed} m/s, turn {args.turn} rad/s.', flush=True)
    try:
        tty.setcbreak(sys.stdin.fileno())
        while rclpy.ok():
            ready, _, _ = select.select([sys.stdin], [], [], 0.05)
            if ready:
                key = os.read(sys.stdin.fileno(), 1).decode('utf-8', errors='ignore').lower()
                if key in ('q', '\x03', ''):
                    break
                motion = commands.get(key, (0, 0))
                last_key = time.monotonic()
            # A terminal has key repeat but no key-release events.
            active = motion if time.monotonic() - last_key < 0.60 else (0, 0)
            command = Twist()
            command.linear.x, command.angular.z = active[0]*args.speed, active[1]*args.turn
            publisher.publish(command)
            rclpy.spin_once(node, timeout_sec=0)
    except KeyboardInterrupt:
        pass
    finally:
        termios.tcsetattr(sys.stdin, termios.TCSADRAIN, settings)
        if rclpy.ok():
            for _ in range(3):
                publisher.publish(Twist())
                time.sleep(0.05)
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
