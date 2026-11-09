# 2026-11-07 内嵌 GUI 与工具栏避让检查

- `verification.json`：31 项 Python 测试、Qt 主窗口位置/移动检查以及实际 GUI-only 客户端的验证范围。
- `business_before.json` / `business_after.json`：业务容器 ID、运行状态、启动时间一致；原 server 始终为容器内 PID 75。
- `actual_gui.log`：新的完整 Gazebo GUI 连接现有 `/world/empty`，本次未重载原 GUI。
- `toolbar_clearance.png` / `expanded_layout.png`：独立 Qt 布局测试快照，验证默认位置避开普通工具栏区域、展开/收起、移动、滚动和隐藏刷新。图中没有真实仿真世界，不作为 5G 通信证据。

实际 GUI-only 窗口按用户要求保留。更新布局时只结束了本工具创建的旧 GUI 客户端并打开新版，没有结束原 GUI、server 或业务容器。纯 offscreen 后端不能完成此截图检查，本轮通过正常 X11 Qt 窗口验证。
