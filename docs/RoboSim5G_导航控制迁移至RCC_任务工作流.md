# RoboSim5G 第二个任务 · 导航控制迁移至 RCC

**当前状态：阶段① UE 基线、阶段② RCC 直连、阶段③ RCC 5G、阶段④停车与恢复均已验收，阶段⑤ A/B/C 正式对照已完成。** 在现有仓储场景中，用一台仿真 AGV 和一张已验证的地图，把地图服务、AMCL 定位和 Nav2 规划、控制及恢复行为部署到 RCC。RCC 接收车端状态并持续计算速度，UE 负责接收、校验、限速、超时停车，再经桥接让 Gazebo 执行。任务完成时要能说明导航算在哪里、速度走哪条路径、断流时车怎样停，以及迁移对任务表现和开销的影响。[阶段① UE 基线](../experiments/20261126_rcc_navigation_offload/result.md) · [阶段②直连验收](../experiments/20261126_rcc_navigation_offload/stage2_direct/result.md) · [阶段③ 5G 验收](../experiments/20261126_rcc_navigation_offload/stage3_5g/result.md) · [阶段④停车与恢复](../experiments/20261130_rcc_navigation_faults/result.md) · [阶段⑤正式对照](../experiments/20261130_rcc_navigation_comparison/result.md)

工作环境沿用本机 ROS 2 Humble、Gazebo Fortress 和容器化 OAI RFsim。先用现有仓库默认导航地图核对路线，再固定地图用于三组对照。单车闭环验收完成后，成果可用作双车任务的基线。[通用 Agent 工作流](RoboSim5G_Agent工程与实验工作流.md) · [项目协作约定](../AGENTS.md) · [日常使用速查](RoboSim5G_日常使用速查.md) · [默认导航地图](../demo_containerized/images/simulation/nav_stack/src/ign_turtlebot/maps/map.yaml)

## 1. 现状与目标链路

在 UE 导航基线中，RCC 的 RViz 下发 `/navigate_to_pose`，UE 运行地图服务、AMCL 和 Nav2，连续速度命令留在 UE 和 Gazebo 之间。2026 年 10 月 28 日的 E3 正式五次目标均成功，另有一次补录超时取消。这份记录可用来选择基线路线和复用采集工具，当期部署对照另行采集。阶段③沿用 11 月 24 日建图时的 TUN/GTP-U 样本关联方法，已核验 RCC 导航的实际速度下行和感知上行。[E3 远程导航](../experiments/20261028T081052Z/E3/result.md) · [单车 RCC 建图验收](../experiments/20261124_rcc_slam_offload/result.md)

```mermaid
flowchart LR
    G["Gazebo · AGV 与传感器"] -->|"传感器、里程计和时钟"| U["UE · ROS/Gazebo 桥接"]
    U -->|"上行 scan、odom、动态 TF 和 clock"| R["RCC · 地图服务、AMCL、Nav2 与 RViz"]
    R -->|"下行远程速度"| W["UE · 速度校验、限速和超时停车"]
    W -->|"本地 cmd_vel 经桥接"| G
```

| 接口 | 目标部署及核验重点 |
| --- | --- |
| 感知与时间 | RCC 消费 `/scan`、`/odom`、里程计动态 TF 与同一 Gazebo `/clock`。按扫描时间检查 `odom → base_scan`，AMCL 就绪后再检查 `map → base_scan`。静态外参由仿真端 `robot_state_publisher` 发布，按实际拓扑登记来源和 QoS。 |
| 地图与导航 | RCC 加载固定地图，AMCL 独占 `map → odom`。地图、代价地图、规划、控制、恢复和 action 服务在 RCC，RViz 也在 RCC。正常下发、反馈、结果和取消要与同一目标 UUID 对应。 |
| 速度执行 | RCC 的控制、速度平滑和恢复行为最终经过同一远程速度出口。UE 在 RCC 模式下由一个本地保护节点向 `/cmd_vel` 写入最终速度，Bridge 消费该话题并驱动 AGV。用端点信息核对不存在第二条能绕过保护的控制路径。 |
| 断流保护 | 上行扫描、里程计、必要 TF 或时钟过期时，RCC 停发非零速度。下行失去有效命令时，UE 依据本地单调时钟发零。故障后让保护保持生效，待旧目标取消或锁定、链路与状态就绪后，由新目标授权恢复运动。 |

## 2. 阶段与验收门槛

| 阶段 | 本轮工作 | 验收与交付 |
| --- | --- | --- |
| ① 冻结 UE 基线 | 核对当前两端组件、DDS 端点、地图和实际镜像。保存 Git 基线、镜像 ID、地图 YAML 与栅格校验值、世界、出生位姿和 Nav2 参数。用默认地图先试规划并完成一个已知可达目标。 | 保存当前拓扑、就绪记录、起终点和目标 UUID。确认初始位姿、共用路线可达和恢复 UE 入口的方法。此次试跑用于确定工况。 |
| ② 接通 RCC 直连闭环 | 增加导航部署选择，复用地图、参数和正常启动流程。先在隔离或专用直连环境内验证 RCC 起栈，再接入 UE 速度保护与桥接，跑通直行和转向。 | RCC 的 `map_server`、`amcl`、`planner_server`、`controller_server`、`bt_navigator` 等进入 `active`，代价地图持续更新。UE 的 Nav2 不启动，`/map` 和 `map → odom` 各有唯一权威来源。保存两端进程与端点、一次到点及一次取消停车证据。 |
| ③ 接入 OAI 用户面 | 按正常 OAI 入口启动 RCC 模式。完整执行冻结路线，查证 `/scan`、`/odom`、里程计 TF 上行和远程速度下行，核对 `/clock` 的来源、QoS 与递增情况。 | 保存两端进程与生命周期、扫描时刻 TF、目标 UUID、两端速度与车辆轨迹。关键跨端业务有同一窗口内的样本关联，5G 组的目标样本经 TUN、N3 GTP-U 与 RCC，不从 Docker 直连接口绕行。 |
| ④ 验证停车与恢复 | 在独立低速仿真轮次分别中断感知上行和速度下行，再恢复通路。补测主动取消以及迟到指令。 | 上行中断须观察到 RCC 停发非零速度。下行中断须观察到 UE 从最后有效命令起计时并发零。两种工况都记录车辆实际停稳、恢复及新目标，按事先确定的时间和距离门槛判定。 |
| ⑤ 完成 A/B/C 对照 | 先试采验证数据覆盖，再按冻结的路线、时钟和有效轮规则采集三组。按原始记录复算任务、通信和资源指标。 | `result.md` 与 `summary.csv` 可追溯到每一轮原始记录。完整保留任务失败和故障异常，标明样本数、波动范围与结论覆盖的工况。 |

### 正常入口与回归

- 沿用 `ROBOT_APP=navigation`。`NAV_LOCATION=ue|rcc` 选择导航部署位置，默认 UE。RCC 模式用 `NAV_LINK=direct` 走 Docker/IP，`NAV_LINK=5g` 走 OAI RFsim，两者均用 `mapping.sh navigation [地图名]` 切换。选择器经 Compose 和 simulation 内的 UE 插件传至两端。RCC 安装同源导航参数和默认地图，也可读取 `/maps` 中的指定地图。[总入口](../demo_containerized/launch.sh) · [应用切换](../demo_containerized/mapping.sh) · [OAI Compose](../demo_containerized/oai/docker-compose-ue.yml) · [UE 启动插件](../phine-plugins/src/phine_plugins/src/UE_plugin.cc) · [RCC 镜像](../demo_containerized/images/rcc/Dockerfile)
- 以 `simulation/nav_stack` 中的现有配置为源，核对 UE 镜像构建副本和 RCC 的资源安装路径，同时验证普通构建和缓存构建。预检不支持的部署配置、地图缺失和镜像能力，避免无效切换中断已有会话。保留 RViz 先开放、就绪检查有界的顺序，支持在确有需要时设置初始位姿。[导航启动](../demo_containerized/images/simulation/nav_stack/src/ign_turtlebot/launch/nav_stack.launch.py) · [AGV 参数](../demo_containerized/images/simulation/nav_stack/src/ign_turtlebot/params/agv.yaml) · [缓存构建](../tools/agv/rebuild_cached_images.py) · [RCC 就绪检查](../demo_containerized/images/rcc/wait_for_nav_stack.sh)
- 回归默认 UE 导航、指定地图导航和 UE/RCC 两种建图入口。切换前取消目标、确认车停并保存所需地图和阶段数据。故障注入也单独开轮，记录作用范围和恢复条件。日常入口发生变化后更新速查和对应说明。

### 车端保护与路径证据

- 远程命令接口要能辨认时效与顺序，验收覆盖迟到、重复、断流和重连积压。UE 的超时从最后一条有效命令的本地单调接收时间起算，仿真时钟暂停时计时仍有效。若使用跨端发送时间判断命令年龄，先校验共同时间基准与误差。可参考建图看门狗的限速和单调时钟实现，导航的指令周期、有效期和停车界限根据阶段②③试跑记录，在定向故障验收前确定。[建图速度看门狗](../demo_containerized/images/simulation/nav_stack/src/ign_turtlebot/scripts/mapping_drive.py)
- 按业务方向和容器进程确认 DDS 发布者、订阅者、GUID 和路由出口。C 组同时保存 UE `oaitun_ue1`、gNB N3 GTP-U、RCC 接口及 UE 非 TUN 对照接口的原始记录。按发布者 GUID、序号和完整载荷或摘要关联同一样本，必要时重组分片。分别核对 RCC 发出与 UE 实收速度，并另存 UE 本地 `/cmd_vel` 与车体运动记录。[建图逐样本审计](../experiments/20261124_rcc_slam_offload/path_audit.json)
- 使用 E3 探针复用规划、目标 UUID、反馈、取消和轨迹记录，按部署模式调整端点归属与 UE 停车观测。已有 E2 抓包工具可继续检查诊断探针。导航业务使用上面的样本关联方法，避免把独立探针的路径当作速度路径证据。[E3 导航探针](../tools/agv/e3_navigation_probe.py) · [E2 抓包工具](../tools/agv/audit_link_pcaps.py)

## 3. 正式实验设计

| 组别 | 地图服务、AMCL 和 Nav2 | UE 与 RCC 的业务路径 | 用途 |
| --- | --- | --- | --- |
| A | UE | OAI RFsim | 同条件重测现有远程目标导航，速度闭环在 UE。 |
| B | RCC | 专用 Docker/IP 直连 | 建立 RCC 闭环的直连基线，速度经过与 C 相同的 UE 保护。 |
| C | RCC | OAI RFsim | 验证 5G 承载的 RCC 控制闭环。 |

**C 对 A** 比较完整部署方案，算法位置、跨网业务及 UE 保护链随方案变化。**C 对 B** 使用相同的 RCC 算法、UE 保护和 QoS，尽量保持 OAI 后台负载一致。若直连组的 OAI 运行状态有差异，报告该差异、Gazebo 实时系数及其对路径比较的影响。

B 需要专用 DDS 配置和路由，现有 UE DDS 配置仅开放 PDU 网段和回环。每轮预检业务出口，B 在直连接口核验实际感知与速度样本，C 在 TUN/GTP-U 观察点核验，并检查普通接口有无同一业务样本。[现有 UE DDS 配置](../demo_containerized/images/simulation/images/ue_amr/dds.xml)

- **固定条件。** 使用同一地图和参数版本、AGV 模型、初始位姿、目标与顺序、速度约束、物理步长、分支和对应镜像。保持 RViz 显示项与采集订阅一致，关闭额外高带宽显示。目标先在地图和代价地图检查可达性，冻结一条包含直行与转向的路线。在三组内分别记录活跃的 OAI 组件与宿主机负载。
- **窗口与轮数。** 每组先试采至少 1 轮。正式数据初定每组 3 个独立完整轮次，每轮按相同出生位姿重置，定位与状态输入稳定后完成同一预热。建议以 `A–B–C`、`B–C–A`、`C–A–B` 轮换顺序。任务窗口从首个目标发送至最后目标结束或终止，另记每个目标的接受、结果及末态。开销比较在试采时预先冻结同一业务阶段的采样窗口，注明提前终止时的覆盖情况。一并保存真实墙钟时长与 `/clock` 时长。
- **冻结判据。** 正式采集前在协议表填入目标超时、到达容差、有效扫描和 TF 条件、命令有效期、停稳定义、停车时间和距离上限。现有 AGV Nav2 的到达配置为 0.25 m、0.25 rad，可在试跑时核对实际生效值。其他门槛根据试采的命令/传感器间隔、实时系数与低速仿真任务要求确定，再固定全组口径。采集损坏或预检工况错误按预设规则标记并补采。采集完整的超时、取消、未到达和超界停车计入业务结果。
- **故障轮次。** 在可控低速路线的稳定运动段分别切断感知上行和速度下行。检查目标流确实中断、反向业务仍可观测，记录开始、持续时间和恢复点。整段上行中断用于验证组合断流，单项过期保护用单独输入试验验证。停车耗时使用同一单调时钟口径。恢复后先留出观察窗口确认旧目标不会自行继续，再发新目标。先做定向断流，再按研究问题安排延迟或丢包梯度。正常对照、定向故障和主动取消分别统计。

| 要回答的问题 | 主指标与口径 |
| --- | --- |
| 能否完成任务 | 到达数 / 发出目标数，接受、取消、超时及失败的计数，单目标和完整轮次的耗时，末态位置及航向误差、恢复次数。用定位 TF 算的是估计误差。若报告定位或跟踪真值误差，记录独立的 Gazebo 位姿参考、坐标对齐和对应时刻。 |
| 闭环何时失去新鲜数据 | 扫描年龄、扫描时刻的 TF 可用率、速度命令间隔及最大空档。给出样本数和分位数，明确对应的时钟。跨端单向时延须能证明时钟同步精度，任务耗时与链路时延分别解释。 |
| 断流后怎样停 | 上行侧记录扰动至 RCC 停发非零速度的时间。下行侧记录最后有效命令至 UE 第一条零速的时间。两类故障都记录扰动至车体实际停稳的时间和停车距离，结合 UE 输出与车体速度或位移判断，并记录恢复后首次非零命令对应的目标。 |
| 计算和流量怎样变化 | UE、RCC 分别取容器 CPU 累计核秒差 ÷ 墙钟秒，单位为逻辑核。对 OAI 组按实际 UE 与 RCC 端点分别累计 TUN 两方向 IPv4 Total Length，速率 = 字节 × 8 ÷ 墙钟秒 ÷ 10⁶，报告 Mb/s、字节量与实时系数。B 组在实际直连接口按同一 IP 口径统计。逐话题贡献用独立 DDS 归因。 |

## 4. 归档与交接

正式采集从 `experiments/<日期>_rcc_navigation_offload/` 建会话，每轮用独立 run ID。每轮结束时将必要原始记录写入持久位置并检查文件。大体积 pcap 按现有惯例保存在本机，在证据索引记录路径、大小和 SHA-256。正式计时结束后再集中截取画面。

| 产物 | 最少保存内容 |
| --- | --- |
| `result.md` | 版本、实验协议、各组配置、完成判据、异常、结果边界和证据索引。中断时记最后有效轮、车辆和会话状态、未完成配对与续做入口。 |
| `summary.csv` | run ID、组别、任务结果、墙钟与仿真时间、误差、CPU、双向字节与速率、验收状态和异常类别。保留逐轮数值，汇总报告样本数和波动。 |
| `rounds/<run_id>/` | 地图及参数指纹、两端节点和生命周期、路由与 DDS 端点、目标事件、轨迹、速度时间线、CPU 采样、抓包索引和复算记录。 |
| `assets/` | 当前任务的 Gazebo/RViz 画面、终端证据、轨迹、对照图和停车时间线。每项素材标注工况和 run ID。整理后的输出标为日志摘录并链接原始记录，历史画面注明日期与原工况。 |

暂停时停止排队新轮次，收尾当前目标、确认停车、持久化已有数据。续做先核对交接、版本和捕获完整性，符合协议的轮次直接复用。

## 5. 与 Agent 续做

用户给出当前阶段和本轮工作范围。Agent 根据已有资料确定实现与采集细节，保存验收证据并更新交接。涉及现有会话中断或故障注入时，先核对本轮授权和当前状态。
