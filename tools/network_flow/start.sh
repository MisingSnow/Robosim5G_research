#!/usr/bin/env bash
set -euo pipefail
agv_flow_tools="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$agv_flow_tools/launch.py" "$@"
