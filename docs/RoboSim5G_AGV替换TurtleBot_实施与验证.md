# RoboSim5G：AGV 替换 TurtleBot 的实施与验证

本次按已确认的第一阶段实现：**两轮差速驱动、支撑脚轮、底盘移动、Nav2 导航，并接入现有 UE/5G 启动流程；XYZ 上装固定。** 已由现有 STEP 生成网格、URDF 和 Fortress SDF，**无需另行提供 URDF**。原始 SolidWorks/STEP 文件未修改。

![由原始 STEP 转换的 AGV 前后视图](assets/agv_model_preview.png)

## map 缺失与异常三角面的后续修复

- **map 坐标系**：原先 AMCL 等待 `/initialpose`，所以地图虽已加载，TF 中仍没有 `map`，Fixed Frame 下拉框也不会列出它。已为默认仓库出生点配置 `set_initial_pose: true` 和 `(x=0,y=0,yaw=0)`；回归测试明确禁止外部发送 `/initialpose`，仍成功建立 TF 并完成导航。修改出生点或地图时，需同步初始位姿，或在 RViz 手动输入 Fixed Frame=`map` 后用 **2D Pose Estimate** 修正。
- **突出的大片三角形**：原始 STEP 含 52 处 `#18446744073709551615` 无效引用。未经减面的网格也有异常；主要问题在下折式 KTH40 模组的无效面，减面不是根因。转换工具现在执行 BRep 面有效性检查，隔离 72 个无效面（其中该模组 58 个），保留有效几何并在 `cad_measurements.json` 中记录。预览直接渲染实际 STL，不再额外减面。
- **几何边界**：当前修复去掉异常三角片，不能凭损坏 STEP 补回所有缺面。要获得该模组完整精确的外观，应从 SolidWorks 重新导出 `KTH40铝体内嵌丝杆模组马达下折[KTH40-L6-250-BM-M10-C4].SLDPRT` 对应的 STEP；原始文件未被改写。
- 新模型和定位配置已重建到镜像。通过 `launch.sh` 重新创建容器才能应用；仅 `docker start` 旧容器仍会使用旧镜像内容。

## 已完成的主要改动

以下链接均指向源码入口；模型、导航与容器中的机器人选择统一使用 `ROBOT_MODEL`。

| 入口 | 改动与用途 |
|---|---|
| [robosim_agv_description](../demo_containerized/images/simulation/gazebo_launch/src/robosim_agv_description/) | 新增独立 ROS 描述包：主体与左右轮三份米制 STL、有效 URDF、测量报告与仿真参数；网格共约 12 MB。 |
| [AGV model.sdf](../demo_containerized/images/simulation/gazebo_launch/src/ign_turtlebot/models/agv/model.sdf) | 新增差速驱动关节、简化碰撞体、支撑接触、激光雷达和 IMU；XYZ 机构固定在主体。 |
| [Gazebo 启动](../demo_containerized/images/simulation/gazebo_launch/src/ign_turtlebot/launch/gazebo_launch.launch.py) | 默认生成 AGV，按选择加载对应模型和 URDF；为网格配置资源路径，保留 TurtleBot 入口。 |
| [导航启动](../demo_containerized/images/simulation/nav_stack/src/ign_turtlebot/launch/nav_stack.launch.py)、[agv.yaml](../demo_containerized/images/simulation/nav_stack/src/ign_turtlebot/params/agv.yaml) | 选择 AGV 参数，按真实外廓加至少 20 mm 余量设置多边形 footprint，并调整速度、加速度和避障参数。 |
| [ROS/Gazebo 桥接](../demo_containerized/images/simulation/nav_stack/src/ign_turtlebot/launch/ros_gz_bridge.launch.py) | 沿用 `/cmd_vel`、`/odom`、`/scan`、`/imu` 等接口；默认关闭静态 `map→odom`，交给 AMCL，避免 TF 冲突。 |
| [RCC Dockerfile](../demo_containerized/images/rcc/Dockerfile)、[RViz 启动](../demo_containerized/images/rcc/rviz_rcc/src/rviz_launch/launch/rviz_launch.launch.py) | 将 AGV 描述资源放入 RCC，使 RViz 能解析机器人网格和描述；OAI compose 先打开 RViz，再执行已有的有界就绪等待脚本，避免等待初始定位时看不到 GUI。 |
| [launch.sh](../demo_containerized/launch.sh)、[OAI UE compose](../demo_containerized/oai/docker-compose-ue.yml) | 传递 `ROBOT_MODEL`，默认 `agv`；容器名 `ue_turtlebot`、ROS 包名 `ign_turtlebot` 可继续使用。 |
| [tools/agv](../tools/agv/) | 提供 CAD 转换、SDF/URDF 同源生成、静态校验、隔离运动/导航测试及已有镜像离线更新工具。 |

导航源码以 `images/simulation/nav_stack/` 为准；`images/simulation/images/ue_amr/nav_stack/` 是构建副本，由现有流程或离线构建工具同步。

## 哪些来自 CAD，哪些是仿真初值

完整证据记录在 [cad_measurements.json](../demo_containerized/images/simulation/gazebo_launch/src/robosim_agv_description/config/cad_measurements.json)。来源 STEP 的 SHA-256 为 `e27576d34db80418a5e13a414b98e0c259a5f5c80bcbd3ed4f7aa4bddb0798e7`。

| 项目 | 当前值 | 性质 |
|---|---:|---|
| 整车长 × 宽 × 高 | 713.074 × 610.007 × 943 mm | 由当前装配姿态的 CAD 外廓得到 |
| 驱动轮半径 / 两轮中心距 | 62.5 / 517.4 mm | 根据轮毂轴线与轮胎曲面测量 |
| `base_link` 离地高度 | 62.5 mm | 左右驱动轮轴中点为原点 |
| 支撑轮等效接触半径 | 37.5 mm | CAD 脚轮轮胎尺寸；物理接触用低摩擦球近似 |
| 主体质量 / 每个驱动轮质量 | 40 / 1.5 kg | **仿真初值，未经称量** |
| 主体重心 / 惯性 | `base_link` 上方 0.22 m / 长方体与圆柱近似 | **仿真初值，未经 CAD 材料属性核实** |
| 最大线速度 / 角速度 | 0.35 m/s / 0.6 rad/s | **调试初值，不代表实车性能** |
| 线加速度 / 角加速度 | 0.25 m/s² / 0.5 rad/s² | **调试初值** |

坐标采用 X 向前、Y 向左、Z 向上。CAD 的 Y 为竖直方向，朝 Helios/D435 的 CAD −Z 方向约定为车头。轮胎在 STEP 中主要是曲面壳，已和轮毂一起单独提取；细小胎面文字省略，四组脚轮保留静态外观。

修改质量、重心、接触或运动限制时，先编辑 [simulation_parameters.json](../demo_containerized/images/simulation/gazebo_launch/src/robosim_agv_description/config/simulation_parameters.json)，再从仓库根目录执行：

```bash
python3 tools/agv/generate_models.py
python3 tools/agv/validate_agv.py static
```

`generate_models.py` 同时生成匹配的 SDF/URDF；Nav2 的 footprint、速度参数仍需与 `agv.yaml` 保持一致。现有网格已随包提供，正常构建无需安装 CAD 转换依赖。仅重新转换 STEP 时才使用 [prepare_cad.py](../tools/agv/prepare_cad.py) 和 [requirements-cad.txt](../tools/agv/requirements-cad.txt)。

## 传感器、里程计与仿真器范围

- 激光扫描是用于导航的**虚拟二维雷达**，安装参考为 Helios 外壳包围盒中心；没有精确复现 Helios 多线点云规格。
- IMU 是虚拟惯性传感器，安装位姿为仿真约定。D435 目前仅保留 CAD 外观，尚不产生 RGB/深度图。
- `/odom` 与 `odom→base_footprint` 来自 Gazebo 真值发布器；差速轮里程计单独输出到诊断话题。这版未模拟真实编码器误差和轮胎打滑。
- 使用 **ROS 2 Humble + Gazebo Fortress（`ign gazebo` 6.x）**。Gazebo 加载 SDF 1.8，`robot_state_publisher`/RViz 加载 URDF。SDF 的 `<friction><ode>` 是摩擦参数写法，不意味着改用 Gazebo Classic/ODE；不要将该模型改成 Classic 插件配置。

## 构建与切换

下面的路径以 `robosim5g` 仓库根目录为起点。可选择其中一种镜像构建方式。

**方式一：按源码常规构建。** 会构建 simulation、RCC 与 DDS 镜像；UE 逻辑沿用项目的 UE 镜像构建流程。

```bash
cd demo_containerized
./build_images.sh
```

**方式二：在已有本地镜像上离线更新。** 需要已存在 `simulation:latest`、`ue_amr:latest`、`rcc:latest`，不下载基础镜像或安装新系统包。

```bash
python3 tools/agv/rebuild_cached_images.py
```

上一步仅生成三个 `:agv` 标签。让标准启动流程使用新镜像时执行：

```bash
python3 tools/agv/rebuild_cached_images.py --activate --report /tmp/robosim5g-agv-images.json
```

`--activate` 会先保留原有镜像为 `*:before-agv-时间戳`，再将新镜像标为 `:latest`；只改变镜像标签，不自动启动或停止已有容器。报告保存旧镜像 ID 和备份标签。

本次已离线构建并激活三个默认镜像，旧镜像备份标签保存在验收报告的 `images.backup_tags`。原有演示容器未启动或删除。重新启动演示时，在 `demo_containerized` 中选择机器人：

```bash
# AGV：本次新增的默认模型
ROBOT_MODEL=agv CORE_NETWORK=oai GPU_RUNTIME=runc ./launch.sh

# 切回原有 TurtleBot
ROBOT_MODEL=turtlebot3 CORE_NETWORK=oai GPU_RUNTIME=runc ./launch.sh
```

`CORE_NETWORK=oai GPU_RUNTIME=runc ./launch.sh` 也会默认选择 AGV。这里继续使用项目已有核心网、UE/gNB、IP 和 DDS 通信配置。默认仓库按出生点自动初始化 AMCL；若手动移动机器人或修改地图/出生点，在 RViz 用 **2D Pose Estimate** 修正位置与朝向，再用 **Nav2 Goal** 发送目标。RCC 已改为先打开 RViz，再执行原有有界就绪等待；原等待脚本保留。

## 验收结果与复现入口

验证摘要见 [agv_validation_report.json](agv_validation_report.json)。当前已通过：

| 检查 | 结果与边界 |
|---|---|
| 静态一致性、Fortress SDF 解析、`check_urdf` | 通过；检查网格路径、关节树、惯性正定、SDF/URDF 坐标和导航轮廓。 |
| Fortress 中实际运行 | 前进、转弯、停止、`/odom`、激光扫描、IMU 和 TF 检查通过。 |
| Nav2 隔离导航 | 四面墙测试世界中 action 返回 `SUCCEEDED`；目标 `(1.5, 0.5, 0.3)`，修复后一键复验通过，位置误差 0.216 m、朝向误差 0.078 rad；未发送外部初始位姿消息，约 11 s 完成。 |

推荐从仓库根目录使用一键容器验收；需要本地已构建的 `simulation:agv` 和 `ue_amr:agv`，不会拉取或构建镜像，只创建隔离的临时测试容器：

```bash
python3 tools/agv/check_in_docker.py --report-dir /tmp/robosim-agv-check
```

该工具依次检查模型、运动/传感器/TF 和 Nav2，报告写入指定目录。源码入口为 [check_in_docker.py](../tools/agv/check_in_docker.py)。也可以仅复现静态检查：

```bash
python3 tools/agv/validate_agv.py static
```

在已经 source ROS 2 Humble、安装 Fortress 和 ROS/Gazebo 桥接的仿真环境内，可运行隔离运动检查：

```bash
source /opt/ros/humble/setup.bash
python3 tools/agv/run_smoke.py --report-dir /tmp/agv-smoke
```

导航检查使用 [run_nav_smoke.py](../tools/agv/run_nav_smoke.py)：先以 `run_smoke.py --hold-seconds 240` 保持隔离仿真，再在具备 Nav2、共享同一网络命名空间的 UE 环境中运行该脚本，使用相同 `--domain-id 87`。脚本会建立匹配四面墙的测试地图；不要将隔离检查结果套用于默认仓库地图。

**尚未将默认仓库场景、完整 UE→gNB→核心网→RCC 的 5G 链路或网络中断恢复作为本次已通过的实测。** 当前完成了机器人资源与既有链路的接口适配，完整 5G 验收仍需在生产演示流程中进行。后续若需要实车对应的动力学或 XYZ 独立运动，应继续补齐实测质量/重心/驱动参数和各轴关节定义。

换车后的完整通信验收可按 [5G 通信验证实验与 PPT 提纲](RoboSim5G_AGV换车后_5G通信验证实验与PPT提纲.md) 执行，包含双向数据路径、远程业务、中断恢复和同负载车型对比，以及汇报所需的证据与结果表。
