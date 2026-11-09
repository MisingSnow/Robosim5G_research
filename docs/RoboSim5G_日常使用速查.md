# RoboSim5G 日常使用速查

更新/核对：2026-11-09。以后统一更新本页；原理和实验细节看文末链接。

适用本机现有镜像：**Docker 容器化、OAI 核心网、AGV、`runc` 图形运行时**。不需要每天重新构建镜像。**下面按任务选用，不要从头到尾全部执行。**

## 1. 新终端先做什么

以下命令均在**宿主机 Bash**运行，新终端先执行：

```bash
cd /home/bing6866/work/bing_work/robosim5g
export CORE_NETWORK=oai ROBOT_MODEL=agv GPU_RUNTIME=runc
docker ps --format 'table {{.Names}}\t{{.Status}}'
```

主要容器：`simulation`（Gazebo）、`ue_turtlebot`（机器人业务）、`oai-gNB1`、`oai-upf`、`rcc`（RViz）、`discovery-server`。**窗口没显示不代表容器没运行；先检查，不要反复启动。**

## 2. 启动基础环境，选择一个任务

| 你要做什么 | 在项目根目录执行 | 注意 |
|---|---|---|
| 环境未启动：基础环境＋默认地图导航 | `ROBOT_APP=navigation MAP_FILE= ./demo_containerized/launch.sh` | 总入口；只在需要启动时执行 |
| 开始一轮新的 Helios16P 建图 | `./demo_containerized/mapping.sh start` | **会重启应用和无线会话**；原内存地图先保存 |
| 切到默认地图导航 | `./demo_containerized/mapping.sh navigation` | 同样会重启；建图与导航二选一 |
| 用已保存的地图导航 | `./demo_containerized/mapping.sh navigation my_map_01` | 换成已有地图名；不带 `.yaml` |

等待 Gazebo、RViz、UE 接入和实际数据就绪；`healthy` 或脚本打印 launched 不等于端到端通信已通。UE/gNB 由原有 Gazebo 插件流程管理，不再手动启动第二套。

`mapping.sh start/navigation` 在已有应用运行时会停止 simulation、UE、RCC、gNB；本地 OAI 默认还重启 UPF/SMF/AMF 清理旧会话。**这些是开始新一轮/切换任务的命令，不是刷新命令。**

## 3. 建图、保存与导航怎么用

| 操作 | 命令/界面 |
|---|---|
| 检查建图数据 | `./demo_containerized/mapping.sh status`；看有效扫描非长期为零、点云 `height=16` |
| 明显提速：快速建图设置 | 建图就绪后 `./demo_containerized/mapping.sh fast`；当前世界物理步长改为 4 ms，不重启、不清空地图 |
| 恢复原物理设置 | `./demo_containerized/mapping.sh precise`；恢复 1 ms，不重启、不清空地图 |
| 测量是否真的变快 | `./demo_containerized/mapping.sh perf`；只读观察 15 墙钟秒，看 `real_time_factor`（1 约为实时） |
| 启动一个键盘操控终端 | `./demo_containerized/mapping.sh teleop` |
| 指定建图速度 | `./demo_containerized/mapping.sh teleop --speed 0.20 --turn 0.50`；先 Q 退出旧操控，不运行第二个实例 |
| 驱动车辆 | 鼠标点进操控终端，按住 W/S 前后、A/D 原地转向；松开约 0.6 秒后停止，空格停车，Q 退出操控 |
| 保存当前地图 | 先停车，再执行 `./demo_containerized/mapping.sh save my_map_01`；重名会拒绝，换新名字 |
| 查看已保存地图 | `ls demo_containerized/maps/*.yaml` |
| 导航定位 | 导航模式的 RViz 中按需用 **2D Pose Estimate** 对齐初始位置 |
| 发导航目标 | 用 **Nav2 Goal** 选择地图内可达位置，等当前任务结束或先取消，再发下一个 |

执行 `mapping.sh start` 后，等待 Gazebo、RViz 和建图数据就绪，在**另一个宿主机终端**进入项目根目录，先运行 `./demo_containerized/mapping.sh status`，再运行 `./demo_containerized/mapping.sh teleop`。按键在操控终端生效，只开一个操控实例。先慢速原地转一圈，再沿宽通道逐步探索，观察 RViz 中地图的已知区域扩大；当前建图由键盘手动探索，不使用 Nav2 Goal，也不自动避障。完成后空格停车、Q 退出操控，再执行保存命令；Q 仅退出键盘程序，SLAM 和仿真仍运行。不要为了继续操控再次执行 `start`。

默认前进速度已由 0.15 提高为 **0.20 m/s**，默认转速仍为 **0.35 rad/s**；`--speed` 可设 0～0.20（不含 0），`--turn` 可设 0～0.50（不含 0）。退出旧操控后重新运行 `teleop` 即生效；可用 `--speed 0.15` 恢复原速度。速度按仿真秒计算，觉得特别慢时先用 **`fast` 提高仿真推进速度**，不用再次 `start` 或重建镜像。2026-11-09 同会话实测实时系数 **0.42→0.90**；同样 3 个仿真秒的前进指令耗时 **7.53→3.29 墙钟秒**，约快 2.3 倍，见[提速验证记录](../experiments/20261109_mapping_speed/result.md)。实际效果随负载变化。

`fast/precise` 可重复设置，只适用于当前 AGV 建图，会改变物理时间分辨率，保留 16 线、10 Hz 点云配置及原有 5G 链路。设置仅作用于当前世界；新一轮 `start` 后恢复原 1 ms，需要再执行 `fast`。正式实验应记录使用的步长并保持比较条件一致。**所有额外原始点云显示都应关闭**：除了 `Helios16P Cloud (optional)`，自己添加的 `PointCloud2` 也会订阅大点云，最小化 RViz 不会停止该传输，曾导致 UE 发送缓存满和通信延迟；二维 `LaserScan` 和地图保留即可。

地图保存在 `demo_containerized/maps/名字.yaml` 和 `.pgm`，两者一起保留。新开建图不续接上一轮 SLAM；已保存栅格图用于导航。正常二维建图无需启用 RViz 的可选原始三维点云显示。

模型文件速记：**SDF 供 Gazebo 加载，定义车体物理、驱动插件和仿真雷达；URDF 供 ROS 的 `robot_state_publisher` 描述车体结构、发布关节/传感器 TF，并供 RViz 显示模型。** 当前 AGV 由 `tools/agv/generate_models.py` 根据同一份 `simulation_parameters.json` 和网格资源同时生成两种描述，并非运行时将 SDF 转成 URDF 后替换掉 SDF。修改轮距、尺寸或雷达安装位置时，应同步生成两者；仅修改 SDF 的 16 线采样参数不需要改变 URDF 的安装结构。

## 4. 内嵌网络监视，不重启机器人

当前 Gazebo 没有按钮时，在项目根目录执行：

```bash
./tools/network_flow/start.sh --open-gui
./tools/network_flow/start.sh
```

第一条打开**新的 Gazebo 三维界面**连接当前 server，加载内嵌面板，不启动第二个仿真世界；已有带面板的界面时不重复打开。第二条持续采集，保持终端运行。已有采集终端正在运行时，不再执行第二条。

在**新窗口左上方、普通工具栏下方**点击“网络监视”展开/收起。按住按钮栏左侧 **`::` 拖动手柄**可以移动整个面板，展开、收起均可拖动；位置在本窗口内保留，重开回默认位置。展开高度随窗口调整，详细内容可滚动。收起后后台采集继续。

旧 Gazebo 窗口先保留或最小化，避免其原启动流程联动结束 server。新窗口由 GUI-only 模式创建；关闭本工具新开的窗口后，可再次用 `--open-gui` 打开。修改插件代码后也按这个顺序加载新版，不热重载整个场景。

“已部署”只表示文件已写好，不表示当前旧窗口已加载插件。容器删除重建后，`--open-gui` 会重新构建/部署入口。**不要用 Ctrl+O 重载整份 GUI 配置，本机已出现 Ogre 资源重名崩溃。**

其他方式：`./tools/network_flow/start.sh --standalone` 只显示独立监视窗口；`--install-gui` 只安装、不打开界面/采集。网络采集有单实例锁，切换采集模式先在旧终端 Ctrl+C，不删除锁文件强开。实时结果为 `demo_containerized/oai/.network_flow/live.json`，不等于正式实验归档。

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

| 重复操作 | 会不会冲突 |
|---|---|
| `docker ps`、`ip`、`mapping.sh status` | 可重复查询，不重启原应用 |
| `mapping.sh fast/precise` | 重复设置当前世界步长，保留地图；新世界需重新设置 |
| `mapping.sh perf` | 只读观察，不移动小车；无需反复开多个观察实例 |
| `launch.sh` | 配置一致时通常复用；环境变量/镜像变化可能重建，**不保证无影响，也不要多终端同时执行** |
| `mapping.sh start/navigation` | 会主动重启，中断当前任务；未保存地图会丢失 |
| 两个 teleop、额外手动启动 Bridge/SLAM/Nav2 | 可能争抢速度、重复发布话题或 TF；只保留一套 |
| 网络采集启动两次 | 单实例锁拒绝第二次；使用原实例或先正常退出 |
| `--open-gui` 重复执行 | 已有加载面板的 GUI 时不重复打开；不另起采集器 |
| 连续发多个导航目标 | 可能替换/抢占当前目标；按一个任务一个结果操作 |
| Gazebo 热重载完整 GUI 配置 | 已有崩溃记录，不作为添加监视面板的方法 |


## 7. 建图成果展示口径（2026-11-07 核对）

- 导航实验沿用已有结果，本次汇报聚焦新增建图功能：16 线仿真点云 → UE 点云转二维扫描 → SLAM → RCC 地图显示，以及远程手动探索、地图保存和重新加载。
- [建图验证记录](../experiments/20261104_lidar16_mapping/result.md)：212 帧匹配投影检查全部一致；整圈转向测试中已知栅格 25,661→39,455；RCC 连续观察约 240 秒；保存地图以 0.05 m/格重新加载成功。各数字来自对应测试窗口，不混作同一快照。
- PPT 可用[现有建图截图](../experiments/20261104_lidar16_mapping/rviz_mapping.png)。表述为“已实现并验证单车仿真建图基础功能”；当前为手动探索的二维栅格建图，未据此宣称自动探索、整仓库建图、实车标定或在该新地图上的导航验收完成。

## 8. GitHub 项目备份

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

细节：[建图使用](RoboSim5G_激光建图应用_使用与通信链路.md) · [16 线雷达](RoboSim5G_Helios16P点云转二维建图.md) · [网络监视](RoboSim5G_网络流量可视化插件_启动与代码讲解.md) · [C++ 插件教学](RoboSim5G_从零添加Gazebo网络监视插件_Cpp教学.md)
