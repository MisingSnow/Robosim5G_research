import os

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.conditions import IfCondition
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from ament_index_python.packages import get_package_share_directory, PackageNotFoundError


def generate_launch_description():
    use_sim_time = LaunchConfiguration('use_sim_time', default='true')
    cloud_mapping = (os.environ.get('ROBOT_APP', 'navigation') == 'mapping'
                     and os.environ.get('ROBOT_MODEL', 'agv') == 'agv')
    # Mapping consumes the true 16-row 3D cloud. Never bridge the multi-row
    # Gazebo LaserScan as a ROS 2D /scan or publish a competing planar /scan.
    lidar_topics = ['/lidar16/points@sensor_msgs/msg/PointCloud2[ignition.msgs.PointCloudPacked'] if cloud_mapping else [
        '/scan@sensor_msgs/msg/LaserScan[ignition.msgs.LaserScan',
        '/scan/points@sensor_msgs/msg/PointCloud2[ignition.msgs.PointCloudPacked',
    ]
    try:
        get_package_share_directory('ros_gz_bridge')
        bridge_package = 'ros_gz_bridge'
    except PackageNotFoundError:
        bridge_package = 'ros_ign_bridge'

    bridge = Node(
        package=bridge_package,
        executable='parameter_bridge',
        parameters=[{'use_sim_time': use_sim_time}],
        arguments=[
                # Velocity command (ROS2 -> IGN)
                '/cmd_vel@geometry_msgs/msg/Twist]ignition.msgs.Twist',
                # Odometry (IGN -> ROS2)
                '/odom@nav_msgs/msg/Odometry[ignition.msgs.Odometry',
                # TF (IGN -> ROS2)
                '/odom/tf@tf2_msgs/msg/TFMessage[ignition.msgs.Pose_V',
                # Clock (IGN -> ROS2)
                '/clock@rosgraph_msgs/msg/Clock[ignition.msgs.Clock',
                # Joint states (IGN -> ROS2)
                '/joint_states@sensor_msgs/msg/JointState[ignition.msgs.Model',
                # Lidar (IGN -> ROS2)
                *lidar_topics,
                # IMU (IGN -> ROS2)
                '/imu@sensor_msgs/msg/Imu[ignition.msgs.IMU',
                # Camera (IGN -> ROS2)
                '/camera/rgb/image_raw@sensor_msgs/msg/Image[ignition.msgs.Image',
                '/camera/rgb/camera_info@sensor_msgs/msg/CameraInfo[ignition.msgs.CameraInfo',
                ],
        remappings=[('/odom/tf', 'tf')] + ([('/lidar16/points', '/rslidar_points')] if cloud_mapping else []),
        output='screen'
    )

    map_static_tf = Node(package='tf2_ros',
                        executable='static_transform_publisher',
                        name='debug_map_to_odom',
                        output='log',
                        condition=IfCondition(LaunchConfiguration('debug_static_map_to_odom')),
                        arguments=['--x', '0', '--y', '0', '--z', '0',
                                   '--yaw', '0', '--pitch', '0', '--roll', '0',
                                   '--frame-id', 'map', '--child-frame-id', 'odom'])

    return LaunchDescription([
        DeclareLaunchArgument(
            'use_sim_time',
            default_value='true',
            description='Use simulation (Gazebo) clock if true'),
        DeclareLaunchArgument(
            'debug_static_map_to_odom', default_value='false',
            description='Debug without AMCL only; AMCL owns map to odom during navigation'),
        bridge,
        map_static_tf,
    ])
