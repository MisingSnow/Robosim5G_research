# 完整 GUI 配置首次加载验证

**适用范围修正（2026-11-06）：本测试不覆盖运行中完整配置热重载。真实建图现场通过 Ctrl+O 重载后发生 Ogre 渲染节点重名并崩溃，因此不能依据本目录的首次加载 PASS 推荐热重载。配置应在新的 GUI 进程启动时读取。**

本目录记录的是独立临时容器中的界面结构验证，没有启动仿真服务器、导航、建图或用户业务容器。截图中的空场景与等待流量均为预期；采集快照只含用于检查自动刷新的 `verification_tick`，不代表真实通信结果。

验证使用 `simulation:agv` 镜像，在新的临时绑定目录中提供 `/app/oai`。安装器复制完整 Gazebo 系统 GUI 模板、追加网络监视入口，并将插件部署至默认 `~/.ignition/gui/plugins`。未设置 `IGN_GUI_PLUGIN_PATH` 或 `GZ_GUI_PLUGIN_PATH`；测试程序仅像 stock Gazebo GUI 一样补充标准 Gazebo GUI 系统插件目录与 QML 导入目录。

验证入口：

```text
network_flow_gui_smoke OUTPUT.png --config=/root/.ignition/gazebo/6/gui.config
```

此模式要求显式设置 `ROBOSIM_FLOW_SMOKE_SNAPSHOT=/app/oai/.network_flow/live.json`，该路径须与完整配置中的 `snapshot_file` 一致且此前不存在；仅供隔离测试挂载使用，程序会拒绝覆盖已有快照。完整配置需要 Qt Quick 默认 OpenGL 后端，可用 `LIBGL_ALWAYS_SOFTWARE=1` 使用 Mesa 软件 OpenGL；不能使用 `QT_QUICK_BACKEND=software`，后者不支持标准场景插件需要的 framebuffer 对象。

结果：

- `app.LoadConfig()` 成功加载完整 GUI 配置，NetworkFlowPlugin 从默认用户插件目录被发现。
- 只有一个可见主窗口；按钮默认收起，点击展开，滚动可查看 UPF 与 RCC 采样卡片。
- 再次收起后，后端仍读到第二次更新的隔离快照，未进入暂停状态。
- 标准 3D 场景、Entity Tree 等原有 GUI 插件保留在同一窗口。
- `gui.log` 中 WorldControl、WorldStats 与 GuiRunner 提示来自本次未连接仿真世界的测试边界；未启动服务器来消除这些提示。

`full_config.png`、`full_config_collapsed.png`、`full_config_data_network.png` 为本次真实窗口截图；`build.log`、`gui.log`、`install.json` 分别记录编译、运行和安装结果。
