# AGV 换车后的 5G 通信验证实验与 PPT 提纲

本方案用于回答：**把 TurtleBot 换成 AGV 后，RCC 与车端的 ROS 业务能否经现有 5G 用户面双向通信，并在无线链路恢复后重新通信？**

状态：已提供 E1～E4 详细操作流程与可运行的双向 ROS 探针。**E1 已完成，见 [E1 实测结论](../experiments/20261027T055240Z/E1/result.md)；E2 的 R01～R03 已完成双向收发和 TUN/GTP-U 路径核对，见 [E2 三轮汇总](../experiments/20261027T055240Z/E2/result.md)。E3 已于 2026-10-28 执行：预定五次远程导航均成功，另一次补录目标超时取消，见 [E3 实测结果](../experiments/20261028T081052Z/E3/result.md)。E4 尚待执行。** E2 结论限于本次诊断探针。现有 [AGV 验证报告](agv_validation_report.json) 记录的是隔离环境的模型、运动、ROS/Gazebo 桥接与 Nav2 结果，不替代完整链路业务与故障恢复验证。

## 1. 先分清两条通信路径

当前部署依据 [OAI UE compose](../demo_containerized/oai/docker-compose-ue.yml) 和 [Gazebo 启动文件](../demo_containerized/images/simulation/gazebo_launch/src/ign_turtlebot/launch/gazebo_launch.launch.py)：

| 所在位置 | 运行内容 | 实验中的角色 |
|---|---|---|
| `simulation` 容器 | Gazebo、AGV、传感器、robot_state_publisher | 仿真与模型发布 |
| `ue_turtlebot` 容器 | OAI UE、ROS/Gazebo Bridge、Nav2 | 车端通信和导航计算；保留旧容器名不影响使用 AGV |
| `rcc` 容器 | RViz、远程 ROS 客户端 | 下发目标、接收反馈与传感器数据 |
| `oai-gNB1` 和核心网容器 | gNB、AMF/SMF/UPF 等 | 无线接入、会话与用户面转发 |

```mermaid
flowchart LR
    G["simulation：Gazebo / AGV"] <-->|"Gazebo Transport / ros_gz_net"| B["UE 容器：Bridge + Nav2"]
    B <-->|"ROS/DDS：待验证的用户数据路径"| T["oaitun_ue1 / OAI UE"]
    T <-->|"RFsim"| N["gNB"]
    N <-->|"GTP-U"| U["核心网 UPF"]
    U <-->|"IP / DDS"| R["RCC / RViz"]
    D["Discovery Server"] -. "发现信息" .-> B
    D -. "发现信息" .-> R
```

图中的 5G 数据路径是实验要验证的对象。当前源码配置了 UE DDS 的接口白名单、RCC 到 UE 网段的 UPF 路由，但仍须检查实际 UE 路由与真实 ROS 报文，尤其要排除 UE 到 RCC 直接走 Docker 公网的情况。

**容易误判的现象：**

- Nav2 和 Bridge 都在 UE 内，自动导航中的 `/cmd_vel` 可以留在容器内部。断 5G 后，AGV 可能继续已接受的任务。实验检查远程新消息是否中断，不把“车必须停车”作为链路判据。
- Bridge 与 Gazebo 通过 `ros_gz_net` 通信，这部分正常不能证明 5G 正常。
- robot_state_publisher 在 simulation 中，RViz 看见车模或部分 TF 不能独立证明 UE 用户面正常。
- topic list、注册日志、TUN 有地址、GTP-U 有流量分别提供局部证据。需要把目标 ROS 数据关联到 TUN 和 GTP-U 内层。
- Discovery Server 管理发现信息，用户数据另有传输过程，因此发现成功不能替代数据路径验证。[Fast DDS 官方说明](https://fast-dds.docs.eprosima.com/en/v2.6.11/fastdds/discovery/discovery_server.html)

## 2. 本轮执行 E1～E4

按 **共同准备 → E1 → E2 → E3 → E4** 的顺序进行。E1 出现通路故障时先保留证据并排障，不能跳过后直接宣布 E2～E4 通过。E5 保留为后续可选对比，本轮不要求执行。

首次排障各做 1 轮；正式汇报建议 E1 完成一组双向各 60 次 ping，E2 做 3 轮、每轮正式采集 120 s，E3 下发 5 个目标，E4 做 5 轮。E4 只有 5 次时，展示每次恢复时间和最大值，不用少量样本宣称稳定的 P95。

| 编号 | 要回答的问题 | 操作与主要证据 | 判断依据 |
|---|---|---|---|
| E1 接入与 IP 通路 | UE 是否真正获得会话并能交换数据？ | 查实际 TUN 地址、会话日志、双向路由；RCC ping UE TUN，UE 绑定 TUN ping RCC | 会话状态和真实收包相互印证，两个方向均有应答；保留 RTT、ICMP 丢包统计 |
| E2 ROS 数据路径 | 真实 ROS 数据两个方向是否都经过 5G？ | UE/RCC 各发带序号心跳，同步抓 UE TUN、公网接口、gNB/UPF GTP-U，关联同一批 ROS 数据 | 上下行分别找到目标载荷或对应 RTPS Writer GUID/序号的 TUN、GTP-U 内层证据；无直接公网绕行 |
| E3 远程业务 | 控制、传感器和导航反馈是否都可用？ | 从 RCC 发新的 Nav2 目标；记录 UE 接收、RCC 反馈/结果，及 RCC 上 `/scan`、`/odom` 的持续更新 | 目标被接收、反馈返回、任务结果可见；实时话题持续更新，TF 链正常 |
| E4 中断与恢复 | 业务是否依赖无线链路，恢复后能否重新通信？ | 正常 30 s，关 gNB 无线进程 10 s，再恢复并观察 60 s；ROS、Bridge、Gazebo 保持运行 | 中断期间两个方向的新心跳停止；恢复后新序号恢复接收；记录失败轮次与恢复时间 |

### 2.0 共同准备：终端、目录和 ROS 环境

**终端说明：本文所有代码块都在宿主机 Bash 运行。** `docker exec` 和下面的 `agv_ros` 函数会进入相应容器执行命令，不需要先手动进入容器。命令默认容器名为 `simulation`、`ue_turtlebot`、`rcc`、`oai-gNB1`、`oai-upf`；自定义过容器名时先按实际名称调整。

先看 Gazebo、RViz 和容器是否已启动。如果演示已经运行，不重复执行启动脚本；尚未启动时，在一个单独终端运行：

```bash
cd /home/bing6866/work/bing_work/robosim5g/demo_containerized
ROBOT_MODEL=agv CORE_NETWORK=oai GPU_RUNTIME=runc ./launch.sh
```

`GPU_RUNTIME` 与平时成功启动的设置保持一致；使用 NVIDIA 的环境可沿用 `nvidia`。等待 Gazebo、AGV 和 RCC/RViz 出现，不只依赖脚本的 launched 提示。UE 由现有仿真插件启动，仍需通过 E1 检查真正的接入状态。

**准备 A：创建本次结果目录。** 在宿主机“终端 A：主控”执行一次：

```bash
cd /home/bing6866/work/bing_work/robosim5g
AGV_REPO="$PWD"
AGV_SESSION="$(date -u +%Y%m%dT%H%M%SZ)"
AGV_EXP="$AGV_REPO/experiments/$AGV_SESSION"
AGV_E2_DIR="$AGV_EXP/E2/R01"
AGV_E4_DIR="$AGV_EXP/E4/R01"
mkdir -p "$AGV_EXP/E1" "$AGV_EXP/E3" "$AGV_EXP/screenshots" "$AGV_E2_DIR" "$AGV_E4_DIR"
printf 'export AGV_REPO=%q\nexport AGV_SESSION=%q\nexport AGV_EXP=%q\n' \
  "$AGV_REPO" "$AGV_SESSION" "$AGV_EXP" > /tmp/robosim5g-agv-exp.env
printf 'export AGV_E2_DIR=%q\nexport AGV_E4_DIR=%q\n' \
  "$AGV_E2_DIR" "$AGV_E4_DIR" >> /tmp/robosim5g-agv-exp.env
```

**准备 B：保存统一的 ROS 执行函数。** 继续在终端 A 执行：

```bash
cat >> /tmp/robosim5g-agv-exp.env <<'BASH'
agv_ros() {
  local agv_container="$1"
  shift
  docker exec "$agv_container" bash -lc '
    set -e
    source /opt/ros/humble/setup.bash
    case "$1" in
      ue_turtlebot) source /app/robot_logic/install/setup.bash ;;
      rcc) source /app/rviz_rcc/install/setup.bash ;;
      *) echo "此函数仅用于 UE 或 RCC" >&2; exit 2 ;;
    esac
    shift
    export RMW_IMPLEMENTATION=rmw_fastrtps_cpp
    export ROS_LOCALHOST_ONLY=0
    export ROS_DISCOVERY_SERVER=192.168.70.159:11811
    export FASTRTPS_DEFAULT_PROFILES_FILE=/app/dds.xml
    exec "$@"
  ' agv_ros "$agv_container" "$@"
}
BASH
source /tmp/robosim5g-agv-exp.env
```

之后**每个新终端**先执行下面两行，即可获得相同结果目录和 `agv_ros` 函数：

```bash
source /tmp/robosim5g-agv-exp.env
cd "$AGV_REPO"
```

该函数为新启动的诊断命令显式加载 ROS、工作区与 DDS 配置，使用容器已有 `ROS_DOMAIN_ID`，不重启原有 ROS 节点。先确认两个容器的 domain 一致，并记录配置：

```bash
docker exec ue_turtlebot printenv ROBOT_MODEL ROS_DOMAIN_ID \
  | tee "$AGV_EXP/E1/ue_model_domain.txt"
docker exec rcc printenv ROS_DOMAIN_ID \
  | tee "$AGV_EXP/E1/rcc_domain.txt"
docker exec ue_turtlebot cat /app/dds.xml > "$AGV_EXP/E1/ue_dds.xml"
docker exec rcc cat /app/dds.xml > "$AGV_EXP/E1/rcc_dds.xml"
```

默认 domain 是 10，但应以本次实际值为准；不一致时先修正启动配置，再重新开始实验。CLI 若使用过旧环境，可执行 `agv_ros rcc ros2 daemon stop`、`agv_ros ue_turtlebot ros2 daemon stop` 清掉诊断缓存，随后再查询。这只停止 ROS CLI 的后台发现进程，不停止 Nav2 或 Bridge。

**准备 C：复制本次新增的探针工具。** 无需重建镜像：

```bash
docker cp "$AGV_REPO/tools/agv/ros_link_probe.py" ue_turtlebot:/tmp/ros_link_probe.py
docker cp "$AGV_REPO/tools/agv/ros_link_probe.py" rcc:/tmp/ros_link_probe.py
agv_ros ue_turtlebot python3 /tmp/ros_link_probe.py run --help
agv_ros rcc python3 /tmp/ros_link_probe.py run --help
command -v tcpdump
command -v nsenter
command -v wireshark
```

两个 `agv_ros … run --help` 命令应显示探针帮助。后面确认宿主机抓包/分析工具是否存在；没有 Wireshark 时仍可先保存 pcap，稍后在装有 Wireshark 的电脑分析。抓包使用 `sudo`，不要求在 UE/gNB 镜像里安装 tcpdump。普通 IP/ROS 检查不需要 sudo。

实验期间关闭 NetworkMonitor 的 iperf 测试，先做无额外压测的基准；保持地图、主机、渲染方式不变。不要修改真实导航话题的 QoS 来迁就诊断工具。

### E1：接入与 IP 通路

**目的：**先验证 UE 会话与双向 IP 通路。此项通过后，仍需 E2 证明实际 ROS 数据的走向。

**E1-1，终端 A：记录启动状态和软件版本。**

```bash
docker ps --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}' \
  | tee "$AGV_EXP/E1/containers.txt"
docker inspect -f '{{.Name}} image_id={{.Image}} started={{.State.StartedAt}}' \
  simulation ue_turtlebot rcc oai-gNB1 oai-upf \
  | tee "$AGV_EXP/E1/images.txt"
docker exec ue_turtlebot pgrep -af \
  'nr-uesoftmodem|parameter_bridge|component_container|controller_server|bt_navigator' \
  | tee "$AGV_EXP/E1/ue_processes.txt"
docker exec oai-gNB1 pgrep -a nr-softmodem \
  | tee "$AGV_EXP/E1/gnb_process.txt"
```

预期：所需容器 Running，UE 和 gNB 无线进程存在，Bridge/Nav2 已启动。Nav2 若以组合组件运行，可显示为 `component_container_isolated`，不一定出现独立的 controller_server/bt_navigator 进程；其激活状态结合日志和 E3 的生命周期查询检查。某个容器不存在时，先检查启动终端及对应日志；不要把缺少组件的这轮记为通信通过。healthy 只提供局部进程证据。

**E1-2，终端 A：查真实 TUN 地址并保存路由。**

```bash
docker exec ue_turtlebot ip -br -4 addr \
  | tee "$AGV_EXP/E1/ue_interfaces.txt"
docker exec ue_turtlebot ip -4 addr show oaitun_ue1 \
  | tee "$AGV_EXP/E1/ue_tun.txt"
```

从第二条输出的 `inet` 后读取地址，例如 `10.0.0.2/24`。下方变量必须改成实际查询到的 IP，不带 `/24`：

```bash
AGV_UE_IP=10.0.0.2
printf 'export AGV_UE_IP=%q\n' "$AGV_UE_IP" >> /tmp/robosim5g-agv-exp.env
docker exec ue_turtlebot ip rule show | tee "$AGV_EXP/E1/ue_rules.txt"
docker exec ue_turtlebot ip route show table all | tee "$AGV_EXP/E1/ue_routes.txt"
docker exec ue_turtlebot ip route get 192.168.70.151 from "$AGV_UE_IP" \
  | tee "$AGV_EXP/E1/ue_route_to_rcc.txt"
docker exec rcc ip route get "$AGV_UE_IP" \
  | tee "$AGV_EXP/E1/rcc_route_to_ue.txt"
```

预期：RCC 到 UE 的路由经 UPF（当前 OAI 为 `192.168.70.134`）。UE 发向 RCC 的实际路由也要核对；若来自 TUN 地址的报文仍从公网接口直接出去，先记录为“存在旁路嫌疑”，E2 抓包确认。接口名以真实输出为准。

如果没有 TUN 或没有 `inet`，E1 尚未满足接入条件。先看 E1-3，不盲目复制网上的添加默认路由命令；错误路由可能破坏 UE 到 RFsim/gNB 的控制连接。

**E1-3，终端 A：保存接入与会话日志。**

```bash
docker logs --since 15m --timestamps ue_turtlebot > "$AGV_EXP/E1/ue.log" 2>&1
docker logs --since 15m --timestamps oai-gNB1 > "$AGV_EXP/E1/gnb.log" 2>&1
docker logs --since 15m --timestamps oai-amf > "$AGV_EXP/E1/amf.log" 2>&1
docker logs --since 15m --timestamps oai-smf > "$AGV_EXP/E1/smf.log" 2>&1
grep -Ein 'registration|registered|PDU|session|oaitun|connected|timeout|error' \
  "$AGV_EXP/E1/ue.log" "$AGV_EXP/E1/amf.log" "$AGV_EXP/E1/smf.log" \
  > "$AGV_EXP/E1/session_excerpt.txt"
```

查找注册、会话建立和分配地址的相互印证记录，不能仅凭一个 `connected` 或 `InitialUEMessage` 判成功。运行已超过 15 分钟时可扩大日志窗口。这里使用常见的 `grep`，不要求安装 ripgrep；没匹配会返回 1，只说明该筛选没有匹配，不等于接入失败。原始日志必须保留。

**E1-4：双向 ping，两个终端可同时运行。** 终端 A 测 RCC 发起的往返，另一宿主机终端先加载共同环境，再测绑定 TUN 的 UE 往返：

```bash
docker exec rcc ping -n -c 60 -W 1 "$AGV_UE_IP" \
  | tee "$AGV_EXP/E1/ping_rcc_to_ue.txt"
```

```bash
docker exec ue_turtlebot ping -I oaitun_ue1 -n -c 60 -W 1 192.168.70.151 \
  | tee "$AGV_EXP/E1/ping_ue_tun_to_rcc.txt"
```

每条约 60 秒，末尾应给出发送数、应答数、packet loss 和 RTT 摘要。两条都要有真实应答；UE 侧不能省略 `-I oaitun_ue1`。这两个统计都是 RTT，不是单向时延。

**E1-5：记录结论。** 保存一张 TUN/路由图、一张 ping 统计图。在 `E1/result.md` 写清“会话与 IP 通路是否成功、丢包数、RTT、是否存在旁路疑点”。有丢包则如实列出，不只截成功的一次。ping 不通时依次查 TUN/会话、两端路由、UPF 用户面和转发/防火墙，保留故障前后的记录。

`$AGV_EXP` 是本次实验根目录，`E1/result.md` 是里面的一个文件，不会由 ping 自动生成。可用下面命令查看本轮已经整理的结论，或用 VS Code 打开这个文件编辑：

```bash
source /tmp/robosim5g-agv-exp.env
echo "$AGV_EXP/E1/result.md"
less "$AGV_EXP/E1/result.md"
```

本次 [E1/result.md](../experiments/20261027T055240Z/E1/result.md) 已按实际保存的日志、路由和 ping 写好，包含白话解释及可直接用于 PPT 的结论。后续新一轮应在自己的结果目录新建 result.md，不照抄本轮数值。

### E2：ROS 数据路径与双向探针

**目的：**证明目标 ROS 用户数据在两个方向都经过 TUN 和 5G 用户面，并测量应用接收率及往返时延。使用本次新增的 [ros_link_probe.py](../tools/agv/ros_link_probe.py)，不是修改原有桥接话题。

**本次实测已完成：**R01 由用户执行，R02/R03 已代执行，原 R02 的未对齐尝试保留归档。三轮双向接收率均为 100%，目标探针在 TUN 和 GTP-U 内层的对应关系已核查。完整数值、报文示例、原始文件和结论范围见 [E2 三轮汇总](../experiments/20261027T055240Z/E2/result.md)。以下流程保留供后续复现实验使用。

| 项目 | 建议设置 |
|---|---|
| 上行话题 | `/agv_link_test/up`，UE 发布、RCC 接收 |
| 下行话题 | `/agv_link_test/down`，RCC 发布、UE 接收 |
| 回显 | `/agv_link_test/up_echo`、`/agv_link_test/down_echo`；接收端保留原始标识并增加回显时间 |
| 数据字段 | `run_id`、`direction`、`seq`、生成时间、固定长度填充内容 |
| 负载 | 每方向 10 Hz、填充内容 256 B；JSON/DDS/IP 开销另计，回显同样产生负载 |
| QoS | 工具固定 best effort、volatile、keep last、深度 10，不改变导航业务的配置 |
| 时间 | 两端在共同开始时刻之前预热，至少留 10 s；正式记录 120 s，末尾继续接收 2 s；`use_sim_time=false` |
| 记录 | 两端保存实际发送和接收日志，包含序号、发送/接收时间；去重后统计 |

业务本身使用的 QoS 保持原配置。可另做 reliable 探针，单独报告重传后的迟到消息。Reliable 会重试，应用接收率不能直接命名为 IP 丢包率。QoS 不兼容也会导致“有话题但无数据”。[ROS 2 Humble QoS 官方文档源码](https://github.com/ros2/ros2_documentation/blob/humble/source/Concepts/Intermediate/About-Quality-of-Service-Settings.rst)

**E2-1：安排六个宿主机终端。** A 为主控，B 为 UE 探针，C 为 RCC 探针，D/E/F 分别抓 TUN、UE 公网、gNB GTP-U。每个终端先执行共同环境的两行加载命令。

**E2-2，D/E/F：先开始抓包。** 三条分别在三个终端执行，保持运行：

```bash
AGV_UE_PID="$(docker inspect -f '{{.State.Pid}}' ue_turtlebot)"
sudo nsenter -t "$AGV_UE_PID" -n tcpdump -U -ni oaitun_ue1 -s 0 \
  -w "$AGV_E2_DIR/ue_tun.pcap"
```

```bash
docker exec ue_turtlebot ip -br -4 addr
# 从输出中找带 192.168.70.150 地址的接口，按实际值填写
AGV_UE_PUBLIC_IF=eth0
AGV_UE_PID="$(docker inspect -f '{{.State.Pid}}' ue_turtlebot)"
sudo nsenter -t "$AGV_UE_PID" -n tcpdump -U -ni "$AGV_UE_PUBLIC_IF" -s 0 \
  -w "$AGV_E2_DIR/ue_public.pcap" 'udp'
```

```bash
AGV_GNB_PID="$(docker inspect -f '{{.State.Pid}}' oai-gNB1)"
sudo nsenter -t "$AGV_GNB_PID" -n tcpdump -U -ni any -s 0 \
  -w "$AGV_E2_DIR/gnb_gtpu.pcap" 'udp port 2152'
```

`eth0` 只是填写示例，不能未检查就沿用。公网抓包只采 UDP，用于核查直接 DDS 旁路，并避免大量 RFsim TCP/IQ 流量导致大文件和采集扰动；TUN 与 GTP-U 的采集另行保留。抓包启动应显示 listening；接口不存在、权限错误或目录不存在时先解决，不带着空 pcap 开始实验。`nsenter -n` 只切换网络命名空间，因此文件保存在宿主机结果目录。`-i any` 可能在不同接口看到同一包，不用其总包数计算 ROS 接收率。

**E2-3，终端 A：设定共同开始时刻。** 必须在 B/C 启动前执行：

```bash
AGV_RUN_ID="${AGV_SESSION}_E2_$(basename "$AGV_E2_DIR")"
AGV_START_AT="$(python3 -c 'import time; print(time.time()+60)')"
printf 'export AGV_RUN_ID=%q\nexport AGV_START_AT=%q\n' \
  "$AGV_RUN_ID" "$AGV_START_AT" > "$AGV_E2_DIR/run.env"
```

该时刻是约 60 秒后的 UNIX 墙钟秒。尽快在接下来约 50 秒内启动两个探针，使双方至少预热 10 秒。若错过，重新设更晚的开始时刻并使用新 run ID/文件，不复用旧输出。

**E2-4，B：启动 UE；C：启动 RCC。** 两个终端使用相同的 run.env：

```bash
source "$AGV_E2_DIR/run.env"
agv_ros ue_turtlebot python3 /tmp/ros_link_probe.py run \
  --role ue --run-id "$AGV_RUN_ID" --start-at "$AGV_START_AT" \
  --duration 120 --rate 10 --padding-bytes 256 \
  --output "/tmp/${AGV_RUN_ID}_ue.csv"
```

```bash
source "$AGV_E2_DIR/run.env"
agv_ros rcc python3 /tmp/ros_link_probe.py run \
  --role rcc --run-id "$AGV_RUN_ID" --start-at "$AGV_START_AT" \
  --duration 120 --rate 10 --padding-bytes 256 \
  --output "/tmp/${AGV_RUN_ID}_rcc.csv"
```

正常会打印角色、run ID、开始时间和输出路径。工具持续记录 CSV，**不逐条刷屏**；没有滚动文字不等于没通信。到共同结束时刻后再等 2 秒，两个命令自动返回。不要中途 Ctrl+C 或关闭 B/C。

正式开始后可在 A 查看接收是否已出现：

```bash
source "$AGV_E2_DIR/run.env"
docker exec rcc tail -n 5 "/tmp/${AGV_RUN_ID}_rcc.csv"
docker exec ue_turtlebot tail -n 5 "/tmp/${AGV_RUN_ID}_ue.csv"
```

应逐渐看到 `receive` 和 `echo_receive`，`seq` 递增；若始终只有 `send`，核查两端 run ID/开始时刻/domain、DDS 配置、QoS、路由和 E1。不要因 topic list 有话题就忽略没有接收的事实。

**E2-5：导出并汇总。** B/C 都自动结束后，在 D/E/F 各按 Ctrl+C 停止自己的 tcpdump，保存其统计信息；A 执行：

```bash
source "$AGV_E2_DIR/run.env"
docker cp "ue_turtlebot:/tmp/${AGV_RUN_ID}_ue.csv" "$AGV_E2_DIR/ue.csv"
docker cp "rcc:/tmp/${AGV_RUN_ID}_rcc.csv" "$AGV_E2_DIR/rcc.csv"
python3 "$AGV_REPO/tools/agv/ros_link_probe.py" summarize \
  --ue "$AGV_E2_DIR/ue.csv" --rcc "$AGV_E2_DIR/rcc.csv" \
  --output "$AGV_E2_DIR/summary.json"
```

JSON 中 `up/down` 分别给出实际发送数、唯一接收数、`receive_ratio`、`rtt_ms.p50/p95` 和 `maximum_receive_gap_ms`。`receive_ratio` 为 0～1，PPT 百分数需乘 100；`rtt_ms`、`maximum_receive_gap_ms` 等带 ms 的指标单位为毫秒，公共元数据中 `_ns` 字段单位为纳秒。`status=collected` 只表示完成汇总，`evidence_complete=true` 只表示采集记录满足工具要求，**均不代表已证明 5G 路径**。缺日志、晚启动或中途退出会报告 errors。

**E2-6：Wireshark 关联同一批应用数据。** 打开三份 pcap，在显示过滤器中输入本轮真实 run ID，例如：

```text
frame contains "20261027T080000Z_E2_R01"
```

依次检查上行 `direction=up` 和下行 `direction=down` 的 sample；echo 是另一种消息，不能和 sample 重复计数。每个方向选择至少两条不同 `seq`：

1. 在 TUN 包里展开 IP/UDP/RTPS，定位载荷中的 run ID、方向和序号；必要时查看 Packet Bytes 的 ASCII 内容。
2. 在 gNB GTP-U 包里展开 GTP 和**内层** IP/UDP/RTPS，找同一 run ID/方向/序号或对应 Writer GUID/RTPS 序号。UPF 若有 NAT，跨位置 IP 可以改变，需结合载荷匹配。
3. 在接收端 CSV 中找同一方向/序号的 `receive`，证明数据到达实际订阅端。
4. 检查 UE 公网抓包：若目标 ROS 数据以直接 UDP/RTPS 形式到 RCC，标记旁路；GTP 等外层封装中的数据可能属于正常实现流量，不能仅因公网包包含标识就判旁路。本份公网 pcap 已过滤掉 RFsim TCP。发现报文也不等于应用 DATA。

只看到 UDP 2152 有包，或 gNB 关闭时 RTT 失败，都不足以分别证明上下行路径；可能存在不对称路由。若不能在两个方向关联目标报文，结论写“应用可通，但 5G 路径证据不足”，先排查路由与采集点。

**E2-7：保存结论与重复轮次。** 保留原始 pcap、ue/rcc.csv、summary.json；PPT 用上下行各一组标注图，加一行接收率与 RTT。首轮目录为 `E2/R01`。做第二轮前，在终端 A 执行：

```bash
AGV_E2_DIR="$AGV_EXP/E2/R02"
mkdir -p "$AGV_E2_DIR"
printf 'export AGV_E2_DIR=%q\n' "$AGV_E2_DIR" >> /tmp/robosim5g-agv-exp.env
```

所有终端重新 `source /tmp/robosim5g-agv-exp.env`，再从 E2-2 开始抓包、设新开始时刻和启动探针；run ID 自动取目录名 R02。第三轮把 R02 改为 R03。上一轮所有探针/抓包结束后再换目录，不覆盖已有 pcap/CSV。

### E3：RCC 远程控制与导航

**目的：**在 E2 路径已确认的前提下，验证 RCC 下发新目标、UE 执行、传感器和导航反馈返回。不要在 E2 路径存在旁路时把这里的成功归为 5G 成功。

**本次实测已完成：**使用当前 `20261028T081052Z` 会话，地图/代价地图与规划器确认 A=(1.2,0)、B=(0,0) 可达后，执行 A/B/A/B/A 五次，均收到 accepted、feedback、SUCCEEDED，UE 同 UUID 对应完整。正式期间 RCC `/scan` 约 2.889 Hz、`/odom` 约 14.450 Hz（墙钟），定位 TF 持续更新。第 4 次恢复后成功；额外视频补录一次 B 目标 180 秒超时后定向取消，原始记录完整保留，不并入预定五次。见 [结果、CSV、图片与视频](../experiments/20261028T081052Z/E3/result.md)。以下操作保留供复现实验使用。

**E3-1，终端 A：确认导航就绪。**

```bash
for AGV_NODE in /map_server /amcl /planner_server /controller_server /bt_navigator; do
  agv_ros rcc ros2 lifecycle get "$AGV_NODE"
done | tee "$AGV_EXP/E3/lifecycle.txt"
agv_ros rcc ros2 action info /navigate_to_pose | tee "$AGV_EXP/E3/action_info.txt"
agv_ros rcc timeout 10s ros2 run tf2_ros tf2_echo map base_footprint \
  > "$AGV_EXP/E3/tf_map_base.txt" 2>&1
agv_ros rcc timeout 15s ros2 topic hz /scan > "$AGV_EXP/E3/rcc_scan_hz.txt" 2>&1
agv_ros rcc timeout 15s ros2 topic hz /odom > "$AGV_EXP/E3/rcc_odom_hz.txt" 2>&1
```

五个生命周期节点应为 `active`，action 有服务端，TF 能持续给出变换。`timeout` 到时退出码 124 是采集窗口结束，不单独判失败；打开保存的文件确认是否真的有内容。

若没有 `map` TF，检查 AMCL 是否 active、初始位姿是否匹配地图和出生点，并在 RViz 用 **2D Pose Estimate** 修正。不要开启调试静态 `map→odom` 来掩盖定位问题。若 RCC 没数据而 UE 本地有数据，结合 E2 排查；两边都没数据先查 Gazebo/Bridge。可在 UE 用同样的 `agv_ros ue_turtlebot timeout 15s ros2 topic hz /scan` 对照。

**E3-2：在 RViz 选取可达目标 A/B。**

1. Fixed Frame 设为 `map`，确认地图、AGV、激光与 TF 无明显错误，机器人没有落在障碍物里。
2. 在地图空地选 A/B 两点，路径留出 AGV 车体和膨胀层余量，先选短距离直线或宽通道。不要直接照抄隔离测试里的 `(1.5,0.5)`，默认仓库不保证该点可达。
3. 如需读取坐标，先在终端运行下面命令，再在 RViz 工具栏使用 **Publish Point** 点击 A；保存输出的 x/y。对 B 再做一次并另存文件。

```bash
agv_ros rcc timeout 30s ros2 topic echo /clicked_point geometry_msgs/msg/PointStamped \
  --once > "$AGV_EXP/E3/point_A.txt" 2>&1
```

**E3-3：准备目标文件。** 在终端 A 交互输入刚才确认的 A 点坐标：

```bash
read -r -p '目标 A 的地图坐标 x：' AGV_GOAL_X
read -r -p '目标 A 的地图坐标 y：' AGV_GOAL_Y
python3 - "$AGV_GOAL_X" "$AGV_GOAL_Y" "$AGV_EXP/E3/goal_A.yaml" <<'PY'
import json, math, pathlib, sys
x, y = map(float, sys.argv[1:3])
if not all(map(math.isfinite, (x, y))):
    raise SystemExit('坐标必须是有限数值')
goal = {'pose': {'header': {'frame_id': 'map'}, 'pose': {
    'position': {'x': x, 'y': y, 'z': 0.0},
    'orientation': {'x': 0.0, 'y': 0.0, 'z': 0.0, 'w': 1.0}}}}
pathlib.Path(sys.argv[3]).write_text(json.dumps(goal) + '\n')
PY
```

JSON 也是合法 YAML。该示例设置目标朝向 yaw=0；需要其他朝向时，应修改四元数。用同样步骤建立 `goal_B.yaml`。

**E3-4：先记录 UE 的 action 状态，再由 RCC 下发。** 新开一个宿主机终端，加载共同环境后运行，保持采集：

```bash
agv_ros ue_turtlebot timeout -s INT 300s ros2 topic echo \
  /navigate_to_pose/_action/status action_msgs/msg/GoalStatusArray \
  --qos-reliability reliable --qos-durability transient_local \
  > "$AGV_EXP/E3/ue_action_status.txt" 2>&1
```

终端 A 记录发送时刻，并使用 RCC 的单一 action 客户端发送 A：

```bash
date -u --iso-8601=ns | tee "$AGV_EXP/E3/goal_01_sent_at.txt"
agv_ros rcc ros2 action send_goal /navigate_to_pose nav2_msgs/action/NavigateToPose \
  "$(cat "$AGV_EXP/E3/goal_A.yaml")" --feedback \
  2>&1 | tee "$AGV_EXP/E3/goal_01.txt"
```

观察并保存 `Goal accepted`、goal UUID、持续 Feedback、Result 和最终状态。在 UE 状态日志中对应同一个 UUID，避免把其他任务当成本轮目标。采集超过 300 秒时，用新文件重启状态采集。

等待本次目标完成或明确取消后，再发送 B，然后按 A/B 交替共做 5 次，每次使用独立 `goal_02.txt` 等文件。正式采集时不要同时在 RViz 点另一个 Nav2 Goal，也不要另外启动 teleop 发布 `/cmd_vel`。

若目标长时间不结束，保存日志并使用 RViz 的 **Cancel Navigation**（按面板实际名称）取消；如面板没有取消入口，另开一个宿主机终端，加载共同环境后显式取消当前所有 NavigateToPose 目标（原终端 A 保持运行，以保存最终取消结果）：

```bash
source /tmp/robosim5g-agv-exp.env
agv_ros rcc ros2 service call /navigate_to_pose/_action/cancel_goal \
  action_msgs/srv/CancelGoal \
  '{goal_info: {goal_id: {uuid: [0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0]}, stamp: {sec: 0, nanosec: 0}}}'
```

该请求会取消此 action 服务当前所有可取消目标；本实验应保证只有自己的单一任务。确认取消响应/最终状态后再发下一目标。只 Ctrl+C 关闭发送客户端，并不保证服务端已经取消任务。

**E3-5：记录两类结果。** 每次填写“目标 UUID、是否 accepted、是否有 feedback、是否收到最终结果、导航最终状态”。收到 `ABORTED` 或 `CANCELED` 结果可能说明通信成功但任务没有抵达，不能一概归为网络失败。无响应时先在 UE 查 action/进程，再与 E2 数据路径比对。

PPT 保存一张含地图、AGV、雷达、全局路径和目标的 RViz 图，一段同时显示 RCC 与 Gazebo 的短录屏，以及 5 次目标表。截图说明瞬间状态，连续性由频率日志、反馈和录屏共同证明。

当前 AGV 的 `/scan` 配置为 10 Hz、IMU 为 100 Hz、主里程计为 50 Hz。这些是源端仿真时间下的配置，实际墙钟频率受仿真实时率影响，不能直接把接收频率偏低解释为网络丢包。D435 当前只有外观，不产生 RGB/深度图，不将相机列入本阶段必测项。

### E4：无线中断、负对照与恢复

**目的：**验证远程新数据是否依赖 gNB，以及按原参数恢复 gNB 后应用能否恢复。严格称为“gNB 进程停机与恢复实验”，测得时间包含进程启动，不是纯无线信道重连时延。

时间线：**共同正式开始后正常 30 s，gNB 确认退出后保持 10 s，发出恢复命令后观察至少 60 s。** 两端探针正式运行 180 s，留出操作和观察余量。若手动步骤拖延到探针快结束，应重开一轮，不把未覆盖恢复区间的数据当完整实验。

**E4-1：恢复基准状态并保存原启动参数。** 先取消 E3 仍在执行的任务，使车静止，但不关闭 Nav2、Bridge、Gazebo、RCC、Discovery Server 或 UE 容器。确认 gNB 只有一个 `nr-softmodem`，无线和探针通路正常。

终端 A 执行，下方只保存当前 gNB 的实际 argv/cwd，不停止它。若上一轮曾人工恢复 UE，先重复 E1 的 TUN/路由检查，再开始新一轮：

```bash
docker exec oai-gNB1 bash -lc '
  set -eu
  mapfile -t agv_pids < <(pgrep -x nr-softmodem)
  test "${#agv_pids[@]}" -eq 1
  cat "/proc/${agv_pids[0]}/cmdline" > /tmp/agv-e4-gnb.argv
  readlink "/proc/${agv_pids[0]}/cwd" > /tmp/agv-e4-gnb.cwd
  printf "saved_pid=%s\n" "${agv_pids[0]}"
' | tee "$AGV_E4_DIR/gnb_original_pid.txt"
docker exec oai-gNB1 pgrep -a nr-softmodem > "$AGV_E4_DIR/gnb_before.txt"
docker exec ue_turtlebot pgrep -af \
  'nr-uesoftmodem|parameter_bridge|controller_server|bt_navigator' \
  > "$AGV_E4_DIR/ue_processes_before.txt"
```

必须看到 `saved_pid` 且命令成功，才继续。保存 NUL 分隔 argv 是为了原样恢复参数，不靠手工重新拼接频率或配置路径。实验期间不更换镜像、环境或挂载的 gNB 配置。

**E4-2：开抓包和持续探针。** D/E/F 按 E2-2 启动同样三份抓包，把三条命令中的 `$AGV_E2_DIR` 都替换成 `$AGV_E4_DIR`。终端 A 设置独立轮次：

```bash
AGV_RUN_ID="${AGV_SESSION}_E4_$(basename "$AGV_E4_DIR")"
AGV_START_AT="$(python3 -c 'import time; print(time.time()+60)')"
printf 'export AGV_RUN_ID=%q\nexport AGV_START_AT=%q\n' \
  "$AGV_RUN_ID" "$AGV_START_AT" > "$AGV_E4_DIR/run.env"
```

终端 B/C 分别启动，并让它们一直运行至自动结束：

```bash
source "$AGV_E4_DIR/run.env"
agv_ros ue_turtlebot python3 /tmp/ros_link_probe.py run \
  --role ue --run-id "$AGV_RUN_ID" --start-at "$AGV_START_AT" \
  --duration 180 --rate 10 --padding-bytes 256 \
  --output "/tmp/${AGV_RUN_ID}_ue.csv"
```

```bash
source "$AGV_E4_DIR/run.env"
agv_ros rcc python3 /tmp/ros_link_probe.py run \
  --role rcc --run-id "$AGV_RUN_ID" --start-at "$AGV_START_AT" \
  --duration 180 --rate 10 --padding-bytes 256 \
  --output "/tmp/${AGV_RUN_ID}_rcc.csv"
```

**E4-3：正式开始 30 秒后，仅停止 gNB 无线进程。** 终端 A 先检查 B/C 的 CSV 有两个方向的 `receive/echo_receive`。然后等待计划时刻；若已错过时刻，下方会报错，本轮重新计划而非盲目停机：

```bash
source "$AGV_E4_DIR/run.env"
python3 - "$AGV_START_AT" <<'PY'
import sys, time
remaining = float(sys.argv[1]) + 30 - time.time()
if remaining < 0:
    raise SystemExit('已错过计划停机时刻，请重新安排本轮开始时间')
print(f'将在 {remaining:.1f} 秒后到达计划停机时刻', flush=True)
time.sleep(remaining)
PY
```

上述等待成功后，继续执行：

```bash
python3 "$AGV_REPO/tools/agv/ros_link_probe.py" mark \
  --events "$AGV_E4_DIR/events.jsonl" --run-id "$AGV_RUN_ID" --event gnb_stop_request
docker exec oai-gNB1 pkill -TERM -x nr-softmodem
sleep 1
docker exec oai-gNB1 pgrep -a nr-softmodem
```

最后一条应没有输出、退出码为 1，表示进程已退出；如果还有 PID，继续检查并保留记录，**未确认退出时不进入下一步，也不启动第二个 gNB**。docker exec 本身报错也不能当作已退出。停止失败就记录该轮注入失败，不自动改成强制杀进程。

**E4-4：确认退出后记录事件，保持停机 10 秒。**

```bash
python3 "$AGV_REPO/tools/agv/ros_link_probe.py" mark \
  --events "$AGV_E4_DIR/events.jsonl" --run-id "$AGV_RUN_ID" --event gnb_stopped
sleep 10
docker exec ue_turtlebot pgrep -af \
  'nr-uesoftmodem|parameter_bridge|controller_server|bt_navigator' \
  > "$AGV_E4_DIR/ue_processes_during.txt"
```

这 10 秒中，两端探针本地应仍产生 `send`。允许在途旧包短暂到达；判断的是 gNB 停止后**新生成**的消息是否还到对端。Nav2/Bridge 若退出，或 OAI UE 自己退出，都要记录；不要重启整套容器后声称是单一链路自动恢复。

**E4-5：按保存的原参数启动 gNB。**

```bash
python3 "$AGV_REPO/tools/agv/ros_link_probe.py" mark \
  --events "$AGV_E4_DIR/events.jsonl" --run-id "$AGV_RUN_ID" --event gnb_start_request
docker exec -d oai-gNB1 bash -lc '
  set -eu
  if pgrep -x nr-softmodem >/dev/null; then exit 2; fi
  mapfile -d "" -t agv_argv < /tmp/agv-e4-gnb.argv
  test "${#agv_argv[@]}" -gt 0
  cd -- "$(cat /tmp/agv-e4-gnb.cwd)"
  exec "${agv_argv[@]}" > /tmp/agv-e4-gnb-restart.log 2>&1
'
sleep 2
docker exec oai-gNB1 pgrep -a nr-softmodem
docker exec oai-gNB1 tail -n 60 /tmp/agv-e4-gnb-restart.log
```

看到新进程后再记录 `gnb_running`，若没有则先保留启动日志、记为本轮启动失败：

```bash
python3 "$AGV_REPO/tools/agv/ros_link_probe.py" mark \
  --events "$AGV_E4_DIR/events.jsonl" --run-id "$AGV_RUN_ID" --event gnb_running
```

`docker exec -d` 返回成功只代表启动请求受理，不代表无线已经就绪。重启日志写在指定的 `/tmp/agv-e4-gnb-restart.log`，不一定进入 `docker logs`。TUN 的旧地址即使还在，也不能证明会话或用户面已恢复。

**E4-6：观察至少 60 秒并导出。** 从恢复命令起观察两个方向新序号、会话日志和实际收包。B/C 不手动重启；正式窗口和末尾 2 秒结束后，D/E/F 停止各自抓包，A 执行：

```bash
source "$AGV_E4_DIR/run.env"
docker cp "ue_turtlebot:/tmp/${AGV_RUN_ID}_ue.csv" "$AGV_E4_DIR/ue.csv"
docker cp "rcc:/tmp/${AGV_RUN_ID}_rcc.csv" "$AGV_E4_DIR/rcc.csv"
docker cp oai-gNB1:/tmp/agv-e4-gnb-restart.log "$AGV_E4_DIR/gnb_restart.log"
docker logs --since 10m --timestamps ue_turtlebot > "$AGV_E4_DIR/ue.log" 2>&1
docker exec ue_turtlebot pgrep -af \
  'nr-uesoftmodem|parameter_bridge|controller_server|bt_navigator' \
  > "$AGV_E4_DIR/ue_processes_after.txt"
python3 "$AGV_REPO/tools/agv/ros_link_probe.py" summarize \
  --ue "$AGV_E4_DIR/ue.csv" --rcc "$AGV_E4_DIR/rcc.csv" \
  --events "$AGV_E4_DIR/events.jsonl" --output "$AGV_E4_DIR/summary.json"
```

看每个方向的 `recovery_ms` 和 `first_fresh_recovery_seq`：工具只选取 `gnb_start_request` 之后生成、且被对端接收的样本，恢复时间用**接收端首次收到该消息的时间减恢复命令时间**。缓存旧数据不计为恢复。`null` 表示没有合格样本，不能写成 0 ms。

该汇总不会自动证明“中断期间两个方向都停止”。仍需把 `events.jsonl` 的实际关闭区间与两端 CSV/pcap 对齐，确认停机后新生成的 up/down 均未到达，恢复后均重新到达。若数据仍持续到达，先排查旁路或停错进程，不能把“没受影响”算通过。

恢复时间超过 60 s 时，如实报告“60 s 验收目标未满足”，并保留实际晚恢复值；观察窗口结束仍无恢复，报告“窗口内未恢复”。若人工重启 UE 或其他组件才恢复，先用 `mark --event manual_ue_restart` 等记录动作，明确列为人工恢复，工具给出的时长也须注明包含该干预。

**E4-7：恢复后再做一项真实业务。** 按 E3 从 RCC 下发一个新目标，另存 `E4/post_recovery_goal.txt`。只有旧导航还在走不能证明新业务可通。确认 UE/Bridge/Nav2 进程是否保持原 PID、是否有自动重启/退出，分别填写，不以“容器还在”为唯一依据。

重复 5 轮时，每轮创建独立目录并使用新 run ID/events 文件，从“已恢复正常”的基准开始。第一轮全部结束、状态恢复后，在终端 A 切换第二轮目录：

```bash
AGV_E4_DIR="$AGV_EXP/E4/R02"
mkdir -p "$AGV_E4_DIR"
printf 'export AGV_E4_DIR=%q\n' "$AGV_E4_DIR" >> /tmp/robosim5g-agv-exp.env
```

所有终端重新加载共同环境，从 E4-1 开始重新保存当前原参数和进程、再抓包/设时/注入；run ID 自动取 R02。后续改为 R03～R05。恢复失败先保存失败证据再处理，不覆盖旧数据。PPT 展示关闭区间阴影、新消息数/接收间隔曲线、每轮上下行恢复时间及干预情况。故障期间没有 RTT 样本应留空，不画为 0。

现有 **gNB Power Control** 也能停止/启动进程，但第一次点击只查询状态，后续切换只更新界面布尔值。为了精确记录原参数与事件时间，本流程使用上面的终端命令，不同时操作 GUI 开关。[插件源码](../phine-plugins/src/phine_plugins/src/gNBPowerPlugin.cc)

当前 **UE Power** 插件重启频率硬编码为 `3319680000`，而 OAI 正常启动配置默认 `3619200000`。未统一参数前，不用这个按钮评价 OAI 恢复能力。[UE 插件](../phine-plugins/src/phine_plugins/src/UePowerPlugin.cc)、[OAI 启动配置](../demo_containerized/oai/docker-compose-ue.yml)

### E5：TurtleBot 与 AGV 对比（后续可选，本轮不执行）

建议交替测试 TurtleBot、AGV，连续交替 3 组。每轮正式记录 120 s，使用 E2 完全相同的探针载荷与 QoS。

控制变量包括：镜像/代码版本、核心网和无线配置、DDS 配置、ROS domain、地图/路线、目标位置、主机、渲染方式、预热时间、采集方法。机器人模型与其必要导航参数作为变更因素。

- **通信基准**：固定探针，并固定背景业务负载。尽量统一传感器发布与订阅配置，或采用双方都不订阅额外传感器的空闲基准，记录仍然存在的发现/状态流量。
- **实际业务**：保留两种机器人的各自传感器与导航配置，测实际工作表现，单独列为业务负载实验。

原 TurtleBot 的雷达为 5 Hz、IMU 为 200 Hz，并有相机数据；AGV 当前配置不同。直接比较默认总带宽会同时改变业务负载，不能将差异全部归因于通信能力。新 CAD 的渲染开销也可能降低实时率，因此应同步记录 CPU、内存和仿真实时率。

## 3. 指标、判据与结果表

### 指标定义

| 指标 | 统计方法 | 用途与边界 |
|---|---|---|
| ICMP 丢包率 | ping 未应答请求数 / 请求总数 | IP 通路诊断，不等于 ROS 消息丢失率 |
| 应用接收率 | 正式窗口发送的序号中，在约定截止时间前收到的唯一序号数 / 实际发送数 | 上、下行分别计算；注明截止时间和 QoS |
| RTT P50/P95 | 探针发送到原样回显返回的时间，同一进程用单调时钟 | 往返时延，不能写成单向时延 |
| 最大断流时间 | 正式窗口内相邻新消息的最大接收间隔，并检查首尾窗口 | 反映连续性；中断实验与正常实验分开统计 |
| 应用恢复时间 | 恢复命令到首个恢复后新生成消息被对端接收的墙钟时间 | 分方向记录，另列无线重接入时间 |
| 目标传输成功数 | RCC 发出的新目标中，UE 确认接收且 RCC 可收到反馈/结果的数量 | 与导航最终成功数分列 |
| 仿真实时率 RTF | 同一墙钟区间的仿真时间增量 / 墙钟时间增量 | 排查模型/渲染负担对话题频率的影响 |

探针把预热标记为 `warmup`，正式发送标记为 `measurement`；汇总只统计正式窗口实际发送的样本，接收截止时间为正式发送结束后 2 s。CSV 中仍保留尾部接收时间，便于识别迟到消息。接收率分母不能仅用 `10 Hz ×120 s` 推算。`maximum_receive_gap_ms` 含首尾窗口边界，表示观察到的无新消息间隔，不是超出发送周期的额外时延。

### 建议的首轮验收目标

下面是本项目可选的调试目标，**不是 5G 标准、实车性能保证或已测结果**。正式测试前选定并固定：

- E1/E2：两个方向均能交换数据，且目标 ROS 数据在 TUN 与 GTP-U 内层有对应证据，无直接公网绕行。
- E3：正常条件下重复 5 次新目标下发，5/5 可确认接收与结果/反馈返回；导航到达率另列。
- 正常探针：每轮应用接收率 ≥99%，最大新消息接收间隔 ≤1 s。未达标先结合源端发送、RTF、QoS 和抓包定位原因。
- E4：5 轮均出现无线关闭期间的新数据中断，恢复后 60 s 内重新收到新数据；是否需要人工干预单列。
- E5：先报告各轮实值。若要定义“无明显退化”，预先约定预算，例如 AGV RTT P95 相对同负载基准增加不超过 `max(5 ms, 基准值的20%)`。只有 3 轮时不声称统计等效。

### 可直接填入 PPT 的结果表

| 编号 | 测试项 | AGV 结果 | 证据/说明 |
|---|---|---|---|
| E1 | UE 会话与双向 IP 通路 | 本轮通过：两次各 60/60、丢包率均为 0%；平均 ping RTT 11.133/10.121 ms | [实测结论与原始证据](../experiments/20261027T055240Z/E1/result.md)；不作为 E2 的 ROS RTT |
| E2 | ROS 上行经 5G 的路径证据 | 三轮诊断探针均已对应 | 各轮 path_evidence.json，限本次目标探针 |
| E2 | ROS 下行经 5G 的路径证据 | 三轮诊断探针均已对应 | 各轮 path_evidence.json，限本次目标探针 |
| E2 | 上/下行应用接收率 | 三轮均为 100% | 每轮正式采集 120 秒，按实际发送数统计 |
| E2 | 探针 RTT P50/P95，ms | 已测，按轮次与发起端列出 | [三轮汇总](../experiments/20261027T055240Z/E2/result.md)及各轮 summary.json |
| E2 | 最大正常接收间隔，ms | 已测，含首尾窗口边界 | 各轮 summary.json 和原始 CSV |
| E3 | 新目标接收/反馈/结果情况 | 预定五次均完整，UE 同 UUID 已对应 | [本轮原始记录与结果](../experiments/20261028T081052Z/E3/result.md)；补录也收到接受、反馈和取消结果 |
| E3 | 导航到达成功数 | 预定 5/5；额外补录 1 次超时取消 | 全部尝试合计 5/6 成功，不删去补录失败；正式第 4 次有恢复行为 |
| E3 | RCC 传感器与定位 TF | 正式期间 scan 2.889 Hz、odom 14.450 Hz，TF 更新 | 墙钟频率；仿真/墙钟跨度比约 0.289，不直接换算为网络丢包率 |
| E4 | 停机期间新数据是否中断 | 待测 | events、两端 CSV、pcap |
| E4 | 上/下行应用恢复时间，ms | 待测 | 各轮、是否人工干预、无恢复项 |

本轮不执行 E5，因此此表验证 AGV 替换后的通路与业务可用性；没有同负载换车前测量时，不据此宣称通信性能“完全不变”或“无退化”。

## 4. PPT 建议：7 页内容

如果放在已有汇报中，以下 7 页可直接作为一个章节，无需额外加封面。实验未完成时，标题写“方案/待验证”；得到数据后再改成实测结论。

| 页码与标题 | 页面核心内容 | 放什么图或证据 | 建议讲述 |
|---|---|---|---|
| 1 换车范围与验证问题 | 新增模型、碰撞/差速驱动、传感器、导航参数；保留 ROS 业务接口与 OAI 部署 | TurtleBot/AGV 对比图，列出 `/cmd_vel`、`/odom`、`/scan` | “换车后需要重新验证远程目标下发和数据回传。” |
| 2 实验拓扑与数据路径 | 标明 simulation、UE 内 Nav2/Bridge、gNB、UPF、RCC；分开标出 Gazebo Transport 与 ROS/DDS | 本文拓扑图，圈出 TUN 和 GTP-U 抓包点 | “本次测量重点是 RCC 到车端 ROS 的用户数据路径。” |
| 3 实验设计与指标 | E1～E4、次数/时长、消息 QoS、接收率与 RTT/恢复时间定义 | 四项实验矩阵，保留关键条件 | “正常通信、路径验证和故障对照分别提供不同证据。” |
| 4 正常链路与导航实测 | 接入成功、RCC 发新目标、收到新雷达/里程计和 action 反馈 | 1 张 RViz 场景图，1 个目标日志摘录，少量实测数字 | “在这组测试条件下，目标接收和反馈返回的成功数是……。” |
| 5 ROS 数据经过 5G 的证据 | 上、下行各一组 TUN/GTP-U 对应报文；标识同一业务 | 两组裁剪后的 Wireshark 详情图，标出序号/内层地址/载荷 | “这两组报文把应用数据与 5G 用户面对应起来。” |
| 6 中断与恢复实测 | 关 gNB 时间、两方向新消息中断、恢复时间、是否人工干预 | 墙钟时间曲线，阴影标记实际关闭区间；各轮恢复时间表 | “无线中断时新数据停止，恢复后第一个新序号在……秒到达。” |
| 7 四项实验结果与结论 | AGV 的接收率、RTT、目标反馈与恢复情况；写清轮数、失败和干预 | E1～E4 结果表，底部注明 RFsim 与未测范围 | “在已测负载和场景内，AGV 的通信通路与业务表现为……。” |

展示要求：

- 每页保留一个主要结论，日志只截取必要行，标上实验 ID 和时间。不要堆满终端截图。
- 时延图使用真实采样点；恢复图横轴用墙钟秒，标出故障和恢复事件。缺测数据留空，不能画成 RTT=0。
- 对比图展示每轮数据与样本数；吞吐若测量，注明是应用有效吞吐还是 iperf 吞吐。
- RTT 与消息接收率分开画，避免单位混在同一轴。故障期间的接收率/新消息数更适合展示中断。
- 配置代码和完整文件清单放附录，主内容优先展示部署位置、接口和实验结果。
- 未运行项写“待测”，失败轮次保留。当前隔离导航的 0.216 m 到达误差可作为模型/Nav2 基础验证，必须标注“不经过 5G”，不能放进完整链路通过率。

可在实测完成后使用的结论模板：

> 在【地图、负载、QoS】条件下，AGV 完成 E1～E4 验证。正常通信测试【轮数】轮、每轮【时长】秒，上/下行应用接收率为【实测值】，RTT P95 为【实测值】。抓包确认两个方向的目标 ROS 数据经 UE TUN 与 GTP-U 用户面转发。新目标的接收/反馈情况为【实测值】，导航到达成功数为【实测值】。gNB 中断恢复实验完成【成功数/总次数】，应用恢复时间为【各轮值】，其中【次数】次需要人工干预。以上结论仅覆盖本次 RFsim 场景与测试负载。

## 5. 工具说明与证据归档

### 5.1 探针工具能做什么

- [ros_link_probe.py](../tools/agv/ros_link_probe.py) 的 `run` 在已有 UE/RCC 容器内启动临时 ROS 节点，记录双向 sample 和 echo；不会配置路由、重启服务或发布 `/cmd_vel`。
- `mark` 在宿主机记录墙钟事件，只写日志，不执行停/启。
- `summarize` 在宿主机读取两个 CSV，统计唯一接收率、RTT、最大接收间隔和有事件标记时的恢复时间，不需要宿主机安装 ROS。
- 工具不自动判别流量是否经过 5G、不自动完成抓包关联或导航。`collected/evidence_complete` 的含义见 E2-5。
- 每次运行拒绝覆盖同名 CSV。正式采集不要同时运行同 run ID 的第二组探针；不同轮次使用不同目录、run ID 和事件日志。
- 生成时间和接收时间均使用主机墙钟，RTT 使用同一发送进程的单调时钟。当前同宿主机容器可按共享主机时钟分析；跨主机部署需先处理时钟同步，不能拿 ROS 仿真时间与墙钟直接相减。

工具验证记录：7 项离线统计/输入测试通过；在 `--network none` 的临时 ROS 2 Humble 容器内，两角色在共同 4 秒正式窗口各发送 40 条、各唯一接收 40 条，回显和汇总正常。此自检使用独立 domain 和本地通信，**未经过 OAI、TUN 或 5G**，其 RTT 不能填入 E2 的 5G 实测结果。

需要修改工具后复查离线统计时，可在仓库根目录运行：

```bash
python3 -m unittest discover -s tools/agv -p 'test_ros_link_probe.py' -v
```

### 5.2 现有工具的使用边界

- [NetworkMonitor](../phine-plugins/src/phine_plugins/src/NetworkMonitor.cc) 默认测 UE 与 `oai-ext-dn`，不直接等于 UE 与 RCC。界面“上/下行延迟”都是 ping RTT。
- NetworkMonitor 会交替执行 iperf3，主动制造负载。正常导航基准不要同时开启它；若开启，单列为“有吞吐压测”的实验。
- [注册检查脚本](../tests/integration/check_registration.sh) 主要匹配日志，不能替代会话、用户面和业务数据证据。
- [wait_for_ue_connected.sh](../demo_containerized/images/simulation/images/ue_amr/wait_for_ue_connected.sh) 只等 TUN 地址；当前外层 compose 未严格阻断其超时后的 ROS 启动。因此仍需做 E1。
- RFsim 中 AGV 在 Gazebo 里的距离/遮挡变化，不能自动当作无线信道变化。若后续做衰减或 IP 网络损伤实验，应明确配置的机制，另作性能实验。

ROS CLI 的图发现还会受到 daemon 启动环境与 Discovery Server 模式影响，出现“图里看不到，但专门订阅能收到”时应检查诊断环境，而非直接改业务节点。[ROS 2 官方发现与 CLI 说明](https://github.com/ros2/ros2_documentation/blob/humble/source/Tutorials/Advanced/Discovery-Server/Discovery-Server.rst)

### 5.3 本次保存目录

```text
experiments/<session>/
  E1/                     # 容器/镜像、DDS、TUN/路由、原始日志、ping、结论
  E2/R01/                 # 后续轮次 R02、R03 各自独立
    run.env               # 两端共同的 run ID 与正式开始时刻
    ue.csv                # UE 的实际发送、接收、回显，含正式窗口元数据
    rcc.csv               # RCC 对应记录
    summary.json          # 接收率、RTT、最大接收间隔
    ue_tun.pcap
    ue_public.pcap
    gnb_gtpu.pcap
  E3/                     # 生命周期、TF/频率、目标文件、UUID/反馈/结果
  E4/R01/                 # 后续 R02～R05 各自独立
    run.env
    events.jsonl          # 停/启请求与确认事件，人工动作也单独记录
    ue.csv
    rcc.csv
    summary.json          # 另有每方向 recovery_ms / 新序号
    *.pcap
    gnb_restart.log
    ue_processes_*.txt
  screenshots/            # PPT 的标注截图
```

后续轮次按 E2-7/E4-7 切换目录，并在所有终端重新加载共同环境；不要覆盖前一轮的结果。实验完成后再从真实日志生成图表，未测项保持“待测”。
