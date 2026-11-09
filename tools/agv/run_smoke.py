#!/usr/bin/env python3
"""Launch a disposable Fortress world and validate AGV motion, scan, and TF.

Run in a sourced ROS 2 Humble + Gazebo Fortress environment. This starts only
new child processes, uses a private DDS domain / Ignition partition, and never
starts the repository's UE, gNB, core network, or existing containers.
"""

import argparse
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from xml.sax.saxutils import escape

import yaml

from validate_agv import DEFAULT_PARAMS, DEFAULT_SDF, DEFAULT_URDF, DESCRIPTION


def make_world(sdf):
    walls = []
    for name, x, y, sx, sy in (("east", 4, 0, .15, 8), ("west", -4, 0, .15, 8),
                              ("north", 0, 4, 8, .15), ("south", 0, -4, 8, .15)):
        walls.append(f"""<model name="{name}"><static>true</static><pose>{x} {y} 1 0 0 0</pose>
          <link name="wall"><collision name="wall"><geometry><box><size>{sx} {sy} 2</size></box></geometry></collision>
          <visual name="wall"><geometry><box><size>{sx} {sy} 2</size></box></geometry></visual></link></model>""")
    return f"""<?xml version="1.0"?>
<sdf version="1.8"><world name="agv_smoke">
  <physics name="physics" type="ignored"><max_step_size>0.001</max_step_size><real_time_factor>1</real_time_factor></physics>
  <gravity>0 0 -9.81</gravity>
  <plugin filename="ignition-gazebo-physics-system" name="ignition::gazebo::systems::Physics"/>
  <plugin filename="ignition-gazebo-user-commands-system" name="ignition::gazebo::systems::UserCommands"/>
  <plugin filename="ignition-gazebo-scene-broadcaster-system" name="ignition::gazebo::systems::SceneBroadcaster"/>
  <plugin filename="ignition-gazebo-contact-system" name="ignition::gazebo::systems::Contact"/>
  <plugin filename="ignition-gazebo-sensors-system" name="ignition::gazebo::systems::Sensors"><render_engine>ogre2</render_engine></plugin>
  <plugin filename="ignition-gazebo-imu-system" name="ignition::gazebo::systems::Imu"/>
  <scene><ambient>0.6 0.6 0.6 1</ambient><background>0.8 0.8 0.8 1</background><shadows>false</shadows></scene>
  <light name="sun" type="directional"><pose>0 0 10 0 0 0</pose><diffuse>0.8 0.8 0.8 1</diffuse><specular>0.2 0.2 0.2 1</specular><direction>-0.5 0.1 -0.9</direction></light>
  <model name="ground"><static>true</static><link name="ground">
    <collision name="ground"><geometry><plane><normal>0 0 1</normal><size>20 20</size></plane></geometry></collision>
    <visual name="ground"><geometry><plane><normal>0 0 1</normal><size>20 20</size></plane></geometry></visual>
  </link></model>
  {''.join(walls)}
  <include><uri>{escape(sdf.resolve().as_uri())}</uri><name>agv</name><pose>0 0 0.025 0 0 0</pose></include>
</world></sdf>
"""


def executable(package, name):
    from ament_index_python.packages import get_package_prefix
    path = Path(get_package_prefix(package)) / "lib" / package / name
    if not path.is_file():
        raise RuntimeError(f"Missing executable {path}")
    return str(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sdf", type=Path, default=DEFAULT_SDF)
    parser.add_argument("--urdf", type=Path, default=DEFAULT_URDF)
    parser.add_argument("--params", type=Path, default=DEFAULT_PARAMS)
    parser.add_argument("--report-dir", type=Path)
    parser.add_argument("--domain-id", type=int, default=87)
    parser.add_argument("--timeout", type=float, default=45)
    parser.add_argument("--hold-seconds", type=float, default=0,
                        help="After successful motion checks, keep this isolated simulation alive for a separate Nav2 probe")
    args = parser.parse_args()
    report_dir = args.report_dir.resolve() if args.report_dir else Path(tempfile.mkdtemp(prefix="robosim-agv-smoke-"))
    report_dir.mkdir(parents=True, exist_ok=True)
    processes, streams = [], []
    try:
        if not shutil.which("ign"):
            raise RuntimeError("ign is absent; use the existing simulation image with Fortress")
        versions = subprocess.run(["ign", "gazebo", "--versions"], text=True, capture_output=True)
        if versions.returncode or not any(v.startswith("6.") for v in versions.stdout.split()):
            raise RuntimeError("Gazebo Fortress 6 is required (Gazebo Classic cannot run this model)")
        static_command = [sys.executable, str(Path(__file__).with_name("validate_agv.py")), "static",
                          "--sdf", str(args.sdf), "--urdf", str(args.urdf), "--params", str(args.params),
                          "--output", str(report_dir / "static.json")]
        static = subprocess.run(static_command, capture_output=True, text=True)
        (report_dir / "static.log").write_text(static.stdout + static.stderr)
        if static.returncode:
            raise RuntimeError(f"Static asset validation failed: {static.stdout.strip()}")
        env = os.environ.copy()
        env.update(ROS_DOMAIN_ID=str(args.domain_id), ROS_LOCALHOST_ONLY="1",
                   IGN_PARTITION=f"robosim_agv_smoke_{os.getpid()}",
                   IGN_GAZEBO_RESOURCE_PATH=os.pathsep.join([str(args.sdf.parent.parent), str(DESCRIPTION.parent), env.get("IGN_GAZEBO_RESOURCE_PATH", "")]),
                   ROS_LOG_DIR=str(report_dir / "ros_logs"))
        env.pop("ROS_DISCOVERY_SERVER", None)
        env.pop("FASTRTPS_DEFAULT_PROFILES_FILE", None)
        env.pop("FASTDDS_DEFAULT_PROFILES_FILE", None)
        world = report_dir / "world.sdf"
        world.write_text(make_world(args.sdf))
        rsp_params = report_dir / "robot_state_publisher.yaml"
        rsp_params.write_text(yaml.safe_dump({"robot_state_publisher": {"ros__parameters": {
            "use_sim_time": True, "robot_description": args.urdf.read_text()}}}))
        def launch(name, command):
            stream = (report_dir / f"{name}.log").open("w")
            streams.append(stream)
            process = subprocess.Popen(command, env=env, stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)
            processes.append(process)
            return process
        launch("gazebo", ["ign", "gazebo", "-s", "-r", "--headless-rendering", "-v", "3", str(world)])
        bridge_args = [
            "/cmd_vel@geometry_msgs/msg/Twist]ignition.msgs.Twist",
            "/odom@nav_msgs/msg/Odometry[ignition.msgs.Odometry",
            "/odom/tf@tf2_msgs/msg/TFMessage[ignition.msgs.Pose_V",
            "/clock@rosgraph_msgs/msg/Clock[ignition.msgs.Clock",
            "/joint_states@sensor_msgs/msg/JointState[ignition.msgs.Model",
            "/scan@sensor_msgs/msg/LaserScan[ignition.msgs.LaserScan",
            "/imu@sensor_msgs/msg/Imu[ignition.msgs.IMU",
        ]
        launch("bridge", [executable("ros_gz_bridge", "parameter_bridge"), *bridge_args,
                          "--ros-args", "-r", "/odom/tf:=/tf", "-p", "use_sim_time:=true"])
        launch("robot_state_publisher", [executable("robot_state_publisher", "robot_state_publisher"),
                                         "--ros-args", "--params-file", str(rsp_params)])
        runtime_command = [sys.executable, str(Path(__file__).with_name("validate_agv.py")), "runtime",
                           "--timeout", str(args.timeout), "--output", str(report_dir / "runtime.json")]
        probe = launch("runtime", runtime_command)
        exit_code = probe.wait(timeout=args.timeout + 40)
        result = json.loads((report_dir / "runtime.json").read_text()) if (report_dir / "runtime.json").exists() else {"status": "failed", "error": "Runtime probe exited without a report"}
        result["report_dir"] = str(report_dir)
        result["gazebo_version"] = versions.stdout.strip()
        print(json.dumps(result, indent=2, ensure_ascii=False), flush=True)
        if exit_code == 0 and args.hold_seconds > 0:
            ready = {"status": "ready", "ros_domain_id": args.domain_id,
                     "world": "agv_smoke", "walls_center_m": 4.0, "wall_thickness_m": 0.15,
                     "hold_seconds": args.hold_seconds, "runtime_report": str(report_dir / "runtime.json")}
            (report_dir / "ready.json").write_text(json.dumps(ready, indent=2) + "\n")
            print(f"Simulation ready for Nav2 for {args.hold_seconds:g} seconds; see {report_dir / 'ready.json'}", flush=True)
            deadline = time.monotonic() + args.hold_seconds
            while time.monotonic() < deadline:
                if any(process.poll() is not None for process in processes[:3]):
                    raise RuntimeError("Gazebo, bridge, or robot_state_publisher exited during the Nav2 hold")
                time.sleep(min(0.2, max(0, deadline-time.monotonic())))
        return exit_code
    except Exception as error:
        print(json.dumps({"status": "failed", "error": f"{type(error).__name__}: {error}", "report_dir": str(report_dir)}, indent=2))
        return 1
    finally:
        for process in reversed(processes):
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGINT)
        deadline = time.monotonic() + 5
        for process in reversed(processes):
            try:
                process.wait(timeout=max(0.1, deadline-time.monotonic()))
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
        for stream in streams:
            stream.close()


if __name__ == "__main__":
    sys.exit(main())
