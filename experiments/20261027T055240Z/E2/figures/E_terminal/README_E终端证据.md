# E 终端结果：PPT 图片与原始证据

推荐正文使用 [目标探针匹配结果](E2_E_01_public_matches.png)，附录使用 [采集覆盖与原始计数](E2_E_02_capture_records.png)。两张图均为 3200×1800 PNG，并提供 SVG。它们是实际保存数据的统计图，不是终端或 Wireshark 截图。

## PPT 可用表述

> 在覆盖正式测试窗口的三轮已保存抓包中，目标探针的直接 UDP/RTPS 匹配均为 0，未检出目标消息经 UE 公共接口直接绕行。

建议与 D（TUN）、F（GTP-U 内层）及双方收发日志的正向匹配证据放在同一页。空抓包或零匹配本身不足以证明整个 5G 路径。

## 统计口径

- 本工具重新解析三轮原始 ue_public.pcap，核对哈希、匹配结果和覆盖依据，与现有 path_evidence.json 一致。
- 公共接口 pcap 总包数统计整个抓包文件；目标匹配仅针对本轮 run_id 的正式 sample 与对应 echo，并包含 2 秒接收尾部。
- 匹配同时检查方向、消息种类、序号、源墙钟与单调时钟时间；不是只搜索一个序号。
- 四类目标为 up_sample、up_echo、down_sample、down_echo。up/down 表示最初发起端，不是 echo 实际传输方向。
- R01 原始公共 pcap 有 18860 条包记录，四类目标匹配均为 0。R02/R03 只有合法 pcap 文件头，均为 0 条包记录，另有采集生命周期覆盖记录。
- R02/R03 的 tcpdump 分别报告 received by filter 为 5/9，captured 均为 0，dropped by kernel 均为 0。这些计数口径不同，5/9 不能认定为目标探针，也不能从零包 pcap 推断接口完全没有流量。
- R01 未保存 tcpdump stderr，不补写内核丢包为 0。内核捕获丢包计数也不是网络丢包率。
- 生命周期起止记录证明采集辅助进程运行覆盖，不保证每个到达内核的包均已存盘；需要结合日志、路由、TUN/GTP-U 的完整目标关联理解。
- 本次检查直接 IPv4 UDP/RTPS，不覆盖 RFsim TCP、其他 ROS 业务、IPv6 或 IP/DDS 分片重组。结论使用“本次未检出”，不使用“任何情况下都不存在绕行”。

## 原始文件入口

### R01

- [原始公共接口抓包](/home/bing6866/work/bing_work/robosim5g/experiments/20261027T055240Z/E2/R01/ue_public.pcap)
- [路径审计结果](/home/bing6866/work/bing_work/robosim5g/experiments/20261027T055240Z/E2/R01/path_evidence.json)

### R02

- [原始公共接口抓包](/home/bing6866/work/bing_work/robosim5g/experiments/20261027T055240Z/E2/R02/ue_public.pcap)
- [路径审计结果](/home/bing6866/work/bing_work/robosim5g/experiments/20261027T055240Z/E2/R02/path_evidence.json)
- [采集覆盖记录](/home/bing6866/work/bing_work/robosim5g/experiments/20261027T055240Z/E2/R02/capture_timing.json)
- [tcpdump 原始日志](/home/bing6866/work/bing_work/robosim5g/experiments/20261027T055240Z/E2/R02/ue_public.tcpdump.log)

原始日志逐字摘录：

```text
tcpdump: listening on eth1, link-type EN10MB (Ethernet), snapshot length 262144 bytes
0 packets captured
5 packets received by filter
0 packets dropped by kernel
```

### R03

- [原始公共接口抓包](/home/bing6866/work/bing_work/robosim5g/experiments/20261027T055240Z/E2/R03/ue_public.pcap)
- [路径审计结果](/home/bing6866/work/bing_work/robosim5g/experiments/20261027T055240Z/E2/R03/path_evidence.json)
- [采集覆盖记录](/home/bing6866/work/bing_work/robosim5g/experiments/20261027T055240Z/E2/R03/capture_timing.json)
- [tcpdump 原始日志](/home/bing6866/work/bing_work/robosim5g/experiments/20261027T055240Z/E2/R03/ue_public.tcpdump.log)

原始日志逐字摘录：

```text
tcpdump: listening on eth1, link-type EN10MB (Ethernet), snapshot length 262144 bytes
0 packets captured
9 packets received by filter
0 packets dropped by kernel
```

E_terminal_data.csv 为三轮作图数据；E_terminal_recheck.json 保存重新审查结果及输入文件 SHA-256。

复现：

```bash
cd /home/bing6866/work/bing_work/robosim5g
/usr/bin/python3 tools/agv/plot_e2_public_evidence.py \
  --e2-dir experiments/20261027T055240Z/E2 \
  --output-dir /home/bing6866/文档/ChatGPT/robosim5G/outputs/E2_E_terminal_evidence
```
