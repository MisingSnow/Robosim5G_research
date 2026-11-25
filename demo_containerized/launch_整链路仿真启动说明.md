# `launch.sh` 整链路仿真启动说明

本机日常命令统一看[日常使用速查](../docs/RoboSim5G_日常使用速查.md)。2026-11-09 起，`launch.sh` 和 `mapping.sh` 默认使用 `GPU_RUNTIME=runc`，并通过 `check_runtime.sh` 预检查 Docker 是否注册对应运行时；`mapping.sh` 在停止已有应用前完成这项检查。只有 Docker 已配置 NVIDIA 运行时时才显式设为 `nvidia`。

新增建图入口：`GPU_RUNTIME=runc ./mapping.sh start`，从 RCC 用 `./mapping.sh teleop` 驱动，`./mapping.sh save warehouse_01` 保存地图，`GPU_RUNTIME=runc ./mapping.sh navigation warehouse_01` 切回导航。默认启动仍是导航。模式切换和持久地图目录见 [激光建图应用说明](../docs/RoboSim5G_激光建图应用_使用与通信链路.md)。

## 1. 结论：它能启动整个链路吗？

`demo_containerized/launch.sh` 是 RoboSim5G 容器化演示的**总启动入口**。它负责按顺序准备并启动下列基础环节：

1. 5G 核心网（OAI、free5GC 或 Open5GS），或连接外部核心网。
2. ROS 2 与 Gazebo 之间使用的 Docker 网络。
3. Fast DDS Discovery Server。
4. Gazebo / Ignition 仿真容器。
5. RCC（Robot Control Center）及 RViz 控制界面。

因此，它可以启动“整链路仿真的基础环境”，但需要注意：脚本中**没有直接执行** `docker compose up robot_1`。UE / 机器人容器很可能由 Gazebo 中的 `UE_plugin` 通过按钮或仿真事件启动。gNB 是否已经由核心网 Compose 启动，或由 `gNB_plugin` 另行启动，也取决于对应的 Compose 和插件实现。

要称为真正的端到端链路，启动后还应确认：

- gNB 已经连接 AMF。
- UE 容器已启动，并成功注册到5G核心网。
- UE 已经建立 PDU Session，获得5G用户面IP。
- ROS 2 机器人、DDS、Gazebo Bridge 和 RCC 已经相互发现。
- RViz 可以收到机器人位置、激光雷达、地图等数据，并可以下发控制指令。

## 2. 脚本是怎样“生效”的

脚本本身不包含5G协议栈或机器人仿真逻辑。它的作用是设置环境变量，然后调用 Docker Compose、等待脚本和图形环境命令，把各个已有的镜像和配置组织起来。

其作用链可以概括为：

```text
launch.sh
   |
   +-- 选择核心网，设置路由、网关和载频
   |
   +-- docker compose up -d
   |      `-- 启动本地5G核心网
   |
   +-- 创建 ros_gz_net
   |
   +-- 启动 DDS Discovery Server
   |
   +-- 启动 simulation
   |      +-- Gazebo / Ignition
   |      +-- gNB_plugin
   |      `-- UE_plugin
   |
   +-- 启动 RCC / RViz
   |
   `-- 在插件或用户操作后启动 gNB、UE 和机器人节点
```

Docker Compose 会读取当前 Shell 中已 `export` 的变量，把 `${VARIABLE}` 替换成实际值，再依据 YAML 创建容器、连接网络、挂载文件并执行容器入口命令。

## 3. 逐段解读

### 3.1 出错立即停止

```bash
set -e
```

大多数命令只要返回非零状态，脚本就会停止，避免在关键服务启动失败后继续运行。

但是创建 `ros_gz_net` 的命令最后有 `|| true`，所以这一步失败不会触发 `set -e`。这主要是为了允许网络已经存在，但也会隐藏网络子网冲突等其他错误。

### 3.2 选择核心网

```bash
CORE_NETWORK=${CORE_NETWORK:-oai}
```

如果用户没有指定 `CORE_NETWORK`，默认使用 OAI。支持：

- `oai`
- `free5gc`
- `open5gs`
- `external`

启动示例：

```bash
./launch.sh
CORE_NETWORK=free5gc ./launch.sh
CORE_NETWORK=open5gs ./launch.sh
CORE_NETWORK=external ./launch.sh
```

正则表达式校验会拒绝其他值，避免组合出错误的核心网目录。

### 3.3 计算项目路径

```bash
REPO_ROOT=$(cd "$(dirname "$0")/.." && pwd)
DEMO_DIR=$(cd "$(dirname "$0")" && pwd)
CN_DIR="$REPO_ROOT/core_network_setup/$CORE_NETWORK"
```

这里以脚本所在位置为基准，而不是以用户执行命令时所处的目录为基准。因此从其他目录调用 `launch.sh` 也能找到项目路径。

### 3.4 设置核心网专用参数

| 核心网 | UE 网段 | 路由网关 | UE 载频 |
|---|---|---|---|
| OAI | `10.0.0.0/24` | `192.168.70.134` | `3619200000` Hz |
| free5GC | `10.0.0.0/24` | `192.168.70.135` | `3319680000` Hz |
| Open5GS | `10.0.0.0/24` | `192.168.70.134` | `3319680000` Hz |

这些值通过环境变量传给 UE、DDS、RCC 和仿真容器：

- `UE_ROUTE_SUBNET`：5G UE 分配地址所在的目标网段。
- `UE_ROUTE_GW`：访问该网段时使用的下一跳网关。
- `UE_CARRIER_FREQ`：OAI RF Simulator 使用的载波频率，UE与gNB必须匹配。

如果选择 `external`，脚本不启动本地核心网，而是读取：

```text
demo_containerized/external.env
```

也可以通过 `EXTERNAL_ENV_FILE` 指定其他文件。`source` 会把该文件作为 Shell 代码执行，因此只能使用可信的配置文件。脚本至少检查上面三个变量是否存在，但外部网络中的AMF、UPF、gNB可达性和用户注册仍需用户自行保证。

### 3.5 设置公共环境变量

| 变量 | 作用 |
|---|---|
| `CORE_NETWORK` | 告诉Compose和Gazebo插件当前使用哪一种核心网 |
| `DEMO_PROJECT_PATH` | 用于Compose绑定挂载项目中的配置文件 |
| `ROS_DOMAIN_ID` | ROS 2通信域，默认是 `10` |
| `IGN_PARTITION` | Ignition Transport通信分区，默认是 `domain1` |
| `IGN_GAZEBO_SYSTEM_PLUGIN_PATH` | Gazebo系统插件的搜索路径 |
| `ROS_DISCOVERY_SERVER` | DDS发现服务器地址 `192.168.70.159:11811` |
| `GNB_NAME_FOR_BUTTON` | Gazebo界面按钮对应的gNB模型名 |
| `UE_NAME_FOR_BUTTON` | Gazebo界面按钮对应的UE/机器人名 |
| `GPU_RUNTIME` | Docker图形运行时，默认 `nvidia` |
| `NAME_ROBOT_1` | 第一个机器人容器的名称 |

这些变量连接了启动脚本、Compose文件、容器入口命令和Gazebo插件。例如 `NAME_ROBOT_1=ue_turtlebot` 最终可用于设置 `robot_1` 的容器名称。

需要特别检查 `IGN_GAZEBO_SYSTEM_PLUGIN_PATH=~/workspace/install/lib`：波浪号通常由运行 `launch.sh` 的宿主Shell展开为宿主机绝对路径。如果Compose把该值直接写进容器命令，而容器内没有相同路径，Gazebo将找不到 `UE_plugin` 或 `gNB_plugin`。最终有效路径必须是**仿真容器内部**实际存在插件动态库的目录。

### 3.6 启动本地核心网

```bash
cd "$CN_DIR"
docker compose up -d
```

Compose读取：

```text
core_network_setup/<CORE_NETWORK>/docker-compose.yml
```

并以后台模式启动对应核心网。

- OAI：执行 `wait_for_core_network.sh`，等待服务真正就绪。
- free5GC：固定等待10秒。
- Open5GS：固定等待10秒，然后执行 `add_ue_subscriber.sh` 写入UE用户。
- external：完全跳过本地核心网启动。

固定等待10秒只能表示“给服务一些启动时间”，不能严格证明服务已就绪。机器较慢时，free5GC或Open5GS可能仍在初始化。

### 3.7 创建 ROS–Gazebo 专用网络

```bash
docker network create \
    --driver bridge \
    --subnet=192.168.73.128/26 \
    --opt com.docker.network.bridge.name="ros_gz_net" \
    ros_gz_net
```

这个网络用于机器人容器和仿真容器之间的ROS/Gazebo数据交换。根据Compose配置，常见地址是：

```text
robot_1     192.168.73.150
simulation  192.168.73.151
```

它被声明为 external Docker network，所以必须在启动相关容器之前存在。

### 3.8 启动 DDS Discovery Server

```bash
docker compose -f oai/docker-compose-ue.yml up dds_discovery_server -d
```

DDS服务器通常监听：

```text
192.168.70.159:11811
```

它为分布在不同容器、不同Docker网络以及5G UE网段中的ROS 2节点提供集中发现服务，避免仅依靠组播发现。

虽然Compose文件位于 `oai/` 目录下，但这里它被当作UE、仿真、DDS和RCC共用的Compose文件；脚本选择free5GC或Open5GS时仍然使用它，并不代表此时启动的核心网仍是OAI。

### 3.9 启动 Gazebo 仿真

```bash
xhost +local:docker
docker compose -f oai/docker-compose-ue.yml up simulation -d
```

`xhost`允许本地Docker容器连接宿主机X Server，从而显示Gazebo窗口。随后启动 `simulation` 服务。

仿真容器通常负责：

- 启动Gazebo / Ignition世界。
- 加载 `gNB_plugin` 和 `UE_plugin` 动态库。
- 显示gNB、机器人、地面、灯光等仿真对象。
- 通过挂载的 `/var/run/docker.sock` 控制宿主机Docker。
- 根据界面按钮或插件逻辑启动gNB、UE/机器人容器。

`xhost +local:docker` 会扩大本机X Server的访问范围，适合受控实验环境；在多用户或不可信环境中应使用更严格的授权方式，并在结束后撤销权限。

### 3.10 启动 RCC

```bash
docker compose -f oai/docker-compose-ue.yml up rcc -d
```

RCC容器会添加通往UE网段的静态路由，等待机器人导航栈，然后启动RViz。它是操作员观察地图、机器人状态、传感器数据并下发导航目标的界面。

## 4. 启动后的完整通信关系

控制面和用户面大致如下：

```text
                        +------------------+
                        |   5G Core / AMF   |
                        |   SMF / UPF 等    |
                        +---------+--------+
                                  |
                                  | N2 / N3
                                  |
                             +----+----+
                             |   gNB   |
                             +----+----+
                                  |
                           RF Simulator
                                  |
                             +----+----+
                             | OAI UE  |
                             | robot_1 |
                             +----+----+
                                  |
               +------------------+------------------+
               | ROS 2 / DDS                         | Gazebo Bridge
               |                                     |
      +--------+---------+                   +-------+--------+
      | DDS Discovery    |                   | simulation     |
      | 192.168.70.159   |                   | Gazebo世界     |
      +--------+---------+                   +----------------+
               |
          +----+----+
          | RCC/RViz|
          +---------+
```

其中：

- 5G部分承载UE与控制中心之间的网络通信。
- DDS负责ROS 2节点发现。
- ROS–Gazebo Bridge负责ROS消息与Gazebo Transport消息之间的转换。
- Gazebo负责机器人、传感器和物理世界。
- RCC/RViz负责可视化和操作。

## 5. 启动前提

执行脚本前至少需要满足：

1. Docker Engine与Docker Compose插件可用。
2. 当前用户有权访问Docker daemon。
3. OAI、free5GC、Open5GS及演示使用的Docker镜像已经构建或可拉取。
4. 宿主机没有与 `192.168.70.0`、`192.168.73.128/26` 和 `10.0.0.0/24` 冲突的网络。
5. 使用图形界面时，`DISPLAY` 和X Server正常。
6. `GPU_RUNTIME=nvidia` 时已经安装NVIDIA驱动及NVIDIA Container Toolkit；否则可以尝试：

   ```bash
   GPU_RUNTIME=runc ./launch.sh
   ```

7. Gazebo自定义插件已经编译，并且在仿真容器内可通过 `IGN_GAZEBO_SYSTEM_PLUGIN_PATH` 找到。
8. 外部核心网模式下，路由、gNB、用户数据、PLMN、DNN、切片和鉴权参数相互匹配。

## 6. 如何判断是否真的启动成功

脚本最后打印：

```text
=== RoboSim5G containerized demo launched with ... ===
```

只说明这些启动命令没有返回明显错误，不等于5G和ROS全链路已经打通。建议继续检查：

### 6.1 容器状态

```bash
docker compose -f oai/docker-compose-ue.yml ps
docker ps
```

应该能看到DDS、simulation和RCC；触发UE启动后还应看到 `ue_turtlebot` 或对应的机器人容器。

### 6.2 核心网和gNB

检查日志中是否出现：

- gNB完成NG Setup并连接AMF。
- UE完成同步、鉴权和注册。
- UE成功建立PDU Session。

### 6.3 UE进程

`robot_1` 的健康检查会查找：

```text
nr-uesoftmodem
```

容器状态应为 healthy，而不仅仅是 running。

### 6.4 ROS 2链路

确认DDS Discovery Server正在监听11811端口，并在相应容器中检查ROS 2节点和话题。RViz能持续显示机器人数据，才说明机器人、DDS、5G路由和RCC之间的应用链路基本正常。

### 6.5 网络路由

RCC、DDS和simulation容器都需要通过 `UE_ROUTE_GW` 访问 `UE_ROUTE_SUBNET`。如果UE注册成功但ROS数据不通，应优先检查：

- 静态路由是否添加成功。
- UPF是否允许目标流量转发。
- 宿主机防火墙和Docker转发规则。
- UE实际获得的地址是否属于配置的 `UE_ROUTE_SUBNET`。

## 7. 脚本当前值得注意的限制

1. **未显式启动 `robot_1`**：必须确认Gazebo插件或其他操作会启动UE容器。
2. **非OAI核心网只固定等待10秒**：在较慢主机上可能产生启动时序问题。
3. **网络创建错误被忽略**：`|| true` 不只忽略“已存在”，也会忽略其他创建错误。
4. **没有统一清理逻辑**：脚本只负责启动，没有负责停止核心网、仿真容器和网络。
5. **图形授权范围较宽**：`xhost +local:docker` 应只在可信环境中使用。
6. **simulation拥有较高权限**：它既使用 `privileged: true`，又挂载Docker socket，等价于拥有很强的宿主机控制能力。
7. **插件路径可能混淆宿主机与容器路径**：应实际进入simulation容器确认动态库存在。
8. **成功提示不是端到端健康检查**：脚本没有统一检查gNB连接、UE注册、PDU Session和ROS话题。

## 8. 一句话概括

`launch.sh` 是RoboSim5G容器化实验的编排入口：它选择并启动核心网，准备Docker网络，然后启动DDS、Gazebo和RCC；Gazebo插件再把场景中的gNB、UE和机器人与实际容器关联起来。只有在gNB连接、UE注册、PDU Session、DDS发现以及ROS/Gazebo消息都正常后，才算真正完成了整条5G机器人仿真链路的启动。
