#!/bin/bash

export PYTHONUNBUFFERED=1
READY_TIMEOUT=${NAV2_READY_TIMEOUT:-120}
if ! [[ "$READY_TIMEOUT" =~ ^[1-9][0-9]*$ ]]; then
  READY_TIMEOUT=120
fi
READY_DEADLINE=$((SECONDS + READY_TIMEOUT))

# Keep RViz available for diagnostics and setting the initial pose.
check_deadline() {
  if (( SECONDS >= READY_DEADLINE )); then
    echo "[WARN] Application readiness timeout. RViz remains open for diagnostics."
    exit 0
  fi
}

echo "Starting bounded readiness check (${READY_TIMEOUT}s plus one probe)..."

if [[ "${ROBOT_APP:-navigation}" == mapping ]]; then
  echo "Mapping mode: waiting for a live SLAM map; AMCL/Nav2 are intentionally not started."
  until timeout 10 ros2 topic echo /map nav_msgs/msg/OccupancyGrid --once --field info \
      --qos-reliability reliable --qos-durability transient_local >/dev/null 2>&1; do
    check_deadline
    sleep 2
  done
  until timeout 10 ros2 run tf2_ros tf2_echo map base_footprint 2>/dev/null | grep -q "Rotation"; do
    check_deadline
    sleep 2
  done
  echo "MAPPING READY: RCC received /map and map -> base_footprint. Use ./mapping.sh teleop to explore."
  exec "$@"
  exit 0
fi

# 1. Wait for Lifecycle Manager
until timeout 10 ros2 service call /lifecycle_manager_navigation/is_active std_srvs/srv/Trigger {} 2>/dev/null | grep -q "success=True"; do
  check_deadline
  echo "Waiting for Nav2 Lifecycle Manager..."
  sleep 2
done

# 2. Wait for Global Costmap to start streaming
# Explicit type and --once avoid an indefinitely running frequency monitor.
echo "Nav2 Active. Waiting for Global Costmap to publish..."
until timeout 10 ros2 topic echo /global_costmap/costmap nav_msgs/msg/OccupancyGrid --no-daemon --once --field header >/dev/null 2>&1; do
  check_deadline
  echo "Costmap not streaming yet..."
  sleep 2
done

# 3. Wait for Local Costmap to start streaming
# The controller server needs this to be ready
echo "Global Costmap detected. Waiting for Local Costmap to publish..."
until timeout 10 ros2 topic echo /local_costmap/costmap nav_msgs/msg/OccupancyGrid --no-daemon --once --field header >/dev/null 2>&1; do
  check_deadline
  echo "Local costmap not streaming yet..."
  sleep 2
done

# 4. Check if Transform Tree (TF) is valid
# This ensures AMCL/Localization has actually linked the robot to the map.
echo "Local Costmap detected. Waiting for Map -> Base Link transform..."
until timeout 10 ros2 run tf2_ros tf2_echo map base_link 2>/dev/null | grep -q "Rotation"; do
  check_deadline
  echo "Localization not settled..."
  sleep 2
done

# 5. Wait for the Navigate to Pose action server to be available
echo "Localization ready. Waiting for Navigate to Pose action server..."
nav_action_ready() {
  timeout 10 python3 - <<'PY'
import rclpy
from nav2_msgs.action import NavigateToPose
from rclpy.action import ActionClient

rclpy.init()
node = rclpy.create_node('rcc_navigation_readiness')
client = ActionClient(node, NavigateToPose, '/navigate_to_pose')
try:
    ready = client.wait_for_server(timeout_sec=7.0)
finally:
    client.destroy()
    node.destroy_node()
    rclpy.shutdown()
raise SystemExit(0 if ready else 1)
PY
}
until nav_action_ready 2>/dev/null; do
  check_deadline
  echo "Navigate to Pose action server not available yet..."
  sleep 2
done

# 6. Give controller server a moment to fully initialize after action server appears
# This allows the controller to process initial costmap data and warm up
echo "Action server available. Allowing controller server to warm up..."
sleep 3

echo "ROBOT IS FULLY READY. RViz is available."
exec "$@"
