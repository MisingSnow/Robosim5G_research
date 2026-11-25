
import os
from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.conditions import IfCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution, PythonExpression
from launch_ros.actions import Node




def generate_launch_description():
    package = get_package_share_directory('rviz_launch')
    slam = get_package_share_directory('slam_toolbox')
    use_sim_time = LaunchConfiguration('use_sim_time', default='true')

    robot_app = LaunchConfiguration('robot_app')
    slam_location = LaunchConfiguration('slam_location')
    rviz_config_dir = PathJoinSubstitution([
        get_package_share_directory('rviz_launch'),
        'rviz',
        PythonExpression(["'agv_mapping.rviz' if '", robot_app,
                          "' == 'mapping' else 'agv_navigation.rviz'"]),
    ])

    return LaunchDescription([
        DeclareLaunchArgument('robot_app', default_value=os.environ.get('ROBOT_APP', 'navigation'),
                              choices=['navigation', 'mapping']),
        DeclareLaunchArgument('rviz_config', default_value=rviz_config_dir),
        DeclareLaunchArgument('use_sim_time', default_value='true'),
        DeclareLaunchArgument('slam_location', default_value=os.environ.get('SLAM_LOCATION', 'ue'),
                              choices=['ue', 'rcc']),
        DeclareLaunchArgument('slam_params_file',
                              default_value=os.path.join(package, 'params', 'slam_mapping.yaml')),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(os.path.join(slam, 'launch', 'online_async_launch.py')),
            condition=IfCondition(PythonExpression([
                "'", robot_app, "' == 'mapping' and '", slam_location, "' == 'rcc'",
            ])),
            launch_arguments={
                'use_sim_time': use_sim_time,
                'slam_params_file': LaunchConfiguration('slam_params_file'),
            }.items(),
        ),
        Node(
            package='rviz2',
            executable='rviz2',
            name='rviz2',
            arguments=['-d', LaunchConfiguration('rviz_config')],
            parameters=[{'use_sim_time': use_sim_time}],
            output='screen'),
    ])
