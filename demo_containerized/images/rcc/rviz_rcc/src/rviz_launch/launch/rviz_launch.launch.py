
import os
from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, GroupAction, IncludeLaunchDescription
from launch.conditions import IfCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution, PythonExpression
from launch_ros.actions import Node, SetRemap


def generate_launch_description():
    package = get_package_share_directory('rviz_launch')
    slam = get_package_share_directory('slam_toolbox')
    use_sim_time = LaunchConfiguration('use_sim_time', default='true')

    robot_app = LaunchConfiguration('robot_app')
    slam_location = LaunchConfiguration('slam_location')
    nav_location = LaunchConfiguration('nav_location')
    rcc_navigation = IfCondition(PythonExpression([
        "'", robot_app, "' == 'navigation' and '", nav_location, "' == 'rcc'",
    ]))
    rviz_config_dir = PathJoinSubstitution([
        package,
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
        DeclareLaunchArgument('nav_location', default_value=os.environ.get('NAV_LOCATION', 'ue'),
                              choices=['ue', 'rcc']),
        DeclareLaunchArgument(
            'map', default_value=os.environ.get('MAP_FILE') or os.path.join(package, 'maps', 'map.yaml'),
        ),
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
        GroupAction(
            condition=rcc_navigation,
            actions=[
                # Humble routes controller commands to the smoother via cmd_vel_nav.
                # Redirect its output and all recovery behavior outputs to the same gate.
                SetRemap(src='velocity_smoother:cmd_vel_smoothed', dst='/navigation/cmd_vel_raw'),
                SetRemap(src='behavior_server:cmd_vel', dst='/navigation/cmd_vel_raw'),
                IncludeLaunchDescription(
                    PythonLaunchDescriptionSource(os.path.join(
                        get_package_share_directory('nav2_bringup'), 'launch', 'bringup_launch.py',
                    )),
                    launch_arguments={
                        'map': LaunchConfiguration('map'),
                        'use_sim_time': use_sim_time,
                        'params_file': os.path.join(package, 'params', 'agv.yaml'),
                        # The component load service can stall at startup with RCC's discovery profile.
                        'use_composition': 'False',
                    }.items(),
                ),
            ],
        ),
        Node(
            condition=rcc_navigation,
            package='rviz_launch',
            executable='navigation_drive',
            name='rcc_navigation_gate',
            parameters=[{'role': 'rcc', 'use_sim_time': False}],
            output='screen',
        ),
        Node(
            package='rviz2',
            executable='rviz2',
            name='rviz2',
            arguments=['-d', LaunchConfiguration('rviz_config')],
            parameters=[{'use_sim_time': use_sim_time}],
            output='screen'),
    ])
