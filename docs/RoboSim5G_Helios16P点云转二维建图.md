# Helios 16P：从实车文件查找结果到 RoboSim5G 建图适配

本次将 **AGV 建图模式**改为 16 线点云转二维扫描。转换和 SLAM 在 UE 内运行，RCC 通过原来的 5G/DDS 链路接收地图、扫描及 TF，并发送手动控制命令。导航入口保持可用；本次没有将整套导航也切换为三维点云输入。

## 1. 实车资料找到了什么

资料根目录：`/home/bing6866/work/bing_work/realAGV_file`。以下路径均相对此目录：

| 路径 | 找到的内容 |
|---|---|
| `rslidar_slam_tk/src/tracer_bringup/launch/tracer_hardware.launch.py` | 实车远程启动命令：`ros2 launch rslidar_sdk rslidar_slam_2dscan.launch.py`；该命令在车端 `~/rslidar_slam` 工作空间执行 |
| `rslidar_slam_tk/src/tracer_bringup/README.md` | 说明底盘、EKF、雷达驱动等在车端运行，备份没有打包这些完整工作空间 |
| `rslidar_slam_tk/src/tracer_slam/launch/slam.launch.py` | SLAM 输入为各车命名空间下的 `/scan`，雷达坐标系为 `tracerN/rslidar`；应用量程 0.6～8 m |
| `rslidar_slam_tk/src/tracer_slam/config/mapper_params_online_async.yaml` | SLAM 配置参考，未包含真实点云转换高度上下限 |
| `rslidar_slam_tk/src/tracer_description/urdf/tracer_v1.xacro` | Tracer 车型的传感器安装参考，不能直接当成当前 CAD AGV 的标定外参 |

**没有找到实车 `rslidar_slam_2dscan.launch.py` 本体，也没有找到其 `min_height/max_height`。** 此次保留原资料不变，没有连接或启动实车。另在 `/home/bing6866/桌面/laser_scan/pointcloud_to_laserscan/` 找到的是上游 rolling 示例，不能据此认定为实车配置，也没有把 rolling 代码用于 Humble。

## 2. 使用的 GitHub 项目

采用 ROS 官方维护的 [ros-perception/pointcloud_to_laserscan（Humble）](https://github.com/ros-perception/pointcloud_to_laserscan/tree/humble)，固定提交 `59bf996fb3ee7db0026a5cd3ce0d2a39d2e602ea`，包版本 2.0.1。它接收标准 `sensor_msgs/PointCloud2`，不绑定某个雷达厂商，因此适用于 RoboSense SDK 输出的 XYZ 点云，也适用于仿真点云。

源码随 UE 工作空间保存在 `demo_containerized/images/simulation/nav_stack/src/pointcloud_to_laserscan/`，包含许可证及 `UPSTREAM.md`。仅增加角度分箱索引的边界检查，处理浮点数舍入到 +π 时最后一个角度越界的问题；高度、距离过滤和最近点投影使用上游算法。

实车将来若接入，仍需 RoboSense SDK 先把 Helios 数据包解码成 PointCloud2；本转换包不负责硬件 UDP 包解析。本次 Gazebo 直接提供 PointCloud2 所需的三维几何，不启动硬件驱动。

## 3. 新数据路径

```text
simulation：AGV 的 16 线 GPU lidar
  └─ Gazebo /lidar16/points（PointCloudPacked）
       └─ ros_gz_net → UE 的 ros_gz_bridge
            └─ ROS /rslidar_points（PointCloud2，16 行）
                 └─ UE pointcloud_to_laserscan
                      └─ /scan（LaserScan，720 个角度）
                           └─ UE slam_toolbox → /map、map→odom
                                └─ oaitun_ue1 → RFsim → gNB → GTP-U → UPF → RCC/RViz

RCC 手动命令 → 同一 5G 用户面 → UE 扫描/命令看门狗 → Gazebo 底盘
```

AGV 建图时只桥接三维点云，不再把 Gazebo 的原生多行 LaserScan 当成二维 `/scan`。`/scan` 只有转换器一个发布者，避免旧平面扫描和新投影扫描混用。时间戳从原始点云保留到扫描；雷达坐标系沿用 `base_scan`，不另造冲突 TF。

大点云默认在 UE 内处理。RCC 的 RViz 增加了默认关闭的 `Helios16P Cloud (optional)`，需要看三维效果时才勾选；启用后会额外传输原始点云，可能降低 5G 下的显示流畅度。

## 4. 模型与转换参数

Helios 16 的名义规格为 16 线、垂直 −15°～+15°、垂直间隔 2°、水平 360°，10 Hz 对应约 0.2° 水平角分辨率；参考 [RoboSense 官方规格表](https://store.robosense.ai/products/helios-series?variant=44365449756725)。仿真据此采用 16×1800 点、每仿真秒 10 帧，实际墙钟帧率取决于机器负载。

| 配置 | 当前值 | 含义 |
|---|---|---|
| 仿真原始测距 | 0.12～20 m | 足够支持仓库内 8 m 的建图，不宣称复现硬件 150 m 全量程 |
| 雷达坐标系 | `base_scan` | 高度过滤以此坐标原点为基准，z 向上 |
| `min_height` | **−0.15 m** | 丢弃雷达原点以下超过 15 cm 的点，过滤地面 |
| `max_height` | **+0.35 m** | 丢弃雷达原点以上超过 35 cm 的点，减少过高设施的影响 |
| `range_min/range_max` | **0.6 / 8.0 m** | 与已找到的实车 SLAM 应用量程一致；它是应用过滤范围 |
| 水平扫描 | −π～+π，0.5° | 输出 720 个角度；每格取通过过滤的最近点 |
| `scan_time` | 0.1 仿真秒 | 与 10 Hz 输入相符 |
| `queue_size` | 4 | 限制等待队列；不积压长时间过期数据 |
| 无回波 | `+inf` | 该角度在过滤范围内没有可用点；不要求所有角度都有障碍 |

转换参数在 `.../nav_stack/src/ign_turtlebot/params/pointcloud_to_scan.yaml`。雷达几何在 `.../gazebo_launch/src/robosim_agv_description/config/simulation_parameters.json` 的 `mapping_lidar16`，由 `tools/agv/generate_models.py` 生成 `models/agv_lidar16/model.sdf`。

**高度上下限是本次选择的仿真初始值，不是恢复出的实车标定值。** 当前模型的雷达原点相对 `base_footprint` 高约 0.2524 m，车体落地后的地面通常在雷达坐标 z≈−0.28 m，低于 −0.15，因而被滤除。地面有坡度、雷达安装高度/俯仰改变时，需要重新检查高度带。此过滤带也可能漏掉过低或过高的障碍物，不能作为实车全高度安全避障方案。

模型仍排除本车 CAD 外观对虚拟雷达的遮挡，避免雷达罩造成无效自回波；保留 CAD 和底盘碰撞体。当前没有逐线硬件标定、逐点时间、去运动畸变、双回波、反射强度真实性或真实车体自遮挡仿真，适合验证当前低速底盘二维建图和通信流程。

## 5. 稳定性措施和检查方法

1. 转换和 SLAM 都使用 Gazebo 仿真时钟，保留点云时间戳；沿用传感器 Best Effort QoS。
2. SLAM 仅在建图运行，AMCL 仅在导航运行，避免争抢 `map→odom`。
3. 保留已修正的纯转向扫描接收设置：`minimum_travel_distance=0`、`minimum_time_interval=0.5` 仿真秒，适配本机 SLAM Toolbox 2.6.10 的行为。
4. UE 手动控制同时检查命令时效与有效扫描：命令中断 0.75 墙钟秒或有效扫描中断 2 墙钟秒时输出零速度。它不做自动避障。
5. 原始点云默认不跨 5G 发送到 RCC，减少不必要的数据负载。
6. UE 源码的两处构建目录同步；缓存构建和完整 UE 构建限制 C++ 编译并行度为 2，ROS 包顺序编译。

日常使用：

```bash
cd /home/bing6866/work/bing_work/robosim5g/demo_containerized
GPU_RUNTIME=runc ./mapping.sh start
./mapping.sh status
./mapping.sh teleop
# 慢速转一圈并逐步探索；保存前停车、退出操控
./mapping.sh save helios_map_01
```

停止建图会丢失尚未保存的内存地图。保存与导航操作详见 [建图使用说明](RoboSim5G_激光建图应用_使用与通信链路.md)。

本次隔离测试、实际点云几何与投影检查、RCC 控制运动/整圈转向、持续地图接收及 TUN ping 的结果在 [验证记录](../experiments/20261104_lidar16_mapping/result.md)。测试结论只覆盖记录中的本机仿真场景和时段；没有用仿真结果代替实车雷达标定与路测。

## 6. 这次新增和修改的文件

以下路径相对仓库；`S` 指 `demo_containerized/images/simulation`，`U` 指 `S/nav_stack/src`，`R` 指 `demo_containerized/images/rcc/rviz_rcc/src/rviz_launch`。

| 类型 | 文件/目录 | 作用 |
|---|---|---|
| 新增 | `U/pointcloud_to_laserscan/` | 固定版本的官方转换包、许可证、来源说明及边界修补 |
| 新增 | `U/ign_turtlebot/params/pointcloud_to_scan.yaml` | 点云高度、距离、角度、QoS 相关队列配置 |
| 新增 | `S/gazebo_launch/src/ign_turtlebot/models/agv_lidar16/model.sdf`、`model.config` | 建图专用 16 线模型，与原 AGV 共用 CAD、底盘和外参 |
| 修改 | `tools/agv/generate_models.py`、`S/gazebo_launch/src/robosim_agv_description/config/simulation_parameters.json` | 统一生成平面导航模型与 16 线建图模型 |
| 修改 | `S/gazebo_launch/src/ign_turtlebot/launch/gazebo_launch.launch.py` | 按机器人/应用选择 `agv_lidar16` 或原模型 |
| 修改 | `U/ign_turtlebot/launch/ros_gz_bridge.launch.py` | AGV 建图桥接三维点云，其他模式保留原平面桥接 |
| 修改 | `U/ign_turtlebot/launch/mapping.launch.py` | AGV 建图启动转换器后再供 SLAM 使用；扫描失效停车配置 |
| 修改 | `U/ign_turtlebot/params/slam_mapping.yaml`、`package.xml` | SLAM 应用量程与转换范围一致，声明新运行依赖 |
| 修改 | `U/ign_turtlebot/scripts/mapping_drive.py` | 增加有效扫描监测；无新扫描时停车 |
| 修改 | `R/rviz/agv_mapping.rviz` | 可选三维点云显示，默认关闭 |
| 修改 | `demo_containerized/mapping.sh` | `status` 增加 UE 原始点云 16 行检查 |
| 修改 | `tools/agv/rebuild_cached_images.py`、`S/images/ue_amr/Dockerfile` | 校验转换器可执行文件、限制编译并行度 |
| 同步 | `S/images/ue_amr/nav_stack/` | 与 `S/nav_stack/` 保持相同，覆盖 Gazebo 插件的 UE 构建路径 |
| 新增 | `tools/agv/test_lidar16_projection.py`、`tools/agv/validate_lidar16.py` | 隔离算法/失效保护检查及真实仿真点云/投影持续观察 |
| 更新/新增 | 本说明、建图使用说明、`experiments/20261104_lidar16_mapping/` | 配置来源、操作方法、检查证据与已知限制 |

没有更换 UE/gNB/UPF 的无线参数或 DDS 路由规则。保存地图位于 `demo_containerized/maps/helios16p_20261104.yaml/.pgm`；测试前地图另存为 `before_lidar16_20261104.*`。
