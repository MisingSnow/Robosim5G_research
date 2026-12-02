#!/usr/bin/env bash
set -euo pipefail

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
image_id=$(docker image inspect --format '{{.Id}}' "${1:-rcc:latest}")
docker run --pull never --rm --network none \
    -e ROS_DOMAIN_ID=222 -e ROS_LOCALHOST_ONLY=1 \
    -e ROBOSIM_TEST_IMAGE_ID="$image_id" \
    -v "$script_dir/robosim-stage4-rcc-inputs.py:/stage4/inputs.py:ro" \
    --entrypoint /bin/bash "$image_id" -c '
        source /opt/ros/humble/setup.bash
        source /app/rviz_rcc/install/setup.bash
        unset ROS_DISCOVERY_SERVER FASTRTPS_DEFAULT_PROFILES_FILE
        exec python3 /stage4/inputs.py
    '
