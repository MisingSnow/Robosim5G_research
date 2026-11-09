# E2 三轮实验汇总

三轮正式窗口均为 120 秒，探针参数为双向 10 Hz、256 B 填充、best effort / volatile / keep last 10，末尾继续收包 2 秒。R01 为用户执行，R02/R03 为本次代执行。

**结论：三轮目标探针的双向接收率均为 100%；每轮目标 sample/echo 均在 TUN、GTP-U 内层及双方 CSV 中对应，完整公网采集中未发现同一探针的直接 UDP/RTPS 旁路。**

| 轮次 | 正式开始（北京时间） | 上行接收/发送 | 下行接收/发送 | 上行探针 RTT P95（ms） | 下行探针 RTT P95（ms） | 路径证据 |
|---|---|---:|---:|---:|---:|---|
| [R01](R01/path_evidence.json) | 2026-10-27 16:02:50 | 1187/1187 | 1186/1186 | 23.476 | 22.921 | 已核对 |
| [R02](R02/path_evidence.json) | 2026-10-27 16:58:49 | 1184/1184 | 1184/1184 | 25.698 | 27.521 | 已核对 |
| [R03](R03/path_evidence.json) | 2026-10-27 17:01:25 | 1188/1188 | 1186/1186 | 23.248 | 22.624 | 已核对 |

上、下行指 sample 发送方向；RTT 都包含请求与回显的往返过程，不能视为单向延迟。接收率用实际发送数量计算。

## 本次执行与保留记录

- [R02 结果说明](R02/result.md)、[R03 结果说明](R03/result.md)：测量值、路径证据、文件入口和范围。
- 原 R01 的 CSV/pcap/summary 未修改，新增逐包路径审查结果。
- 原 R02 尝试保留在 `R02_previous_attempt_20261027T085817Z/`，不并入三轮结果。
- 本次没有重启既有业务容器或无线/导航服务；临时探针和抓包辅助容器已退出。
- R02/R03 三处采集均记录内核丢包为 0；R01 未保存相应 tcpdump 计数日志，不补写此项结论。
- R02/R03 公网采集没有包，覆盖依据见每轮 capture_timing.json 与 [Docker 事件记录](capture_docker_events_ef56877c1b.jsonl)。

## 可用于 PPT 的表述

> 在本次 OAI RFsim 场景与诊断探针负载下，进行了三轮、每轮 120 秒的双向 ROS 通信测试，各轮应用接收率均为 100%。通过序号和源时间戳，将目标消息与 UE TUN、gNB GTP-U 内层报文对应，未发现同一探针的公网直接绕行。RTT P95 按轮次与发起端列出；这些数据为往返时延。

以上结果限于本次诊断探针和测试时段，不替代实际导航任务 E3 或故障中断恢复 E4，也不据此推断实网无线性能。

## 已制作的 PPT 图片

图片为 16:9、3200×1800 的 PNG，另有 SVG 矢量版本和作图数据 CSV。[图片使用说明](figures/README_图片用法.md)包含每张图的统计口径和可直接用于汇报的讲述。

| 建议位置 | 图片 | 展示内容 |
|---|---|---|
| 正文第 1 页 | [双向接收结果](figures/E2_01_delivery.png) | 三轮累计 7115/7115 条正式消息，每轮双向接收率均为 100% |
| 正文第 2 页 | [5G 路径证据](figures/E2_03_path_evidence.png) | 发送端、UE TUN、GTP-U 内层和接收端的逐条对应结果 |
| 正文第 3 页 | [RTT 分位数对比](figures/E2_02_rtt_percentiles.png) | 各轮、各发起端的往返时延 P50 与 P95 |
| 附录 | [逐条 RTT 曲线](figures/E2_04_rtt_traces.png) | 三轮 120 秒内全部正式 RTT 样本，未平滑 |

生成脚本为 `tools/agv/plot_e2_results.py`。作图仅使用正式 R01/R02/R03，不使用归档的旧 R02 尝试。

## E 终端：直接 UDP/RTPS 绕行检查

对三轮原始 `ue_public.pcap` 重新解析并核对哈希后，与现有路径审计结果一致：**在三轮已保存抓包中，四类目标探针的直接 UDP/RTPS 匹配均为 0，未检出目标消息经 UE 公共接口直接绕行。** 公共接口总包数与目标匹配数是不同指标。

| 轮次 | 整份公共 pcap 包记录数 | UE 发起 sample / echo 匹配数 | RCC 发起 sample / echo 匹配数 | 覆盖依据 |
|---|---:|---|---|---|
| R01 | 18860 | 0 / 0 | 0 / 0 | 报文时间范围 |
| R02 | 0 | 0 / 0 | 0 / 0 | 采集辅助进程起止、正常退出 |
| R03 | 0 | 0 / 0 | 0 / 0 | 采集辅助进程起止、正常退出 |

- 正文图片：[E 终端目标匹配结果](figures/E_terminal/E2_E_01_public_matches.png)。
- 附录图片：[采集覆盖与原始 tcpdump 计数](figures/E_terminal/E2_E_02_capture_records.png)。
- [三轮作图数据 CSV](figures/E_terminal/E_terminal_data.csv)、[原始证据入口与讲述说明](figures/E_terminal/README_E终端证据.md)。

R02/R03 原始日志中的 `captured` 均为 0，`received by filter` 分别为 5/9，`dropped by kernel` 均为 0。这些计数口径不同，5/9 不等于目标探针匹配数，也不等于已保存的 pcap 包数；不能据空 pcap 宣称公共接口无任何流量。采集进程覆盖不保证每个到达内核的包均已存盘，零匹配需与 D/F 和收发日志的正向证据结合。R01 未保存 tcpdump stderr，不补写内核丢包为 0。

本项仅审查指定 run ID、正式窗口和接收尾部内的直接 IPv4 UDP/RTPS，不覆盖其他 ROS 业务、RFsim TCP、IPv6 或分片重组。复现脚本：`tools/agv/plot_e2_public_evidence.py`。
