# RoboSim5G 网络流量可视化插件：启动、读图与代码讲解

基础启动、任务切换、停止与重复执行说明，统一看[日常使用速查](RoboSim5G_日常使用速查.md)。

`NetworkFlowPlugin` 是本项目 Gazebo Fortress / Qt5 / QML 的 C++ GUI 插件。**当前默认内嵌到 Gazebo：点击“网络监视”按钮展开，再点击收起。** 原来的独立窗口仍可通过 `--standalone` 使用，两种方式都不会启动第二个仿真世界。

本指南用于快速上手。学习 C++、Qt 和添加插件的完整过程，请读[从零添加 Gazebo 网络监视插件：C++ 教学](RoboSim5G_从零添加Gazebo网络监视插件_Cpp教学.md)。

2026-11-11，本机当前 `simulation` 容器及 `simulation:latest` 已带插件库、中文字体和默认 GUI 配置，原 Gazebo GUI 已确认加载，正常使用此镜像启动时应出现按钮。普通启动脚本本身仍不负责构建/安装本插件；改用其他镜像或重新制作镜像后，按下面的部署入口检查。**已有按钮时直接运行 `./tools/network_flow/start.sh --headless` 采集即可，无需加开 GUI。**

## 1. 启动与展开面板

保持原来的 Gazebo、UE、gNB、核心网、RCC 环境运行。**已经在导航或建图时，不要为了打开监视器重新执行 launch.sh 或 mapping.sh。**

如果环境尚未启动，并且继续 Helios16P 建图，可以先使用原入口：

```bash
cd /home/bing6866/work/bing_work/robosim5g/demo_containerized
GPU_RUNTIME=runc ./mapping.sh start
```

等待原业务准备好。如果你刚调整了 Gazebo 的界面布局、希望保留尚未保存的布局，**先在 Gazebo 按 Ctrl+S 保存到默认 GUI 配置，再运行下面的安装命令**。不要在安装之后、加载之前又保存旧界面，以免把新增插件配置覆盖掉。

在宿主机新开终端：

```bash
cd /home/bing6866/work/bing_work/robosim5g
./tools/network_flow/start.sh
```

也可以显式写 `./tools/network_flow/start.sh --embedded`，效果相同。默认容器名为 `simulation`、`ue_turtlebot`、`oai-gNB1`、`oai-upf`、`rcc`、`oai-amf`、`oai-smf`。

启动器会在现有 simulation 环境中构建或复用插件、部署 GUI 入口，再启动持续被动采集。保持这个终端运行。

“已部署”表示库与配置已经写入容器，不表示当前已经打开的 GUI 已加载插件。加载成功后，三维视图左上方的普通工具栏下方会出现深色“网络监视”按钮栏；没有这条栏时，按下方的 `--open-gui` 方法打开新 GUI。

**当前窗口没有按钮时，另开宿主机终端执行：**

前提是原 Gazebo 世界已加载完成。2026-11-09 发现旧 UE 插件在 server 初始化中同步构建 `ue_amr`，缓存未命中时会长时间下载/编译，GUI 此时可能无响应。2026-11-11 已将本机插件改为默认复用已有 `ue_amr:latest`，仅镜像缺失时构建；检测或构建失败则不启动 UE。若旧版或主动构建仍在运行，先用 `docker logs -f --tail 40 simulation` 观察进度；未完成前加开 GUI 不能解除阻塞。修改 UE 业务代码后需要明确更新镜像；强制重建策略 `ROBOSIM_UE_BUILD_POLICY=always` 读取的是 Gazebo server 环境，宿主机导出不会被当前 Compose 自动转发。

```bash
cd /home/bing6866/work/bing_work/robosim5g
./tools/network_flow/start.sh --open-gui
```

此入口构建/部署插件，再以 `ign gazebo -g --gui-config ...` 打开一个新的 Gazebo 三维界面，连接现有 server，沿用原进程的 Transport 分区、显示和资源路径。它不会新开仿真世界或重启业务容器，也不启动采集；原采集终端仍运行时保留即可，否则运行默认 `start.sh` 采集。

按钮现在位于普通工具栏下方，左侧 `::` 手柄可拖动整个面板，展开/收起都有效。窗口尺寸变化时会限制位置和高度，避免详情超出窗口。位置在当前窗口内保留；新进程仍使用默认位置。旧 Gazebo 窗口先保留或最小化，新窗口单独使用；修改代码后关闭本工具新开的窗口再运行 `--open-gui` 加载新版。

**完整配置应在新的 GUI 进程启动时加载，不要在运行中的三维场景按 Ctrl+O 重载。**

2026-11-06 的真实建图运行中，完整配置热重载触发了 `Ogre::ItemIdentityException`：`SelectionBufferWorkspace.../Node already exists`，随后 GUI 崩溃。此前的隔离检查只验证首次加载完整配置，没有验证运行中热重载，因此不支持原先的 Ctrl+O 操作建议。

安装器生成的默认配置为容器内 `/root/.ignition/gazebo/6/gui.config`，以启动终端打印的路径为准。新 GUI 按该配置启动后，会显示默认收起的“网络监视”按钮；点击展开，再点击“收起网络监视”收起。当前已有 GUI 的插件菜单若已列出 `NetworkFlowPlugin`，可只添加这个插件一次；不要为了刷新菜单重新加载全部场景插件。

菜单缓存导致当前窗口搜不到新插件时，使用 `--open-gui` 在新 GUI 中加载；它可以和现有采集进程同时使用。不要为刷新菜单重启整套业务容器。

面板作为浮动覆盖层显示，不会启动新仿真；窗口较窄时会使用紧凑布局，详细统计可以滚动查看。等待约 3～5 秒，速率计算需要至少两个有效样本。

工具保留原 GUI 配置，并追加网络监视入口。**后续按项目默认 GUI 配置启动 Gazebo 时，按钮会自动出现**，不必每次重新载入配置。但后台采集仍需要运行 `start.sh`；只看到按钮，不表示采集已启动。

如果启动时显式使用 `--gui-config` 等参数指定另一份配置，自动加载以该文件为准；应在新 GUI 进程的启动参数中选择生成配置。不同容器用户也有不同家目录，需要核对实际配置路径。不要把“下次自动出现”理解为任意启动方式都会自动修改所有配置文件。

## 2. 收起、暂停、停止有什么区别

| 操作 | 面板 | C++ 读取快照 | 后台采集 |
|---|---|---|---|
| 点击“收起网络监视” | 隐藏详情、保留按钮 | 继续 | 继续 |
| 点击“暂停画面” | 保留最后画面 | 暂停更新数据 | 继续 |
| 点击“继续画面” | 跳到最新快照 | 继续 | 继续 |
| 启动终端按 Ctrl+C | 内嵌按钮可继续保留 | 显示停止或过期状态 | 停止并清理观察器 |

内嵌模式下，关闭插件或 Gazebo 窗口不等于结束宿主机上的采集进程。正常结束这次观察，请在启动终端按 `Ctrl+C`；原业务容器继续运行。

独立模式下，关闭该监视窗口或在启动终端按 `Ctrl+C`，会结束该启动器管理的采集。收起、暂停都不会暂停机器人。

## 3. 其他启动模式

以下命令在项目根目录执行。模式选项互斥；`--no-capture`、`--duration` 可以与适用的运行模式组合。

| 命令 | 功能 |
|---|---|
| `./tools/network_flow/start.sh --open-gui` | 新 Gazebo 三维 GUI 连接现有 server、加载内嵌面板；不启动采集 |
| `./tools/network_flow/start.sh --standalone` | 独立监视窗口，默认展开 |
| `./tools/network_flow/start.sh --headless --duration 15` | 只后台采集 15 秒，不构建和打开界面 |
| `./tools/network_flow/start.sh --build-only` | 只构建、部署基础库，不启动采集 |
| `./tools/network_flow/start.sh --install-gui` | 构建并安装内嵌入口，不启动采集 |
| `./tools/network_flow/start.sh --uninstall-gui` | 移除本工具添加的默认 GUI 配置块 |
| `./tools/network_flow/start.sh --no-capture` | 只看容器与 TUN，不创建任何抓包观察器 |
| `./tools/network_flow/start.sh --duration 30` | 内嵌入口与采集，30 秒后停止采集 |

`--no-capture` 会同时关闭 GTP-U、UPF 数据侧和 RCC 数据侧抓包。这些区域显示“采集未启用”或“不可用”，不能读作真实流量为零。

`--uninstall-gui` 保留其他 GUI 配置、手工添加的插件条目和已部署库，不强制关闭当前窗口中的插件，也不代替停止正在运行的采集器。配置变更前会备份原文件，重复安装不会反复追加同一个插件。

自定义容器名可以使用 `--simulation`、`--ue`、`--gnb`、`--upf`、`--rcc`、`--amf`、`--smf`。原始 `collector.py` 另支持 `--tun`。本启动器要求 simulation 有项目已有的可写 `/app/oai` 绑定目录。

## 4. 图中每一段数据来自哪里

上行统一指 **UE → RCC**，下行统一指 **RCC → UE**。

| 显示区域 | 真实来源 | 应怎样理解 |
|---|---|---|
| UE、gNB、UPF、RCC 状态点 | Docker inspect | 容器是否运行及地址，不是应用可通结论 |
| UE 的 TUN 观察点 | UE 容器的接口累计计数 | TX 为上行、RX 为下行，包含这个 TUN 的全部目的地址 |
| gNB—UPF | gNB 去往 UPF 的实际单一接口抓包 | 按内外层地址筛选本 UE↔RCC 的 GTPv1-U 用户包 |
| UPF 详细统计 | UPF 数据网络侧单一接口独立抓包 | 解封装后的目标地址/候选 IPv4 流量 |
| UPF—RCC 连线、RCC 活动 | RCC 网卡的单一接口独立抓包 | RCC 网卡位置观察到的两个业务方向 |
| RCC 详细统计 | 上述 RCC 观察器 | 与 UPF 观察点分别计数，没有复制 GTP-U 数字 |
| AMF、SMF | Docker inspect | 仅核心控制面容器状态，不还原注册/鉴权信令 |

绿色状态点表示容器运行；青色表示近期上行活动，橙色表示近期下行活动。拓扑的 TUN 位置是 UE 隧道观察点，**没有直接测量 UE—gNB 无线段**。正常导航或建图流量持续时，连线持续活跃是正常的，重点看速率和状态变化。

首个样本只有累计数，随后才能算速率。TUN 累计数属于接口生命周期；GTP-U、UPF、RCC 的累计数分别从其观察器启动开始。容器重建、地址或观察器实例变化时可能重新计数，不能假设全部计数拥有相同起点。

## 5. UPF 与 RCC 的新增分类怎样读

在“UPF ↔ RCC · 两个独立采集点”中，两个卡片各自显示接口、上下行字节速率/包速率、累计包、地址分类、RTPS、采集丢包和最近活动。

| 字段或界面文字 | 含义 |
|---|---|
| 精确 UE 地址包 / `ue_packets` | 源目的 IP 精确匹配 UE↔RCC |
| UPF 地址候选包 / `nat_candidate_packets` | 源目的 IP 匹配 UPF↔RCC，可能与 NAT 有关 |
| 总包数 / `packets` | 通过当前筛选的上述两类包总数 |
| `bytes` | IP 层字节数；速率以 kB/s 显示，1 kB=1000 字节 |
| `rtps_packets` | 在 UDP 负载起点识别到明文 RTPS 头的包数 |
| `capture_dropped` | 观察器来不及读取的采集丢包 |
| 未归类非首片 / `unknown_fragment_packets` | 缺少有效首片分类依据的后续 UDP 分片，未加入目标流量计数 |

UPF 可能将 UE 地址改写成自己的地址。因此，`UPF IP → RCC IP` 可能是本 UE 的 NAT 后业务，也可能是其他 UE 或 UPF 自身业务。**候选数增加，不能直接认定为本 UE 经过了 5G。** 当前最后一段连线的流量包含精确地址包与候选包，要结合分类阅读。

UDP 2152 的 GTP-U 外层被排除，避免将封装流量冒充解封装后的业务。IPv4 分片按包计数，不重组为 ROS 消息；如果后续 UDP 分片没有可用的首片记录，无法可靠判断它是否属于应排除的 GTP-U，就单列为 `unknown_fragment_packets`。首片记录有时间和容量上限，因此采集中途开始、乱序或高分片负载均可能影响分类。**这个数不是网络丢包，也不是采集丢包。**

不要拿 UPF 与 RCC 两个计数相减算业务丢包率：两边可能有不同的启动时刻、采集丢包、NAT 分类和分片情况。网卡观察到包也不等于 ROS 订阅端已接收；接收率、RTT 和路径证明仍用 E2/E3 的应用日志与包关联。

## 6. 状态边界与排查顺序

先区分四种情况：

- **0 流量**：采集有效，但这一时间段没有匹配流量。
- **等待采样**：尚不足两个有效样本计算速率，或观察器刚重置。
- **采集不可用**：没有有效观测，查看该观察点提示。
- **过期/停止**：显示历史快照，不可把旧数字当作当前活动。

推荐依次检查：快照新鲜度 → 容器与 IP → TUN → GTP-U → UPF 与 RCC 各自可用性 → 精确/候选分类 → 业务应用接收记录。

| 现象 | 优先检查 |
|---|---|
| 提示 simulation 未运行 | 先按原方法启动业务环境 |
| 没有独立窗口 | 默认内嵌；生成配置应在新 GUI 进程启动时加载 |
| 菜单找不到新插件 | 当前窗口可能缓存列表；使用 `--open-gui` 打开新三维 GUI，不重载全部场景 |
| Ctrl+O 后无响应、日志出现 Ogre 同名节点错误 | 完整场景热重载发生渲染冲突；不要反复重载，需要恢复 GUI 进程；与启动时加载配置区别对待 |
| 下次启动没有按钮 | 是否仍使用同一容器用户和项目默认 GUI 配置，容器是否重建 |
| 已有监视器在运行 | 使用现有实例或在原终端 Ctrl+C，有单实例锁防止抢写 |
| TUN 不可用 | UE 进程、接入、实际 TUN 名称与地址 |
| GTP-U 不可用 | gNB/UPF/RCC 就绪、共同 IPv4 网络、路由接口、NET_RAW 能力 |
| UPF 或 RCC 一侧不可用 | 分别看观察器提示、共同数据网络和路由选中的接口 |
| TUN 有包，目标 GTP-U 为零 | TUN 可能发往 DDS 发现服务器、多播或其他目标，先核对筛选条件 |
| 只有 UPF 地址候选增加 | 检查 NAT 与实际载荷，不能直接归因本 UE |
| 采集丢包或未知分片增加 | 检查观察器负载、采样起点与包分类限制，不能宣布业务丢包 |
| 改了代码画面不变 | 已运行 GUI 仍加载旧 `.so`，需要新 GUI 进程加载新版 |
| 中文方框 | 中文字体是否部署、GUI 是否已加载字体 |

本版不测 ROS 应用接收率、RTT，不还原控制面逐条过程，不追踪某一包在网元内部的位置，也不主动检测 UE 普通网卡旁路。RTPS 包数不是 ROS 消息数。GTP-U 支持当前常用 Ethernet/IPv4/UDP/GTPv1-U/内层 IPv4 及可选/扩展头，不是 VLAN、IPv6、外层分片重组或加密内容的通用解析器。

## 7. 为什么会临时多几个容器

采集器按需要创建最多三个名字类似下面的观察容器：

```text
robosim5g-flow-tap-xxxxxxxxxxxx
```

它们复用现有 simulation 镜像，分别共享 gNB、UPF、RCC 的网络命名空间，以单个接口被动观察；不注入测试流量、不修改业务路由、不保存业务载荷或 pcap，只输出状态与计数。

每个观察器不挂载 Docker socket 或业务目录，使用只读根文件系统，仅保留 `NET_RAW`，有 64 MiB 内存、0.20 CPU 和进程数限制。抓包本身仍有开销，严格实验需评估采集负载。

正常停止采集时，工具仅清理自身创建的观察器。强制断电或 `kill -9` 后，可先查残留：

```bash
docker ps --filter label=robosim5g.network-flow=passive-capture
```

确认对应监视器已不在使用后，再停止实际残留容器。不要把业务容器一起批量停止。

## 8. 代码怎样协作

```text
Docker 状态 + UE TUN 计数
    + gNB GTP-U + UPF IP + RCC IP 三个独立观察器
                    ↓
              collector.py
                    ↓ 原子写入 live.json
            NetworkFlowPlugin.cc
                    ↓ Qt 属性变化通知
            NetworkFlowPlugin.qml
                    ↓
       网络监视按钮、网元、连线、详细统计
```

| 文件 | 作用 |
|---|---|
| `phine-plugins/src/phine_plugins/src/NetworkFlowPlugin.hh` | 插件类、QML 属性、信号与槽 |
| 同目录 `NetworkFlowPlugin.cc` | QTimer、快照校验、暂停、展开收起和内嵌卡片尺寸 |
| 同目录 `NetworkFlowPlugin.qml` | 布局、按钮、双向统计与数据绑定 |
| 同目录 `FlowNode.qml` / `FlowLink.qml` | 可复用网元和双向连线 |
| 同目录 `NetworkFlowPlugin.qrc` | 将 QML 资源嵌入共享库 |
| `phine-plugins/network_flow/CMakeLists.txt` | C++17、AUTOMOC、Qt/Gazebo 链接与共享库 |
| `tools/network_flow/capture_worker.py` | GTP-U 观察器 |
| `tools/network_flow/ip_capture_worker.py` | UPF/RCC 解封装后 IPv4 观察器 |
| `tools/network_flow/collector.py` | 状态汇总、速率计算、观察器启停、JSON |
| `tools/network_flow/gui_config.py` | GUI 搜索路径部署、配置备份、安装/卸载入口 |
| `tools/network_flow/launch.py` / `start.sh` | 构建、模式选择、进程管理、单实例锁和清理 |
| `tools/network_flow/attached_gui.py` | GUI-only 客户端连接原 server、沿用环境、识别已有面板，避免重复开窗 |

C++ 不在 GUI 线程里执行抓包或等待 Docker。它每 500 毫秒读取小快照，校验格式和新鲜度，然后发出 `snapshotChanged()`。QML 读取 `FlowBackend.snapshot`，自动更新绑定。

`panelExpanded`、`togglePanel()` 和 `panelExpandedChanged()` 负责展开收起；`paused` 与 `togglePause()` 负责冻结显示。这些状态与后台采集生命周期分开。

数据网络侧快照放在 `snapshot.dn.upf` 和 `snapshot.dn.rcc`，每点有 `available`、`message`、`interface`、`directions.up/down`、`capture_dropped`、`unknown_fragment_packets`。每个方向有累计 `counters`、每秒速率 `rates`、最近活动 `last_seen`。QVariantMap 整体转发 JSON，因此新增观察字段不必逐项新增 C++ getter。

## 9. 路径、配置与升级

| 位置 | 路径 |
|---|---|
| 宿主机构建产物 | `phine-plugins/network_flow/build/libNetworkFlowPlugin.so` |
| simulation 基础部署 | `/opt/robosim5g_network_flow/lib/libNetworkFlowPlugin.so` |
| simulation 默认 GUI 搜索目录 | `~/.ignition/gui/plugins/libNetworkFlowPlugin.so` |
| simulation GUI 默认配置 | `~/.ignition/gazebo/6/gui.config` |
| simulation 快照 | `/app/oai/.network_flow/live.json` |
| 宿主机快照 | simulation 的 `/app/oai` 实际绑定目录下 `.network_flow/live.json` |

当前项目通常把宿主机 `demo_containerized/oai` 绑定到容器 `/app/oai`；启动器以 Docker inspect 的真实挂载为准。表中的 `~` 属于 simulation 内运行 GUI 的默认用户。

快照采用写临时文件再替换的方式更新，不是 E2 实验归档。首次构建使用容器已有编译器、Qt5 与 Fortress，不自动下载镜像或安装软件包。仿真容器重建后重新运行启动器可部署库和入口。

修改 C++ 或嵌入的 QML 后需要重新构建并用新 GUI 进程加载；收起再展开不会热替换共享库。开发时可先用 `--standalone` 检查新版，避免为一次界面练习打断原仿真。不要把其他 Qt/Gazebo 大版本构建的 `.so` 混入当前进程。

GUI 配置和库以替换文件的方式更新，保留其他布局；卸载只删除本工具管理的配置块。独立模式根据需要临时转发现有显示授权，正常退出时清理，不需要放开 `xhost`。

## 10. 验证与结果边界

不依赖业务容器的协议、统计和配置测试入口：

```bash
cd /home/bing6866/work/bing_work/robosim5g
python3 -m unittest discover -s tools/network_flow -p 'test_*.py' -v
```

测试覆盖 GTP-U 协议识别与边界、速率和重置、数据网络地址分类/分片，以及 GUI 配置安装卸载等。`phine-plugins/network_flow/gui_smoke.cc` 是可选的真实插件加载与界面检查程序，不参与业务采集。

**单元测试通过、构造报文识别成功、GUI 能显示，均不能替代真实导航/建图通信验证。** 实际结论需说明使用了什么流量、哪些位置可用、是否有 NAT 候选和采集丢包，并关联 E2/E3 的应用日志。

本轮验证记录见 [outputs/network_flow_plugin/README.md](../outputs/network_flow_plugin/README.md)：28 项单元测试、C++ 编译、主窗口展开/收起及隐藏刷新、独立窗口兼容、安装卸载和隔离双数据侧采集均已通过。截图的主窗口使用布局测试快照，DN 集成使用隔离网络构造流量；它们均不是实际导航或建图的 5G 链路证据。

官方加载机制可参考 [Gazebo GUI 6 插件说明](https://gazebosim.org/api/gui/6/plugins.html)及[GUI 配置说明](https://gazebosim.org/api/gui/6/config.html)。完整 C++ 自学过程见本文开头的教学文档。
