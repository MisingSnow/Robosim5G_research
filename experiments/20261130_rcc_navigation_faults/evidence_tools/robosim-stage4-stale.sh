#!/usr/bin/env bash
set -euo pipefail

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
image_id=$(docker image inspect --format '{{.Id}}' "${1:-ue_amr:latest}")
docker run --pull never --rm --network none \
    -e ROS_DOMAIN_ID=219 -e ROS_LOCALHOST_ONLY=1 \
    -e ROBOSIM_TEST_IMAGE_ID="$image_id" \
    -v "$script_dir/robosim-stage4-stale.py:/stage4/stale.py:ro" \
    --entrypoint /bin/bash "$image_id" -c '
        source /opt/ros/humble/setup.bash
        source /app/robot_logic/install/setup.bash
        unset ROS_DISCOVERY_SERVER FASTRTPS_DEFAULT_PROFILES_FILE
        exec python3 /stage4/stale.py
    '
