#!/usr/bin/env python3
"""Recheck AGV motion and Nav2 using only existing local Docker images.

Creates disposable containers with random names and isolated network/IPC
namespaces. Source files are mounted read-only; reports use a fresh writable
subdirectory. Existing RoboSim5G containers are never started or stopped.
No image is pulled or built. Docker must be accessible on its local Unix socket.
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
import uuid


ROOT = Path(__file__).resolve().parents[2]
LABEL = "robosim5g.agv-check"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--report-dir", type=Path,
                        help="Parent directory for a fresh run directory; defaults to a temporary directory")
    parser.add_argument("--simulation-image", default="simulation:agv")
    parser.add_argument("--ue-image", default="ue_amr:agv")
    args = parser.parse_args()
    token = uuid.uuid4().hex
    run_name = f"agv-check-{token[:12]}"
    base = args.report_dir.resolve() if args.report_dir else Path(tempfile.gettempdir())
    report_dir = base / run_name
    result = {"status": "failed", "report_dir": str(report_dir), "motion": None, "navigation": None,
              "scope": "isolated Fortress/ROS bridge/Nav2 validation; does not exercise the 5G core or radio path"}
    owned = []
    ue_process = None
    streams = []
    started = time.monotonic()
    env = os.environ.copy()
    for name in ("DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_TLS", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH"):
        env.pop(name, None)
    docker = [shutil.which("docker") or "docker", "--host=unix:///var/run/docker.sock"]

    def command(arguments, *, check=True, timeout=30):
        completed = subprocess.run(docker + arguments, env=env, text=True, capture_output=True, timeout=timeout)
        if check and completed.returncode:
            raise RuntimeError(f"Docker {arguments[0]} failed: {completed.stderr.strip() or completed.stdout.strip()}")
        return completed

    def owned_container(container):
        state = command(["inspect", "--format", '{{index .Config.Labels "' + LABEL + '"}}', container], check=False)
        return state.returncode == 0 and state.stdout.strip() == token

    def read_json(path):
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text())
        except json.JSONDecodeError:
            return None  # A writer may still be completing this report.

    def stop_owned(container):
        if not owned_container(container):
            return
        stopped = command(["stop", "--time", "10", container], check=False, timeout=20)
        if stopped.returncode:
            # --rm can delete a just-finished container between inspect and stop.
            if owned_container(container):
                raise RuntimeError(f"Could not stop temporary container {container}: {stopped.stderr.strip()}")

    def interrupted(signum, frame):
        raise KeyboardInterrupt(f"Received signal {signum}")

    old_sigterm = signal.signal(signal.SIGTERM, interrupted)
    try:
        if shutil.which("docker") is None:
            raise RuntimeError("Docker CLI is not installed")
        if "," in str(ROOT) or "," in str(report_dir):
            raise ValueError("Docker --mount paths must not contain commas")
        command(["info", "--format", "{{.ServerVersion}}"])
        for image in (args.simulation_image, args.ue_image):
            command(["image", "inspect", image, "--format", "{{.Id}}"])
        report_dir.mkdir(parents=True, exist_ok=False)
        # Only these newly created directories hold disposable test output.
        # They are writable by Docker daemons with a remapped container UID.
        report_dir.chmod(0o777)
        for name in ("motion", "navigation"):
            directory = report_dir / name
            directory.mkdir(mode=0o777)
            directory.chmod(0o777)
        mounts = ["--mount", f"type=bind,src={ROOT},dst=/workspace/robosim5g,readonly",
                  "--mount", f"type=bind,src={report_dir},dst=/reports"]
        sim_name, ue_name = f"{run_name}-sim", f"{run_name}-nav"
        sim_script = (
            "exec > /reports/simulation-container.log 2>&1; "
            "source /opt/ros/humble/setup.bash && exec /usr/bin/python3 "
            "/workspace/robosim5g/tools/agv/run_smoke.py "
            "--report-dir /reports/motion --hold-seconds 300"
        )
        # Record the random, labelled name before starting: interruption after
        # daemon creation but before receiving its ID must still be cleanable.
        owned.append(sim_name)
        created = command(["run", "--detach", "--rm", "--pull", "never", "--name", sim_name,
                           "--label", f"{LABEL}={token}", "--network", "none", "--ipc", "shareable",
                           *mounts, "--entrypoint", "/bin/bash", args.simulation_image, "-lc", sim_script])
        sim_id = created.stdout.strip()
        if not sim_id:
            raise RuntimeError("Docker did not return the temporary simulation container ID")
        deadline = time.monotonic() + 120
        while True:
            result["motion"] = read_json(report_dir / "motion/runtime.json")
            ready = read_json(report_dir / "motion/ready.json")
            if ready and ready.get("status") == "ready":
                break
            if result["motion"] and result["motion"].get("status") == "failed":
                raise RuntimeError(f"Motion validation failed: {result['motion'].get('error')}")
            state = command(["inspect", "--format", "{{.State.Running}}", sim_id], check=False)
            if state.returncode or state.stdout.strip() != "true":
                raise RuntimeError("Temporary simulation exited before readiness; inspect motion logs")
            if time.monotonic() >= deadline:
                raise TimeoutError("No motion/TF/sensor readiness report within 120 seconds")
            time.sleep(0.25)
        if not result["motion"] or result["motion"].get("status") != "passed":
            raise RuntimeError("Simulation readiness did not include a passing motion report")
        nav_script = (
            "source /opt/ros/humble/setup.bash && exec /usr/bin/python3 "
            "/workspace/robosim5g/tools/agv/run_nav_smoke.py --report-dir /reports/navigation "
            "--require-auto-initial-pose"
        )
        nav_stream = (report_dir / "navigation-container.log").open("w")
        streams.append(nav_stream)
        owned.append(ue_name)
        ue_process = subprocess.Popen(docker + [
            "run", "--rm", "--pull", "never", "--name", ue_name, "--label", f"{LABEL}={token}",
            "--network", f"container:{sim_id}", "--ipc", f"container:{sim_id}",
            *mounts, "--entrypoint", "/bin/bash", args.ue_image, "-lc", nav_script,
        ], env=env, stdout=nav_stream, stderr=subprocess.STDOUT)
        nav_code = ue_process.wait(timeout=220)
        result["navigation"] = read_json(report_dir / "navigation/navigation.json")
        if nav_code or not result["navigation"] or result["navigation"].get("status") != "passed":
            error = (result["navigation"] or {}).get("error", f"container exit code {nav_code}; inspect navigation-container.log")
            raise RuntimeError(f"Navigation validation failed: {error}")
        result["status"] = "passed"
    except (Exception, KeyboardInterrupt) as error:
        result["error"] = f"{type(error).__name__}: {error}"
    finally:
        cleanup_errors = []
        for container in reversed(owned):
            try:
                if container.endswith("-sim") and owned_container(container):
                    logs = command(["logs", container], check=False)
                    (report_dir / "simulation-docker.log").write_text(logs.stdout + logs.stderr)
                stop_owned(container)
            except Exception as error:
                cleanup_errors.append(str(error))
        if ue_process is not None:
            try:
                ue_process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                ue_process.terminate()
                ue_process.wait(timeout=5)
        for stream in streams:
            stream.close()
        signal.signal(signal.SIGTERM, old_sigterm)
        result["motion"] = read_json(report_dir / "motion/runtime.json") or result["motion"]
        result["navigation"] = read_json(report_dir / "navigation/navigation.json") or result["navigation"]
        result["elapsed_wall_seconds"] = round(time.monotonic() - started, 3)
        if cleanup_errors:
            result["status"] = "failed"
            result["cleanup_errors"] = cleanup_errors
        rendered = json.dumps(result, indent=2, ensure_ascii=False)
        if report_dir.exists():
            (report_dir / "result.json").write_text(rendered + "\n")
        print(rendered)
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    sys.exit(main())
