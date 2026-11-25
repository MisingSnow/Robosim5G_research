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
