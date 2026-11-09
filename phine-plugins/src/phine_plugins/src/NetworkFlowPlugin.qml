import QtQuick 2.9
import QtQuick.Controls 2.2
import QtQuick.Layouts 1.3
import "qrc:/NetworkFlowComponents"

Rectangle {
    id: root
    color: "#0c1521"
    Layout.minimumWidth: FlowBackend.embedded ? 260 : 500
    Layout.minimumHeight: FlowBackend.panelExpanded ? 160 : 64
    Layout.fillWidth: true
    Layout.fillHeight: true
    anchors.fill: parent
    property var s: FlowBackend.snapshot
    property bool live: FlowBackend.fresh
    property var tun: s.tun || ({})
    property bool compact: width < 900
    property var gtp: s.gtpu || ({})
    property var dn: s.dn || ({})
    property var dnUpf: dn.upf || ({})
    property var dnRcc: dn.rcc || ({})
    property var dnUp: (dnRcc.directions || {}).up || ({})
    property var dnDown: (dnRcc.directions || {}).down || ({})
    property var tunRates: tun.rates || ({})
    property var up: (gtp.directions || {}).up || ({})
    property var down: (gtp.directions || {}).down || ({})
    function node(role) { return (s.nodes || {})[role] || {}; }
    function rate(value, unit) { return value === undefined || value === null ? "等待采样" : Number(value).toFixed(1) + " " + unit; }
    function kb(value) { return value === undefined || value === null ? "等待采样" : (value / 1000).toFixed(2) + " kB/s"; }
    function total(value) { return value === undefined ? "—" : String(value); }
    function active(value) { return live && value !== undefined && value > 0; }
    function stamp(value) { return value ? new Date((value + 8 * 3600) * 1000).toISOString().slice(11, 19) : "—"; }
    function fullStamp(value) { return value ? new Date((value + 8 * 3600) * 1000).toISOString().slice(0, 19).replace("T", " ") + " 北京时间" : "—"; }
    function age(value) { return value && s.time ? Math.max(0, s.time - value).toFixed(1) + " 秒前" : "本次尚未观察到"; }

    RowLayout {
        id: panelToolbar
        anchors.top: parent.top; anchors.left: parent.left; anchors.right: parent.right
        anchors.margins: 10
        height: 44
        spacing: 8
        Rectangle {
            visible: FlowBackend.embedded
            Layout.preferredWidth: 24; Layout.preferredHeight: 32
            radius: 4; color: panelDrag.containsMouse ? "#305a70" : "#162332"
            Text { anchors.centerIn: parent; text: "::"; color: "#b4c3d5"; font.bold: true; font.pixelSize: 18 }
            MouseArea {
                id: panelDrag
                objectName: "networkFlowDragHandle"
                anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.SizeAllCursor
                property real previousX: 0
                property real previousY: 0
                onPressed: {
                    var point = mapToItem(null, mouse.x, mouse.y)
                    previousX = point.x; previousY = point.y
                }
                onPositionChanged: {
                    if (!pressed) return
                    var point = mapToItem(null, mouse.x, mouse.y)
                    FlowBackend.movePanel(point.x - previousX, point.y - previousY)
                    previousX = point.x; previousY = point.y
                }
            }
            ToolTip.visible: panelDrag.containsMouse && !panelDrag.pressed
            ToolTip.text: "按住此处拖动面板；默认位于普通工具栏下方"
        }
        Button {
            objectName: "networkFlowToggle"
            id: panelToggle
            text: FlowBackend.panelExpanded ? "收起网络监视" : "网络监视"
            onClicked: FlowBackend.togglePanel()
            font.pixelSize: 14
            background: Rectangle { color: panelToggle.down ? "#305a70" : "#234357"; radius: 5; border.color: "#56718b" }
            contentItem: Text { text: panelToggle.text; color: "#f1f5fb"; font: panelToggle.font; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
        }
        Rectangle { width: 8; height: 8; radius: 4; color: root.live ? "#7ee2a8" : "#e5bd83" }
        Text {
            Layout.fillWidth: true
            text: FlowBackend.panelExpanded ? (FlowBackend.embedded ? "Gazebo 内嵌 · 被动观察" : "独立观察窗口") : (root.live ? "后台采集继续" : "等待采集或快照已过期")
            color: "#b4c3d5"; font.pixelSize: 11; elide: Text.ElideRight
        }
    }

    ScrollView {
        id: details
        objectName: "networkFlowDetails"
        visible: FlowBackend.panelExpanded
        anchors.top: panelToolbar.bottom; anchors.topMargin: 8
        anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
        clip: true
        ColumnLayout {
            objectName: "flowDetailsContent"
            width: Math.max(root.width - 34, 260)
            x: 16; y: 12
            spacing: 13
            RowLayout {
                Layout.fillWidth: true
                ColumnLayout {
                    Text { text: "RoboSim5G · 用户面流量观察"; color: "#f1f5fb"; font.pixelSize: root.compact ? 19 : 25; font.bold: true }
                    Text { text: "实时数据 / 被动采集 / IPv4"; color: "#91a2b5"; font.pixelSize: 12 }
                }
                Item { Layout.fillWidth: true }
                Button {
                    id: pauseButton
                    text: FlowBackend.paused ? "继续画面" : "暂停画面"
                    onClicked: FlowBackend.togglePause()
                    background: Rectangle { color: pauseButton.down ? "#305a70" : "#234357"; radius: 5; border.color: "#56718b" }
                    contentItem: Text { text: pauseButton.text; color: "#f1f5fb"; font: pauseButton.font; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                }
            }
            Rectangle {
                Layout.fillWidth: true; implicitHeight: 45; radius: 8
                color: root.live ? "#122f2d" : "#3b2d20"
                RowLayout {
                    anchors.fill: parent; anchors.margins: 12
                    Text { Layout.fillWidth: true; text: FlowBackend.message; color: root.live ? "#91efcb" : "#ffd29c"; font.pixelSize: 13; elide: Text.ElideRight }
                    Text { visible: !root.compact; text: "快照 " + root.fullStamp(root.s.time); color: "#c1cdda"; font.pixelSize: 12 }
                }
            }
            Text { Layout.fillWidth: true; wrapMode: Text.Wrap; text: "用户面拓扑 · 绿点=容器运行；青/橙连线=近期上/下行活动"; color: "#c1cdda"; font.pixelSize: 13 }
            RowLayout {
                Layout.fillWidth: true; spacing: 8
                FlowNode { compact: root.compact; label: "UE"; observation: root.node("ue"); fresh: root.live; subtitle: root.tun.ip ? "TUN " + root.tun.ip : "等待 TUN IPv4"; activity: root.active(root.tunRates.up_packets) || root.active(root.tunRates.down_packets) }
                FlowLink { compact: root.compact; label: "TUN 观察点"; upText: root.kb(root.tunRates.up_bytes); downText: root.kb(root.tunRates.down_bytes); upActive: root.active(root.tunRates.up_packets); downActive: root.active(root.tunRates.down_packets) }
                FlowNode { compact: root.compact; label: "gNB"; observation: root.node("gnb"); fresh: root.live; subtitle: "GTP-U 接口采样"; activity: root.gtp.available && (root.active((root.up.rates || {}).packets) || root.active((root.down.rates || {}).packets)) }
                FlowLink { compact: root.compact; label: "GTP-U / UDP 2152"; upText: root.gtp.available ? root.rate((root.up.rates || {}).packets, "包/s") : "采集不可用"; downText: root.gtp.available ? root.rate((root.down.rates || {}).packets, "包/s") : "采集不可用"; upActive: root.gtp.available && root.active((root.up.rates || {}).packets); downActive: root.gtp.available && root.active((root.down.rates || {}).packets) }
                FlowNode { compact: root.compact; label: "UPF"; observation: root.node("upf"); fresh: root.live; subtitle: "数据网络侧采样"; activity: root.dnUpf.available && (root.active((((root.dnUpf.directions || {}).up || {}).rates || {}).packets) || root.active((((root.dnUpf.directions || {}).down || {}).rates || {}).packets)) }
                FlowLink { compact: root.compact; label: "RCC 网卡采样"; upText: root.dnRcc.available ? root.rate((root.dnUp.rates || {}).packets, "包/s") : "采集不可用"; downText: root.dnRcc.available ? root.rate((root.dnDown.rates || {}).packets, "包/s") : "采集不可用"; upActive: root.dnRcc.available && root.active((root.dnUp.rates || {}).packets); downActive: root.dnRcc.available && root.active((root.dnDown.rates || {}).packets) }
                FlowNode { compact: root.compact; label: "RCC"; observation: root.node("rcc"); fresh: root.live; subtitle: "网卡收发；非 ROS 接收"; activity: root.dnRcc.available && (root.active((root.dnUp.rates || {}).packets) || root.active((root.dnDown.rates || {}).packets)) }
            }
            Text {
                Layout.fillWidth: true; wrapMode: Text.Wrap
                text: "示意图不是逐包动画。各点独立观察；UE—gNB 无线段未直接采样。RCC 连线包含精确 UE 地址包与 UPF 地址候选包，详见下方分类。"
                color: "#91a2b5"; font.pixelSize: 12
            }
            GridLayout {
                Layout.fillWidth: true; columns: root.compact ? 1 : 2; columnSpacing: 12; rowSpacing: 12
                Rectangle {
                    Layout.fillWidth: true; Layout.preferredHeight: 205; radius: 10; color: "#162332"
                    ColumnLayout {
                        anchors.fill: parent; anchors.margins: 15; spacing: 7
                        Text { text: "UE 隧道 · " + (root.tun.interface || "oaitun_ue1"); color: "#f1f5fb"; font.pixelSize: 17; font.bold: true }
                        Text { text: "上行   " + root.kb(root.tunRates.up_bytes) + "    " + root.rate(root.tunRates.up_packets, "包/s"); color: "#4dd8d0"; font.pixelSize: 15 }
                        Text { text: "下行   " + root.kb(root.tunRates.down_bytes) + "    " + root.rate(root.tunRates.down_packets, "包/s"); color: "#f6b76a"; font.pixelSize: 15 }
                        Text { text: "接口累计 TX / RX 包：" + root.total((root.tun.counters || {}).up_packets) + " / " + root.total((root.tun.counters || {}).down_packets); color: "#b4c3d5"; font.pixelSize: 12 }
                        Text { Layout.fillWidth: true; text: root.tun.message || "等待采集"; color: root.tun.available ? "#91a2b5" : "#ffd29c"; font.pixelSize: 12; wrapMode: Text.Wrap }
                        Text { text: "包含此 TUN 的所有目的地址；不等同于 GTP-U 筛选流量。"; color: "#91a2b5"; font.pixelSize: 11 }
                        Item { Layout.fillHeight: true }
                    }
                }
                Rectangle {
                    Layout.fillWidth: true; Layout.preferredHeight: 205; radius: 10; color: "#162332"
                    ColumnLayout {
                        anchors.fill: parent; anchors.margins: 15; spacing: 7
                        Text { text: "gNB GTP-U · 目标 UE ↔ RCC"; color: "#f1f5fb"; font.pixelSize: 17; font.bold: true }
                        Text { text: "内层 " + (root.gtp.ue_ip || "—") + " ↔ " + (root.gtp.rcc_ip || "—"); color: "#b4c3d5"; font.pixelSize: 12 }
                        Text { text: "上行   " + root.kb((root.up.rates || {}).bytes) + "    累计 " + root.total((root.up.counters || {}).packets) + " 包"; color: "#4dd8d0"; font.pixelSize: 14 }
                        Text { text: "下行   " + root.kb((root.down.rates || {}).bytes) + "    累计 " + root.total((root.down.counters || {}).packets) + " 包"; color: "#f6b76a"; font.pixelSize: 14 }
                        Text { text: "RTPS 头识别 上/下：" + root.total((root.up.counters || {}).rtps_packets) + " / " + root.total((root.down.counters || {}).rtps_packets) + "    采集丢包：" + root.total(root.gtp.capture_dropped); color: "#b4c3d5"; font.pixelSize: 12 }
                        Text { text: (root.live ? "最后观察 上/下：" : "快照时最近活动 上/下：") + root.age(root.up.last_seen) + " / " + root.age(root.down.last_seen); color: "#91a2b5"; font.pixelSize: 11 }
                        Text { Layout.fillWidth: true; text: root.gtp.message || "等待采集"; color: root.gtp.available ? "#91a2b5" : "#ffd29c"; font.pixelSize: 11; wrapMode: Text.Wrap }
                        Item { Layout.fillHeight: true }
                    }
                }
            }
            Text { objectName: "flowDataNetwork"; Layout.fillWidth: true; wrapMode: Text.Wrap; text: "UPF ↔ RCC · 两个独立采集点"; color: "#f1f5fb"; font.pixelSize: 17; font.bold: true }
            GridLayout {
                Layout.fillWidth: true; columns: root.compact ? 1 : 2; columnSpacing: 12; rowSpacing: 12
                Repeater {
                    model: ["upf", "rcc"]
                    Rectangle {
                        property var obs: modelData === "upf" ? root.dnUpf : root.dnRcc
                        property var up: (obs.directions || {}).up || ({})
                        property var down: (obs.directions || {}).down || ({})
                        Layout.fillWidth: true; Layout.preferredHeight: 270; radius: 10; color: "#162332"
                        ColumnLayout {
                            anchors.fill: parent; anchors.margins: 14; spacing: 7
                            Text { text: modelData.toUpperCase() + " · " + (obs.interface || "等待接口"); color: "#f1f5fb"; font.pixelSize: 16; font.bold: true }
                            Text { text: "上行  " + root.kb((up.rates || {}).bytes) + "  " + root.rate((up.rates || {}).packets, "包/s") + "  累计 " + root.total((up.counters || {}).packets); color: "#4dd8d0"; font.pixelSize: 13 }
                            Text { text: "下行  " + root.kb((down.rates || {}).bytes) + "  " + root.rate((down.rates || {}).packets, "包/s") + "  累计 " + root.total((down.counters || {}).packets); color: "#f6b76a"; font.pixelSize: 13 }
                            Text { text: "精确 UE 地址包 上/下：" + root.total((up.counters || {}).ue_packets) + " / " + root.total((down.counters || {}).ue_packets); color: "#b4c3d5"; font.pixelSize: 12 }
                            Text { text: "UPF 地址候选包 上/下：" + root.total((up.counters || {}).nat_candidate_packets) + " / " + root.total((down.counters || {}).nat_candidate_packets); color: "#e5bd83"; font.pixelSize: 12 }
                            Text { text: "RTPS 头 上/下：" + root.total((up.counters || {}).rtps_packets) + " / " + root.total((down.counters || {}).rtps_packets) + "   采集丢包：" + root.total(obs.capture_dropped); color: "#b4c3d5"; font.pixelSize: 12 }
                            Text { text: "未归类非首片：" + root.total(obs.unknown_fragment_packets) + "（不能当作网络丢包）"; color: "#91a2b5"; font.pixelSize: 11 }
                            Text { text: "最近活动 上/下：" + root.age(up.last_seen) + " / " + root.age(down.last_seen); color: "#91a2b5"; font.pixelSize: 11 }
                            Text { Layout.fillWidth: true; text: obs.message || "等待采集"; color: obs.available ? "#91a2b5" : "#ffd29c"; font.pixelSize: 11; wrapMode: Text.Wrap }
                            Item { Layout.fillHeight: true }
                        }
                    }
                }
            }
            Text {
                Layout.fillWidth: true; wrapMode: Text.Wrap
                text: "UPF 地址候选包可能是 NAT 后的 UE 数据，也可能是其他 UE 或 UPF 自身业务，不能直接认定为本 UE。两点统计不能相减作为丢包率；网卡收到不等于 ROS 订阅端收到。速率是 IP 层字节速率，GTP-U 使用内层 IP 字节数，不代表无线链路带宽。"
                color: "#e5bd83"; font.pixelSize: 12
            }
            Rectangle {
                Layout.fillWidth: true; implicitHeight: root.compact ? 110 : 76; radius: 9; color: "#162332"
                ColumnLayout {
                    anchors.fill: parent; anchors.margins: 12; spacing: 7
                    Text { Layout.fillWidth: true; wrapMode: Text.Wrap; text: "核心控制面 · 仅容器状态；不还原注册 / 鉴权 / 会话信令"; color: "#c1cdda"; font.pixelSize: 13 }
                    RowLayout {
                        spacing: 30
                        Repeater {
                            model: ["amf", "smf"]
                            Text { text: modelData.toUpperCase() + "  " + (root.live ? (root.node(modelData).running ? "运行中" : root.node(modelData).status || "未知") : "状态未更新"); color: root.live && root.node(modelData).running ? "#7ee2a8" : "#91a2b5"; font.pixelSize: 13 }
                        }
                        Text { visible: !root.compact; text: "容器运行 ≠ UE 已注册或会话已建立"; color: "#91a2b5"; font.pixelSize: 12 }
                    }
                }
            }
            Rectangle {
                Layout.fillWidth: true; implicitHeight: 110; radius: 9; color: "#162332"
                Column {
                    anchors.fill: parent; anchors.margins: 12; spacing: 4
                    Text { text: "最近容器状态变化"; color: "#c1cdda"; font.pixelSize: 13 }
                    Repeater {
                        model: (root.s.events || []).slice(0, 3)
                        Text { text: root.stamp(modelData.time) + "   " + modelData.text; color: "#91a2b5"; font.pixelSize: 12 }
                    }
                }
            }
            Text { Layout.fillWidth: true; text: "观察边界：暂无流量不等于故障；RTPS 包数不等于 ROS 消息数。本版不测 RTT、应用接收率，也不检测普通网卡旁路。"; color: "#e5bd83"; font.pixelSize: 12; wrapMode: Text.Wrap }
            Text { objectName: "flowSource"; Layout.fillWidth: true; text: "数据源：" + FlowBackend.sourcePath; color: "#718296"; font.pixelSize: 11; elide: Text.ElideMiddle }
            Item { Layout.preferredHeight: 14 }
        }
    }
}
