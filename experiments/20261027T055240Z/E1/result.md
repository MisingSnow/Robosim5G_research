# E1 实测结论与白话说明

本次结果目录：`experiments/20261027T055240Z/E1/`。

**本轮结论：UE 注册与数据会话建立有成功记录，双向 IP 连通性检查通过。两个方向各发送 60 次 ping，均收到 60 次回复，观察到的丢包率均为 0%。**

这里的“通过”只针对 E1。ROS 雷达、里程计、目标指令是否真的走 5G，仍由 E2 验证；远程导航和中断恢复分别由 E3、E4 验证。

## 1. E1 到底在做什么

可以把 E1 理解为：**确认车端已经接上网络，远程电脑和车端可以互相发探测包并收到回应。**

项目启动流程负责启动 UE、gNB、核心网和 ROS 程序。你执行的 E1 命令负责查看状态、保存证据，并通过 ping 发测试包；查看日志本身不会让 UE 重新注册，也不会重新配置小车。

先认清这几个名称：

| 名称 | 白话解释 | 本次对应 |
|---|---|---|
| RCC | 远程操作端，运行 RViz 等程序 | `192.168.70.151` |
| UE | 车端的 5G 通信程序，类似车载通信模块 | 在 `ue_turtlebot` 容器内，名称保留 TurtleBot 不影响当前 AGV |
| gNB | 仿真的 5G 基站 | `oai-gNB1` |
| UPF | 核心网里实际转发用户数据的部分 | `192.168.70.134` |
| `oaitun_ue1` | UE 的虚拟网络接口，供程序把 IP 包送入 5G 用户面 | 获得 `10.0.0.2/24` |

这里是 OAI RFsim 仿真环境。模型里小车能移动，与车端网络能否交换数据，需要分别验证。

## 2. 每一步做了什么，得到什么

### E1-1：查看容器、镜像和进程

目的相当于检查“各个环节有没有开机、运行的是哪个版本”。

- [containers.txt](containers.txt)：本次 UE、RCC、simulation、gNB、核心网等容器都有运行记录。
- [images.txt](images.txt)：保存实际镜像 ID 和容器启动时间，方便以后对照复现实验。
- [ue_processes.txt](ue_processes.txt)、[gnb_process.txt](gnb_process.txt)：保存无线程序和 Bridge 等进程的命令行。

这些说明组件有运行记录，但容器 Running/healthy 本身不能证明数据已经互通。Nav2 可由组合容器运行，不一定出现独立的 `controller_server` 进程名；本次 [ue.log](ue.log) 第 538 行记录了导航生命周期管理器的 `Managed nodes are active`，但远程导航任务仍需 E3 验证。

### E1-2：检查地址和“走哪条路”

地址相当于网络中收发数据的位置，路由则决定包下一步送去哪里。

本次 [ue_tun.txt](ue_tun.txt) 显示：

```text
inet 10.0.0.2/24 scope global oaitun_ue1
```

意思是车端的 TUN 接口获得了 `10.0.0.2`。`/24` 表示网段范围，不是 IP 地址的一部分；命令里填写 `AGV_UE_IP` 时只填 `10.0.0.2`。TUN 显示 `state UNKNOWN` 并不能单独判为故障，本次同时有 UP 标志、地址和后续成功收包。

两次路由查询的实测结果：

| 查询 | 保存的实际结果 | 说明 |
|---|---|---|
| RCC 去 UE | `10.0.0.2 via 192.168.70.134 dev eth0` | RCC 将去往 UE 的包交给 UPF |
| UE 以 `10.0.0.2` 为源地址去 RCC | `192.168.70.151 from 10.0.0.2 dev oaitun_ue1 table 9999` | 这一源地址的包选择 TUN 和路由表 9999 |

原始证据：[rcc_route_to_ue.txt](rcc_route_to_ue.txt)、[ue_route_to_rcc.txt](ue_route_to_rcc.txt)。[ue_rules.txt](ue_rules.txt) 和 [ue_routes.txt](ue_routes.txt) 进一步显示：源地址 `10.0.0.2` 会查表 9999，该表的默认出口是 TUN。`9999` 只是路由表编号，不是错误码。

因此，本轮所查询的路由符合预期；没有发现这两次 IP 探测的明显公网旁路迹象。任意 ROS 程序最终选用哪个源地址和出口，仍要抓它自己的实际数据验证。

### E1-3：查“注册”和“数据会话”日志

注册可以理解为“网络接受这台 UE”；数据会话获准则表示“为它建立可承载 IP 数据的会话并分配地址”。本次 [ue.log](ue.log) 有以下关键记录：

| 行号 | 关键记录 | 说明 |
|---|---|---|
| 164 | `Received Registration Accept` | UE 收到网络的注册接受 |
| 182 | `Received PDU Session Establishment Accept, UE IPv4: 10.0.0.2` | 数据会话获准，并得到地址 |
| 184 | `Interface oaitun_ue1 successfully configured` | UE 已配置 TUN 接口 |

`session_excerpt.txt` 是从原始日志筛出来的摘要，方便阅读，不是另一次接入实验。`rg` 或 `grep` 仅负责搜索文字，是否安装它们不改变 5G 接入状态。

**本轮记录的限制：**`gnb.log`、`amf.log`、`smf.log` 当前都是空文件，不能作为本轮独立的网络侧会话证据；接入证据主要来自 UE 日志，连通证据来自下面两次 ping。空日志不等于组件停止或会话失败。需要补齐时，应另存扩大时间窗口后的日志，并检查程序是否把日志写到了其他位置，保留本轮原始文件。

### E1-4：实际发包，确认对端会回复

ping 的一次成功，表示“探测请求过去了，对方的回复也回来了”。

- RCC 发起：向 UE 的 `10.0.0.2` 发请求，等待 UE 回复。
- UE 发起：用 `-I oaitun_ue1` 指定 TUN，向 RCC 的 `192.168.70.151` 发请求，等待 RCC 回复。这个参数让这次 UE 探测明确使用 TUN。

| 发起端及目标 | 发送 | 收到回复 | 丢包率 | 最小 RTT | 平均 RTT | 最大 RTT |
|---|---:|---:|---:|---:|---:|---:|
| RCC → UE | 60 | 60 | 0% | 3.752 ms | **11.133 ms** | 20.428 ms |
| UE（绑定 TUN）→ RCC | 60 | 60 | 0% | 4.089 ms | **10.121 ms** | 19.881 ms |

原始证据：[ping_rcc_to_ue.txt](ping_rcc_to_ue.txt) 和 [ping_ue_tun_to_rcc.txt](ping_ue_tun_to_rcc.txt)，两份文件的第 64～65 行是统计摘要。

看到这行：

```text
60 packets transmitted, 60 received, 0% packet loss
```

就是“发了 60 次，收到了 60 次回复，这一轮没有观察到丢失”。看到：

```text
rtt min/avg/max/mdev = 3.752/11.133/20.428/4.028 ms
```

依次是最小、平均、最大往返时间和波动统计。

RTT 是一次请求发出到回复回来花的总时间，所以 11.133 ms 不能写成“单向时延 11.133 ms”。0% 也只适用于本次各 60 次、每轮约 59 秒的采样，不代表以后永远没有丢包。

## 3. 实验结论

> 在 AGV 替换后的 OAI RFsim 场景中，UE 日志显示注册及 PDU 数据会话成功，分配地址为 10.0.0.2。路由查询显示 RCC 到 UE 经 UPF 转发，UE 以该地址发包时选择 TUN。RCC 与 UE 分别发起 60 次 ping，均收到全部回复，观察丢包率均为 0%，平均 RTT 分别为 11.133 ms 和 10.121 ms。本轮 E1 的接入与基础 IP 连通性检查通过。实际 ROS/DDS 业务的数据路径、远程导航和故障恢复分别留待 E2、E3、E4 验证。

E1 的 ping 数据用于评估基础 IP 连通性。ROS 探针 RTT 和导航成功率由后续各自的实验测量。

## 4. 以后结论写在哪里

**本文件就是本轮的结论记录：`E1/result.md`。** 原始 txt/log 是证据，本文件负责解释结果。截图放本次实验根目录的 `screenshots/`，建议至少保存 TUN/路由和两次 ping 统计。

后续补测时，在这里追加“补测时间、原因、操作、结果和新证据文件名”；不同轮次另建目录，保留本次原始文件。不要把旧的 60/60 直接改成下一轮数字而失去对应证据。

## 5. 实验图和逐包数据

![E1 双向 ping RTT 曲线与统计](figures/E1_ping_RTT.png)

[PNG](figures/E1_ping_RTT.png) 和 [SVG](figures/E1_ping_RTT.svg) 供查看，[逐包数据 CSV](figures/E1_ping_RTT_samples.csv) 可用于重新作图。横轴为各次测试的探测序号，纵轴为 RTT，两条曲线不代表同步采样的单向时延。
