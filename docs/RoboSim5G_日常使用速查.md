# RoboSim5G 日常使用速查

更新/核对：2026-11-26。以后统一更新本页；原理和实验细节看文末链接。

适用本机现有镜像：**Docker 容器化、OAI 核心网、AGV、`runc` 图形运行时**。不需要每天重新构建镜像。**下面按任务选用，不要从头到尾全部执行。**

## 1. 新终端先做什么

以下命令均在**宿主机 Bash**运行，新终端先执行：

```bash
cd /home/bing6866/work/bing_work/robosim5g
export CORE_NETWORK=oai ROBOT_MODEL=agv GPU_RUNTIME=runc
docker ps --format 'table {{.Names}}\t{{.Status}}'
```

主要容器：`simulation`（Gazebo）、`ue_turtlebot`（机器人桥接、预处理与车端执行）、`oai-gNB1`、`oai-upf`、`rcc`（RViz、可选 SLAM 或 Nav2）、`discovery-server`。**窗口没显示不代表容器没运行；先检查，不要反复启动。**

## 2. 启动基础环境，选择一个任务

| 你要做什么 | 在项目根目录执行 | 注意 |
|---|---|---|
| 环境未启动：基础环境＋默认地图导航 | `ROBOT_APP=navigation MAP_FILE= ./demo_containerized/launch.sh` | 总入口；只在需要启动时执行 |
| 开始一轮新的 UE 建图 | `./demo_containerized/mapping.sh start ue`，或原命令 `./demo_containerized/mapping.sh start` | 默认 SLAM 在 UE；**会重启应用和无线会话**，原内存地图先保存 |
| 开始一轮新的 RCC 建图 | `./demo_containerized/mapping.sh start rcc` | 单 AGV、当前 OAI 5G 环境；本机已更新镜像并验收，同样会重启 |
| 切到 UE 导航 | `NAV_LOCATION=ue NAV_LINK=5g ./demo_containerized/mapping.sh navigation` | 使用默认地图，重启应用和无线会话。常规默认入口也可省略两个变量 |
| 切到 RCC 直连导航 | `NAV_LOCATION=rcc NAV_LINK=direct ./demo_containerized/mapping.sh navigation` | 单车 AGV，OAI 后台仍接入，导航数据走 Docker/IP。重启应用和无线会话 |
| 切到 RCC 5G 导航 | `NAV_LOCATION=rcc NAV_LINK=5g ./demo_containerized/mapping.sh navigation` | 单车 AGV，感知上行和速度下行走 OAI RFsim 用户面。重启应用和无线会话 |
| 用已保存的地图导航 | `./demo_containerized/mapping.sh navigation my_map_01` | 换成已有地图名；不带 `.yaml` |

等待 Gazebo、RViz、UE 接入和实际数据就绪；`healthy` 或脚本打印 launched 不等于端到端通信已通。UE/gNB 由原有 Gazebo 插件流程管理，不再手动启动第二套。

`mapping.sh start [ue|rcc]` 选择 SLAM 运行位置。UE 处理本地点云投影、手动速度命令、限速和超时停车。RCC 建图模式把 `/scan`、里程计 TF 和仿真时间送至 RCC，由 RCC 生成 `/map` 并本地显示、保存。直接启动入口可用 `SLAM_LOCATION=rcc ROBOT_APP=mapping ./demo_containerized/launch.sh`。

**RCC 导航**在 RCC 运行地图服务、AMCL 和 Nav2，UE 校验并执行目标速度。`NAV_LINK=direct` 走 Docker/IP，`NAV_LINK=5g` 走 OAI RFsim。冷启动可用 `NAV_LOCATION=rcc NAV_LINK=5g ROBOT_APP=navigation MAP_FILE= ./demo_containerized/launch.sh`，按需更换 `NAV_LINK`。切换前先取消当前目标并确认停车，建图时保存所需地图。若用已保存的地图，在 `mapping.sh navigation` 后附地图名，例如 `my_map_01`。用 `docker exec rcc printenv NAV_LOCATION NAV_LINK` 查当前模式，用 `docker logs --tail 35 rcc` 查就绪进度。RViz 就绪后按第 3 节发目标或取消。[直连导航验收](../experiments/20261126_rcc_navigation_offload/stage2_direct/result.md) · [5G 导航验收](../experiments/20261126_rcc_navigation_offload/stage3_5g/result.md)

**本机 RCC 建图和导航镜像已准备好，日常可直接启动。** 旧镜像缺少能力标记，或业务代码更新后，才在项目根目录的宿主机 Bash 执行 `python3 tools/agv/rebuild_cached_images.py --activate`。该命令复用本地 `simulation:latest`、`ue_amr:latest`、`rcc:latest` 及已安装的 ROS 软件，更新代码并保留旧镜像备份标签。入口在停止当前任务前检查 UE/RCC 镜像能力，建图检查 `org.robosim5g.slam-location-selector=1`，RCC 导航检查 `org.robosim5g.nav-location-selector=1`。

2026-11-24 已完成当前 OAI 单车 RCC 建图验收，确认 SLAM 仅在 RCC 运行、本机 RViz 显示，完成运动、地图扩展与保存重载。45 墙钟秒窗口内，279 条扫描和 1,769 条里程计 TF 在 UE TUN、gNB GTP-U 和 RCC 三处逐样本对应。详见[RCC 建图验证记录](../experiments/20261124_rcc_slam_offload/result.md)。

`mapping.sh start [ue|rcc]` 和 `navigation` 在已有应用运行时会停止 simulation、UE、RCC、gNB；本地 OAI 默认还重启 UPF/SMF/AMF 清理旧会话。**这些是开始新一轮/切换任务的命令，不是刷新命令。** 保存当前地图后用 `./demo_containerized/mapping.sh start ue` 可切回 UE 建图，切换会新建内存地图。

**启动报 `unknown or invalid runtime name: nvidia`：**本机 Docker 没有注册 `nvidia` 运行时，应使用 `GPU_RUNTIME=runc ./demo_containerized/mapping.sh navigation`。2026-11-09 已将脚本默认值统一为 `runc`，并在停止当前任务前校验运行时；显式导出的 `GPU_RUNTIME=nvidia` 仍需改为 `runc`。前面的 `deprecated`、变量未设置、orphan 提示不是这条错误的直接原因；不要加 `--remove-orphans` 清理仍在使用的演示容器。

`navigation` 不带地图名会使用项目默认地图；要使用刚保存的 `my_map_01`，执行 `GPU_RUNTIME=runc ./demo_containerized/mapping.sh navigation my_map_01`。此处只说明启动方法，不代表该新地图的导航任务已经验收。

**旧版启动时 GUI 无响应、尚未出现 UE/gNB（2026-11-09 实测）：**原有 `UE_plugin` 在 Gazebo 初始化中同步执行 `docker build ... -t ue_amr`，缓存未命中时下载/升级 ROS 依赖，世界与 GUI 一起等待。**2026-11-11 已修正本机使用的插件：默认复用已有 `ue_amr:latest`，仅镜像缺失时构建；本次启动已确认日志显示 `Reusing local ue_amr:latest`，UE/gNB 随后接入。** 旧镜像或主动构建时仍可能遇到等待；不要反复执行 `start/navigation`、另开 GUI 或重载配置，先查看进度：

```bash
docker logs -f --tail 40 simulation
```

若日志持续出现 `Get:`、安装包或编译步骤，构建仍在进行；出现 `ERROR` 则按构建错误排查。镜像成功导出后仍需等待世界、UE/gNB 与业务就绪。此处 Ctrl+C 只退出日志查看，不停止构建或容器。该现象与此前 Ogre 同名资源崩溃不同，不能仅凭“无响应”就判断是同一个原因。

**`Get:` 是下载软件包，不是下载日志。** ROS/Nav2 安装过程的文字输出才是“构建日志”。运行内存（RAM）不足本身不会删除磁盘上的 Docker 镜像或构建缓存；删除旧容器日志也不会删除已安装的软件。清理构建缓存、构建参数或基础镜像变化都可能导致重新下载。2026-11-09 检查时已有 `ue_amr:latest` 镜像仍在，但未找到能够确认本次缓存为何未命中的清理记录，不能仅凭下载就断定此前删过缓存。

复用镜像不会自动纳入新修改的 UE 代码；修改业务代码后应按对应构建流程更新镜像。开发用 `ROBOSIM_UE_BUILD_POLICY=always` 必须传入 **Gazebo server 的进程环境**，仅在宿主机 `export` 不会被当前 Compose 自动转发；日常启动保持默认即可。

### 日志保留与磁盘空间（2026-11-09）

当前镜像实际接受的警告级别是 `warning`，不是新版文档示例中的 `warn`；已按实际镜像验证。独立临时容器实测：旧日志自动淘汰，`docker logs` 的 `--tail`、`--since`、`--timestamps`、`--follow` 均可用。

日志策略为**保留近期、自动轮转**：OAI 核心网和容器化 OAI/AGV 的 Compose 服务使用 `json-file`，每份日志最大 `50m`、最多 **3 份（含当前文件，约 150 MB/容器）**，旧文件自动淘汰并压缩。按大小保留，不保证固定天数。UPF 单独设为 `warning`，抑制高频逐包 `debug/info`，保留警告和错误；AMF、gNB、UE 的原日志级别保留，因此注册检查和实验日志导出仍可使用近期日志。网络监视采集器读取接口计数和被动抓包，不依赖 UPF 的逐包文本日志。

**15 个服务的配置已校验；UPF 和 discovery-server 已确认采用新轮转设置，UPF 为 healthy。其余已有容器需在各自重建后生效。** 配置位于 `core_network_setup/oai/{docker-compose.yml,conf/config.yaml}`、`demo_containerized/oai/docker-compose-{ue,gNB}.yml`。修改文件或普通 `docker restart` 不会更新已有容器的日志驱动选项，需在允许中断时重建对应服务。

日志查询在**宿主机 Bash**执行，可重复运行，不重启业务：

```bash
docker inspect -f '{{json .HostConfig.LogConfig}}' oai-upf
docker logs --since 10m --tail 100 oai-upf
df -h / /home
```

生效后的检查应显示 `json-file`、`max-size=50m`、`max-file=3`。`docker logs`、`--tail`、`--since` 和 `-f` 的调用方式保持兼容；超出保留窗口的历史无法再查询，需要留作实验结果的日志按实验手册及时导出到 `experiments/<会话>/`，导出文件由实验归档自行保管，不受 Docker 轮转影响。查询输出直接显示在终端。

**生效安排**：先保存当前地图/实验结果，结束本轮任务后再重建；不要把重建当作刷新。若只让 UPF 的新日志策略生效，可在项目根目录的宿主机 Bash 执行：

```bash
docker compose -f core_network_setup/oai/docker-compose.yml up -d --no-deps --force-recreate --pull never oai-upf
```

这会中断当前 5G 用户面会话，旧 UE 可能需要重新接入；重复执行会再次中断。其余服务的轮转在各自重建时生效，单纯开始新一轮任务不保证所有旧容器都被重建。按本页第 2 节开始新一轮时，继续使用原任务入口，不为获取日志启动第二套业务。临时需要 UPF 详细日志时，将 `log_level.upf` 改为 `debug` 并在允许中断时重建 UPF，仍保留大小上限；调试结束改回 `warning`。

## 3. 建图、保存与导航怎么用

| 操作 | 命令/界面 |
|---|---|
| 检查建图数据 | `./demo_containerized/mapping.sh status`；核对 SLAM 位置、有效扫描非长期为零、UE 点云 `height=16` |
| 明显提速：快速建图设置 | 建图就绪后 `./demo_containerized/mapping.sh fast`；当前世界物理步长改为 4 ms，不重启、不清空地图 |
| 恢复原物理设置 | `./demo_containerized/mapping.sh precise`；恢复 1 ms，不重启、不清空地图 |
| 测量是否真的变快 | `./demo_containerized/mapping.sh perf`；在当前 SLAM 所在端只读观察 15 墙钟秒，看 `real_time_factor`（1 约为实时） |
| 启动一个键盘操控终端 | `./demo_containerized/mapping.sh teleop` |
| 指定建图速度 | `./demo_containerized/mapping.sh teleop --speed 0.20 --turn 0.50`；先 Q 退出旧操控，不运行第二个实例 |
| 驱动车辆 | 鼠标点进操控终端，按住 W/S 前后、A/D 原地转向；松开约 0.6 秒后停止，空格停车，Q 退出操控 |
| 保存当前地图 | 先停车，再执行 `./demo_containerized/mapping.sh save my_map_01`；重名会拒绝，换新名字 |
| 列出已保存地图 | `ls -lt demo_containerized/maps/*.yaml` |
| 静态查看已保存结果 | 打开对应 `.pgm`；本次 `my_map_01` 已提供[PNG 预览](../demo_containerized/maps/my_map_01.png)，无需启动/切换导航 |
| 导航定位 | 导航模式的 RViz 中按需用 **2D Pose Estimate** 对齐初始位置 |
| 发导航目标 | 用 **Nav2 Goal** 选择地图内可达位置，等当前任务结束或先取消，再发下一个 |
| 取消导航 | 在 RViz 的 **Navigation 2** 面板点击 **Cancel**，等车辆停车后再发新目标或切换模式 |

执行 `mapping.sh start` 或 `mapping.sh start rcc` 后，等待 Gazebo、RViz 和建图数据就绪，在**另一个宿主机终端**进入项目根目录，先运行 `./demo_containerized/mapping.sh status`，再运行 `./demo_containerized/mapping.sh teleop`。两种建图位置共用 `teleop/status/save`，地图均保存至 `demo_containerized/maps/`。按键在操控终端生效，只开一个操控实例。先慢速原地转一圈，再沿宽通道逐步探索，观察 RViz 中地图的已知区域扩大；当前建图由键盘手动探索，不使用 Nav2 Goal，也不自动避障。完成后空格停车、Q 退出操控，再执行保存命令；Q 仅退出键盘程序，SLAM 和仿真仍运行。不要为了继续操控再次执行 `start`。

默认前进速度已由 0.15 提高为 **0.20 m/s**，默认转速仍为 **0.35 rad/s**；`--speed` 可设 0～0.20（不含 0），`--turn` 可设 0～0.50（不含 0）。退出旧操控后重新运行 `teleop` 即生效；可用 `--speed 0.15` 恢复原速度。速度按仿真秒计算，觉得特别慢时先用 **`fast` 提高仿真推进速度**，不用再次 `start` 或重建镜像。2026-11-09 同会话实测实时系数 **0.42→0.90**；同样 3 个仿真秒的前进指令耗时 **7.53→3.29 墙钟秒**，约快 2.3 倍，见[提速验证记录](../experiments/20261109_mapping_speed/result.md)。实际效果随负载变化。

`fast/precise` 可重复设置，只适用于当前 AGV 建图，会改变物理时间分辨率，保留 16 线、10 Hz 点云配置及原有 5G 链路。设置仅作用于当前世界；新一轮 `start` 后恢复原 1 ms，需要再执行 `fast`。正式实验应记录使用的步长并保持比较条件一致。**所有额外原始点云显示都应关闭**：除了 `Helios16P Cloud (optional)`，自己添加的 `PointCloud2` 也会订阅大点云，最小化 RViz 不会停止该传输，曾导致 UE 发送缓存满和通信延迟；二维 `LaserScan` 和地图保留即可。

地图保存在 `demo_containerized/maps/名字.yaml` 和 `.pgm`，两者一起保留。 PNG 仅用于预览/PPT，导航仍读取 YAML 与其引用的 PGM；地图中白色为空闲、黑色为占用、灰色为未知。预览是保存时的快照，RViz 在建图模式显示的 `/map` 则会继续更新。新开建图不续接上一轮 SLAM；已保存栅格图用于导航。正常二维建图无需启用 RViz 的可选原始三维点云显示。

模型文件速记：**SDF 供 Gazebo 加载，定义车体物理、驱动插件和仿真雷达；URDF 供 ROS 的 `robot_state_publisher` 描述车体结构、发布关节/传感器 TF，并供 RViz 显示模型。** 当前 AGV 由 `tools/agv/generate_models.py` 根据同一份 `simulation_parameters.json` 和网格资源同时生成两种描述，并非运行时将 SDF 转成 URDF 后替换掉 SDF。修改轮距、尺寸或雷达安装位置时，应同步生成两者；仅修改 SDF 的 16 线采样参数不需要改变 URDF 的安装结构。

**仿真模型资料位置（2026-11-09 核对）**：下表路径共同位于 `demo_containerized/images/simulation/gazebo_launch/src/`；当前容器化入口使用这一套资料。

| 资料 | 文件/目录（相对上述目录） | 用途 |
|---|---|---|
| 导航 AGV SDF | [ign_turtlebot/models/agv/model.sdf](../demo_containerized/images/simulation/gazebo_launch/src/ign_turtlebot/models/agv/model.sdf) | 车体、碰撞、惯性、差速驱动、平面雷达和 IMU |
| 建图 AGV SDF | [ign_turtlebot/models/agv_lidar16/model.sdf](../demo_containerized/images/simulation/gazebo_launch/src/ign_turtlebot/models/agv_lidar16/model.sdf) | 建图用 16 线雷达模型；与导航模型共用车体资源 |
| 共用 AGV URDF | [robosim_agv_description/urdf/agv.urdf](../demo_containerized/images/simulation/gazebo_launch/src/robosim_agv_description/urdf/agv.urdf) | ROS 车体结构、关节与传感器 TF、RViz 模型显示 |
| OAI 主世界 | [ign_turtlebot/worlds/world_only_oai.sdf](../demo_containerized/images/simulation/gazebo_launch/src/ign_turtlebot/worlds/world_only_oai.sdf) | 世界物理/传感器系统、UE/gNB 插件及基站实例 |
| 仓库场景 | [ign_turtlebot/worlds/no_roof_small_warehouse.sdf](../demo_containerized/images/simulation/gazebo_launch/src/ign_turtlebot/worlds/no_roof_small_warehouse.sdf) | 货架、墙体、地面等布局，引用 `models/aws_robomaker_warehouse_*` 资源 |
| 基站模型 | [ign_turtlebot/models/phine_gNB/model.sdf](../demo_containerized/images/simulation/gazebo_launch/src/ign_turtlebot/models/phine_gNB/model.sdf) | 基站三维模型；无线业务插件在主世界中配置 |
| 原 TurtleBot 参考 | [ign_turtlebot/models/turtlebot3/model.sdf](../demo_containerized/images/simulation/gazebo_launch/src/ign_turtlebot/models/turtlebot3/model.sdf) / [ign_turtlebot/urdf/turtlebot3.urdf](../demo_containerized/images/simulation/gazebo_launch/src/ign_turtlebot/urdf/turtlebot3.urdf) | 保留的原机器人 SDF/URDF，按 `ROBOT_MODEL` 选择 |
| 外观网格 | [robosim_agv_description/meshes/](../demo_containerized/images/simulation/gazebo_launch/src/robosim_agv_description/meshes/) | `body.stl`、`wheel_left.stl`、`wheel_right.stl`；模型引用的必要资源 |
| 生成参数/测量资料 | [simulation_parameters.json](../demo_containerized/images/simulation/gazebo_launch/src/robosim_agv_description/config/simulation_parameters.json) / [cad_measurements.json](../demo_containerized/images/simulation/gazebo_launch/src/robosim_agv_description/config/cad_measurements.json) | 尺寸、质量、传感器安装、16 线参数及 CAD 测量来源 |
| 模型加载入口 | [ign_turtlebot/launch/gazebo_launch.launch.py](../demo_containerized/images/simulation/gazebo_launch/src/ign_turtlebot/launch/gazebo_launch.launch.py) | 选择世界和机器人 SDF，读取对应 URDF 启动 `robot_state_publisher` |

生成脚本为仓库根目录下的 [tools/agv/generate_models.py](../tools/agv/generate_models.py)。整理/迁移模型时一起保留 SDF、URDF、网格、`model.config` 和描述包文件；仓库另有 `demo/` 的原始版本，不要与当前容器化目录混用。本表只做文件定位，不需要启动或重启仿真。

## 4. 内嵌网络监视，不重启机器人

**2026-11-11 本机当前 simulation 已带内嵌插件，原 Gazebo 窗口启动后已确认加载。** 本机 `simulation:latest` 已保存同一版本的库、中文字体和默认 GUI 配置；正常启动该镜像时应直接出现按钮。其他/旧镜像或重新制作的镜像不保证包含插件，`launch.sh` / `mapping.sh` 本身仍不负责安装。

**已有“网络监视”按钮时，只启动采集：**

```bash
./tools/network_flow/start.sh --headless
```

保持采集终端运行，已有实例时不要重复启动。本次已打开标题为“RoboSim5G 网络监视采集”的终端；Ctrl+C 只停止采集。2026-11-11 核对：快照持续更新，TUN、GTP-U、UPF、RCC 观察点均可用，RCC→UE 三次 ping 全部收到回复；抓包观察器有采集丢弃，面板用于观察活动与速率，不作为精确接收率证据。

先等待原 Gazebo 的三维世界实际加载、UE/gNB 出现；只有 GUI 进程存在不代表世界已就绪。若仍在上述 UE 镜像构建阶段，先不要加开窗口。世界已就绪但没有按钮时，在项目根目录执行：

```bash
./tools/network_flow/start.sh --open-gui
./tools/network_flow/start.sh
```

第一条打开**新的 Gazebo 三维界面**连接当前 server，加载内嵌面板，不启动第二个仿真世界；已有带面板的界面时不重复打开。第二条持续采集，保持终端运行。已有采集终端正在运行时，不再执行第二条。

在 **Gazebo 窗口左上方、普通工具栏下方**点击“网络监视”展开/收起。按住按钮栏左侧 **`::` 拖动手柄**可以移动整个面板，展开、收起均可拖动；位置在本窗口内保留，重开回默认位置。展开高度随窗口调整，详细内容可滚动。收起后后台采集继续。

旧 Gazebo 窗口先保留或最小化，避免其原启动流程联动结束 server。新窗口由 GUI-only 模式创建；关闭本工具新开的窗口后，可再次用 `--open-gui` 打开。修改插件代码后也按这个顺序加载新版，不热重载整个场景。

“已部署”只表示文件已写好，不表示当前旧窗口已加载插件。容器删除重建后，`--open-gui` 会重新构建/部署入口。**不要用 Ctrl+O 重载整份 GUI 配置，本机已出现 Ogre 资源重名崩溃。**

其他方式：`./tools/network_flow/start.sh --standalone` 只显示独立监视窗口；`--install-gui` 只安装、不打开界面/采集。网络采集有单实例锁，切换采集模式先在旧终端 Ctrl+C，不删除锁文件强开。实时结果为 `demo_containerized/oai/.network_flow/live.json`，不等于正式实验归档。


**网络监视 PPT 口径（2026-11-11 核对）**：第一页展示采集位置与数据：Docker 容器状态、UE TUN 接口计数、gNB 的 GTP-U、UPF/RCC 独立 IPv4 观察点及 RTPS 明文头识别；上行指 UE→RCC，下行反向，TUN 计数覆盖其全部目的地址。第二页展示“被动采集→collector.py→live.json→C++/QML 面板”和实际 Gazebo 界面，突出双向速率、独立采集点及观测质量提示。AMF/SMF 仅状态；不将网卡计数称为 ROS 接收率、无线物理层指标或逐包完整路径证明，采集丢弃与 NAT 候选应保留说明。采集与显示默认约 1 s 汇总、500 ms 读取，两个频率不能混作数据测量精度。

**插件工作流程图（2026-11-12）**：[可编辑 PPT](figures/network_flow_pipeline_20261112/output/网络监视插件_数据采集与显示流程_可编辑.pptx) · [PNG](figures/network_flow_pipeline_20261112/output/网络监视插件_数据采集与显示流程.png) · [SVG](figures/network_flow_pipeline_20261112/output/网络监视插件_数据采集与显示流程.svg)。16:9 横向展示启动器、三个采集来源、`collector.py`、`live.json` 及 C++/QML 更新链路；虚线表示启动/部署，实线表示数据更新。文件可直接用于汇报，查看不需启动仿真。

## 5. 通信检查与正式实验

先只查状态，可重复执行：

```bash
docker exec ue_turtlebot printenv ROBOT_APP
docker exec ue_turtlebot ip -br -4 addr
```

确认 `oaitun_ue1` 地址确为 `10.0.0.2` 后，可从 RCC 快速检查：

```bash
docker exec rcc ping -n -c 3 -W 1 10.0.0.2
```

| 任务 | 怎么开始 |
|---|---|
| E1：接入、路由、双向 ping | 保持现有环境，按[实验手册](RoboSim5G_AGV换车后_5G通信验证实验与PPT提纲.md)“共同准备 → E1”执行 |
| E2：ROS 双向探针及 TUN/GTP-U 抓包 | 同手册 E2；每轮新目录、run ID，上一轮完全结束再开始下一轮 |
| E3：RCC 远程导航验证 | 先处于导航模式，再按手册 E3；不要为了取日志再次启动 Nav2 |
| E4：无线中断与恢复 | 专门的故障注入实验，按手册执行；日常建图/导航时不要顺手操作 |

正式记录放 `experiments/<会话>/`。抓包、探针、结果汇总不是一条总启动命令，按手册分终端执行，避免复用输出文件。

## 6. 怎样停止；重复执行会怎样

1. 先停车/取消导航；建图需要保留时先保存地图。
2. 键盘终端 Q 退出；网络监视终端 Ctrl+C；实验抓包按对应流程结束。
3. 结束机器人演示、保留容器与配置：

```bash
docker stop simulation ue_turtlebot rcc oai-gNB1
```

核心网和发现服务器此时仍运行。若本次连它们也不用了，再停止（本机 OAI）：

```bash
docker stop discovery-server
docker compose -f core_network_setup/oai/docker-compose.yml stop
```

下一次按第 2 节选择任务启动。`launch.sh` 使用后台容器，关闭它原来的终端不会自动停止整套环境。`kill.sh`/`compose down` 属于**删除容器、清理网络**，日常停止不需要；删除重建 simulation 后，需重新部署网络监视库与入口。

**临时离开或关机（2026-11-09 核对）：**只关闭日志终端不会停止后台构建；电脑保持开机且不休眠时可继续执行。关机/重启则会中断构建和仿真。已有 Docker 镜像、已完成的构建层通常会保留在本机磁盘，但它们是缓存，不是独立备份；当前未完成的 `RUN`（例如整批 `apt` 下载安装）下次可能重跑、重新下载，不保证断点续传。关机前有地图先保存，然后按本节停止演示及核心网，再正常关机；当前构建未完成时停止 `simulation` 会中断其构建流程。不要为关机执行 `prune`、`down --rmi` 或删除 Docker 数据目录。下次开机先按第 1 节检查容器；需要恢复导航时再按第 2 节启动，仿真状态不会自动从中断处续接。

| 重复操作 | 会不会冲突 |
|---|---|
| `docker ps`、`ip`、`mapping.sh status` | 可重复查询，不重启原应用 |
| `mapping.sh fast/precise` | 重复设置当前世界步长，保留地图；新世界需重新设置 |
| `mapping.sh perf` | 只读观察，不移动小车；无需反复开多个观察实例 |
| `launch.sh` | 配置一致时通常复用；环境变量/镜像变化可能重建，**不保证无影响，也不要多终端同时执行** |
| `mapping.sh start [ue|rcc]`、`navigation` | 会主动重启，中断当前任务；切换 SLAM 位置也会新建内存地图，原地图先保存 |
| 两个 teleop、额外手动启动 Bridge/SLAM/Nav2 | 可能争抢速度、重复发布话题或 TF；只保留一套 |
| 网络采集启动两次 | 单实例锁拒绝第二次；使用原实例或先正常退出 |
| `--open-gui` 重复执行 | 已有加载面板的 GUI 时不重复打开；不另起采集器 |
| 连续发多个导航目标 | 可能替换/抢占当前目标；按一个任务一个结果操作 |
| Gazebo 热重载完整 GUI 配置 | 已有崩溃记录，不作为添加监视面板的方法 |


## 7. 建图成果展示口径（2026-11-09 核对）

- 导航实验沿用已有结果，本次汇报聚焦新增建图功能：16 线仿真点云 → UE 点云转二维扫描 → SLAM → RCC 地图显示，以及远程手动探索、地图保存和重新加载。
- [建图验证记录](../experiments/20261104_lidar16_mapping/result.md)：212 帧匹配投影检查全部一致；整圈转向测试中已知栅格 25,661→39,455；RCC 连续观察约 240 秒；保存地图以 0.05 m/格重新加载成功。各数字来自对应测试窗口，不混作同一快照。
- PPT 可用[现有建图截图](../experiments/20261104_lidar16_mapping/rviz_mapping.png)。表述为“已实现并验证单车仿真建图基础功能”；当前为手动探索的二维栅格建图，未据此宣称自动探索、整仓库建图、实车标定或在该新地图上的导航验收完成。

- PPT 组织：第一页展示点云过滤/二维投影、UE 端 SLAM 与 RCC 交互；第二页展示地图效果、保存重载及验证指标。可补充[11 月 9 日提速结果](../experiments/20261109_mapping_speed/result.md)：物理步长 1→4 ms，同会话实时系数约 0.42→0.90，3 仿真秒前进指令的墙钟耗时 7.53→3.29 秒；仅代表本机短时低速场景，物理时间分辨率同时降低。

## 8. 多机器人研究计划（2026-11-09 核对）

后续路线见[多机器人批量仿真研究路线与 PPT 提纲](RoboSim5G_多机器人批量仿真研究路线与PPT提纲.md)：单车基线 → 双车隔离 → 配置驱动批量生成 → 多 UE 接入 → 规模实验。文档含各阶段验收条件、实验指标和 6 页 PPT 组织建议；**目前是研究计划，未完成多车运行验收**。

当前基础启动、任务使用和停止方式仍按本页第 2、3、6 节；`launch.sh`、`mapping.sh` 尚无新增多车参数，不通过重复执行单车入口添加第二台车。阅读计划无需启动、重启或重建，可重复查看；后续多车结果拟归档到 `experiments/<日期>_multirobot/`，目前未生成相关实验结果。

## 9. GitHub 项目备份

备份目标为私有仓库 **[MisingSnow/Robosim5G_research](https://github.com/MisingSnow/Robosim5G_research)**，推送远程名使用 `research`；原 `origin` 仍指向 `phinetech/RoboSim5G`。本项目使用新账号 `MisingSnow` 的登录配置，ChatGPT 连接的其他账号不等于 Git 命令当前使用的账号。

本次备份范围为代码、模型、文档、实验结果/图片，以及 `maps/` 的 YAML/PGM 地图对。原始 `.pcap/.pcapng`、Python 缓存和本地 `.env` 文件不进入 Git；Docker 镜像、容器内存状态和其他工作区目录不在这份 Git 备份内。

12 个原始抓包另存于本机 `../robosim5g_local_backups/20261109T050917Z_github/raw_captures.tar.gz`，原文件保留；[校验清单](../experiments/raw_capture_manifest.json) 记录路径、大小和 SHA-256。克隆 Git 仓库不会自动获得该抓包包，需要单独保管、复制该本地归档。

首次推送完成后，日常备份在**项目根目录、宿主机终端**执行：

```bash
git status --short
git add -A
git diff --cached --stat
git commit -m "更新 AGV 建图研究进度"
git push research main
```

`commit` 仅保存在本机，`push` 才上传；没有修改时不必重复提交。不要用 `push --force` 覆盖远端历史。若需要重新登录新账号，使用项目独立的 GitHub CLI 配置：

```bash
env -u GH_TOKEN -u GITHUB_TOKEN \
  GH_CONFIG_DIR="$HOME/.config/gh-robosim5g-research" \
  "$HOME/.local/share/robosim5g-tools/gh" auth login \
  --hostname github.com --git-protocol https --web --scopes workflow
```

在浏览器确认登录的是 **MisingSnow**，不把密码或 Token 写进仓库。项目保留 `.github/workflows/ci.yml`，因此授权需要包含 `workflow`；缺少时 GitHub 会拒绝推送该文件。账户配置与原始抓包归档都在仓库外，不会随 `git push` 上传。


## 10. VS Code 阅读 Markdown

2026-11-11 已补装 `shd101wyy.markdown-preview-enhanced` 0.8.40；原有 Markdown All in One、GitHub 预览样式和 Mermaid 预览扩展均保留，并已用 VS Code 扩展列表核对。

2026-11-11 已在 VS Code 用户设置中将 `*.md` 默认关联到 **Markdown 增强预览**，启用 `Previews Only`（仅预览），并关闭自动显示侧边预览。以后打开 Markdown 默认阅读排版结果，无需保留源码分栏；原用户设置已备份，其他设置保留。

当前已经打开的源码标签可右键选择 **重新打开编辑器的方式… → Markdown 增强预览**。偶尔编辑时，同一菜单选择 **文本编辑器**，或按 **Ctrl+Shift+P** 搜索 **MPE:在编辑器中打开当前源并关闭预览**。扩展注明切换预览模式需要重启；若尚未生效，在方便时执行 **开发人员: 重新加载窗口** 一次。

增强预览支持表格、公式和 Mermaid；确实需要分栏时，可按 **Ctrl+K，再按 V**。GitHub 样式扩展作用于 VS Code 内置预览，两套预览的样式设置分别生效。配置编辑器无需启动仿真。

细节：[建图使用](RoboSim5G_激光建图应用_使用与通信链路.md) · [16 线雷达](RoboSim5G_Helios16P点云转二维建图.md) · [网络监视](RoboSim5G_网络流量可视化插件_启动与代码讲解.md) · [C++ 插件教学](RoboSim5G_从零添加Gazebo网络监视插件_Cpp教学.md)
