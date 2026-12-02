# 阶段⑤ · UE 与 RCC 导航 A/B/C 正式对照

2026-12-01 完成正式对照。三组各有 3 个有效轮，18/18 个目标到达。C 组验证了 RCC 导航经 OAI RFsim 持续完成同图直行和转向。完整任务结果、资源、路径匹配及异常均可按轮追溯。[正式逐轮汇总](summary.csv) · [组别统计](summary-groups.json) · [冻结协议与顺序](preflight/formal-freeze.json)

## 导航结果

同一仓库地图、AGV、1 ms 世界步长和出生位姿，每轮由 RCC 先发直行目标 A，再发转向目标 C。每个正式轮从重置仿真开始，三组轮换启动顺序。时间从首个目标发出算到末次回执，包含段间 2 墙钟秒。下表使用中位数 [最小值–最大值]，每组 n=3。[协议](protocol.md) · [目标坐标](route.json) · [默认地图和参数指纹](preflight/expected-runtime.sha256)

| 组别 | 整条路线成功 | 到达目标 | 墙钟耗时（s） | 仿真耗时（s） | 实时系数 | 恢复次数 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A UE 导航 · 5G | 3/3 | 6/6 | 20.18 [16.32–20.69] | 9.28 [9.18–9.52] | 0.455 [0.449–0.584] | 0 |
| B RCC 导航 · 直连 | 3/3 | 6/6 | 16.87 [15.87–17.67] | 9.43 [9.39–9.60] | 0.559 [0.531–0.605] | 0 |
| C RCC 导航 · 5G | 3/3 | 6/6 | 20.76 [19.78–21.81] | 9.15 [9.04–9.17] | 0.440 [0.420–0.457] | 0 |

任务完成以同 UUID 的 Nav2 回执判定。定位误差根据地图坐标系下的估计位姿另算，目标 C 的回执时与停稳后的结果分开记录。两条扫描 TF 链的分母是导航端在任务窗实际检查到的扫描。以下位置和航向误差为每组中位数。

| 组别 | 回执时 C 点误差（m / rad） | 停稳后 C 点误差（m / rad） | 有效扫描 | 扫描时刻 odom → base_scan | 扫描时刻 map → base_scan |
| --- | ---: | ---: | ---: | ---: | ---: |
| A | 0.245 / 0.074 | 0.210 / 0.089 | 280/280 | 280/280 | 280/280 |
| B | 0.248 / 0.098 | 0.205 / 0.109 | 285/285 | 285/285 | 285/285 |
| C | 0.244 / 0.056 | 0.198 / 0.059 | 275/275 | 275/275 | 275/275 |

## CPU 与双向 IP 流量

每组 3 个整窗。资源窗统一取首个目标发出后 6 墙钟秒。CPU 取容器累计 CPU 时间差除以墙钟秒，包含同容器的业务、观测进程和 UE 无线栈。流量按 UE 主接口上两端精确 IPv4 地址之和统计，使用 IP Total Length，包含分片、DDS 发现、时钟、感知与任务流量。表内为中位数 [最小值–最大值]。

| 组别 | UE CPU（逻辑核） | RCC CPU（逻辑核） | UE + RCC CPU（逻辑核） | UE → RCC（Mb/s） | RCC → UE（Mb/s） |
| --- | ---: | ---: | ---: | ---: | ---: |
| A | 3.88 [3.85–4.05] | 1.89 [0.35–1.97] | 5.74 [4.40–5.85] | 2.260 [2.184–2.678] | 10.693 [10.247–11.234] |
| B | 2.02 [1.99–2.03] | 4.56 [2.86–4.62] | 6.55 [4.89–6.64] | 9.087 [8.684–9.437] | 0.055 [0.055–0.056] |
| C | 2.21 [2.18–2.22] | 3.88 [3.79–3.90] | 6.09 [5.97–6.12] | 7.040 [6.668–7.336] | 0.051 [0.050–0.052] |

![任务耗时、容器 CPU 与双端 IP 流量](assets/comparison.png)

- **C 对 A。** 按组中位数，UE CPU 下降 43.0%，RCC CPU 上升 105.8%，两容器合计上升 6.1%。这是导航和车端保护职责一起变化后的部署比较。
- **C 对 B。** B、C 的定位与 Nav2 都在 RCC，车端速度保护都在 UE。B 保留 OAI 接入作为后台。C 整条路线的墙钟耗时中位数为 20.76 秒，B 为 16.87 秒。两组仿真实时系数中位数分别为 0.440 和 0.559，墙钟耗时包含 Gazebo 的运行速度和两段导航。单向网络时延需采用独立时间同步测量。
- **A 组下行来源。** 在三轮的 6 秒窗口内，携带 ROS 节点图 DDS 负载的数据包占下行 IPv4 字节的 95.9–96.2%。这一类负载包括 RViz 参与者反复发送的图信息。各轮按分片重组和 DDS 写入记录复算。[R01-A](rounds/R01-A/downlink-breakdown.json) · [R02-A](rounds/R02-A/downlink-breakdown.json) · [R03-A](rounds/R03-A/downlink-breakdown.json)
- **B 组上行来源。** 携带 /clock DDS 数据的包占上行 IPv4 字节的 68.0–68.3%。各轮归因保留包级重合情况。[R01-B](rounds/R01-B/uplink-breakdown.json) · [R02-B](rounds/R02-B/uplink-breakdown.json) · [R03-B](rounds/R03-B/uplink-breakdown.json)
- **C 组上行来源。** 携带 /clock DDS 数据的包占上行 IPv4 字节的 67.8–68.2%。各轮归因保留包级重合情况。[R01-C](rounds/R01-C/uplink-breakdown.json) · [R02-C-retry2](rounds/R02-C-retry2/uplink-breakdown.json) · [R03-C](rounds/R03-C/uplink-breakdown.json)

## 逐样本路径

从首个目标发出到末次回执后 0.5 秒，用 DDS 发布者 GUID、写入序号和完整载荷摘要对齐实际 ROS 样本。下表是各组 3 个有效轮的匹配数之和，覆盖对应接口和目标发布者。

| 组别 | 实际路径观察点 | 样本匹配 |
| --- | --- | --- |
| A | UE TUN、gNB N3、RCC | 目标请求 6，目标状态 12 |
| B | UE 与 RCC 的 Docker 网卡 | 扫描 294，里程计 1463，里程计 TF 1463，非零远程速度 879，时钟 29263 |
| C | UE TUN、gNB N3、RCC | 扫描 280，里程计 1400，里程计 TF 1400，非零远程速度 1117，时钟 28013 |

有效轮的对照接口均未捕获已审计发布者的绕行数据，五个抓包点的采集器内核丢弃计数均为零。跨点匹配用于确认路径，网络传输损失需要单独计量。每轮原始抓包保存在本机，哈希及大小在索引中。[R01-A](rounds/R01-A/network.json) · [R01-B](rounds/R01-B/network.json) · [R01-C](rounds/R01-C/network.json) · [R02-A](rounds/R02-A/network.json) · [R02-B](rounds/R02-B/network.json) · [R02-C-retry2](rounds/R02-C-retry2/network.json) · [R03-A](rounds/R03-A/network.json) · [R03-B](rounds/R03-B/network.json) · [R03-C](rounds/R03-C/network.json) · [抓包索引](preflight/pcap-index.tsv)

## 启动异常与收尾

正式采集中有 2 次启动预检未通过，均未发出目标。[R02-C](rounds/R02-C/rcc-ready.log) · [R02-C-retry1](rounds/R02-C-retry1/rcc-ready.log)
另有 R03-C 在车辆静止且未发目标时重启了 RCC，重新确认定位与同帧扫描 TF，按冻结的完整窗口采集。该轮的启动恢复记录和原始日志均已保留。[R03-C](rounds/R03-C/rcc-startup-recovery.json)

B 组试采阶段还出现过 RCC 资源包查找错误。采集工具随后改为读取 RCC 运行中的 rviz_launch 资源，地图和参数指纹与 UE 组一致。试采和正式记录分别统计。当前仿真保留在最后一个有效轮的 RCC 直连模式，车体已停稳。[启动及运行日志](formal-execution.log) · [试采逐轮汇总](pilot-summary.csv) · [终态核对](postflight/final-state.json)

复算从仓库根目录运行。逐轮脚本解析本机 pcap 和原始日志，随后生成汇总与图。

    stage=experiments/20261130_rcc_navigation_comparison
    python3 "$stage/evidence_tools/score_round.py" "$stage/rounds/R01-C"
    python3 "$stage/evidence_tools/summarize.py"
    python3 "$stage/evidence_tools/plot_comparison.py"

结论范围为本机单车 AGV、默认仓储地图和这两段路线。阶段⑥可用本报告及阶段④停车时间线制定汇报页纲。[阶段④停车与恢复](../20261130_rcc_navigation_faults/result.md)
