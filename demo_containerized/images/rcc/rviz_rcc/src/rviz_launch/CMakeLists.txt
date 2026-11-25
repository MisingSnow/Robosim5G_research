cmake_minimum_required(VERSION 3.5)
project(rviz_launch)

find_package(ament_cmake REQUIRED)

install(DIRECTORY launch rviz
    DESTINATION share/${PROJECT_NAME}/
)
# The image build copies the canonical UE/RCC SLAM configuration here.
install(FILES params/slam_mapping.yaml
    DESTINATION share/${PROJECT_NAME}/params
)
install(PROGRAMS scripts/mapping_teleop.py
    DESTINATION lib/${PROJECT_NAME} RENAME mapping_teleop
)


ament_package()
