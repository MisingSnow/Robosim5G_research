cmake_minimum_required(VERSION 3.5)
project(rviz_launch)

find_package(ament_cmake REQUIRED)

install(DIRECTORY launch rviz
    DESTINATION share/${PROJECT_NAME}/
)
install(PROGRAMS scripts/mapping_teleop.py
    DESTINATION lib/${PROJECT_NAME} RENAME mapping_teleop
)


ament_package()
