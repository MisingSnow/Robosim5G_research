cmake_minimum_required(VERSION 3.5)
project(rviz_launch)

find_package(ament_cmake REQUIRED)

install(DIRECTORY launch maps rviz
    DESTINATION share/${PROJECT_NAME}/
)
# The image build stages the navigation map, parameters and gate from the shared sources.
install(FILES params/slam_mapping.yaml params/agv.yaml
    DESTINATION share/${PROJECT_NAME}/params
)
install(PROGRAMS scripts/mapping_teleop.py
    DESTINATION lib/${PROJECT_NAME} RENAME mapping_teleop
)
install(PROGRAMS scripts/navigation_drive.py
    DESTINATION lib/${PROJECT_NAME} RENAME navigation_drive
)


ament_package()
