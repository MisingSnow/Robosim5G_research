# RoboSim5G 激光建图应用：启动、操作、保存与通信链路

日常命令及重复启动注意事项，统一看[项目使用速查](RoboSim5G_日常使用速查.md)。

本功能使用 ROS 2 Humble 的 `slam_toolbox` 做二维激光 SLAM。AGV 建图现在使用 **Helios 16P 规格的仿真 16 线点云 → 高度过滤 → 二维 `/scan`**，可选择在 UE 或 RCC 运行 SLAM。2026-11-24 已在当前 OAI 单 AGV 环境验证 RCC 建图，结果见下文。AGV 导航和 TurtleBot 仍使用原平面雷达。默认仍为导航应用，设置 `ROBOT_APP=mapping` 才进入建图。实车文件查找结果、参数选择及限制见 [16 线雷达适配说明](RoboSim5G_Helios16P点云转二维建图.md)。

## 建图与导航的区别

默认 UE 导航由 UE 加载已有地图、运行 AMCL 和 Nav2。RCC 的 RViz 提供目标入口和可视化。开启 RCC 导航时，地图服务、AMCL 和 Nav2 在 RCC 运行，UE 校验速度并经 Gazebo 桥接驱动车辆。RCC 导航可选择 Docker/IP 直连或 OAI 5G 链路。[导航位置选择与命令](RoboSim5G_日常使用速查.md)

建图时，选定端的 SLAM 节点根据 `/scan`、对应扫描时刻的 `odom→base_footprint` 里程计变换及雷达外参，边估计位姿边生成 `/map`，并发布 `map→odom`。默认 `SLAM_LOCATION=ue` 沿用 UE 建图，`SLAM_LOCATION=rcc` 在 RCC 建图。点云投影和手动驾驶看门狗始终在 UE 运行。仅有雷达扫描还不够，需要匹配不同位置的扫描并把它们放到同一张地图里。停车只能观察当前视野，需驱动车辆逐步覆盖仓库。

同一时刻只能有一个 `map→odom` 发布者：导航由 AMCL 发布，建图由 SLAM 发布。建图模式不会同时启动 AMCL、预存地图服务或 Nav2 导航控制器，也不会添加调试静态 `map→odom`。

## 计算与通信路径

```text
Gazebo 中的 AGV 16 线雷达/里程计
       │ Gazebo Transport，经 ros_gz_net
       ▼
UE 内 ros_gz_bridge：/rslidar_points、odom TF、/clock
       │ 本地 PointCloud2；默认不把大点云送往 RCC
       ▼
UE 内 pointcloud_to_laserscan：高度/距离过滤，生成 /scan
       │ 本地二维扫描
       ▼
UE 内 slam_toolbox（默认 ue 模式）：生成 /map、map→odom
       │ ROS/DDS，经 oaitun_ue1 → RFsim → gNB → GTP-U → UPF
       ▼
RCC 的 RViz：显示地图、激光、TF 和车模

RCC 键盘 → /mapping/cmd_vel → 现有 5G 用户面
       → UE mapping_drive_watchdog → /cmd_vel → 本地 Gazebo 桥接 → AGV
```

RCC 建图使用同一套车端感知和 5G 用户面，将 SLAM 输入送往 RCC：

```text
Gazebo → ros_gz_net → UE ros_gz_bridge
       → UE pointcloud_to_laserscan → /scan、odom TF、/clock
       → oaitun_ue1 → RFsim → gNB → GTP-U → UPF → RCC
       → RCC slam_toolbox → 本机 /map、map→odom → RViz / 地图保存

RCC 键盘 → /mapping/cmd_vel → 同一 5G 用户面
       → UE mapping_drive_watchdog → /cmd_vel → Gazebo → AGV
```

UE 模式由车端生成地图后上传；RCC 模式由 RCC 接收扫描和 TF 后生成地图，地图显示与保存均在 RCC 本地完成。原始 16 线点云继续在 UE 做高度、距离过滤与二维投影。两种模式共用手动速度命令下行、UE 限速和超时停车，以及 Gazebo 仿真时钟。

无线中断时，UE 模式的本地建图可继续处理仿真输入，RCC 显示和远程操控受影响；RCC 模式的建图还依赖扫描和动态 TF 持续上传。车模描述、静态 TF 等沿用 simulation 的独立发布路径。用户面路径验证需结合 TUN/GTP-U 抓包与目标业务消息关联，RCC 模式重点核对 `/scan` 和动态 TF 的上传。

2026-11-24 的本机验证确认，`slam_toolbox` 仅在 RCC 运行，RCC 本地 RViz 已订阅并显示地图。45 墙钟秒抓包窗口内，279 条 `/scan` 和 1,769 条 `odom→base_footprint` TF 样本，均按 RTPS Writer GUID、序号和载荷 SHA-256 在 UE TUN、gNB N3 GTP-U 内层、RCC 三处匹配。UE 其他接口未发现这些匹配样本，抓包内核丢弃为零。71 个扫描时间戳全部查到对应时刻 TF。

同轮功能测试完成约 0.347 m 前进和一整圈转向，地图已知栅格由 25,650 增加至 39,057，保存并重新加载 `rcc_offload_check_20261124` 成功。原默认 UE 建图入口通过隔离冒烟检查。上述数据分别来自抓包、TF 和运动检查窗口，完整条件及证据见[RCC 建图验证记录](../experiments/20261124_rcc_slam_offload/result.md)。

## 1. 更新镜像

本机新镜像已具备 RCC 建图支持，日常可直接进入第 2 节。旧镜像或业务代码更新后，在项目根目录、宿主机 Bash 执行下列命令。脚本复用本地 `simulation:latest`、`ue_amr:latest`、`rcc:latest` 及其中已安装的 ROS 软件，更新代码并生成 `:agv` 标签。`--activate` 保留旧镜像备份标签，并将新镜像设为默认：

```bash
cd /home/bing6866/work/bing_work/robosim5g
python3 tools/agv/rebuild_cached_images.py --activate
```

此缓存构建流程使用镜像中已有的 ROS 软件包。需要核对镜像能力时，可重复执行以下只读查询，UE 和 RCC 均应显示标记值 `1`：

```bash
docker image inspect ue_amr:latest rcc:latest \
  --format '{{.RepoTags}} {{index .Config.Labels "org.robosim5g.slam-location-selector"}}'
```

更新镜像标签后，现有业务容器在下一次任务启动时采用新镜像。入口会在停止当前任务前检查 RCC 模式的 UE/RCC 镜像能力，缺少支持时退出并提示更新。UE 接入检查失败时中止后续业务启动。重复运行构建命令会再次构建并生成备份标签，日常启动无需重复执行。

## 2. 启动建图

```bash
cd /home/bing6866/work/bing_work/robosim5g/demo_containerized
# 默认 UE 建图，兼容原入口
GPU_RUNTIME=runc ./mapping.sh start
# 显式选择 UE 建图，或由 RCC 模式切回 UE
GPU_RUNTIME=runc ./mapping.sh start ue
# RCC 建图，先完成镜像准备
GPU_RUNTIME=runc ./mapping.sh start rcc
```

以上按任务选择一条。GPU 配置沿用本机可用的选择；若平时使用 NVIDIA 容器运行时，可改为 `GPU_RUNTIME=nvidia`。核心网默认为 OAI，RCC 建图本轮适用当前 OAI 单车环境。

直接入口支持 `SLAM_LOCATION=ue|rcc`，例如在项目根目录执行 `SLAM_LOCATION=rcc ROBOT_APP=mapping ROBOT_MODEL=agv ./demo_containerized/launch.sh`。应用模式和 SLAM 位置经启动脚本、simulation 和 UE 插件传给对应容器；RCC 自动打开 `agv_mapping.rviz`，并在选定 RCC 时启动 SLAM。切换已有任务时使用 `mapping.sh start ue` 或 `mapping.sh start rcc`，让旧实例随原流程退出。

`mapping.sh start [ue|rcc]` 和 `mapping.sh navigation` 会先停止当前仿真、UE、RCC 和本演示 gNB，再由原有启动流程重新建立无线会话。这样可以避免只重建 UE、复用旧 gNB 时出现 TUN 存在但用户面不通的问题。当前单车、本地 OAI 部署还会先统一停止再启动 UPF、SMF、AMF，清理旧 PDU/GTP 会话；反复重连测试中曾出现旧隧道错误并导致转发中断，不能只用 TUN 存在或容器 healthy 判断通信正常。

正在建立的内存地图需先保存；磁盘地图、MySQL 用户数据库和其他核心网服务保留。默认 gNB 容器为 `oai-gNB1`，自定义名称时设置 `MAPPING_GNB_CONTAINER`。这是单车演示的完整重启入口，会短暂中断其 5G 会话；若由外部流程管理本地 OAI 会话服务，可用 `RESET_5G_SESSION=0` 跳过三项服务重启。其他 CORE_NETWORK 选项不执行此 OAI 服务重置。

首次启动与应用切换都需要等待 UE 完成接入、选定端的 SLAM 收到首批有效扫描和对应时刻 TF。`launch.sh` 默认 `ROBOT_APP=navigation`，保持原来的导航入口；为了使用完整的会话重启流程，应用切换请用 `mapping.sh`。切回 UE 建图用 `./mapping.sh start ue`，切换会开始新内存地图，原地图先保存。

RViz 的 Fixed Frame 为 `map`。刚启动、SLAM 尚未收到首批有效扫描时，可以短暂没有 map；不要人为添加静态 map→odom 来遮盖问题。`mapping.sh status` 会从 RCC 接收地图元数据用于检查：

```bash
./mapping.sh status
```

正常现象是 RViz 的 Global Status 为 `Ok`，`SLAM Map` 显示白色空闲区域、深色障碍物和灰色未知区域，红色激光点随车辆转动变化。继续驶入未探索区域后，地图的已知范围应逐步扩大；仅看到红色激光点不代表 SLAM 已经成功建图。

`status` 显示当前 SLAM 位置，还会在 RCC 检查 5 帧二维扫描，显示 `valid rays min/max`；两种 AGV 建图模式都在 UE 检查 `/rslidar_points` 的 `height`，应为 16。有效测距在本仓库内不应长期为 `0/0`。平面雷达的 `-inf` 表示低于最小量程；`+inf` 表示该角度没有可用回波。新转换器在高度/距离过滤后没有障碍点的角度也填 `+inf`，不要求 720 个角度全部为有限值。即使消息持续收到、RViz 的 LaserScan 显示 `Ok`，也可能所有测距均无效，地图因而无法扩展。

RViz 中新增的 `Helios16P Cloud (optional)` 默认关闭。需要观察三维点云时可勾选，但这会使 RCC 订阅 `/rslidar_points`，额外增加 5G 负载；正常二维建图只需保留 `SLAM Map` 和 `LaserScan`。

## 3. 从 RCC 驱动 AGV 建图

另开一个宿主机终端：

```bash
cd /home/bing6866/work/bing_work/robosim5g/demo_containerized
./mapping.sh teleop
```

保持焦点在这个终端，按住 W/S 前进/后退，按住 A/D 左转/右转。空格或 K 停止，Q 或 Ctrl+C 退出。也支持 I/J/K/L 和逗号后退。

默认速度为 0.20 m/s（由原先 0.15 提高）、转速 0.35 rad/s。可通过 `./mapping.sh teleop --speed 0.20 --turn 0.50` 指定速度，线速度上限 0.20 m/s、转速上限 0.50 rad/s；需要原来的慢速时用 `--speed 0.15`。先在旧操控终端 Q 退出，再运行新命令，不需要重新 `start`、重建镜像或丢弃当前地图；只保留一个操控实例。宿主机脚本显式传参，因此已运行的 RCC 镜像也可使用该默认速度和参数。

终端按键没有释放事件，程序在约 0.6 墙钟秒内没有新按键时改发零速度。UE 在 0.75 墙钟秒内没有收到新的远程命令时也改发零速度，并把速度限制在 0.20 m/s、0.50 rad/s 内；该计时不依赖 Gazebo 时钟。建图还检查新时间戳的 `/scan`：连续 2 个墙钟秒没有收到至少 10 条有效测距的扫描时，即使命令继续到达也输出零速度；新有效扫描到达后允许恢复。它不代替障碍物避让，手动建图仍需观察通道。

上述 m/s、rad/s 按仿真时间计算。2026-11-07 的只读抽样曾测得实时系数约 0.21，当时指令与里程计均达到指定速度，慢速感受主要来自仿真落后于现实。现在可以在建图已就绪时，不重启应用地选择当前世界的物理设置：

```bash
# 宿主机，项目根目录；以下按需选择，不要全执行
./demo_containerized/mapping.sh fast     # 1 ms → 4 ms；提高当前低速 AGV 建图的推进速度
./demo_containerized/mapping.sh perf     # 只读采样 15 墙钟秒，观察 real_time_factor / 扫描 / 地图
./demo_containerized/mapping.sh precise  # 按需恢复原 1 ms
```

`fast/precise` 使用 Gazebo Fortress 的 `/world/empty/set_physics` 服务，目标实时系数仍为 1；两种 SLAM 位置使用同一套设置，保留当前地图和业务会话。`perf` 在当前 SLAM 所在端执行，只读观察 15 墙钟秒。物理预设改变的是积分步长，保留点云 10 Hz、二维角度数与车辆限速。代价是物理时间分辨率由 1 ms 变为 4 ms；既有性能记录来自 UE 建图，RCC 模式效果应按当前运行重新测量。做物理精度比较或正式实验时需选择并记录一致设置。实现依据见 [Gazebo 6 UpdatePhysicsParams](https://github.com/gazebosim/gz-sim/blob/ign-gazebo6/src/SimulationRunner.cc)。

2026-11-09 同会话对比的实时系数为 **0.42→0.90**；同样 3 仿真秒的前进指令耗时由 **7.53 降至 3.29 墙钟秒**。转向、地图更新、扫描有效性和 TUN ping 另见 [提速验证记录](../experiments/20261109_mapping_speed/result.md)。性能随负载变化，不能只把 SDF 中目标实时系数写大就当作已经提速。设置仅作用于当前世界，新一轮 `start` 后需重新执行 `fast`；不需要为使用该命令重建镜像。

RCC 中所有原始点云显示都应保持关闭，包括自己额外添加的 `PointCloud2`。最小化 RViz 不会取消订阅。曾在提速时观察到 UE 报 `SDU buffer full`、新订阅者收不到数据和秒级 ping 延迟；重开仅显示地图/二维扫描的 RViz 后通信恢复。关闭原始点云显示后，UE 点云投影及选定端的 SLAM 继续运行。不要在拥塞时反复重启整个建图会话。

建议先在出生点缓慢原地转一整圈，覆盖车后和出生点周围，再按慢速、宽通道逐步覆盖环境，最后返回已扫描区域。当前雷达位于车前，仅向前短距离移动得到的地图可能不包含重启后的出生点，直接用于导航会出现机器人在地图边界外的提示。观察红色雷达点和地图是否吻合。

地图分辨率为 0.05 m。本机 SLAM Toolbox 2.6.10 的地图发布循环约每 2 个现实秒执行一次；扫描接收与插入则依据仿真时间，仿真变慢时内容变化也会变慢。重复发布同一张地图不表示扫描已成功加入地图。此版本由用户手动探索，不依赖 Nav2 Goal，也没有开启自动探索。

本机 SLAM Toolbox 2.6.10 的外层扫描门槛只检查平移，单独设置转角门槛仍可能漏掉原地转向。因此目前把 `minimum_travel_distance` 设为 0，使用 `minimum_time_interval=0.5` 将处理频率限制为每仿真秒最多 2 帧，保证原地转动也能入图。代价是静止时也会接收有效扫描，长时间不再建图时应先保存，再结束应用。实现依据见 [2.6.10 的 shouldProcessScan](https://github.com/SteveMacenski/slam_toolbox/blob/2.6.10/src/slam_toolbox_common.cpp)。

## 仿真雷达的本车外壳处理

AGV 的虚拟雷达原点位于 CAD Helios 外壳中心。实体 CAD 将雷达罩也画成了不透明几何；该位置的水平射线约 4.7 cm 就会与本车外壳相交，低于 12 cm 最小量程，可能造成大片乃至整帧 `-inf`。

模型生成器现使用 SDF 1.9 的可见性掩码：本车 CAD 外观使用标志位 1，虚拟 GPU 雷达使用掩码 4294967294，排除本车外观，继续探测仓库。GUI 仍显示完整车体，碰撞体和物理尺寸保留。平面导航雷达及新增的 16 线建图雷达均沿用此处理，属于理想化传感器；不模拟真实车体自遮挡，也不是已标定的实体 Helios。规则见 [SDF lidar visibility_mask](https://github.com/gazebosim/sdformat/blob/sdf12/sdf/1.9/lidar.sdf)。

此修正的诊断和回归结果见 `experiments/20261104_mapping_stall/`。更新前的局部地图和位姿图备份为 `maps/stall_before_20261104.*`；修正后重新开始建图，不把原局部图当作完整地图。

## 4. 保存地图

先停车，再在另一个终端执行：

```bash
cd /home/bing6866/work/bing_work/robosim5g/demo_containerized
./mapping.sh save warehouse_01
```

两种模式都在 RCC 运行地图保存程序，UE 模式订阅车端的 `/map`，RCC 模式订阅本机 SLAM 的 `/map`。`teleop`、`status` 和 `save` 的命令相同，地图输出到共享持久目录：

```text
demo_containerized/maps/warehouse_01.yaml
demo_containerized/maps/warehouse_01.pgm
```

YAML 保存分辨率、原点、图像文件名等信息，PGM 是栅格图像；两者需一起保留。相同名字已存在时脚本拒绝覆盖，请换名字。宿主机目录在 UE/RCC 中均挂载为 `/maps`，停止或重建容器不会删除已保存地图。

保存的是导航用的栅格地图，不是 SLAM 位姿图；新开一轮建图仍从新地图开始。

保存脚本显式使用 `free_thresh_default=0.196`、`occupied_thresh_default=0.65`，确保 PGM 灰色未知区域在 Nav2 重新加载时仍为未知。保存后应同时检查地图能否加载、未知区域是否保留，不能只看文件是否生成。此行为依据 [Nav2 Humble 的地图读写实现](https://github.com/ros-navigation/navigation2/blob/humble/nav2_map_server/src/map_io.cpp)，并已在本机实测。

## 5. 使用新地图导航

先退出键盘操控并确认地图已保存，再执行：

```bash
GPU_RUNTIME=runc ./mapping.sh navigation warehouse_01
```

该命令使用 `ROBOT_APP=navigation MAP_FILE=/maps/warehouse_01.yaml`，恢复 AMCL、地图服务和 Nav2，RViz 自动切回导航视图。需要在 RCC 运行导航时，在同一命令前加 `NAV_LOCATION=rcc NAV_LINK=5g`，使用 Docker/IP 直连时把 `NAV_LINK` 改为 `direct`。按需使用 **2D Pose Estimate** 对齐实际出生点，再通过 **Nav2 Goal** 下发目标。地图覆盖范围与机器人/障碍物余量仍会影响可达性。

如果希望恢复项目自带地图：

```bash
GPU_RUNTIME=runc ./mapping.sh navigation
```

## 文件改动入口

| 文件 | 作用 |
|---|---|
| `demo_containerized/mapping.sh` | 建图、操控、检查、保存和使用新地图导航的宿主机入口 |
| `.../ign_turtlebot/launch/nav_stack.launch.py` | 导航/建图互斥选择，导航支持 MAP_FILE |
| `.../ign_turtlebot/launch/mapping.launch.py` | UE 启动点云投影与手动控制看门狗，按选定位置启动 UE SLAM |
| `.../ign_turtlebot/params/pointcloud_to_scan.yaml` | AGV 建图的 3D→2D 高度、量程、角分辨率参数 |
| `.../nav_stack/src/pointcloud_to_laserscan/` | 固定 Humble 版本的官方开源点云转换包，UE 内编译运行 |
| `.../ign_turtlebot/models/agv_lidar16/` | 建图专用 16 线传感器模型；CAD 和底盘参数与 AGV 共用 |
| `.../ign_turtlebot/params/slam_mapping.yaml` | 雷达、TF、地图分辨率与匹配参数 |
| `.../ign_turtlebot/scripts/mapping_drive.py` | UE 接收远程手动命令、限速与超时停止 |
| `.../rviz_launch/scripts/mapping_teleop.py` | RCC 键盘控制 |
| `.../rviz_launch/rviz/agv_mapping.rviz` | 建图专用 RViz 显示与 QoS |
| RCC 的 `rviz_launch` 包、`wait_for_nav_stack.sh` | 按模式启动 RCC SLAM、RViz，检查地图及 TF 就绪 |
| `launch.sh`、`oai/docker-compose-ue.yml` | 传递 ROBOT_APP/SLAM_LOCATION/MAP_FILE，挂载持久地图目录 |
| 两个 ROS 包的 CMake/package.xml | 安装脚本与声明运行依赖 |
| `tools/agv/validate_mapping.py` | RCC 接收地图、短距离运动、地图更新与超时停车的功能检查；默认不移动车辆，`--drive` 才移动 |
| `tools/agv/validate_saved_map.py` | 隔离 ROS 域内检查地图服务加载和未知区域保留 |
| `tools/agv/test_lidar16_projection.py`、`validate_lidar16.py` | 隔离验证转换/失效停车；实测 16 线几何、时间戳、投影一致性与持续数据更新 |
| `generate_models.py`、AGV 的 `simulation_parameters.json`、`model.sdf/model.config` | 生成一致的 SDF 1.9 雷达可见性掩码，防止本车 CAD 雷达罩导致无效自回波 |

`images/simulation/nav_stack` 是 UE 业务源目录；`images/simulation/images/ue_amr/nav_stack` 为 UE 镜像构建副本，两份已同步。AGV 的 CAD 几何和碰撞体保留，雷达可见性按上文修正；DDS 和 5G 无线参数未更换，完整重启入口会清理本地 OAI 会话状态。

实现依据：[SLAM Toolbox Humble 启动文件](https://github.com/SteveMacenski/slam_toolbox/blob/humble/launch/online_async_launch.py)、[Humble 配置示例](https://github.com/SteveMacenski/slam_toolbox/blob/humble/config/mapper_params_online_async.yaml)。本机验证结果另见 [建图功能验证记录](../experiments/20261104_mapping/result.md)，需区分功能检查与真实 5G 用户面路径证据。
