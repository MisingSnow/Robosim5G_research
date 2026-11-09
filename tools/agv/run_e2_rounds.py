#!/usr/bin/env python3
"""Collect authorized E2 repeats without restarting application containers.

Only new probe processes and temporary capture helpers are started. Helpers use
the target network namespace and the host tcpdump with read-only library binds.
Their pcap stdout is written by this host process, so sudo and host write binds
are unnecessary. Requires an existing local Docker image; never pulls/builds.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import signal
import subprocess
import sys
import time
import uuid


ROOT = Path(__file__).resolve().parents[2]
DOCKER = ["docker", "--host=unix:///var/run/docker.sock"]
ENV = os.environ.copy()
for key in ("DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_TLS", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH"):
    ENV.pop(key, None)


def call(args, check=True, timeout=30):
    return subprocess.run(DOCKER + list(args), env=ENV, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          check=check, timeout=timeout)


def announce(**data):
    print(json.dumps({"wall_time": time.time(), **data}, ensure_ascii=False), flush=True)


def save_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def tcpdump_mounts():
    paths = {"/usr/bin/tcpdump"}
    ldd = subprocess.run(["ldd", "/usr/bin/tcpdump"], capture_output=True, text=True, check=True)
    for line in ldd.stdout.splitlines():
        paths.update(re.findall(r"(/\S+)", line))
    mounts = []
    for path in sorted(paths):
        source = str(Path(path).resolve(strict=True))
        mounts += ["--mount", f"type=bind,src={source},dst={path},readonly"]
    return mounts


def capture_args(image, mounts, target, name, interface, bpf):
    return ["run", "--rm", "--pull=never", "--name", name,
            "--label", "robosim.e2-capture=true", "--log-driver", "none",
            "--network", f"container:{target}", "--read-only", "--user", "0",
            "--cap-drop", "ALL", "--cap-add", "NET_RAW",
            "--cap-add", "SETUID", "--cap-add", "SETGID",
            "--security-opt", "no-new-privileges", *mounts,
            "--entrypoint", "/usr/bin/tcpdump", image,
            "-U", "-p", "-n", "-i", interface, "-s", "0", "-Z", "root", "-w", "-", *bpf]


def probe_args(target, script_path, role, run_id, start, output):
    setup = "/app/robot_logic/install/setup.bash" if role == "ue" else "/app/rviz_rcc/install/setup.bash"
    shell = ("set -e\nsource /opt/ros/humble/setup.bash\n"
             f"source {setup}\n"
             "export RMW_IMPLEMENTATION=rmw_fastrtps_cpp ROS_LOCALHOST_ONLY=0\n"
             "export ROS_DISCOVERY_SERVER=192.168.70.159:11811\n"
             "export FASTRTPS_DEFAULT_PROFILES_FILE=/app/dds.xml\nexec \"$@\"")
    return ["exec", target, "bash", "-lc", shell, "agv_e2_probe", "python3", script_path,
            "run", "--role", role, "--run-id", run_id, "--start-at", str(start),
            "--duration", "120", "--rate", "10", "--padding-bytes", "256", "--output", output]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session-dir", type=Path, required=True)
    parser.add_argument("--rounds", nargs="+", default=["R02", "R03"])
    args = parser.parse_args()
    if any(not re.fullmatch(r"R\d{2}", r) for r in args.rounds):
        parser.error("rounds must look like R02")
    session = args.session_dir.resolve()
    if not (session / "E2/R01/summary.json").is_file():
        raise RuntimeError("R01 summary is required before collecting repeats")
    session_id = session.name
    token = uuid.uuid4().hex[:10]
    script_path = f"/tmp/robosim_e2_probe_{token}.py"
    mounts = tcpdump_mounts()
    image = call(["image", "inspect", "ue_amr", "--format", "{{.Id}}"]).stdout.strip()
    # No live network is used by this dependency check.
    version = call(["run", "--rm", "--pull=never", "--network", "none", *mounts,
                    "--entrypoint", "/usr/bin/tcpdump", image, "--version"])
    announce(event="capture_tool_ready", version=version.stdout.splitlines()[0])
    for target in ("ue_turtlebot", "rcc"):
        active = call(["exec", target, "pgrep", "-af", "[r]os_link_probe.*run"], check=False)
        if active.returncode != 1:
            raise RuntimeError(f"Existing probe or inspection error in {target}; not starting duplicate probes")
    domains = {target: call(["exec", target, "printenv", "ROS_DOMAIN_ID"]).stdout.strip()
               for target in ("ue_turtlebot", "rcc")}
    if len(set(domains.values())) != 1:
        raise RuntimeError("UE and RCC domains differ")
    addresses = json.loads(call(["exec", "ue_turtlebot", "ip", "-j", "-4", "addr", "show"]).stdout)
    tun = next(x for x in addresses if x["ifname"] == "oaitun_ue1")
    ue_ip = tun["addr_info"][0]["local"]
    public_if = next(x["ifname"] for x in addresses
                     if any(a["local"] == "192.168.70.150" for a in x.get("addr_info", [])))
    for target in ("ue_turtlebot", "rcc"):
        call(["cp", str(ROOT / "tools/agv/ros_link_probe.py"), f"{target}:{script_path}"])

    for round_name in args.rounds:
        directory = session / "E2" / round_name
        archive = None
        if directory.exists() and any(directory.iterdir()):
            archive = directory.with_name(round_name + "_previous_attempt_" + time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()))
            if archive.exists():
                raise RuntimeError(f"Archive already exists: {archive}")
            directory.rename(archive)
            # Keep remote evidence from earlier attempts, without renaming/deleting it.
            for target, role in (("ue_turtlebot", "ue"), ("rcc", "rcc")):
                old = f"/tmp/{session_id}_E2_{round_name}_{role}.csv"
                if call(["exec", target, "test", "-f", old], check=False).returncode == 0:
                    call(["cp", f"{target}:{old}", str(archive / f"{role}_previous.csv")])
            announce(event="previous_attempt_archived", path=str(archive))
        directory.mkdir(parents=True, exist_ok=True)
        run_id = f"{session_id}_E2_{round_name}_run{token}"
        captures, probes, handles = [], [], []
        result = {"round": round_name, "run_id": run_id, "status": "running",
                  "domain": domains, "ue_ip": ue_ip, "public_interface": public_if,
                  "previous_attempt": str(archive) if archive else None,
                  "duration_seconds": 120, "rate_hz": 10, "padding_bytes": 256,
                  "capture_method": "temporary helper sharing target net namespace; pcap stdout; no service restart",
                  "tcpdump_version": version.stdout.splitlines()[0], "capture_image_id": image,
                  "probe_sha256": hashlib.sha256((ROOT / "tools/agv/ros_link_probe.py").read_bytes()).hexdigest()}
        try:
            for label, target, interface, bpf in (
                    ("ue_tun", "ue_turtlebot", "oaitun_ue1", []),
                    ("ue_public", "ue_turtlebot", public_if, ["udp"]),
                    ("gnb_gtpu", "oai-gNB1", "any", ["udp", "port", "2152"])):
                name = f"agv-e2-{token}-{round_name.lower()}-{label.replace('_', '-')}"
                output = (directory / f"{label}.pcap").open("xb")
                log = (directory / f"{label}.tcpdump.log").open("xb")
                handles += [output, log]
                process = subprocess.Popen(DOCKER + capture_args(image, mounts, target, name, interface, bpf),
                                           env=ENV, stdout=output, stderr=log, stdin=subprocess.DEVNULL)
                captures.append((name, process, label))
                deadline = time.monotonic() + 20
                while b"listening on" not in (directory / f"{label}.tcpdump.log").read_bytes():
                    if process.poll() is not None or time.monotonic() > deadline:
                        raise RuntimeError(f"Capture failed: {label}; inspect tcpdump log")
                    time.sleep(0.2)
            start = time.time() + 30
            result["start_at"] = start
            (directory / "run.env").write_text(f"export AGV_RUN_ID={run_id}\nexport AGV_START_AT={start}\n")
            result["ue_route_to_rcc"] = call(["exec", "ue_turtlebot", "ip", "route", "get",
                                                     "192.168.70.151", "from", ue_ip]).stdout.strip()
            result["rcc_route_to_ue"] = call(["exec", "rcc", "ip", "route", "get", ue_ip]).stdout.strip()
            save_json(directory / "execution.json", result)
            for target, role in (("ue_turtlebot", "ue"), ("rcc", "rcc")):
                remote = f"/tmp/{run_id}_{role}.csv"
                log = (directory / f"{role}.probe.log").open("xb")
                handles.append(log)
                process = subprocess.Popen(DOCKER + probe_args(target, script_path, role, run_id, start, remote),
                                           env=ENV, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
                probes.append((target, role, remote, process))
            next_progress = 0
            deadline = start + 145
            while any(process.poll() is None for target, role, remote, process in probes):
                for name, process, label in captures:
                    if process.poll() is not None:
                        raise RuntimeError(f"Capture exited early: {label}")
                for target, role, remote, process in probes:
                    if process.poll() not in (None, 0):
                        raise RuntimeError(f"Probe exited with error: {role}")
                now = time.time()
                if now > deadline:
                    raise RuntimeError("Probe exceeded bounded collection window")
                if now >= next_progress:
                    announce(event="collecting", round=round_name,
                             phase="warmup" if now < start else "measurement",
                             formal_elapsed_s=round(max(0, now - start), 1),
                             pcap_mb=round(sum((directory / f"{label}.pcap").stat().st_size
                                               for name, process, label in captures) / 1e6, 1))
                    next_progress = now + 20
                time.sleep(0.5)
            for name, process, label in captures:
                call(["kill", "--signal=INT", name])
                process.wait(timeout=20)
            for target, role, remote, process in probes:
                call(["cp", f"{target}:{remote}", str(directory / f"{role}.csv")])
            summary = subprocess.run([sys.executable, str(ROOT / "tools/agv/ros_link_probe.py"), "summarize",
                                      "--ue", str(directory / "ue.csv"), "--rcc", str(directory / "rcc.csv"),
                                      "--output", str(directory / "summary.json")],
                                     capture_output=True, text=True)
            (directory / "summary.log").write_text(summary.stdout + summary.stderr)
            result["status"] = "collected" if summary.returncode == 0 else "collection_incomplete"
            result["capture_returncodes"] = {label: process.returncode for name, process, label in captures}
            result["summary_returncode"] = summary.returncode
            save_json(directory / "execution.json", result)
            announce(event="round_finished", round=round_name, status=result["status"], path=str(directory))
            if summary.returncode:
                raise RuntimeError("Collection summary reports incomplete evidence")
        except BaseException as exc:
            result.update(status="incomplete", error=str(exc))
            save_json(directory / "execution.json", result)
            raise
        finally:
            for target, role, remote, process in probes:
                if process.poll() is None:
                    call(["exec", target, "pkill", "-INT", "-f", script_path], check=False)
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.terminate()
            for name, process, label in captures:
                if process.poll() is None:
                    call(["kill", "--signal=INT", name], check=False)
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.terminate()
            for handle in handles:
                handle.close()
    env_path = Path("/tmp/robosim5g-agv-exp.env")
    if env_path.exists():
        with env_path.open("a") as stream:
            stream.write("\nexport AGV_E2_DIR=" + shlex.quote(str(session / "E2" / args.rounds[-1])) + "\n")
    announce(event="finished", rounds=args.rounds)


if __name__ == "__main__":
    main()
