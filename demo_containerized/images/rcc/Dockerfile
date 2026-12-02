# Use the OAI NR UE base image as the starting point
FROM ubuntu:22.04

# Set environment variables for ROS 2 installation
ENV DEBIAN_FRONTEND=noninteractive
ENV ROS_DISTRO=humble
LABEL org.robosim5g.slam-location-selector="1"
LABEL org.robosim5g.nav-location-selector="1"

RUN apt-get update && apt-get install -y curl gnupg2 lsb-release

# Fix GPG key issue
RUN curl -fsSL --retry 5 --retry-delay 2 --retry-all-errors \
        https://mirrors.tuna.tsinghua.edu.cn/rosdistro/ros.key \
    | gpg --dearmor -o /usr/share/keyrings/ros-archive-keyring.gpg && \
    echo "deb [signed-by=/usr/share/keyrings/ros-archive-keyring.gpg] https://mirrors.tuna.tsinghua.edu.cn/ros2/ubuntu $(lsb_release -cs) main" \
    > /etc/apt/sources.list.d/ros2.list
        # Install colcon
RUN apt-get update && \
    apt-get install -y \
    python3-colcon-common-extensions \
    build-essential \
    ros-humble-desktop 

RUN apt-get update && \
    apt-get install -y \
    libasio-dev libtinyxml2-dev \
    libfoonathan-memory-dev \
    iputils-ping iproute2 \
    ros-humble-navigation2 \
    ros-humble-nav2-bringup \
    ros-humble-slam-toolbox && \
    rm -rf /var/lib/apt/lists/*



WORKDIR /app   
# Build from demo_containerized/images so the CAD resources have one source.
COPY rcc/rviz_rcc rviz_rcc
COPY simulation/nav_stack/src/ign_turtlebot/params/slam_mapping.yaml rviz_rcc/src/rviz_launch/params/slam_mapping.yaml
COPY simulation/nav_stack/src/ign_turtlebot/params/agv.yaml rviz_rcc/src/rviz_launch/params/agv.yaml
COPY simulation/nav_stack/src/ign_turtlebot/maps/ rviz_rcc/src/rviz_launch/maps/
COPY simulation/nav_stack/src/ign_turtlebot/scripts/navigation_drive.py rviz_rcc/src/rviz_launch/scripts/navigation_drive.py
COPY simulation/gazebo_launch/src/robosim_agv_description rviz_rcc/src/robosim_agv_description
COPY rcc/dds.xml dds.xml
RUN /bin/bash -c "source /opt/ros/humble/setup.bash && \
    cd /app/rviz_rcc && \
    colcon build"
RUN test -x /opt/ros/humble/lib/slam_toolbox/async_slam_toolbox_node && \
    test -r /app/rviz_rcc/install/rviz_launch/share/rviz_launch/params/slam_mapping.yaml && \
    grep -q SLAM_LOCATION /app/rviz_rcc/install/rviz_launch/share/rviz_launch/launch/rviz_launch.launch.py
RUN test -x /app/rviz_rcc/install/rviz_launch/lib/rviz_launch/navigation_drive && \
    test -r /app/rviz_rcc/install/rviz_launch/share/rviz_launch/params/agv.yaml && \
    test -r /app/rviz_rcc/install/rviz_launch/share/rviz_launch/maps/map.yaml && \
    test -r /app/rviz_rcc/install/rviz_launch/share/rviz_launch/maps/map_rotated.png

COPY rcc/wait_for_nav_stack.sh wait_for_nav_stack.sh
RUN chmod +x /app/wait_for_nav_stack.sh
# Source the ROS setup file
RUN echo "source /opt/ros/${ROS_DISTRO}/setup.bash" >> ~/.bashrc
RUN echo "export RMW_IMPLEMENTATION=rmw_fastrtps_cpp" >> ~/.bashrc
RUN echo "export ROS_DISCOVERY_SERVER="192.168.70.159:11811"" >> ~/.bashrc
RUN echo "source /app/rviz_rcc/install/setup.bash" >> ~/.bashrc
RUN echo "export FASTRTPS_DEFAULT_PROFILES_FILE=/app/dds.xml" >> ~/.bashrc
