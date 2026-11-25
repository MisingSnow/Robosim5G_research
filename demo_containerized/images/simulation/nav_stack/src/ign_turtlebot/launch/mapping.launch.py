"""UE sensor preprocessing, selectable 2D SLAM and bounded remote drive.

The Gazebo bridge provides 3D cloud (AGV mapping) or planar scan, plus odometry,
clock and odom TF. AGV mapping projects the cloud locally before UE or RCC SLAM.
Do not start AMCL, a static map server, or a static map-to-odom alongside this.
"""

import os
from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.conditions import IfCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PythonExpression
from launch_ros.actions import Node


def generate_launch_description():
    package = get_package_share_directory('ign_turtlebot')
    slam = get_package_share_directory('slam_toolbox')
    return LaunchDescription([
        DeclareLaunchArgument('use_sim_time', default_value='true'),
        DeclareLaunchArgument('slam_location', default_value=os.environ.get('SLAM_LOCATION', 'ue'),
                              choices=['ue', 'rcc']),
        DeclareLaunchArgument('slam_params_file', default_value=os.path.join(package, 'params', 'slam_mapping.yaml')),
        DeclareLaunchArgument('cloud_mapping', default_value='true' if os.environ.get('ROBOT_MODEL', 'agv') == 'agv' else 'false'),
        DeclareLaunchArgument('cloud_scan_params_file', default_value=os.path.join(package, 'params', 'pointcloud_to_scan.yaml')),
        Node(package='pointcloud_to_laserscan', executable='pointcloud_to_laserscan_node',
             name='pointcloud_to_laserscan',
             condition=IfCondition(LaunchConfiguration('cloud_mapping')),
             parameters=[LaunchConfiguration('cloud_scan_params_file'),
                         {'use_sim_time': LaunchConfiguration('use_sim_time')}],
             remappings=[('cloud_in', '/rslidar_points'), ('scan', '/scan')],
             output='screen'),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(os.path.join(slam, 'launch', 'online_async_launch.py')),
            condition=IfCondition(PythonExpression([
                "'", LaunchConfiguration('slam_location'), "' == 'ue'",
            ])),
            launch_arguments={
                'use_sim_time': LaunchConfiguration('use_sim_time'),
                'slam_params_file': LaunchConfiguration('slam_params_file'),
            }.items(),
        ),
        Node(package='ign_turtlebot', executable='mapping_drive', name='mapping_drive_watchdog',
             # Watchdog timing must continue when Gazebo or the 5G link pauses.
             parameters=[{'use_sim_time': False, 'command_timeout': 0.75,
                          'max_linear_speed': 0.20, 'max_angular_speed': 0.50,
                          'require_scan': True, 'scan_timeout': 2.0, 'min_valid_rays': 10}],
             output='screen'),
    ])
