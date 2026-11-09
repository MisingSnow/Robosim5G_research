# AGV 建图显著提速验证

日期：2026-11-09。本机容器化 OAI、AGV、Gazebo Fortress、ROS 2 Humble、`GPU_RUNTIME=runc`。

## 结果

通过当前世界的物理步长设置，实现约 **2.3 倍的动作提速**。保留当前 0.20 m/s 键盘线速度上限、0.50 rad/s 转速上限，以及 16 线×1800 列、10 Hz 仿真点云配置。SLAM 和无线参数没有切换，当前世界最终保持快速设置，车辆已停车。

这次验证开始时所有仿真容器已经停止，因此重新启动了一轮建图。11 月 7 日原地图的磁盘备份 `demo_containerized/maps/before_speed_20261107.yaml/.pgm` 保留；没有宣称跨容器关闭恢复了原 SLAM 内存状态。

## 同一会话的对比

| 检查阶段 | 物理步长 | 实测实时系数 | 证据 |
|---|---:|---:|---|
| 初始设置 | 1 ms | 0.419 | [baseline.json](baseline.json) |
| 快速设置 | 4 ms | 0.900 | [fast.json](fast.json) |
| 恢复原设置 | 1 ms | 0.450 | [restored_precise.json](restored_precise.json) |
| 再次切到快速设置，最终状态 | 4 ms | 0.943 | [final_fast.json](final_fast.json) |

每段只读采样约 15 墙钟秒，实时系数按收到的 `/clock` 仿真时间增量除以墙钟时间增量计算。恢复/再次应用阶段观察到的最小仿真时钟增量分别为 0.001、0.004 秒，与实际设置一致。初次快速采样含运动和转向，其余部分采样为停车；性能会随负载变化，表中数据不代表所有场景的固定帧率。

相同的 0.10 m/s 前进指令均持续 **3.0 仿真秒**：

| 动作 | 原设置 | 快速设置 |
|---|---:|---:|
| 指令持续的墙钟时间 | **7.531 s** | **3.291 s** |
| 指令中断后观察到零速度的墙钟时间 | 0.749 s | 0.767 s |
| 停稳后总位移 | 0.325 m | 0.363 m |

指令阶段耗时缩短约 56%，约快 **2.29 倍**。证据：[baseline_motion.json](baseline_motion.json)、[fast_motion.json](fast_motion.json)。两次位移含命令中断保护触发前的运动和制动，不是严格的相同距离测试：保护使用墙钟秒，仿真推进更快时，这段时间对应的仿真运动距离也更大。不能把位移差直接归因于物理积分误差。

## 建图、传感器和通信

- 快速设置下完成约 6.286 rad 的原地整圈转向，转向过程中收到 225 帧扫描，每帧至少 466 个有效测距角度，地图继续更新。
- 快速运动/转向窗口的已知地图栅格由 30,746 增加到 38,582；RCC 能接收地图、扫描、里程计和 `map→base_footprint`，也能下发命令。上述结果均在 [fast_motion.json](fast_motion.json)。
- 连续约 60 墙钟秒观察：收到 522 帧点云和 519 帧扫描，点云始终为 16×1800，包含 −15°～+15° 的 16 个垂直角度；57 帧按同时间戳独立重算投影全部匹配。扫描最大接收间隔约 0.308 墙钟秒，只有转换器发布 `/scan`。见 [lidar16_fast.json](lidar16_fast.json)。不同观察者/窗口及 Best Effort QoS 的计数不能直接相减作为网络丢包率。
- TUN ping：**30 发/30 收，0% 丢包，RTT min/avg/max＝4.296/9.418/19.054 ms**，见 [ping_fast.log](ping_fast.log)。本轮未重新做 E2 的标记消息及 TUN/GTP-U 关联，不以 ping 替代严格消息路径归因。
- 动作结束后的 5 帧 Gazebo 车体姿态采样高度约 0.034225 m，横滚/俯仰接近零，见 [body_stability.json](body_stability.json)。这只覆盖该短时平坦场景，未做高速度、坡地或精确接触力验收。
- 从 RCC 成功保存本轮地图 `demo_containerized/maps/speed_fast_20261109.yaml/.pgm`，见 [map_save.log](map_save.log)。未据此宣称完成了新地图导航任务。

## 为什么还要关闭额外点云显示

11 月 7 日首次尝试时，RViz 除默认关闭的可选点云外，还存在一个手动添加且启用的 `PointCloud2`。提速期间出现 UE `SDU buffer full`、新观察节点收不到数据和秒级 ping 延迟。该轮未通过，不作为本次提速验收数据。原记录保存在 `../20261107_mapping_speed/`；只重开默认二维显示的 RViz 后，ping 后续样本恢复至约 8～30 ms。

11 月 9 日本次正式对比使用未启用额外点云的 RViz。加速不会提高 5G 链路容量；将大点云发往 RCC 仍可能再次拥塞。最小化窗口并不会取消 ROS 订阅，需关闭所有原始 `PointCloud2` 显示。UE 内仍处理完整三维点云并向 SLAM 供给二维扫描。

## 改动和使用方式

- `demo_containerized/mapping.sh`：新增 `fast`（4 ms）、`precise`（1 ms）、`perf`（只读采样 15 墙钟秒）。仅在 AGV 建图就绪后使用物理预设。
- `tools/agv/observe_mapping_speed.py`：只读采样仿真/墙钟时间、扫描、地图、里程计和命令，不发布速度。
- `tools/agv/validate_mapping.py`：增加指令阶段的仿真/墙钟耗时记录，保留原有运动、停车和地图检查。
- 同步更新现有日常速查及建图详细说明，没有修改导航默认世界、雷达模型、无线参数或 UE 限速。

服务调用使用 Gazebo Fortress `/world/empty/set_physics`，参数为 `max_step_size=0.004` 或 `0.001`，目标实时系数仍为 1。依据：[Gazebo 6 UpdatePhysicsParams](https://github.com/gazebosim/gz-sim/blob/ign-gazebo6/src/SimulationRunner.cc)。快速设置降低物理时间分辨率，适合本次低速平坦仓库建图，不代替高精度动力学验证。

`fast/precise` 不重启世界、SLAM 或无线会话，不清空当前地图，可重复设置。容器和当前世界销毁后设置失效；新一轮建图需重新应用 `fast`。正式实验应记录并统一物理步长，不混用本次结果与原 1 ms 条件进行无说明的对比。

操作统一维护在 [日常使用速查](../../docs/RoboSim5G_日常使用速查.md)。
