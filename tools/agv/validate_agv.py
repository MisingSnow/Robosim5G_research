#!/usr/bin/env python3
"""Check the AGV assets or exercise motion in an isolated simulation.

Static checks need Python 3 and PyYAML. Runtime checks need a sourced ROS 2
Humble environment. ``runtime`` sends velocity commands: use it only with the
isolated world started by run_smoke.py, never with an operating physical robot.
"""

import argparse
import ast
import json
import math
from pathlib import Path
import sys
import time
import xml.etree.ElementTree as ET


REPO = Path(__file__).resolve().parents[2]
SIM = REPO / "demo_containerized/images/simulation"
DESCRIPTION = SIM / "gazebo_launch/src/robosim_agv_description"
DEFAULT_SDF = SIM / "gazebo_launch/src/ign_turtlebot/models/agv/model.sdf"
DEFAULT_URDF = DESCRIPTION / "urdf/agv.urdf"
DEFAULT_PARAMS = SIM / "nav_stack/src/ign_turtlebot/params/agv.yaml"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def values(text, size=None):
    result = [float(v) for v in text.split()]
    require(all(math.isfinite(v) for v in result), "Nonfinite geometry value")
    if size is not None:
        require(len(result) == size, f"Expected {size} numbers in {text!r}")
    return result


def mesh_path(uri, source):
    if uri.startswith("package://robosim_agv_description/"):
        return DESCRIPTION / uri.split("/", 3)[3]
    if uri.startswith("model://robosim_agv_description/"):
        return DESCRIPTION / uri[len("model://robosim_agv_description/"):]
    if uri.startswith("model://agv/"):
        return DEFAULT_SDF.parent / uri[len("model://agv/"):]
    if uri.startswith("file://"):
        return Path(uri[len("file://"):])
    if "://" in uri:
        raise ValueError(f"Unexpected external mesh URI: {uri}")
    return source.parent / uri


def check_topology(root, urdf=False):
    links = {link.attrib["name"]: link for link in root.findall("link")}
    require("base_footprint" in links and "base_link" in links,
            "Robot must define base_footprint and base_link")
    child_to_parent = {}
    joints = {}
    for joint in root.findall("joint"):
        name = joint.attrib["name"]
        parent = joint.find("parent")
        child = joint.find("child")
        parent_name = parent.attrib["link"] if urdf else parent.text.strip()
        child_name = child.attrib["link"] if urdf else child.text.strip()
        require(parent_name in links and child_name in links,
                f"Joint {name} references missing links")
        require(child_name not in child_to_parent,
                f"Link {child_name} has multiple parent joints")
        child_to_parent[child_name] = parent_name
        joints[name] = joint
    require(set(links) - set(child_to_parent) == {"base_footprint"},
            "Robot must have one root, base_footprint")
    for name in links:
        seen = set()
        while name in child_to_parent:
            require(name not in seen, "Cycle in robot joint tree")
            seen.add(name)
            name = child_to_parent[name]
    for wheel in ("wheel_left_joint", "wheel_right_joint"):
        require(wheel in joints, f"Missing {wheel}")
        require(joints[wheel].attrib["type"] in ("revolute", "continuous"),
                f"{wheel} must rotate")
    return links, joints


def check_inertia(links, urdf=False):
    checked = 0
    for name, link in links.items():
        inertial = link.find("inertial")
        if inertial is None:
            require(name == "base_footprint", f"Missing inertia for {name}")
            continue
        mass = inertial.find("mass")
        mass_value = float(mass.attrib["value"] if urdf else mass.text)
        require(mass_value > 0 and math.isfinite(mass_value),
                f"Invalid mass for {name}")
        inertia = inertial.find("inertia")
        def coefficient(key):
            return float(inertia.attrib[key] if urdf else inertia.findtext(key))
        xx, yy, zz, xy, xz, yz = [coefficient(key) for key in
                                   ("ixx", "iyy", "izz", "ixy", "ixz", "iyz")]
        determinant = xx * yy * zz + 2 * xy * xz * yz - xx * yz**2 - yy * xz**2 - zz * xy**2
        require(all(math.isfinite(v) for v in (xx, yy, zz, xy, xz, yz))
                and xx > 0 and xx * yy > xy**2 and determinant > 0,
                f"Inertia for {name} is not positive definite")
        checked += 1
    return checked


def rotation(rpy):
    r, p, y = rpy
    cr, sr, cp, sp, cy, sy = math.cos(r), math.sin(r), math.cos(p), math.sin(p), math.cos(y), math.sin(y)
    return ((cy*cp, cy*sp*sr-sy*cr, cy*sp*cr+sy*sr),
            (sy*cp, sy*sp*sr+cy*cr, sy*sp*cr-cy*sr),
            (-sp, cp*sr, cp*cr))


def transform_point(point, origin):
    xyz = values(origin.attrib.get("xyz", "0 0 0"), 3) if origin is not None else (0, 0, 0)
    rot = rotation(values(origin.attrib.get("rpy", "0 0 0"), 3) if origin is not None else (0, 0, 0))
    return tuple(xyz[i] + sum(rot[i][j] * point[j] for j in range(3)) for i in range(3))


def collision_xy(urdf):
    parents = {j.find("child").attrib["link"]: j for j in urdf.findall("joint")}
    result = []
    for link in urdf.findall("link"):
        for collision in link.findall("collision"):
            geometry = collision.find("geometry")
            if geometry.find("box") is not None:
                extent = [v / 2 for v in values(geometry.find("box").attrib["size"], 3)]
            elif geometry.find("cylinder") is not None:
                cylinder = geometry.find("cylinder")
                extent = [float(cylinder.attrib["radius"])] * 2 + [float(cylinder.attrib["length"]) / 2]
            elif geometry.find("sphere") is not None:
                extent = [float(geometry.find("sphere").attrib["radius"])] * 3
            else:
                raise ValueError("Collision meshes are not supported by this conservative footprint check")
            require(all(v > 0 for v in extent), "Collision dimensions must be positive")
            for x in (-extent[0], extent[0]):
                for y in (-extent[1], extent[1]):
                    for z in (-extent[2], extent[2]):
                        point = transform_point((x, y, z), collision.find("origin"))
                        name = link.attrib["name"]
                        while name in parents:
                            joint = parents[name]
                            point = transform_point(point, joint.find("origin"))
                            name = joint.find("parent").attrib["link"]
                        result.append(point[:2])
    return result


def inside_polygon(point, polygon):
    x, y = point
    inside = False
    for a, b in zip(polygon, polygon[1:] + polygon[:1]):
        ax, ay = a
        bx, by = b
        cross = (x-ax)*(by-ay) - (y-ay)*(bx-ax)
        if abs(cross) < 1e-7 and min(ax, bx)-1e-7 <= x <= max(ax, bx)+1e-7 and min(ay, by)-1e-7 <= y <= max(ay, by)+1e-7:
            return True
        if (ay > y) != (by > y) and x < (bx-ax)*(y-ay)/(by-ay)+ax:
            inside = not inside
    return inside


def static_check(args):
    import yaml
    for path in (args.sdf, args.urdf, args.params):
        require(path.is_file(), f"Missing file: {path}")
    model = ET.parse(args.sdf).getroot().find("model")
    require(model is not None and model.attrib["name"] == "agv", "Expected model agv")
    urdf = ET.parse(args.urdf).getroot()
    require(urdf.tag == "robot", "robot_state_publisher needs URDF, not SDF")
    sdf_links, sdf_joints = check_topology(model)
    urdf_links, urdf_joints = check_topology(urdf, urdf=True)
    require(set(sdf_links) == set(urdf_links), "SDF/URDF link names differ")
    require(set(sdf_joints) == set(urdf_joints), "SDF/URDF joint names differ")
    for name, joint in urdf_joints.items():
        sdf_joint = sdf_joints[name]
        parent = joint.find("parent").attrib["link"]
        child = joint.find("child").attrib["link"]
        require(sdf_joint.findtext("parent") == parent and sdf_joint.findtext("child") == child,
                f"SDF/URDF joint endpoints differ for {name}")
        pose = sdf_links[child].find("pose")
        require(pose is not None and pose.attrib.get("relative_to") == parent,
                f"Expected {child} pose relative to {parent}")
        sdf_pose = values(pose.text, 6)
        origin = joint.find("origin")
        urdf_pose = values(origin.attrib.get("xyz", "0 0 0"), 3) + values(origin.attrib.get("rpy", "0 0 0"), 3)
        require(all(math.isclose(a, b, abs_tol=1e-6) for a, b in zip(sdf_pose, urdf_pose)),
                f"SDF/URDF transform differs for {name}")
    inertias = check_inertia(sdf_links) + check_inertia(urdf_links, urdf=True)
    meshes = []
    for source, tree in ((args.sdf, model), (args.urdf, urdf)):
        for mesh in tree.findall(".//mesh"):
            uri = mesh.attrib.get("filename") or mesh.findtext("uri")
            require(uri, "Missing mesh URI")
            path = mesh_path(uri, source)
            require(path.is_file() and path.stat().st_size > 0, f"Missing/empty mesh: {path}")
            scale = mesh.attrib.get("scale") or mesh.findtext("scale", "1 1 1")
            require(all(v > 0 for v in values(scale, 3)), f"Invalid mesh scale: {uri}")
            meshes.append(str(path))
    plugins = model.findall("plugin")
    drive = next((p for p in plugins if p.attrib.get("name", "").endswith("::DiffDrive")), None)
    require(drive is not None, "Missing differential drive system")
    require(drive.findtext("left_joint") == "wheel_left_joint" and drive.findtext("right_joint") == "wheel_right_joint", "DiffDrive joint mapping differs")
    radius = float(drive.findtext("wheel_radius"))
    separation = float(drive.findtext("wheel_separation"))
    require(radius > 0 and separation > 2*radius, "Implausible wheel geometry")
    wheel_y = []
    for joint_name in ("wheel_left_joint", "wheel_right_joint"):
        joint = urdf_joints[joint_name]
        wheel_y.append(values(joint.find("origin").attrib["xyz"], 3)[1])
        link = urdf_links[joint.find("child").attrib["link"]]
        cylinder = link.find("collision/geometry/cylinder")
        require(cylinder is not None and math.isclose(float(cylinder.attrib["radius"]), radius, abs_tol=1e-6), "Wheel collision and DiffDrive radius differ")
    require(wheel_y[0] > wheel_y[1] and math.isclose(wheel_y[0]-wheel_y[1], separation, abs_tol=1e-6), "Wheel separation/left-right sign differs from URDF")
    odom = next((p for p in plugins if p.attrib.get("name", "").endswith("::OdometryPublisher")), None)
    require(odom is not None and odom.findtext("odom_topic") == "/odom", "Expected ground-truth /odom publisher")
    require(odom.findtext("robot_base_frame") == "base_footprint", "Odometry base frame differs")
    require(drive.findtext("odom_topic", "") != "/odom" and drive.findtext("tf_topic", "") != "/odom/tf", "DiffDrive must not duplicate primary odometry/TF topics")
    require(model.find(".//sensor[@type='gpu_lidar']") is not None or model.find(".//sensor[@type='gpu_ray']") is not None, "Missing simulated lidar")
    config = yaml.safe_load(args.params.read_text())
    collision_points = collision_xy(urdf)
    for name in ("local_costmap", "global_costmap"):
        costmap = config[name][name]["ros__parameters"]
        footprint = costmap.get("footprint")
        polygon = ast.literal_eval(footprint) if isinstance(footprint, str) else footprint
        require(polygon and len(polygon) >= 3, f"Missing {name} polygon footprint")
        require(all(inside_polygon(p, polygon) for p in collision_points), f"{name} footprint does not cover robot collision bounds")
        require(costmap.get("robot_base_frame") == "base_footprint", f"{name} base frame differs")
    return {"status": "passed", "mode": "static", "links": len(sdf_links), "joints": len(sdf_joints), "inertias_checked": inertias,
            "unique_meshes": len(set(meshes)), "wheel_radius_m": radius, "wheel_separation_m": separation,
            "scope": "asset consistency; no runtime, navigation or 5G claim"}


def yaw(orientation):
    return math.atan2(2*(orientation.w*orientation.z + orientation.x*orientation.y),
                      1-2*(orientation.y**2 + orientation.z**2))


def angle_delta(a, b):
    return math.atan2(math.sin(a-b), math.cos(a-b))


def runtime_check(args):
    import rclpy
    from geometry_msgs.msg import Twist
    from nav_msgs.msg import Odometry
    from rosgraph_msgs.msg import Clock
    from sensor_msgs.msg import Imu, JointState, LaserScan
    from rclpy.duration import Duration
    from rclpy.qos import qos_profile_sensor_data
    from rclpy.time import Time
    from tf2_ros import Buffer, TransformListener

    rclpy.init(args=[])
    node = rclpy.create_node("agv_runtime_validation")
    samples = {key: [] for key in ("odom", "scan", "imu", "joints", "clock")}
    def record(key, message):
        samples[key].append((time.monotonic(), message))
        if len(samples[key]) > 2000:
            del samples[key][:1000]
    subscriptions = [
        node.create_subscription(Odometry, "/odom", lambda m: record("odom", m), qos_profile_sensor_data),
        node.create_subscription(LaserScan, "/scan", lambda m: record("scan", m), qos_profile_sensor_data),
        node.create_subscription(Imu, "/imu", lambda m: record("imu", m), qos_profile_sensor_data),
        node.create_subscription(JointState, "/joint_states", lambda m: record("joints", m), qos_profile_sensor_data),
        node.create_subscription(Clock, "/clock", lambda m: record("clock", m), qos_profile_sensor_data),
    ]
    publisher = node.create_publisher(Twist, "/cmd_vel", 10)
    buffer = Buffer(cache_time=Duration(seconds=30))
    listener = TransformListener(buffer, node)
    def spin(seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            rclpy.spin_once(node, timeout_sec=min(0.05, max(0, end-time.monotonic())))
    def command(linear=0.0, angular=0.0, seconds=0.6):
        message = Twist()
        message.linear.x, message.angular.z = float(linear), float(angular)
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            publisher.publish(message)
            spin(0.05)
    def pose():
        p = samples["odom"][-1][1].pose.pose
        return p.position.x, p.position.y, yaw(p.orientation)
    try:
        deadline = time.monotonic() + args.timeout
        while time.monotonic() < deadline and not all(samples.values()):
            spin(0.1)
        require(all(samples.values()), "Missing runtime topics: " + ", ".join(k for k, v in samples.items() if not v))
        require(publisher.get_subscription_count() > 0, "/cmd_vel bridge is not subscribed")
        command(seconds=1.0)
        clock_start = samples["clock"][-1][1].clock
        spin(0.5)
        clock_end = samples["clock"][-1][1].clock
        require((clock_end.sec, clock_end.nanosec) > (clock_start.sec, clock_start.nanosec), "Simulation clock is paused")
        scan = samples["scan"][-1][1]
        require(len(scan.ranges) >= 90 and scan.angle_max-scan.angle_min >= 3.0, "Lidar scan angular coverage/count is insufficient")
        require(any(math.isfinite(v) and scan.range_min <= v <= scan.range_max for v in scan.ranges), "No finite lidar returns; isolated test world needs walls")
        require({"wheel_left_joint", "wheel_right_joint"} <= set(samples["joints"][-1][1].name), "Missing wheel joint states")
        imu = samples["imu"][-1][1]
        require(all(math.isfinite(value) for vector in (imu.angular_velocity, imu.linear_acceleration)
                    for value in (vector.x, vector.y, vector.z)), "Nonfinite IMU readings")
        for target, source in (("odom", "base_footprint"), ("base_footprint", "base_link"),
                               ("base_footprint", scan.header.frame_id), ("base_footprint", imu.header.frame_id)):
            require(buffer.can_transform(target, source, Time()), f"Missing TF {target} <- {source}")
        odom = samples["odom"][-1][1]
        require(odom.header.frame_id == "odom" and odom.child_frame_id == "base_footprint", "Odometry frame identifiers differ")
        def check_upright():
            q = samples["odom"][-1][1].pose.pose.orientation
            require(abs(q.x*q.x + q.y*q.y + q.z*q.z + q.w*q.w - 1) < 0.02,
                    "Odometry orientation quaternion is not normalized")
            roll = math.atan2(2*(q.w*q.x + q.y*q.z), 1-2*(q.x*q.x + q.y*q.y))
            pitch = math.asin(max(-1, min(1, 2*(q.w*q.y-q.z*q.x))))
            require(abs(roll) < 0.15 and abs(pitch) < 0.15,
                    f"Robot is tilted: roll={roll:.4f}, pitch={pitch:.4f} rad")
        check_upright()
        stages = []
        for name, linear, angular in (("forward", 0.15, 0), ("reverse", -0.15, 0), ("left", 0, 0.25), ("right", 0, -0.25)):
            before = pose()
            begin = time.monotonic()
            command(linear, angular, args.motion_seconds)
            command(seconds=0.7)
            after = pose()
            check_upright()
            require(samples["odom"][-1][0] > begin, f"No odometry during {name}")
            dx, dy = after[0]-before[0], after[1]-before[1]
            longitudinal = dx*math.cos(before[2]) + dy*math.sin(before[2])
            heading = angle_delta(after[2], before[2])
            if linear:
                require(longitudinal * (1 if linear > 0 else -1) > 0.08, f"{name} failed: signed displacement {longitudinal:.4f} m")
                require(abs(heading) < 0.25, f"Unexpected rotation during {name}: {heading:.4f} rad")
            else:
                require(heading * (1 if angular > 0 else -1) > 0.12, f"{name} failed: heading change {heading:.4f} rad")
                require(math.hypot(dx, dy) < 0.20, f"Unexpected translation during {name}")
            stages.append({"stage": name, "distance_m": round(longitudinal, 5), "yaw_delta_rad": round(heading, 5)})
        command(seconds=1.0)
        before = pose()
        command(seconds=0.8)
        after = pose()
        require(math.hypot(after[0]-before[0], after[1]-before[1]) < 0.03 and abs(angle_delta(after[2], before[2])) < 0.05, "Robot did not stop")
        return {"status": "passed", "mode": "runtime", "stages": stages, "topic_counts": {k: len(v) for k, v in samples.items()},
                "laser_frame": scan.header.frame_id, "imu_frame": imu.header.frame_id,
                "checks": ["forward", "reverse", "left", "right", "stop", "upright", "odometry", "laser", "imu", "joint_states", "clock", "TF"],
                "scope": "isolated differential-drive and ROS bridge test; not Nav2 or 5G end-to-end"}
    finally:
        try:
            command(seconds=0.3)
        finally:
            node.destroy_node()
            rclpy.shutdown()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mode", choices=("static", "runtime"))
    parser.add_argument("--sdf", type=Path, default=DEFAULT_SDF)
    parser.add_argument("--urdf", type=Path, default=DEFAULT_URDF)
    parser.add_argument("--params", type=Path, default=DEFAULT_PARAMS)
    parser.add_argument("--timeout", type=float, default=35)
    parser.add_argument("--motion-seconds", type=float, default=2.5)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        result = static_check(args) if args.mode == "static" else runtime_check(args)
        code = 0
    except Exception as error:
        result = {"status": "failed", "mode": args.mode, "error": f"{type(error).__name__}: {error}"}
        code = 1
    rendered = json.dumps(result, indent=2, ensure_ascii=False)
    print(rendered)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
