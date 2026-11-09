# `demo_containerized/README.md` 启动与配置（中文译读）

原文：[容器化示例 README](../demo_containerized/README.md)。本文翻译并解释环境要求、核心网选择、镜像构建、启动/停止、配置挂载、gNB/UE 参数、GPU 与隔离设置。后半部分的自定义 ROS 工作区开发步骤未逐行翻译；需要扩展自己的机器人时再阅读原文。

## 1. 运行模式与前置条件

`demo_containerized/` 把 Gazebo 也放在 Docker 容器中，宿主机仍要提供 Docker daemon、Compose 和可用的图形显示。原文测试版本为 Docker 27.5.1、Compose v2.33.1；这些是验证过的版本，不是唯一可用版本。

- OAI 模式：建议初次上手使用。
- free5GC 模式：需要单独的 `demo-n3` N3 网络，连接 gNB 与 UPF。
- Open5GS 模式：添加 UE 订阅者时需要宿主机安装 `mongosh`。
- External 模式：不启动本机 5G Core，但必须自己准备外部核心网和路由参数。
- NVIDIA Container Toolkit：仅 GPU 加速时需要。第一次可用 `GPU_RUNTIME=runc`。

以下命令有些会下载镜像、创建容器、修改 Docker 网络和仓库中的配置文件。阅读本文不会执行它们。真正启动前先运行 `docker info` 确认权限，并确认磁盘空间。

## 2. 如何选择核心网

在 `demo_containerized/` 目录执行：

```bash
CORE_NETWORK=oai ./launch.sh
CORE_NETWORK=free5gc ./launch.sh
CORE_NETWORK=open5gs ./launch.sh
CORE_NETWORK=external ./launch.sh
```

`CORE_NETWORK=...` 是只针对这一次命令的环境变量。省略时脚本默认 OAI。`launch.sh` 会据此从仓库根目录的 `core_network_setup/<类型>/` 启动相应核心网，并选择对应的 Gazebo 世界文件 `world_only_<类型>.sdf`。**gNB 和 UE 无论搭配哪套核心网，仍使用 OAI 软件实现**；`demo_containerized/oai/` 目录名因此不表示只能用于 OAI Core。

对于零基础，先只用 OAI。换 Core 会同时涉及 PLMN、IMSI/Key/OPc、DNN、网络切片、UPF 路由等配置，不能只改 `CORE_NETWORK` 就认为一定联通。

### Open5GS 和外部核心网

Open5GS 模式的脚本会调用 `core_network_setup/open5gs/scripts/add_ue_subscriber.sh`，将 UE 加入 MongoDB。原文要求宿主机安装 `mongodb-mongosh`，首次 OAI 实验不需要它。

External 模式不会启动本地核心网，而会读取 `demo_containerized/external.env`，或 `EXTERNAL_ENV_FILE` 指定的文件：

| 变量 | 用途 |
|---|---|
| `UE_ROUTE_SUBNET` | UE 流量需要经 UPF 到达的网段。 |
| `UE_ROUTE_GW` | UPF 对应的网关地址。 |
| `UE_CARRIER_FREQ` | UE 使用的下行载频，需与 gNB 匹配。 |

同时要预先注册 UE 订阅者，并使外部 AMF/UPF 能连通项目的 `phine-net`。当前 `world_only_external.sdf` 默认仍带 free5GC 风格参数，且 UE 插件对频率有硬编码路径；外部模式须先检查源码和实测，不建议当作第一次运行方案。

## 3. 为什么 `DEMO_PROJECT_PATH` 很关键

容器化示例不是将所有配置固化到镜像。`launch.sh` 把宿主机上的 `demo_containerized/` 绝对路径写入 `DEMO_PROJECT_PATH`，Compose 以此设置 bind mount：

```text
宿主机 demo_containerized/oai/conf/gNB_config.yaml
  → gNB 容器 /opt/oai-gnb/etc/gnb.yaml

宿主机 demo_containerized/oai/conf/UE_config.yaml
  → UE 容器 /opt/oai-nr-ue/etc/nr-ue.yaml

宿主机 demo_containerized/oai/
  → simulation 容器 /app/oai/
```

simulation 容器内部的 `PROJECT_PATH=/app`。Gazebo gNB/UE 插件改写 `/app/oai/` 下的配置时，等于改写宿主机 `demo_containerized/oai/` 下的文件。因此完成实验后建议执行 `git status --short`，确认是否留下配置变更。

simulation 还挂载了 `/var/run/docker.sock`，因此插件在容器里调用 `docker compose`，实际连接的是宿主机 Docker daemon。gNB 和 UE 是与 simulation 并列的**同级容器**，不是套在 simulation 里面的“容器中的容器”。这也意味着 simulation 具有很高的主机控制权限，只能加载可信的代码、SDF 和工作区。

## 4. 构建镜像：原文 `Building Images`

在 `demo_containerized/` 目录运行：

```bash
./build_images.sh
```

这个脚本依次构建 `simulation`、`rcc`、`dds_discovery_server` 三个本地镜像。`ue_amr` 由 UE Gazebo 插件在仿真运行时构建，所以首次启动可能很慢。构建镜像不等于启动容器；仅运行 `build_images.sh` 不会出现完整 5G 仿真。

构建期间可能需要拉取 Ubuntu/ROS 依赖。当前 [`simulation/Dockerfile`](../demo_containerized/images/simulation/Dockerfile) 中个别 Shell 续行值得检查；如果报错在 `ros-humble-velocity-controllers` 附近或 `.bashrc` 写入阶段，不要以为是 5G 参数错了。

## 5. 启动：原文 `Running simulation`

推荐首次从 OAI 和 CPU 模式开始：

```bash
cd /home/bing6866/work/bing_work/robosim5g/demo_containerized
GPU_RUNTIME=runc CORE_NETWORK=oai ./launch.sh
```

原文写作 `CORE_NETWORK=oai source launch.sh`；脚本本身以可执行文件形式编写，直接 `./launch.sh` 更容易理解，也避免把脚本内的 `cd` 和变量变化留在当前 Shell 中。`launch.sh` 的大致顺序是：

1. 启动 OAI Core。
2. 等待 Core 就绪。
3. 创建 `ros_gz_net` Docker 网络。
4. 启动 DDS Discovery Server。
5. 启动 simulation/Gazebo。
6. Gazebo 加载世界时，插件继续启动 gNB 和 UE/机器人。
7. 启动 RCC/RViz。

原文说大约几十秒后 RViz 打开，但第一次还要拉镜像、构建 UE，实际可能更久。**脚本打印 launched 只表示编排命令走完，不等于 gNB/UE 注册和 ROS 通信已经成功。**

最低限度的验证：

```bash
docker ps --format 'table {{.Names}}\t{{.Status}}'
docker logs --tail=100 oai-amf
docker logs --tail=100 oai-gNB1
docker logs --tail=100 ue_turtlebot
```

待 gNB/UE 注册和 PDU Session 成功后，在 RViz 中点击 `Nav2 Goal` 并选择可到达位置。Gazebo 的插件面板可用于开/关 UE 和 gNB 软件进程，观察网络中断与恢复对机器人控制的影响。

## 6. 停止：原文 `Remove all the containers`

在同一目录，使用与启动时相同的核心网类型：

```bash
CORE_NETWORK=oai ./kill.sh
```

脚本会停止 demo 容器、相关 gNB 容器和对应核心网，并尝试移除 `ros_gz_net`。它还会撤销为 Docker 开放的本地 X11 访问。它并不删除镜像。**若机器上有其他实验也在使用该脚本所匹配的 gNB 镜像或网络，先检查脚本目标再运行**；不要在共享 Docker 主机上直接清理别人的工作负载。

## 7. 配置 gNB：原文 `Modify gNB parameters`

不同 Core 对应不同世界文件，位置是 `images/simulation/gazebo_launch/src/ign_turtlebot/worlds/`：

- `world_only_oai.sdf`
- `world_only_free5gc.sdf`
- `world_only_open5gs.sdf`
- `world_only_external.sdf`

世界文件中的 gNB `<plugin>` 字段包含 `cn_type`、`net_name`、`IP_GNB`、`IP_AMF`、MCC/MNC 等。`IP_GNB` 必须属于预期 Docker 网络，`IP_AMF` 必须指向正在使用的 Core AMF，PLMN 必须匹配核心网。第一次不要改默认值。修改世界文件后，要重新运行 `./build_images.sh` 构建 simulation 镜像，旧容器不会自动读取宿主机更改后的 SDF。

## 8. 配置 UE：原文 `Modify UE parameters`

同一个世界文件中的 UE `<plugin>` 字段包含：

- `robot_container_name`、`robot_id`：机器人/UE 容器的身份。
- `ip_robotUE`、`ip_gnb`、`net_name`：Docker 网络连接参数。
- `imsi`、`key`、`opc`：与核心网订阅数据匹配的身份/鉴权信息。
- `dnn`、`nssai_sst`、`nssai_sd`：数据网络和切片配置。
- `robot_project_path`、`robot_package_name`、`robot_launch_file_name`：机器人 ROS 2 工作区和启动文件。
- `ros_gz_bridge_name`：Gazebo 与 ROS 2 桥接的 launch 文件。
- `ros_discovery_server`：DDS 发现服务器地址。

初次运行时全部保留示例值。研究时一次只调整一个因素；同时修改鉴权、IP 和启动文件会让故障定位很困难。修改 SDF 后需重建 simulation 镜像。鉴权字段是实验数据，不要用于生产环境。

## 9. ROS 隔离与 GPU

原文建议在多用户环境设置：

```bash
ROS_DOMAIN_ID=42 IGN_PARTITION=experiment42 GPU_RUNTIME=runc CORE_NETWORK=oai ./launch.sh
```

`ROS_DOMAIN_ID` 隔离 ROS 2/DDS 发现域；`IGN_PARTITION` 隔离 Gazebo Transport。**它们不会自动改变固定 Docker 容器名和固定 IP**，因此多人在同一宿主机并行运行仍可能冲突。

GPU 加速需 NVIDIA GPU 和 NVIDIA Container Toolkit。项目脚本目前默认 `GPU_RUNTIME=nvidia`，虽然 README 描述未设置应默认 CPU。因此初次务必显式指定 `GPU_RUNTIME=runc`；确认基础链路运行后，再考虑 `GPU_RUNTIME=nvidia`。

## 10. 初学者阅读顺序

1. [Docker 命令说明](Docker_零基础与本项目命令说明.md)：弄清镜像、容器、Compose 与三条命令。
2. [根 README 关键章节中文译读](README_关键章节中文译读.md)：弄清 Gazebo 插件做什么。
3. 本文第 3–6 节：弄清完整启动链。
4. [研究与入门指南](ROBO_SIM_5G_研究与入门指南.md)：按阶段做实验。
5. 准备修改参数时再看本文第 7–9 节和英文原文。
