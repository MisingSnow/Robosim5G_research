# 导航控制迁移至 RCC · 组会页纲与实测素材

**已确认 5 页正文、1 页答疑，正文约 5 分钟。** 从导航计算移到哪里讲起，再给出 5G 路径、断流停车和三组对照。组会听众先看到车端和 RCC 的分工，再看到运行证据和迁移的收益与代价。按组会PPTskill 的 16:9 蓝白模板排版，架构图、链路图和表格用可编辑元素。现有日志用来复画轨迹，停稳时间线和对照图来自本次实验。[任务工作流](../../../docs/RoboSim5G_导航控制迁移至RCC_任务工作流.md) · [组会工作流](../../../docs/RoboSim5G_Agent协作与组会汇报工作流.md)

## 当前展示版

2026-12-01 根据组会反馈修订为五页。更新后的顺序为部署分工、5G 感知与速度、断流停车、正式对照、实测结论。正式对照页合并任务与资源，附 R01-C 归档日志字段摘录。场景图来自 2026-11-04 的 Gazebo 历史截图，其余轨迹与统计来自对应实验。各页演讲者备注改为与修订版一致。[展示修订版](RoboSim5G_RCC导航迁移_组会展示版_修订版.pptx) · [历史场景原图](../../20261104_mapping_stall/gazebo_agv_before.png) · [正式轮日志](../../20261130_rcc_navigation_comparison/rounds/R01-C/route.jsonl)

## 首版正文页纲

| 页 | 标题 | 主结论与版式 | 一句口播 |
| --- | --- | --- | --- |
| 1 | 导航搬到 RCC，车端保留速度保护 | 迁移前后各一条可编辑控制链，突出地图服务、AMCL 与 Nav2 的运行位置，以及 UE 的校验、限速、超时发零和底盘执行。页脚列 RCC 和 UE 的实测进程证据。[UE 基线](../result.md) · [RCC 进程](../stage3_5g/preflight/repeat/rcc-processes.txt) · [UE 进程](../stage3_5g/preflight/repeat/ue_turtlebot-processes.txt) | “迁移前 RCC 给目标、UE 持续算速度。迁移后 RCC 负责定位、规划和速度控制，UE 校验并执行速度。” |
| 2 | 感知上行与速度下行经 5G 闭环 | 左侧画 UE TUN、gNB N3 GTP-U、UPF、RCC 的双向路径，标出 3 个抓包点。右侧用同轮仓库地图和出生点→目标 A→目标 C 的定位估计轨迹，配 113 帧激光、566 条里程计和 514 条非零速度的三点匹配数。脚注写阶段③单轮、28.34 墙钟秒。[5G 验收](../stage3_5g/result.md) · [同轮样本匹配](../stage3_5g/rounds/nav_5g_nat_path/path-audit.json) · [同轮轨迹图](assets/stage3-map-trajectory.png) | “这一轮直行和转向时，我在 UE、gNB 和 RCC 对上了同一份感知与速度消息，证明闭环确实经过 5G 用户面。” |
| 3 | 上行断由 RCC 发零，下行断由 UE 发零 | 停车时间线横跨主体，突出从断流生效算起，上行 0.90 秒持续发零，3.26 秒停稳，累计 0.305 米。下行 0.75 秒持续发零，3.48 秒停稳，累计 0.239 米。页脚交代恢复后保持静止，发送新 UUID 后才起步到达。[停车时间线](../../20261130_rcc_navigation_faults/assets/stop-timeline.png) · [验收记录](../../20261130_rcc_navigation_faults/result.md) | “两个方向各有自己的停车保护。链路恢复后，小车仍然停着，取消旧目标并发送新目标后才重新起步。” |
| 4 | 同图同路线，18 个正式目标全部到达 | 用大号可编辑表格呈现三组各 3 轮、6/6 个目标到达。A、B、C 墙钟中位分别为 20.18、16.87、20.76 秒，仿真中位为 9.28、9.43、9.15 秒。备注保留逐轮范围与 C/B 实时系数 0.440/0.559。[正式逐轮汇总](../../20261130_rcc_navigation_comparison/summary.csv) · [冻结协议](../../20261130_rcc_navigation_comparison/preflight/formal-freeze.json) | “三种部署都完成了同一路线。RCC 走 5G 时比直连多用约 3.89 墙钟秒，同期仿真运行速度也更低。” |
| 5 | RCC 5G 让车端减负，计算负载转到 RCC | 主图用 UE/RCC 分组点图或可编辑柱图。C 对 A，UE CPU 从 3.88 降至 2.21 逻辑核，下降 43.0%。UE 与 RCC 的逐轮合计中位从 5.74 到 6.09，增加 6.1%。旁边小表列 C 组上、下行 7.040/0.051 Mb/s，注明是双端 IPv4 总量，含时钟与 DDS 发现。CPU 与流量统一使用首个目标后 6 墙钟秒。[三组对照图](../../20261130_rcc_navigation_comparison/assets/comparison.png) · [组别统计](../../20261130_rcc_navigation_comparison/summary-groups.json) | “把导航移到 RCC 后，车端 CPU 少了约四成，RCC 的 CPU 占用增加。C 组上行主要携带时钟和感知，业务总量也随部署改变。” |

## 答疑备页

**测试口径和启动异常。** 只在被问及时展开。

- 5G 路径按 DDS 发布者、序号和完整载荷摘要关联三处。普通网卡对照结论限于审计窗口和已追踪的发布者。路径匹配数用于验证路由，计算端到端丢包率需要独立分母。[阶段③路径核验](../stage3_5g/rounds/nav_5g_nat_path/path-audit.json)
- 阶段④每个断流方向各有一个有效轮，断流约 6 秒。从最后有效输入到发零为 1.08/0.79 秒，从断流生效算起为 0.90/0.75 秒。恢复后旧 UUID 仍执行约 2.25 秒，车端保持静止。主动取消约 1.09 秒停稳，为转向起步的独立工况。迟到、重复和乱序过滤用隔离 ROS 域检验。[上行复算](../../20261130_rcc_navigation_faults/rounds/uplink/verification.json) · [下行复算](../../20261130_rcc_navigation_faults/rounds/downlink/verification.json) · [主动取消](../../20261130_rcc_navigation_faults/rounds/active-cancel/verification.json) · [指令过滤](../../20261130_rcc_navigation_faults/preflight/stale-isolated.json)
- A 到 C 的定位估计随导航回执与车体停稳时点变化。若问定位精度，使用地图坐标系下的估计口径。A 组下行的 95.9%–96.2% 字节来自携带 ROS 节点图的 DDS 数据包，C 组上行的 67.8%–68.2% 字节来自携带仿真时钟的包。两次 C 组启动预检超时发生在发目标前，均补采。另一个有效 C 轮在发目标前重启 RCC 并完成预检。结论覆盖本机单车 AGV、默认仓库地图和 OAI RFsim 场景。[正式试验与详细口径](../../20261130_rcc_navigation_comparison/result.md) · [C 轮重连记录](../../20261130_rcc_navigation_comparison/rounds/R03-C/rcc-startup-recovery.json)

## 实测素材索引

| 使用页 | 素材 | 来源与用法 |
| --- | --- | --- |
| 1 | [UE 基线](../result.md)、[RCC 进程](../stage3_5g/preflight/repeat/rcc-processes.txt)、[UE 进程](../stage3_5g/preflight/repeat/ue_turtlebot-processes.txt) | 按运行记录重画前后部署。只采用能证明地图、AMCL、Nav2 所在位置与车端保护职责的几行证据。 |
| 2 | [同轮轨迹 PNG](assets/stage3-map-trajectory.png)、[轨迹复算脚本](assets/plot_stage3_route.py)、[路径审计](../stage3_5g/rounds/nav_5g_nat_path/path-audit.json)、[实测轨迹采样](../stage3_5g/rounds/nav_5g_nat_path/goal-run/topics.csv)、[地图快照](../stage3_5g/rounds/nav_5g_nat_path/goal-run/map.json.gz)、[目标回执](../stage3_5g/rounds/nav_5g_nat_path/goal-run/goals.json) | 同源轮次 nav_5g_nat_path。用 AMCL 定位估计复画这轮直行与转向，图上区分发送目标和记录到的车体轨迹。 |
| 3 | [停稳时间线 PNG](../../20261130_rcc_navigation_faults/assets/stop-timeline.png)、[协议和时间口径](../../20261130_rcc_navigation_faults/protocol.md) | 两个 RCC 5G 故障轮的门控输出和 UE 里程计。速度线来自采样，横轴从各自断流生效开始。 |
| 4–5 | [正式对照 PNG](../../20261130_rcc_navigation_comparison/assets/comparison.png)、[正式逐轮 CSV](../../20261130_rcc_navigation_comparison/summary.csv)、[组别统计](../../20261130_rcc_navigation_comparison/summary-groups.json) | 从正式轮数据生成。全图可作核对和备页，正文用同源数据按任务和资源分别排版。11 行归档记录中包含 2 次启动预检记录，正式指标使用 9 个有效轮。 |
| 5、答疑 | [A 组下行归因样本](../../20261130_rcc_navigation_comparison/rounds/R01-A/downlink-breakdown.json)、[C 组上行归因样本](../../20261130_rcc_navigation_comparison/rounds/R01-C/uplink-breakdown.json) | 展示 6 秒窗口里的总量口径，以正式报告中的三轮范围为讲述口径。 |

本任务的阶段③至⑤归档中，路线素材来自同轮采样和地图。当前找到的 RViz/Gazebo 界面图属于历史工况，正文采用本轮轨迹图。组会展示版已完成，逐页短口播和证据出处在演讲者备注内。[初版 PowerPoint](RoboSim5G_RCC导航迁移_组会展示版.pptx)
