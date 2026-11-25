# RoboSim5G Docker 操作指南：生命周期、启停与网络排查

本文合并原有 Docker 入门说明，面向以下启动方式，保留日常实验最常用的操作。示例按当前仓库的 **OAI 核心网、单 gNB、单 UE** 配置编写；容器名称和 IP 如经插件或你修改，请以实际运行结果为准。命令块是操作示例，阅读本文不会执行它们。

```bash
cd /home/bing6866/work/bing_work/robosim5g/demo_containerized
DRI_PRIME=pci-0000_06_00_0 GPU_RUNTIME=runc CORE_NETWORK=oai ./launch.sh
```

## 1. 先回答：几天前创建的容器，要删除吗？重启电脑会销毁吗？

**容器没有默认有效期，不会因为创建多天而过期。重启电脑通常只会终止容器进程，不会删除容器。** 重启后一般仍能用 `docker ps -a` 找到它；是否自动运行取决于 Docker 服务和容器的重启策略。`docker run --rm` 创建的自动删除容器、临时宿主机或人为清理是例外，本项目启动脚本没有使用 `--rm`。

`docker ps -a` 中这两列要分开看：

| 字段 | 含义 | 示例 |
|---|---|---|
| `CREATED` | 这个容器实例何时创建 | `5 days ago`：五天前创建，正常 |
| `STATUS` | 当前运行状态及本轮运行时间 | `Up 10 minutes`：本次启动已运行十分钟；`Exited`：已停止 |

再次执行 `launch.sh`，其 `compose up -d` 可能复用并启动已有容器；配置或镜像变化时也可能重建。因此不能假定每次启动都会创建全新容器，也不能假定一定保留原容器。

**本仓库当前 OAI Core、UE/仿真、gNB Compose 文件均未设置 `restart:`，默认策略为 `no`。** 若没有额外启动服务、脚本或手动设置，电脑重启后它们通常不会自动启动。用下面的命令查看实际容器，而不是只看 YAML：

```bash
docker ps -a --format 'table {{.Names}}\t{{.CreatedAt}}\t{{.Status}}'
docker inspect -f 'name={{.Name}} restart={{.HostConfig.RestartPolicy.Name}} auto_remove={{.HostConfig.AutoRemove}}' simulation
```

常见策略：`no` 不自动重启；`on-failure` 在进程异常退出时重试，但不因 Docker 服务重启而启动；`always` 会随 Docker 服务启动，即使之前手动停止；`unless-stopped` 会自动恢复之前运行的容器，手动停止的则保持停止。策略针对容器主进程，不能修复容器内部已经退出的 Gazebo、ROS 或软调制解调器。参见 [Docker 重启策略](https://docs.docker.com/engine/containers/start-containers-automatically/)。

对本项目，建议实验前显式启动、实验后显式停止：核心网需要等待就绪，图形界面依赖登录后的显示环境，gNB/UE 还受插件控制，单独开启自动重启不能保证整链路恢复。

## 2. 理解六个概念和几个关键命令

| 概念 | 你可以怎样理解 | 项目中的例子 |
|---|---|---|
| Docker Engine / daemon | 宿主机后台的容器管理服务 | `docker info` 检查能否访问 |
| image（镜像） | 用来创建容器的模板 | `simulation`、`ue_amr`、OAI 网元镜像 |
| container（容器） | 有独立进程环境和可写文件层的实例 | `simulation`、`oai-amf` |
| Compose 文件 / service | 描述一组服务；服务名不一定等于容器名 | `dds_discovery_server` 服务的容器名是 `discovery-server` |
| network（网络） | 将容器虚拟网卡连接起来的网络 | `phine-net`、`ros_gz_net` |
| mount（挂载） | 将宿主机文件或 Docker 卷提供给容器 | 宿主机的 `gNB_config.yaml` 挂载进 gNB |

| 操作 | 命令 | 是否删除容器 / 注意点 |
|---|---|---|
| 查看运行中的容器 | `docker ps` | 不修改任何东西 |
| 查看全部容器 | `docker ps -a` | 包括已停止的容器 |
| 按配置创建并启动 | `docker compose up -d` | 可能复用，也可能重建；`-d` 表示后台运行 |
| 暂时停止 | `docker stop -t 30 容器名` | 保留容器；先请求退出，超时后强制结束 |
| 启动原容器 | `docker start 容器名` | 不采用新环境变量或新镜像 |
| 重启原容器 | `docker restart -t 30 容器名` | 不更新 Compose 配置 |
| 停止一组服务 | `docker compose stop` | 保留容器，之后可 `compose start` |
| 删除一个已停止容器 | `docker rm 容器名` | 删除其可写层，镜像保留 |
| 拆除 Compose 部署 | `docker compose down` | 停止并删除相关容器和项目网络，默认保留镜像与卷 |

`stop` 是停止进程；`rm` / `down` 是删除实例。停止时内存中的仿真状态、5G 注册状态和会话不会作为运行快照保留，重新启动要重新初始化。上述 Compose 行为可查 [up](https://docs.docker.com/reference/cli/docker/compose/up/)、[stop](https://docs.docker.com/reference/cli/docker/compose/stop/)、[restart](https://docs.docker.com/reference/cli/docker/compose/restart/) 和 [down](https://docs.docker.com/reference/cli/docker/compose/down/)。

## 3. 你的启动命令具体管理了什么？

命令前面的 `DRI_PRIME=... GPU_RUNTIME=runc CORE_NETWORK=oai` 只给这次脚本及其子进程传变量：选择 Mesa GPU、Docker runtime 和核心网。它们不会永久设置当前终端。脚本中 `export` 的其它变量也不会回传到你原来的终端。

`launch.sh` 按顺序执行：

1. 启动 `core_network_setup/oai/docker-compose.yml` 中的核心网，等待就绪。
2. 创建或尝试复用 `ros_gz_net`。
3. 用 `demo_containerized/oai/docker-compose-ue.yml` 启动 DDS、simulation、RCC。
4. gNB、UE/机器人由 Gazebo 插件进一步创建/启动，脚本本身没有直接启动它们。

| 角色 | 常见容器名 | 作用 |
|---|---|---|
| OAI Core | `mysql`、`oai-nrf`、`oai-amf`、`oai-smf`、`oai-upf`、`oai-udr`、`oai-udm`、`oai-ausf`、`oai-pcf`、`oai-ext-dn` | 数据库、5G 控制面、用户面及测试数据网络 |
| DDS | `discovery-server` | ROS 2 节点发现 |
| Gazebo | `simulation` | 仿真、插件以及创建 gNB/UE 的控制逻辑 |
| RCC | `rcc` | RViz 与机器人控制 |
| gNB | `oai-gNB1` | OAI 基站、RF Simulator |
| UE / 机器人 | `ue_turtlebot` | UE 协议栈、ROS Bridge、导航节点 |

### Compose 目录与项目归属：本项目尤其要注意

原文中的“只启动核心网”仍然适用：

```bash
cd /home/bing6866/work/bing_work/robosim5g/core_network_setup/oai
docker info
docker compose config --services
docker compose config -q
docker compose up -d
docker compose ps -a
docker compose logs --tail=100 -f oai-amf
```

这里 `config` 只解析配置，`up` 才启动核心网，不启动 Gazebo、gNB、UE、RCC。`docker info` 若报 Docker socket 权限错误，应先解决当前用户的 Docker 使用权限。

在没有 `-p`、`COMPOSE_PROJECT_NAME` 或顶层 `name:` 覆盖的情况下，Compose 通常以配置所在目录名推导项目名。**核心网目录和 demo 配置目录都叫 `oai`，可能共用同一个项目名 `oai`。不同 YAML 不代表一定是不同 Compose 项目。** 插件还可能修改 gNB 服务名再恢复 YAML，使运行中的服务和文件定义不完全一致。

因此，排查先用全局 `docker ps -a`，按名称操作前核对归属：

```bash
docker compose ls -a
docker inspect -f '{{json .Config.Labels}}' simulation
docker inspect -f '{{json .Config.Labels}}' oai-gNB1
```

重点看 `com.docker.compose.project`、`com.docker.compose.service`、`com.docker.compose.project.config_files`。按实际项目标签列出容器，例如：

```bash
docker ps -a --filter label=com.docker.compose.project=oai
```

`docker` 按容器名操作与当前目录无关；`docker compose` 依赖配置文件、项目名和变量。临时手输 demo 的 Compose 命令可能缺少 `DEMO_PROJECT_PATH`、机器人 IP/启动参数等变量，导致警告或解析失败。**日常暂停优先用下面的容器名方式，重启整链路使用原启动脚本。** 不要直接给已有部署换 `-p`，否则容易遇到固定容器名冲突或产生另一套资源。

## 4. 什么时候停？怎样安全停止和恢复？

### 实验中与实验后

- 正在运行仿真、录制 rosbag、抓包或测量时保持运行；先结束采集并保存结果，再停止服务。
- 当天实验结束、不再使用 CPU/GPU/内存，或准备关机时，使用 `stop`。已停止容器仍占磁盘，但不再运行工作负载。
- 只修改挂载的 OAI 配置文件时，容器可能看见文件变化，进程通常仍需重启才能重新读取。
- 修改 Compose 环境变量、网络、挂载或镜像后，需要相应的 `up -d` 更新/重建；`start`、`restart` 不会采用这些变更。先保存容器内重要数据。
- 确认要重置实验、废弃容器或释放其磁盘时，再删除容器。创建时间久本身不是删除理由。

### 推荐：暂停整套单 UE 实验，保留容器

下面命令在宿主机 Bash 执行，**先核对 `docker ps -a` 中的名称和归属**。如果你有第二个 gNB/UE，将其实际名称加进数组。这只是一份停止顺序示例，不会自动识别多机器人部署。

```bash
# 先停仿真控制端，避免插件继续创建或启动容器；再停接入侧和核心网
containers=(
  simulation rcc ue_turtlebot oai-gNB1 discovery-server
  oai-ext-dn oai-upf oai-pcf oai-smf oai-amf
  oai-ausf oai-udm oai-udr oai-nrf mysql
)
for c in "${containers[@]}"; do
  if docker container inspect "$c" >/dev/null 2>&1; then
    docker stop -t 30 "$c"
  fi
done

docker ps -a
```

某个容器不存在时跳过；如果停止报错，应处理错误并检查最后的状态。这里不使用 `docker stop $(docker ps -q)`，避免把机器上的其它项目也停掉。

**关闭 Gazebo/RViz 窗口不一定停止容器**：当前多个服务的入口命令最后用 `tail -f /dev/null` 保持运行。即使应用已退出，容器仍可能显示 `Up`。

### 下次启动，包括电脑重启后

在宿主机图形会话中重新执行原命令：

```bash
cd /home/bing6866/work/bing_work/robosim5g/demo_containerized
DRI_PRIME=pci-0000_06_00_0 GPU_RUNTIME=runc CORE_NETWORK=oai ./launch.sh
```

等核心网、DDS、Gazebo、RCC 就绪后，再按场景流程启动/确认 gNB 和 UE。脚本不会直接恢复全部动态容器；同时查看 `docker ps -a` 和日志，避免重复操作。需要复用某个现有容器且其依赖已经就绪时，可以 `docker start oai-gNB1` 或 `docker start ue_turtlebot`，但仍需确认插件和场景状态一致。

只重启单个有问题的服务可以用 `docker restart -t 30 rcc`；重启 UPF、AMF、gNB 或 UE 会影响已有通信，可能要重新注册、建立会话。不要用同时启动全部容器替代核心网就绪检查。

## 5. 删除容器与保存数据：别把“停止”和“清空”混用

| 数据位置 | 停止/启动原容器 | 删除或重建容器 |
|---|---|---|
| 容器普通可写层，例如临时安装的软件、未挂载目录的文件 | 通常保留 | 丢失 |
| bind mount：宿主机项目文件、配置、结果目录 | 保留 | 宿主机文件保留；容器中的写入也可能已改变宿主机文件 |
| Docker named/anonymous volume | 通常保留 | 卷默认可保留，但新容器是否复用必须核实 |
| 进程内存、网络会话、tmpfs | 不保留运行状态 | 不保留 |

本项目 `mysql` 的 Compose **没有显式将 `/var/lib/mysql` 绑定到稳定的数据目录或命名卷**。MySQL 镜像可能创建匿名卷，不能简单断言数据库全在容器可写层；但 `down` 后重新 `up` 也不能保证自动复用原匿名卷。先检查，重要数据库应另做逻辑备份或明确持久化。存储机制参见 [Docker 存储](https://docs.docker.com/engine/storage/) 与 [Volumes](https://docs.docker.com/engine/storage/volumes/)。

```bash
docker inspect -f '{{json .Mounts}}' mysql
docker inspect -f '{{json .Mounts}}' ue_turtlebot

# 在删除前，将真实存在的结果目录复制到宿主机；按你的路径替换
# docker cp ue_turtlebot:/实际结果目录 ./实验结果备份
```

删除单个容器的例子：先保存结果，再 `docker stop -t 30 ue_turtlebot`，然后 `docker rm ue_turtlebot`。下次需由插件或正确配置重新创建。不要默认使用 `rm -f` 跳过正常停止。

项目有 `demo_containerized/kill.sh`，但它是**拆除脚本，不是暂停脚本**：它执行 `compose down`、按 gNB 镜像筛选并删除容器、尝试删除网络、撤销 X11 授权。其镜像筛选可能覆盖同机其它使用相同镜像的实验；部分错误还会被忽略，成功提示不保证完全清理。因此不把它作为日常停止首选。

若确实需要整套拆除，先核对 Compose 标签、所有动态 gNB/UE 和数据备份，再按确认过的名称逐个停止、删除，或在确认项目作用域、恢复必要环境变量后使用相应 `compose down`。`down` 默认不删除镜像，不删除 external 网络；core 配置拥有的 `phine-net` 若仍有 demo 端点连接则无法删除，`ros_gz_net` 是另行创建的网络。只有确认无容器使用且不再需要时，才执行 `docker network rm 网络名`。不要为了清理本项目使用全机范围的 `docker system prune`、`docker container prune` 或 `down -v`。

磁盘空间可先只读检查：

```bash
docker system df
docker ps -a --size
docker image ls
docker volume ls
```

## 6. 查看状态、日志、资源，进入容器

以下命令均在宿主机执行，容器名按实际情况替换：

```bash
docker ps -a
docker stats simulation rcc ue_turtlebot oai-gNB1 oai-upf
docker top ue_turtlebot
docker logs --timestamps --since 10m --tail 100 oai-amf
docker logs --timestamps --tail 100 -f ue_turtlebot
```

`stats` 查看 CPU/内存及网络累计量，不能告诉你具体哪条通道在通信。`logs` 只显示容器标准输出/错误，应用写到独立文件的日志需另查。`Ctrl+C` 退出日志跟随或资源监视，不会停止容器。

```bash
# 新开一个容器内终端，-i 保持输入，-t 分配终端
docker exec -it ue_turtlebot bash
# 镜像没有 bash 时使用 sh
# docker exec -it oai-amf sh

# 现在处于容器内部
ip -br addr
ip route
ss -tunap
exit
```

`exec` 在正在运行的容器里启动新进程；`exit` 只退出这个新 shell，业务容器继续运行。停止状态无法 `exec`，可先看 `docker logs`，不要为了查看日志就启动故障容器。参见 [docker exec](https://docs.docker.com/reference/cli/docker/container/exec/)。

也可不进入终端，直接查询：

```bash
docker exec ue_turtlebot ip -br addr
docker exec ue_turtlebot ip route
docker exec rcc ss -tunap
```

`Up` 不等于业务正常，`healthy` 也要看检测内容：本项目 gNB/UE 的 healthcheck 主要用 `pgrep` 判断软调制解调器进程存在，不能证明注册、PDU Session 或 ROS 数据成功。

```bash
docker inspect -f '{{json .State}}' ue_turtlebot
docker top oai-gNB1
docker logs --tail 100 oai-gNB1
docker logs --tail 100 oai-upf
```

2026-11-09：本机 OAI/AGV 的 Compose 服务已配置 `json-file` 日志轮转（`50m × 3`，旧日志自动淘汰），UPF 单独降为 `warning`，保留警告和错误。UPF 和 discovery-server 已确认生效，其余旧容器需在允许中断时各自重建后生效。上述 `docker logs` 查询及 AMF 注册日志检查仍适用，能查看保留窗口内的近期日志；需要实验归档时及时导出。生效步骤、会话影响和临时恢复详细日志的方法见[日常使用速查的日志说明](RoboSim5G_日常使用速查.md#日志保留与磁盘空间2026-11-09)。

## 7. 先认清三种网络，再检查虚拟网卡

| 网络/接口 | 当前配置/典型地址 | 作用 |
|---|---|---|
| Docker `phine-net` | `192.168.70.128/26`；AMF `.132`、SMF `.133`、UPF `.134`、RCC `.151`、simulation `.152`、DDS `.159`、gNB `.160` | 核心网、接入侧和控制端的底层连接 |
| Docker `ros_gz_net` | `192.168.73.128/26`；机器人 `.150`、simulation `.151` | Gazebo / 机器人桥接网络 |
| UE 的 `oaitun_ue1` | 成功建会话后通常获得 `10.0.0.x`，以实际输出为准 | 5G 用户面 TUN 接口，不是 Docker bridge |

Compose 中 `public_net` 是逻辑键，对应实际 Docker 网络 `phine-net`。`IP_ROBOT_1` 决定 UE 在 `phine-net` 的地址，它与 `oaitun_ue1` 的 5G 地址不是一回事。只看到 Docker IP，不能证明 UE 已接入 5G。

```text
UE 的 oaitun_ue1（内层 10.0.0.x 应用包）
  → UE 软调制解调器 → RF Simulator → gNB
  → N3 / GTP-U → UPF → RCC / DDS / 数据网络

UE 的另一条连接：ros_gz_net ↔ simulation（Gazebo 桥接）
```

这些底层端点大多在同一 Docker bridge 上，所以能 ping 通 Docker IP 并不能证明流量经过 5G。DDS Server 负责发现，应用数据通常由参与节点直接交换，不会全部通过 Server 转发。

### 宿主机看 Docker 网络与网桥

```bash
docker network ls
docker network inspect phine-net
docker network inspect ros_gz_net
docker inspect -f '{{json .NetworkSettings.Networks}}' ue_turtlebot
ip -br addr
ip -br link
bridge link
```

宿主机能看到 `phine-net`、`ros_gz_net` 网桥和 veth；容器内看到自己网络命名空间中的接口。不要假定 UE 的 `eth0` 一定属于哪个网络，用 IP 和路由判断。simulation 的入口脚本还会尝试交换接口名，使 `eth0` 对应 `phine-net`。

### 容器内看 IP、路由、计数器和套接字

```bash
docker exec ue_turtlebot ip -br addr
docker exec ue_turtlebot ip -s link
docker exec ue_turtlebot ip route show table all
docker exec ue_turtlebot ip rule
docker exec ue_turtlebot ip addr show oaitun_ue1
docker exec rcc ip route

# 判断“去 DDS 实际走哪个接口、用哪个源地址”，不会发送测试流量
docker exec ue_turtlebot ip route get 192.168.70.159

docker exec ue_turtlebot ss -tunap
docker exec discovery-server ss -lunp
docker exec oai-amf ss -S -anp
```

`ip -s link` 的 RX/TX 是累计计数，前后比较能看到是否有流量增长；`ss -tunap` 查 TCP/UDP，`ss -S` 查 SCTP。最后一条依赖镜像中 `ss` 的支持情况。

RCC、DDS、simulation 当前会添加 `10.0.0.0/24 via 192.168.70.134` 的路由。先从 UE 查询 TUN 的真实地址，再在 RCC 中运行 `ip route get 实际UE地址`，确认回程下一跳。命令输出中的 `dev`、`via`、`src` 分别是接口、下一跳和源地址。

### 容器缺少 ip、ss、tcpdump 时

不必为了检查就临时改动业务镜像。Linux 宿主机若已安装 `nsenter`、`ip`、`ss`、`tcpdump`，可只进入目标容器的网络命名空间，使用宿主机工具：

```bash
# 先确认容器正在运行；以下变量要在同一个宿主机终端使用
container_pid=$(docker inspect -f '{{.State.Pid}}' ue_turtlebot)
# PID 必须大于 0；若为 0，先处理容器未运行的问题，别继续
sudo nsenter -t "$container_pid" -n ip -br addr
sudo nsenter -t "$container_pid" -n ip route
sudo nsenter -t "$container_pid" -n ss -tunap
```

这适用于本机 Linux Docker Engine，需要相应权限；容器重启后 PID 会变化，必须重新查询。只进入 `-n` 不会进入它的 PID 命名空间，`ss -p` 的进程显示可能受权限和命名空间影响。若 Docker 指向远程主机或 VM，必须在 Docker daemon 所在的 Linux 主机执行，不能使用客户端电脑的 PID。

## 8. 监测通信通道：连通性、抓包、ROS 逐层看

### 8.1 从底层到 5G 用户面

```bash
# 只检验 UE 与 gNB 的 Docker 底层 IP 可达
docker exec ue_turtlebot ping -c 3 192.168.70.160

# 强制从 5G TUN 发往 RCC，验证用户面的一条路径
docker exec ue_turtlebot ping -I oaitun_ue1 -c 3 192.168.70.151
```

第二条需要 UE 已建会话、路由和回程转发正确。如果第一条成功而第二条失败，继续查 UE 会话、gNB/UPF 日志、路由和转发，而不是仅看 Docker 网络。ping 失败也可能是 ICMP 被限制；ping 成功不等于 DDS 发现或 ROS 数据流量正常。

### 8.2 按通道选择抓包位置

| 通道 | 位置/过滤条件 | 能证明什么 |
|---|---|---|
| UE ↔ gNB 的 RF Simulator | gNB/UE 底层接口；先用 `ss -tnp` 确定实际连接/端口 | 仿真无线链路的底层传输；不是直接用 tcpdump 解码空口波形 |
| N2：gNB ↔ AMF | `phine-net`；`sctp port 38412` | NGAP 控制面交互，结合日志判断 NG Setup/注册 |
| N3：gNB ↔ UPF | `phine-net`；`udp port 2152` | GTP-U 封装的用户面流量 |
| N4：SMF ↔ UPF | `phine-net`；`udp port 8805` | PFCP 会话控制交互 |
| UE 内层应用流量 | UE 网络命名空间的 `oaitun_ue1` | 内层 IP、ICMP、UDP/DDS 等应用包 |
| DDS 发现 | DDS 容器或 `phine-net`；`udp port 11811` | 发现流量；不能代表所有 ROS 业务流量 |
| Gazebo 桥接 | `ros_gz_net` | 另一条桥接路径的流量，不应据此判定 5G 通路成功 |

11811 的协议要区分：项目 DDS XML 使用 UDPv4，Compose 的 `"11811:11811"` 默认发布的是 **TCP**。容器间通过 `192.168.70.159:11811` 的 UDP 通信不依赖该宿主机端口发布；如果需要从宿主机之外经映射访问 UDP，应另行配置 UDP 发布并核对路由。

宿主机实时抓包，`Ctrl+C` 结束，只停止抓包：

```bash
sudo tcpdump -ni phine-net -nn 'sctp port 38412'
sudo tcpdump -ni phine-net -nn 'udp port 2152'
sudo tcpdump -ni phine-net -nn 'udp port 8805'
sudo tcpdump -ni phine-net -nn 'udp port 11811'
```

每条在单独终端执行；抓包依赖工具权限和实际网桥名称。若网桥抓不到预期包，进入目标端点的网络命名空间用 `-i any`，再确认具体接口。`any` 可能重复显示同一包，不适合直接据此统计吞吐量。

直接观察 UE 解封装后的流量（沿用上一节的 PID 查询方式）：

```bash
container_pid=$(docker inspect -f '{{.State.Pid}}' ue_turtlebot)
sudo nsenter -t "$container_pid" -n tcpdump -ni oaitun_ue1 -nn 'icmp or udp'
```

保存限量 pcap 到宿主机当前目录，之后用 Wireshark 打开：

```bash
mkdir -p captures
sudo tcpdump -ni phine-net -nn -s 0 -c 500 \
  -w captures/n3-gtpu.pcap 'udp port 2152'
```

`-c 500` 收满 500 包后结束，没流量时会一直等待，可按 `Ctrl+C` 提前结束。建议同时触发一次 ping、导航或订阅话题，观察 **UE TUN 的内层包与 N3 的 GTP-U 包是否对应**。这比只看容器累计收发量更能验证流量经过 5G。

### 8.3 ROS 2 层检查

进入 RCC 后准备与应用一致的环境，再查看实际节点、话题和消息：

```bash
docker exec -it rcc bash
source /opt/ros/humble/setup.bash
source /app/rviz_rcc/install/setup.bash
export ROS_DISCOVERY_SERVER=192.168.70.159:11811
export FASTRTPS_DEFAULT_PROFILES_FILE=/app/dds.xml
printenv ROS_DOMAIN_ID ROS_DISCOVERY_SERVER FASTRTPS_DEFAULT_PROFILES_FILE
ros2 node list
ros2 topic list -t
# 用实际话题名替换下面的示例
ros2 topic info /scan -v
ros2 topic hz /scan
# Ctrl+C 结束频率观测；exit 退出 shell
```

新 `exec` shell 不会继承原入口 shell 临时 `export` 的全部内容，所以需要重新 `source` / 设置 DDS 环境。`ROS_DOMAIN_ID` 应与其它节点一致，脚本默认是 `10`，实际以容器环境为准。不同 ROS CLI 发现配置、缓存或 QoS 也可能影响观测；话题列表为空不能单凭这一点判定没有网络包。

UE 镜像里的 `/app/dds.xml` 配置了 5G 地址白名单；实际运行应检查它是否包含 UE 当前 TUN 地址。Docker IP、DDS 白名单、路由三者不匹配时，即使 UE 已注册，ROS 也可能不通。只有发现流量，没有实际话题数据时，还要检查节点是否发布、QoS、双方路由及应用 UDP 流量。

## 9. 日常实验最小流程

1. 启动前：`docker info`、`docker ps -a`，确认没有同名旧实验正在使用；记录要复用的容器。
2. 用原 `launch.sh` 命令启动，确认核心网就绪，再按场景启动/确认 gNB、UE。
3. 查 gNB/AMF/UE 日志，确认 NG Setup、注册、PDU Session；查 `oaitun_ue1` 实际 IP。
4. 查两端路由，做 TUN ping；需要验证通信路径时，同时抓 TUN 内层与 N3 GTP-U。
5. 检查 ROS 话题与频率，再进行导航、测量或录制。
6. 结束采集，将结果、日志和 pcap 保存到宿主机；按第 4 节顺序 `stop`。只有明确需要重置时才删除容器。

进一步阅读：[研究与入门指南](ROBO_SIM_5G_研究与入门指南.md)、[容器化示例中文译读](demo_containerized_启动与配置中文译读.md)、[launch.sh 整链路启动说明](../demo_containerized/launch_整链路仿真启动说明.md)。
