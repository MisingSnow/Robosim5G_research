// Optional real-plugin verification, without starting a Gazebo server or world.
#include <ignition/gui/Application.hh>
#include <ignition/gui/MainWindow.hh>
#include <QGuiApplication>
#include <QDateTime>
#include <QFile>
#include <QFileInfo>
#include <QImage>
#include <QJsonDocument>
#include <QJsonObject>
#include <QQmlApplicationEngine>
#include <QQmlContext>
#include <QQuickWindow>
#include <QQuickItem>
#include <QRegularExpression>
#include <QTemporaryDir>
#include <QTimer>
#include <iostream>

QQuickItem *findVisual(QQuickItem *item, const QString &name) {
  if (item->objectName() == name) return item;
  for (auto *child : item->childItems()) {
    if (auto *found = findVisual(child, name)) return found;
  }
  return nullptr;
}

bool writeTick(const QString &path, int tick) {
  QFile file(path);
  if (!file.open(QIODevice::WriteOnly)) return false;
  const QJsonObject data{{"schema_version", 1}, {"collector_running", true},
      {"time", QDateTime::currentMSecsSinceEpoch() / 1000.0},
      {"verification_tick", tick}};
  const auto bytes = QJsonDocument(data).toJson();
  return file.write(bytes) == bytes.size();
}

int main(int argc, char **argv) {
  if (argc < 2 || argc > 3) return 1;
  const QString output = QString::fromLocal8Bit(argv[1]);
  const QString mode = argc == 3 ? QString::fromLocal8Bit(argv[2]) : QString();
  const QString configPath = mode.startsWith("--config=") ? mode.mid(9) : QString();
  const bool configMode = !configPath.isEmpty();
  const bool embedded = mode == "--embedded" || configMode;
  if (argc == 3 && !embedded) return 1;
  // The embedded test owns an isolated, explicitly synthetic snapshot. Never
  // replace the real collector's live.json during a GUI verification.
  QTemporaryDir fixture;
  QString fixturePath = fixture.filePath("fixture.json");
  struct SnapshotCleanup {
    QString path;
    ~SnapshotCleanup() { if (!path.isEmpty()) QFile::remove(path); }
  } cleanup;
  if (configMode) {
    // Config mode verifies the installer and the default plugin search path.
    // The caller must mount an isolated writable /app/oai and explicitly opt
    // into a previously nonexistent snapshot path matching the full config.
    // This refusal protects a running experiment even if invoked by mistake.
    if (qEnvironmentVariable("QT_QUICK_BACKEND") == "software") {
      std::cerr << "Complete Gazebo configs require Qt Quick's OpenGL backend; "
                   "unset QT_QUICK_BACKEND (LIBGL_ALWAYS_SOFTWARE=1 is supported).\n";
      return 1;
    }
    fixturePath = qEnvironmentVariable("ROBOSIM_FLOW_SMOKE_SNAPSHOT");
    QFile config(configPath);
    if (!qEnvironmentVariableIsEmpty("IGN_GUI_PLUGIN_PATH") ||
        !qEnvironmentVariableIsEmpty("GZ_GUI_PLUGIN_PATH") ||
        fixturePath.isEmpty() || QFile::exists(fixturePath) ||
        !config.open(QIODevice::ReadOnly)) {
      std::cerr << "Config verification requires no GUI plugin-path override, "
                   "an existing complete config, and ROBOSIM_FLOW_SMOKE_SNAPSHOT "
                   "pointing to a nonexistent file in an isolated test mount.\n";
      return 1;
    }
    const QString text = QString::fromUtf8(config.readAll());
    const QRegularExpression snapshotTag("<snapshot_file>\\s*([^<]+?)\\s*</snapshot_file>");
    const auto match = snapshotTag.match(text);
    if (!match.hasMatch() || match.captured(1).trimmed() != fixturePath) {
      std::cerr << "Explicit isolated snapshot must match config snapshot_file\n";
      return 1;
    }
    cleanup.path = fixturePath;
  }
  if (embedded) {
    qputenv("ROBOSIM_FLOW_SNAPSHOT", fixturePath.toUtf8());
    if (!writeTick(fixturePath, 1)) return 1;
  }
  ignition::gui::Application app(argc, argv,
      embedded ? ignition::gui::WindowType::kMainWindow : ignition::gui::WindowType::kDialog);
  if (configMode) {
    // Match gz-sim's ordinary GUI bootstrap: Gazebo-specific standard plugins
    // live outside ignition-gui's own install directory. This is NOT the
    // NetworkFlowPlugin path; that library must be found in ~/.ignition/gui/plugins.
    const QString gazeboPlugins = qEnvironmentVariable("ROBOSIM_FLOW_SMOKE_GAZEBO_PLUGINS",
        "/usr/lib/x86_64-linux-gnu/ign-gazebo-6/plugins/gui");
    if (!QFile::exists(gazeboPlugins + "/libGzSceneManager.so")) {
      std::cerr << "Gazebo's standard GUI plugin directory is unavailable\n";
      return 1;
    }
    app.AddPluginPath(gazeboPlugins.toStdString());
    app.Engine()->addImportPath(gazeboPlugins);
  }
  const bool loaded = configMode ? app.LoadConfig(configPath.toStdString()) :
                                 app.LoadPlugin("NetworkFlowPlugin");
  if (!loaded) return 2;
  if (configMode) {
    std::cerr << "PASS: complete GUI config loaded through default plugin paths: "
              << configPath.toStdString() << "\n";
  }
  for (auto *window : QGuiApplication::allWindows()) {
    if (window->isVisible()) window->resize(1140, 900);
  }
  if (auto *main = app.findChild<ignition::gui::MainWindow *>()) {
    main->QuickWindow()->resize(1200, 900);
    if (configMode) {
      main->QuickWindow()->setTitle("Gazebo GUI · 配置加载验证（未启动仿真世界）");
    }
    main->QuickWindow()->show();
  }
  const auto save = [output](QQuickWindow *window, const QString &suffix = QString()) {
    const QFileInfo info(output);
    const QString path = suffix.isEmpty() ? output : info.absolutePath() + "/" +
        info.completeBaseName() + suffix + ".png";
    return window->grabWindow().save(path);
  };
  QTimer::singleShot(2200, [&app, embedded, fixturePath, save]() {
    for (auto *window : QGuiApplication::allWindows()) {
      auto *quick = qobject_cast<QQuickWindow *>(window);
      if (!quick || !quick->isVisible()) continue;
      const auto *source = findVisual(quick->contentItem(), "flowSource");
      if (!source || source->property("text").toString().contains("undefined")) {
        std::cerr << "Invalid snapshot data binding\n";
        app.exit(5); return;
      }
      if (!embedded) {
        app.exit(save(quick) ? 0 : 3); return;
      }
      auto *button = findVisual(quick->contentItem(), "networkFlowToggle");
      auto *details = findVisual(quick->contentItem(), "networkFlowDetails");
      auto *backend = app.Engine()->rootContext()->contextProperty("FlowBackend").value<QObject *>();
      int visibleWindows = 0;
      for (const auto *candidate : QGuiApplication::allWindows()) {
        if (candidate->isVisible()) ++visibleWindows;
      }
      if (!button || !details || !backend || details->isVisible() ||
          !backend->property("embedded").toBool() || visibleWindows != 1 ||
          !save(quick, "_collapsed")) {
        std::cerr << "Expected one main window with collapsed card\n";
        app.exit(6); return;
      }
      const auto initialPosition = button->mapToScene(QPointF(0, 0));
      if (initialPosition.y() < 120 ||
          !findVisual(quick->contentItem(), "networkFlowDragHandle")) {
        std::cerr << "Monitor overlaps the ordinary toolbar or lacks a drag handle\n";
        app.exit(10); return;
      }
      QMetaObject::invokeMethod(backend, "movePanel", Q_ARG(double, 48.0), Q_ARG(double, 32.0));
      const auto movedPosition = button->mapToScene(QPointF(0, 0));
      if (qAbs(movedPosition.x() - initialPosition.x() - 48) > 1 ||
          qAbs(movedPosition.y() - initialPosition.y() - 32) > 1) {
        std::cerr << "Panel movement failed\n";
        app.exit(11); return;
      }
      QMetaObject::invokeMethod(backend, "movePanel", Q_ARG(double, -48.0), Q_ARG(double, -32.0));
      QMetaObject::invokeMethod(button, "clicked");
      QTimer::singleShot(350, [&app, quick, button, details, backend, fixturePath, save]() {
        if (!details->isVisible() || details->width() > 620 || details->height() < 300 ||
            !save(quick)) {
          std::cerr << "Panel did not expand within the main window\n";
          app.exit(7); return;
        }
        auto *flickable = details->property("contentItem").value<QObject *>();
        auto *dn = findVisual(details, "flowDataNetwork");
        if (!flickable || !dn || flickable->property("contentHeight").toDouble() <=
            details->height()) {
          std::cerr << "Panel details are not scrollable\n";
          app.exit(8); return;
        }
        flickable->setProperty("contentY", dn->y());
        QTimer::singleShot(250, [&app, quick, button, details, backend, fixturePath, save]() {
          if (!save(quick, "_data_network")) { app.exit(3); return; }
          QMetaObject::invokeMethod(button, "clicked");
          if (!writeTick(fixturePath, 2)) { app.exit(1); return; }
          QTimer::singleShot(800, [&app, details, backend]() {
            const auto snapshot = backend->property("snapshot").toMap();
            if (details->isVisible() || backend->property("paused").toBool() ||
                snapshot.value("verification_tick").toInt() != 2) {
              std::cerr << "Hidden panel stopped refreshing its snapshot\n";
              app.exit(9); return;
            }
            std::cerr << "PASS: toolbar clearance; movable panel; one MainWindow; expand/collapse; scroll; snapshot refresh while hidden\n";
            app.exit(0);
          });
        });
      });
      return;
    }
    app.exit(4);
  });
  return app.exec();
}
