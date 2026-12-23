# Desktop startup performance research

## Goal

Reduce time-to-first-usable-Home-frame without making the first navigation, the first theme change, or the first connection operation unexpectedly slower. Optimize measured stages rather than moving every constructor or import behind a generic loader.

## Findings in the current TorProxy codebase

The startup path already has several deliberate optimizations:

- `src/torproxy/application.py` records separate timings for dependency imports, the `ui` import graph, configuration, language setup, platform/appearance resolution, stylesheet creation, `Window.__init__`, and the first show/paint. Launcher readiness is sent only after the real Home window has processed its first paint.
- `DeferredPagesMixin` reserves secondary pages with light placeholders. Module imports use a low-priority worker, while page construction and insertion stay on the GUI thread. A requested page can jump ahead of background preloading.
- Settings pages and Privacy sub-tabs are built on demand. The application does not need to construct all of its configuration tables and rule editors before showing Home.
- Tor/proxy controller modules and core preparation are started after the first Home frame. The native C++ launchers already have platform-specific splash/child-startup paths, so the C++ bootstrap is not the first place to make speculative changes.
- The PyInstaller spec is an onedir build. The commonly repeated onefile advice (temporary extraction of the bundled Python environment before application code starts) does not describe the current distribution mode.

The clearest remaining optional child in the initial Home tree was the closed Event Log drawer. Before this change, Home imported `log_window.py` and constructed its QTextEdit-based viewer even though the drawer started with a maximum width of zero.

## Research and design implications

### PySide6 version matters

Qt for Python 6.7 added lazy creation of Python Qt types/enumerations and delayed NumPy's import for the Qt Array API. Qt reported that importing QtCore, QtGui, and QtWidgets became approximately 35–40% faster in its own measurements. TorProxy currently allows PySide6 versions from 6.5, so the exact installed version must be captured in every benchmark. Do not raise the minimum dependency without checking all supported packaged platforms and Windows 10 compatibility.

Reference: https://www.qt.io/blog/qt-for-python-release-6.7

### Delay optional Python imports, not all imports

The napari plugin guide gives a concrete example where a heavy dependency imported at module scope slows unrelated tools in the same plugin. Its recommendation is to move the import into the action that actually needs it. This supports local imports for optional pages and features, not a blanket conversion of every import to a dynamic loader.

Reference: https://napari.org/stable/plugins/building_a_plugin/best_practices.html#dont-import-heavy-dependencies-at-the-top-of-your-module

### Keep QWidget work on the GUI thread

Qt documents that QWidget and its subclasses are not reentrant and must be used from the main GUI thread. Queued signals deliver a slot to the thread in which the receiver QObject lives. QThreadPool reuses worker threads and is appropriate for pure-Python imports, file/network work, and preprocessing; it is not a way to construct a QWidget safely off-thread.

References:
- https://doc.qt.io/qt-6/threads-qobject.html
- https://doc.qt.io/qt-6/qthreadpool.html
- https://doc.qt.io/qtforpython-6/PySide6/QtCore/QObject.html

### Treat application-wide QSS as a measured startup cost

Qt's current Widgets styling guidance describes the cost of selector matching and per-widget rule caching, and warns that changing the application stylesheet discards caches and repolishes affected widgets. It recommends keeping an application stylesheet stable after installing it before the first window, and using local adjustments or a QStyle/QProxyStyle for production styling where appropriate.

TorProxy already installs its global stylesheet once before creating the first window, and its theme pipeline scopes most later updates to active UI subtrees. A complete QSS-to-QStyle rewrite would be high-risk and is only justified if the existing stylesheet phase or widget polish phase is shown to dominate real startup measurements.

References:
- https://doc.qt.io/qt-6/stylesheet.html
- https://doc.qt.io/qt-6/qtwidgets-styling-approaches.html

### Community reports are useful hypotheses, not universal benchmarks

Public Qt/PyQt discussions show why profiling needs to separate first-use from repeated-use costs:

- A PyQt5 Stack Overflow report timed `setColumnCount(4)` across 15 tables and found one first call much more expensive than later calls in that test environment. That suggests capturing cold and warm measurements for table/model initialization rather than averaging them together.
- A Qt Forum report describes extreme PySide6 6.2.2.1 delays compared with PySide2, with results varying substantially across restarts. It is an old, environment-specific report, not evidence that current PySide6 is generally slower.
- A PyQt/QSS Stack Overflow discussion reports a large startup difference when a large application stylesheet is enabled. Qt's current documentation now provides the more reliable explanation of per-widget matching and repolish costs.

References:
- https://stackoverflow.com/questions/76153545/why-is-setcolumncount-in-pyqt5-so-slow
- https://forum.qt.io/topic/133093/extremely-slow-startup-time-for-pyside6-vs-pyside2
- https://stackoverflow.com/questions/41423923/how-to-improve-qts-qss-css-performance-on-embedded-devices

### Packaging mode must be identified before changing it

PyInstaller's documentation explains that onefile startup includes extraction to a temporary directory, whereas onedir starts from the already-expanded distribution directory. TorProxy currently uses onedir, so changing to onedir is not an available optimization; antivirus scanning, disk placement, and import behavior should be measured separately on Windows.

Reference: https://pyinstaller.org/en/stable/operating-mode.html

## Change in this branch

The closed Home Event Log now uses a small facade with no Qt imports. The real `LogWindow` module and its QTextEdit-based QWidget are imported and constructed only on first open. Early messages are retained in a bounded 2,000-entry queue and replayed in order; if the queue fills, the oldest entries are discarded and the viewer reports that fact. Tor worker log signals are routed through a `@Slot(str)` on the GUI-owned Home object before reaching the facade.

The existing Linux UI benchmark records whether the viewer was materialized at the first Home frame and the handler/first-event-loop cost of opening it for the first time.

## Measurement protocol for the next optimization pass

1. Capture the startup log from at least five fresh process launches on each supported OS. Compare cold OS-cache and warm OS-cache runs separately; report median and p95, not only the fastest run.
2. Keep the existing phases separate: import groups, configuration, language setup, platform/appearance resolution, stylesheet generation/install, Home construction, first show/paint, and post-frame deferred work.
3. Record the PySide6, Qt, Python, Windows/Linux, and packaging versions alongside the timings. Use `python -X importtime main.py` on source launches to identify expensive import chains; treat importtime output as a diagnostic profile, not as the user's perceived startup time.
4. Measure first visit separately for Settings, each Privacy tab, Statistics, and other secondary pages. A lazy page is a win only when its first-use latency remains acceptable and background preloading does not compete with user interaction.
5. On Windows, compare the Python-process timings with the native-launcher timestamps. The C++ splash duration and Python-to-first-frame duration are separate quantities.
6. Only optimize the largest reproducible phase. Candidate follow-ups are import slicing inside the `ui` graph, reducing expensive Home icon construction, and narrowing any QSS selectors that still match broad widget subtrees. Consider QProxyStyle only after a controlled QSS-versus-style benchmark.

No cross-platform speedup percentage is claimed by this branch yet; the target Windows environment still needs a before/after run with the same Qt build and cache state.
