#!/usr/bin/env python3
"""Build / launch the NetworkFlowPlugin without restarting any business container."""

import argparse
import fcntl
import hashlib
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
SOURCE = ROOT / "phine-plugins/src/phine_plugins/src"
RUNTIME = "/opt/robosim5g_network_flow"
FILES = ["NetworkFlowPlugin.cc", "NetworkFlowPlugin.hh", "NetworkFlowPlugin.qml",
         "NetworkFlowPlugin.qrc", "FlowNode.qml", "FlowLink.qml"]

# The wrapper owns the CLI's process group, allowing exact cleanup without pkill.
GUI_RUNNER = '''
import os, pathlib, signal, subprocess, sys
path = pathlib.Path(sys.argv[1])
child = subprocess.Popen(["ign", "gui", "-s", "NetworkFlowPlugin"], start_new_session=True)
def stop(*_):
    try:
        os.killpg(child.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
signal.signal(signal.SIGTERM, stop)
signal.signal(signal.SIGINT, stop)
path.write_text(str(os.getpid()))
try:
    code = child.wait()
finally:
    path.unlink(missing_ok=True)
sys.exit(code if code >= 0 else 128 - code)
'''


def run(args, capture=False):
    return subprocess.run(args, check=True, text=True,
                          stdout=subprocess.PIPE if capture else None).stdout


def deploy_font(simulation):
    # Only choose fonts advertised as Chinese-capable. fc-match can silently
    # return DejaVu when no CJK match exists, which renders Chinese as squares.
    candidates = []
    if shutil.which("fc-list"):
        candidates = run(["fc-list", "-f", "%{file}\n", ":lang=zh"], True).splitlines()
    preferred = ["/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
                 "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"]
    font = next((path for path in preferred + sorted(set(candidates))
                 if path in candidates and Path(path).is_file()), None)
    if not font:
        print("提示：宿主机未找到中文字体，界面可能缺字；建议安装 Noto CJK 或文泉驿字体。", flush=True)
        return
    run(["docker", "exec", simulation, "mkdir", "-p", RUNTIME])
    temporary = RUNTIME + "/.font-" + uuid.uuid4().hex + ".ttf"
    run(["docker", "cp", font, simulation + ":" + temporary])
    run(["docker", "exec", simulation, "mv", "-f", temporary, RUNTIME + "/CJK.ttf"])


def deploy_library(simulation, source, from_container=False):
    """Replace a library's directory entry, preserving an already loaded inode."""
    temporary = RUNTIME + "/lib/.NetworkFlowPlugin-" + uuid.uuid4().hex + ".so"
    if from_container:
        run(["docker", "exec", simulation, "cp", source, temporary])
    else:
        run(["docker", "cp", str(source), simulation + ":" + temporary])
    run(["docker", "exec", simulation, "mv", "-f", temporary,
         RUNTIME + "/lib/libNetworkFlowPlugin.so"])


def build(simulation):
    docker_image = run(["docker", "inspect", "--format", "{{.Image}}", simulation], True)
    digest = hashlib.sha256(docker_image.encode())
    cmake = ROOT / "phine-plugins/network_flow/CMakeLists.txt"
    for path in [cmake, cmake.with_name("gui_smoke.cc"), *(SOURCE / name for name in FILES)]:
        digest.update(path.read_bytes())
    fingerprint = digest.hexdigest()
    result = ROOT / "phine-plugins/network_flow/build"
    result.mkdir(parents=True, exist_ok=True)
    deploy_font(simulation)
    marker = result / "source.sha256"
    library = result / "libNetworkFlowPlugin.so"
    installed = subprocess.run(["docker", "exec", simulation, "test", "-f",
                                RUNTIME + "/lib/libNetworkFlowPlugin.so"]).returncode == 0
    if installed and library.is_file() and marker.is_file() and marker.read_text() == fingerprint:
        # The host cache may have been built in another container of this image.
        # Always deploy that exact binary, rather than trusting an old remote .so.
        deploy_library(simulation, library)
        print("插件已编译，复用当前版本。", flush=True)
        return
    print("正在使用 simulation 容器已有的 Qt5 / Gazebo 依赖编译插件……", flush=True)
    run(["docker", "exec", simulation, "mkdir", "-p", RUNTIME + "/source", RUNTIME + "/lib"])
    with tempfile.TemporaryDirectory(prefix="robosim5g-flow-source-") as directory:
        staging = Path(directory)
        target = staging / "phine-plugins/src/phine_plugins/src"
        target.mkdir(parents=True)
        for name in FILES:
            shutil.copy2(SOURCE / name, target / name)
        target_cmake = staging / "phine-plugins/network_flow"
        target_cmake.mkdir(parents=True)
        shutil.copy2(cmake, target_cmake / "CMakeLists.txt")
        shutil.copy2(cmake.with_name("gui_smoke.cc"), target_cmake / "gui_smoke.cc")
        run(["docker", "cp", str(staging) + "/.", simulation + ":" + RUNTIME + "/source/"])
    run(["docker", "exec", simulation, "cmake", "-S", RUNTIME + "/source/phine-plugins/network_flow",
         "-B", RUNTIME + "/build", "-DCMAKE_BUILD_TYPE=RelWithDebInfo"])
    run(["docker", "exec", simulation, "cmake", "--build", RUNTIME + "/build", "--parallel", "2"])
    deploy_library(simulation, RUNTIME + "/build/libNetworkFlowPlugin.so", from_container=True)
    run(["docker", "cp", simulation + ":" + RUNTIME + "/lib/libNetworkFlowPlugin.so", str(library)])
    marker.write_text(fingerprint)
    print("插件编译完成：" + str(library), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--simulation", default="simulation")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--build-only", action="store_true")
    mode.add_argument("--headless", action="store_true", help="只采集，不编译或打开界面")
    mode.add_argument("--embedded", action="store_true", help="默认模式：部署 Gazebo 内嵌按钮并持续采集")
    mode.add_argument("--standalone", action="store_true", help="单独打开监视窗口")
    mode.add_argument("--install-gui", action="store_true", help="只部署内嵌插件和默认 GUI 入口")
    mode.add_argument("--open-gui", action="store_true", help="打开带内嵌面板的新 Gazebo 三维 GUI，连接原 server；不启动采集")
    mode.add_argument("--uninstall-gui", action="store_true", help="移除本工具添加的默认 GUI 入口，保留其他布局")
    parser.add_argument("--no-capture", action="store_true", help="只观察容器与 TUN，不创建 GTP-U / UPF / RCC 抓包观察器")
    parser.add_argument("--duration", type=float, default=0, help="运行秒数，0 表示持续运行")
    parser.add_argument("--ue", default="ue_turtlebot")
    parser.add_argument("--gnb", default="oai-gNB1")
    parser.add_argument("--upf", default="oai-upf")
    parser.add_argument("--rcc", default="rcc")
    parser.add_argument("--amf", default="oai-amf")
    parser.add_argument("--smf", default="oai-smf")
    args = parser.parse_args()
    if args.duration < 0:
        parser.error("duration must be >= 0")
    info = json.loads(run(["docker", "inspect", args.simulation], True))[0]
    if not info["State"]["Running"]:
        raise RuntimeError("simulation 容器未运行，请先启动原有仿真环境。")
    if args.uninstall_gui:
        from gui_config import uninstall_gui
        uninstall_gui(args.simulation)
        print("已移除本工具的默认 GUI 入口；已打开的插件可手动关闭，其他布局保留。", flush=True)
        return
    if args.build_only:
        build(args.simulation)
        return
    if args.install_gui or args.open_gui:
        from gui_config import install_gui
        build(args.simulation)
        installed = install_gui(args.simulation)
        if args.open_gui:
            from attached_gui import open_gui
            open_gui(args.simulation, installed["config"])
            return
        print("已部署 NetworkFlowPlugin；Gazebo GUI 配置：" + installed["config"], flush=True)
        print("部署完成不会给当前已打开的 GUI 自动增加按钮。", flush=True)
        print("在新的 Gazebo GUI 进程启动时加载该配置；运行中的三维场景请勿用 Ctrl+O 重载完整配置，已发现 Ogre 渲染资源冲突。", flush=True)
        print("在同一 simulation 容器中，下次新 GUI 按默认配置启动时才会自动加载按钮；容器重建后需重新部署。", flush=True)
        return
    mount = next((m for m in info["Mounts"] if m["Destination"] == "/app/oai"
                  and m["Type"] == "bind" and m.get("RW")), None)
    if not mount:
        raise RuntimeError("simulation 需要已有的可写 /app/oai 绑定目录；请使用项目的容器化启动配置。")
    directory = Path(mount["Source"]) / ".network_flow"
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "monitor.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("已有网络监视器在运行，请使用已有窗口，或在原启动终端按 Ctrl+C。") from None
        if not args.headless:
            build(args.simulation)
            if not args.standalone:
                from gui_config import install_gui
                installed = install_gui(args.simulation)
        output = directory / "live.json"
        # Hide any previous run while this collector initializes.
        output.unlink(missing_ok=True)
        collector = [sys.executable, str(Path(__file__).with_name("collector.py")),
                     "--output", str(output), "--capture-image", info["Image"]]
        for name in ("ue", "gnb", "upf", "rcc", "amf", "smf"):
            collector.extend(["--" + name, getattr(args, name)])
        if args.no_capture:
            collector.append("--no-capture")
        if args.duration:
            collector.extend(["--duration", str(args.duration)])
        process = subprocess.Popen(collector)
        gui = None
        gui_pid_file = RUNTIME + "/panel-" + uuid.uuid4().hex + ".pid"
        gui_auth_file = gui_pid_file + ".xauth"
        auth_copied = False
        closing = False

        def stop(*_):
            nonlocal closing
            closing = True

        signal.signal(signal.SIGINT, stop)
        signal.signal(signal.SIGTERM, stop)
        try:
            if args.standalone:
                # A separate GUI plugin dialog; no new Gazebo server or world is launched.
                display_args = []
                if os.environ.get("DISPLAY"):
                    display_args.extend(["-e", "DISPLAY=" + os.environ["DISPLAY"]])
                authority = os.environ.get("XAUTHORITY")
                if authority and Path(authority).is_file():
                    # Forward the caller's existing local display authorization;
                    # avoid changing xhost access control or persisting a repo secret.
                    run(["docker", "cp", authority, args.simulation + ":" + gui_auth_file])
                    auth_copied = True
                    run(["docker", "exec", args.simulation, "chmod", "600", gui_auth_file])
                    display_args.extend(["-e", "XAUTHORITY=" + gui_auth_file])
                gui = subprocess.Popen([
                    "docker", "exec", "-e", "IGN_GUI_PLUGIN_PATH=" + RUNTIME + "/lib",
                    "-e", "ROBOSIM_FLOW_SNAPSHOT=/app/oai/.network_flow/live.json",
                    *display_args, args.simulation, "python3", "-u", "-c", GUI_RUNNER, gui_pid_file])
            print("监视结果：" + str(output), flush=True)
            if args.standalone:
                print("关闭监视窗口或在本终端按 Ctrl+C 即可停止；原有仿真继续运行。", flush=True)
            elif args.headless:
                print("仅后台采集；Ctrl+C 停止采集，原有仿真继续运行。", flush=True)
            else:
                print("已部署 Gazebo 内嵌入口，GUI 配置：" + installed["config"], flush=True)
                print("已打开的三维场景请勿用 Ctrl+O 重载完整配置（已发现 Ogre 渲染资源冲突）；请在新 GUI 进程启动时加载。", flush=True)
                print("当前 GUI 不会因部署完成自动出现按钮；已显示按钮时，可点击展开/收起。", flush=True)
                print("若当前没有按钮：另开终端用 --open-gui 打开连接原仿真的新 Gazebo 三维界面。", flush=True)
                print("同一 simulation 容器下次新 GUI 按默认配置启动时加载按钮；容器重建后需重新部署。", flush=True)
                print("收起面板不会停止采集；在本终端按 Ctrl+C 停止采集，原有仿真继续运行。", flush=True)
            while not closing and process.poll() is None and (gui is None or gui.poll() is None):
                time.sleep(0.2)
            if not closing and gui is not None and gui.poll() not in (None, 0):
                raise RuntimeError("监视界面退出异常，请检查上方 Qt / 显示器报错。")
            if not closing and process.poll() not in (None, 0):
                raise RuntimeError("采集程序退出异常，请检查上方错误信息。")
        finally:
            if gui is not None:
                # Stop only the runner created by this launcher, which owns the GUI group.
                try:
                    subprocess.run(["docker", "exec", args.simulation, "python3", "-c",
                                    "import os,pathlib,signal,sys; p=pathlib.Path(sys.argv[1]); "
                                    "os.kill(int(p.read_text()),signal.SIGTERM) if p.exists() else None",
                                    gui_pid_file], capture_output=True, timeout=5)
                except (OSError, subprocess.TimeoutExpired):
                    pass
                if gui.poll() is None:
                    gui.terminate()
                    try:
                        gui.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        gui.kill()
                        gui.wait()
            if auth_copied:
                try:
                    subprocess.run(["docker", "exec", args.simulation, "rm", "-f", gui_auth_file],
                                   capture_output=True, timeout=5)
                except (OSError, subprocess.TimeoutExpired):
                    pass
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, subprocess.CalledProcessError, OSError, ValueError) as exc:
        print("网络监视器：" + str(exc), file=sys.stderr)
        sys.exit(1)
