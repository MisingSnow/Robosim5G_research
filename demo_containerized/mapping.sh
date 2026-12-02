#!/usr/bin/env bash
# Start manual SLAM, drive from RCC, save the map, or navigate on it.
set -euo pipefail
DEMO_DIR=$(cd -- "$(dirname -- "$0")" && pwd)
UE_CONTAINER=${NAME_ROBOT_1:-ue_turtlebot}
GNB_CONTAINER=${MAPPING_GNB_CONTAINER:-oai-gNB1}
MAPS_DIR="$DEMO_DIR/maps"
source "$DEMO_DIR/check_runtime.sh"

usage() {
    cat <<'HELP'
Usage: ./mapping.sh start [ue|rcc] | fast | precise | perf | teleop [--speed MPS] [--turn RADPS] | status | save NAME | navigation [NAME]
  start [ue|rcc]     Run SLAM on UE (default) or RCC, with mapping RViz on RCC.
  fast               Set the running AGV mapping world's physics step to 4 ms.
  precise            Restore the running AGV mapping world's original 1 ms step.
  perf               Read-only 15 wall-second speed / scan / map observation.
  teleop             Hold W/S/A/D to move; release to stop, SPACE to stop, Q to quit.
                     Defaults: --speed 0.20 --turn 0.35; limits: 0.20 m/s, 0.50 rad/s.
  status             Show mode, map metadata and actual lidar range health at RCC.
  save NAME          Save /map at RCC to maps/NAME.yaml and maps/NAME.pgm.
  navigation [NAME]  Start UE navigation by default; use saved NAME if supplied.
                     NAV_LOCATION=rcc selects AGV RCC navigation. NAV_LINK=direct
                     uses Docker/IP (default at RCC), NAV_LINK=5g uses OAI 5G.
Optional environment: CORE_NETWORK=oai ROBOT_MODEL=agv GPU_RUNTIME=runc
Start/navigation restart the app and radio; local OAI sessions are reset too.
Save your map first. RESET_5G_SESSION=0 preserves the local OAI session services.
Fast/precise do not restart SLAM or radio; rerun after starting a new session.
Keep optional raw PointCloud2 displays off at RCC to avoid flooding the 5G link.
HELP
}

valid_name() {
    if [[ ! "$1" =~ ^[A-Za-z0-9][A-Za-z0-9_.-]*$ ]]; then
        echo "Use a map basename containing only letters, digits, _, -, ." >&2
        exit 2
    fi
}

require_mapping() {
    for target in "$UE_CONTAINER" rcc; do
        if ! docker exec "$target" sh -c 'test "$ROBOT_APP" = mapping'; then
            echo "$target is not in mapping mode. Run ./mapping.sh start first." >&2
            exit 2
        fi
    done
}

ros_rcc() {
    docker exec rcc bash -c '
        set -e
        source /opt/ros/humble/setup.bash
        source /app/rviz_rcc/install/setup.bash
        export RMW_IMPLEMENTATION=rmw_fastrtps_cpp ROS_LOCALHOST_ONLY=0
        export ROS_DISCOVERY_SERVER=192.168.70.159:11811
        export FASTRTPS_DEFAULT_PROFILES_FILE=/app/dds.xml
        exec "$@"
    ' mapping_rcc "$@"
}

ros_ue() {
    docker exec "$UE_CONTAINER" bash -c '
        set -e
        source /opt/ros/humble/setup.bash
        source /app/robot_logic/install/setup.bash
        export RMW_IMPLEMENTATION=rmw_fastrtps_cpp ROS_LOCALHOST_ONLY=0
        export ROS_DISCOVERY_SERVER=192.168.70.159:11811
        export FASTRTPS_DEFAULT_PROFILES_FILE=/app/dds.xml
        exec "$@"
    ' mapping_ue "$@"
}

set_mapping_step() {
    require_mapping
    if ! docker exec simulation sh -c 'test "$ROBOT_APP" = mapping && test "$ROBOT_MODEL" = agv'; then
        echo "Physics presets are for the running AGV mapping application only." >&2
        exit 2
    fi
    local result
    result=$(docker exec simulation timeout 12s ign service \
        -s /world/empty/set_physics \
        --reqtype ignition.msgs.Physics --reptype ignition.msgs.Boolean \
        --timeout 8000 --req "max_step_size: $1 real_time_factor: 1.0")
    printf '%s\n' "$result"
    if [[ ! "$result" =~ data:[[:space:]]*true ]]; then
        echo "Gazebo did not acknowledge the physics update." >&2
        exit 1
    fi
    echo "Gazebo accepted max_step_size=$1 s. SLAM and radio were not restarted."
    echo "This lasts until the world is recreated; repeat the preset after a new start."
    echo "Keep all optional raw PointCloud2 displays disabled at RCC; use 'mapping.sh perf' to measure actual speed."
}

restart_application() {
    check_gpu_runtime
    check_slam_location
    check_navigation_location
    # The demo gNB can retain an old RFsim/NGAP context when only UE is recreated.
    # Stop the current app and RAN together; the existing Gazebo plugins start them
    # again with the selected mode. Saved maps and subscriber database persist.
    local target
    local -a running=()
    for target in simulation "$UE_CONTAINER" rcc "$GNB_CONTAINER"; do
        if [[ "$(docker inspect --format '{{.State.Running}}' "$target" 2>/dev/null || true)" == true ]]; then
            running+=("$target")
        fi
    done
    if (( ${#running[@]} )); then
        echo "Restarting demo application and radio session: ${running[*]}"
        docker stop --time 10 "${running[@]}"
        if [[ "${CORE_NETWORK:-oai}" == oai && "${RESET_5G_SESSION:-1}" == 1 ]]; then
            local -a session_services=()
            for target in oai-upf oai-smf oai-amf; do
                if [[ "$(docker inspect --format '{{.State.Running}}' "$target" 2>/dev/null || true)" == true ]]; then
                    session_services+=("$target")
                fi
            done
            if (( ${#session_services[@]} )); then
                echo "Resetting single-UE OAI session state: ${session_services[*]}"
                # Clear PFCP / PDU / NGAP state together before establishing
                # a new radio session in this single-UE demo.
                docker stop --time 10 "${session_services[@]}"
                docker start "${session_services[@]}"
            fi
        fi
    fi
}

case "${1:-help}" in
    start)
        [[ $# -le 2 ]] || { usage; exit 2; }
        export ROBOT_APP=mapping
        export SLAM_LOCATION=${2:-${SLAM_LOCATION:-ue}}
        export NAV_LOCATION=ue NAV_LINK=5g
        unset MAP_FILE
        restart_application
        exec "$DEMO_DIR/launch.sh"
        ;;
    fast)
        [[ $# == 1 ]] || { usage; exit 2; }
        set_mapping_step 0.004
        ;;
    precise)
        [[ $# == 1 ]] || { usage; exit 2; }
        set_mapping_step 0.001
        ;;
    perf)
        [[ $# == 1 ]] || { usage; exit 2; }
        require_mapping
        # Observe on the SLAM host so the probe doesn't pull RCC maps back to UE.
        observer="$UE_CONTAINER"
        ros_observer=ros_ue
        if [[ "$(docker exec rcc printenv SLAM_LOCATION)" == rcc ]]; then
            observer=rcc
            ros_observer=ros_rcc
        fi
        docker cp "$DEMO_DIR/../tools/agv/observe_mapping_speed.py" \
            "$observer:/tmp/robosim_observe_mapping_speed.py"
        "$ros_observer" python3 /tmp/robosim_observe_mapping_speed.py --seconds 15
        ;;
    teleop)
        require_mapping
        shift
        exec docker exec -it rcc bash -c '
            set -e
            source /opt/ros/humble/setup.bash
            source /app/rviz_rcc/install/setup.bash
            export RMW_IMPLEMENTATION=rmw_fastrtps_cpp ROS_LOCALHOST_ONLY=0
            export ROS_DISCOVERY_SERVER=192.168.70.159:11811
            export FASTRTPS_DEFAULT_PROFILES_FILE=/app/dds.xml
            # Explicit defaults also work with an already-running RCC image.
            # User arguments follow defaults so argparse can override them.
            exec ros2 run rviz_launch mapping_teleop --speed 0.20 --turn 0.35 "$@"
        ' mapping_teleop "$@"
        ;;
    status)
        docker exec "$UE_CONTAINER" sh -c 'printf "UE application: %s\n" "$ROBOT_APP"; ip route get 192.168.70.151 from 10.0.0.2'
        docker exec rcc sh -c '
            printf "RCC application: %s\n" "$ROBOT_APP"
            if [ "$ROBOT_APP" = mapping ]; then
                printf "Configured SLAM location: %s\n" "${SLAM_LOCATION:-ue}"
            fi
        '
        ros_rcc timeout 20s ros2 topic echo /map nav_msgs/msg/OccupancyGrid \
            --once --field info --qos-reliability reliable --qos-durability transient_local
        ros_rcc python3 -c '
import math, time
import rclpy
from sensor_msgs.msg import LaserScan
from rclpy.qos import qos_profile_sensor_data
rclpy.init(args=[])
node = rclpy.create_node("mapping_scan_health")
samples = []
subscription = node.create_subscription(LaserScan, "/scan", samples.append, qos_profile_sensor_data)
deadline = time.monotonic() + 10
while len(samples) < 5 and time.monotonic() < deadline:
    rclpy.spin_once(node, timeout_sec=0.1)
valid = [sum(math.isfinite(v) and m.range_min <= v <= m.range_max for v in m.ranges) for m in samples]
healthy = bool(valid) and max(valid) > 0
if samples:
    m = samples[-1]
    too_close = sum(v == -math.inf for v in m.ranges)
    no_return = sum(v == math.inf for v in m.ranges)
    print(f"Lidar frames={len(samples)}, valid rays min/max={min(valid)}/{max(valid)} of {len(m.ranges)}, latest -inf={too_close}, +inf={no_return}")
else:
    print("No /scan messages received within 10 wall seconds.")
if not healthy:
    print("ERROR: no usable lidar ranges. A visible map or RViz Status=Ok alone does not prove mapping is healthy.")
node.destroy_node()
rclpy.shutdown()
raise SystemExit(0 if healthy else 1)
'
        if docker exec "$UE_CONTAINER" sh -c 'test "$ROBOT_APP" = mapping && test "$ROBOT_MODEL" = agv'; then
            printf 'UE /rslidar_points height (16 rows expected):\n'
            ros_ue timeout 20s ros2 topic echo /rslidar_points sensor_msgs/msg/PointCloud2 \
                --once --field height --qos-reliability best_effort --qos-durability volatile
        fi
        ;;
    save)
        [[ $# == 2 ]] || { usage; exit 2; }
        valid_name "$2"
        require_mapping
        mkdir -p "$MAPS_DIR"
        for extension in yaml pgm png; do
            if [[ -e "$MAPS_DIR/$2.$extension" ]]; then
                echo "Map already exists: $MAPS_DIR/$2.$extension. Choose a new name." >&2
                exit 2
            fi
        done
        # /map is available at RCC in both placements.
        # PGM unknown pixels are 205/255; free_thresh=0.196 keeps them unknown when reloaded.
        ros_rcc ros2 run nav2_map_server map_saver_cli -f "/maps/$2" \
            --ros-args -p use_sim_time:=true -p save_map_timeout:=30.0 \
            -p map_subscribe_transient_local:=true \
            -p free_thresh_default:=0.196 -p occupied_thresh_default:=0.65
        test -s "$MAPS_DIR/$2.yaml"
        test -s "$MAPS_DIR/$2.pgm"
        echo "Saved navigation map: $MAPS_DIR/$2.yaml and $MAPS_DIR/$2.pgm"
        ;;
    navigation)
        [[ $# -le 2 ]] || { usage; exit 2; }
        export ROBOT_APP=navigation
        export SLAM_LOCATION=ue
        unset MAP_FILE
        if [[ $# == 2 ]]; then
            valid_name "$2"
            test -s "$MAPS_DIR/$2.yaml" || { echo "Missing $MAPS_DIR/$2.yaml" >&2; exit 2; }
            export MAP_FILE="/maps/$2.yaml"
        fi
        restart_application
        exec "$DEMO_DIR/launch.sh"
        ;;
    help|-h|--help)
        usage
        ;;
    *) usage; exit 2 ;;
esac
