"""Select the UE navigation or lidar-mapping application."""

import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.conditions import IfCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution, PythonExpression


def generate_launch_description():
    package_path = get_package_share_directory('ign_turtlebot')
    robot_model = LaunchConfiguration('robot_model')
    params_file = LaunchConfiguration('params_file')
    robot_app = LaunchConfiguration('robot_app')
    default_params = PathJoinSubstitution([
        package_path, 'params',
        PythonExpression(["'agv.yaml' if '", robot_model,
                          "' == 'agv' else 'waffle.yaml'"]),
    ])

    return LaunchDescription([
        DeclareLaunchArgument(
            'robot_app', default_value=os.environ.get('ROBOT_APP', 'navigation'),
            choices=['navigation', 'mapping'],
            description='Exactly one owner of map to odom: AMCL or SLAM',
        ),
        DeclareLaunchArgument(
            'robot_model',
            default_value=os.environ.get('ROBOT_MODEL', 'agv'),
            choices=['agv', 'turtlebot3'],
        ),
        DeclareLaunchArgument(
            'map', default_value=os.environ.get('MAP_FILE') or os.path.join(package_path, 'maps', 'map.yaml'),
            description='Full path to the occupancy map',
        ),
        DeclareLaunchArgument(
            'params_file', default_value=default_params,
            description='Nav2 parameters; defaults to the selected robot',
        ),
        DeclareLaunchArgument('use_sim_time', default_value='true'),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(os.path.join(package_path, 'launch', 'mapping.launch.py')),
            condition=IfCondition(PythonExpression(["'", robot_app, "' == 'mapping'"])),
            launch_arguments={'use_sim_time': LaunchConfiguration('use_sim_time')}.items(),
        ),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(os.path.join(
                get_package_share_directory('nav2_bringup'), 'launch', 'bringup_launch.py'
            )),
            condition=IfCondition(PythonExpression(["'", robot_app, "' == 'navigation'"])),
            launch_arguments={
                'map': LaunchConfiguration('map'),
                'use_sim_time': LaunchConfiguration('use_sim_time'),
                'params_file': params_file,
            }.items(),
        ),
    ])
