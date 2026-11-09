# AGV 激光建图应用实施与验证

日期：2026-11-04。本次在本机 AGV、OAI 核心网、RFsim 和 ROS 2 Humble 部署中验证。

## 结论

已加入 UE 端二维 SLAM、RCC 建图可视化与键盘遥控、地图持久保存，以及使用保存地图切回导航的入口。镜像已构建并启用，旧镜像有备份标签。完成验证后恢复建图模式，车辆停止；新一轮内存地图从出生点开始生成。

这是功能与连通性验证，地图仅覆盖短距离测试看到的局部区域，没有完成整座仓库建图，也没有在此局部地图上执行导航到点任务。

## 通过的检查

| 检查 | 实测结果 | 证据 |
|---|---|---|
| RCC 接收 UE 的地图、雷达、里程计与 map 位姿 | 通过；最终运动复测收到 5 条地图、42 条激光、208 条里程计样本 | `live_check_final.json` |
| RCC 遥控命令到 UE，再到 Gazebo AGV | 通过；0.10 m/s 短时指令产生约 0.335 m 位移 | `live_check_final.json` |
| 停发远程命令后的 UE 看门狗停车 | 通过；RCC 观察到零速度命令约在 0.763 墙钟秒后到达 | `live_check_final.json` |
| 运动后 SLAM 更新 | 通过；已知栅格 1,507 → 5,374，障碍栅格 12 → 63，地图摘要变化 | `live_check_final.json` |
| RCC 保存地图到宿主机 | 通过；保存 YAML 和 PGM | `map_save.log`、`demo_containerized/maps/mapping_verified_20261104.*` |
| Nav2 隔离加载保存地图 | 通过；地图服务成功 configure/activate，发布 131×189、0.05 m/格地图 | `saved_map_load_final.log` |
| 未知区域经过保存和加载后保留 | 通过；5,367 个已知格、62 个障碍格、19,392 个未知格 | `saved_map_load_final.log` |
| 切回导航后 RCC 查询生命周期 | 通过；map_server、amcl、planner_server、controller_server、bt_navigator 均为 active | `navigation_check_final/summary.json` |
| 切回导航后 RCC 接收传感器与 TF | 通过；30 秒只读检查 ready=true，收到 /scan、/odom、/clock 和 map→base_footprint | `navigation_check_final/summary.json` |
| 切换后双向 IP 连通 | 两个方向均 5 发 5 收，丢包 0%；UE→RCC 平均 RTT 12.037 ms，RCC→UE 10.466 ms | `ue_to_rcc_ping.log`、`rcc_to_ue_ping.log` |
| 最终恢复建图模式 | UE 启动 SLAM 和控制看门狗，未启动 Nav2；RCC 收到实时 131×190 地图，路由指向 oaitun_ue1 | `final_status.log`、`mapping_processes.txt`、`final_rcc.log` |
| RCC 键盘程序交互 | 已验证交互启动、停止与退出；连续停止/退出字符不会卡在输入缓冲区 | 本次交互式终端验证 |
| RViz 显示 | 实际窗口 Global Status=Ok，显示局部地图、激光和 AGV | `rviz_mapping.png` |
| 构建与静态检查 | 三个镜像构建成功；Bash/Python/YAML/XML 检查通过；UE 源目录及构建副本一致 | `image_build_final.json`、`image_build_final.log` |

运动复测的实时地图为 131×190；保存/加载检查使用较早一轮保存的 131×189 地图。两轮地图尺寸略有不同是扫描覆盖和栅格边界变化，不能把它们当成同一时刻的样本。

## 测试发现并处理的事项

1. 本机 Nav2 默认 free_thresh=0.25，PGM 未知像素 205 重载时会落入空闲阈值。保存入口现显式使用 free_thresh_default=0.196、occupied_thresh_default=0.65，并用真实 map_server 复测未知区域保留。首次诊断地图已移入 `threshold_diagnostic/`，不要用于导航。
2. 首次应用切换只重建 UE、复用运行中的 gNB 时，TUN 地址虽然存在，但双向 ping 失败，RCC 新探针收不到数据。`mapping.sh` 的 start/navigation 入口现先停止仿真、UE、RCC 和演示 gNB，再由原有插件重新建立无线会话；核心网不重启。修正后重新进行了建图运动检查、导航切换状态检查和双向 ping，均通过。首次失败记录保留在 `navigation_check_first/` 和 `navigation_probe.log`。
3. 仅向前移动约 0.34 m 得到的地图没有覆盖出生点后方；重启车辆后 Nav2 出现地图边界外提示。此地图用于验证文件接入，不代表可直接用于完整导航。实际操作应先原地缓慢转一整圈，再探索通道并覆盖出生点和导航目标区域。

## 通信证据的范围

UE 到 RCC 的策略路由使用 `oaitun_ue1`；当前两端地址分别为 10.0.0.2 和 192.168.70.151。建图沿用原来的 DDS、TUN、RFsim、gNB 和 UPF 配置，没有改为普通 Docker UDP 直连。地图接收、遥控运动、生命周期查询和双向 ping 已在实际部署中检查。

本次没有重新执行 E2 那样的目标消息关联和 TUN/GTP-U 全链路抓包，因此不能把这份功能检查表当作每个地图数据包都经过 5G 的独立抓包证明。车模描述与静态 TF 等也可能保留 simulation 的独立发布路径。

## 文件和操作入口

完整步骤和改动清单见 [激光建图应用使用说明](../../docs/RoboSim5G_激光建图应用_使用与通信链路.md)。

```bash
cd /home/bing6866/work/bing_work/robosim5g/demo_containerized
GPU_RUNTIME=runc ./mapping.sh start     # 新开一轮，已有内存地图需先保存
./mapping.sh teleop                    # 按住 W/S/A/D，空格停止，Q 退出
./mapping.sh status
./mapping.sh save warehouse_01         # 停车后保存，不能覆盖同名地图
GPU_RUNTIME=runc ./mapping.sh navigation warehouse_01
```

默认 `launch.sh` 仍进入导航；切换应用建议使用带完整会话重启流程的 `mapping.sh`。当前实现是手动探索二维激光建图；没有自动探索，也没有保存可续建的 SLAM 位姿图。本次没有实测其他核心网或 TurtleBot 的建图模式。

首次镜像更新前的备份标签见 `image_build.json`，最终增量镜像更新前的备份标签见 `image_build_final.json`。本次没有修改机器人 CAD 几何、雷达桥接话题或 5G/DDS 参数。
