#!/usr/bin/env python3
"""Open a GUI-only client on the existing Gazebo server; never restart it."""

import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

RUNTIME = Path("/opt/robosim5g_network_flow")
STATUS = RUNTIME / "attached-gui.json"


def gazebo_kind(command):
    words = command.split()
    if words[:2] != ["ign", "gazebo"]:
        return None
    if words[2:] == ["gui"]:
        return "gui"
    if words[2:] == ["server"] or "-s" in words[2:]:
        return "server"
    # GUI-only CLI keeps the complete command as its process title, unlike the
    # GUI child forked by the ordinary combined server+GUI launcher.
    if "-g" in words[2:]:
        return "gui"
    return None


def processes():
    found = []
    for path in Path("/proc").iterdir():
        if not path.name.isdigit():
            continue
        try:
            cmd = (path / "cmdline").read_bytes().split(b"\0")[0].decode()
            kind = gazebo_kind(cmd)
            if kind is None:
                continue
            state = (path / "status").read_text()
            if "CoreDumping:\t1" in state or any("State:\t" + s in state for s in ("Z", "X", "T")):
                continue
            environment = dict(item.split("=", 1) for item in
                               (path / "environ").read_text().split("\0") if "=" in item)
            found.append({"pid": int(path.name), "kind": kind,
                          "partition": environment.get("IGN_PARTITION", ""),
                          "monitor": "libNetworkFlowPlugin.so" in (path / "maps").read_text(),
                          "environment": environment})
        except (OSError, UnicodeError):
            continue
    return found


def inspect_gui():
    entries = processes()
    servers = [item for item in entries if item["kind"] == "server"]
    partitions = {item["partition"] for item in servers}
    result = {"server_pids": [item["pid"] for item in servers],
              "monitor_gui_pids": [item["pid"] for item in entries
                                   if item["kind"] == "gui" and item["monitor"]
                                   and item["partition"] in partitions]}
    if STATUS.exists():
        try:
            result["managed"] = json.loads(STATUS.read_text())
        except (OSError, ValueError):
            pass
    return result


def write_status(value):
    temporary = STATUS.with_suffix(".tmp")
    temporary.write_text(json.dumps(value))
    temporary.replace(STATUS)


def remote(config):
    with (RUNTIME / "attached-gui.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        entries = processes()
        servers = [item for item in entries if item["kind"] == "server"]
        if len(servers) != 1:
            raise RuntimeError("需要恰好一个运行中的 Gazebo server；未打开新 GUI")
        server = servers[0]
        clients = [item for item in entries if item["kind"] == "gui"
                   and item["partition"] == server["partition"]]
        if any(item["monitor"] for item in clients):
            return
        # Reuse the running client's display / renderer / resource environment.
        # Never print environment values or copy them into a report.
        source = clients[0] if clients else server
        environment = os.environ.copy()
        for key, value in source["environment"].items():
            if key.startswith(("IGN_", "GZ_", "QT_", "__GL", "LIBGL", "MESA_")) or key in {
                    "DISPLAY", "XAUTHORITY", "XDG_RUNTIME_DIR", "LD_LIBRARY_PATH", "DRI_PRIME"}:
                environment[key] = value
        with (RUNTIME / "attached-gui.log").open("w") as log:
            child = subprocess.Popen(["ign", "gazebo", "-g", "-v", "3", "--gui-config", config],
                                     env=environment, stdout=log, stderr=subprocess.STDOUT,
                                     start_new_session=True)

            def stop(*_):
                try:
                    os.killpg(child.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass

            signal.signal(signal.SIGTERM, stop)
            signal.signal(signal.SIGINT, stop)
            write_status({"state": "running", "wrapper_pid": os.getpid(),
                          "child_pid": child.pid, "server_pid": server["pid"],
                          "started_at": time.time()})
            code = child.wait()
            write_status({"state": "exited", "returncode": code, "server_pid": server["pid"]})


def open_gui(simulation, config):
    source = Path(__file__).read_text()

    def inspect():
        result = subprocess.run(["docker", "exec", simulation, "python3", "-c", source, "inspect"],
                                check=True, text=True, capture_output=True, timeout=5)
        return json.loads(result.stdout)

    before = inspect()
    if len(before["server_pids"]) != 1:
        raise RuntimeError("需要恰好一个运行中的 Gazebo server；请先核查仿真状态。")
    if before["monitor_gui_pids"]:
        print("已有加载网络监视插件的 Gazebo 界面，请在该窗口左上方点击按钮；未重复打开。", flush=True)
        return
    subprocess.run(["docker", "exec", "-d", simulation, "python3", "-c", source,
                    "open", config], check=True)
    attempted_at = time.time()
    for _ in range(20):
        time.sleep(0.5)
        current = inspect()
        if current["server_pids"] != before["server_pids"]:
            raise RuntimeError("Gazebo server 在打开 GUI 期间发生变化，请检查仿真状态。")
        if current["monitor_gui_pids"]:
            print("已打开新的 Gazebo 三维界面，网络监视插件已加载；原仿真 server 保持同一进程。", flush=True)
            print("点击新窗口左上方“网络监视”展开；此命令只打开界面，不启动数据采集。", flush=True)
            print("旧 Gazebo 窗口先保留，避免其原启动流程联动关闭仿真。", flush=True)
            return
        if (current.get("managed", {}).get("state") == "failed"
                and current["managed"].get("started_at", 0) >= attempted_at - 1):
            raise RuntimeError(current["managed"].get("error", "GUI 启动失败"))
    raise RuntimeError("新 GUI 尚未确认加载插件，请查看容器内 " + str(RUNTIME / "attached-gui.log"))


if __name__ == "__main__":
    if sys.argv[1] == "inspect":
        print(json.dumps(inspect_gui()))
    else:
        try:
            remote(sys.argv[2])
        except Exception as exc:
            write_status({"state": "failed", "error": str(exc), "started_at": time.time()})
            raise
