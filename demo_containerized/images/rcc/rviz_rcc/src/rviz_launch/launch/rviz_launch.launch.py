
import os
from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution, PythonExpression
from launch_ros.actions import Node




def generate_launch_description():
    use_sim_time = LaunchConfiguration('use_sim_time', default='true')

    robot_app = LaunchConfiguration('robot_app')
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
        Node(
            package='rviz2',
            executable='rviz2',
            name='rviz2',
            arguments=['-d', LaunchConfiguration('rviz_config')],
            parameters=[{'use_sim_time': use_sim_time}],
            output='screen'),
    ])
