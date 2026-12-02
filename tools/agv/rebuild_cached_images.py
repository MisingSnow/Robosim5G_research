#!/usr/bin/env python3
"""Rebuild robot assets offline on top of the three existing local images.

This is a fast alternative for an already-built RoboSim5G installation. It
does not install system packages or rebuild OAI. Without --activate, the output
tags are simulation:agv, ue_amr:agv and rcc:agv. --activate backs up the current
latest tags and makes the checked builds the defaults used by launch.sh.
"""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[2]
IMAGES = ROOT / 'demo_containerized/images'
SIM = IMAGES / 'simulation'
DOCKER = ['docker', '--host=unix:///var/run/docker.sock']


def command(arguments, **kwargs):
    return subprocess.run(DOCKER + arguments, check=True, **kwargs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--activate', action='store_true')
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    command(['info', '--format', 'Docker {{.ServerVersion}}'])
    previous = {}
    for image in ['simulation', 'ue_amr', 'rcc']:
        previous[image] = command(['image', 'inspect', image + ':latest', '--format', '{{.Id}}'],
                                  capture_output=True, text=True).stdout.strip()
    # The UE plugin performs the same source-to-build-context update at launch.
    shutil.copytree(SIM / 'nav_stack', SIM / 'images/ue_amr/nav_stack', dirs_exist_ok=True)
    builds = [
        ('simulation', SIM, '''FROM simulation:latest
COPY gazebo_launch /app/gazebo_launch
COPY nav_stack /app/nav_stack
COPY dds.xml /app/dds.xml
COPY images /app/images
RUN CMAKE_BUILD_PARALLEL_LEVEL=2 MAKEFLAGS=-j2 /bin/bash -c "source /opt/ros/humble/setup.bash && rm -rf /app/gazebo_launch/build /app/gazebo_launch/install /app/gazebo_launch/log && cd /app/gazebo_launch && colcon build --executor sequential"
'''),
        ('ue_amr', SIM / 'images/ue_amr', '''FROM ue_amr:latest
LABEL org.robosim5g.slam-location-selector="1"
LABEL org.robosim5g.nav-location-selector="1"
COPY nav_stack /app/robot_logic
COPY dds.xml /app/dds.xml
COPY --chmod=0755 wait_for_ue_connected.sh /app/wait_for_ue_connected.sh
RUN CMAKE_BUILD_PARALLEL_LEVEL=2 MAKEFLAGS=-j2 /bin/bash -c "source /opt/ros/humble/setup.bash && rm -rf /app/robot_logic/build /app/robot_logic/install /app/robot_logic/log && cd /app/robot_logic && colcon build --executor sequential"
RUN test -x /opt/ros/humble/lib/slam_toolbox/async_slam_toolbox_node
RUN test -x /app/robot_logic/install/pointcloud_to_laserscan/lib/pointcloud_to_laserscan/pointcloud_to_laserscan_node
RUN grep -q SLAM_LOCATION /app/robot_logic/install/ign_turtlebot/share/ign_turtlebot/launch/mapping.launch.py
RUN test -x /app/robot_logic/install/ign_turtlebot/lib/ign_turtlebot/navigation_drive
'''),
        ('rcc', IMAGES, '''FROM rcc:latest
LABEL org.robosim5g.slam-location-selector="1"
LABEL org.robosim5g.nav-location-selector="1"
COPY rcc/rviz_rcc /app/rviz_rcc
COPY simulation/nav_stack/src/ign_turtlebot/params/slam_mapping.yaml /app/rviz_rcc/src/rviz_launch/params/slam_mapping.yaml
COPY simulation/nav_stack/src/ign_turtlebot/params/agv.yaml /app/rviz_rcc/src/rviz_launch/params/agv.yaml
COPY simulation/nav_stack/src/ign_turtlebot/maps/ /app/rviz_rcc/src/rviz_launch/maps/
COPY simulation/nav_stack/src/ign_turtlebot/scripts/navigation_drive.py /app/rviz_rcc/src/rviz_launch/scripts/navigation_drive.py
COPY simulation/gazebo_launch/src/robosim_agv_description /app/rviz_rcc/src/robosim_agv_description
COPY rcc/dds.xml /app/dds.xml
COPY --chmod=0755 rcc/wait_for_nav_stack.sh /app/wait_for_nav_stack.sh
RUN CMAKE_BUILD_PARALLEL_LEVEL=2 MAKEFLAGS=-j2 /bin/bash -c "source /opt/ros/humble/setup.bash && rm -rf /app/rviz_rcc/build /app/rviz_rcc/install /app/rviz_rcc/log && cd /app/rviz_rcc && colcon build --executor sequential"
RUN test -x /opt/ros/humble/lib/slam_toolbox/async_slam_toolbox_node && test -r /app/rviz_rcc/install/rviz_launch/share/rviz_launch/params/slam_mapping.yaml
RUN grep -q SLAM_LOCATION /app/rviz_rcc/install/rviz_launch/share/rviz_launch/launch/rviz_launch.launch.py
RUN test -x /app/rviz_rcc/install/rviz_launch/lib/rviz_launch/navigation_drive && test -r /app/rviz_rcc/install/rviz_launch/share/rviz_launch/params/agv.yaml && test -r /app/rviz_rcc/install/rviz_launch/share/rviz_launch/maps/map.yaml && test -r /app/rviz_rcc/install/rviz_launch/share/rviz_launch/maps/map_rotated.png
'''),
    ]
    with tempfile.TemporaryDirectory(prefix='robosim-agv-build-') as temporary:
        for image, context, content in builds:
            dockerfile = Path(temporary) / (image + '.Dockerfile')
            dockerfile.write_text(content)
            command(['build', '--network=none', '--pull=false', '-t', image + ':agv',
                     '-f', str(dockerfile), str(context)])
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    report = {'built_tags': [image + ':agv' for image in previous],
              'activated': args.activate, 'previous_images': previous, 'backup_tags': {}}
    if args.activate:
        # Activation changes tags only; it never starts, removes or stops containers.
        for image, identifier in previous.items():
            backup = image + ':before-agv-' + stamp
            command(['tag', identifier, backup])
            command(['tag', image + ':agv', image + ':latest'])
            report['backup_tags'][image] = backup
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
