#!/usr/bin/env python3
"""Observe a live ROS network and run UUID-tracked E3 goals from RCC.

Requires a sourced ROS 2 Humble container with its existing DDS profile.
Does not launch the application stack, change routes, seed localization, or publish cmd_vel.
Only mode=run sends NavigateToPose goals; timeouts cancel that goal only.
"""

import argparse
import csv
import json
import math
from pathlib import Path
import time

import rclpy
from rclpy.action import ActionClient
from rclpy.duration import Duration
from rclpy.node import Node
from rclpy.parameter import Parameter
from rclpy.qos import QoSProfile, ReliabilityPolicy, DurabilityPolicy, qos_profile_sensor_data
from rclpy.time import Time
from action_msgs.msg import GoalStatusArray
from geometry_msgs.msg import PoseWithCovarianceStamped
from lifecycle_msgs.srv import GetState
from nav2_msgs.action import ComputePathToPose, NavigateToPose
from nav_msgs.msg import OccupancyGrid, Odometry, Path as RosPath
from rosgraph_msgs.msg import Clock
from sensor_msgs.msg import LaserScan
from tf2_ros import Buffer, TransformListener


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def yaw(q):
    return math.atan2(2 * (q.w*q.z + q.x*q.y), 1 - 2*(q.y*q.y + q.z*q.z))


def pose(p):
    return {"x": p.position.x, "y": p.position.y, "yaw": yaw(p.orientation)}


def stamp(s):
    return s.sec * 1_000_000_000 + s.nanosec


class Probe(Node):
    def __init__(self, args):
        super().__init__(f"e3_{args.role}_{time.time_ns()}",
                         parameter_overrides=[Parameter("use_sim_time", value=True)])
        self.args, self.start = args, time.monotonic()
        self.stats, self.latest, self.goals, self.grids = {}, {}, {}, {}
        self.events_file = (args.output / "events.jsonl").open("x")
        self.samples_file = (args.output / "topics.csv").open("x", newline="")
        self.writer = csv.DictWriter(self.samples_file, fieldnames=["topic", "wall_ns", "mono_ns", "stamp_ns", "frame", "x", "y", "yaw"])
        self.writer.writeheader()
        self.subs = []
        for topic, kind in (("/scan", LaserScan), ("/odom", Odometry), ("/amcl_pose", PoseWithCovarianceStamped),
                            ("/clock", Clock), ("/plan", RosPath)):
            self.subs.append(self.create_subscription(kind, topic, lambda msg, t=topic: self.topic(t, msg), qos_profile_sensor_data))
        latched = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.subs.append(self.create_subscription(OccupancyGrid, "/map", lambda msg: self.grid("map", msg), latched))
        self.subs.append(self.create_subscription(OccupancyGrid, "/global_costmap/costmap", lambda msg: self.grid("costmap", msg), latched))
        self.subs.append(self.create_subscription(GoalStatusArray, "/navigate_to_pose/_action/status", self.status, latched))
        self.tf = Buffer(cache_time=Duration(seconds=10))
        self.listener = TransformListener(self.tf, self)
        self.create_timer(.5, self.record_tf)
        self.lifecycle = {name: self.create_client(GetState, f"/{name}/get_state") for name in
                          ("map_server", "amcl", "planner_server", "controller_server", "bt_navigator")}
        self.states, self.pending = {}, {}
        self.create_timer(1.0, self.check_lifecycle)
        self.goal_handle = None
        self.event("started", role=args.role, mode=args.mode)

    def event(self, name, **data):
        item = {"event": name, "wall_ns": time.time_ns(), "mono_ns": time.monotonic_ns(), **data}
        self.events_file.write(json.dumps(item) + "\n")
        self.events_file.flush()

    def topic(self, topic, msg):
        now, mono = time.time_ns(), time.monotonic_ns()
        source = stamp(msg.clock) if topic == "/clock" else stamp(msg.header.stamp)
        stat = self.stats.setdefault(topic, {"count": 0, "first_wall_ns": now, "last_wall_ns": now,
                                            "first_stamp_ns": source, "last_stamp_ns": source, "max_wall_gap_ms": 0.0})
        stat["count"] += 1
        stat["max_wall_gap_ms"] = max(stat["max_wall_gap_ms"], (now-stat["last_wall_ns"])/1e6)
        stat["last_wall_ns"], stat["last_stamp_ns"] = now, source
        values = pose(msg.pose.pose) if topic in ("/odom", "/amcl_pose") else {}
        self.latest[topic] = {"wall_ns": now, "stamp_ns": source, **values}
        self.writer.writerow({"topic": topic, "wall_ns": now, "mono_ns": mono, "stamp_ns": source,
                              "frame": "clock" if topic == "/clock" else msg.header.frame_id, **values})
        if topic == "/plan" and msg.poses:
            self.latest_plan = [{"x": p.pose.position.x, "y": p.pose.position.y} for p in msg.poses]

    def grid(self, label, msg):
        self.grids[label] = {"frame": msg.header.frame_id, "resolution": msg.info.resolution,
                            "width": msg.info.width, "height": msg.info.height,
                            "origin": pose(msg.info.origin), "data": list(msg.data)}

    def status(self, msg):
        for entry in msg.status_list:
            key = bytes(entry.goal_info.goal_id.uuid).hex()
            if self.goals.get(key) != entry.status:
                self.goals[key] = entry.status
                self.event("action_status", uuid=key, status=entry.status, goal_stamp_ns=stamp(entry.goal_info.stamp))

    def record_tf(self):
        try:
            t = self.tf.lookup_transform("map", "base_footprint", Time())
            v = {"x": t.transform.translation.x, "y": t.transform.translation.y, "yaw": yaw(t.transform.rotation)}
            self.latest["map_base"] = {"wall_ns": time.time_ns(), "stamp_ns": stamp(t.header.stamp), **v}
            self.writer.writerow({"topic": "/tf_map_base", "wall_ns": time.time_ns(), "mono_ns": time.monotonic_ns(),
                                  "stamp_ns": stamp(t.header.stamp), "frame": "map", **v})
        except Exception:
            pass

    def check_lifecycle(self):
        for name, client in self.lifecycle.items():
            future = self.pending.get(name)
            if future is not None and future.done():
                result = future.result()
                if result:
                    self.states[name] = {"id": result.current_state.id, "label": result.current_state.label}
                del self.pending[name]
            elif future is None and client.service_is_ready():
                self.pending[name] = client.call_async(GetState.Request())

    def spin_for(self, seconds):
        end = time.monotonic() + seconds
        while rclpy.ok() and time.monotonic() < end:
            if self.args.stop_file and self.args.stop_file.exists():
                break
            rclpy.spin_once(self, timeout_sec=.05)

    def wait(self, future, seconds):
        end = time.monotonic() + seconds
        while rclpy.ok() and not future.done() and time.monotonic() < end:
            rclpy.spin_once(self, timeout_sec=.05)
        return future.done()

    def ready(self):
        return (len(self.states) == 5 and all(v["id"] == 3 for v in self.states.values())
                and all(t in self.latest for t in ("/scan", "/odom", "/clock", "map_base"))
                and all(time.time_ns()-self.latest[t]["wall_ns"] < 5e9 for t in ("/scan", "/odom", "/clock")))

    def make_goal(self, action_type, target):
        goal = action_type.Goal()
        stamped = goal.goal if action_type is ComputePathToPose else goal.pose
        stamped.header.frame_id = "map"
        stamped.header.stamp = self.get_clock().now().to_msg()
        stamped.pose.position.x, stamped.pose.position.y = float(target["x"]), float(target["y"])
        angle = float(target.get("yaw", 0))
        stamped.pose.orientation.z, stamped.pose.orientation.w = math.sin(angle/2), math.cos(angle/2)
        return goal

    def plan(self, targets):
        client = ActionClient(self, ComputePathToPose, "/compute_path_to_pose")
        if not client.wait_for_server(timeout_sec=10):
            raise RuntimeError("ComputePathToPose server unavailable")
        plans = []
        for target in targets:
            goal = self.make_goal(ComputePathToPose, target)
            goal.use_start = "start" in target
            if goal.use_start:
                goal.start.header.frame_id = "map"
                goal.start.header.stamp = self.get_clock().now().to_msg()
                goal.start.pose.position.x = float(target["start"]["x"])
                goal.start.pose.position.y = float(target["start"]["y"])
                angle = float(target["start"].get("yaw", 0))
                goal.start.pose.orientation.z, goal.start.pose.orientation.w = math.sin(angle/2), math.cos(angle/2)
            future = client.send_goal_async(goal)
            if not self.wait(future, 15) or not future.result().accepted:
                raise RuntimeError("Planning request not accepted")
            handle = future.result()
            result = handle.get_result_async()
            if not self.wait(result, 30):
                handle.cancel_goal_async()
                raise RuntimeError("Planning request timed out")
            response = result.result()
            path = [pose(p.pose) for p in response.result.path.poses]
            plans.append({"target": target, "status": response.status, "poses": path,
                          "length_m": sum(math.hypot(b["x"]-a["x"], b["y"]-a["y"]) for a,b in zip(path,path[1:]))})
        write_json(self.args.output / "plans.json", plans)
        client.destroy()
        return plans

    def navigate(self, targets):
        if not self.ready():
            raise RuntimeError("Lifecycle, live sensor streams or map TF not ready")
        if any(v in (1,2,3) for v in self.goals.values()):
            raise RuntimeError("Another navigation goal is active; refusing to interfere")
        client = ActionClient(self, NavigateToPose, "/navigate_to_pose")
        if not client.wait_for_server(timeout_sec=10):
            raise RuntimeError("NavigateToPose server unavailable")
        results = []
        for index, target in enumerate(targets, 1):
            row = {"index": index, "target": target, "sent_wall_ns": time.time_ns(), "start_pose": self.latest.get("map_base"),
                   "accepted": False, "feedback_count": 0, "result_received": False}
            def feedback(message):
                row["feedback_count"] += 1
                f = message.feedback
                self.event("feedback", index=index, uuid=bytes(message.goal_id.uuid).hex(),
                           distance_remaining=f.distance_remaining, number_of_recoveries=f.number_of_recoveries,
                           current_pose=pose(f.current_pose.pose))
            self.event("goal_send", index=index, target=target)
            future = client.send_goal_async(self.make_goal(NavigateToPose, target), feedback_callback=feedback)
            if not self.wait(future, 15):
                row["error"] = "goal acknowledgement timeout; stop without sending further goals"
                results.append(row)
                write_json(self.args.output / "goals.json", results)
                raise RuntimeError(row["error"])
            self.goal_handle = future.result()
            row["accepted"] = self.goal_handle.accepted
            row["uuid"] = bytes(self.goal_handle.goal_id.uuid).hex()
            row["ack_wall_ns"] = time.time_ns()
            self.event("goal_ack", **row)
            if row["accepted"]:
                result = self.goal_handle.get_result_async()
                if not self.wait(result, self.args.goal_timeout):
                    self.event("goal_timeout_cancel", index=index, uuid=row["uuid"])
                    cancel = self.goal_handle.cancel_goal_async()
                    row["cancel_acknowledged"] = self.wait(cancel, 10) and bool(cancel.result().goals_canceling)
                    row["timed_out"] = True
                    if not self.wait(result, 15):
                        results.append(row)
                        write_json(self.args.output / "goals.json", results)
                        raise RuntimeError("Goal result still unavailable after targeted cancellation")
                response = result.result()
                row.update(result_received=True, status=response.status, result_wall_ns=time.time_ns())
                row["duration_wall_s"] = (row["result_wall_ns"]-row["sent_wall_ns"])/1e9
                self.goal_handle = None
            self.spin_for(2)
            row["end_pose"] = self.latest.get("map_base")
            if row["end_pose"]:
                row["position_error_m"] = math.hypot(row["end_pose"]["x"]-target["x"], row["end_pose"]["y"]-target["y"])
            results.append(row)
            write_json(self.args.output / "goals.json", results)
            self.event("goal_finished", **row)
            print(json.dumps(row), flush=True)
        client.destroy()

    def finish(self, error=None):
        self.event("finished", error=error)
        for name, grid in self.grids.items():
            write_json(self.args.output / f"{name}.json", grid)
        if hasattr(self, "latest_plan"):
            write_json(self.args.output / "latest_plan.json", self.latest_plan)
        for stat in self.stats.values():
            elapsed = (stat["last_wall_ns"]-stat["first_wall_ns"])/1e9
            stat["wall_hz"] = (stat["count"]-1)/elapsed if elapsed > 0 else None
        summary = {"role": self.args.role, "mode": self.args.mode, "duration_wall_s": time.monotonic()-self.start,
                   "lifecycle": self.states, "topics": self.stats, "latest": self.latest,
                   "action_statuses": self.goals, "ready": self.ready(), "error": error}
        write_json(self.args.output / "summary.json", summary)
        print(json.dumps(summary), flush=True)
        self.samples_file.close()
        self.events_file.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("inspect", "monitor", "plan", "run"), default="inspect")
    parser.add_argument("--role", choices=("ue", "rcc"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seconds", type=float, default=20)
    parser.add_argument("--goal-timeout", type=float, default=180)
    parser.add_argument("--goals", type=Path)
    parser.add_argument("--stop-file", type=Path, help="Finish a monitor cleanly when this file appears")
    args = parser.parse_args()
    if args.mode in ("plan", "run") and (args.role != "rcc" or args.goals is None):
        parser.error("Planning and navigation require --role rcc and --goals")
    args.output.mkdir(parents=True, exist_ok=False)
    rclpy.init(args=[])
    probe = Probe(args)
    error = None
    try:
        probe.spin_for(args.seconds)
        if args.mode == "plan":
            probe.plan(json.loads(args.goals.read_text()))
        elif args.mode == "run":
            probe.navigate(json.loads(args.goals.read_text()))
    except Exception as exc:
        error = str(exc)
        raise
    finally:
        if probe.goal_handle is not None and probe.goal_handle.accepted:
            cancel = probe.goal_handle.cancel_goal_async()
            probe.wait(cancel, 10)
        probe.finish(error)
        probe.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
