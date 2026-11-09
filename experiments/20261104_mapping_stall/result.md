# 建图停止扩展：诊断、修复和回归

日期：2026-11-04。环境：AGV、Gazebo Fortress 6.18、Ignition Sensors 6.9、SLAM Toolbox 2.6.10、OAI RFsim。

## 原始问题的证据

UE 与 RCC 同时观察约 20 个现实秒：RCC 收到 11 条地图、98 条激光和 492 条里程计消息，地图时间戳持续增加，但地图内容摘要不变，已知栅格一直为 12,022。两端收到的地图摘要一致。

当前每帧 720 条雷达距离全部无效。进一步直接读取 Gazebo 原始 `/scan`，720 个值全部为 **`-inf`**，不是桥接后才发生。与此同时，UE 到 RCC 的 TUN ping 为 3 发 3 收，10 个扫描时间戳均能查到对应的 odom→base_scan TF。因此原始现象的直接原因是传感器没有产生可用测距，不能归因于 RViz 没刷新或 5G 没传到。

证据：`ue_before.json`、`rcc_before.json`、`gazebo_scan.txt`、`status_before.log`、`rviz_before.png`。

## 原因与改动

1. 雷达原点在 CAD Helios 外壳中心。对 `body.stl` 在该扫描高度进行水平射线相交检查，720 个方向都会在约 0.047 m 与本车几何相交，小于传感器最小量程 0.12 m。本机 GPU 雷达运行时出现整帧近距离无效回波；原先偶尔可见的扇形区域不能证明完整扫描正常。
2. 在配置和模型生成器中增加本车外观标志位 1、雷达掩码 4294967294，并生成配套的 SDF 1.9 model.sdf/model.config。雷达排除本车 CAD 外观，仍探测仓库；STL、GUI 外观和碰撞体保留。这是理想化的二维导航雷达，不模拟真实车体自遮挡。
3. SLAM Toolbox 2.6.10 的 `shouldProcessScan` 外层只检查平移距离，可能过滤原地转向。建图参数改为 minimum_travel_distance=0.0、minimum_time_interval=0.5，允许转向扫描进入，按仿真时间限制为最多 2 Hz；静止时也会接收有效扫描，长期不用时应先保存再结束应用。
4. `mapping.sh status` 新增实际测距健康检查；不能只看消息频率和 RViz Status=Ok。`validate_mapping.py` 新增有效距离门槛和整圈转向回归。

修改入口：

- `tools/agv/generate_models.py`
- `demo_containerized/images/simulation/gazebo_launch/src/robosim_agv_description/config/simulation_parameters.json`
- `demo_containerized/images/simulation/gazebo_launch/src/ign_turtlebot/models/agv/model.sdf` 和 `model.config`
- UE 主源目录及镜像副本中的 `params/slam_mapping.yaml`
- `demo_containerized/mapping.sh`
- `tools/agv/validate_mapping.py`
- [建图使用说明](../../docs/RoboSim5G_激光建图应用_使用与通信链路.md)

## 已通过的回归

隔离仿真中的前进、后退、左右转、停车、姿态、雷达、TF、里程计检查通过，见 `mask_smoke/runtime.json`。

真实部署修复后的 5 帧测距检查均为 **720/720 有效**，`-inf=0`、`+inf=0`，见 `status_after.log` 和 `status_recovered.log`。

最终运动回归从 RCC 发出命令：AGV 前进约 0.331 m，再原地转约 6.286 rad。转圈期间收到的 236 帧激光，每一帧都有 720 条有效测距；已知栅格从 62,144 增至 75,712，地图摘要改变。停发控制后的零速度命令约 0.846 现实秒内被 RCC 观察到。见 `final_regression.json`。首次同类回归也通过，见 `full_turn.json`。

会话恢复后连续观察 240 个现实秒：RCC 共收到 121 条地图、1,122 帧雷达、5,608 条里程计及 224 条 SLAM 位姿消息。每 5 秒记录的雷达快照均为 720 条有效距离；启动后的快照中，地图最大消息年龄 1.97 秒、雷达最大消息年龄 0.28 秒。并行 ping 120 发 120 收、丢包 0%。这证明该观察窗口内持续接收正常，不将其推广为无限期稳定性结论。见 `long_watch.json`、`long_watch_summary.json`、`long_ping.log`。

RCC 保存的地图已由隔离 ROS 域内的 Nav2 map_server 重新加载并激活：276×414 格，0.05 m/格，75,750 个已知格、1,686 个占用格、38,514 个未知格，未知区域保留。见 `map_reload_final.log`。地图和位姿在继续运行时会小幅变化，因此此处数字与运动回归结束时的快照不同。

## 额外发现的无线会话问题

首次整圈回归通过后，地图保存和 ping 失败，gNB 记录到来自 UPF 的 GTP Error Indication，指向旧 TEID。该问题与最初的整帧无效雷达是两个独立现象；失败日志保留在 `gtpu_session_error.log`、`map_save_after.log`、`map_save_local.log`、`ping_after.log`。

单车本地 OAI 的完整重启入口现先统一停止再启动 UPF、SMF、AMF，清理会话状态，然后启动新的 UE/gNB；不删除数据库或磁盘地图。`RESET_5G_SESSION=0` 可跳过三项核心网服务重启。恢复后再次执行运动回归、保存及连续接收检查。此处说明的是观察到的隧道错误与恢复措施，没有把旧会话的具体内部竞态认定为已证实。

## 地图与当前使用

用户原有局部地图已先备份为 `demo_containerized/maps/stall_before_20261104.yaml/.pgm`，同时序列化了 `.posegraph/.data`，见 `posegraph_backup.log` 中 result=0。模型重载后重新开始了建图，没有覆盖该备份。

修复后的地图通过 RCC 保存到 `demo_containerized/maps/warehouse_lidar_fixed_20261104.yaml/.pgm`，见 `map_save_final.log`。它仍是当前观测覆盖区域的地图，不代表整座仓库已探索完成。

当前已停车，保持建图运行。最终实际界面截图为 `rviz_final.png`，最终雷达状态见 `status_final.log`。镜像更新与回退标签见 `image_build.json` 和 `image_metadata_final.json`；源码静态检查与 SDF/模型清单版本一致性检查通过。

继续驾驶：

```bash
cd /home/bing6866/work/bing_work/robosim5g/demo_containerized
./mapping.sh status
./mapping.sh teleop
```

`start` 会重新开始一轮，继续当前地图时只需 `teleop`。按住 W/S 前后、A/D 转向，空格停车，Q 退出。停车后用新的名称保存，避免覆盖现有地图。

实现依据：[Gazebo 6.9 GPU 雷达](https://github.com/gazebosim/gz-sensors/blob/ignition-sensors6_6.9.0/src/GpuLidarSensor.cc)、[SDF 1.9 可见性掩码](https://github.com/gazebosim/sdformat/blob/sdf12/sdf/1.9/lidar.sdf)、[SLAM Toolbox 2.6.10 扫描门槛](https://github.com/SteveMacenski/slam_toolbox/blob/2.6.10/src/slam_toolbox_common.cpp)。本次没有重新进行 E2 式地图消息的逐包 TUN/GTP-U 关联审计。
