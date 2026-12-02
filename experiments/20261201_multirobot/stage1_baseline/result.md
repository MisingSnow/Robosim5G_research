# 双车独立导航 · 阶段① 单车基线与双车试跑工况

**2026-12-01，阶段①通过。** 已冻结可恢复的单车工程基线，整理双车接口冲突清单，并在默认地图上静态筛选两条试跑路线。两车出生、定位和轨迹需要在阶段②用 Docker/IP 直连环境验证。本轮只读核对仓库、已归档实验和停止状态的容器，运行验收沿用下述历史证据。[双车任务工作流](../../../docs/RoboSim5G_双车独立导航_任务工作流.md)

## 1. 单车基线和复用证据

| 项目 | 冻结内容 |
| --- | --- |
| 源代码 | `main` 的 HEAD 为 `a0f9211191494571257c72496613cbd3dbb4201c`。另保存部署相关 17 个已修改文件和 3 个未跟踪文件的源补丁与逐文件 SHA-256。在临时目录以 HEAD 内容为底应用补丁，20 个文件均与当前工作区逐字节匹配。 |
| 容器与镜像 | `simulation:latest` 为 `8eab3bebf11e`，`ue_amr:latest` 为 `f019458a9b6d`，`rcc:latest` 为 `fb6bdd070785`。三者与单车验收的镜像 ID 一致。UE 和 RCC 的导航、建图能力标签均为 `1`。完整镜像 ID、相关容器状态及已选运行变量见基线清单。 |
| 当前现场 | 核对时相关容器均处于停止状态。留存的 simulation、UE 和 RCC 容器配置为 RCC 直连 `NAV_LOCATION=rcc NAV_LINK=direct`、默认地图和 ROS Domain `10`，对应上次对照结束的模式。 |
| 世界与车辆 | `world_only_oai.sdf` 的世界名为 `empty`，物理步长为 1 ms。Gazebo 启动后另加载 `no_roof_small_warehouse.sdf`，导航车使用 `agv/model.sdf`。单车出生 `(x, y, z, yaw) = (0, 0, 0.01, 0)`。停机容器内的世界、仓库、车模、启动文件和 UE 插件二进制均已与工作区比对。 |
| 地图与导航 | 默认 `map.yaml` 指向 `map_rotated.png`，分辨率 0.05 m/格，尺寸 286 × 423，原点 `(−7.00, −10.50, 0)`。地图 YAML、PNG 和 `agv.yaml` 在源目录、UE 构建副本及 UE/RCC 已安装包中均与正式对照指纹一致。两端已安装的速度保护程序也与源文件一致。 |

[机器可读基线清单](baseline.json) · [单车源补丁](single-car-source.patch) · [正式对照的参考指纹](../../20261130_rcc_navigation_comparison/preflight/expected-runtime.sha256) · [正式对照收尾状态](../../20261130_rcc_navigation_comparison/postflight/final-state.json)

| 已完成的单车验证 | 可复用结论 |
| --- | --- |
| RCC 直连 | 单车在 Docker/IP 上已完成 RCC 定位、导航和车端速度保护确认。可复用启动顺序、正常目标回执和直接链路观察点。 |
| RCC 5G | 正式对照 C 组 3/3 条路线和 6/6 个目标成功。逐样本在 UE TUN、gNB N3 和 RCC 匹配到 280 条扫描、1,400 条里程计、1,400 条里程计 TF、1,117 条非零远程速度。可复用同业务三点匹配和普通网卡对照方法。 |
| 停车与恢复 | 单车感知上行和速度下行各有一轮有效定向断流，分别在 3.260 和 3.477 墙钟秒开始持续停稳，累计停车距离 0.305 和 0.239 m。两轮链路恢复后保持停车，由新目标重新授权运动。可复用计时和判定方法，双车门槛在本任务试采后冻结。 |

[单车 RCC 直连](../../20261126_rcc_navigation_offload/stage2_direct/result.md) · [单车 5G 路径](../../20261126_rcc_navigation_offload/stage3_5g/result.md) · [正式 A/B/C 对照](../../20261130_rcc_navigation_comparison/result.md) · [单车停车与恢复](../../20261130_rcc_navigation_faults/result.md)

在宿主机的仓库根目录，基础环境停止时可由现有入口恢复**单车 RCC 5G**。同一入口设 `NAV_LINK=direct` 可恢复单车 RCC 直连。现有模式切换入口 `mapping.sh navigation` 会按现场状态停止应用并重置无线会话，切换前需确认目标结束与车停。[日常使用速查](../../../docs/RoboSim5G_日常使用速查.md)

```bash
CORE_NETWORK=oai ROBOT_MODEL=agv GPU_RUNTIME=runc NAV_LOCATION=rcc NAV_LINK=5g \
  ROBOT_APP=navigation MAP_FILE= ./demo_containerized/launch.sh
```

## 2. 双车接口冲突清单

| 接口 | 当前单车绑定 | 双车处理与核验 |
| --- | --- | --- |
| Gazebo 实体和输入输出 | 实体名固定取模型类型 `agv`。模型中的驱动、扫描、IMU、里程计和关节状态使用 `/cmd_vel`、`/scan`、`/imu`、`/odom`、`/odom/tf`、`/joint_states` 等共用名字。 | 分开模型类型和实体名，生成 `agv_1`、`agv_2`。在同一世界中逐车定义驱动和感知话题，避免两个 Gazebo 插件接收同一个速度输入。阶段②处理。 [Gazebo 启动](../../../demo_containerized/images/simulation/gazebo_launch/src/ign_turtlebot/launch/gazebo_launch.launch.py) · [AGV 模型](../../../demo_containerized/images/simulation/gazebo_launch/src/ign_turtlebot/models/agv/model.sdf) |
| Bridge、TF 与公共时钟 | Bridge 使用固定的 Gazebo/ROS 话题，将 `/odom/tf` 接到 ROS 的 `tf`，并桥接 `/clock`。车体使用 `odom`、`base_footprint` 等裸 frame ID，历史 5G 单车时钟经唯一 UE 到 RCC。 | 两侧话题、SDF/URDF、消息 frame 和 Nav2 参数同时逐车对齐，公共时钟由一个世界级桥接发布，向 RCC 和两车提供独立于任一车 UE 的时钟路径。逐车核对扫描时间点的 `odom_i → lidar_i` 和 `map → lidar_i`。阶段②处理。 [Bridge](../../../demo_containerized/images/simulation/nav_stack/src/ign_turtlebot/launch/ros_gz_bridge.launch.py) · [单车时钟观测](../../20261126_rcc_navigation_offload/stage3_5g/result.md#仿真时钟和扫描时间) |
| RCC 定位与导航 | 当前 RCC 启动一个 Nav2 实例。默认参数共用初始位姿、`/scan`、`/odom`、行动接口和坐标帧。就绪检查与 RViz 配置也以单车为对象。 | 在一台 RCC 上保留一个地图服务，两套 AMCL 和 Nav2 分别使用本车的感知、初始位姿、TF 和 action。各 AMCL 独立持有 `map → robot_i/odom`，逐车验收目标和取消。阶段②处理。 [RCC 启动](../../../demo_containerized/images/rcc/rviz_rcc/src/rviz_launch/launch/rviz_launch.launch.py) · [AGV 导航参数](../../../demo_containerized/images/simulation/nav_stack/src/ign_turtlebot/params/agv.yaml) · [RCC 就绪检查](../../../demo_containerized/images/rcc/wait_for_nav_stack.sh) |
| 速度保护与实验探针 | 速度保护写死 `/navigation/cmd_vel_raw`、`/navigation/cmd_vel`、`/cmd_vel`、Action 状态和车体 frame。已有 E3 探针按单车端点观测。 | 逐车绑定原始速度、远程速度、车端最终速度、action 状态和输入 frame。各保留一个最终速度发布者及独立的看门狗状态。探针按车记录轨迹与 UUID。两个 UE 构建路径的对应源文件需保持一致。阶段②处理。 [速度保护](../../../demo_containerized/images/simulation/nav_stack/src/ign_turtlebot/scripts/navigation_drive.py) · [导航探针](../../../tools/agv/e3_navigation_probe.py) |
| 容器与直连试验入口 | Compose 仅定义 `robot_1`，固定 UE 容器和仿真网地址。即使 `NAV_LINK=direct`，现有 UE 入口也会先等待 OAI modem 接入。`mapping.sh` 面向整套会话。 | 阶段②为双车确认专用 Docker/IP 入口，明确进程、网络地址和作用范围。阶段③用车辆清单统一生成配置与容器，逐车查停。共享世界、发现服务和 RCC 的生命周期单独管理。 [Compose](../../../demo_containerized/oai/docker-compose-ue.yml) · [应用切换](../../../demo_containerized/mapping.sh) |
| 5G 会话及路径 | OAI 世界只配置一个 UE 插件实例，插件写入公共 `UE_config.yaml` 和 DDS 配置，Compose 挂载同一 UE 配置。单车抓包确认 RCC 侧上行源地址会被 UPF 改写。 | 阶段③准备独立配置和容器。阶段④记录各 UE 实际 PDU 地址，在本车 TUN、N3、RCC 逐样本关联感知和速度，处理 UPF 改写并保存普通接口对照。若需改插件，核对 Gazebo 安装的二进制与源码对应。 [OAI 世界](../../../demo_containerized/images/simulation/gazebo_launch/src/ign_turtlebot/worlds/world_only_oai.sdf) · [UE 插件](../../../phine-plugins/src/phine_plugins/src/UE_plugin.cc) · [插件安装](../../../demo_containerized/images/simulation/gazebo_launch/src/ign_turtlebot/CMakeLists.txt) |

## 3. 阶段②候选起点与目标

Gazebo 出生位姿使用 `world`，AMCL 初值与目标使用共享 `map`。下表候选值以米和弧度表示。A 复用单车实测路线，B 选取另一条平行直行段并向相反一侧转向。

| 车 | Gazebo 出生 `(x, y, z, yaw)` | AMCL 初值 `(x, y, yaw)` | 目标 1 `(x, y, yaw)` | 目标 2 `(x, y, yaw)` | 静态足迹净空下界 |
| --- | --- | --- | --- | --- | --- |
| A | `(0, 0, 0.01, 0)` | `(0, 0, 0)` | `(1.20, 0, 0)` | `(1.20, 0.80, +π/2)` | 0.849 m |
| B | `(0, −3.50, 0.01, 0)` | `(0, −3.50, 0)` | `(1.20, −3.50, 0)` | `(1.20, −4.30, −π/2)` | 0.899 m |

将默认 PNG 按 YAML 阈值转成占用栅格，120,978 格与历史 RCC 5G 发布的地图逐格一致。以占用和未知格的边界为障碍，沿表中两段直线计算最小距离，再扣掉 AGV 足迹的 0.501 m 外接半径，得到表中静态净空。两条候选中心线至少相距 3.50 m，对应车体间隔下界约 2.50 m。这些数值按名义线段计算。阶段②需确认 B 的 `world` 与 `map` 位姿对应关系，并用两车的实际代价地图和 Nav2 规划轨迹重新核对净空及重叠执行窗口。[栅格复核值与坐标](baseline.json) · [历史地图](../../20261126_rcc_navigation_offload/stage3_5g/preflight/plan/map.json.gz) · [历史单车目标](../../20261130_rcc_navigation_comparison/route.json)

## 4. 阶段②交接与通过条件

1. 从本基线进入专用双车 Docker/IP 环境，先核对两车出生、实体与 Bridge 映射。运行两车 AMCL 前确认唯一 `/map` 和唯一 `/clock`，记录各车初始位姿、TF 发布关系和扫描时刻查询结果。
2. 先获取各段 `ComputePathToPose` 和两车的全局、局部代价地图，再执行前进、转向、停车测试。A 单独运动时 B 的位移应处于静止基线内，交换两车重复，最后给两车同时下发不同指令。
3. 为两车发送不同的独立目标，核对目标 UUID、反馈与轨迹。定向取消一车目标并确认另一车继续原任务。保存各车最终速度发布者、端点、两台车带时间戳的轨迹和 Docker 直连业务记录，再进入配置驱动启动阶段。[阶段②完整门槛](../../../docs/RoboSim5G_双车独立导航_任务工作流.md#2-阶段顺序与验收)
