#include "NetworkFlowPlugin.hh"

#include <QDateTime>
#include <QFile>
#include <QFontDatabase>
#include <QGuiApplication>
#include <QJsonDocument>
#include <QJsonObject>
#include <QQmlApplicationEngine>
#include <QQmlContext>
#include <QQuickItem>
#include <QQuickWindow>
#include <ignition/gui/Application.hh>
#include <ignition/gui/MainWindow.hh>
#include <ignition/plugin/Register.hh>
#include <tinyxml2.h>
#include <algorithm>
#include <cmath>

IGNITION_ADD_PLUGIN(phine_plugins::NetworkFlowPlugin, ignition::gui::Plugin)

namespace phine_plugins {
NetworkFlowPlugin::NetworkFlowPlugin() {
  // A distinct context name avoids a collision with NetworkFlowPlugin.qml's
  // QML type name when the plugin is loaded as a standalone dialog.
  if (auto *app = ignition::gui::App()) {
    app->Engine()->rootContext()->setContextProperty("FlowBackend", this);
    embedded_ = app->findChild<ignition::gui::MainWindow *>() != nullptr;
    panelExpanded_ = !embedded_;
  }
  path_ = qEnvironmentVariable("ROBOSIM_FLOW_SNAPSHOT",
                              "/app/oai/.network_flow/live.json");
  const auto font = qEnvironmentVariable("ROBOSIM_FLOW_FONT",
                                       "/opt/robosim5g_network_flow/CJK.ttf");
  if (QFile::exists(font)) {
    const int id = QFontDatabase::addApplicationFont(font);
    const auto families = QFontDatabase::applicationFontFamilies(id);
    if (!families.empty()) {
      auto uiFont = QGuiApplication::font();
      uiFont.setFamily(families.front());
      QGuiApplication::setFont(uiFont);
    }
  }
  timer_.setInterval(500);
  connect(&timer_, &QTimer::timeout, this, &NetworkFlowPlugin::refresh);
}

void NetworkFlowPlugin::LoadConfig(const tinyxml2::XMLElement *element) {
  if (title.empty()) title = "RoboSim5G 网络流量观察";
  if (element) {
    const auto file = element->FirstChildElement("snapshot_file");
    if (file && file->GetText()) path_ = QString::fromUtf8(file->GetText());
  }
  emit sourcePathChanged();
  refresh();
  timer_.start();
  // Application reparents the card after LoadConfig. Configure the floating
  // overlay on the next event-loop turn so it never splits the 3D view.
  QTimer::singleShot(0, this, [this]() {
    if (!embedded_) return;
    auto *card = CardItem();
    if (!card) return;
    card->setProperty("state", "floating");
    card->setProperty("showTitleBar", false);
    card->setProperty("resizable", false);
    if (auto *window = card->window()) {
      connect(window, &QQuickWindow::widthChanged, this,
              &NetworkFlowPlugin::resizePanel);
      connect(window, &QQuickWindow::heightChanged, this,
              &NetworkFlowPlugin::resizePanel);
    }
    resizePanel();
  });
}

void NetworkFlowPlugin::refresh() {
  if (paused_) return;
  fresh_ = false;
  QFile file(path_);
  if (!file.open(QIODevice::ReadOnly)) {
    message_ = "尚未收到采集结果：" + file.errorString();
  } else if (file.size() > 256 * 1024) {
    message_ = "采集文件过大，拒绝读取";
  } else {
    QJsonParseError error;
    const auto document = QJsonDocument::fromJson(file.readAll(), &error);
    const auto object = document.object();
    if (error.error != QJsonParseError::NoError || document.isNull() ||
        !document.isObject() || object.value("schema_version").toInt() != 1) {
      message_ = "采集文件格式错误，保留上一帧";
    } else {
      const double timestamp = object.value("time").toDouble();
      const double age = QDateTime::currentMSecsSinceEpoch() / 1000.0 - timestamp;
      data_ = object.toVariantMap();
      fresh_ = std::isfinite(timestamp) && timestamp > 0 && age >= -5 && age < 6 &&
               object.value("collector_running").toBool();
      if (!object.value("error").toString().isEmpty()) {
        fresh_ = false;
        message_ = object.value("error").toString();
      } else if (!object.value("collector_running").toBool()) {
        message_ = "采集已停止，以下为最后快照";
      } else if (!fresh_) {
        message_ = "采集结果已过期，请检查采集终端";
      } else {
        message_ = "被动观察中 · 每秒更新 · 不注入测试流量";
      }
    }
  }
  emit snapshotChanged();
}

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

void NetworkFlowPlugin::togglePanel() {
  panelExpanded_ = !panelExpanded_;
  emit panelExpandedChanged();
  resizePanel();
}

void NetworkFlowPlugin::resizePanel() {
  if (!embedded_) return;
  auto *card = CardItem();
  if (!card) return;
  const auto *parent = card->parentItem();
  const double parentWidth = parent && parent->width() > 0 ? parent->width() : 632;
  const double parentHeight = parent && parent->height() > 0 ? parent->height() : 834;
  const double availableWidth = std::max(260.0, parentWidth - 32);
  card->setWidth(std::min(panelExpanded_ ? 600.0 : 300.0, availableWidth));
  // Default position is below Gazebo's ordinary two-row toolbar. Keep a
  // dragged panel on screen, including after expanding or resizing a window.
  const double x = std::clamp(panelX_, 16.0, std::max(16.0, parentWidth - card->width() - 16));
  const double minimumHeight = panelExpanded_ ? 240.0 : 64.0;
  const double y = std::clamp(panelY_, 16.0, std::max(16.0, parentHeight - minimumHeight - 16));
  const double availableHeight = std::max(160.0, parentHeight - y - 16);
  card->setHeight(panelExpanded_ ? std::min(690.0, availableHeight) : 64.0);
  card->setX(x);
  card->setY(y);
}

void NetworkFlowPlugin::movePanel(double dx, double dy) {
  if (!embedded_ || !std::isfinite(dx) || !std::isfinite(dy)) return;
  auto *card = CardItem();
  if (!card) return;
  panelX_ = card->x() + dx;
  panelY_ = card->y() + dy;
  resizePanel();
  panelX_ = card->x();
  panelY_ = card->y();
}
}  // namespace phine_plugins
