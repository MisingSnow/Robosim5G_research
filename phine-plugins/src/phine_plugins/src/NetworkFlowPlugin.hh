#ifndef PHINE_NETWORK_FLOW_PLUGIN_HH_
#define PHINE_NETWORK_FLOW_PLUGIN_HH_

#include <QTimer>
#include <QVariantMap>
#include <ignition/gui/Plugin.hh>

namespace phine_plugins {

/// Displays observations supplied by the independent passive collector.
class NetworkFlowPlugin : public ignition::gui::Plugin {
  Q_OBJECT
  Q_PROPERTY(QVariantMap snapshot READ snapshot NOTIFY snapshotChanged)
  Q_PROPERTY(QString sourcePath READ sourcePath NOTIFY sourcePathChanged)
  Q_PROPERTY(QString message READ message NOTIFY snapshotChanged)
  Q_PROPERTY(bool fresh READ fresh NOTIFY snapshotChanged)
  Q_PROPERTY(bool paused READ paused NOTIFY pausedChanged)
  Q_PROPERTY(bool panelExpanded READ panelExpanded NOTIFY panelExpandedChanged)
  Q_PROPERTY(bool embedded READ embedded CONSTANT)

 public:
  NetworkFlowPlugin();
  ~NetworkFlowPlugin() override = default;
  void LoadConfig(const tinyxml2::XMLElement *element) override;
  QVariantMap snapshot() const { return data_; }
  QString sourcePath() const { return path_; }
  QString message() const { return message_; }
  bool fresh() const { return fresh_; }
  bool paused() const { return paused_; }
  bool panelExpanded() const { return panelExpanded_; }
  bool embedded() const { return embedded_; }

 public slots:
  void refresh();
  void togglePause();
  void togglePanel();
  void movePanel(double dx, double dy);

 signals:
  void snapshotChanged();
  void sourcePathChanged();
  void pausedChanged();
  void panelExpandedChanged();

 private:
  QTimer timer_;
  QString path_;
  QString message_{"等待采集文件"};
  QVariantMap data_;
  bool fresh_{false};
  bool paused_{false};
  // Hiding the panel changes only its presentation, never the sampling timer.
  bool panelExpanded_{true};
  bool embedded_{false};
  double panelX_{16.0};
  double panelY_{128.0};
  void resizePanel();
};
}  // namespace phine_plugins
#endif
