# 单车 SLAM 迁移至 RCC 验收

2026-11-24 在本机仓储 AGV、Gazebo Fortress、OAI RFsim 和 ROS 2 Humble 单车环境执行。用 `mapping.sh start rcc` 启动 16 线雷达建图，保持默认物理步长。UE 负责点云投影、ROS/Gazebo 桥接、限速和超时停车，RCC 运行唯一的 SLAM Toolbox 和 RViz。

| 项目 | 本轮结果 |
|---|---|
| 进程与地图 | RCC 运行一套 SLAM Toolbox，UE 无 SLAM。ROS 图中 `/slam_toolbox` 是唯一 `/map` 发布者，本机 RViz 订阅并记录加载地图 |
| 扫描与 TF | RCC 探针抽检 71 帧扫描，71 帧均可按扫描时间查询 `odom → base_scan`。UE 点云为 16 行，RCC 二维扫描为 720 角度 |
| 运动与地图更新 | RCC 发指令，小车前进 0.347 m 后原地转一周。已知栅格从 25,650 增至 39,057，RViz 更新为 275 × 324 栅格 |
| 车端超时停车 | 停发指令后约 0.75 墙钟秒在 RCC 观察到 UE 发布零速度，随后里程计确认停止 |
| 保存与重载 | 通过 `mapping.sh save rcc_offload_check_20261124` 保存，隔离的 Nav2 地图服务加载成功并保留未知区域 |
| 兼容入口 | 隔离容器里验证 UE 默认建图启动投影、SLAM 和控制看门狗 |

## 5G 上行核验

在连续 **45 墙钟秒**的共同窗口，在 UE 的 `oaitun_ue1`、gNB 的 N3 GTP-U 和 RCC 的 `eth0` 抓包。用 RCC ROS 图关联的发布端 GUID 定位 UE 的 `/scan` 和 Bridge 的 `/tf`，重组 DDS 分片后比对发布端序号和完整样本 SHA-256。对 TF 样本只统计 `odom → base_footprint`。

| 目标业务 | 三处完整关联样本数 |
|---|---:|
| `/scan` | 279 |
| `odom → base_footprint` TF | 1,769 |

五个观察点的 tcpdump 内核丢弃计数均为零。同期 UE 两个非 TUN 接口均未发现目标发布端的直连 DDS 数据样本或分片。结论覆盖本轮样本与观察点。Gazebo 的 URDF 静态外参由仿真端发布，未纳入上述 5G 归因。抓包关联数用于核验路径，业务丢包率与时延对照指标需要独立实验。

首轮发现缓存镜像拷贝 UE 接入等待脚本后缺少执行权限，致使 Bridge 在 TUN 就绪前启动。本轮构建恢复脚本权限，入口显式执行并检查接入等待结果。重试日志确认 UE 连通后才启动 Bridge。

[运行核验与 pcap 校验清单](verification.json) · [DDS 样本路径核验](path_audit.json) · [保存的地图](../../demo_containerized/maps/rcc_offload_check_20261124.yaml)。原始 pcap 在本目录的 `captures/`，由 Git 忽略。
