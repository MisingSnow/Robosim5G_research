"""Start the 5G world and a selectable differential-drive robot."""

import os
from pathlib import Path

from ament_index_python.packages import get_package_share_directory, PackageNotFoundError
from launch import LaunchDescription
from launch.actions import (
    DeclareLaunchArgument,
    IncludeLaunchDescription,
    OpaqueFunction,
    SetEnvironmentVariable,
)
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue


def _gazebo_package():
    # Humble supports both the current ros_gz name and its ros_ign predecessor.
    try:
        path = Path(get_package_share_directory('ros_gz_sim'))
        return 'ros_gz_sim', path / 'launch' / 'gz_sim.launch.py', 'gz_args'
    except PackageNotFoundError:
        path = Path(get_package_share_directory('ros_ign_gazebo'))
        return 'ros_ign_gazebo', path / 'launch' / 'ign_gazebo.launch.py', 'ign_args'


def _launch_robot(context):
    package_path = Path(get_package_share_directory('ign_turtlebot'))
    robot_model = LaunchConfiguration('robot_model').perform(context)
    robot_app = LaunchConfiguration('robot_app').perform(context)
    profile = 'agv_lidar16' if robot_model == 'agv' and robot_app == 'mapping' else robot_model
    model_path = package_path / 'models' / profile / 'model.sdf'
    if robot_model == 'agv':
        description_path = (
            Path(get_package_share_directory('robosim_agv_description'))
            / 'urdf' / 'agv.urdf'
        )
    else:
        description_path = package_path / 'urdf' / 'turtlebot3.urdf'
    if not model_path.is_file() or not description_path.is_file():
        raise RuntimeError(
            f'Missing model or URDF for {robot_model}: '
            f'{model_path}, {description_path}'
        )
    gazebo_package, _, _ = _gazebo_package()

    return [
        Node(
            package=gazebo_package,
            executable='create',
            output='screen',
            arguments=[
                '-name', robot_model,
                '-file', str(model_path),
                '-allow_renaming', 'false',
                '-x', LaunchConfiguration('spawn_x'),
                '-y', LaunchConfiguration('spawn_y'),
                '-z', LaunchConfiguration('spawn_z'),
                '-Y', LaunchConfiguration('spawn_yaw'),
            ],
        ),
        Node(
            package='robot_state_publisher',
            executable='robot_state_publisher',
            output='screen',
            parameters=[{
                'use_sim_time': ParameterValue(
                    LaunchConfiguration('use_sim_time'), value_type=bool
                ),
                'robot_description': description_path.read_text(),
            }],
        ),
    ]


def _prepend_path(path, variable):
    previous = os.environ.get(variable, '')
    return str(path) + (os.pathsep + previous if previous else '')


def generate_launch_description():
    package_path = Path(get_package_share_directory('ign_turtlebot'))
    description_path = Path(get_package_share_directory('robosim_agv_description'))
    gazebo_package, gazebo_launch, gazebo_args = _gazebo_package()
    core_network = os.environ.get('CORE_NETWORK', 'oai')
    world = package_path / 'worlds' / f'world_only_{core_network}.sdf'
    if not world.is_file():
        raise RuntimeError(f'Unsupported CORE_NETWORK={core_network}: {world}')

    resource_paths = [
        str(package_path / 'models'),
        str(description_path.parent),
        '/opt/ros/humble/share',
        os.environ.get('IGN_GAZEBO_RESOURCE_PATH', ''),
    ]

    return LaunchDescription([
        DeclareLaunchArgument(
            'robot_model',
            default_value=os.environ.get('ROBOT_MODEL', 'agv'),
            choices=['agv', 'turtlebot3'],
            description='AGV by default; turtlebot3 retains the original robot',
        ),
        DeclareLaunchArgument('use_sim_time', default_value='true'),
        DeclareLaunchArgument('robot_app', default_value=os.environ.get('ROBOT_APP', 'navigation'),
                              choices=['navigation', 'mapping']),
        DeclareLaunchArgument('spawn_x', default_value='0.0'),
        DeclareLaunchArgument('spawn_y', default_value='0.0'),
        DeclareLaunchArgument('spawn_z', default_value='0.01'),
        DeclareLaunchArgument('spawn_yaw', default_value='0.0'),
        SetEnvironmentVariable(
            name='IGN_GAZEBO_RESOURCE_PATH',
            value=os.pathsep.join(path for path in resource_paths if path),
        ),
        SetEnvironmentVariable(
            name='IGN_GAZEBO_SYSTEM_PLUGIN_PATH',
            value=_prepend_path(package_path / 'phine_plugins',
                                'IGN_GAZEBO_SYSTEM_PLUGIN_PATH'),
        ),
        SetEnvironmentVariable(
            name='IGN_GUI_PLUGIN_PATH',
            value=_prepend_path(package_path / 'gui_plugins', 'IGN_GUI_PLUGIN_PATH'),
        ),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(str(gazebo_launch)),
            launch_arguments={gazebo_args: f'-r -v 3 {world}'}.items(),
        ),
        Node(
            package=gazebo_package,
            executable='create',
            output='screen',
            arguments=[
                '-file', str(package_path / 'worlds' / 'no_roof_small_warehouse.sdf'),
                '-allow_renaming', 'false',
            ],
        ),
        OpaqueFunction(function=_launch_robot),
    ])
