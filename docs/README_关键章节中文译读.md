# 根目录 README：环境要求与插件行为（中文译读）

原文：[仓库根目录 README](../README.md)。本文只翻译、整理初学者应先读的 `Requirements`、gNB/UE 插件行为、Network Monitor 和电源控制插件；不是整份 README 的逐行译本。术语和示例以当前仓库代码为准。

## 一、这些内容必须掌握到什么程度？

第一次运行前，不需要读懂 C++ 插件源码、5G 消息协议或全部 SDF 字段。先能回答四个问题即可：

1. 自己的系统能否提供 Docker、Compose 和图形显示？
2. 选择哪套核心网，第一次建议 OAI。
3. Gazebo 加载世界文件时，会自动修改哪些配置并启动哪些容器？
4. 怎样区分“容器运行”“gNB/UE 注册成功”和“机器人通信正常”？

把实验环境运行起来后，再按研究问题深入到配置和源码。

## 二、Requirements（环境要求）

原文列出的**已测试环境**是：

| 组件 | 原文版本 | 初学者该怎样理解 |
|---|---|---|
| 操作系统 | Ubuntu 22.04 | 项目主要按此系统编写、测试。 |
| ROS 2 | Humble | 机器人节点、Nav2、RViz 的基础。 |
| Docker | 27.5.1 | 用于运行 5G Core、gNB、UE 等容器。 |
| Docker Compose | v2.33.1 | 从 YAML 一次编排一组容器。 |
| Gazebo Ignition | Fortress 2.6.9 | 运行机器人世界与 Gazebo 插件。 |

这里的版本是“作者测试过”，不表示其它版本一定不能运行。`demo_containerized/` 会在镜像里安装 ROS/Gazebo，宿主机重点是 Docker、Compose、图形显示和足够磁盘；`demo/` 则需要宿主机 ROS/Gazebo 环境。GPU 不是第一次运行的必需条件，可以显式设置 `GPU_RUNTIME=runc`。

## 三、gNB Gazebo 插件的行为

原文 `gNB Plugin → Plugin Behavior` 的意思：

**Gazebo 加载 gNB 模型时**，插件读取 SDF 中的基站配置，修改 `docker-compose-gNB.yml` 与 `gNB_config.yaml`，包括 Docker 网络名、gNB IP、AMF IP、MCC/MNC 等，然后调用 Docker Compose 启动 gNB 容器。开启 `debug` 时会输出更多日志。

**仿真运行期间**，插件将 gNB 模型位姿发布到 ROS 2 话题 `/pose_of_<gNB名称>`。这里的“位姿”只是 Gazebo 中的位置与朝向；当前代码没有根据位置自动计算信号强度或遮挡衰减。

关键参数：

| SDF 参数 | 作用 |
|---|---|
| `cn_type` | 选择 `oai`、`free5gc` 或 `open5gs` 分支。 |
| `name` | gNB 实例名，例如 `gNB1`；代码按名称提取编号。 |
| `net_name` | gNB 连接的 Docker 网络。 |
| `IP_GNB` | gNB 在 Docker 网络中的地址。 |
| `IP_AMF` | 核心网 AMF 地址。 |
| `mobile_country_code`、`mobile_network_code` | MCC/MNC，要与核心网配置匹配。 |
| `link_name` | 要发布位姿的 Gazebo link。 |

第一次运行不需要手工填写这些字段；项目提供的 `world_only_oai.sdf` 已有示例值。要修改参数，优先读实际使用的[世界文件](../demo_containerized/images/simulation/gazebo_launch/src/ign_turtlebot/worlds/world_only_oai.sdf)和[插件源码](../phine-plugins/src/phine_plugins/src/gNB_plugin.cc)。根 README 的个别路径及预编译库名来自旧目录，不能直接照抄。

## 四、UE Gazebo 插件的行为

原文 `UE plugin → UE Plugin Behavior at Load Time` 的意思：

1. 从 SDF 读取 UE 身份、鉴权、网络、机器人包和启动文件参数。
2. 将机器人 ROS 2 工作区复制到 UE 镜像的构建目录。
3. 构建机器人/UE 镜像 `ue_amr`。第一次构建可能耗时较长。
4. 修改 UE YAML 配置中的 IMSI、Key、OPc、DNN、S-NSSAI 等字段。
5. 通过 `docker-compose-ue.yml` 启动 `robot_<ID>` 服务；仓库主要验证的是 ID 为 1 的示例。
6. 在 UE 容器中启动 OAI UE 程序、`ros_gz_bridge`，以及可选的机器人 ROS 2 launch 文件。

对初学者最关键的区别：

- `ue_turtlebot` 是 **Docker 容器名**。
- `nr-uesoftmodem` 是该容器里运行的 **5G UE 软件进程**。
- TurtleBot/Nav2 是该容器中的 **机器人应用**。
- UE 注册成功才说明它进入了 5G 网络；容器启动成功不能代替注册成功。

`IMSI`、`Key`、`OPc` 是 UE 身份与鉴权相关配置，必须与核心网的订阅者信息一致。`DNN` 决定所连接的数据网络；`nssai_sst`/`nssai_sd` 与切片配置有关。先使用原值，避免同时修改多个参数后难以定位问题。

请注意，根 README 中“修改 `docker-compose-ue.yml`”的表述较宽泛；当前 OAI 分支的 [`UE_plugin.cc`](../phine-plugins/src/phine_plugins/src/UE_plugin.cc) 主要修改 UE YAML、构建镜像，并在执行 Compose 时传入环境变量。研究时以源码实际行为为准。

## 五、Network Monitor 插件

原文 `Network Monitor Plugin → Plugin Behavior`：这是 Gazebo GUI 中的网络测试面板。启动后，它通过 `docker exec` 在 UE 容器运行 `iperf3` 服务端，随后在 UE 与 DN 容器间循环执行：

- `ping`：测量上下行往返时延。
- `iperf3`：测量上下行吞吐率。
- 将结果显示在 Gazebo GUI。

它测量的是运行中的数据链路，不是根据 Gazebo 模型位置推算的无线覆盖。吞吐测试本身也会产生网络流量；做严谨实验时应记录测试时段。

## 六、gNB/UE 电源控制插件

原文 `gNB Power and UE Power Control Plugins`：这两个 Gazebo GUI 插件可以查询并启动/停止容器中的 OAI 无线进程：

- gNB：`nr-softmodem`。
- UE：`nr-uesoftmodem`。

它们适合做断网、重连实验。“关闭电源”在这里主要是停止软件进程，**不等于删除 Docker 容器**，也不等于真实硬件断电。点击前要确认容器名与实际 Compose 配置一致。根 README 对 free5GC/Open5GS 支持状况的叙述有旧内容，初次实验建议先用 OAI。

## 七、读完应记住的启动链

`launch.sh` 先启动 5G Core 与辅助容器；Gazebo 加载世界后，gNB/UE 插件又修改配置、构建或启动 RAN/机器人容器；最后需要分别验证 gNB 注册、UE 注册、PDU Session 与 ROS 2 应用。下一步请读[容器化示例的中文启动与配置指南](demo_containerized_启动与配置中文译读.md)和[Docker 零基础说明](Docker_零基础与本项目命令说明.md)。
