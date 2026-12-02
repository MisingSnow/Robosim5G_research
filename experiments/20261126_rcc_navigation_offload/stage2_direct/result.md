# 导航控制迁移至 RCC · 阶段② Docker 直连验收

**阶段②通过。** 2026 年 11 月 26 日，在本机单车 AGV 仿真中，RCC 完成地图加载、AMCL 定位、Nav2 规划与控制。车辆沿阶段①默认地图完成直行与转向，并在另一目标行驶中收到取消后停车。抓包确认感知和速度指令经两端 Docker 网卡传输。OAI 后台和 UE 的 PDU 会话在试跑中保持接入。[阶段①基线](../result.md) · [任务工作流](../../../docs/RoboSim5G_导航控制迁移至RCC_任务工作流.md)

## 部署位置与运行入口

宿主机在项目根目录运行 `CORE_NETWORK=oai ROBOT_MODEL=agv GPU_RUNTIME=runc NAV_LOCATION=rcc NAV_LINK=direct ./demo_containerized/mapping.sh navigation`。切换会结束当前仿真应用并重新建立无线会话。用 `NAV_LOCATION=ue NAV_LINK=5g` 可从同一入口切回 UE 导航。检查镜像与自定义地图在切换前执行，实测不支持的链路模式和缺少的地图都被拒绝，三端容器 ID 及启动时间未变化。[日常使用速查](../../../docs/RoboSim5G_日常使用速查.md) · [无效链路预检](preflight/rejected-unsupported-mode.txt) · [缺失地图预检](preflight/rejected-missing-map.txt)

| 位置 | 实际职责 |
| --- | --- |
| RCC | `map_server`、`amcl`、`planner_server`、`controller_server` 和 `bt_navigator` 均为 `active`。`map_server` 独占 `/map`，AMCL 提供 `map → odom`。全局和局部代价地图均有持续更新，RCC 接受和处理导航目标。 |
| RCC 速度出口 | 速度平滑器和恢复行为都汇入 `/navigation/cmd_vel_raw`，保护节点检查目标与状态新鲜度，发带墙钟时间戳的 `/navigation/cmd_vel`。 |
| UE | UE 保留 OAI 进程、ROS/Gazebo Bridge 和速度保护。`ue_navigation_gate` 是底盘 `/cmd_vel` 的唯一发布者，本地桥接驱动车体。实际进程中 UE 无 Nav2。 |
| 仿真 | 仓库场景和 AGV 出生配置沿用阶段①。RCC 镜像中默认地图 YAML、栅格图和 `agv.yaml` 的 SHA-256 与阶段① UE 基线相同。 |

[RCC 进程](preflight/rcc-processes.txt) · [UE 进程](preflight/ue_turtlebot-processes.txt) · [DDS 发布端点](preflight/graph.jsonl) · [Nav2 生命周期和仿真时钟](preflight/plan/summary.json) · [RCC 地图与导航参数指纹](preflight/rcc-nav-runtime.sha256) · [最终就绪日志](preflight/rcc-startup.log)

首次切换时，RCC 的组件容器启动后未完成 Nav2 节点加载。改用 Nav2 官方独立进程启动后，旧 RCC DDS 配置仍出现生命周期服务的回复超时。RCC 导航改为经 Docker IPv4 连接发现服务的 UDP 配置后，两套生命周期管理均激活并通过完整就绪检查。后续 B、C 组应使用同一种 RCC 节点组织方式，记录它和原 UE 基线的差异。旧就绪探测的 `ros2 action list --no-daemon` 已换为 Humble 可用的 `NavigateToPose` 客户端检查。[首次启动](preflight/attempt1-rcc-startup.log) · [旧 DDS 下的独立进程启动](preflight/attempt3-rcc-startup.log) · [RCC 导航 DDS 配置](../../../demo_containerized/images/rcc/dds_navigation.xml)

## 规划、到达与取消

从原点附近预规划三段路线，长度分别约 1.20、0.80 和 1.30 m，随后按顺序执行。A 沿用阶段①的目标，C 增加转向。D 用于取消试验，让小车实际运动后定向取消同一 UUID。[三段规划](preflight/plan/plans.json) · [路线目标](goals-direct.json) · [取消目标](goal-cancel.json)

| 目标 | `map` 坐标 `x, y, yaw` | 结果 | 墙钟耗时 | 定位估计末态误差 |
| --- | --- | --- | --- | --- |
| A 直行 | `(1.20 m, 0.00 m, 0 rad)` | `SUCCEEDED` | 8.08 s | 0.207 m，0.040 rad |
| C 转向 | `(1.20 m, 0.80 m, π/2 rad)` | `SUCCEEDED` | 8.82 s | 0.204 m，0.033 rad |
| D 行驶中取消 | `(1.20 m, 2.10 m, π/2 rad)` | `CANCELED` | 发出后约 3 s 主动取消 | 取消前已经移动 0.278 m |

C 段的定位估计朝向改变了约 94°。两侧对 A 和 C 的 UUID 均记录到执行和成功，对 D 均记录到执行、取消中和已取消。D 的取消请求后，UE 在约 4 ms 观测到首条零速指令。按线速度小于 0.01 m/s、角速度小于 0.01 rad/s 且持续保持判定，车体约 2.81 墙钟秒停稳，相对取消前最后一帧里程计多走约 0.24 m。停稳后另观察 2.83 秒，净位移约 0.04 mm。仿真车体有减速度限制，车端指令归零和实际停车分别记录。这次是主动取消，阶段④再测受控断流与恢复。[成功回执](rounds/direct_motion/route/goals.json) · [取消回执](rounds/direct_motion/cancel/goals.json) · [RCC 实际速度和目标状态](rounds/direct_motion/rcc-motion.jsonl) · [UE 最终输出和车体里程计](rounds/direct_motion/ue-motion.jsonl) · [复算汇总](verification.json)

## Docker/IP 双向路径

UE 与 RCC 分别用 `192.168.70.150` 和 `192.168.70.151` 在 `phine-net` 通信。两端 `eth0` 的抓包共同覆盖约 50.95 墙钟秒，方向按端点地址区分。将实际 ROS 话题的发布端 GUID 与 RTPS 写入序号、分片编号和子消息摘要对应。同期 UE `oaitun_ue1` 按 UE PDU IP 与 RCC 地址过滤，捕获匹配的 RTPS 包为 0，三处采集器均报告内核丢弃为 0。[UE 路由](preflight/ue-route.txt) · [RCC 路由](preflight/rcc-route.txt) · [运行中 UE DDS 配置](preflight/ue-dds.xml)

| 实际业务 | 两个 Docker 接口匹配的记录 |
| --- | --- |
| `/scan` 上行 | 272 个写入序号对应的 1,360 条匹配分片记录 |
| `/odom` 上行 | 1,357 个完整样本 |
| Bridge 里程计 TF 上行 | 1,357 个完整样本 |
| `/navigation/cmd_vel` 下行 | 1,025 个完整样本。两端应用观测另按消息时间戳关联出 395 条内容一致的非零速度。 |

数目对应本轮过滤条件和抓包窗口。分片按子消息匹配，应用观测与抓包有不同的采样边界。原始 pcap 保存在本机 `captures/`，文件大小与校验值见复算汇总。外层采集命令返回过非零状态，原始目标回执、双端收尾记录、停车轨迹和抓包随后独立核验。[路径核验](path_audit.json) · [UE 网卡抓包统计](captures/ue_eth0.log) · [RCC 网卡抓包统计](captures/rcc_eth0.log) · [TUN 对照](captures/ue_tun.log) · [抓包校验值](verification.json)

## 交接

验收后通过正常入口切回 UE、再切回 RCC 直连，两次均取得完整就绪状态，分别确认 UE 原 PDU 地址配置和 Docker/IP 直连配置。隔离启动检查覆盖默认 UE 导航、UE/RCC 建图的节点归属和 RCC 指定保存地图。收尾时保留 RCC 直连会话，小车已因重开仿真回到出生点。[切回 UE 日志](preflight/rollback-ue-rcc.log) · [最终 RCC 直连就绪](preflight/final-direct-rcc.log) · [隔离兼容检查](preflight/launch-regression-matrix.json)

阶段③可以沿用已验的启动选择器、RCC 导航栈、两端速度保护、默认地图及 A、C 路线。阶段③重点是切换导航业务到 OAI 用户面，重新关联实际感知和速度，核对普通 Docker 接口的对照记录。阶段②的试跑用于功能验收，三组性能数据在阶段⑤按统一工况采集。
