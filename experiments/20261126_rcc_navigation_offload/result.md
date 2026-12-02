# 导航控制迁移至 RCC · 阶段① UE 导航基线

**阶段①验收通过。** 2026 年 11 月 26 日，仓储 AGV 用默认地图在 OAI RFsim 环境下完成短程试跑。RCC 发目标，UE 执行并返回成功；车体随后保持静止。采用历史 E3 验证过的前进目标，统一使用 `map` 坐标。[任务工作流](../../docs/RoboSim5G_导航控制迁移至RCC_任务工作流.md) · [历史 E3](../20261028T081052Z/E3/result.md)

## 冻结的基线

| 项目 | 本次配置与实况 |
| --- | --- |
| 启动 | 开始时项目容器已停止。通过 `launch.sh` 冷启动 `CORE_NETWORK=oai`、`ROBOT_MODEL=agv`、`GPU_RUNTIME=runc`、`ROBOT_APP=navigation`、`SLAM_LOCATION=ue`、`MAP_FILE=`、`ROS_DOMAIN_ID=10`、`IGN_PARTITION=domain1`。 |
| 代码与镜像 | Git 基线 `a0f9211191494571257c72496613cbd3dbb4201c`。实际运行镜像短 ID 为 `simulation:latest` `52b832cca657`、`ue_amr:latest` `e46adfd3a493`、`rcc:latest` `a76d483db6f2`。完整 ID 与 OAI、DDS 容器一起存档。 |
| 世界与车体 | `world_only_oai.sdf` 加载仓储场景 `no_roof_small_warehouse.sdf`，导航模型为 `agv/model.sdf`，步长 1 ms。Gazebo 出生位姿为 `x=0 m, y=0 m, z=0.01 m, yaw=0 rad`。AMCL 自动初始化为 `map` 中的 `(0, 0, 0)`，发目标前实际定位也在原点附近。 |
| 地图 | UE `map_server` 实际加载内置 `map.yaml` 和 `map_rotated.png`，地图为 286 × 423 格、0.05 m/格，原点为 `(-7 m, -10.5 m, 0 rad)`。RCC 收到的地图数据和 E3 留存地图逐格一致。 |
| Nav2 | `params/agv.yaml`、两份地图文件、两份世界文件、SDF 和 URDF 共 7 项的 SHA-256 与运行容器内文件相同。实查控制器及速度平滑各为 20 Hz，使用仿真时钟。到达容差为 0.25 m、0.25 rad。AGV 配置的 DWB 线速度上限为 0.35 m/s，角速度上限为 0.60 rad/s。 |

[完整镜像和容器 ID](preflight/containers.txt) · [启动日志](preflight/launch.log) · [运行地图与参数校验值](preflight/nav-runtime.sha256) · [仿真文件校验值](preflight/gazebo-runtime.sha256) · [实际参数查询](preflight/runtime-params-direct.txt) · [地图加载与 AMCL 初始化日志](preflight/ue-nav-startup.log)

## 两端运行位置和通信

- UE 运行 Nav2 组件容器和 ROS/Gazebo Bridge，RCC 运行导航 RViz。地图服务、AMCL、规划、控制和 BT 导航五个节点在两端探针查询中均为 `active`，两端也都观察到 `/scan`、`/odom`、`/clock` 和 `map → base_footprint`。[UE 进程](preflight/ue_turtlebot-processes.txt) · [RCC 进程](preflight/rcc-processes.txt) · [UE 就绪](preflight/ue/summary.json) · [RCC 就绪](preflight/rcc/summary.json)
- DDS 图中 `/map` 由 `map_server` 发布，`/navigate_to_pose` 由 `bt_navigator` 提供，导航 `/cmd_vel` 的发布者来自 UE 的平滑及行为组件，订阅者为 UE Bridge。`/scan`、`/odom`、`/clock` 由 Bridge 发布，`/tf_static` 由 simulation 的 `robot_state_publisher` 发布。[端点、GUID 和 QoS](preflight/rcc-endpoints.json)
- UE 从 `10.0.0.2` 到 RCC 的 `192.168.70.151` 使用 `oaitun_ue1`。RCC 回到 UE PDU IP 的出口为 `eth0`，下一跳是 `192.168.70.134`。阶段①的网络证据覆盖路由、DDS 端点和真实业务。阶段③按计划采集迁移后速度与感知的逐样本路径证据。[UE 路由](preflight/ue-route.txt) · [RCC 路由](preflight/rcc-route.txt)

## 规划与单目标实测

| 验收项 | 结果 |
| --- | --- |
| 预规划 | 从实际定位原点附近到 A `(1.2 m, 0 m, 0 rad)` 规划成功，46 个路径点、约 1.20 m。以 A 为假定起点，到 B `(0 m, 0 m, 0 rad)` 的返程也规划成功，47 个路径点、约 1.20 m。两段路径的中心点在本轮地图和全局代价地图上均为空闲。 |
| 发送与返回 | 北京时间 10:51:35.224 从 RCC 发出 A，10:51:44.109 收到 `SUCCEEDED`，历时 8.885 墙钟秒，共收到 887 次反馈，恢复次数为 0。UE 对同一 UUID `3ed4a339897e426ba7e2fb088f945d50` 记录到执行中 `2` 和成功 `4`。 |
| 末态 | 定位估计末态约为 `(0.985 m, 0.001 m, -0.017 rad)`，距目标 0.215 m、朝向差 0.017 rad，均在该版本 Nav2 的到达容差内。 |
| 试跑后停车 | 随后在 UE 本地 `/odom` 观察 111 帧，首末帧相隔 4.16 墙钟秒。期间线速度、角速度和净位移均为 0。 |

本轮执行的唯一运动目标是 A。返程 B 本轮完成规划，历史 E3 实跑曾出现超时，后续包含转向的正式路线需要单独试跑。8.885 秒是这次端到端任务耗时。阶段⑤再按统一工况采集正式对照数据。[两段规划](plan/plans.json) · [规划时的地图](plan/map.json.gz) · [规划时的全局代价地图](plan/costmap.json.gz) · [RCC 目标回执](rounds/stage1_goal_a/rcc/goals.json) · [RCC 反馈事件](rounds/stage1_goal_a/rcc/events.jsonl) · [UE 同 UUID 事件](rounds/stage1_goal_a/ue/events.jsonl) · [停车采样](rounds/stage1_goal_a/ue-standstill.json)

## 交接

- 阶段②的短程直连验收可复用默认地图、出生位姿和目标 A。当阶段②需要验证转向，可先试跑当前 B 返程候选并记录实际车体动作。开始三组正式对照前再冻结共用完整路线。
- RCC 原就绪脚本的 action 检查调用 `ros2 action list --no-daemon`。本机 Humble 子命令拒绝这个参数，退出码为 2，因此启动日志会反复显示 action 未就绪并超时。RCC 端点探针实际找到了 action，本次目标成功完成。阶段②修改就绪逻辑时应选用可用的 action 就绪探测，并回归启动顺序。[现有检查，第 73 行](../../demo_containerized/images/rcc/wait_for_nav_stack.sh) · [本机 CLI 复现](preflight/rcc-readiness-cli.txt) · [RCC 启动日志](preflight/rcc-startup.log)
- 试跑后保留当前 UE 导航会话，小车在 A 附近停车。以后需要切回默认 UE 导航时，从项目根目录按现有 `CORE_NETWORK=oai ROBOT_MODEL=agv GPU_RUNTIME=runc ./demo_containerized/mapping.sh navigation` 入口操作。该入口会重启应用和本地 OAI 会话，切换前先收尾当前任务。[日常使用速查](../../docs/RoboSim5G_日常使用速查.md)
