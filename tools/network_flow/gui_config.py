#!/usr/bin/env python3
"""Install only our GUI card; preserve the user's complete Gazebo layout."""

import datetime
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

BEGIN = "<!-- ROBOSIM5G_NETWORK_FLOW_BEGIN -->"
END = "<!-- ROBOSIM5G_NETWORK_FLOW_END -->"
PLUGIN_BLOCK = """<!-- ROBOSIM5G_NETWORK_FLOW_BEGIN -->
<plugin filename="NetworkFlowPlugin" name="RoboSim5G Network Flow">
  <ignition-gui>
    <title>网络监视</title>
    <property type="string" key="state">floating</property>
    <property type="bool" key="showTitleBar">false</property>
    <property type="bool" key="resizable">false</property>
    <property type="double" key="width">300</property>
    <property type="double" key="height">64</property>
  </ignition-gui>
  <snapshot_file>/app/oai/.network_flow/live.json</snapshot_file>
</plugin>
<!-- ROBOSIM5G_NETWORK_FLOW_END -->"""


def _parse_config(content):
    # Gazebo configs deliberately have several top-level elements. Parse a
    # temporary wrapper, but never reserialize it: that would lose layout text,
    # comments, formatting and potentially settings unknown to this tool.
    body = re.sub(r"\A\ufeff?\s*<\?xml[^?]*\?>", "", content, count=1)
    try:
        return ET.fromstring("<robosim-config>" + body + "</robosim-config>")
    except ET.ParseError as exc:
        raise ValueError("Gazebo GUI 配置不是有效 XML，未修改原文件：" + str(exc)) from exc


def _managed_region(content):
    begins, ends = content.count(BEGIN), content.count(END)
    if begins == ends == 0:
        return None
    if begins != 1 or ends != 1 or content.index(BEGIN) > content.index(END):
        raise ValueError("网络监视配置标记不完整或重复，未修改原文件")
    return re.search(r"\n?" + re.escape(BEGIN) + r".*?" + re.escape(END) + r"\n?", content, re.S)


def _is_our_plugin(element):
    name = Path(element.attrib.get("filename", "")).name
    return name in {"NetworkFlowPlugin", "libNetworkFlowPlugin.so", "NetworkFlowPlugin.so"}


def add_plugin_block(content):
    """Return (new_text, status), preserving all existing bytes as text."""
    root = _parse_config(content)
    if _managed_region(content):
        return content, "already_managed"
    if any(_is_our_plugin(element) for element in root.iter("plugin")):
        return content, "already_present"
    result = content + "\n" + PLUGIN_BLOCK + "\n"
    _parse_config(result)
    return result, "installed"


def remove_plugin_block(content):
    """Remove only the block we own; leave manual plugin entries untouched."""
    _parse_config(content)
    region = _managed_region(content)
    if not region:
        return content, "not_managed"
    result = content[:region.start()] + content[region.end():]
    _parse_config(result)
    return result, "uninstalled"


def _atomic_write(path, content):
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     prefix=".network-flow-", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
            os.chmod(temporary, mode)
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def _remote_action(action):
    """Run inside simulation, as the same default user as its Gazebo GUI."""
    config = Path.home() / ".ignition/gazebo/6/gui.config"
    library = Path.home() / ".ignition/gui/plugins/libNetworkFlowPlugin.so"
    result = {"config": str(config), "plugin": str(library), "backup": None}
    if action == "uninstall" and not config.exists():
        return dict(result, status="not_managed", changed=False)
    template = config if config.exists() else Path("/usr/share/ignition/ignition-gazebo6/gui/gui.config")
    if not template.is_file():
        raise RuntimeError("未找到现有 GUI 配置或 Gazebo 的完整系统模板")
    content = template.read_bytes().decode("utf-8")
    transform = add_plugin_block if action == "install" else remove_plugin_block
    updated, status = transform(content)
    changed = updated != content or (action == "install" and not config.exists())
    if action == "install":
        source = Path("/opt/robosim5g_network_flow/lib/libNetworkFlowPlugin.so")
        if not source.is_file():
            raise RuntimeError("插件尚未编译部署，请先运行 --build-only 或普通启动命令")
        library.parent.mkdir(parents=True, exist_ok=True)
        # Loading this config searches ~/.ignition/gui/plugins without changing
        # the process environment. An already open menu may cache its old list.
        # Load it at NEW GUI process startup: hot-reloading the complete scene
        # config can recreate Ogre resources and abort a running Fortress GUI.
        # An open GUI may have the previous .so mapped: replacing the inode is
        # safe; truncating that file in place could crash its process.
        with tempfile.NamedTemporaryFile(dir=library.parent,
                                         prefix=".network-flow-lib-", delete=False) as stream:
            temporary_library = Path(stream.name)
        try:
            shutil.copy2(source, temporary_library)
            os.replace(temporary_library, library)
        finally:
            temporary_library.unlink(missing_ok=True)
    if changed:
        config.parent.mkdir(parents=True, exist_ok=True)
        if config.exists():
            stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
            backup = config.with_name(config.name + ".before-network-flow-" + stamp)
            shutil.copy2(config, backup)
            result["backup"] = str(backup)
        _atomic_write(config, updated)
    return dict(result, status=status, changed=changed, template=str(template))


def _run_remote(simulation, action):
    process = subprocess.run(
        ["docker", "exec", "-i", simulation, "python3", "-", action],
        input=Path(__file__).read_text(encoding="utf-8"), text=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if process.returncode:
        raise RuntimeError("Gazebo 网络监视入口配置失败：" + process.stderr.strip())
    try:
        return json.loads(process.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("Gazebo GUI 配置工具返回格式错误") from exc


def install_gui(simulation):
    """Deploy the compiled library and append an idempotent persistent card."""
    return _run_remote(simulation, "install")


def uninstall_gui(simulation):
    """Remove only our marked config block; keep libraries and user changes."""
    return _run_remote(simulation, "uninstall")


if __name__ == "__main__":
    try:
        if len(sys.argv) != 2 or sys.argv[1] not in {"install", "uninstall"}:
            raise ValueError("expected install or uninstall")
        print(json.dumps(_remote_action(sys.argv[1]), ensure_ascii=False))
    except (ValueError, RuntimeError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
