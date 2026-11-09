# RoboSim5G：从零认识并添加 Gazebo 网络监视插件——C++ 实战教学

本文面向正在学习 C++、已经能够运行 RoboSim5G 导航或建图实验的你。学习对象是项目实际使用的 `NetworkFlowPlugin`，而不是一个与项目无关的示例窗口。

你可以把本文当成一条学习路线：先运行和观察，再读懂一条完整的数据链，最后自己完成小改动。第一次阅读不需要同时掌握所有语法。

项目根目录为：

```text
/home/bing6866/work/bing_work/robosim5g
```

本文中的相对路径都从这个目录开始。示例针对本项目的 **Gazebo Fortress / ignition-gui6 / Qt5 / C++17** 环境。Qt6 或其他 Gazebo 大版本的命令、命名和二进制接口可能不同，学习时先保持当前环境一致。

---

## 1. 这个项目对学习 C++ 有没有帮助？

**有，而且很适合作为你从“会写一些语法”走向“能理解一个实际程序”的项目。** 你已经熟悉 UE、gNB、UPF、RCC 和抓包实验，这些背景可以让你把精力用于理解程序怎样组织，而不用同时学习一个陌生业务。

这个插件会把你学过但可能比较分散的知识串起来：

```text
类与对象 → 继承 → 框架回调 → 文件读取 → JSON 数据
       → 事件与定时器 → Qt 属性通知 → QML 界面
       → 编译、动态库、部署与调试
```

不过，“复制代码后成功显示一个窗口”和“掌握 C++”之间还有距离。判断自己是否学会，要看你能否解释：数据存在哪里、谁调用哪个函数、对象什么时候销毁、界面为什么更新、出错时应该检查哪一层。

这个项目特别能练习的内容是：类的接口设计、对象生命周期、Qt 事件驱动、CMake 构建，以及跨文件追踪数据。它暂时不会覆盖算法复杂度、模板元编程、复杂并发、高性能网络服务等全部 C++ 主题。先把这一条完整链路学扎实，再扩展更合适。

## 2. 先建立正确认识：插件不等于一个独立程序

### 2.1 普通程序从 `main()` 开始

一个简单的 C++ 可执行程序通常由自己提供入口：

```cpp
int main() {
  // 创建对象，启动工作。
}
```

操作系统启动它，它决定后续做什么。

### 2.2 GUI 插件由 Gazebo 创建和调用

本插件编译出的主要产物是：

```text
libNetworkFlowPlugin.so
```

`.so` 是 Linux 共享库。它不是要你直接双击运行的程序，也不需要在自己的 `.cc` 中再写 `main()`。运行入口属于 Gazebo GUI：

```text
Gazebo GUI 启动
    ↓
寻找共享库，读取插件注册信息
    ↓
创建 NetworkFlowPlugin 对象，执行构造函数
    ↓
调用 LoadConfig()，加载 QML 界面
    ↓
事件循环运行：定时刷新、处理按钮、重绘
    ↓
关闭插件或宿主 GUI，销毁对象
```

Gazebo GUI 插件用 QML 描述界面、用 C++ 实现行为，并以共享库形式加载；插件搜索路径由 GUI 进程决定。[Gazebo GUI 6 插件文档](https://gazebosim.org/api/gui/6/plugins.html)

### 2.3 “独立窗口”和“内嵌”是同一个插件的两种承载方式

- 独立窗口：另一个 Gazebo GUI 进程加载这份插件，只显示监视界面，不启动第二个仿真世界。
- 内嵌：现有 Gazebo GUI 进程加载同一份插件，按钮和面板属于这个窗口。

共享库仍然是同一套 C++/QML 实现。改变的是谁加载它、界面放在哪里，以及展开/收起的布局。

注意一个容易混淆的地方：Gazebo 还有修改仿真行为的 **系统插件**。本教程讨论的是 **GUI 插件**。网络监视面板不负责推进物理仿真，也不通过 GUI 定时器执行机器人运动控制。

## 3. 整个插件实际上做了什么

插件采用“采集与显示分开”的结构：

```text
宿主机上的启动器 launch.py
  ├─ 编译、部署 C++ / QML 插件
  ├─ 启动后台 collector.py
  │     ├─ 读取 Docker 容器状态
  │     ├─ 读取 UE TUN 接口累计计数
  │     └─ 管理被动观察器，收集目标链路上下行计数
  │                ↓
  │       定期写入 live.json
  │                ↓
  └─ Gazebo GUI 中的 NetworkFlowPlugin
        ├─ C++：QTimer 定期读取、校验 JSON
        ├─ C++：更新属性，发送变化通知
        └─ QML：重新计算文字、颜色、连线、统计面板
```

这里的 JSON 文件像一个“交接单”。采集程序负责写，界面负责读。界面不需要每次自己执行 Docker 命令，也不需要把抓包逻辑塞进按钮回调。

**采集程序在宿主机，C++ 插件在 simulation 容器内的 GUI 进程。** 它们通过项目已有的目录绑定看到同一份文件，不需要把两个程序放进一个进程。

### 3.1 你应该怎样理解拓扑上的亮灯

一个网元可以同时有三种不同的状态：

1. 容器状态：进程运行环境是否存在、是否在运行。
2. 观察点状态：能否读取这个位置的数据，采集结果是否新鲜。
3. 流量活动：本采样时间段内，是否观察到匹配条件的数据。

这三种状态不能合并成一个“网络正常”布尔值。例如，UPF 容器运行，但抓包观察器失效，应该显示“运行中、采集不可用”；不能显示“流量为零，所以链路断了”。

TUN、GTP-U、UPF/RCC 数据网络侧是不同的观察位置。亮线表示对应位置观测到活动，不表示插件知道每一条 ROS 消息正在某个网元内部排队。

## 4. 文件地图：先知道去哪找什么

| 文件 | 负责的事情 | 学习重点 |
|---|---|---|
| `phine-plugins/src/phine_plugins/src/NetworkFlowPlugin.hh` | 插件类的声明，对外属性和方法 | 类、继承、访问控制、Qt 属性 |
| 同目录 `NetworkFlowPlugin.cc` | 类的具体实现，定时读取 JSON | 生命周期、文件、错误处理、信号槽 |
| 同目录 `NetworkFlowPlugin.qml` | 面板布局、按钮、统计、数据绑定 | 界面是怎样由数据驱动的 |
| 同目录 `FlowNode.qml` | 一个可复用网元卡片 | 组件及参数 |
| 同目录 `FlowLink.qml` | 一段可复用上下行连线 | 属性、条件显示、颜色 |
| 同目录 `NetworkFlowPlugin.qrc` | 把 QML 放进共享库 | Qt 资源路径 |
| `phine-plugins/network_flow/CMakeLists.txt` | 本插件的轻量构建入口 | 编译目标、依赖、MOC、资源 |
| `phine-plugins/src/phine_plugins/CMakeLists.txt` | 原插件包的整体构建入口 | 与已有插件一起构建和安装 |
| `tools/network_flow/capture_worker.py` | 被动抓包、包头识别、方向计数 | 数据从哪里来、筛选口径 |
| `tools/network_flow/ip_capture_worker.py` | UPF、RCC 两个数据网络侧的独立 IPv4 观察器 | 精确地址匹配与 NAT 候选的区别 |
| `tools/network_flow/collector.py` | 汇总快照、计算速率、处理重启 | 时间差、计数器重置、状态 |
| `tools/network_flow/launch.py` | 编译、部署、启动、退出清理 | 程序生命周期与容器路径 |
| `tools/network_flow/gui_config.py` | 部署主窗口入口，保留已有 GUI 配置 | 默认搜索路径、配置备份、幂等修改 |
| `tools/network_flow/start.sh` | 方便用户调用的入口 | 它最终转交给 Python 启动器 |
| `tools/network_flow/test_collector.py` | 统计与协议识别测试 | 输入边界与正确性 |
| `phine-plugins/network_flow/gui_smoke.cc` | 验证插件真实加载和绑定 | 界面集成验证 |

建议第一次按 `.hh → .cc → .qml → CMakeLists.txt → launch.py → collector.py` 的顺序阅读。协议解析器可以稍后读，不必一开始同时看懂 Ethernet、IP、UDP、GTP 和 RTPS 的全部字段。

## 5. 读懂头文件：类是插件的“接口说明书”

以下片段来自 `NetworkFlowPlugin.hh`，省略了与本节无关的属性：

```cpp
namespace phine_plugins {

class NetworkFlowPlugin : public ignition::gui::Plugin {
  Q_OBJECT
  Q_PROPERTY(QVariantMap snapshot READ snapshot NOTIFY snapshotChanged)

 public:
  NetworkFlowPlugin();
  ~NetworkFlowPlugin() override = default;
  void LoadConfig(const tinyxml2::XMLElement *element) override;
  QVariantMap snapshot() const { return data_; }

 public slots:
  void refresh();
  void togglePause();

 signals:
  void snapshotChanged();

 private:
  QTimer timer_;
  QVariantMap data_;
};

}
```

### 5.1 `namespace phine_plugins` 是什么

命名空间把本项目的类放在一个名字范围内，降低与其他插件重名的可能。因此类的完整名字是：

```cpp
phine_plugins::NetworkFlowPlugin
```

`::` 是作用域解析运算符。它也会出现在 `NetworkFlowPlugin::refresh()` 中，表示“这个函数属于这个类”。

### 5.2 `class ... : public ...` 是继承

```cpp
class NetworkFlowPlugin : public ignition::gui::Plugin
```

读作：“`NetworkFlowPlugin` 是一种 Gazebo GUI `Plugin`。”

基类提供插件所需的通用能力；派生类补充网络监视的行为。`public` 继承使框架可以通过基类接口使用本插件。

这不是把基类代码复制过来，而是让新类符合框架已经约定的接口。框架通过基类指针调用虚函数时，可以进入派生类的实现，这就是运行时多态的一种使用方式。

### 5.3 `public`、`private` 各管什么

- `public`：外部使用者或框架可以调用的接口，例如读取快照、加载配置。
- `private`：类内部维护的状态，例如计时器、当前数据、暂停标记。
- `public slots`：既是公开成员函数，也进入 Qt 元对象系统，供信号槽或 QML 调用。
- `signals`：用于声明“发生了什么变化”的通知，由 Qt 的 MOC 生成相关支持代码。

不要为了方便把 `data_` 全部改成 `public`，让任意地方直接写。通过明确的方法修改数据，更容易保证更新后一定发送通知。

### 5.4 声明与定义为什么分开

头文件中：

```cpp
void refresh();
```

告诉编译器有这么一个成员函数。

实现文件中：

```cpp
void NetworkFlowPlugin::refresh() {
  // 读取文件，解析快照，发送通知。
}
```

给出它实际做的事情。`.hh` 和 `.cc` 是本项目的命名习惯；你还会见到 `.h`、`.hpp`、`.cpp`，重点是声明与实现的职责。

### 5.5 `override` 为什么很值得使用

```cpp
void LoadConfig(const tinyxml2::XMLElement *element) override;
```

`override` 要求编译器确认：基类中确实有一个可被重写、且签名匹配的虚函数。如果参数写错或函数名拼错，编译器会指出错误，而不是悄悄新增一个 Gazebo 永远不会调用的普通成员函数。

`LoadConfig()` 的调用者是 Gazebo。你没有在 `main()` 中显式调用它，并不表示它不会运行。

### 5.6 `const`、指针和引用，结合实际代码理解

```cpp
QVariantMap snapshot() const { return data_; }
```

末尾的 `const` 表示这个成员函数不能直接修改普通成员变量。它表达“这是读取操作”。返回值是一个 `QVariantMap` 值；Qt 的隐式共享机制可以减少无必要的立即深拷贝，但不要据此误认为它返回的是 `data_` 的引用。

```cpp
void LoadConfig(const tinyxml2::XMLElement *element)
```

这里 `element` 是指针，可以是空指针。`const` 修饰它指向的 XML 元素，表示本函数通过这个指针只读取元素。它不表示 `element` 变量本身一定不能改指向。代码先判断 `if (element)`，再读取子元素，是为了避免解引用空指针。

```cpp
if (auto *app = ignition::gui::App()) {
  app->Engine()->rootContext()->setContextProperty("FlowBackend", this);
}
```

- `auto *app`：由初始化表达式推断指针类型。
- `app->...`：通过指针访问对象成员。
- `this`：当前插件对象的指针。
- `&timer_`：取成员对象的地址，得到指针。
- `&QTimer::timeout`：成员函数指针，供类型安全的 `connect` 使用；它和变量取地址的形式相似，但含义不同。

当前核心接口没有为了演示而强行加入引用参数。学习引用时，可以对照 `const QString &`：它通常表示“借用已有字符串并且不通过此参数修改”，与值传递、允许为空的指针是不同选择。不要看到大型类型就不加判断地全部改成引用返回，引用还涉及被引用对象能活多久。

## 6. 构造、析构与 RAII：对象活多久，资源就管多久

### 6.1 构造函数做初始化

```cpp
NetworkFlowPlugin::NetworkFlowPlugin() {
  // 注册给 QML，设置路径和字体，连接定时器。
}
```

它在对象创建时执行一次。此时基类和成员对象已经先完成构造。即使函数体里没有写 `timer_ = ...`，`QTimer timer_;` 这个成员也已经存在。

这些声明：

```cpp
QString message_{"等待采集文件"};
bool fresh_{false};
bool paused_{false};
```

是类内成员初始化。你可以在一个位置看出它们的初始状态，不必猜未赋值的布尔变量会是什么。

### 6.2 默认析构函数并不是“不释放资源”

```cpp
~NetworkFlowPlugin() override = default;
```

插件被销毁时，编译器生成的析构过程会销毁成员对象，再销毁基类部分。`QString`、`QVariantMap`、`QTimer` 都会执行自己的析构逻辑。Qt 对象销毁时也会处理其关联连接。

`timer_` 是直接成员，没有 `new QTimer`，因此不应该再手动 `delete &timer_`。默认析构适用于当前成员，不意味着未来增加外部进程、线程或系统资源后永远无需额外清理。

### 6.3 `QFile file(path_)` 是 RAII 的实际例子

刷新函数中有：

```cpp
QFile file(path_);
if (!file.open(QIODevice::ReadOnly)) {
  message_ = "尚未收到采集结果：" + file.errorString();
}
```

`file` 是局部对象。函数返回后它自动销毁，打开过的文件由对象负责关闭。这种“资源跟随对象生命周期”的做法称为 RAII。你不需要在每个错误分支分别写一遍关闭文件。

RAII 并不是只指智能指针。栈上文件对象、锁对象、直接成员，都能体现这种思想。

### 6.4 QObject 父子关系和 C++ 成员生命周期要区分

Qt 常见的另一种写法是 `new QTimer(this)`：计时器是堆对象，父对象销毁时负责清理子对象。当前插件用的是 `QTimer timer_;` 直接成员，采用 C++ 成员生命周期管理，同样可以正确清理。[Qt5：对象树与所有权](https://doc.qt.io/archives/qt-5.15/objecttrees.html)

`setContextProperty("FlowBackend", this)` 的作用是让 QML 找到这个对象；不要把它理解为“QML 已经接管插件所有权”。插件对象仍由 Gazebo 插件框架管理。也不要在 QML 按钮中尝试删除它。

初学阶段可以记一个原则：**每个对象和资源都要知道由谁拥有、由谁清理；看到指针，先问它是借用还是拥有。**

## 7. Qt 属性、信号、槽：C++ 如何通知界面

### 7.1 `Q_OBJECT` 不是普通字段

`Q_OBJECT` 使这个类参与 Qt 元对象系统，用于信号槽、属性、运行时类型信息等。编译时由 Qt 的 MOC 工具生成配套代码。

它不表示每次启动都会“动态生成 C++ 源码”。生成阶段在构建过程中。

### 7.2 把一行 `Q_PROPERTY` 拆开读

```cpp
Q_PROPERTY(QVariantMap snapshot READ snapshot NOTIFY snapshotChanged)
```

| 部分 | 本项目中的含义 |
|---|---|
| `QVariantMap` | 属性的数据类型 |
| 第一个 `snapshot` | QML 看到的属性名 |
| `READ snapshot` | 读取属性时调用 C++ 的 `snapshot()` |
| `NOTIFY snapshotChanged` | 这个信号发出时，依赖该属性的绑定需要重新求值 |

没有 `WRITE`，所以这个属性不提供直接赋值接口给 QML。QML 读数据，C++ 更新内部状态。

这套属性与方法暴露机制是 Qt 官方支持的 C++/QML 桥接方式；公开槽函数也可以由 QML 调用。[Qt5：向 QML 暴露 C++ 属性和方法](https://doc.qt.io/archives/qt-5.15/qtqml-cppintegration-exposecppattributes.html)

### 7.3 为什么写了 `data_`，界面还需要信号

```cpp
data_ = object.toVariantMap();
emit snapshotChanged();
```

第一行改变 C++ 对象里的数据。第二行告诉 Qt：“这个属性对应的值已经更新，请让依赖它的界面重新计算。”

如果只有第一行，QML 不会因为普通 C++ 成员赋值就自动知道发生了变化。忘记 `NOTIFY` 或漏发信号，是“后台数据变了，界面还停留在旧值”的常见原因。

这里统一替换整个快照并发送一次通知；它没有针对每个 JSON 内层键分别定义 C++ 属性。

### 7.4 `signals` 不是让你自己写实现的普通函数

```cpp
signals:
  void snapshotChanged();
```

代码通过 `emit snapshotChanged();` 发出通知。对应支持由 MOC 生成，不要再自行添加一个重复实现。

信号槽描述对象之间的事件连接，不必等同于线程。这个插件中的定时器与刷新函数在同一 GUI 线程，通常会直接处理该连接。[Qt5：信号与槽](https://doc.qt.io/archives/qt-5.15/signalsandslots.html)

### 7.5 看懂 `connect` 这条线

```cpp
timer_.setInterval(500);
connect(&timer_, &QTimer::timeout,
        this, &NetworkFlowPlugin::refresh);
```

从左到右读：

1. 发送者是 `timer_`。
2. 它发出的信号是 `QTimer::timeout`。
3. 接收对象是当前插件 `this`。
4. 接收到信号后执行 `NetworkFlowPlugin::refresh()`。

`setInterval(500)` 的单位是毫秒；它只设定间隔，不会马上开始。真正启动在 `LoadConfig()` 中的 `timer_.start()`。

### 7.6 按钮如何反向调用 C++

暂停按钮的真实绑定为：

```qml
Button {
    text: FlowBackend.paused ? "继续画面" : "暂停画面"
    onClicked: FlowBackend.togglePause()
}
```

对应的 C++ 槽函数：

```cpp
void NetworkFlowPlugin::togglePause() {
  paused_ = !paused_;
  if (paused_) {
    fresh_ = false;
    message_ = "画面已暂停；后台仍在采集";
    emit snapshotChanged();
  } else {
    refresh();
  }
  emit pausedChanged();
}
```

逐行理解：

1. 取反暂停标记。
2. 进入暂停时，将显示标记为非实时，并修改提示。
3. 通知使用 `snapshot/fresh/message` 的界面。
4. 恢复时马上读取最新快照。
5. 发出 `pausedChanged()`，按钮文字根据 `paused` 重新计算。

它没有向采集进程发送停止指令，因此暂停的是画面。恢复后会跳到最新状态，不会回放中间所有快照。

`Q_INVOKABLE` 是另一种让方法进入元对象系统、供 QML 调用的标记。本插件已经将按钮操作声明为公开槽，所以无需同时再给它们添加 `Q_INVOKABLE`。它们都不是自动创建线程的指令。

### 7.7 新增的“网络监视”按钮，完整经过了哪些 C++ 接口

此次新增展开状态，对应头文件中的：

```cpp
Q_PROPERTY(bool panelExpanded READ panelExpanded NOTIFY panelExpandedChanged)
Q_PROPERTY(bool embedded READ embedded CONSTANT)
```

相关成员和函数分布在类中：

```cpp
bool panelExpanded() const { return panelExpanded_; }
bool embedded() const { return embedded_; }
// public slots:
void togglePanel();
// signals:
void panelExpandedChanged();
// private:
bool panelExpanded_{true};
bool embedded_{false};
void resizePanel();
```

这里为教学摘录了不同区域，源码中的 `public slots`、`signals`、`private` 是实际访问区段，不是注释。

`embedded` 使用 `CONSTANT`，表示对象构造完成后，这个属性保持不变，不需要变化通知。它说明本实例的承载方式；不是每次点击按钮就切换窗口模式。

构造时判断当前 GUI 是否有主窗口：

```cpp
embedded_ = app->findChild<ignition::gui::MainWindow *>() != nullptr;
panelExpanded_ = !embedded_;
```

于是主窗口内默认收起，独立窗口默认展开。`!= nullptr` 把“找到/未找到对象指针”转换为明确的布尔判断。

用户点击后执行：

```cpp
void NetworkFlowPlugin::togglePanel() {
  panelExpanded_ = !panelExpanded_;
  emit panelExpandedChanged();
  resizePanel();
}
```

第一行改数据，第二行通知界面，第三行调整插件卡片的实际尺寸。它没有修改 `paused_`，也没有停止 `timer_` 或观察器。因此：

| 操作 | 界面详细内容 | GUI 读取快照 | 后台采集 |
|---|---|---|---|
| 展开 | 可见 | 继续 | 继续 |
| 收起 | 隐藏，只保留按钮栏 | 继续 | 继续 |
| 暂停画面 | 保留最后显示 | 暂停更新数据 | 继续 |
| 退出启动器 | 插件可能仍留在已有 Gazebo 内 | 读到停止/过期状态 | 停止并清理观察器 |

QML 的对应实现很短：

```qml
Button {
    text: FlowBackend.panelExpanded ? "收起网络监视" : "网络监视"
    onClicked: FlowBackend.togglePanel()
}

ScrollView {
    visible: FlowBackend.panelExpanded
    // 详细拓扑与统计内容。
}
```

只切换 `visible` 不会销毁插件，也没有重新启动采集器。将“显示开关”和“工作进程开关”分开，才能在看三维场景时收起面板，又不丢失后台观察。

## 8. 为什么必须理解事件循环

界面进程需要反复处理这些事件：

```text
鼠标点击 → 按钮回调
定时器到期 → refresh()
窗口变化 → 布局和重绘
输入事件 → 场景操作
```

`QTimer` 依赖事件循环调度，并不是创建了一个“专用计时线程”。如果你在 GUI 线程中执行一个长循环或等待耗时命令，按钮、动画、三维场景响应都可能一起卡住。[Qt5：QTimer](https://doc.qt.io/archives/qt-5.15/qtimer.html)

下面这种做法不适合放进本插件的 `refresh()`：

```text
循环等待抓到下一个网络包
等待一个 Docker 命令无期限返回
在 UI 回调中 sleep 数秒
每帧启动 tcpdump 后等待它结束
```

当前设计把这些工作交给独立采集进程。C++ 每 500 毫秒读取小快照，快照超过 256 KiB 时拒绝读取，避免错误文件拖累界面。它仍是同步文件读取，所以目录应保持本项目的本地绑定目录；不要随意改成响应缓慢的远程文件系统。

定时器的 500 毫秒也不是精密实验时钟。GUI 忙时回调可能延迟。正式网络测量使用采集时间戳和实际时间差，不靠“定时器触发了多少次”计算速率。

### 8.1 `singleShot(0, ...)`：等框架布局完成再调整卡片

内嵌实现中还有另一个定时器用法：

```cpp
QTimer::singleShot(0, this, [this]() {
  if (!embedded_) return;
  auto *card = CardItem();
  if (!card) return;
  card->setProperty("state", "floating");
  card->setProperty("showTitleBar", false);
  card->setProperty("resizable", false);
  // 设置位置、连接窗口大小变化，再调用 resizePanel()。
});
```

这不是每 0 毫秒无限循环。`singleShot` 只安排执行一次；0 表示交给事件循环尽快处理。当前场景中，Gazebo 在 `LoadConfig()` 后还要把卡片挂到主窗口，插件把布局调整推迟，避免过早设置后被框架覆盖。

`[this]() { ... }` 是 lambda 表达式：

- `[this]` 捕获当前对象指针，让回调能够访问成员。
- `()` 是参数列表，这里无参数。
- `{ ... }` 是稍后执行的代码。
- 外面的 `this` 参数是 Qt 回调的上下文对象；对象失效后，Qt 不再执行这个上下文对应的回调。

`CardItem()` 返回的卡片由 Gazebo/Qt 管理，当前代码借用指针修改属性，没有取得所有权，不应自行 `delete card`。

`resizePanel()` 使用父项可用大小和 `std::min/std::max` 限制面板尺寸。这些是普通 C++ 标准库算法，不是 Qt 专属语法。卡片改成浮动覆盖层，可以在收起时留下小按钮，避免持续把三维视图切成一块很窄的区域。

## 9. 从 JSON 到亮线：跟踪一条完整数据链

### 9.1 采集器先区分累计值和速率

假设某个方向的累计包数由 1000 增加到 1024，两次实际采样相隔 1.2 秒：

```text
速率 = (1024 - 1000) / 1.2 = 20 包/秒
```

不能因为“计划每秒采一次”就直接认为速率是 24 包/秒。命令执行和调度有延迟，必须使用实际经过时间。容器重建、接口重建或计数清零时，也需要重新建立基准，不能得到负流量。

采集器完成这些工作后写出 JSON。示意结构如下；数值只是帮助读结构，不是实验测量结果：

```json
{
  "schema_version": 1,
  "time": 1793952000.0,
  "collector_running": true,
  "nodes": {
    "ue": {"name": "ue_turtlebot", "running": true}
  },
  "tun": {
    "available": true,
    "rates": {"up_packets": 20.0}
  }
}
```

程序写临时文件后再替换正式文件，减少 GUI 恰好读到半份 JSON 的可能。`live.json` 是实时状态，不是 E2 正式实验的 CSV 或 pcap 归档。

### 9.2 C++ 读取并校验文件

实际代码中的关键部分是：

```cpp
QJsonParseError error;
const auto document = QJsonDocument::fromJson(file.readAll(), &error);
const auto object = document.object();
```

- `file.readAll()` 读取文件字节。
- `QJsonDocument::fromJson()` 解析 JSON 文档。
- `&error` 把错误对象的地址传进去，由函数填写错误信息。
- `document.object()` 获取 JSON 顶层对象。
- `const auto` 让编译器推断类型，并禁止后续直接改写该局部变量。

随后检查解析错误、文档类型与 `schema_version`。格式不对时，界面报告错误并保留上一份数据，且将其标记为非实时；不会制造一份全部为零的“正常数据”。

### 9.3 “文件存在”不等于“数据仍然有效”

新鲜度计算的关键代码为：

```cpp
const double timestamp = object.value("time").toDouble();
const double age = QDateTime::currentMSecsSinceEpoch() / 1000.0 - timestamp;
data_ = object.toVariantMap();
fresh_ = std::isfinite(timestamp) && timestamp > 0 && age >= -5 && age < 6 &&
         object.value("collector_running").toBool();
```

`/ 1000.0` 将毫秒转换为秒，同时让运算采用浮点数。`std::isfinite` 排除无穷大和 NaN。这个判断允许小范围时钟偏差，并要求快照没有过期、采集程序仍报告运行。

因此，采集器退出后，磁盘上即使还留着一份 `running=true` 的旧节点状态，插件也不会让它永久保持实时绿灯。

### 9.4 `QVariantMap` 是这条桥上的数据容器

`QVariantMap` 可以理解为“字符串键 → 可容纳多种 Qt 值的映射”。嵌套 JSON 对象能转换成映射，便于 QML 用属性式语法读取。

它适合这个初版，因为采集快照的字段比较灵活。代价是字段名拼错往往不能在 C++ 编译期发现，QML 可能得到 `undefined`。因此 QML 会为不存在的字段提供空对象和占位文本。

以后如果数据规模更大、接口更稳定，可以考虑更明确的类型或模型；当前先学会这条简单、可追踪的数据链。

### 9.5 C++ 对象怎样变成 `FlowBackend`

构造函数中：

```cpp
app->Engine()->rootContext()->setContextProperty("FlowBackend", this);
```

它把当前对象注册成这个 QML 上下文中的 `FlowBackend`。于是 QML 能读取 `FlowBackend.snapshot`，也能调用公开槽函数。

使用与 QML 文件不同的名字，避免把后端对象与 `NetworkFlowPlugin.qml` 对应的 QML 类型混淆。这个实现按每个 GUI 进程一个监视插件实例设计；不要在同一窗口反复加载多个实例来监视不同环境，否则根上下文同名属性会冲突。多实例支持需要进一步隔离上下文。

### 9.6 QML 绑定怎样逐层读到速率

实际 QML 中：

```qml
property var s: FlowBackend.snapshot
property bool live: FlowBackend.fresh
property var tun: s.tun || ({})
property var tunRates: tun.rates || ({})

function active(value) {
    return live && value !== undefined && value > 0;
}
```

- `s` 绑定整个快照。
- `live` 绑定新鲜度。
- `|| ({})` 在字段不存在时提供空对象，避免继续取内层属性时出错。
- `active()` 要求数据新鲜，并且速率大于零。

连线中再使用：

```qml
upActive: root.active(root.tunRates.up_packets)
```

共享组件 `FlowLink.qml` 根据 `upActive` 改变颜色和线宽。

完整顺序是：

```text
实际包/计数 → collector 更新数值 → live.json 被替换
 → QTimer timeout → C++ refresh()
 → data_ 被更新 → emit snapshotChanged()
 → QML 属性绑定重新求值 → upActive 改变
 → 连线颜色、线宽和文字更新
```

### 9.7 QML 的绑定不能随意改成一次性赋值

```qml
text: FlowBackend.message
```

是声明式绑定：它一直依赖属性。

如果你在某个按钮里用脚本语句直接给这个 `text` 赋固定值，就可能覆盖原来的绑定，后端再变化时它不继续更新。初学时，展示数据尽量使用属性绑定，用户操作通过修改状态触发绑定变化。

## 10. `QString`、单位和缺失值：细节决定界面有没有误导

`QString` 是 Qt 的字符串类型，能够方便地处理 Unicode，也能与 Qt/QML 交互。当前插件有中文提示和路径，使用它符合 Qt API。

```cpp
path_ = qEnvironmentVariable("ROBOSIM_FLOW_SNAPSHOT",
                            "/app/oai/.network_flow/live.json");
```

这表示优先读取环境变量，没有配置时采用默认路径。它不是在读取宿主机的同名绝对路径，路径由运行 C++ 插件的容器进程解释。

QML 显示字节速率时：

```qml
function kb(value) {
    return value === undefined || value === null
        ? "等待采样"
        : (value / 1000).toFixed(2) + " kB/s";
}
```

这里按 1000 字节等于 1 kB 计算。`undefined/null` 表示暂时没有有效样本，与有效数值 0 是不同情况。

- `0.00 kB/s`：采集可用，这一时间段没有匹配流量。
- `等待采样`：尚未得到计算速率所需的样本。
- `采集不可用`：观察器没有提供有效数据。
- `结果过期`：保留了历史数据，但不能当成当前状态。

把它们全部写成 `0` 会让界面更“整齐”，却损失了判断依据。

## 11. 把 QML 打进共享库：`.qrc` 为什么不可少

项目的资源文件包含：

```xml
<RCC>
  <qresource prefix="/NetworkFlowPlugin">
    <file>NetworkFlowPlugin.qml</file>
  </qresource>
  <qresource prefix="/NetworkFlowComponents">
    <file>FlowNode.qml</file>
    <file>FlowLink.qml</file>
  </qresource>
</RCC>
```

这里的 XML `<RCC>` 是 Qt 资源编译格式的顶层标签，**与远程控制容器 `rcc` 无关**。

构建时，Qt 把列出的 QML 内容转成可编译资源并链接进 `.so`。[Qt5 资源系统](https://doc.qt.io/archives/qt-5.15/resources.html) 运行时使用：

```qml
import "qrc:/NetworkFlowComponents"
```

访问共享库中的组件资源，而不是要求容器当前工作目录恰好有 `FlowNode.qml`。

这也解释了一个常见疑惑：**改了宿主机上的 QML 文件，旧界面不会立刻变。** 这套插件把 QML 嵌入共享库，需要重新构建、部署，并让 GUI 重新加载新版库。把窗口收起再展开不会卸载并重新加载 `.so`。

## 12. CMake、MOC、链接和插件注册：从源码到 `.so`

### 12.1 用项目实际构建入口学习

`phine-plugins/network_flow/CMakeLists.txt` 的关键配置如下：

```cmake
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_AUTOMOC ON)
find_package(Qt5 REQUIRED COMPONENTS Core Quick)
find_package(ignition-gui6 REQUIRED)
find_package(ignition-plugin1 REQUIRED COMPONENTS register)
```

- 前两行要求 C++17。
- `AUTOMOC` 让 CMake 为 Qt 元对象类执行 MOC。
- `find_package` 寻找已经安装的开发依赖，不等于自动联网安装它们。

本项目还启用了 `CMP0100`，使 `.hh` 头文件参与相应的自动 MOC 处理。CMake 的 AUTOMOC 会扫描源文件/头文件并执行 Qt MOC。[CMake AUTOMOC 文档](https://cmake.org/cmake/help/latest/prop_tgt/AUTOMOC.html)

### 12.2 `SHARED` 指明构建共享库

```cmake
qt5_add_resources(FLOW_QRC "${FLOW_SOURCE}/NetworkFlowPlugin.qrc")
add_library(NetworkFlowPlugin SHARED
  "${FLOW_SOURCE}/NetworkFlowPlugin.cc"
  "${FLOW_SOURCE}/NetworkFlowPlugin.hh" ${FLOW_QRC})
```

第一步准备资源源码；第二步创建名为 `NetworkFlowPlugin` 的共享库目标。Linux 最终通常添加 `lib` 前缀和 `.so` 后缀。

### 12.3 include 与 link 是两件事情

```cmake
target_link_libraries(NetworkFlowPlugin PRIVATE
  ignition-gui6::ignition-gui6
  ignition-plugin1::register
  Qt5::Core Qt5::Quick)
```

`#include <QTimer>` 让编译器知道类和函数的声明；链接库使最终产物能够使用相应实现。头文件找得到，不代表链接一定成功。

`PRIVATE` 表示这些是本目标的使用依赖范围，不是 C++ 类里的 `private` 访问控制；两个位置同样用这个词，作用不同。

### 12.4 注册宏让 Gazebo 认识类

实现文件中的：

```cpp
IGNITION_ADD_PLUGIN(phine_plugins::NetworkFlowPlugin,
                    ignition::gui::Plugin)
```

把当前类按 GUI 插件接口注册进插件库。它与 `Q_OBJECT` 职责不同：

| 机制 | 解决什么问题 |
|---|---|
| `IGNITION_ADD_PLUGIN` | Gazebo 的插件加载系统如何发现并创建这个类 |
| `Q_OBJECT` + MOC | Qt 如何支持这个类的属性、信号、槽 |
| `Q_PROPERTY` | QML 怎样读取一个属性，并知道它变化了 |
| `setContextProperty` | 当前 QML 上下文用哪个名字访问这个对象 |
| `.qrc` | 运行时从哪里找到 QML 资源 |

### 12.5 构建完整链路

```text
.hh/.cc ── C++ 编译 ─────────────┐
.hh ── MOC ── 生成 C++ ── 编译 ─┼─ 链接 → libNetworkFlowPlugin.so
.qrc/.qml ── RCC ── 编译 ───────┘
```

这里第二个 RCC 指 Qt 资源编译工具，同样不是网络中的 RCC 容器。

把头文件从目标中意外漏掉、关闭 AUTOMOC、漏链接 Qt、资源路径拼错、注册类名错，都会在不同阶段产生不同错误。调试时先分清是“编译报错”“链接报错”还是“加载时报错”。

## 13. Docker 路径：宿主机有文件，容器不一定看得见

### 13.1 四类路径要分清

| 位置 | 路径 | 用途 |
|---|---|---|
| 宿主机 | `phine-plugins/src/phine_plugins/src/` | 你编辑的源码 |
| 宿主机 | `phine-plugins/network_flow/build/libNetworkFlowPlugin.so` | 启动器保存的构建产物 |
| simulation 容器 | `/opt/robosim5g_network_flow/lib/libNetworkFlowPlugin.so` | GUI 加载的库 |
| simulation 容器 | `/app/oai/.network_flow/live.json` | C++ 默认读取的快照 |

启动器检查 `simulation` 的 Docker mount 信息，找到 `/app/oai` 对应的宿主机目录，再在该目录下写 `.network_flow/live.json`。项目默认部署通常对应：

```text
宿主机 demo_containerized/oai/.network_flow/live.json
         ↕ Docker 目录绑定
容器内 /app/oai/.network_flow/live.json
```

以 `docker inspect simulation` 显示的实际 mount 为准，不要假设任何一台机器都固定是这个宿主机目录。

### 13.2 为什么在 simulation 中编译

插件最后在 simulation 的 Gazebo GUI 中运行，使用这个容器已有的 Qt5 和 Fortress 开发环境编译，能减少宿主机与容器依赖版本不同的问题。

启动器把源码暂存到容器自己的构建目录，调用 CMake 编译，再把 `.so` 部署并复制一份回宿主机缓存。它比较源码和镜像指纹决定是否重建。容器重新创建后，运行启动器可重新部署。

### 13.3 环境变量只影响接收到它的进程

`IGN_GUI_PLUGIN_PATH` 应该出现在 **加载插件的 GUI 进程** 环境里。你在另一个宿主机终端执行 `export`，不会反向改变已经启动的 Gazebo 进程。

“库放对目录”与“运行中的 GUI 知道去该目录搜索”也不同。部署脚本、默认插件搜索目录、GUI 配置需要协作解决这件事。

GUI XML 配置可以指定加载的插件及其自定义配置，Gazebo 再调用插件 `LoadConfig()` 读取。[Gazebo GUI 6 配置文档](https://gazebosim.org/api/gui/6/config.html)

### 13.4 如果你自己从零添加一个插件，操作顺序是什么

本项目已经完成下面的步骤。学习时可以按这个顺序检查源码；不要把现有文件再复制一遍覆盖，以免破坏当前可运行版本。

1. **定义功能边界。** 先确定显示哪些观察点、每个数字含义、失败怎么显示。网络包计数与应用接收率分开。
2. **创建 `.hh`。** 声明派生类、`Q_OBJECT`、必要属性、公开槽和私有状态。优先明确接口，再填细节。
3. **创建 `.cc`。** 实现构造、配置加载、刷新与按钮操作，添加 `IGNITION_ADD_PLUGIN` 注册。
4. **创建 QML。** 先显示固定标题，确认能加载；再绑定后端属性、加入组件。不要第一步就同时写复杂拓扑和协议解析。
5. **创建 `.qrc`。** 资源前缀、主 QML 名称和组件 import 路径保持一致。
6. **加入 CMake 目标。** 构建共享库，启用 MOC，处理资源，链接 Qt 与 Gazebo。项目中另有整体插件包构建入口，也要包含新目标。
7. **准备数据接口。** 本项目选择独立 Python 采集器和 JSON；明确字段、时间、版本、缺失值及退出状态。
8. **编译并部署。** 在 GUI 使用的依赖环境中构建，把产物放进其搜索路径。源码目录不是自动加载目录。
9. **接入主窗口。** 安装插件入口和 GUI 配置；在新 GUI 进程启动时加载完整配置。不要在已有三维场景中热重载完整配置；真实运行已出现 Ogre 资源重名崩溃。若要保留尚未保存的布局，应在安装前先保存。
10. **验证和说明。** 检查按钮、缩放、过期、异常、退出清理、采集方向，并记录观察边界。

如果以后做一个独立的新插件，不只是改 C++ 类名：共享库目标名、注册类名、QML 文件名与资源前缀、后端上下文名、CMake、部署源文件清单都可能需要一起调整。先画一张名字对照表，能避免“编译过了但加载的是旧类型”。

## 14. 启动、展开收起与查看数据

### 14.1 已经在建图或导航，就保留现有环境

本插件默认观察项目中的 `simulation`、`ue_turtlebot`、`oai-gNB1`、`oai-upf`、`rcc`、`oai-amf`、`oai-smf`。`simulation` 必须已经运行，因为编译和 GUI 都使用这个容器的环境。

**已经在建图或导航时，不需要为了网络监视重新启动业务容器。** 新开一个宿主机终端即可。

如果还没启动业务，并且本次继续 Helios16P 建图，先沿用原来的入口：

```bash
cd /home/bing6866/work/bing_work/robosim5g/demo_containerized
GPU_RUNTIME=runc ./mapping.sh start
```

等待 Gazebo、RViz 和 UE 接入准备好。做导航时使用你原来的导航入口，不要同时再启动一套 mapping。

如果你调整了 Gazebo 界面，想保留尚未保存的布局，**先在 Gazebo 按 Ctrl+S 保存到默认 GUI 配置，再运行下面的安装命令**。顺序是“保存当前布局 → 安装插件入口 → 新 GUI 进程启动时加载配置”。不要在运行中的三维场景热重载完整配置。不要在安装之后、载入之前用旧界面再次保存，否则可能覆盖刚添加的插件配置块。

### 14.2 默认启动：部署内嵌入口，并持续采集

在宿主机新终端执行：

```bash
cd /home/bing6866/work/bing_work/robosim5g
./tools/network_flow/start.sh
```

等价的显式模式是：

```bash
./tools/network_flow/start.sh --embedded
```

启动器会完成：

1. 检查 simulation 运行状态和目录绑定。
2. 按源码指纹构建或复用插件，并部署到容器。
3. 安装 Gazebo 主窗口的插件入口和后续启动配置。
4. 启动被动采集，持续更新快照。

**它不会额外弹出独立监视窗口。** 安装器输出的完整配置应在新的 Gazebo GUI 进程启动时加载。本项目当前默认路径为 simulation 内 `/root/.ignition/gazebo/6/gui.config`。

**不要在运行中的三维场景使用 Ctrl+O 重载完整配置。** 2026-11-06 的真实建图现场，重载后日志依次出现 `Only one GzSceneManager`、`Only one Spawn`，随后抛出 `Ogre::ItemIdentityException`，提示 `SelectionBufferWorkspace.../Node already exists`，GUI 异常终止。

此前隔离检查只覆盖首次加载配置和面板按钮，没有覆盖活跃三维世界中的重复初始化。这是两个不同的测试条件：首次创建成功，不能推出运行中销毁再重建也安全。Qt 事件处理过程中未捕获的 Ogre 异常，会使整个 GUI 进程退出；此时后台仿真和采集可能仍在运行，不能把窗口无响应直接理解为整套 5G 网络故障。

如果当前插件菜单已经列出 `NetworkFlowPlugin`，可只添加这个插件一次。菜单尚未发现新库时，可用 `--open-gui` 立即打开新 GUI 并连接当前 server，保留原采集进程；不要通过重载全部场景插件刷新菜单。

现在可直接执行 `./tools/network_flow/start.sh --open-gui`：它创建新的 GUI-only 客户端连接当前 server，在启动阶段加载完整配置；不重启业务、不创建新世界，也不重载旧场景。采集仍由普通 `start.sh` 管理。此入口通过 `/proc` 识别实际 server 和已经加载插件的 GUI，继承原分区与显示环境，并使用锁避免重复打开；对应文件是 `tools/network_flow/attached_gui.py`。

随后在新窗口左上方、普通工具栏下方出现小型“网络监视”按钮：

```text
网络监视 → 点击 → 展开拓扑与统计
收起网络监视 → 点击 → 只保留按钮栏
```

默认收起。展开采用浮动覆盖面板；窗口较窄时，拓扑改用更紧凑的布局。详细内容可以滚动查看。

为避开 Gazebo 的两排普通工具栏，默认位置从 `(16, 16)` 调整为 `(16, 128)`。按钮栏左侧增加 `::` 拖动区，QML 用 `mapToItem(null, mouse.x, mouse.y)` 把鼠标位置转换到场景坐标，再把两次位置差传给 C++ 槽 `movePanel(double dx, double dy)`。使用场景坐标是因为面板自身也在移动，直接使用面板内局部坐标容易产生反馈抖动。

C++ 保存 `panelX_ / panelY_`，结合父项宽高用 `std::clamp` 限制位置，并按剩余高度调整展开尺寸。展开、收起和窗口缩放共用同一个 `resizePanel()`，位置在当前窗口内保留，重开使用默认位置。这是“QML 处理鼠标事件 → Qt 槽 → C++ 状态 → QQuickItem 几何更新”的又一条实际数据链。

保持启动终端运行，等待约 3～5 秒。累计计数需要至少两个有效样本才能算速率，刚启动看到“等待采样”不一定是失败。

### 14.3 为什么在新 GUI 启动时加载，后续可以自动出现

已经运行的 Gazebo 不会因为磁盘配置文件刚被修改，就自动重新读取全部 GUI 配置。它的插件菜单还会缓存启动时的插件列表，因此第一次复制新共享库后，菜单中不一定立即出现 `NetworkFlowPlugin`。

这不表示库没有部署成功，也不意味着要重启全部容器。应在新 GUI 进程启动时读取配置。插件已在菜单中列出时也可只添加该插件；不要重载包含整个三维场景的配置来刷新菜单。

对于本项目默认配置下的后续 Gazebo GUI 启动，工具会在 simulation 用户目录的：

```text
~/.ignition/gazebo/6/gui.config
```

保留原有布局并追加本插件配置。不存在用户配置时，先复制 Gazebo 的完整系统模板，再追加插件，不会仅用一小段配置替换三维场景。

库同时部署到：

```text
~/.ignition/gui/plugins/libNetworkFlowPlugin.so
```

这两个 `~` 都是 **simulation 容器内默认用户的家目录**，不是宿主机用户目录。本项目当前用户为 root，因此默认完整配置路径为 `/root/.ignition/gazebo/6/gui.config`，仍以安装器打印的实际路径为准。

若以后使用 `--gui-config` 等启动参数显式指定另一份 GUI 配置，自动加载以那份文件为准，工具不会替你修改所有配置。应在新 GUI 的启动参数中选择工具生成的默认配置；改成不同用户运行 GUI 时，也要按该用户的目录重新核对加载入口。

后续自动出现按钮，并不表示后台采集也自动常驻：每次观察业务时仍运行 `start.sh`。没有采集时，按钮可以正常展开，但面板会显示停止、等待或过期状态。

### 14.4 第一次看图，按这个顺序

1. 顶部采集提示是否实时，快照时间是否更新。
2. 四个容器是否在运行，UE TUN 是否取得预期地址。
3. TUN 上下行是否有速率。
4. gNB 的 GTP-U 观察点是否可用，目标内层 IP 是否符合本 UE/RCC。
5. UPF 与 RCC 两个数据网络侧观察点是否分别可用。
6. 精确 UE 地址计数、UPF 地址候选计数、RTPS 计数是否变化。

其中最后一段拓扑连线明确使用 RCC 网卡观察结果；UPF 和 RCC 各有自己的详细卡片，不会用同一个数字代替两个位置。

正常通信较频繁时，连线持续活跃是预期行为。此时观察速率、累计数、最后观察时间和分类，比等待逐个网元闪烁更有价值。

### 14.5 收起、暂停、停止采集是三种不同操作

- **收起网络监视**：腾出三维场景空间，后台采集和 C++ 刷新继续。
- **暂停画面**：冻结快照显示，后台仍然采集；恢复时跳到最新状态。
- **在启动终端按 Ctrl+C**：停止这次采集并清理它创建的观察器，业务容器继续运行。

内嵌模式下，Ctrl+C 后插件按钮可以继续留在 Gazebo，显示采集已停止或过期。它不负责关闭你的 Gazebo。

在插件卡片被移除、主窗口关闭等场景中，也不要把“界面不见了”直接等同于“宿主机上的采集进程已经退出”。正常结束观察，使用原启动终端 Ctrl+C。

### 14.6 其他常用命令

需要以前的独立窗口方式：

```bash
./tools/network_flow/start.sh --standalone
```

这个模式会新开监视窗口，默认展开。关闭此独立窗口或在原终端 Ctrl+C，会停止它管理的本次采集。它仍不创建第二个仿真世界。

只编译，不采集：

```bash
./tools/network_flow/start.sh --build-only
```

只编译、部署并安装主 GUI 入口，不启动采集：

```bash
./tools/network_flow/start.sh --install-gui
```

只后台采集 15 秒，不构建和打开界面：

```bash
./tools/network_flow/start.sh --headless --duration 15
```

暂时不启动抓包观察器，只看容器状态和 TUN：

```bash
./tools/network_flow/start.sh --no-capture
```

此时 GTP-U、UPF 数据侧和 RCC 数据侧的抓包统计都不可用，不是它们的真实流量为零。

移除本工具添加的后续启动入口：

```bash
./tools/network_flow/start.sh --uninstall-gui
```

卸载配置保留其他布局和手工添加的配置；它不强制关闭当前已加载插件，也保留插件库。需要结束本轮采集仍应在原启动终端 Ctrl+C。

配置修改前会备份原有配置；重复安装不会反复追加同一个插件。你手动调整布局后再次卸载时，工具只移除自身标记的配置块，不用旧备份覆盖你后续的改动。

### 14.7 修改代码后怎样看见新版

1. 在原终端停止监视采集，完成源码改动。
2. 运行启动器，它会检查源码并重新构建、部署。
3. **已经加载旧共享库的 GUI 进程不会自动热更新。** 仅收起、展开或重新写 JSON，都不会把旧 C++ 代码替换掉。
4. 开发练习时，可以先用 `--standalone` 打开一个新 GUI 进程检查改动，避免为了改一句文字就打断原来的仿真。
5. 正式在内嵌模式使用新版时，安排重新加载新的 GUI 进程，并按原业务流程确保仿真状态符合需要。

不要尝试在旧库正在映射时原地截断覆盖文件。部署器使用替换文件的方式保存新库，现有 GUI 仍继续使用已加载版本，新 GUI 才能加载新版。

## 15. 怎样判断 UPF—RCC 的完善是否真的有效

“补一条会亮的线”容易；“这条线对应一个明确、可解释的观测”才是本次实现要解决的问题。

### 15.1 不能从 GTP-U 计数复制出数据网络侧计数

gNB—UPF 的包有 GTP-U 外层包装。到 UPF 之后，用户数据在数据网络侧以解封装后的 IP 包继续传输，地址还可能受 NAT 影响。

所以需要真实观察数据网络侧的目标业务，而不是：

```text
只要 GTP-U 有 10 包 → 就把 UPF—RCC 也显示为 10 包
```

否则界面无法区分“UPF 收到了封装包”和“RCC 侧确实观察到了业务包”。

### 15.2 按位置定义方向，不能只看网卡 RX/TX 名字

业务上的上行统一定义为 UE → RCC，下行统一定义为 RCC → UE。

对于 TUN，当前工具按 UE 的 TX/RX 映射这两个方向。对于 UPF/RCC 侧观察器，要结合目标源/目的地址、接口与部署中的地址转换进行判断；不能把所有接口的 RX 一律叫上行、TX 一律叫下行。

### 15.3 有两个观察点也不能直接当丢包率

实际采集点可能存在启动时刻差、采集丢包、网络分片、NAT、非目标流量和计数重置。正式比较前必须保证口径一致。

本插件是实时观察工具；E2 中使用唯一序号、CSV 接收记录和 pcap 关联的证据仍然有用。界面数字帮助你发现问题和决定去哪里查，不替代完整的应用层验证。

### 15.4 新增 `dn` 字段怎样组织

新增采集数据放在快照的 `dn` 对象中，`dn` 是 data network 的简写。它包含两个独立观察结果：

```text
snapshot
└─ dn
   ├─ ue_ip / upf_ip / rcc_ip
   ├─ available / message
   ├─ upf                      ← UPF 数据网络侧网卡观察点
   │  ├─ available / message / interface
   │  ├─ capture_dropped
   │  └─ directions
   │     ├─ up
   │     │  ├─ counters
   │     │  │  ├─ packets
   │     │  │  ├─ bytes
   │     │  │  ├─ rtps_packets
   │     │  │  ├─ ue_packets
   │     │  │  └─ nat_candidate_packets
   │     │  ├─ rates            ← 对应计数的每秒变化量
   │     │  └─ last_seen
   │     └─ down               ← 同样结构
   └─ rcc                      ← RCC 网卡观察点，同样结构
```

`dn.available` 表示两个观察点都已就绪；仍应分别查看 `dn.upf.available` 和 `dn.rcc.available`，不能因为其中一个不可用就丢掉另一个观察点的有效结果。

各计数的含义如下：

| 字段 | 统计什么 | 不能据此断言什么 |
|---|---|---|
| `packets` | 通过地址和协议筛选的 IPv4 包，含下面两类地址证据 | 不是唯一 ROS 消息数 |
| `bytes` | 这些包的 IP 层字节数 | 不是纯 ROS 载荷大小，也不是物理链路全部开销 |
| `rtps_packets` | 在 UDP 负载起点识别到明文 RTPS 头的包 | 不是 ROS 应用已接收的条数 |
| `ue_packets` | UE IP 与 RCC IP 精确匹配的包 | 不能单靠地址关联证明其与某条 GTP-U 包是同一消息 |
| `nat_candidate_packets` | UPF IP 与 RCC IP 匹配的候选包 | 不能直接归属于本 UE |
| `capture_dropped` | 观察器未能及时接收的采集丢包 | 不是业务链路丢包数 |

为什么单独列出 NAT 候选？因为 UPF 可能把 UE 的源地址转换为自己的地址。RCC 侧看到 `UPF IP → RCC IP`，有可能是目标 UE 的上行业务，但也有可能是其他 UE 或 UPF 自身业务。插件选择把这个事实单列出来，不假装只看 IP 就能完整还原 NAT 对应关系。

这也意味着拓扑连线活跃时，要结合下方“精确 UE 地址/UPF 地址候选”分类读图。若只有候选数增加，正确说法是“观察到 UPF 地址与 RCC 的业务”，而不是“已经证明目标 UE 的数据到 RCC”。

### 15.5 两个观察器怎样启动

采集器分别进入 UPF 和 RCC 的网络命名空间，沿实际路由选择一个以太网接口。它没有为了画图在 UPF 或 RCC 中修改路由。

观察器只输出计数和状态，不保存业务载荷；UDP 2152 的 GTP-U 外层流量被排除，避免把数据网络侧与封装流量混到一起。当前实现按 Ethernet/IPv4 观察，不是 VLAN、IPv6 和任意隧道的通用解析器。

IPv4 分片按 IP 包计数，不重组为应用消息。对无法可靠判断是否属于被排除 GTP-U 的后续 UDP 分片，单独记录未知分片，不伪装为目标流量或采集丢包。因此，在大载荷、分片较多的场景下，要检查口径和限制。

观察器在容器重建、启动时刻、IP 或相关配置变化时重新建立；累计数从这个观察器本次运行开始，不是 Docker 启动以来永不清零的计数。

### 15.6 为什么增加 `dn` 时，不需要每个字段都加一个 C++ getter

当前后端整体接收 JSON，并转换为 `QVariantMap`：

```cpp
data_ = object.toVariantMap();
emit snapshotChanged();
```

这个转换包括新增的 `dn`。只要快照结构有效，QML 就能读取新字段。因此本次重点修改采集器和 QML，而不用为每个包计数再写一组 C++ 属性。

QML 中实际加入：

```qml
property var dn: s.dn || ({})
property var dnUpf: dn.upf || ({})
property var dnRcc: dn.rcc || ({})
property var dnUp: (dnRcc.directions || {}).up || ({})
property var dnDown: (dnRcc.directions || {}).down || ({})
```

`dnUpf` 用来驱动 UPF 观察状态，`dnRcc` 用来驱动 RCC 观察状态，图中最后一段连线使用 RCC 网卡观察结果，详细卡片分别展示两个点。它没有用 gNB 的 GTP-U 计数复制出另外两个点的数据。

相比之下，`panelExpanded` 是插件自己维护的显示状态，不来自 JSON，所以在 C++ 中单独声明了布尔属性、读取函数、槽和通知信号。区分“采集数据”和“界面自身状态”，能帮助你理解哪些改动应放在哪一层。

## 16. 学习路线：分五次完成，不要一次全改

### 第一次：只会使用，也要能读图

目标：能启动、展开、收起、暂停；能解释容器绿点、采集不可用、0 流量、过期的区别。

任务：在不修改代码的情况下，找出快照文件，确认更新时间在变化。对照界面找到 `tun`、`gtpu`、数据网络采集字段。不要为了观察灯变化直接停止整套实验，先在业务自然变化时观察。

验收：用自己的话解释“为什么容器运行不能证明 ROS 已收到”。

### 第二次：读懂头文件和一条信号槽

目标：能从 `QTimer::timeout` 一直找到 `refresh()`，再找到 `snapshotChanged()` 与 QML。

任务：用编辑器“转到定义”逐项定位：`snapshot()`、`togglePause()`、`data_`、`pausedChanged()`。先画调用关系，再与本教程对照。

验收：不用看本文，解释为什么删除 `emit pausedChanged()` 后按钮可能不更新。

### 第三次：完成一个纯界面改动

目标：理解资源构建、部署和重新加载。

练习：在 `NetworkFlowPlugin.qml` 找到顶部标题，把它改成自己的学习版标题。重新构建并重新加载插件，确认只有预期文字变化。

验收：说明为什么改 QML 后，收起再展开旧面板还可能没有变化。

### 第四次：添加一个小的 C++ 属性

目标：独立完成“成员/读取函数 → 属性声明 → 通知 → QML 显示”。

推荐练习：增加“本 GUI 成功读取的快照次数”，**明确标为界面读取次数，不是网络包数**。

实施步骤：

1. 在 `.hh` 增加一个无符号整数成员，初始为零。
2. 增加只读 getter 和 `Q_PROPERTY`。
3. 在 `refresh()` 成功接受格式正确快照后递增，而不是每次打开文件失败也增加。
4. 复用合适的 `NOTIFY` 或增加独立通知，说明自己选择的原因。
5. 在 QML 显示数值，确认暂停期间不增加，恢复后继续。

注意：C++ 每 500 毫秒读一次，采集器约每秒写一次，因此同一份采集快照可能被读取多次。你必须事先决定统计的是“读取成功次数”还是“不同时间戳的快照数”，并在界面中准确命名。

本练习不直接提供整套可复制答案。先根据已有 `paused`、`fresh`、`snapshot` 的实现自己写，再对照编译错误逐项修正。

验收：能指出每个新增字段由谁修改、由谁读取、哪个信号触发界面刷新。

### 第五次：新增一个不影响采集的按钮

目标：理解用户操作反向调用 C++ 和状态绑定。

推荐练习：增加“显示/隐藏详细统计”，保留拓扑和采集，不删除或重建抓包进程。

实施步骤：

1. 明确这是纯显示状态，还是需要后端保存的设置。
2. 若练习 C++ 信号槽，参考 `togglePause()` 实现一个独立显示标记。
3. 按钮只改变这个状态，统计区域的 `visible`/布局依赖它。
4. 连续操作十次，确认不会产生十个计时器或十份采集程序。
5. 检查窗口缩放后布局是否仍正常。

验收：能解释“隐藏一块 QML 内容”和“销毁插件对象”的不同。

## 17. 更进一步：增加一个真实指标应该怎样做

假如你想增加“最近一次观察到上行业务包是在几秒前”，不要先随便给卡片写一个数字。应按这个顺序实施：

1. **定义语义。** 指哪个观察点？哪类流量？匹配什么 IP？“最近”从哪个时钟计算？
2. **检查现有数据。** 观察器是否已经输出 `last_seen`？如果有，不需要重复抓包。
3. **决定接口。** 放进哪个 JSON 对象？没有记录时用 `null` 还是缺字段？观察器重启时怎样重置？
4. **采集和计算。** 保证失败时不会继续伪装新鲜数据。
5. **显示。** 区分“本次尚未观察到”“几秒前”“历史快照时的活动”。
6. **验证。** 对已知输入检查计算，再在真实运行时检查字段是否变化。
7. **文档。** 告诉使用者这个指标能说明什么、不能说明什么。

这个顺序把 C++ 接口设计、数据语义和业务验证连接起来，比单纯新增一个标签更能训练工程能力。

## 18. 调试时从哪一层查起

### 18.1 按阶段定位，不要同时乱改所有文件

```text
构建失败？ → CMake / 头文件 / C++ / MOC / 链接
库加载失败？ → 路径 / 注册 / 依赖版本
面板空白？ → QML 资源 / 语法 / 后端上下文名字
有界面无数据？ → 快照路径 / 格式 / 新鲜度
有数据无目标流量？ → 观察器 / IP 筛选 / 接口 / 业务是否真在发送
```

### 18.2 常见症状与检查方法

| 症状 | 优先检查 |
|---|---|
| `undefined reference to vtable` 或元对象相关链接错误 | `Q_OBJECT`、AUTOMOC、头文件是否进入目标、MOC 是否正确执行；也检查是否有声明了却未定义的虚函数 |
| 编译报 `marked override, but does not override` | 基类 API、函数名和完整参数签名 |
| 找不到 `libNetworkFlowPlugin.so` | GUI 进程实际搜索路径、库是否已部署、容器内路径 |
| 当前插件菜单没有新插件 | 菜单可能缓存列表；使用 `--open-gui` 打开连接当前 server 的新 GUI；不要热重载整个场景 |
| 重载配置后 Ogre 报同名节点并无响应 | 三维渲染资源重复初始化，GUI 已崩溃；先保留日志，区分 GUI 与 server，避免反复重载配置 |
| 找得到 `.so` 但无法加载 | Qt/Gazebo 版本、所需依赖库、插件注册 |
| QML 报 `FlowBackend is not defined` | 构造函数是否执行、上下文名字是否一致 |
| QML 报类型或资源不存在 | `.qrc` 内容、`qrc:/` 路径、是否重编译部署 |
| 数字不更新，文件在更新 | 属性 `READ/NOTIFY`、是否发信号、是否暂停、绑定是否被脚本赋值覆盖 |
| 显示等待采样 | 是否刚启动只有一个累计样本、接口或观察器是否刚重置 |
| 数据一直过期 | 采集器是否仍在运行、快照时间戳、主机时钟、挂载路径 |
| TUN 活跃，目标 GTP-U 为零 | TUN 是否发往其他目的地、目标 IP/接口是否正确、采集是否可用 |
| UPF 和 RCC 两侧计数不相等 | 先查两侧口径、采样区间、NAT、采集丢包，不能直接宣布网络丢包 |
| 暂无流量 | 与“采集不可用”分开；先确认当前业务确实有匹配流量 |
| 中文变成方框 | 中文字体是否被部署、GUI 是否已重新加载字体 |
| 重复打开提示已有监视器 | 单实例锁正在保护同一份快照，先使用已有实例或正常退出它 |

### 18.3 最有价值的三份信息

遇到问题时，优先保存：

1. 启动终端中真正的错误文本。
2. 当前 `live.json` 内容和更新时间。
3. 宿主机的业务容器状态。

只发一张“连线没亮”的截图，往往不足以区分是业务空闲、采集失败还是界面绑定问题。

不要一上来就重启所有容器。重启可能清空接口计数、改变 IP 和进程编号，让原来的证据更难核对。

## 19. 怎样验证自己的修改

### 19.1 界面改动

标题、颜色、布局的改动，重点是重新编译加载后目视检查：是否遮挡、是否能展开收起、窗口变化是否正常、暂停提示是否准确。没有必要为每个静态标题写一个重复检查字符串的单元测试。

### 19.2 统计和协议逻辑改动

这类改动要用已知输入验证，特别是方向、计数重置和截断包。现有测试入口是：

```bash
cd /home/bing6866/work/bing_work/robosim5g
python3 -m unittest discover -s tools/network_flow -p 'test_*.py' -v
```

它不依赖真实导航运行。测试通过说明覆盖到的规则正确，不表示真实 5G 路径、应用接收和性能已经全部证明。

### 19.3 真实业务观察

在原有导航或建图正常运行时打开面板，核对容器名、IP、TUN 和业务方向，观察数据变化。比较不同位置时确认它们都采集可用、快照新鲜、筛选口径符合当前部署。

本监视器不替你计算 ROS 消息接收率和 RTT。若要形成实验结论，继续使用已有 E2/E3 工具和原始证据。

## 20. 学习检查题

建议先独立回答，再回到对应章节核对。能解释比能背名词更重要。

1. 为什么这个 `.cc` 没有 `main()`，却可以运行？谁创建插件对象？
2. `IGNITION_ADD_PLUGIN`、`Q_OBJECT`、`Q_PROPERTY` 分别解决什么问题？
3. `LoadConfig()` 的 `override` 帮你避免哪类错误？
4. `snapshot() const` 中的 `const` 约束谁？返回的是值还是引用？
5. `const tinyxml2::XMLElement *element` 能否为空？`const` 约束的是指针还是元素？
6. `QTimer timer_;` 需要在析构函数里 `delete` 吗？为什么？
7. `setContextProperty(..., this)` 是否意味着 QML 拥有插件对象？
8. 更新 `data_` 后，为什么需要发出 `snapshotChanged()`？
9. 定时器每 500 毫秒触发，为什么不代表每 500 毫秒新采集一次网络数据？
10. 为什么不能把循环抓包直接放在 GUI 的 `refresh()` 中？
11. 为什么修改 QML 后还要构建共享库并重新加载 GUI？
12. 宿主机路径与容器路径是什么关系？谁解释 `/app/oai`？
13. 为什么零流量、等待采样、采集失败、数据过期不能都显示成 `0`？
14. 为什么 TUN 包数、GTP-U 包数、RTPS 包数、ROS 消息数不是同一个量？
15. 如果 UPF—RCC 连线活跃，能否直接断言 ROS 订阅端已经收到消息？还缺什么证据？
16. 如果将面板收起，后台还在采集，这是否是 bug？由哪个生命周期负责决定？

## 21. 术语速查表

| 术语 | 在本项目中的意思 |
|---|---|
| 宿主机 | 运行 Docker 的 Linux 电脑 |
| 宿主 GUI | 加载插件的 Gazebo GUI 进程；不要与“宿主机”混淆 |
| GUI 插件 | 由 Gazebo 加载的界面扩展共享库 |
| 系统插件 | 参与 Gazebo 仿真系统行为的插件，职责不同 |
| `.so` | Linux 共享库，当前插件的主要产物 |
| API | 框架提供给代码使用的接口 |
| ABI | 二进制接口；不同依赖版本的库可能不能直接混用 |
| QML | Qt 用于描述界面和属性绑定的声明式语言 |
| QObject | Qt 对象体系的基础类；本插件通过基类参与该体系 |
| MOC | Qt 元对象编译工具，生成属性/信号槽支持 |
| `Q_PROPERTY` | 声明对 Qt 元对象系统可见的属性 |
| `NOTIFY` | 指定属性变化通知信号 |
| 槽函数 | 能连接到信号，也可以在此实现中由 QML 调用的方法 |
| 事件循环 | 不断处理定时器、输入、重绘等事件的机制 |
| RAII | 通过对象生命周期管理资源 |
| Qt RCC / `.qrc` | Qt 资源编译工具/清单，与远控容器 rcc 无关 |
| RCC 容器 | 项目中运行远端 ROS 应用的容器 |
| 快照 | 某一时刻汇总的数据记录，不是历史全量日志 |
| TUN | UE 中的虚拟三层网络接口 |
| GTP-U | gNB 与 UPF 间承载用户数据的隧道协议 |
| 数据网络侧 | 用户数据经过 UPF 与 RCC 所在网络交换的位置 |
| RTPS | DDS 常用线协议；识别到 RTPS 头不等于确认应用收到 ROS 消息 |
| 上行 / 下行 | 本工具统一采用 UE→RCC / RCC→UE 的业务方向 |
| 被动采集 | 观察已有流量，不主动注入 ping 或测试 ROS 消息 |

## 22. 推荐的练习方式

每次只改一个小目标，修改前先写下预期，修改后用运行结果核对，并用几句话解释为什么成功。可以建立自己的学习记录：

```text
这次要改变什么：
我修改了哪些接口：
数据从哪里来：
哪个通知让界面更新：
怎样验证：
实际结果和预期哪里不同：
```

当你能够独立加一个语义明确的属性、处理缺失值、连接按钮并解释生命周期时，这个插件就已经给你的 C++ 学习带来了实质帮助。后续再选择一个采集指标深入，而不是同时把整个协议栈、全部 ROS 消息和控制面信令都搬进第一版。
