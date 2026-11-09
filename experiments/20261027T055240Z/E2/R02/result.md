# E2 R02 实测结果

正式开始时间：2026-10-27 16:58:49（北京时间）。
Run ID：`20261027T055240Z_E2_R02_runef56877c1b`。

本轮正式采集 120 秒，之后继续接收 2 秒；两端共同开始，10 Hz，填充内容 256 B，QoS 为 best effort / volatile / keep last 10。

**结论：本轮双向探针均全部接收，且目标 sample/echo 在 TUN 与 gNB 的 GTP-U 内层逐一对应；在本轮完整公网采集中未发现该探针的直接 UDP/RTPS 旁路。**

| 探针方向 | 实际发送 | 唯一接收 | 接收率 | RTT P50（ms） | RTT P95（ms） | 最大 RTT（ms） | 最大接收间隔（ms） |
|---|---:|---:|---:|---:|---:|---:|---:|
| UE 发起的上行探针 | 1184 | 1184 | 100% | 16.277 | 25.698 | 50.819 | 137.857 |
| RCC 发起的下行探针 | 1184 | 1184 | 100% | 15.607 | 27.521 | 47.182 | 120.042 |

RTT 均为往返时延，不是单向上/下行时延。实际发送数以日志为准，未发出的样本不计作网络丢失。

## 数据路径证据

| 位置 | 上行 sample 唯一数 | 下行 sample 唯一数 | 说明 |
|---|---:|---:|---|
| UE TUN | 1184 | 1184 | 与发送和接收日志中的序号、源时间戳对应 |
| gNB GTP-U 内层 | 1184 | 1184 | 同一批 IP/UDP/RTPS 应用载荷 |
| UE 公网直接 UDP/RTPS | 0 | 0 | 未发现同一探针直接绕行 |

回显 echo 也全部对应；内层地址为 `10.0.0.2 ↔ 192.168.70.151`。三处 tcpdump 均报告 `0 packets dropped by kernel`。

公网 pcap 为合法零包文件。采集覆盖另由 [capture_timing.json](capture_timing.json) 的真实辅助进程起止及正常退出状态证明；不能把仅有 pcap 文件头本身当作覆盖证据。R02 起点来自停止前的实时 Docker inspect，终点来自 Docker die 事件；R03 起止均来自记录的 Docker 事件。

## 文件入口

- [summary.json](summary.json)：应用收发、RTT 和接收间隔。
- [path_evidence.json](path_evidence.json)：抓包与 CSV 的逐一匹配、报文 frame/seq 示例、哈希与覆盖依据。
- [ue.csv](ue.csv)、[rcc.csv](rcc.csv)：双方原始收发记录。
- `ue_tun.pcap`、`ue_public.pcap`、`gnb_gtpu.pcap`：三处完整原始抓包。
- [execution.json](execution.json)：实际路由、工具版本、探针哈希和执行状态。
- `*.tcpdump.log`：采集启动、捕获数和内核丢包计数。

## 结论范围

本轮验证的是指定 run ID 的诊断 ROS 探针，不能扩展为所有雷达/里程计/导航业务均已通过验证；远程导航和故障恢复继续由 E3、E4 验证。

运行中没有重启原有仿真、UE、gNB、核心网或 Nav2/Bridge 服务。由于终端无法免密 sudo，使用三个临时辅助容器共享目标网络命名空间抓包；接口、过滤器和探针参数与提纲一致，完成后均退出并移除。

旧 R02 尝试已归档到 `R02_previous_attempt_20261027T085817Z`，旧容器内 CSV 另存该目录；因旧 run.env 与 CSV 开始时刻不一致，未计入本轮统计。
