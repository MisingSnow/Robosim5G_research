# 网络监视插件：本轮验证记录

本目录记录 2026-11-06 的内嵌按钮与 UPF/RCC 完善验证。**后续真实运行发现：Ctrl+O 热重载完整三维配置会发生 Ogre 资源重名崩溃；这里的首次配置加载检查不覆盖热重载，不能作为其安全证据。**业务仿真容器没有因验证而启动、停止或重建。

| 文件 | 内容 |
|---|---|
| `verification.json` | 28 项单元测试、C++ 构建、真实 GUI 和启动器检查汇总 |
| `build.log` | simulation 镜像内 Qt5 / Fortress 编译输出 |
| `embedded_collapsed.png` / `embedded.png` | 同一 Gazebo MainWindow 的收起与展开截图 |
| `embedded_data_network.png` | 滚动至 UPF、RCC 详细统计区域的布局截图 |
| `gui_smoke.log` | 按钮展开、收起、滚动、隐藏期间继续刷新检查 |
| `embedded_launcher.log` | 默认内嵌启动器安装配置、停止采集检查 |
| `launcher_smoke.log` / `standalone_gui_smoke.log` | 独立窗口兼容、绑定、退出与精确清理检查 |
| `inactive_preview.png` | 独立窗口截图，UE/gNB/RCC 等业务容器停止时的状态 |
| `dn_integration.json` / `dn_integration.log` | 真实启动器、采集器与三处原始套接字的隔离集成检查 |
| `dn_isolated_snapshot.json` | 隔离测试实际输出的快照，含显式测试用途说明 |
| `gui_layout_check/` | 开发过程中独立保存的布局检查截图 |
| `attached_gui_check/` | 2026-11-07：GUI-only 连接真实现有 server、业务容器未重启、位置避让与拖动/收起检查；图片为布局测试快照 |
| `config_load_check/` | 完整默认 GUI 配置加载检查；插件由用户默认目录发现，不依赖额外 NetworkFlow 搜索路径 |

主窗口布局截图使用最小合成快照，没有加载真实三维世界，不能视为导航通信截图。DN 集成检查则在独立 Docker 网络实际收发构造的 UDP/RTPS/GTP-U 包：GTP-U 上下行各 3 包，UPF 数据侧各 3 个候选包，RCC 数据侧各 6 包（3 精确 UE 地址包 + 3 候选包）。先发 GTP-U 不会增加 DN 数字；直接 UE↔RCC 流量只增加 RCC 数字，验证三处分别计数。采集丢包均为 0，退出后自身观察器已清理。

这些记录验证监视工具，不替代 E2/E3 的真实 ROS 日志、接收率、RTT 和逐包路径证据。

阅读[快速启动说明](../../docs/RoboSim5G_网络流量可视化插件_启动与代码讲解.md)或[完整 C++ 教学](../../docs/RoboSim5G_从零添加Gazebo网络监视插件_Cpp教学.md)。
