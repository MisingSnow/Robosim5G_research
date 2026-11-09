#!/usr/bin/env python3
"""Verify Nav2 in a disposable UE container against the AGV smoke world.

First run run_smoke.py --hold-seconds in a separate simulation container. Run
this script in a UE image sharing that container's network namespace, using the
same --domain-id (87 by default). The ±4 m square-wall map matches make_world()
in run_smoke.py. Only a new Nav2 process tree is started; the repository's 5G
core, UE/gNB plugins, and existing containers are never started or modified.
"""

import argparse
import json
import math
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time

import yaml


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PARAMS = ROOT / "demo_containerized/images/simulation/nav_stack/src/ign_turtlebot/params/agv.yaml"


def write_square_map(directory):
    """Rasterize the exact 0.15 m walls from the isolated smoke world."""
    resolution, width, origin = 0.05, 200, -5.0
    pixels = bytearray()
    for row in range(width):
        y = origin + (width - row - 0.5) * resolution
        for col in range(width):
            x = origin + (col + 0.5) * resolution
            in_vertical_wall = abs(abs(x) - 4.0) <= 0.075 and abs(y) <= 4.0
            in_horizontal_wall = abs(abs(y) - 4.0) <= 0.075 and abs(x) <= 4.0
            if in_vertical_wall or in_horizontal_wall:
                pixels.append(0)
            elif abs(x) < 3.925 and abs(y) < 3.925:
                pixels.append(254)
            else:
                pixels.append(205)
    image = directory / "square_walls.pgm"
    image.write_bytes(f"P5\n{width} {width}\n255\n".encode("ascii") + pixels)
    map_yaml = directory / "square_walls.yaml"
    map_yaml.write_text(yaml.safe_dump({
        "image": str(image), "mode": "trinary", "resolution": resolution,
        "origin": [origin, origin, 0.0], "negate": 0,
        "occupied_thresh": 0.65, "free_thresh": 0.196,
    }, sort_keys=False))
    return map_yaml


def yaw_of(quaternion):
    return math.atan2(
        2 * (quaternion.w * quaternion.z + quaternion.x * quaternion.y),
        1 - 2 * (quaternion.y * quaternion.y + quaternion.z * quaternion.z),
    )


def angular_error(actual, desired):
    return abs(math.atan2(math.sin(actual - desired), math.cos(actual - desired)))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--params", type=Path, default=DEFAULT_PARAMS)
    parser.add_argument("--report-dir", type=Path)
    parser.add_argument("--domain-id", type=int, default=87)
    parser.add_argument("--timeout", type=float, default=180.0)
    parser.add_argument("--require-auto-initial-pose", action="store_true",
                        help="Require AMCL's configured startup pose; never publish /initialpose")
    parser.add_argument("--goal-x", type=float, default=1.5)
    parser.add_argument("--goal-y", type=float, default=0.5)
    parser.add_argument("--goal-yaw", type=float, default=0.3)
    parser.add_argument("--position-tolerance", type=float, default=0.35)
    parser.add_argument("--yaw-tolerance", type=float, default=0.35)
    args = parser.parse_args()
    report_dir = args.report_dir.resolve() if args.report_dir else Path(tempfile.mkdtemp(prefix="robosim-agv-nav-"))
    report_dir.mkdir(parents=True, exist_ok=True)
    result = {"status": "failed", "report_dir": str(report_dir), "checks": []}
    nav_process, stream, node, rclpy = None, None, None, None
    publisher, goal_handle = None, None
    started = time.monotonic()
    try:
        if not args.params.is_file():
            raise RuntimeError(f"Missing Nav2 parameter file: {args.params}")
        if not shutil.which("ros2"):
            raise RuntimeError("ROS 2 is absent; use the sourced UE image")
        if args.timeout <= 0 or args.position_tolerance <= 0 or args.yaw_tolerance <= 0:
            raise ValueError("Timeout and tolerances must be positive")
        if abs(args.goal_x) >= 2.5 or abs(args.goal_y) >= 2.5:
            raise ValueError("The goal must lie inside the smoke world's open center (|x|, |y| < 2.5 m)")
        if not all(math.isfinite(v) for v in [args.goal_x, args.goal_y, args.goal_yaw]):
            raise ValueError("Goal coordinates must be finite")

        # Match the simulator's isolated DDS domain and avoid inherited live 5G DDS profiles.
        os.environ.update(ROS_DOMAIN_ID=str(args.domain_id), ROS_LOCALHOST_ONLY="1",
                          ROS_LOG_DIR=str(report_dir / "ros_logs"))
        for name in ("ROS_DISCOVERY_SERVER", "FASTRTPS_DEFAULT_PROFILES_FILE", "FASTDDS_DEFAULT_PROFILES_FILE"):
            os.environ.pop(name, None)
        map_path = write_square_map(report_dir)
        stream = (report_dir / "nav2.log").open("w")
        nav_process = subprocess.Popen([
            "ros2", "launch", "nav2_bringup", "bringup_launch.py",
            f"map:={map_path}", f"params_file:={args.params.resolve()}",
            "use_sim_time:=true", "autostart:=true", "use_composition:=False",
        ], stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)

        import rclpy
        from action_msgs.msg import GoalStatus
        from geometry_msgs.msg import PoseWithCovarianceStamped, Twist
        from lifecycle_msgs.srv import GetState
        from nav2_msgs.action import NavigateToPose
        from nav_msgs.msg import Odometry
        from rclpy.action import ActionClient
        from rclpy.duration import Duration
        from rclpy.parameter import Parameter
        from rclpy.qos import qos_profile_sensor_data
        from rclpy.time import Time
        from tf2_ros import Buffer, TransformListener

        rclpy.init()
        node = rclpy.create_node("agv_nav_smoke_probe", parameter_overrides=[Parameter("use_sim_time", value=True)])
        state = {"odom": None, "amcl": None, "path_length": 0.0,
                 "nonzero_commands": 0, "max_linear_command": 0.0, "max_angular_command": 0.0}
        track_navigation = False

        def odometry(message):
            nonlocal state
            previous = state["odom"]
            if track_navigation and previous is not None:
                a, b = previous.pose.pose.position, message.pose.pose.position
                state["path_length"] += math.hypot(a.x - b.x, a.y - b.y)
            state["odom"] = message

        def amcl(message):
            state["amcl"] = message

        def command(message):
            if abs(message.linear.x) > 1e-4 or abs(message.angular.z) > 1e-4:
                state["nonzero_commands"] += 1
            state["max_linear_command"] = max(state["max_linear_command"], abs(message.linear.x))
            state["max_angular_command"] = max(state["max_angular_command"], abs(message.angular.z))

        subscriptions = [
            node.create_subscription(Odometry, "/odom", odometry, qos_profile_sensor_data),
            node.create_subscription(PoseWithCovarianceStamped, "/amcl_pose", amcl, qos_profile_sensor_data),
            node.create_subscription(Twist, "/cmd_vel", command, qos_profile_sensor_data),
        ]
        publisher = node.create_publisher(Twist, "/cmd_vel", 10)
        initial_pose = node.create_publisher(PoseWithCovarianceStamped, "/initialpose", 10)
        tf_buffer = Buffer(cache_time=Duration(seconds=10.0))
        listener = TransformListener(tf_buffer, node)
        navigation = ActionClient(node, NavigateToPose, "/navigate_to_pose")
        deadline = started + args.timeout

        def spin_once():
            if nav_process.poll() is not None:
                raise RuntimeError(f"Nav2 exited with code {nav_process.returncode}; inspect nav2.log")
            rclpy.spin_once(node, timeout_sec=0.1)

        def wait_until(predicate, description):
            while not predicate():
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"Timed out waiting for {description}")
                spin_once()

        wait_until(lambda: state["odom"] is not None and node.get_clock().now().nanoseconds > 0,
                   "simulation /clock and ground-truth /odom")
        if state["odom"].header.frame_id != "odom" or state["odom"].child_frame_id != "base_footprint":
            raise RuntimeError("Unexpected odometry frames; expected odom -> base_footprint")
        result["checks"].append("simulation_topics")

        # A server can exist while inactive; inspect lifecycle states before sending a goal.
        clients = {name: node.create_client(GetState, f"/{name}/get_state")
                   for name in ("map_server", "amcl", "controller_server", "planner_server", "bt_navigator")}
        active, pending = set(), {}
        last_initial_pose = 0.0

        def seed_localization():
            nonlocal last_initial_pose
            if args.require_auto_initial_pose:
                return
            if time.monotonic() - last_initial_pose <= 1.0:
                return
            pose = PoseWithCovarianceStamped()
            pose.header.frame_id = "map"
            pose.header.stamp = node.get_clock().now().to_msg()
            pose.pose.pose = state["odom"].pose.pose
            pose.pose.covariance[0] = pose.pose.covariance[7] = 0.05 ** 2
            pose.pose.covariance[35] = math.radians(5) ** 2
            initial_pose.publish(pose)
            last_initial_pose = time.monotonic()

        while len(active) != len(clients):
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Nav2 lifecycle nodes not active: {sorted(set(clients) - active)}")
            for name, client in clients.items():
                if name in active:
                    continue
                future = pending.get(name)
                if future is not None and future.done():
                    response = future.result()
                    if response is not None and response.current_state.id == 3:
                        active.add(name)
                    pending.pop(name, None)
                elif future is None and client.service_is_ready():
                    pending[name] = client.call_async(GetState.Request())
            # Planner/controller costmap activation may wait for map -> base.
            # Seed AMCL as soon as localization is active, before those nodes.
            if {"map_server", "amcl"}.issubset(active) and (
                state["amcl"] is None
                or not tf_buffer.can_transform("map", "base_footprint", Time())
            ):
                seed_localization()
            spin_once()
        result["checks"].append("nav2_lifecycle_active")

        while state["amcl"] is None or not tf_buffer.can_transform("map", "base_footprint", Time()):
            if time.monotonic() >= deadline:
                raise TimeoutError("AMCL did not initialize map -> odom")
            seed_localization()
            spin_once()
        result["checks"].append("amcl_initial_pose_and_map_tf")
        if args.require_auto_initial_pose:
            result["checks"].append("amcl_automatic_initial_pose_without_external_seed")
        wait_until(lambda: navigation.server_is_ready(), "NavigateToPose action server")

        initial = state["odom"].pose.pose
        start_distance = math.hypot(initial.position.x - args.goal_x, initial.position.y - args.goal_y)
        if start_distance < 0.5:
            raise RuntimeError("The goal is too close to the starting pose to verify navigation")
        result["start_pose"] = {"x": initial.position.x, "y": initial.position.y, "yaw": yaw_of(initial.orientation)}
        result["goal"] = {"x": args.goal_x, "y": args.goal_y, "yaw": args.goal_yaw}
        goal = NavigateToPose.Goal()
        goal.pose.header.frame_id = "map"
        goal.pose.header.stamp = node.get_clock().now().to_msg()
        goal.pose.pose.position.x, goal.pose.pose.position.y = args.goal_x, args.goal_y
        goal.pose.pose.orientation.z = math.sin(args.goal_yaw / 2)
        goal.pose.pose.orientation.w = math.cos(args.goal_yaw / 2)
        track_navigation = True
        send_future = navigation.send_goal_async(goal)
        wait_until(send_future.done, "NavigateToPose goal acknowledgement")
        goal_handle = send_future.result()
        if goal_handle is None or not goal_handle.accepted:
            raise RuntimeError("NavigateToPose rejected the test goal")
        action_result = goal_handle.get_result_async()
        wait_until(action_result.done, "NavigateToPose completion")
        response = action_result.result()
        result["action_status"] = response.status
        if response.status != GoalStatus.STATUS_SUCCEEDED:
            raise RuntimeError(f"NavigateToPose did not succeed: status={response.status}")
        result["checks"].append("navigate_to_pose_succeeded")

        # Let the final zero velocity settle before checking the simulator's actual pose.
        settle_until = time.monotonic() + 1.0
        while time.monotonic() < settle_until:
            publisher.publish(Twist())
            spin_once()
        final = state["odom"].pose.pose
        position_error = math.hypot(final.position.x - args.goal_x, final.position.y - args.goal_y)
        heading_error = angular_error(yaw_of(final.orientation), args.goal_yaw)
        result.update(
            final_ground_truth_pose={"x": final.position.x, "y": final.position.y, "yaw": yaw_of(final.orientation)},
            position_error_m=position_error, yaw_error_rad=heading_error,
            position_tolerance_m=args.position_tolerance, yaw_tolerance_rad=args.yaw_tolerance,
            traveled_distance_m=state["path_length"], nonzero_commands=state["nonzero_commands"],
            max_linear_command_mps=state["max_linear_command"],
            max_angular_command_radps=state["max_angular_command"],
            actual_pose_source="Fortress OdometryPublisher world pose, zero offsets; not AMCL estimate",
        )
        if state["amcl"] is not None:
            localized = state["amcl"].pose.pose
            result["final_amcl_pose"] = {"x": localized.position.x, "y": localized.position.y,
                                          "yaw": yaw_of(localized.orientation)}
        if position_error > args.position_tolerance or heading_error > args.yaw_tolerance:
            raise RuntimeError(f"Actual goal error exceeds tolerance: position={position_error:.3f} m, yaw={heading_error:.3f} rad")
        if state["path_length"] < 0.5 or state["nonzero_commands"] == 0:
            raise RuntimeError("Nav2 reported success without sufficient physical movement")
        result["checks"].extend(["ground_truth_goal_tolerance", "physical_motion_and_velocity_commands"])
        result["status"] = "passed"
        return_code = 0
    except Exception as error:
        result["error"] = f"{type(error).__name__}: {error}"
        return_code = 1
    finally:
        if goal_handle is not None and goal_handle.accepted and result["status"] != "passed":
            try:
                goal_handle.cancel_goal_async()
            except Exception:
                pass
        if nav_process is not None and nav_process.poll() is None:
            os.killpg(nav_process.pid, signal.SIGINT)
            try:
                nav_process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                os.killpg(nav_process.pid, signal.SIGKILL)
                nav_process.wait()
        if node is not None and publisher is not None:
            try:
                from geometry_msgs.msg import Twist
                for _ in range(5):
                    publisher.publish(Twist())
                    rclpy.spin_once(node, timeout_sec=0.05)
            except Exception:
                pass
            node.destroy_node()
        if rclpy is not None and rclpy.ok():
            rclpy.shutdown()
        if stream is not None:
            stream.close()
        result["elapsed_wall_seconds"] = round(time.monotonic() - started, 3)
        (report_dir / "navigation.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
        print(json.dumps(result, indent=2, ensure_ascii=False))
    return return_code


if __name__ == "__main__":
    sys.exit(main())
