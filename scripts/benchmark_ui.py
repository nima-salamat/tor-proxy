"""Isolated UI benchmark; run from either checkout with the same Qt build.

python /path/to/benchmark_ui.py --project . --motion on
This does not launch Tor or run deferred service startup. On Linux it uses
independent XDG directories and reports process RSS (not Python heap size).
"""
import argparse
import json
import os
from pathlib import Path
import statistics
import sys
from tempfile import TemporaryDirectory
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', type=Path, default=Path.cwd())
    parser.add_argument('--motion', choices=('on', 'off'), default='on')
    args = parser.parse_args()
    if not sys.platform.startswith('linux'):
        parser.error('This fixture uses Linux XDG configuration and /proc RSS.')
    with TemporaryDirectory(prefix='torproxy-bench-') as directory:
        for key in ('CONFIG', 'STATE', 'DATA', 'CACHE'):
            os.environ[f'XDG_{key}_HOME'] = str(Path(directory) / key.lower())
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        sys.path.insert(0, str(args.project.resolve() / 'src'))
        run(args.motion == 'on')


def run(motion):
    clock = time.perf_counter
    start = clock()
    from PySide6.QtCore import QEventLoop, QTimer, Qt, qVersion
    from PySide6.QtWidgets import QApplication, QWidget
    from config import CONFIG
    import ui
    from ui_.window.i18n import install_language_support

    imported = clock()
    app = QApplication([])
    CONFIG.load()
    CONFIG.update_many({'mode': 'dark', 'theme_preference': 'dark'})
    install_language_support(app, 'en')
    if hasattr(ui, 'system_animations_enabled'):
        ui.system_animations_enabled = lambda: motion
    app.setStyleSheet(ui._theme_stylesheet('dark'))
    ready = clock()
    window = ui.Window()
    constructed = clock()
    window.show()
    app.processEvents()
    shown = clock()

    def ms(seconds):
        return round(seconds * 1000, 1)

    def rss():
        return int(next(line.split()[1] for line in Path('/proc/self/status')
                        .read_text().splitlines() if line.startswith('VmRSS:'))) / 1024

    def pump(milliseconds):
        loop = QEventLoop()
        QTimer.singleShot(milliseconds, loop.quit)
        loop.exec()

    def wait_for(predicate):
        deadline = clock() + 10
        while not predicate():
            if clock() >= deadline:
                raise RuntimeError('Timed out waiting for UI state')
            pump(1)

    timer = QTimer(window)
    timer.setTimerType(Qt.TimerType.PreciseTimer)
    timer.setInterval(5)
    ticks = []
    timer.timeout.connect(lambda: ticks.append(clock()))
    timer.start()

    def switch():
        target = 'light' if CONFIG['mode'] == 'dark' else 'dark'
        ticks.clear()
        t = clock()
        assert window._set_theme(target, preference=target)
        returned = clock()
        pump(1)
        wait_for(lambda: CONFIG['mode'] == target and getattr(window, '_theme_reveal', None) is None
                 and window._benchmark_shell_mode == target)
        app.processEvents()
        finished = clock()
        samples = [t, *ticks, finished]
        return {'handler_ms': ms(returned-t), 'settled_ms': ms(finished-t),
                'max_heartbeat_gap_ms': ms(max(b-a for a, b in zip(samples, samples[1:])))}

    original_shell = window._apply_shell_styles
    def apply_shell(mode=None, **kwargs):
        original_shell(mode, **kwargs)
        window._benchmark_shell_mode = mode
    window._apply_shell_styles = apply_shell

    def report_switches():
        samples = [switch() for _ in range(6)]
        return {key: statistics.median([s[key] for s in samples]) for key in samples[0]}

    result = {'qt': qVersion(), 'platform': app.platformName(), 'motion': motion,
              'startup_ms': {'imports': ms(imported-start), 'config_and_style': ms(ready-imported),
                             'window': ms(constructed-ready), 'show_and_pump': ms(shown-constructed),
                             'total': ms(shown-start)}, 'home_rss_mib': round(rss(), 1)}
    result['home_theme'] = report_switches()
    # Isolate page construction from the omitted deferred Home service startup.
    window.proxyWidget._core_preparation_complete = True
    t = clock()
    window._show_page(window.PAGE_SETTINGS)
    wait_for(lambda: window.settingWidget is not None and window.settingWidget.isVisible())
    app.processEvents()
    result['settings_first_visit_ms'] = ms(clock()-t)
    pump(1500)
    settings = window.settingWidget
    result['settings_ready_tabs_at_1500ms'] = len(settings._settings_initialized)
    result['settings_rss_mib'] = round(rss(), 1)
    result['settings_widgets'] = len(settings.findChildren(QWidget))
    result['settings_theme'] = report_switches()
    t = clock()
    settings._set_settings_page(settings.PRIVACY_PAGE_INDEX)
    wait_for(lambda: settings.PRIVACY_PAGE_INDEX in settings._settings_initialized)
    app.processEvents()
    result['privacy_open_ms_after_settings_idle'] = ms(clock()-t)
    result['privacy_rss_mib'] = round(rss(), 1)
    print(json.dumps(result, indent=2), flush=True)
    window._page_import_pool.waitForDone()
    window.hide()


if __name__ == '__main__':
    main()
