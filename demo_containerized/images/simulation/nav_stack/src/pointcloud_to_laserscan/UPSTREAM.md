# Vendored ROS Humble converter

Source: https://github.com/ros-perception/pointcloud_to_laserscan

Branch: humble; commit: `59bf996fb3ee7db0026a5cd3ce0d2a39d2e602ea`; package 2.0.1.
The BSD license and original copyright headers are preserved. Git metadata is
not included. This small package is built in the UE workspace so rebuilding
the local images does not need a new apt dependency or an unpinned checkout.

Local patch: bounds-check the angular bin index in `cloudCallback`, including
the float32-rounded +pi endpoint. Projection, height/range filtering, TF,
SensorDataQoS and scan timestamps otherwise follow upstream Humble.

This is the upstream conversion algorithm, not a recovered real-vehicle
`rslidar_slam_2dscan.launch.py`; that vehicle launch was not in the supplied
`realAGV_file` backup. The simulation launch and chosen height band are in
`ign_turtlebot/launch/mapping.launch.py` and `params/pointcloud_to_scan.yaml`.
