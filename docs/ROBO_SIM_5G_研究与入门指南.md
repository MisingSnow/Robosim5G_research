# RoboSim5G 研究与入门指南

> 适用对象：具备基本 Linux、Docker 或 ROS 2 使用经验，但暂时没有 5G 基础的研究者。
>
> 本文基于仓库 `main` 分支提交 `151b0477` 编写。项目仍在快速开发，命令或配置可能随版本变化。

## 1. 先用一句话理解这个项目

RoboSim5G 把 Gazebo 中的移动机器人、ROS 2 通信和一套真实运行的开源 5G 协议栈组合在同一个实验环境中，使研究者可以观察机器人控制、导航和数据通信在 5G 接入正常、断开或性能变化时的行为。

项目组合了以下系统：

- Gazebo Ignition Fortress：仿真仓库、机器人和基站模型。
- ROS 2 Humble：运行 TurtleBot3、Nav2、RViz 和机器人应用。
- OAI gNB/UE：模拟 5G 基站和终端的协议栈。
- 5G Core：可选择 OAI、free5GC 或 Open5GS。
- Docker Compose：启动和连接大量网络功能容器。
- Fast DDS Discovery Server：帮助分布在不同容器和网络中的 ROS 2 节点相互发现。
- RoboSim5G Gazebo 插件：从 SDF 世界文件读取 5G 参数，生成配置并启动 gNB、UE 容器。

这个项目的重点并不是“在 Gazebo 中画一个 5G 基站”，而是让机器人 ROS 2 数据真正经过 UE、gNB 和 5G Core 所建立的端到端网络。

## 2. 这个项目可以做什么

### 2.1 开箱即用的能力

当前仓库适合完成以下实验：

1. 建立完整的 5G 注册与数据会话
   - gNB 注册到 AMF。
   - UE 完成鉴权和注册。
   - UE 建立 PDU Session，并获得 5G 数据网地址。

2. 让机器人应用跨 5G 网络通信
   - RViz/远程控制侧和机器人侧运行在不同容器中。
   - ROS 2 话题及导航指令通过网络传输。
   - 可以给 TurtleBot3 下发 Nav2 Goal，观察其执行路径。

3. 研究失联和恢复
   - Gazebo GUI 提供 gNB 和 UE 电源插件。
   - 可以停止或重启 gNB/UE 的 OAI 进程。
   - 可观察失联期间导航、命令下发和恢复后的系统行为。

4. 观测网络性能
   - Network Monitor 使用 `ping` 测量时延。
   - 使用 `iperf3` 测量上下行吞吐率。

5. 比较不同 5G Core
   - OAI：当前项目集成和测试最完整。
   - free5GC：控制面使用 free5GC，用户面采用 OAI UPF 的混合方案。
   - Open5GS：仓库已提供 Compose 配置，但文档和自动测试覆盖相对不足。

6. 接入自己的机器人应用
   - 替换示例 Nav2 工作区。
   - 在 UE 机器人容器中构建自己的 ROS 2 package。
   - 通过 SDF 参数指定 package、bridge 和 launch 文件。

### 2.2 适合发展的研究课题

- 远程机器人在 5G 断链、重连时的任务容错策略。
- ROS 2 QoS 与 5G 网络性能之间的关系。
- 视频、激光雷达、控制指令等不同业务对吞吐和时延的需求。
- 多机器人共享一个 5G 网络时的资源竞争。
- 不同 5G Core 实现的部署复杂度、注册耗时和数据面性能比较。
- 5G 网络切片参数与机器人业务隔离。
- 边缘控制、云端规划和本地安全控制之间的功能划分。
- 面向机器人通信的故障注入、监控和自动恢复。

### 2.3 当前实现的边界

理解这个边界对选题非常重要：

- 项目运行的 gNB、UE 和 5G Core 是真实软件协议栈，不只是几个虚构节点。
- gNB 和 UE 之间使用 OAI RF Simulator，不需要真实 SDR、天线或频谱。
- 当前代码没有把 Gazebo 中的位置、距离、墙体或遮挡转换为射频路径损耗。
- 把机器人移到离 gNB 更远的位置，默认不会自动让信号变差。
- 仓库没有看到完整的无线信道、干扰、波束、切换或覆盖算法实现。
- Network Monitor 得到的是当前容器化网络和 5G 数据面的实际测试结果，但它不是一个精细的物理无线传播模型。

因此，本项目非常适合研究机器人系统与 5G 协议栈/网络服务的集成，但如果课题是覆盖规划、无线信道、波束赋形或基站切换，需要额外接入信道模型或专业网络仿真器。

## 3. 零基础需要理解的 5G 概念

### 3.1 5G 系统的最小结构

```text
机器人应用
    │
    │ IP / ROS 2 数据
    ▼
UE ───── 无线接入/RF Simulator ───── gNB ───── 5G Core ───── DN
终端                                  基站       核心网          数据网络
```

- UE（User Equipment）：用户设备。手机、车载终端、机器人上的 5G 模组都属于 UE。在本项目中，UE 是 OAI `nr-uesoftmodem` 进程，和 TurtleBot/ROS 2 应用一起工作。
- gNB（gNodeB）：5G 基站。负责无线接入以及 UE 和核心网之间的数据转发。在本项目中由 OAI gNB 容器实现。
- 5GC（5G Core）：5G 核心网。负责注册、鉴权、会话、策略和用户数据转发。
- DN（Data Network）：数据网络。可以理解为 UE 最终要访问的互联网、企业网、边缘服务器或测试服务器。OAI 示例中的 `oai-ext-dn` 扮演这个角色。

### 3.2 OAI 是什么

OAI 是 OpenAirInterface 的缩写，是一套开源 4G/5G 软件实现。它包含无线接入网和核心网组件。

在 RoboSim5G 中，“OAI”有两种不同语义，容易混淆：

1. OAI RAN
   - 提供 gNB 和 NR UE。
   - 即使选择 free5GC 或 Open5GS，gNB/UE 仍然来自 OAI。

2. OAI Core
   - 是三种可选 5G Core 之一。
   - 另外两种 Core 是 free5GC 和 Open5GS。

所以 `CORE_NETWORK=free5gc` 的含义是“OAI gNB/UE + free5GC Core”，并不是完全不使用 OAI。

### 3.3 控制面与用户面

5G 网络通常分成两类流量：

- 控制面：处理基站接入、UE 注册、鉴权、会话建立和策略。AMF、SMF、AUSF 等主要工作在控制面。
- 用户面：转发机器人真正的业务数据，例如 ROS 2 消息、视频或传感器数据。UPF 是关键用户面组件。

典型过程是：

1. gNB 与 AMF 建立连接。
2. UE 通过 gNB 请求注册。
3. 核心网根据 IMSI/SUPI、Key 和 OPc 对 UE 鉴权。
4. SMF 建立 PDU Session。
5. UPF 为 UE 转发业务数据。
6. 机器人才能通过 5G 用户面访问其他节点或数据网络。

“容器已经运行”不等于“5G 已经连通”。研究时要分别确认 gNB 注册、UE 注册和 PDU Session。

### 3.4 常见 5G Core 网元

| 缩写 | 名称 | 可先这样理解 |
|---|---|---|
| AMF | Access and Mobility Management Function | 接入入口，管理 UE 注册和移动性 |
| SMF | Session Management Function | 创建和管理 PDU Session |
| UPF | User Plane Function | 转发 UE 的实际业务数据 |
| AUSF | Authentication Server Function | 执行鉴权 |
| UDM | Unified Data Management | 管理用户身份和订阅数据 |
| UDR | Unified Data Repository | 保存订阅及策略数据 |
| NRF | Network Repository Function | 帮助各核心网服务发现彼此 |
| PCF | Policy Control Function | 管理网络策略和 QoS 规则 |

初次上手只需重点关注 AMF、SMF 和 UPF，其余网元先知道用途即可。

### 3.5 项目配置中的重要字段

| 字段 | 含义 | 项目示例 |
|---|---|---|
| MCC | 移动国家码 | `001` |
| MNC | 移动网络码 | `01` |
| PLMN | MCC + MNC，标识一个移动网络 | `001/01` |
| IMSI/SUPI | UE 的用户身份 | `001010000000101` |
| Key、OPc | UE 与核心网共享的鉴权材料 | 世界文件中的测试值 |
| DNN | UE 要连接的数据网络，类似 APN | `oai` 或 `internet` |
| S-NSSAI | 5G 网络切片标识 | SST、可选 SD |
| PDU Session | UE 到数据网络的一条逻辑数据会话 | 注册后由 SMF 建立 |
| N2 | gNB 与 AMF 之间的控制面接口 | NGAP/SCTP |
| N3 | gNB 与 UPF 之间的用户面接口 | GTP-U |

IMSI、Key、OPc、PLMN 和 DNN 必须在 UE 与核心网订阅配置中匹配，否则 UE 会鉴权失败或无法建立会话。仓库里的值是实验配置，不应当作为生产凭据。

## 4. RoboSim5G 内部是怎样工作的

### 4.1 容器和组件关系

全容器模式大致包含：

```text
simulation              Gazebo、世界、gNB/UE Gazebo 插件
rcc                     RViz 和远程控制端
discovery-server        Fast DDS Discovery Server
ue_turtlebot            OAI UE + ROS 2/Nav2 机器人程序
oai-gNB1                OAI gNB

mysql                   OAI Core 数据库
oai-nrf/udr/udm/ausf    用户、鉴权和服务发现
oai-amf                 gNB/UE 控制面入口
oai-smf                 PDU Session 管理
oai-upf                 用户数据转发
oai-ext-dn              数据网络/流量测试端
```

### 4.2 Gazebo 插件不是普通的显示插件

世界文件 [`world_only_oai.sdf`](../demo_containerized/images/simulation/gazebo_launch/src/ign_turtlebot/worlds/world_only_oai.sdf) 中有两个关键插件：

- `phine_plugins::gNB_plugin`
  - 读取 gNB IP、AMF IP、MCC/MNC 和网络名称。
  - 修改 gNB YAML 和 Docker Compose。
  - 启动 OAI gNB 容器。

- `phine_plugins::UE_plugin`
  - 读取 IMSI、Key、OPc、DNN、切片和机器人 launch 配置。
  - 准备机器人工作区并构建 `ue_amr` 镜像。
  - 修改 UE 配置并启动 UE/机器人容器。

这些插件通过 simulation 容器中挂载的 `/var/run/docker.sock` 操作宿主机 Docker。也就是说，simulation 容器拥有很高权限，只能对可信代码和世界文件使用。

### 4.3 ROS 2 为什么需要两套网络

项目主要使用：

- `phine-net`：5G Core、gNB、UE 和相关服务的 Docker 网络。
- `ros_gz_net`：Gazebo 与机器人侧 ROS/Gazebo bridge 的通信网络。
- Fast DDS Discovery Server：集中处理 ROS 2 节点发现，减少跨容器、多接口环境中的发现问题。

ROS 2 的发现流量和实际业务流量容易因多网卡、DDS 配置而出现问题，因此项目还提供 `ROS_DOMAIN_ID`、`IGN_PARTITION` 和 DDS XML 配置来隔离不同用户的实验。

## 5. 推荐的学习路线

不要一开始就修改核心网。推荐按下面六个阶段推进。

### 阶段 1：建立概念地图

目标：能够解释 `UE → gNB → AMF/SMF/UPF → DN`。

建议阅读：

1. 本文第 3、4 节。
2. [Docker 零基础与本项目命令说明](Docker_零基础与本项目命令说明.md)，先理解镜像、容器和 Compose。
3. [仓库根目录 README 的关键章节中文译读](README_关键章节中文译读.md)：Requirements 和插件行为。
4. [容器化示例 README 的启动与配置中文译读](demo_containerized_启动与配置中文译读.md)。

两份中文译读均附英文原文链接。首次运行不必读完英文 README 的全部章节；需要修改配置或排查细节时再核对原文与源码。

先不需要理解 NAS、NGAP、GTP-U 的每一个消息。

### 阶段 2：只启动 OAI Core

目标：认识核心网容器及日志，不启动 Gazebo。

```bash
cd /home/bing6866/work/bing_work/robosim5g/core_network_setup/oai
docker compose up -d
docker compose ps
docker logs -f oai-amf
```

观察重点：

- 各个 Network Function 是否健康运行。
- AMF 此时尚未出现 gNB 和 UE 注册是正常的。
- 使用 `docker compose config` 查看最终展开后的配置。

实验结束：

```bash
docker compose down
```

### 阶段 3：运行完整 OAI 示例

目标：让机器人通过完整 5G 链路工作。

先构建三个基础镜像：

```bash
cd /home/bing6866/work/bing_work/robosim5g/demo_containerized
GPU_RUNTIME=runc ./build_images.sh
```

然后启动：

```bash
GPU_RUNTIME=runc CORE_NETWORK=oai ./launch.sh

DRI_PRIME=pci-0000_06_00_0 GPU_RUNTIME=runc CORE_NETWORK=oai ./launch.sh
```

第一次运行会下载和构建大量镜像，UE 插件还会在 Gazebo 启动过程中构建 `ue_amr`，耗时较长。不要仅凭 RViz 尚未出现就立即判定失败。

启动后依次检查：

```bash
docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.Image}}'
docker logs oai-amf 2>&1 | tail -100
docker logs oai-gNB1 2>&1 | tail -100
docker logs ue_turtlebot 2>&1 | tail -100
```

成功标准：

- `oai-gNB1` 和 `ue_turtlebot` 都在运行。
- AMF 日志出现已连接 gNB。
- AMF 日志出现 UE 为 `5GMM-REGISTERED` 或 Registration Complete。
- UE 日志显示 PDU Session 建立和 UE 地址分配。
- RViz 能下发 Nav2 Goal，机器人开始移动。

结束实验：

```bash
CORE_NETWORK=oai ./kill.sh
```

### 阶段 4：做项目自带的断网实验

目标：理解 5G 可用性对机器人控制面的影响。

1. 在 RViz 中发送一个 Nav2 Goal。
2. 在 Gazebo GUI 添加 `UE_Power_Plugin` 和 `gNB_Power_Plugin`。
3. 关闭 UE 或 gNB。
4. 尝试发送新的目标，记录现象和时间。
5. 恢复 UE/gNB，观察注册、ROS 2 通信和任务是否自动恢复。

建议记录：

- 断开时机器人是否继续执行已有局部规划。
- 新目标是否丢失、超时或在恢复后执行。
- 重新注册用时。
- ROS 2 节点发现恢复用时。
- UE/gNB/AMF 日志中的关键事件时间戳。

这会形成一个很好的第一个研究实验：区分“机器人本地自治能力”和“网络远程控制能力”。

### 阶段 5：测量网络性能

目标：建立基线数据。

使用 Gazebo Network Monitor，分别记录：

- 上行/下行 RTT。
- 上行/下行吞吐率。
- 空闲状态和机器人运行状态的数据。
- 多次重复实验的平均值与波动。

需要注意，Network Monitor 内部通过 `docker exec` 调用 `ping` 和 `iperf3`。测试流量本身可能影响其他业务，尤其是在持续运行吞吐测试时。

### 阶段 6：再进行代码和课题扩展

推荐的扩展顺序：

1. 修改 ROS 2 应用，而不是先修改 5G Core。
2. 增加应用层状态监控和断链保护。
3. 使用 Linux `tc/netem` 注入可控的时延、丢包和带宽限制。
4. 比较不同 ROS 2 QoS 设置。
5. 再尝试 free5GC/Open5GS 或多 UE。
6. 最后考虑无线信道、切换和网络切片等复杂课题。

## 6. 首次运行前的环境检查

项目声明的基准环境是 Ubuntu 22.04、ROS 2 Humble、Docker 和 Docker Compose。全容器模式主要依赖 Docker，宿主机不必完整安装 Gazebo。

### 6.1 检查 Docker

```bash
docker --version
docker compose version
docker info
```

如果 `docker info` 提示无法访问 `/var/run/docker.sock`，需要为当前用户配置 Docker 权限，或者使用管理员认可的运行方式。常见配置方法为：

```bash
sudo usermod -aG docker "$USER"
```

执行后通常需要注销并重新登录。加入 `docker` 用户组实际上会授予接近 root 的主机控制能力，只应在可信机器上这样做。

### 6.2 检查磁盘和图形环境

```bash
df -h .
xhost
```

建议在构建前预留充足空间，因为 ROS、Gazebo、三个 Core 和 OAI RAN 镜像都比较大。远程服务器没有 X11 时，需要额外配置图形转发或改成 headless 运行。

### 6.3 首次使用 CPU 模式

启动脚本当前默认偏向 NVIDIA runtime。为了减少变量，第一次建议显式使用：

```bash
GPU_RUNTIME=runc CORE_NETWORK=oai ./launch.sh
```

确认 CPU 模式成功后，再安装并验证 NVIDIA Container Toolkit，切换为 `GPU_RUNTIME=nvidia`。

### 6.4 避免多人冲突

同一台机器多人实验时，应为每个人设置不同值：

```bash
ROS_DOMAIN_ID=42 IGN_PARTITION=user42 GPU_RUNTIME=runc CORE_NETWORK=oai ./launch.sh
```

但是固定 Docker 容器名和固定 IP 仍可能冲突，因此不同用户最好使用不同主机/虚拟机，或进一步修改 Compose 和世界配置。

## 7. 如何阅读代码

建议按运行链路阅读，而不是按目录逐个读：

1. [`demo_containerized/launch.sh`](../demo_containerized/launch.sh)
   - 看核心网、DDS、Gazebo 和 RCC 的启动顺序。

2. [`docker-compose-ue.yml`](../demo_containerized/oai/docker-compose-ue.yml)
   - 看 robot、rcc、discovery-server 和 simulation 容器。

3. [`world_only_oai.sdf`](../demo_containerized/images/simulation/gazebo_launch/src/ign_turtlebot/worlds/world_only_oai.sdf)
   - 看 UE/gNB 插件参数如何声明。

4. [`gNB_plugin.cc`](../phine-plugins/src/phine_plugins/src/gNB_plugin.cc)
   - 看 gNB 配置如何被改写、容器如何启动。

5. [`UE_plugin.cc`](../phine-plugins/src/phine_plugins/src/UE_plugin.cc)
   - 看 UE 身份、机器人镜像及 ROS launch 如何组合。

6. [`NetworkMonitor.cc`](../phine-plugins/src/phine_plugins/src/NetworkMonitor.cc)
   - 看时延和吞吐测试如何实现。

7. [`nav_stack.launch.py`](../demo_containerized/images/simulation/nav_stack/src/ign_turtlebot/launch/nav_stack.launch.py)
   - 看示例机器人如何启动 Nav2。

阅读时把代码分为三层：

- 编排层：Shell、Dockerfile、Compose。
- 5G 配置层：gNB/UE/Core YAML、PLMN、DNN、鉴权和 IP。
- 机器人层：Gazebo、ROS 2、Nav2、DDS、ros_gz_bridge。

## 8. 推荐的第一个正式研究实验

### 8.1 问题

“5G 链路中断和恢复如何影响远程导航指令以及机器人本地任务执行？”

### 8.2 自变量

- 断开对象：UE 或 gNB。
- 断开时间：例如 2、5、10 秒。
- 断开发生时机：机器人静止、规划中、运动中。
- ROS 2 QoS：可靠/尽力而为，合适时再扩展。

### 8.3 因变量

- 5G 重新注册时间。
- ROS 2 通信恢复时间。
- 新目标成功接收的时间。
- 已有导航任务是否继续。
- 轨迹偏差和任务总完成时间。
- 中断前后 RTT、吞吐率变化。

### 8.4 需要采集的证据

- AMF、gNB、UE 日志。
- ROS 2 bag。
- Nav2 状态和轨迹。
- Network Monitor 或独立 `ping`/`iperf3` 结果。
- 每个事件使用统一时间基准的时间戳。

先进行 10 次左右的重复实验，建立无故障基线，再注入中断。不要只依赖一次 GUI 观察得出结论。

## 9. 常见问题定位方法

### 9.1 核心网容器没有正常运行

```bash
cd core_network_setup/oai
docker compose ps
docker compose logs --tail=100
```

重点检查数据库、NRF、AMF、SMF 和 UPF。

### 9.2 gNB 未注册

```bash
docker logs oai-gNB1 2>&1 | tail -200
docker logs oai-amf 2>&1 | tail -200
```

检查：

- gNB 和 AMF IP。
- MCC/MNC/PLMN 是否一致。
- `phine-net` 是否存在。
- gNB 容器是否能访问 AMF 的 N2 地址。

### 9.3 UE 未注册

```bash
docker logs ue_turtlebot 2>&1 | tail -200
docker logs oai-amf 2>&1 | tail -200
```

检查：

- IMSI、Key、OPc 是否和核心网订阅一致。
- UE 与 gNB 载频是否一致。
- gNB 是否已经注册。
- DNN 和 S-NSSAI 是否被核心网接受。

### 9.4 UE 注册了但数据不通

检查：

- 是否成功建立 PDU Session。
- UE 是否取得 `10.x.x.x` 地址。
- gNB 到 UPF 的 N3/GTP-U 链路。
- UPF 路由和 DN 返回路由。
- Docker 网络及容器内路由表：`ip addr`、`ip route`。

### 9.5 5G 数据面正常但 ROS 2 节点互相看不到

检查：

- `ROS_DOMAIN_ID` 是否一致。
- `ROS_DISCOVERY_SERVER` 是否一致。
- discovery-server 是否运行。
- DDS XML 中的接口白名单。
- `ros_gz_bridge` 是否启动。
- 多网卡环境中 DDS 选中了哪一个接口。

这类问题属于 ROS 2/DDS 发现问题，不一定是 5G 注册问题。

### 9.6 构建 simulation 镜像失败

当前 [`images/simulation/Dockerfile`](../demo_containerized/images/simulation/Dockerfile) 的依赖列表和 `.bashrc` 写入区域存在可疑的反斜杠续行，尤其是 `ros-humble-velocity-controllers` 行和 `FASTRTPS_DEFAULT_PROFILES_FILE` 行。如果构建在这些位置报错，应先修复续行和缺失的 `&&`，再重试。

## 10. 当前版本需要谨慎对待的地方

1. simulation 容器是 privileged，并挂载 Docker Socket，安全权限很高。
2. 插件使用 `system()` 拼接命令，SDF 参数和路径必须来自可信来源。
3. 插件会原地修改 Compose/YAML，异常退出后应检查 `git status`。
4. UE 镜像在仿真启动时构建，第一次启动很慢。
5. OAI Core 镜像部分使用 `develop` 标签，可重复性弱于固定版本。
6. 当前自动集成测试主要覆盖 OAI，free5GC/Open5GS 需要自行加强验证。
7. 根 README 和 `doc/5G_CORE_NETWORKS.md` 有部分过期描述，应以实际 Compose 和代码为准。
8. 外部核心网模式会读取 `UE_CARRIER_FREQ`，但 UE 插件当前又有硬编码载频，使用前应修正和验证。
9. 多 gNB/多 UE 的配置文件原地修改方式可能产生竞争，不宜直接假设已经支持可靠并发。

## 11. 建议维护的研究记录

每次实验至少记录：

- Git commit ID。
- 选择的 Core 和所有镜像 tag/digest。
- 世界文件及 UE/gNB 参数。
- ROS_DOMAIN_ID、IGN_PARTITION、ROS 2 QoS。
- 主机 CPU、内存、GPU、Docker 版本。
- 启动、注册、PDU Session 和故障注入时间。
- 原始日志与 rosbag。
- 是否修改过仓库中的生成配置。

可以为每个实验建立独立目录：

```text
experiments/
└── 2026-xx-xx-ue-disconnect-5s/
    ├── README.md
    ├── parameters.yaml
    ├── logs/
    ├── bags/
    └── results/
```

这样能避免最终只有截图，却无法复现实验。

## 12. 一份最短的上手清单

- [ ] 能解释 UE、gNB、5G Core 和 DN。
- [ ] 能解释 AMF、SMF、UPF 的作用。
- [ ] `docker info` 正常。
- [ ] 有足够磁盘空间。
- [ ] 先使用 `GPU_RUNTIME=runc`。
- [ ] 单独启动 OAI Core 并查看 AMF 日志。
- [ ] 构建 containerized demo 镜像。
- [ ] 完整启动并确认 gNB 注册。
- [ ] 确认 UE 注册和 PDU Session。
- [ ] 用 RViz 下发 Nav2 Goal。
- [ ] 完成一次 UE/gNB 断开与恢复实验。
- [ ] 保存日志和实验参数。
- [ ] 建立性能基线后再修改代码。

完成以上步骤后，你已经具备研究这个项目所需的最小 5G 背景，并且能够分辨问题发生在核心网、无线接入、Docker 网络还是 ROS 2/DDS 层。
