# Use the OAI NR UE base image as the starting point
FROM phinetech/oai-ue:2026.w04.u22

ARG ROBOT_PROJECT_NAME ROS_DISCOVERY_SERVER
# Set environment variables for ROS 2 installation
ENV DEBIAN_FRONTEND=noninteractive
ENV ROS_DISTRO=humble
LABEL org.robosim5g.slam-location-selector="1"

# Update package list and install dependencies
RUN apt-get update && \
    apt-get install -y \
    sudo \
    curl \
    gnupg2 \
    lsb-release \
    locales \
    build-essential \
    git \
    wget \
    software-properties-common \
    && rm -rf /var/lib/apt/lists/*

# Set up locale
RUN sudo locale-gen en_US.UTF-8 && \
    sudo update-locale LC_ALL=en_US.UTF-8 LANG=en_US.UTF-8

ENV LANG=en_US.UTF-8 \
    LC_ALL=en_US.UTF-8

RUN add-apt-repository universe && \
    curl -fsSL --retry 5 --retry-delay 2 --retry-all-errors \
        --connect-timeout 20 --max-time 120 \
        https://mirrors.tuna.tsinghua.edu.cn/rosdistro/ros.key \
        -o /tmp/ros.key && \
    gpg --batch --yes --dearmor -o /usr/share/keyrings/ros-archive-keyring.gpg /tmp/ros.key && \
    rm /tmp/ros.key && \
    echo 'Acquire::Retries "5";' > /etc/apt/apt.conf.d/80-retries && \
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/ros-archive-keyring.gpg] https://mirrors.tuna.tsinghua.edu.cn/ros2/ubuntu $(lsb_release -cs) main" \
    > /etc/apt/sources.list.d/ros2.list
# Install ROS 2 and other dependencies
RUN apt-get update && \
    apt upgrade -y && \
    apt-get install -y \
    ros-${ROS_DISTRO}-desktop \
    ros-dev-tools \
    ros-humble-navigation2 \
    ros-humble-nav2-bringup && \
    rm -rf /var/lib/apt/lists/*

RUN  apt-get update --fix-missing
RUN  apt-get install -y libignition-msgs5-dev
RUN  apt-get install -y libignition-transport8-dev 
RUN  apt-get install -y libignition-tools-dev 
RUN  apt-get install -y ros-humble-ros-ign-bridge
RUN  apt-get install -y iptables
RUN  apt-get install -y iperf3 iputils-ping

WORKDIR /app

COPY ./dds.xml .

COPY ./wait_for_ue_connected.sh /app/wait_for_ue_connected.sh
RUN chmod +x /app/wait_for_ue_connected.sh 

COPY $ROBOT_PROJECT_NAME robot_logic

RUN CMAKE_BUILD_PARALLEL_LEVEL=2 MAKEFLAGS=-j2 /bin/bash -c "source /opt/ros/humble/setup.bash && \
    cd /app/robot_logic && \
    colcon build --executor sequential"
# Navigation bringup normally installs this already. Declare the mapping runtime explicitly.
RUN test -x /opt/ros/humble/lib/slam_toolbox/async_slam_toolbox_node || \
    (apt-get update && apt-get install -y ros-humble-slam-toolbox && rm -rf /var/lib/apt/lists/*)
RUN grep -q SLAM_LOCATION /app/robot_logic/install/ign_turtlebot/share/ign_turtlebot/launch/mapping.launch.py
RUN test -x /app/robot_logic/install/ign_turtlebot/lib/ign_turtlebot/navigation_drive
LABEL org.robosim5g.nav-location-selector="1"
# Source the ROS setup file
RUN echo "source /opt/ros/${ROS_DISTRO}/setup.bash" >> ~/.bashrc
RUN echo "export RMW_IMPLEMENTATION=rmw_fastrtps_cpp" >> ~/.bashrc
RUN echo "export ROS_DISCOVERY_SERVER="$ROS_DISCOVERY_SERVER"" >> ~/.bashrc
RUN echo "export IGN_IP=192.168.73.150" >> ~/.bashrc
RUN echo "source /app/robot_logic/install/setup.bash" >> ~/.bashrc
RUN echo "export FASTRTPS_DEFAULT_PROFILES_FILE=/app/dds.xml" >> ~/.bashrc

