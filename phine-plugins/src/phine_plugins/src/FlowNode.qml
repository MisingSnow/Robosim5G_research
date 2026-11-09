import QtQuick 2.9
import QtQuick.Layouts 1.3

Rectangle {
    id: node
    property string label: ""
    property string subtitle: ""
    property var observation: ({})
    property bool fresh: false
    property bool activity: false
    property bool compact: false
    Layout.fillWidth: true
    Layout.preferredWidth: compact ? 88 : 165
    Layout.minimumWidth: compact ? 70 : 135
    Layout.preferredHeight: 135
    radius: 10
    color: activity && fresh ? "#153a43" : "#162332"
    border.color: activity && fresh ? "#4dd8d0" : "#34485b"
    border.width: activity && fresh ? 2 : 1
    Behavior on color { ColorAnimation { duration: 250 } }
    Column {
        anchors.fill: parent
        anchors.margins: node.compact ? 7 : 12
        spacing: 5
        Row {
            spacing: 8
            Rectangle {
                width: 9; height: 9; radius: 5; anchors.verticalCenter: parent.verticalCenter
                color: !node.fresh ? "#718296" : node.observation.running ? "#7ee2a8" : "#f3b66b"
            }
            Text { text: node.label; color: "#f1f5fb"; font.pixelSize: node.compact ? 17 : 22; font.bold: true }
        }
        Text { visible: !node.compact; width: parent.width; text: node.observation.name || "等待采集"; color: "#b4c3d5"; font.pixelSize: 12; elide: Text.ElideRight }
        Text { width: parent.width; text: (node.observation.ip || "IP 尚未获得").split(", ").join("\n"); color: "#b4c3d5"; font.pixelSize: 11; wrapMode: Text.WrapAnywhere }
        Text {
            width: parent.width; wrapMode: Text.Wrap
            text: !node.fresh ? "状态未更新" : node.observation.running ? "容器运行中" : "容器 " + (node.observation.status || "未知")
            color: !node.fresh ? "#91a2b5" : node.observation.running ? "#7ee2a8" : "#f3b66b"; font.pixelSize: 12
        }
        Text { width: parent.width; text: node.subtitle; color: "#91a2b5"; font.pixelSize: 11; wrapMode: Text.Wrap }
    }
}
