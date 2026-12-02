#!/usr/bin/env bash
# Shared by both launch paths; fail before stopping an existing application.
export GPU_RUNTIME=${GPU_RUNTIME:-runc}

check_gpu_runtime() {
    local available
    if ! available=$(docker info --format '{{range $name, $runtime := .Runtimes}}{{println $name}}{{end}}'); then
        echo "ERROR: Cannot query Docker runtimes; no application was started or stopped." >&2
        return 1
    fi
    if ! grep -Fxq -- "$GPU_RUNTIME" <<< "$available"; then
        echo "ERROR: Docker runtime '$GPU_RUNTIME' is unavailable. No application was started or stopped." >&2
        echo "For this machine use GPU_RUNTIME=runc; available runtimes:" >&2
        printf '%s\n' "$available" >&2
        return 1
    fi
}

check_slam_location() {
    case "${SLAM_LOCATION:-ue}" in
        ue) return 0 ;;
        rcc) ;;
        *)
            echo "ERROR: SLAM_LOCATION must be ue or rcc." >&2
            return 1
            ;;
    esac
    if [[ "${ROBOT_APP:-navigation}" != mapping ]]; then
        echo "ERROR: SLAM_LOCATION=rcc requires ROBOT_APP=mapping." >&2
        return 1
    fi

    # A pre-offload UE image would still publish map -> odom alongside RCC SLAM.
    local image capability
    for image in ue_amr:latest rcc:latest; do
        if ! capability=$(docker image inspect --format '{{index .Config.Labels "org.robosim5g.slam-location-selector"}}' "$image") ||
           [[ "$capability" != 1 ]]; then
            echo "ERROR: $image does not support SLAM_LOCATION. Rebuild the images before starting RCC mapping." >&2
            echo "For existing RoboSim5G images: python3 tools/agv/rebuild_cached_images.py --activate" >&2
            return 1
        fi
    done
}

check_navigation_location() {
    export NAV_LOCATION=${NAV_LOCATION:-ue}
    case "$NAV_LOCATION" in
        ue) export NAV_LINK=${NAV_LINK:-5g} ;;
        rcc) export NAV_LINK=${NAV_LINK:-direct} ;;
        *) echo "ERROR: NAV_LOCATION must be ue or rcc." >&2; return 1 ;;
    esac

    if [[ "$NAV_LOCATION" == ue && "$NAV_LINK" == 5g ]]; then
        return 0
    fi
    if [[ "$NAV_LOCATION" != rcc || ( "$NAV_LINK" != direct && "$NAV_LINK" != 5g ) ||
          "${ROBOT_APP:-navigation}" != navigation || "${CORE_NETWORK:-oai}" != oai ||
          "${ROBOT_MODEL:-agv}" != agv ]]; then
        echo "ERROR: RCC navigation requires ROBOT_APP=navigation, CORE_NETWORK=oai, ROBOT_MODEL=agv and NAV_LINK=direct or 5g. UE navigation uses NAV_LINK=5g." >&2
        return 1
    fi

    local image capability
    for image in ue_amr:latest rcc:latest; do
        if ! capability=$(docker image inspect --format '{{index .Config.Labels "org.robosim5g.nav-location-selector"}}' "$image") ||
           [[ "$capability" != 1 ]]; then
            echo "ERROR: $image lacks RCC navigation support. Rebuild with python3 tools/agv/rebuild_cached_images.py --activate." >&2
            return 1
        fi
    done

    if [[ -n "${MAP_FILE:-}" ]]; then
        if [[ "$MAP_FILE" != /maps/* ]]; then
            echo "ERROR: Use a default map or a saved RCC navigation map under /maps/." >&2
            return 1
        fi
        docker run --rm --network none --entrypoint python3 -v "$DEMO_DIR/maps:/maps:ro" rcc:latest -c '
from pathlib import Path
import sys

import yaml

path = Path(sys.argv[1])
try:
    image = path.parent / yaml.safe_load(path.read_text())["image"]
    if not image.is_file() or not image.stat().st_size:
        raise ValueError(f"Missing or empty occupancy image {image}")
except (OSError, TypeError, KeyError, ValueError, yaml.YAMLError) as error:
    raise SystemExit(f"ERROR: Cannot load navigation map {path}: {error}")
' "$MAP_FILE"
    fi
}
