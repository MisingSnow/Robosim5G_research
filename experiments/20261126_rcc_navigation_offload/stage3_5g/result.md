# 导航控制迁移至 RCC · 阶段③ OAI 5G 验收

**阶段③通过。** 2026 年 11 月 26 日，在本机单车 AGV 仿真中，RCC 经 OAI RFsim 用户面完成直行和转向。UE 负责本地速度保护和 Gazebo 桥接。感知上行与速度下行的实际 DDS 样本在 UE TUN、gNB N3、RCC 三处核验通过。[阶段② Docker 直连验收](../stage2_direct/result.md) · [任务工作流](../../../docs/RoboSim5G_导航控制迁移至RCC_任务工作流.md)

## 部署与路线

以 `CORE_NETWORK=oai ROBOT_MODEL=agv GPU_RUNTIME=runc NAV_LOCATION=rcc NAV_LINK=5g ./demo_containerized/mapping.sh navigation` 启动。阶段③复用阶段②的镜像、默认地图、`agv.yaml` 和速度保护。UE 从 PDU 地址 `10.0.0.2` 到 RCC `192.168.70.151` 走 `oaitun_ue1`，RCC 到 PDU 地址则经 UPF `192.168.70.134`。已检查 UE 的 DDS 允许列表包含 PDU 和回环地址。RCC 的地图服务、AMCL、规划、控制与 BT 导航节点处于 `active`，UE 本地 `/cmd_vel` 的唯一发布者为 `ue_navigation_gate`。[就绪日志](preflight/repeat/rcc-startup.log) · [RCC 进程](preflight/repeat/rcc-processes.txt) · [UE 进程](preflight/repeat/ue_turtlebot-processes.txt) · [容器与镜像 ID](preflight/repeat/containers-5g.txt) · [UE 路由](preflight/repeat/ue-route.txt) · [RCC 路由](preflight/repeat/rcc-route.txt) · [UE DDS 配置](preflight/repeat/ue-dds.xml) · [地图和导航参数指纹](preflight/nav-runtime.sha256)

| 复跑目标 | `map` 坐标 `x, y, yaw` | 结果 | 墙钟耗时 | 定位估计末态误差 |
| --- | --- | --- | --- | --- |
| A 直行 | `(1.20 m, 0.00 m, 0 rad)` | `SUCCEEDED` | 11.27 s | 0.076 m，0.201 rad |
| C 转向 | `(1.20 m, 0.80 m, π/2 rad)` | `SUCCEEDED` | 14.57 s | 0.229 m，0.218 rad |

两端对两个目标均记录到同一 UUID 的执行和成功状态。两端应用记录按墙钟时间戳配对得到 514 条内容一致的非零远程速度，UE 同轮观察到本地速度输出与车体运动。最终 2 秒窗口内记录到 46 帧里程计，净位移为 0。仿真保留在 RCC 5G 模式，车停在 C 附近。[目标回执](rounds/nav_5g_nat_path/goal-run/goals.json) · [RCC 观测](rounds/nav_5g_nat_path/rcc.jsonl) · [UE 速度与里程计](rounds/nav_5g_nat_path/ue.jsonl) · [验收复算](verification.json)

## 5G 双向业务路径

抓包点为 UE `oaitun_ue1`、gNB `eth0` 的 N3 GTP-U 与 RCC `eth0`。N3 为 `192.168.70.160 ↔ 192.168.70.134` 的 UDP 2152。审计使用北京时间 **17:31:57.024 至 17:32:25.367** 的共同窗口，首个目标发送至最后结果后 0.5 秒，共 28.34 墙钟秒。按实际 ROS 端点对应的 DDS 发布者 GUID、写入序号和完整序列化样本 SHA-256 关联三点，DDS 分片先重组。五个采集点均报告内核丢弃为 0。[采集接口、过滤条件和状态](rounds/nav_5g_nat_path/collection.json) · [逐样本审计和校验值](rounds/nav_5g_nat_path/path-audit.json)

| 业务 | 方向 | 三处完整一致的样本 |
| --- | --- | ---: |
| `/scan` | UE → RCC | 113 |
| `/odom` | UE → RCC | 566 |
| 里程计 TF `odom → base_footprint` | UE → RCC | 566 |
| `/clock` | UE → RCC | 11,312 |
| `/navigation/cmd_vel` | RCC → UE | 571，其中 514 条为非零速度 |

上行数据经过 UPF 后，RCC 网卡上显示的源地址为 `192.168.70.134`。TUN 和 N3 中的内层源地址为 `10.0.0.2`，对应 DDS 样本内容一致。下行在 RCC 发往 `10.0.0.2`，经 N3 后进入 UE 的 TUN。同窗对照的 UE `eth0` 和 `eth1` 上均未发现表内业务的直连 RTPS 样本。审计结论覆盖上述话题和窗口，抓包匹配数用于路径核验。[UE 普通网卡 eth0](rounds/nav_5g_nat_path/captures/ue_eth0.log) · [UE 普通网卡 eth1](rounds/nav_5g_nat_path/captures/ue_eth1.log)

首轮 A、C 均成功，耗时 9.65 秒和 10.22 秒，也记录到三点一致的下行速度。首轮 RCC 过滤只包含 UE PDU 地址，漏掉了 UPF 改写源地址的上行包。确认地址后，从同一出生点复跑，补齐了表中的双向证据。两轮都保留。原始 pcap 存在各轮的本机 `captures/` 中。[首轮目标](rounds/nav_5g_a_c/goal-run/goals.json) · [首轮抓包审计](rounds/nav_5g_a_c/path-audit-incomplete.json) · [离线审计工具](evidence_tools/audit_5g_pcaps.py)

## 仿真时钟和扫描时间

主观测覆盖整轮路线及收尾。RCC 收到 182 帧 `/scan`，182 帧均能按其扫描时间查到 `odom → base_scan`。`/clock` 由 `ros_gz_bridge` 发布，发布端为 `RELIABLE/VOLATILE`，本次可见订阅端为 `BEST_EFFORT`，RCC 收到的时钟前进 17,180 次、回退 0 次。收尾又抽检 32 帧，每帧都能按同一帧的时间分别查到 `odom → base_scan` 和 `map → base_scan`。[整轮扫描和时钟记录](rounds/nav_5g_nat_path/rcc.jsonl) · [QoS 与两条 TF 链抽检](preflight/repeat/clock-qos-and-tf.json) · [只读观测工具](evidence_tools/observe_navigation.py)

## 阶段④交接

沿用本轮 RCC 5G 入口、地图、配置和证据采集点。下一阶段使用独立的低速轮次定向中断感知上行和速度下行，分别记录最后有效输入、车端零速、实际停车时间和距离，以及恢复后的新目标。阶段⑤按冻结工况另采性能对照。[日常使用速查](../../../docs/RoboSim5G_日常使用速查.md)
