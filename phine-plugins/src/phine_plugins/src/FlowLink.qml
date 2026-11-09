import QtQuick 2.9
import QtQuick.Layouts 1.3

Item {
    property string label: ""
    property string upText: "—"
    property string downText: "—"
    property bool upActive: false
    property bool downActive: false
    property bool measured: true
    property bool compact: false
    Layout.preferredWidth: compact ? 68 : 125
    Layout.minimumWidth: compact ? 48 : 104
    Layout.preferredHeight: 130
    Column {
        anchors.centerIn: parent
        width: parent.width
        spacing: 6
        Text { width: parent.width; horizontalAlignment: Text.AlignHCenter; text: label; wrapMode: Text.Wrap; font.pixelSize: compact ? 10 : 12; color: "#b4c3d5" }
        Text { width: parent.width; horizontalAlignment: Text.AlignHCenter; text: measured ? "上行 →" : "→"; font.pixelSize: 16; color: upActive ? "#4dd8d0" : "#718296" }
        Rectangle { width: parent.width; height: upActive ? 4 : 2; radius: 2; color: upActive ? "#4dd8d0" : "#34485b" }
        Text { width: parent.width; horizontalAlignment: Text.AlignHCenter; text: upText; elide: Text.ElideRight; font.pixelSize: compact ? 9 : 11; color: "#b4c3d5" }
        Text { width: parent.width; horizontalAlignment: Text.AlignHCenter; text: measured ? "← 下行" : "←"; font.pixelSize: 16; color: downActive ? "#f6b76a" : "#718296" }
        Rectangle { width: parent.width; height: downActive ? 4 : 2; radius: 2; color: downActive ? "#f6b76a" : "#34485b" }
        Text { width: parent.width; horizontalAlignment: Text.AlignHCenter; text: downText; elide: Text.ElideRight; font.pixelSize: compact ? 9 : 11; color: "#b4c3d5" }
    }
}
