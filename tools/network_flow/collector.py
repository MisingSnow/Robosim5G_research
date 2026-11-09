#!/usr/bin/env python3
"""Collect Docker, TUN, GTP-U and two independent data-network observations."""

import argparse
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import signal
import subprocess
import threading
import time
import uuid


def command(args, timeout=5):
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError((result.stderr.strip() or result.stdout.strip() or
                            f"command exited {result.returncode}")[-350:])
    return result.stdout


def inspect(names):
    # Docker can return partial JSON when a configured name is missing.
    result = subprocess.run(["docker", "inspect", *names], capture_output=True, text=True, timeout=5)
    if not result.stdout.strip():
        raise RuntimeError(result.stderr.strip()[-350:])
    return {item["Name"].lstrip("/"): item for item in json.loads(result.stdout)}


def pair_addresses(left, right):
    a = left.get("NetworkSettings", {}).get("Networks", {})
    b = right.get("NetworkSettings", {}).get("Networks", {})
    for network in sorted(a.keys() & b.keys()):
        if a[network].get("IPAddress") and b[network].get("IPAddress"):
            return a[network]["IPAddress"], b[network]["IPAddress"]
    return None, None


class Rates:
    def __init__(self):
        self.previous = {}
        self.last_rates = {}

    def update(self, key, counters, now, identity):
        old = self.previous.get(key)
        if old and old[2] == identity and now == old[1] and counters == old[0]:
            return self.last_rates.get(key)
        self.previous[key] = (dict(counters), now, identity)
        if not old or old[2] != identity or now <= old[1]:
            self.last_rates[key] = None
            return None
        if any(counters[name] < old[0].get(name, 0) for name in counters):
            self.last_rates[key] = None
            return None
        self.last_rates[key] = {name: (value - old[0].get(name, 0)) / (now - old[1])
                                for name, value in counters.items()}
        return self.last_rates[key]


class Capture:
    def __init__(self, image, worker="capture_worker.py", label="GTP-U"):
        self.image = image
        self.worker = worker
        self.label = label
        self.name = "robosim5g-flow-tap-" + uuid.uuid4().hex[:12]
        self.process = None
        self.identity = None
        self.latest = None
        self.error = "等待" + label + "采集"
        self.lock = threading.Lock()
        self.reader = None
        self.interface = None
        self.generation = 0

    def start(self, identity, arguments):
        self.stop()
        self.generation += 1
        self.identity = identity
        self.latest = None
        self.error = "正在启动" + self.label + "被动采集"
        self.interface = arguments[0]
        source = Path(__file__).with_name(self.worker).read_text()
        args = ["docker", "run", "--rm", "--pull=never", "--name", self.name,
                "--label", "robosim5g.network-flow=passive-capture",
                "--network", "container:" + identity[0], "--read-only",
                "--cap-drop", "ALL", "--cap-add", "NET_RAW",
                "--security-opt", "no-new-privileges:true", "--pids-limit", "32",
                "--memory", "64m", "--cpus", "0.20", "--entrypoint", "python3",
                self.image, "-u", "-c", source, *arguments]
        self.process = subprocess.Popen(args, stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, text=True)

        def read_output(process):
            for line in process.stdout:
                try:
                    record = json.loads(line)
                except ValueError:
                    with self.lock:
                        self.error = line.strip()[-250:]
                    continue
                with self.lock:
                    if record.get("type") == "capture":
                        self.latest = record
                        self.error = ""
                    elif record.get("type") == "error":
                        self.error = record.get("message", "capture failed")

        self.reader = threading.Thread(target=read_output, args=(self.process,), daemon=True)
        self.reader.start()

    def stop(self):
        process = self.process
        if process is not None:
            # Only this collector's uniquely named disposable observer is stopped.
            try:
                stopped = subprocess.run(["docker", "stop", "-t", "1", self.name],
                                         capture_output=True, timeout=4)
                if stopped.returncode:
                    raise RuntimeError("observer stop failed")
            except (OSError, RuntimeError, subprocess.TimeoutExpired):
                # A failed Docker CLI must not skip the other two observers.
                try:
                    subprocess.run(["docker", "rm", "-f", self.name],
                                   capture_output=True, timeout=3)
                except (OSError, subprocess.TimeoutExpired):
                    pass
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=1)
            if self.reader:
                self.reader.join(timeout=1)
            process.stdout.close()
        self.process = None
        self.identity = None

    def snapshot(self):
        with self.lock:
            return self.latest, self.error

    def view(self, rates, prefix, identity):
        """Retain each observation point's identity, availability and time base."""
        record, error = self.snapshot()
        failed = self.process is not None and self.process.poll() is not None
        fresh = (record is not None and -2 <= time.time() - record["time"] < 5
                 and not failed and self.identity == identity)
        result = {"available": fresh, "interface": self.interface,
                  "message": error or ("采集已退出" if failed else "等待采集心跳")}
        if fresh:
            result["directions"] = {}
            for direction in ("up", "down"):
                total = record["counters"][direction]
                result["directions"][direction] = {
                    "counters": total,
                    "rates": rates.update(prefix + direction, total, record["monotonic"], (identity, self.generation)),
                    "last_seen": record["last_seen"][direction]}
            for name in ("capture_dropped", "other_packets", "unknown_fragment_packets"):
                if name in record:
                    result[name] = record[name]
        return result


def write_snapshot(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False) + "\n")
    temporary.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--ue", default="ue_turtlebot")
    parser.add_argument("--gnb", default="oai-gNB1")
    parser.add_argument("--upf", default="oai-upf")
    parser.add_argument("--rcc", default="rcc")
    parser.add_argument("--amf", default="oai-amf")
    parser.add_argument("--smf", default="oai-smf")
    parser.add_argument("--tun", default="oaitun_ue1")
    parser.add_argument("--capture-image", default="simulation")
    parser.add_argument("--no-capture", action="store_true")
    parser.add_argument("--interval", type=float, default=1.0)
    parser.add_argument("--duration", type=float, default=0)
    args = parser.parse_args()
    if args.interval < 0.5 or args.duration < 0:
        parser.error("interval must be >= 0.5 seconds and duration >= 0")
    running = True

    def stop(*_):
        nonlocal running
        running = False

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    roles = {role: getattr(args, role) for role in ("ue", "gnb", "upf", "rcc", "amf", "smf")}
    rates = Rates()
    events = deque(maxlen=12)
    previous_states = {}
    observer = Capture(args.capture_image)
    dn_observers = {point: Capture(args.capture_image, "ip_capture_worker.py", point.upper() + " 数据侧")
                    for point in ("upf", "rcc")}
    began = time.monotonic()
    retry_after = 0
    dn_retry_after = {"upf": 0, "rcc": 0}
    sequence = 0
    snapshot = {}
    print(f"被动监视开始，结果：{args.output}", flush=True)
    try:
        while running and (not args.duration or time.monotonic() - began < args.duration):
            tick = time.monotonic()
            now = time.time()
            snapshot = {"schema_version": 1, "time": now, "sequence": sequence,
                        "collector_running": True, "nodes": {}, "events": [],
                        "tun": {"available": False, "message": "尚未采集"},
                        "gtpu": {"available": False, "message": "采集未启用"},
                        "dn": {"available": False, "message": "采集未启用",
                               "upf": {"available": False, "message": "采集未启用"},
                               "rcc": {"available": False, "message": "采集未启用"}},
                        "limitations": "被动流量观察；不测 ROS 接收率/RTT，不证明每条消息完整路径。"}
            try:
                containers = inspect(list(roles.values()))
            except (RuntimeError, subprocess.TimeoutExpired, ValueError) as exc:
                containers = {}
                snapshot["error"] = str(exc)
            for role, name in roles.items():
                container = containers.get(name)
                state = container.get("State", {}) if container else {}
                status = state.get("Status", "missing")
                node = {"name": name, "running": bool(state.get("Running", False) and not state.get("Paused", False)),
                        "status": status, "health": state.get("Health", {}).get("Status", "未配置"),
                        "ip": ", ".join(value.get("IPAddress", "") for value in
                                        (container or {}).get("NetworkSettings", {}).get("Networks", {}).values())}
                snapshot["nodes"][role] = node
                if previous_states.get(role) != status:
                    events.appendleft({"time": now, "text": f"{name}：{status}"})
                previous_states[role] = status
            ue_ip = None
            if snapshot["nodes"]["ue"]["running"]:
                try:
                    data = json.loads(command(["docker", "exec", args.ue, "ip", "-j", "-s",
                                               "addr", "show", "dev", args.tun]))[0]
                    ue_ip = next((a["local"] for a in data.get("addr_info", []) if a["family"] == "inet"), None)
                    stats = data.get("stats64", data.get("stats", {}))
                    counters = {"up_bytes": stats["tx"]["bytes"], "down_bytes": stats["rx"]["bytes"],
                                "up_packets": stats["tx"]["packets"], "down_packets": stats["rx"]["packets"]}
                    measured_at = time.monotonic()
                    identity = (containers[args.ue]["Id"],
                                containers[args.ue]["State"].get("StartedAt"), data["ifindex"])
                    measured = rates.update("tun", counters, measured_at, identity)
                    snapshot["tun"] = {"available": True, "ip": ue_ip or "无 IPv4", "interface": args.tun,
                                       "rates": measured, "counters": counters,
                                       "message": "TUN 全部 IP 流量；TX=上行，RX=下行"}
                except (RuntimeError, ValueError, KeyError, IndexError, subprocess.TimeoutExpired) as exc:
                    snapshot["tun"]["message"] = f"TUN 不可用：{exc}"
            gnb = containers.get(args.gnb, {})
            upf = containers.get(args.upf, {})
            rcc = containers.get(args.rcc, {})
            gnb_ip, upf_ip = pair_addresses(gnb, upf)
            _, rcc_ip = pair_addresses(gnb, rcc)
            identity = (gnb.get("Id"), gnb.get("State", {}).get("StartedAt"), ue_ip,
                        gnb_ip, upf_ip, rcc_ip)
            ready = (all(snapshot["nodes"][role]["running"] for role in ("gnb", "upf", "rcc"))
                     and all((ue_ip, gnb_ip, upf_ip, rcc_ip)))
            if not args.no_capture and ready:
                failed = observer.process is not None and observer.process.poll() is not None
                if (observer.identity != identity or failed) and tick >= retry_after:
                    try:
                        route = json.loads(command(["docker", "exec", args.gnb, "ip", "-j", "route", "get", upf_ip]))[0]
                        interface = route["dev"]
                        observer.start(identity, [interface, ue_ip, rcc_ip, gnb_ip, upf_ip])
                        retry_after = tick + 10
                    except (RuntimeError, ValueError, KeyError, IndexError, subprocess.TimeoutExpired) as exc:
                        observer.error = str(exc)
                        retry_after = tick + 10
                snapshot["gtpu"] = observer.view(rates, "gtpu_", identity)
                snapshot["gtpu"].update(ue_ip=ue_ip, rcc_ip=rcc_ip, gnb_ip=gnb_ip, upf_ip=upf_ip)
                if snapshot["gtpu"]["available"]:
                    snapshot["gtpu"]["message"] = "仅统计内层 UE↔RCC IPv4 的 G-PDU；RTPS 为明文头部识别"
            elif observer.process:
                observer.stop()
            if not args.no_capture and not ready:
                snapshot["gtpu"]["message"] = "等待 UE TUN / gNB / UPF / RCC 就绪或共同 IPv4 网络"

            # UPF DN and RCC are separate observations; neither is copied from GTP-U.
            dn_upf_ip, dn_rcc_ip = pair_addresses(upf, rcc)
            dn_ready = (bool(ue_ip and dn_upf_ip and dn_rcc_ip)
                        and all(snapshot["nodes"][role]["running"] for role in ("upf", "rcc")))
            snapshot["dn"].update(ue_ip=ue_ip, rcc_ip=dn_rcc_ip, upf_ip=dn_upf_ip)
            for point, tap in dn_observers.items():
                target = containers.get(roles[point], {})
                tap_identity = (target.get("Id"), target.get("State", {}).get("StartedAt"),
                                ue_ip, dn_upf_ip, dn_rcc_ip)
                if not args.no_capture and dn_ready:
                    failed = tap.process is not None and tap.process.poll() is not None
                    if (tap.identity != tap_identity or failed) and tick >= dn_retry_after[point]:
                        try:
                            destination = dn_rcc_ip if point == "upf" else ue_ip
                            route = json.loads(command(["docker", "exec", roles[point], "ip", "-j",
                                                        "route", "get", destination]))[0]
                            interface = route["dev"]
                            if interface == "lo":
                                raise RuntimeError("目标路由指向回环接口，无法用 Ethernet 观察器采集")
                            tap.start(tap_identity, [interface, ue_ip, dn_rcc_ip, dn_upf_ip])
                            dn_retry_after[point] = tick + 10
                        except (RuntimeError, ValueError, KeyError, IndexError, subprocess.TimeoutExpired) as exc:
                            tap.error = str(exc)
                            dn_retry_after[point] = tick + 10
                    result = tap.view(rates, "dn_" + point + "_", tap_identity)
                    if result["available"]:
                        result["message"] = ("独立 IPv4 观察点；UE 地址匹配 + UPF 地址候选。"
                                             "候选不能单独归因为目标 UE；不代表 ROS 已接收。")
                    snapshot["dn"][point] = result
                else:
                    if tap.process:
                        tap.stop()
                    snapshot["dn"][point]["message"] = (
                        "采集未启用" if args.no_capture else "等待 UE IPv4 / UPF / RCC 或共同数据网络就绪")
            snapshot["dn"]["available"] = all(snapshot["dn"][point]["available"] for point in ("upf", "rcc"))
            snapshot["dn"]["message"] = (
                "UPF 与 RCC 双观察点已就绪；统计不能相减当作网络丢包率。"
                if snapshot["dn"]["available"] else "数据侧观察点尚未全部就绪，分别查看各点状态。")
            snapshot["events"] = list(events)
            snapshot["time"] = time.time()
            write_snapshot(args.output, snapshot)
            sequence += 1
            # Stop promptly on SIGINT without waiting for an entire poll interval.
            while running and time.monotonic() < tick + args.interval:
                time.sleep(min(0.1, max(0, tick + args.interval - time.monotonic())))
    finally:
        try:
            # Independent helpers can shut down together; one slow Docker stop
            # must not consume the launcher's entire cleanup deadline.
            with ThreadPoolExecutor(max_workers=3) as cleanup:
                futures = [cleanup.submit(tap.stop) for tap in (observer, *dn_observers.values())]
                for future in futures:
                    try:
                        future.result()
                    except (OSError, subprocess.TimeoutExpired) as exc:
                        print("观察器退出清理失败：" + str(exc), flush=True)
        finally:
            if snapshot:
                snapshot["collector_running"] = False
                snapshot["time"] = time.time()
                write_snapshot(args.output, snapshot)
        print("监视已停止；业务容器保持原状。", flush=True)


if __name__ == "__main__":
    main()
