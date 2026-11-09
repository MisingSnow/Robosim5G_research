# Helios 16P 点云转二维建图：实施与验证记录

日期：2026-11-04。本机 OAI 单车仿真，Gazebo Fortress / ROS 2 Humble / SLAM Toolbox 2.6.10；`ROBOT_MODEL=agv`、`ROBOT_APP=mapping`、`GPU_RUNTIME=runc`。

## 结论

AGV 建图已切换为真实多行仿真点云输入：**16 线 GPU lidar → UE `/rslidar_points` → 官方 pointcloud_to_laserscan → `/scan` → UE SLAM → RCC 地图显示**。本次记录中的转换、整圈转向、4 分钟持续接收、地图保存/重新加载及 TUN ping 检查通过。小车在测试结束后已停车，建图应用保持运行。

本次没有连接实车。没有恢复出实车转换 launch 或真实高度标定；采用的高度过滤是当前仿真中的已测试初始值。实车资料位置及完整修改说明见 [适配说明](../../docs/RoboSim5G_Helios16P点云转二维建图.md)。

## 1. 使用的输入与配置

- 实车型号由用户确认：RS Helios 16P。
- `realAGV_file/rslidar_slam_tk/src/tracer_bringup/launch/tracer_hardware.launch.py:120` 指向车端 `rslidar_sdk/rslidar_slam_2dscan.launch.py`；该文件本体不在备份中。
- `realAGV_file/rslidar_slam_tk/src/tracer_slam/launch/slam.launch.py:99` 起的配置明确应用量程为 0.6～8 m。本次沿用此应用范围。
- 转换包：ROS 官方 Humble 分支，提交 `59bf996fb3ee7db0026a5cd3ce0d2a39d2e602ea`，2.0.1；本地仅加角度分箱索引越界保护。来源及许可证保存在包内 `UPSTREAM.md` 和 `LICENSE`。
- 仿真点云：16 行×1800 列，名义 10 Hz **仿真时间**；垂直 −15°～+15°、2° 间隔。
- 过滤坐标系 `base_scan`，高度 **−0.15～+0.35 m**，量程 **0.6～8 m**，二维输出 720 格、0.5°，无可用回波为 `+inf`。
- 当前两个高度值为仿真选择值，不是实车已标定值。雷达相对地面的当前高度使地面通常处在扫描坐标 z≈−0.28 m，故被下限滤掉。

## 2. 隔离测试：算法和失效停车

工具：[test_lidar16_projection.py](../../tools/agv/test_lidar16_projection.py)。在 `--network none`、独立 ROS 域的临时 UE 容器运行，没有向实际小车发送测试命令。

结果：[projection_guard/result.json](projection_guard/result.json)。

构造 16 行点云，前 15 行无效，最后一行放置已知点，验证：

- 所有行均被读取；每个角度取最近点。
- 地面/高点、量程外点、NaN/Inf 被排除。
- +π 边界不越界；输出 720 格，有限距离精确为 1.5、2、2 m。
- 扫描的时间戳和坐标系与点云一致。
- 有效扫描时允许转发命令；停止扫描但持续发命令时停车；新扫描恢复转发；全部无效的扫描再次触发停车。

生产配置扫描超时为 2 墙钟秒；隔离测试使用 0.5 秒缩短运行时间。命令超时仍为 0.75 墙钟秒。保护不等于自动避障。

## 3. 实际点云与二维投影：240 秒观察

工具：[validate_lidar16.py](../../tools/agv/validate_lidar16.py)，在 UE 内订阅实际数据。结果：[lidar16_live.json](lidar16_live.json)，日志：[lidar16_live.log](lidar16_live.log)。

| 检查 | 实测 |
|---|---|
| 观察时长 | 240.047 墙钟秒 |
| 观察者收到的原始点云/扫描 | 913 / 891 帧 |
| 点云形状 | 每帧 16×1800＝28,800 点 |
| 实际垂直角度 | −15、−13、…、−1、1、…、13、15°，共 16 个 |
| 独立重算投影并按相同时间戳匹配 | 212 帧全部一致，误差容限 0.2 mm + 相对误差 1e−5 |
| 采样帧中有限扫描角度 | 493～526 / 720；其余为无可用回波 |
| 首个匹配帧低于高度下限的点 | 12,811 个，被过滤 |
| 观察到的点云最大间隔 | 0.911 墙钟秒 |
| 观察到的扫描最大间隔 | 0.797 墙钟秒 |
| `/scan` 发布者 | 仅 `pointcloud_to_laserscan` |
| 点云与扫描坐标系 | 均为 `base_scan` |

匹配检查直接读取 XYZ，重新执行高度/距离过滤和每角度最近点投影，然后比较对应时间戳的 `/scan`；不是仅检查是否有消息。订阅扫描后查询的发布者详情另见 [scan_publishers.txt](scan_publishers.txt)。Discovery Server 会过滤发现信息，未订阅时的普通 CLI 图查询可能显示 Unknown topic；判断应以实际订阅及匹配端点为准。

本机负载下约收到 3.8 帧点云/墙钟秒，仿真速度约为实时的 0.4 倍；**不能把模型设置的 10 Hz 写成实测 10 Hz 墙钟帧率**。如果需要接近实时，应另行评估 GPU/渲染负载、减小原始水平采样或关闭不必要的显示，并重新验证地图质量。

## 4. RCC 控制、整圈转向和地图扩展

工具：[validate_mapping.py](../../tools/agv/validate_mapping.py)，通过 RCC 的 `/mapping/cmd_vel` 控制 AGV，最后发零速度。结果：[lidar16_motion.json](lidar16_motion.json)。

| 项目 | 实测 |
|---|---|
| 前进距离 | 0.322 m |
| 命令停止后 RCC 观察到零速度 | 0.742 墙钟秒 |
| 原地转向累计角度 | 6.285 rad，约 360.1° |
| 转向期间收到扫描 | 221 帧 |
| 转向期间每帧最少有效扫描角度 | 493 |
| 地图已知栅格 | 25,661 → 39,455 |
| 地图尺寸 | 275×288 → 275×326 |

RCC 能收到 map、scan、odom、clock 和 `map→base_footprint` 变换；移动及原地转向后地图内容均改变。此结果验证当前出生点周围及短距离运动，不代表已完成整个仓库探索。

## 5. 持续 RCC 接收与 5G 连通性

RCC 单独观察约 240 墙钟秒：[lidar16_rcc.json](lidar16_rcc.json)。

- 收到 **120 次地图、901 帧扫描、4,755 条里程计、188 条 SLAM 位姿**。
- 5 秒一次的采样记录中，稳定阶段地图最新数据年龄最大 1.53 秒，扫描最大 0.41 秒。
- 稳定阶段每组最近 10 帧扫描的对应时刻 `odom→base_scan` 变换均可用。
- TUN ping：[ping_5g.log](ping_5g.log)，**120 发/120 收、0% 丢包**，RTT min/avg/max 为 **4.510 / 9.792 / 19.035 ms**。
- UE 到 RCC 的源地址路由：`192.168.70.151 from 10.0.0.2 dev oaitun_ue1 table 9999`。完整路由、TUN 和 DDS 配置见 [ue_network.txt](ue_network.txt)。

UE 和 RCC 观察窗口起点不同，传感器 QoS 为 Best Effort，不同订阅者计数不能直接相减计算 5G 丢包率。这里报告功能连通、持续接收及 TUN ping；本次没有重新执行 E2 的标记消息/TUN/GTP-U 关联实验，不能仅凭本记录将每一条 ROS 消息作严格用户面路径归因。DDS 与无线参数未改动，原 E2 方法仍可复用。

## 6. 保存地图与重新加载

测试前的地图已备份为 `demo_containerized/maps/before_lidar16_20261104.yaml/.pgm`，见 [map_backup.log](map_backup.log)。

从 RCC 执行 `./mapping.sh save helios16p_20261104`，保存当前 5G 接收的栅格地图：[map_save.log](map_save.log)。文件：

- [helios16p_20261104.yaml](../../demo_containerized/maps/helios16p_20261104.yaml)
- [helios16p_20261104.pgm](../../demo_containerized/maps/helios16p_20261104.pgm)

在无网络的独立 ROS 域使用 Nav2 map_server 加载，生命周期激活成功：[map_reload.log](map_reload.log)。地图为 275×326、0.05 m 分辨率，39,554 个已知栅格、1,084 个占用栅格、50,096 个未知栅格，未知区域保留。

这是栅格地图加载检查，没有据此声称已在新地图完成 Nav2 导航任务。完整仓库导航仍应先充分探索、保存，切换导航后再验证定位与路径。

RViz 实际窗口截图：[rviz_mapping.png](rviz_mapping.png)，Global Status 为 Ok，显示更新后的地图与扫描，三维点云显示保持关闭。

## 7. 构建、限制与本次异常

- 初次构建期间宿主机发生重启，仿真及核心网容器同时退出 255；未确认重启原因，不能认定为某个进程 OOM。源码和已保存地图保留，之后恢复服务。
- 后续构建限制 C++ 并行度为 2、colcon 顺序编译，构建成功：[image_build_final.json](image_build_final.json)、[image_build_final.log](image_build_final.log)。旧镜像备份标签记录在 JSON 中。
- Gazebo 的原有 UE 插件启动时还会使用完整 Dockerfile 构建 UE；本次该构建也成功。最终运行镜像以实际容器为准，缓存构建标签和运行镜像可能因该原有机制不同。
- 静态检查：[static_checks.json](static_checks.json)，9 个 Python 文件解析、SDF/XML、UE 两处源码镜像一致；`bash -n` 与 `git diff --check` 通过。
- 保留 CAD、底盘驱动及雷达外参。虚拟雷达排除本车 CAD 遮挡，未模拟硬件数据包、逐线标定、逐点时间、运动去畸变、双回波和真实强度。这些限制见适配说明。
- 低速、平坦仓库和本次时段内检查通过；真实坡地、不同安装姿态、远程高负载或真实无线丢包条件需要另行验证。

继续操作：

```bash
cd /home/bing6866/work/bing_work/robosim5g/demo_containerized
./mapping.sh status
./mapping.sh teleop
# 完成探索并停车后，换一个新名称保存
./mapping.sh save helios_map_02
```
