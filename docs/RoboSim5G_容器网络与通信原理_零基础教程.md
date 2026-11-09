# RoboSim5G 容器、网络与通信原理：零基础教程

> 面向已经能够启动项目，但对 Docker、网络、ROS 2 和 5G 之间的关系还不熟悉的读者。
>
> 根据 2026-10-07 本地仓库的 `demo_containerized`、OAI Compose、Gazebo 插件与 ROS launch 文件编写。重点是当前 `CORE_NETWORK=oai` 的容器化演示，不把所有可选功能都视为已经启用。地址是当前配置示例，运行状态和分配的 UE 地址需要实际检查。
>
> 本文解释原理并提供以只读检查为主的练习，不需要一开始就掌握完整的 5G 标准。

## 阅读路线

第一遍：读第 1、2、4、5、7、8、9 节，建立整体认识。

第二遍：跟着第 3、6、10、11 节，对照源码和终端理解实现。

第三遍：做第 13 节的练习，再按第 14 节补基础。遇到故障时查第 12 节。

## 1. 先理解项目最终要做什么

普通机器人仿真通常只有一条比较短的链路：在 Gazebo 中生成机器人，ROS 2 读取传感器，Nav2 计算运动指令，再把指令发给仿真机器人。

RoboSim5G 在此基础上增加了通信实验：把远程控制界面与机器人程序分开，并运行 OAI 的 UE、基站和核心网，让远程机器人业务能够使用一条软件实现的 5G 数据链路。

这里需要同时理解两套系统：

| 系统 | 解决的问题 | 本项目主要组件 |
|---|---|---|
| 机器人系统 | 小车在哪里、目标在哪里、如何避障和运动 | Gazebo、ROS 2、Nav2、RViz、ROS–Gazebo Bridge |
| 通信系统 | 机器人如何接入网络、如何获得地址、业务数据如何传输 | OAI UE、gNB、5G Core、Docker 网络、Linux 路由、DDS |

Docker 把这些程序和它们需要的软件环境组织起来。Docker 不是机器人算法，也不是 5G 协议栈，更不是 ROS 通信协议。

一个有用的总览如下。图中每条线都标注了用途，不能把所有箭头都理解为同一种通信。

```mermaid
flowchart LR
    R["rcc 容器：RViz"]
    D["discovery-server：DDS 发现服务"]
    U["ue_turtlebot：OAI UE + ROS Bridge + Nav2"]
    G["oai-gNB1：OAI 基站"]
    P["oai-upf：用户面转发"]
    C["AMF / SMF / AUSF / UDM 等：核心网控制功能"]
    S["simulation：Gazebo + 仿真插件 + 部分 ROS 节点"]
    R -. "ROS 发现信息" .-> D
    U -. "ROS 发现信息：可经 5G 数据链路" .-> D
    R <-->|"预期远程 ROS 业务路径：需实测确认"| P
    P <-->|"GTP-U 用户面隧道"| G
    G <-->|"RFsim 软件无线链路"| U
    G -. "接入控制信令" .-> C
    C -. "建立会话和配置转发" .-> P
    U <-->|"Gazebo Transport：ros_gz_net"| S
```

这是一张功能关系图，不是抓包得到的逐包网络拓扑。后文会区分应用数据路径、发现路径和底层承载。

## 2. 容器里到底是什么？它是不是一台虚拟电脑？

### 2.1 四个容易混淆的概念

| 概念 | 初学者可以怎样理解 | 项目例子 |
|---|---|---|
| Dockerfile | 制作软件环境的配方 | 安装 ROS、Nav2、Gazebo，然后复制项目代码 |
| 镜像 image | 按配方制作好的文件系统模板 | `simulation`、`rcc`、`ue_amr` |
| 容器 container | 使用镜像运行起来的隔离环境及其中的进程 | `simulation`、`rcc`、`ue_turtlebot` |
| Compose service | YAML 中的一份启动说明 | `robot_1` 服务使用 `ue_amr` 镜像，容器名设置为 `ue_turtlebot` |

因此：`robot_1`、`ue_amr`、`ue_turtlebot` 分别是服务名、镜像名、容器名，不是同一个名字的三种写法。

容器共享宿主机 Linux 内核，但通常拥有隔离的进程视图、文件系统视图和网络空间。它不是每个都运行一个独立内核的完整虚拟机。

可以在一个容器里同时运行多个程序。本项目的 UE 容器就运行 OAI 协议栈、ROS Bridge 和 Nav2；Nav2 还可以在一个组件容器进程中加载多个 ROS 节点。

所以这三个数量没有一一对应关系：

```text
Docker 容器数量 ≠ Linux 进程数量 ≠ ROS 2 节点数量
```

### 2.2 “隔离”不代表绝对隔绝

容器可以加入共同网络、挂载宿主机文件、使用宿主 GPU，也可以被授予更高权限。

本项目多个容器使用 `privileged: true`，方便创建 TUN 接口、改路由和访问图形设备。`simulation` 还挂载 Docker socket，所以里面的插件能请求宿主 Docker 创建其他容器。这是本项目能从 Gazebo 自动启动 UE/gNB 的原因之一，也说明这些演示容器拥有较高权限，并不是强隔离的生产安全设计。

### 2.3 镜像不包含“运行中的网络状态”

镜像包含软件、代码和文件；容器 IP、路由、进程、UE 注册状态是在启动后创建的。

你把 `ue_amr` 镜像构建好，不代表 UE 已连接 5G。就像电脑装好浏览器，不代表已经连接互联网。

基础概念可对照 [Docker 官方：镜像](https://docs.docker.com/get-started/docker-concepts/the-basics/what-is-an-image/)。

## 3. 本项目的容器如何构建出来

### 3.1 两种来源：直接拉取与本地构建

| 运行角色 | 镜像来源 | 构建/启动线索 |
|---|---|---|
| 核心网功能与数据库 | OAI 官方预构建镜像、MySQL 镜像 | `core_network_setup/oai/docker-compose.yml` 中的 `image:` |
| gNB | OAI 预构建基站镜像 | `oai/docker-compose-gNB.yml` |
| simulation | 本地 Dockerfile 构建 | `images/simulation/Dockerfile` |
| rcc | 本地 Dockerfile 构建 | `images/rcc/Dockerfile` |
| discovery-server | 本地 Dockerfile 构建 | `images/dds_discovery_server/Dockerfile` |
| ue_turtlebot | 基于 OAI UE 镜像再安装 ROS/Nav2、复制导航代码 | `images/simulation/images/ue_amr/Dockerfile` |

上表中 `images/`、`oai/` 是 `demo_containerized` 下的目录。

当前 `build_images.sh` 只显式构建 `simulation`、`rcc`、`dds_discovery_server`。UE 镜像另由 Gazebo 的 `UE_plugin` 在启动世界时构建。因此“主镜像构建成功”之后，首次启动仍可能下载 ROS 包并构建 UE 镜像。

### 3.2 读懂一个 Dockerfile 的基本动作

```dockerfile
FROM ubuntu:22.04
RUN apt-get update && apt-get install -y ...
WORKDIR /app
COPY nav_stack nav_stack
RUN /bin/bash -c "source /opt/ros/humble/setup.bash && cd /app/nav_stack && colcon build"
```

逐行理解：`FROM` 选择基础环境；`RUN` 在构建阶段执行命令；`WORKDIR` 设置后续工作目录；`COPY` 把构建上下文中的文件复制进镜像；`colcon build` 编译 ROS 工作空间。

`docker build -t simulation .` 中的 `.` 是构建上下文目录，`COPY` 的源路径相对它解析，而不是相对你想象的整个仓库。`-t` 给生成的镜像打标签。

`RUN` 在构建镜像时执行，Compose 的 `entrypoint` 在启动容器时执行。不要把二者混淆。

`ARG` 是构建参数，例如 UE Dockerfile 中的 `ROBOT_PROJECT_NAME`；Compose 的 `environment` 是容器运行时环境变量。除非显式写入，构建参数不会自动成为运行时变量。

### 3.3 为什么重复执行不一定重新下载

Docker 会复用可用的镜像层与构建缓存。没有变化的早期步骤可以显示 `CACHED`。

但是缓存不是通用断点续传：某个 `RUN apt-get ...` 中途失败，这一步通常不会生成成功缓存层，重试可能重新下载该步骤中的软件包。修改前面的步骤也会使依赖它的后续步骤重新执行。

还有两类不同下载：`docker pull` 拉镜像层；Dockerfile 中的 `apt-get` 下载软件包。Docker Hub 镜像代理主要影响前者，ROS/Ubuntu 软件源影响后者。

### 3.4 改了代码，容器为什么没有变化

| 文件进入容器的方式 | 宿主机修改后会怎样 |
|---|---|
| Dockerfile 的 `COPY` | 已运行容器不会自动更新，需要重新构建镜像并重建容器；ROS 代码还可能需要重新编译 |
| Compose 的文件/目录挂载 | 容器能看到挂载文件的新内容，但程序通常仍需重新加载配置 |
| `docker cp` 手动复制 | 只修改指定容器，后续重建容器可能丢失 |

`docker restart` 只是重启现有容器，不会把它换成刚构建的新镜像。

## 4. 为什么有这么多容器？每个都有什么职责

### 4.1 机器人、仿真与通信接入侧

| 容器 | 主要运行内容 | 是否有 ROS 节点 | 重要边界 |
|---|---|---|---|
| `simulation` | Gazebo 世界、机器人模型、物理和传感器、项目插件、`robot_state_publisher`、创建实体的辅助程序 | 有；部分 Gazebo 插件也在 Gazebo 进程中使用 ROS | 不负责完整 Nav2 导航算法 |
| `ue_turtlebot` | `nr-uesoftmodem`、ROS–Gazebo Bridge、Nav2、静态 TF 发布器 | 有，而且不止一个 | 同时承担“5G 终端”与“机器人软件” |
| `rcc` | 等待检查脚本、RViz 与导航交互客户端 | 有 | 显示地图并发目标，不直接模拟车轮 |
| `discovery-server` | `fastdds discovery` | 主体是 DDS 服务，不是普通 ROS 应用节点 | 安装了 ROS 环境不等于正在运行 ROS 节点 |
| `oai-gNB1` | `nr-softmodem` 基站协议栈 | 当前入口未启动 ROS 节点 | Gazebo 中的 gNB 插件有 ROS 功能，不代表这个 OAI 基站容器有 ROS 节点 |

Gazebo 中的小车叫 `waffle`，UE 容器叫 `ue_turtlebot`。前者是仿真模型名称，后者是运行机器人软件和通信终端的容器名称。

### 4.2 OAI 核心网容器

核心网运行的是 5G 网络功能，不是机器人节点。

| 容器 | 名称展开/职责 | 新手可以怎样记 |
|---|---|---|
| `oai-amf` | Access and Mobility Management Function：接入与移动性管理 | 处理终端接入、注册等控制流程 |
| `oai-smf` | Session Management Function：会话管理 | 管理 PDU 会话、地址分配流程和 UPF 转发规则 |
| `oai-upf` | User Plane Function：用户面功能 | 实际处理终端业务 IP 包的转发与隧道 |
| `oai-ausf` | Authentication Server Function：鉴权服务 | 参与验证终端身份 |
| `oai-udm` | Unified Data Management：用户数据管理 | 管理和提供用户订阅相关信息 |
| `oai-udr` | Unified Data Repository：统一数据仓库 | 存取订阅等结构化数据 |
| `mysql` | 当前部署使用的数据库 | 保存初始化 SQL 提供的用户资料等 |
| `oai-nrf` | Network Repository Function：网络功能注册与发现 | 核心网各功能的服务目录 |
| `oai-pcf` | Policy Control Function：策略控制 | 提供 QoS 等策略决策 |
| `oai-ext-dn` | 外部数据网测试容器 | 便于测试 UE 数据网络；不等于整个互联网 |

以上是入门职责划分，实际 5G 注册、鉴权和会话建立涉及多个功能配合，不能把它理解为每一步只由一个容器独立完成。架构定义可进一步参考 [3GPP TS 23.501（ETSI 发布版本）](https://www.etsi.org/deliver/etsi_ts/123500_123599/123501/16.16.00_60/ts_123501v161600p.pdf)。

### 4.3 为什么不把核心网写进一个大容器

5G 核心网本身按网络功能分工。把它们分别部署，方便独立配置、更新、检查日志、定位故障，以及在更大的部署中独立扩缩容。

例如用户面性能不足时，可以重点研究 UPF；鉴权失败时，应该查 AMF/AUSF/UDM/UDR，而不是先调 Nav2。

这不是“Docker 要求程序拆成这么多份”。也可以做合并部署，但当前仓库选择了分别运行的架构。代价是配置、网络和依赖关系更复杂。

## 5. 把控制面和用户面分开理解

### 5.1 控制面：把连接建立起来

控制面回答“你是谁、能否接入、使用哪个数据网络、转发规则是什么”等问题。

可以先记住一个简化顺序：gNB 与 AMF 建立接入控制连接；UE 经 gNB 发起注册和鉴权；核心网协作建立 PDU 会话；UE 获得数据地址；SMF 配置 UPF 的用户面转发规则。

实际步骤会交叉进行，这不是可逐行替代标准流程的时序图。

### 5.2 用户面：传输业务数据

建立好会话后，远程机器人业务可以走下面的路径：

```text
机器人 ROS 应用
  → UE 的 oaitun_ue1
  → OAI UE 协议栈
  → RFsim
  → OAI gNB
  → GTP-U
  → UPF
  → RCC / Discovery Server 所在的数据网络
```

反向数据也要有正确的返回路径。

不是每个 `/scan` 数据包都依次经过 MySQL、AUSF、UDM、NRF 和 AMF。它们主要协助建立与维护网络控制状态；大批业务数据的转发由用户面承担。

### 5.3 “5G 仿真”是否真的在空气中发射信号

当前 UE/gNB 启动选项包含 `--rfsim`，用软件网络传输承载无线侧仿真数据，不要求这台电脑通过真实射频硬件发射 5G 信号。

这形成两层不同含义的网络：外层 Docker/Linux 网络连接 UE、gNB 等进程；内层是 5G 协议栈建立的用户数据通信。

同一台电脑上有一个 Docker bridge，不意味着 5G 协议栈已经被绕过。是否绕过要看具体业务流选择了哪一个接口和路由。

## 6. 启动脚本到底怎样把它们组织起来

`launch.sh` 的职责是编排：设置环境变量、调用 Compose、创建网络、执行等待检查。它本身不是 5G 协议栈，也不是 Nav2。

```mermaid
flowchart TD
    A["launch.sh：选择 OAI、路由、GPU 等参数"] --> B["核心网 Compose：启动数据库与网络功能"]
    B --> C["等待：MySQL healthy + 关键容器存在"]
    C --> D["创建 ros_gz_net；启动 DDS 发现服务"]
    D --> E["启动 simulation"]
    E --> F["Gazebo 加载 SDF 世界"]
    F --> G["UE_plugin：修改配置、构建 ue_amr、启动 robot_1"]
    F --> H["gNB_plugin：修改基站配置、启动 gNB"]
    G --> I["UE 建立隧道；启动 ROS Bridge 和 Nav2"]
    A --> J["脚本随后启动 rcc"]
    I -. "满足等待检查" .-> J
    J --> K["RViz；超时则以诊断用途启动"]
```

gNB/UE 插件的具体执行先后取决于世界加载过程。不要把上图理解为插件之间存在严格的健康依赖等待。

当前 OAI 世界的 `UE_plugin::Configure` 会调用 UE 镜像构建和 Compose 启动，`gNB_plugin` 也会调用 Compose。它们不是必须等用户点击按钮才首次启动；GUI 的电源按钮是额外的控制入口。

### 6.1 为什么 simulation 能启动别的容器

Compose 把宿主机的 `/var/run/docker.sock` 挂载进了 `simulation`。里面的 Docker 客户端通过这个 socket 调用宿主机 Docker daemon。

创建出来的 UE/gNB 容器是与 `simulation` 并列的宿主机容器，并不是普通意义上装在 `simulation` 内部的“子容器”。

### 6.2 两种路径变量为什么不能混用

`PROJECT_PATH=/app` 表示 simulation 内部的项目目录。`DEMO_PROJECT_PATH` 表示宿主机上的 `demo_containerized` 目录。

插件读写容器中的 `/app/oai`；该目录挂载自宿主机目录，因此改动能反映到宿主机。插件通过宿主 Docker 创建 UE 时，挂载源路径又必须让宿主 Docker 找得到，不能随意用一个只有 simulation 内部存在的路径。

### 6.3 怎样读“启动成功”

本项目的核心网等待脚本主要检查 MySQL 的健康状态，以及 NRF/AMF/SMF/UPF 容器是否存在于运行列表。这不是完整的 5G 业务验收。

UE/gNB 的健康检查主要检查协议栈进程是否存在，也不等于用户面已经能收发数据。

部分入口末尾有 `tail -f /dev/null`，所以即使某个后台 ROS 进程退出，容器仍可能显示 `Up`。

目前 RCC 等待脚本还有超时兜底：超时后允许启动 RViz 以便诊断。因此“看到了 RViz”不保证导航已经全部就绪。

## 7. IP、网段、网卡、网关和路由分别是什么

### 7.1 用一个地址把概念串起来

例如 `192.168.70.151/26`：IP 地址标识一个接口；`/26` 表示其中前 26 位用于确定网段。这个地址属于 `192.168.70.128/26`，掩码为 `255.255.255.192`。

这个 `/26` 一共有 64 个地址，传统 IPv4 子网可用主机范围是 `.129` 到 `.190`，`.128` 是网络地址，`.191` 是广播地址。Docker 网关也要占用其中的一个地址。

网段不是给程序起的任意标签，而是 Linux 判断目标是否在本地链路，以及如何匹配路由的依据。`ROS_DOMAIN_ID` 和 `IGN_PARTITION` 才是另外两类逻辑通信分组。

### 7.2 当前项目有三个主要地址范围

| 范围 | 类型 | 主要用途 | 创建/配置位置 |
|---|---|---|---|
| `192.168.70.128/26` | Docker bridge 网络 `phine-net` | 核心网功能、gNB、UE 的基础网络、RCC、DDS 服务 | 核心网 Compose |
| `192.168.73.128/26` | Docker bridge 网络 `ros_gz_net` | simulation 与 UE 中 ROS–Gazebo Bridge 的 Gazebo Transport 通信 | `launch.sh` |
| `10.0.0.0/24` | 5G PDU 会话的数据地址池 | 机器人通过 UE 隧道与外部通信 | OAI 核心网 DNN 配置；UE 接入后获得地址 |

`10.0.0.0/24` 在这里不是第三个同名 Docker bridge。UE 中的 `oaitun_ue1` 是协议栈建立的虚拟 TUN 接口。

`public_net` 是 Compose 中的网络键名，映射到 `phine-net`。这里的“public”不意味着这些地址是互联网公网 IP；它们仍是私有地址。

### 7.3 常用地址表

| 角色 | phine-net 地址 | ros_gz_net 地址 | 5G 隧道地址 |
|---|---|---|---|
| NRF | `192.168.70.130` | — | — |
| MySQL | `192.168.70.131` | — | — |
| AMF | `192.168.70.132` | — | — |
| SMF | `192.168.70.133` | — | — |
| UPF | `192.168.70.134` | — | — |
| 测试 DN | `192.168.70.135` | — | — |
| UDR / UDM / AUSF / PCF | `.136 / .137 / .138 / .139` | — | — |
| UE / robot_1 | `192.168.70.150` | `192.168.73.150` | 示例 `10.0.0.2`，以实际分配为准 |
| RCC | `192.168.70.151` | — | — |
| simulation | `192.168.70.152` | `192.168.73.151` | — |
| DDS 发现服务 | `192.168.70.159` | — | — |
| gNB1 | `192.168.70.160` | — | — |

UE 具有三个地址并不矛盾：一张“基础网络通行证”、一张“仿真内部通行证”、一张“5G 业务通行证”。它们分别属于不同接口与用途。

### 7.4 bridge、网关与下一跳的区别

Docker bridge 可以先理解为宿主机上的虚拟交换机，连接一组容器的虚拟网卡。宿主机上的 bridge 接口还可以有自己的 IP，承担容器默认网关等功能。

同一网段内的容器通常可以直接通信，不需要先交给 UPF。跨网段通信则需要路由及相应的转发能力。

“网关”是从某个节点、某条路由的角度说的下一跳，不是整个项目只存在一个固定网关。

| 语境 | 当前项目中的含义 |
|---|---|
| Docker 网络网关 | bridge 对应的宿主机地址，常用于默认路由；用 `docker network inspect` 查询 |
| `UE_ROUTE_GW=192.168.70.134` | RCC 等节点访问 UE 数据网段时使用的 UPF 下一跳 |
| UE 的数据接口 | `oaitun_ue1`，让业务包进入 UE 协议栈；不是必须再配置一个同网段网关 IP 才能工作 |
| 核心网 `remote_n6_gw` | UPF 配置字段；当前 simple-switch 配置中的 `127.0.0.1` 是占位值，不能当作 RCC 访问 UE 的网关 |

用户定义 bridge 的基本行为见 [Docker 官方：bridge 网络](https://docs.docker.com/engine/network/drivers/bridge/)。本项目每条业务是否经 5G，还需结合后面的路由与接口约束判断。

### 7.5 路由的工作方式：查表，而不是猜目的地

在 RCC 中可以看到类似：

```text
default via 192.168.70.129 dev eth0
10.0.0.0/24 via 192.168.70.134 dev eth0
192.168.70.128/26 dev eth0 src 192.168.70.151
```

`.129` 是常见示例网关，实际值以检查结果为准。

把第二行翻译成中文：如果目标地址属于 `10.0.0.0/24`，把包从 `eth0` 交给 `192.168.70.134`。

目标 `192.168.70.159` 属于本地 `/26`，通常直接从本地链路发送；目标 `10.0.0.2` 匹配 UE 路由，先交给 UPF；其他目标没有更具体规则时，使用默认路由。

Linux 优先使用最长前缀匹配。因此 `/24` 对应的明确路由会优先于 `/0` 的默认路由，而不是因为它写在表中的某个顺序就优先。

路由解决“从哪个接口交给谁”，不会自动创建 5G 会话，不会自动放行防火墙，也不会自动开启对端的 IP 转发。

### 7.6 为什么返回方向也必须配置

假设 UE 的 DDS 节点宣告自己位于 `10.0.0.2`。RCC 知道这个地址后，仍然要通过 UPF 才能把包送到终端。DDS 发现服务给 UE 回复时也需要可用的返回路径。

这就是 `rcc`、`discovery-server`、`simulation` 的入口添加 UE 网段路由的原因。

上行能够发送，不保证下行能返回。实际链路还涉及 UPF 的 SNAT、GTP-U 转发规则、UE 会话状态等。本项目核心网启用了 UPF SNAT；不能仅靠一张简化路径图断言所有抓包点看到的源 IP 都相同。

### 7.7 为什么网段和路由范围不完全一样

核心网 DNN 配置中的 `oai` 地址池是 `/24`；当前世界文件给 UE DDS 白名单使用的是 `10.0.0.0/28`；测试 DN 的返回路由还使用 `10.0.0.0/16`。

它们分别表示地址分配池、允许通信接口的地址范围、路由匹配范围，并不是同一件事。`/28` 小于 `/24`；新增更多 UE 时，如果地址超出白名单，可能出现“接入成功但 ROS 不通”。

如果修改地址池，应同时检查核心网、路由、DDS 白名单、SDF、Compose 固定地址以及绑定接口，而不能只改一个 YAML。

### 7.8 端口与 IP 的区别

IP 告诉网络去哪个接口，端口告诉操作系统把 TCP/UDP 数据交给哪个服务。例如发现服务监听 `192.168.70.159:11811`，核心网 SBI 配置常用 `8080`，gNB–UPF 用户面使用 GTP-U 的 UDP `2152`。

Compose 的 `ports` 是宿主机到容器的端口发布，不是容器相互通信的总开关。当前发现服务写了 `11811:11811`，默认发布的是 TCP；Fast DDS 配置中的发现服务使用 UDP，不能仅靠这一行就推断宿主机能通过 `localhost:11811` 使用它。

同一 Docker 网络中的容器一般可以直接访问对方实际监听的端口，无需都写 `ports`。`expose` 也不等于把端口发布到宿主机。

## 8. ROS 2、DDS 和发现服务器到底是什么关系？

### 8.1 从程序到底层网络

可以把常见 ROS 2 通信理解成以下层次：

```text
你的程序 / Nav2 / RViz
        ↓ ROS 2 发布、订阅、服务、动作接口
ROS 客户端库 rclcpp / rclpy
        ↓ RMW：对具体通信实现的适配层
Fast DDS（本项目使用 rmw_fastrtps_cpp）
        ↓ 常见为 UDP/IP，具体由传输配置决定
Linux 网络接口、路由、Docker 网络、5G 数据链路
```

ROS 2 节点是应用参与者；DDS 是底层通信中间件；Linux 决定 IP 包如何走。它们分工不同。

ROS 的话题名不是 IP 地址。例如 `/scan` 表示一种逻辑数据流；`sensor_msgs/msg/LaserScan` 表示消息结构。DDS 发现参与者、匹配发布者和订阅者后，才利用底层网络传输消息。

### 8.2 发现服务器不是通常意义上的“所有消息中转站”

发现解决的是：“谁在发布 `/scan`？谁在订阅？它们的地址、类型、QoS 是否匹配？”

可以把发现服务器看作帮助参与者交换联系信息的登记处。**在本项目这种发现服务器配置下，正常业务消息并不要求全部经过发现服务器转发。** 发布者和订阅者通常通过匹配后的数据通道通信；最终路径仍受地址、传输配置和路由影响。

```text
发现阶段：RViz ──发现信息── DDS Server ──发现信息── UE 中的 ROS 节点
数据阶段：RViz ←───────── 可达的业务数据通道 ─────────→ UE 中的 ROS 节点
```

因此，发现服务器可达只是必要条件之一，不证明传感器数据、服务回复和导航动作都可达。反过来，已有匹配关系的通信在发现服务故障后可能暂时继续，不能把它当成整个系统健康的证据。

Fast DDS 的发现服务器模式会过滤部分发现信息；普通客户端可能看不到完整 ROS 图。用于诊断的客户端需要相应配置。项目的 RCC XML 使用 `SUPER_CLIENT`，方便 ROS 命令行了解全局图；命令行后台 daemon 也要使用同样的环境，否则会产生“程序正常但 topic list 不全”的困惑。见 [Fast DDS 官方 ROS 2 发现服务器教程](https://fast-dds.docs.eprosima.com/en/latest/fastdds/ros2/discovery_server/ros2_discovery_server.html)。

### 8.3 几个同名但不同层次的东西

| 名称 | 管理什么 | 不是什么 |
|---|---|---|
| `ROS_DOMAIN_ID=10` | ROS/DDS 的逻辑通信域 | 不是 `10.0.0.0/24` 网段，也不是路由 |
| `ROS_DISCOVERY_SERVER=192.168.70.159:11811` | 告诉 Fast DDS 去哪里交换发现信息 | 不自动建立 5G 会话，不自动配置路由 |
| `IGN_PARTITION=domain1` | Gazebo Transport 的逻辑分组 | 不是 ROS Domain |
| `IGN_IP` | Gazebo Transport 所使用的本机地址设置 | 不是 UE 的 5G 地址 |
| OAI NRF | 5G 核心网功能的注册和发现 | 不负责发现 `/scan` 或 ROS 节点 |

同一个 ROS Domain 并不保证能通信：网络不可达、发现配置不一致、类型不一致、QoS 不兼容、绑定了错误接口，都可能阻止通信。

### 8.4 话题、服务、动作与 QoS

- 话题 topic：持续发布数据，例如 `/scan`、`/odom`、`/cmd_vel`。
- 服务 service：请求与回复，例如查询某个生命周期节点是否激活。
- 动作 action：较长时间的任务，具有目标、反馈、结果和取消机制，例如 Nav2 的 `navigate_to_pose`。
- 参数 parameter：节点配置，例如是否使用仿真时间。

导航目标不是“一条持续让电机转的消息”。RViz 发起导航动作，Nav2 自己持续规划和控制，最终产生 `/cmd_vel`。

QoS 规定可靠性、历史队列等通信约定。传感器经常使用 best effort；订阅端若要求与发布端不兼容的可靠性，就可能“话题存在但没有收到数据”。可靠模式也不代表网络中断时还能无限期实时控制：重传和等待会增加延迟。

## 9. Gazebo、Bridge、Nav2 和 RViz 如何让小车动起来？

### 9.1 Gazebo 的消息不天然就是 ROS 消息

Gazebo 是仿真器，负责世界、物理、碰撞、传感器和模型运动。它使用自己的 Gazebo Transport 和消息类型。

ROS–Gazebo Bridge 负责在两套消息系统之间转换，例如：

| 信息 | ROS 侧 | Gazebo 侧 | 常见方向 |
|---|---|---|---|
| 速度命令 | `geometry_msgs/msg/Twist` | `ignition.msgs.Twist` | ROS → Gazebo |
| 里程计 | `nav_msgs/msg/Odometry` | `ignition.msgs.Odometry` | Gazebo → ROS |
| 激光 | `sensor_msgs/msg/LaserScan` | `ignition.msgs.LaserScan` | Gazebo → ROS |
| 仿真时钟 | `rosgraph_msgs/msg/Clock` | `ignition.msgs.Clock` | Gazebo → ROS |
| 位姿变换 | `tf2_msgs/msg/TFMessage` | `ignition.msgs.Pose_V` | Gazebo → ROS |

**Bridge 转换消息；DDS Server 帮助发现参与者；UPF 转发 IP 数据。三个“桥梁”不是同一个东西。**

当前桥接 launch 还包括相机、IMU、关节状态和点云，并将 `/odom/tf` 映射到 ROS `/tf`。要检查完整映射，应看桥接 launch，而不是只看 Docker 网络。

### 9.2 一次导航目标的过程

```mermaid
sequenceDiagram
    participant R as RCC 中的 RViz
    participant N as UE 中的 Nav2
    participant B as UE 中的 ROS–Gazebo Bridge
    participant G as simulation 中的 Gazebo
    G->>B: Gazebo 传感器、里程计、时钟
    B->>N: ROS scan / odom / tf / clock
    R->>N: navigate_to_pose 动作目标
    N->>N: 定位、全局规划、局部控制
    N->>B: ROS cmd_vel
    B->>G: Gazebo Twist
    G->>G: 物理步进与模型运动
    N-->>R: 导航反馈、结果、可视化信息
```

UE 与 simulation 之间的 Gazebo Transport 使用单独的 `ros_gz_net`。这是仿真内部连接，不应误认为机器人所有传感器都先通过 5G 发到控制中心，再回来才能控制。

Nav2 在 UE 容器里运行，局部传感器到控制器的 ROS 通信可以发生在同一个容器中；远程 RViz 与 UE 的交互才是需要重点验证 5G 承载的业务。这样的组织方式模拟“机器人本地具备自主能力，远端发送任务并观察结果”。

### 9.3 TF 与初始定位为什么重要？

TF 是坐标系之间随时间变化的关系，常见链条是：

```text
map → odom → base_link → 激光 / 相机等传感器坐标系
```

`map` 是地图坐标；`odom` 是局部连续的里程计坐标；`base_link` 是机器人本体坐标。Nav2 必须知道激光数据、当前位置和目标点如何落在同一套坐标关系中。

常见地图导航需要 AMCL 定位，必要时在 RViz 使用 “2D Pose Estimate” 给出初始位置与朝向，再使用 “Nav2 Goal”。“地图已经显示”不等于“定位已经成功”。

当前桥接 launch 存在 `map → odom` 的静态变换，同时导航配置又包含 AMCL。若 AMCL 也发布同一变换，可能有两个发布者争夺同一关系；应检查实际 TF 发布者和定位行为，不能仅因为 `map → base_link` 可以查询，就断言 AMCL 已经正确定位。

### 9.4 GPU 会帮助哪一部分？

GPU 主要帮助 Gazebo 场景、相机等传感器渲染和 RViz 绘制。它不会自动修复路由、DDS、5G 会话或 AMCL。

`GPU_RUNTIME=runc` 不是“必定 CPU 渲染”。项目也可以通过 `/dev/dri`、Mesa 和 `DRI_PRIME` 使用 AMD/Intel 显卡；NVIDIA 则通常需要正确安装宿主机驱动和容器工具链，再使用对应运行时配置。

`DRI_PRIME=pci-0000_06_00_0` 是当前进程环境里的显卡选择，不是机器人算法参数。是否生效要看渲染器日志，不要只看窗口是否出现。

还应区分墙上时间与仿真时间。如果一秒真实时间只推进很少仿真时间，小车在现实观察中会显得非常慢；相机分辨率、频率、物理计算和 CPU 都可能影响实时因子。界面黑屏、物理暂停、导航未激活和数据不通属于不同故障，不能都归结为显卡。

## 10. 如何判断 ROS 数据究竟有没有经过 5G？

### 10.1 配置意图与实际数据路径要分开

本项目将 UE 的 DDS 用户传输限定在一组 `10.0.0.x` 地址及回环地址，并给 RCC、simulation、发现服务设置去 UE 网段的路由，目的是让对应机器人业务使用 5G 数据面。

但 UE 同时还连接 Docker 公共网络，拥有 `192.168.70.150`；发现服务器也在这个网络上。因此：

> “启动了 OAI”“节点可以互相发现”“话题有数据”，都不能单独证明每个业务包实际经过了 UE–gNB–UPF。

DDS 接口白名单限制传输使用的本地接口/地址；Linux 路由决定目的地址的出口。这两件事相关，但不能把白名单理解为“强制所有包穿过 UPF”的防火墙规则。

### 10.2 本项目值得特别留意的边界

当前 UE XML 白名单包含 `10.0.0.1` 到 `10.0.0.14`，以及 `127.0.0.1`。核心网地址池则是 `10.0.0.0/24`。必须以 UE 真正得到的地址为准，检查是否在白名单内。

回环地址用于同一网络空间的本地通信，不会经过 5G。UE 中 Nav2 与 Bridge 的本地数据也不应当被当作远程 5G 流量。

当 UE 发往公共网中的 `192.168.70.159` 时，该目的地址可能匹配直连 Docker 网段。最终 DDS 如何选择地址以及包从哪里发出，需要结合实际 XML、路由和抓包验证，不能只画一条理想路径便认为实验成立。

### 10.3 什么证据比较可靠？

从弱到强，可以依次检查：

1. UE 日志显示接入和 PDU 会话建立。
2. `oaitun_ue1` 存在，并得到预期 UE 地址。
3. RCC 到这个 UE 地址有经 UPF 的路由，双向网络能够通信。
4. ROS 端点使用预期地址，目标话题/动作有数据和反馈。
5. 在 UE 隧道接口、gNB/UPF 相关接口抓包，能关联同一段业务流；同时排除公共 Docker 网桥上的直连旁路。

只证明第 1、2 项还不够：旧会话、转发表异常、回复路径错误都可能造成“UE 看上去注册成功，但业务不通”。

抓包是进阶练习，需要宿主机或容器具备相应权限与工具。建议先针对一个低频小话题进行测试，再研究相机大流量；记录测试时间、源/目的 IP、接口和包量。不要把 RFsim 本身的传输流量误当成 ROS 业务流量。

## 11. 配置和源码应该从哪里读？

### 11.1 按问题定位，而不是从头读所有文件

以下路径以仓库根目录为起点。

| 想知道什么 | 优先查看哪里 |
|---|---|
| 总入口、默认环境变量、启动顺序 | `demo_containerized/launch.sh` |
| 哪几个镜像预先构建 | `demo_containerized/build_images.sh` |
| 仿真与 RCC 镜像安装了什么 | `demo_containerized/images/simulation/Dockerfile`、`images/rcc/Dockerfile` |
| UE 镜像如何构建 | `demo_containerized/images/simulation/images/ue_amr/Dockerfile` |
| 容器地址、挂载、命令、路由、GPU 环境 | `demo_containerized/oai/docker-compose-ue.yml` |
| 核心网各功能和数据库 | `core_network_setup/oai/docker-compose.yml` |
| 地址池、DNN、核心网接口 | `core_network_setup/oai/conf/config.yaml` |
| 谁动态创建 UE/gNB 容器 | `phine-plugins/src/phine_plugins/src/UE_plugin.cc`、`gNB_plugin.cc` |
| 世界模型怎样提供 UE/gNB 配置 | `demo_containerized/images/simulation/gazebo_launch/src/ign_turtlebot/worlds/world_only_oai.sdf` |
| Gazebo 与 ROS 的话题映射 | UE 机器人包中的 `ros_gz_bridge.launch.py` |
| 导航组件、地图和参数 | `nav_stack` 中的 launch、地图与 Nav2 参数 YAML |
| 发现、白名单、消息大小 | 各镜像目录中的 `dds.xml` |

文件名可用 `rg --files` 查找；尤其不要把源目录中的文件与镜像内复制出来的旧文件混为一谈。

### 11.2 一条启动命令其实设置了什么？

```bash
DRI_PRIME=pci-0000_06_00_0 GPU_RUNTIME=runc CORE_NETWORK=oai ./launch.sh
```

等号前的词是环境变量名；等号后的词是值；最后才是脚本。前面的赋值只影响这次命令及继承它环境的子进程，不永久修改系统设置。

环境变量也不是“写了就一定生效”：必须有脚本或程序读取它，或者由 Compose 将它传入容器。例如 Compose 中 `${GPU_RUNTIME}` 的替换发生在宿主机解析配置时，而容器内部 shell 的变量要按 Compose 规则转义为 `$$变量名`，避免提前展开。

还需要区分：

- Dockerfile `ARG`：构建阶段输入，不能默认认为会成为运行时环境。
- Dockerfile `ENV`：镜像内默认环境，启动时可以覆盖。
- Compose `environment`：容器启动环境。
- entrypoint 中 `export`：该 shell 及其后续子进程的环境。
- `.bashrc`：通常由交互式 Bash 读取，非交互入口不一定会读取。

因此，`docker exec` 新开的 shell 不能理所当然继承另一个进程在入口脚本中执行的 `export`。做 ROS 检查时应显式 `source` ROS 环境并设置必要变量。

### 11.3 挂载也有不同用途

X11 socket 让容器里的 GUI 程序向宿主机图形界面绘制；它不是 DDS 通信通道。

`/dev/dri` 等设备挂载让容器访问显卡；网络正常并不说明显卡能访问，显卡能访问也不说明网络正常。

Docker socket 让仿真插件操作宿主机 Docker，动态启动 UE 和 gNB。它具有很高权限，不应给不可信容器开放。当前多个容器使用 `privileged`，这是演示部署的便利，不是建议在生产环境照搬的安全边界。

## 12. 一套不容易走偏的排查顺序

### 12.1 从底层往上检查

| 层次 | 先确认什么 | 不能据此推断什么 |
|---|---|---|
| 容器 | 所需容器存在、主进程没退出、日志可读 | `Up` 不代表里面每个后台程序都活着 |
| 核心网 | 数据库、注册、接入、会话与 UPF 状态 | 仅 NRF/AMF/SMF/UPF 容器存在不代表完整就绪 |
| UE 网络 | 隧道地址、路由、双向可达 | 有 IP 不代表用户面一直有效 |
| DDS | 环境、Domain、发现地址、白名单、端点匹配 | 有节点名不代表业务数据可达 |
| ROS 数据 | 时钟、scan、odom、TF、QoS、频率 | 话题存在不代表消息持续更新 |
| Nav2 | 生命周期激活、定位、地图、动作反馈 | RViz 接受点击不代表机器人收到有效任务 |
| 仿真执行 | 未暂停、cmd_vel 被桥接、实时因子合理 | GUI 正常不代表物理步进正常 |

不少入口用“后台运行程序 + `tail -f /dev/null`”维持容器。后台 UE 或 ROS 程序退出后，容器仍可能显示 `Up`。某些健康检查也只检查进程名，覆盖不了完整业务。

当前核心网等待脚本只覆盖部分条件；RCC 的导航等待超时后会继续打开 RViz 便于诊断。因此“已经出现 RViz”不是导航成功的最终验收。

### 12.2 常见现象的分类

- **没有 UE/gNB 容器：** 检查 Gazebo 是否加载了对应插件，插件能否访问 Docker socket，动态构建/Compose 日志与路径是否正确。它们不是仅由顶层脚本直接启动。
- **有 UE 隧道 IP，但 RCC 不通：** 检查 UE 会话、UPF 转发、双方路由；尤其关注重启后 gNB 与 UE 的会话状态是否一致。
- **topic list 少或为空：** 先检查 ROS 环境、Domain、发现服务、诊断客户端和 daemon 配置，再检查实际网络。
- **有 scan 但不导航：** 检查 TF、初始定位、Nav2 生命周期和动作结果，不要只继续调整显卡。
- **有 cmd_vel 但不动：** 检查 Bridge、Gazebo Transport 分区/接口、模型订阅的话题、暂停状态。
- **移动极慢或 GUI 卡顿：** 看仿真时间推进速度、CPU/GPU 渲染器和传感器负载；再看网络延迟。

警告没有统一的“正常/不正常”答案。图形驱动、QoS、TF、未收到初始姿态等警告对应不同层次；看它是否持续、是否影响实际数据和任务，不要因为容器 `Up` 就忽略报错。

排查时每次只改变一个因素并记录前后结果。重启整个核心网会重建会话、打断实验，也会掩盖具体故障；应先定位受影响的组件，再决定是否重启。

## 13. 初学者可以动手做的只读练习

以下以默认容器名为例，**先启动项目，再在新终端观察**。实际名字不同就替换名字。大多数检查不修改配置；不要在不了解作用时执行清理网络、删除镜像或重启全部服务。

### 13.1 宿主机：列出容器和网络

```bash
docker ps -a --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}'
docker network inspect phine-net
docker network inspect ros_gz_net
docker inspect ue_turtlebot --format '{{json .NetworkSettings.Networks}}'
docker logs --tail 100 ue_turtlebot
```

任务：找到容器名、镜像名、两个 Docker 网络，以及 UE 的两个 Docker 地址。注意 `docker inspect` 不会自动把 UE 协议栈创建的隧道地址显示成 Docker 分配的地址。

### 13.2 UE：找隧道地址和路由

```bash
docker exec ue_turtlebot ip -br addr
docker exec ue_turtlebot ip route
docker exec rcc ip route
```

记下 `oaitun_ue1` 的真实地址，下面假设是 `10.0.0.2`，**不要未经确认就照抄这个地址**：

```bash
docker exec rcc ip route get 10.0.0.2
docker exec ue_turtlebot ip route get 192.168.70.151
```

任务：比较双方的目标地址、下一跳、出口接口与源地址。UE 发向 RCC 的路径不要凭想象补全，要读命令输出。

如果镜像内有 `ping`，可以少量测试；没有该工具并不意味着网络有问题，不必为了第一个练习修改镜像。ICMP 可达也不保证所有 UDP 端口和 DDS 数据可达。

### 13.3 RCC：查看 ROS 图和消息

在宿主机执行：

```bash
docker exec -it rcc bash
```

随后这些命令是在容器 shell 中执行：

```bash
source /opt/ros/humble/setup.bash
export RMW_IMPLEMENTATION=rmw_fastrtps_cpp
export ROS_DOMAIN_ID=10
export ROS_DISCOVERY_SERVER=192.168.70.159:11811
export FASTRTPS_DEFAULT_PROFILES_FILE=/app/dds.xml

ros2 topic list --no-daemon --spin-time 3
ros2 node list --no-daemon --spin-time 3
ros2 action list
ros2 topic info /scan --verbose
ros2 topic echo /clock --once
ros2 topic echo /odom --once
ros2 topic echo /scan --once --qos-reliability best_effort
```

如果启动时改了 Domain 或发现地址，这里必须同步修改。`--no-daemon` 让相应查询直接使用当前环境；不同命令支持的选项不完全相同，有疑问用 `ros2 <命令> --help`。

`echo --once` 在没有消息时仍可能等待，按 `Ctrl+C` 结束即可；激光消息很长，可以先看 `/clock`、`/odom`。空列表不能自动解释为“所有节点都没启动”，还要排除发现配置和等待时间问题。

进一步可用 `ros2 topic hz /odom` 观察接收频率；用 `ros2 run tf2_ros tf2_echo map base_link` 查看坐标变换。得到变换只是连通性证据，不是完整定位质量验收。

### 13.4 为什么不直接在宿主机运行 ros2？

宿主机需要先安装并加载兼容 ROS 环境，还要设置相同 Domain、RMW/发现配置，并拥有去 UE 地址的正确路由。容器内执行的 `ip route add` 不会自动给宿主机添加同样的路由。

因此初学者首先在 RCC 容器检查更简单：它已经位于项目网络，并有诊断用 DDS 配置。宿主机并非“绝对看不到容器话题”，而是没有自动获得上述条件。

也不要把 UE 的 DDS XML 原样复制到宿主机：UE 的 `10.0.0.x` 接口白名单与宿主机真实接口不一致。

### 13.5 把观察结果写成一张验收表

记录“实际值”，而不是只写“正常”：UE 地址、RCC 路由出口、发现地址、可见节点、`/clock` 是否递增、`/scan` 是否更新、TF 是否连续、Nav2 是否激活、动作是否有反馈、仿真实时因子。

当某一步失败时停在那一层排查。这样能避免同时改网络、显卡、地图和导航参数，最后无法知道究竟哪项产生效果。

## 14. 哪些基础值得系统学习？按这个顺序来

### 第一阶段：Linux 与 Docker，目标是能读懂启动方式

学习进程、环境变量、权限、文件路径、shell、镜像层、构建上下文、容器挂载、Compose、日志与网络空间。暂时不需要学习 Kubernetes。

验收：能解释 `image`、`service`、`container_name` 的区别；知道一次改动是否需要重新构建；能说明在宿主机和容器里运行同一命令为什么结果不同。

资源：[Docker 镜像概念](https://docs.docker.com/get-started/docker-concepts/the-basics/what-is-an-image/)、[Docker 用户自定义桥接网络](https://docs.docker.com/engine/network/drivers/bridge/)、[Docker Compose 文档](https://docs.docker.com/compose/)。

### 第二阶段：IP 网络，目标是能手工推导一条包的路径

学习 IPv4/CIDR、网络接口、同网段通信、默认网关、最长前缀匹配、双向路由、UDP/TCP、端口、NAT、隧道与 MTU。子网与路由是本项目最值得系统补的基础之一。

验收：看到源地址、目标地址和路由表，就能解释出口接口与下一跳；能说明为什么“给接口一个 IP”不等于“可以访问所有网络”。

资源：[Linux ip-route 手册](https://man7.org/linux/man-pages/man8/ip-route.8.html)、[ip-netns 手册](https://man7.org/linux/man-pages/man8/ip-netns.8.html)。先练 `ip addr`、`ip route`、`ip route get`，再学习抓包。

### 第三阶段：ROS 2 与机器人坐标，目标是独立定位导航前置条件

先用两个小节点练话题，再练服务和动作；随后学习 QoS、ROS 图、launch、参数、生命周期、仿真时钟、TF、URDF、里程计、地图与 AMCL。先不要一上来读 Nav2 的全部算法源码。

验收：能解释“发现成功但没有消息”；能读懂 `map → odom → base_link`；能区分导航任务与速度控制；能在不用 5G 的普通仿真中完成一次地图导航。

资源：[ROS 2 Humble 教程](https://docs.ros.org/en/humble/Tutorials.html)、[Nav2 入门](https://docs.nav2.org/getting_started/index.html)。教程的 ROS/Gazebo 版本要与你当前项目匹配，不要直接把新版本命令替换进旧项目。

### 第四阶段：DDS 与多网卡，目标是解释发现和业务路径

学习参与者、端点匹配、发现服务器、Super Client、接口白名单、QoS、组播与单播、daemon 环境。之后再研究消息分片和大图像流量。

验收：能画出发现路径和业务路径；知道仅调整 Domain 不能修复路由；能用端点信息与抓包检查有没有旁路。

资源：[Fast DDS 发现服务器教程](https://fast-dds.docs.eprosima.com/en/latest/fastdds/ros2/discovery_server/ros2_discovery_server.html)。官方最新文档中的功能不一定全部适用于项目里实际安装的版本，使用前核对版本。

### 第五阶段：5G，目标是理解端到端链路而非背所有标准

先学 UE、gNB、控制面/用户面、注册、鉴权、PDU 会话、DNN、UPF、N2/N3/N4、GTP-U。再学 OAI 日志与配置，最后才深入无线物理层、调度和标准细节。

验收：能解释“注册成功”和“业务通了”的区别；能指出哪个容器管鉴权、哪个管会话、哪个转发数据；能分辨 RFsim 外层网络与 UE 业务隧道。

资源：[OAI 核心网配置说明](https://github.com/openairinterface/oai-cn5g-fed/blob/develop/docs/CONFIGURATION.md)、[3GPP TS 23.501 架构标准（ETSI 公开版本）](https://www.etsi.org/deliver/etsi_ts/123500_123599/123501/16.16.00_60/ts_123501v161600p.pdf)。标准是查阅材料，不建议第一天从头背诵。

### 第六阶段：做一次可复现的通信实验

固定地图、传感器频率、机器人任务和镜像版本，先建立基线，再只改变一项网络条件，记录吞吐、延迟、丢包、导航成功率和仿真实时因子。

不要把仿真器变慢引起的数据变少误判为 5G 吞吐下降；不要仅因为场景中画出了基站，就认为机器人距离自动改变了无线信道。距离、信道和网络性能如何耦合，需要检查对应插件及 RFsim 配置的实际实现。

## 15. 常见疑问与最后的概念清单

### “为什么不全放进一个容器？”

可以做成单容器，但会失去清晰的功能边界、独立日志、独立生命周期和网络接口，也难以模拟真正的分布式系统。反过来，容器越多也不自动越好；当前划分同时受 OAI 的功能拆分与项目的机器人部署方式影响。

### “每个容器都要装 ROS 吗？”

不需要。运行 ROS 应用的容器需要对应环境；OAI 核心网和基站主要运行通信程序。即使某镜像里装了 ROS，也不能证明当前启动了 ROS 节点。

### “ROS 节点是不是必须一节点一容器？”

不是。一个进程可加载多个节点，一个容器可有多个进程，同一个 ROS 系统也能跨多个容器和机器。容器是部署单位，节点是机器人软件的逻辑单位。

### “多个网段是不是隔离了所有通信？”

不同网段之间可以通过路由器通信；同网段也可能被防火墙限制。网段决定地址匹配与路由边界，不是完整安全策略。此项目的双网络主要承担不同的连接用途。

### “DDS Server 与 MQTT Broker 类似吗？”

只能用来类比“集中帮助联系参与者”，不能照搬数据中转模型。MQTT 通常由 Broker 接收并转发业务消息；这里的 DDS Discovery Server 主要组织发现，正常业务数据通常另走端点之间的数据通道。

### “UE 有 Docker IP，为什么还要 5G IP？”

Docker IP 承载仿真协议栈之间的底层连接和管理连接；UE 通过 5G 会话得到的 IP 承载模拟的用户业务。隧道允许一个网络上的包成为另一个网络中的业务。两种地址服务于不同层次。

### “看到所有容器 Up，算启动成功吗？”

只是最初一步。完整验收应包含核心网会话、用户面双向通信、DDS 匹配、传感器与时钟更新、定位、Nav2 激活、动作反馈和实际运动。

### 一句话概念清单

| 概念 | 一句话记忆 |
|---|---|
| 镜像 | 打包的软件环境模板 |
| 容器 | 使用镜像运行的隔离环境与进程 |
| Compose | 描述容器如何连接和启动 |
| ROS 节点 | 承担某项机器人软件功能的逻辑参与者 |
| DDS | ROS 2 常用的底层通信中间件 |
| Discovery Server | 帮助端点发现和匹配，不等于业务中转站 |
| ROS–Gazebo Bridge | 转换两套消息格式与通信系统 |
| Docker bridge | 宿主机上的虚拟网络连接设施 |
| 路由 | 根据目的地址选择下一跳与出口 |
| 网关 | 前往其他网络时所经过的下一跳 |
| UPF | 5G 用户面数据转发功能 |
| RFsim | 软件模拟的无线链路承载机制 |
| PDU 会话 | UE 获得业务网络连接的一组会话关系 |
| Nav2 | 定位、规划与控制等导航功能的组织体系 |
| RViz | 观察 ROS 数据并发起交互的界面，不是物理仿真器 |
| Gazebo | 模拟世界、物理与传感器的仿真器 |

最后记住：**容器解决“程序如何组织和运行”，网络解决“包如何到达”，DDS 解决“通信参与者如何发现和交换数据”，机器人系统解决“数据如何变成运动”。** 把这四层分开，再沿一条具体数据流连接起来，项目就不会只是“一堆看不懂的容器”。
