"""Isolated UI benchmark; run from either checkout with the same Qt build.

python /path/to/benchmark_ui.py --project . --motion on
This does not launch Tor or run deferred service startup. It uses isolated
per-user directories and reports process RSS (not Python heap size).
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
    if not (sys.platform.startswith('linux') or sys.platform == 'win32'):
        parser.error('This fixture supports Linux and Windows.')
    with TemporaryDirectory(prefix='torproxy-bench-') as directory:
        if sys.platform == 'win32':
            os.environ['APPDATA'] = str(Path(directory) / 'roaming')
            os.environ['LOCALAPPDATA'] = str(Path(directory) / 'local')
        else:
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
        if sys.platform == 'win32':
            import psutil

            return psutil.Process().memory_info().rss / (1024 * 1024)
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
    phase_times = {}

    def track(obj, method, key):
        original = getattr(obj, method)

        def measured(*args, **kwargs):
            t = clock()
            try:
                return original(*args, **kwargs)
            finally:
                phase_times[key] = phase_times.get(key, 0) + (clock() - t)
        setattr(obj, method, measured)

    def switch():
        target = 'light' if CONFIG['mode'] == 'dark' else 'dark'
        ticks.clear()
        phase_times.clear()
        t = clock()
        if not window._set_theme(target, preference=target):
            raise RuntimeError(f'Could not select {target} mode')
        returned = clock()
        pump(1)
        wait_for(lambda: CONFIG['mode'] == target and getattr(window, '_theme_reveal', None) is None
                 and window._benchmark_shell_mode == target)
        app.processEvents()
        finished = clock()
        samples = [t, *ticks, finished]
        return {'handler_ms': ms(returned-t), 'settled_ms': ms(finished-t),
                'max_heartbeat_gap_ms': ms(max(b-a for a, b in zip(samples, samples[1:]))),
                **{key: ms(value) for key, value in phase_times.items()}}

    original_shell = window._apply_shell_styles

    def apply_shell(mode=None, **kwargs):
        original_shell(mode, **kwargs)
        window._benchmark_shell_mode = mode

    window._benchmark_shell_mode = CONFIG['mode']
    window._apply_shell_styles = apply_shell
    track(window, '_apply_shell_styles', 'shell_ms')
    track(window.menu_bar, 'setStyleSheet', 'menu_bar_qss_ms')
    for menu_name in ('updates_menu', 'notifications_menu'):
        menu = getattr(window, menu_name, None)
        if menu is not None:
            track(menu, 'setStyleSheet', f'{menu_name}_qss_ms')
    title_bar = getattr(window, 'title_bar', None)
    if title_bar is not None:
        track(title_bar, 'setStyleSheet', 'title_bar_qss_ms')
    track(window.proxyWidget, '_apply_home_theme', 'home_ms')
    track(window, 'grab', 'grab_ms')

    def report_switches():
        samples = [switch() for _ in range(6)]
        return {key: round(statistics.median(s.get(key, 0) for s in samples), 2)
                for key in sorted(set().union(*samples))}

    result = {'qt': qVersion(), 'platform': app.platformName(), 'motion': motion,
              'startup_ms': {'imports': ms(imported-start), 'config_and_style': ms(ready-imported),
                             'window': ms(constructed-ready), 'show_and_pump': ms(shown-constructed),
                             'total': ms(shown-start)}, 'home_rss_mib': round(rss(), 1)}
    result['event_log_materialized_at_home_frame'] = (
        window.proxyWidget.logs_widget.is_materialized
    )
    event_log_started = clock()
    window.proxyWidget.show_logs()
    app.processEvents()
    result['event_log_first_open_ms'] = ms(clock() - event_log_started)
    result['event_log_materialized_after_open'] = (
        window.proxyWidget.logs_widget.is_materialized
    )
    window.proxyWidget.show_logs()
    pump(250)
    result['home_theme'] = report_switches()
    # Isolate page construction from the omitted deferred Home service startup.
    window.proxyWidget._core_preparation_complete = True
    t = clock()
    window._show_page(window.PAGE_SETTINGS)
    wait_for(lambda: window.settingWidget is not None and window.settingWidget.isVisible())
    app.processEvents()
    result['settings_first_visit_ms'] = ms(clock()-t)
    settings = window.settingWidget
    track(settings, 'apply_theme', 'settings_apply_ms')
    track(settings, '_apply_active_settings_stylesheet', 'settings_active_style_ms')
    track(settings, '_ensure_settings_page_initialized', 'settings_build_ms')
    track(settings, '_initialize_privacy_tab', 'privacy_subpage_build_ms')
    # Compare steady-state switching with all tabs loaded, independently of warm-up policy.
    ticks.clear()
    phase_times.clear()
    t = clock()
    pump(1500)
    result['settings_idle'] = {
        'elapsed_ms': ms(clock() - t),
        'build_ms': ms(phase_times.get('settings_build_ms', 0)),
        'retheme_ms': ms(phase_times.get('settings_apply_ms', 0)),
        'max_heartbeat_gap_ms': ms(max((b-a for a, b in zip(ticks, ticks[1:])), default=0)),
    }
    result['settings_ready_tabs_at_1500ms'] = len(settings._settings_initialized)
    result['settings_rss_mib'] = round(rss(), 1)
    result['settings_widgets'] = len(settings.findChildren(QWidget))
    privacy_started = clock()
    settings._set_settings_page(settings.PRIVACY_PAGE_INDEX)
    wait_for(lambda: settings.PRIVACY_PAGE_INDEX in settings._settings_initialized)
    app.processEvents()
    result['privacy_container_open_ms'] = ms(clock()-privacy_started)
    wait_for(lambda: settings.block_hosts_page is not None)
    result['privacy_first_tab_total_ms'] = ms(clock()-privacy_started)
    privacy_tab_builds = {}
    for tab_index, attribute in ((1, 'exclude_hosts_page'), (2, 'exclude_apps_page')):
        tab_started = clock()
        settings.privacy_tabs.setCurrentIndex(tab_index)
        wait_for(lambda name=attribute: getattr(settings, name) is not None)
        privacy_tab_builds[str(tab_index)] = ms(clock()-tab_started)
    result['privacy_later_tab_open_ms'] = privacy_tab_builds
    result['privacy_rss_mib'] = round(rss(), 1)
    for index in range(settings.page_setting.count()):
        if index not in settings._settings_initialized:
            settings._set_settings_page(index)
            wait_for(lambda selected=index: selected in settings._settings_initialized)
    settings._set_settings_page(0)
    app.processEvents()
    result['settings_theme_all_tabs_built'] = report_switches()
    print(json.dumps(result, indent=2), flush=True)
    window._page_import_pool.waitForDone()
    window.hide()


if __name__ == '__main__':
    main()
