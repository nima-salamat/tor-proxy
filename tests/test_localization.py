from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def test_persian_translates_ui_labels_and_preserves_ltr_layout():
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QLabel

    from ui_.window.i18n import LanguageManager

    app = QApplication.instance() or QApplication([])
    previous_direction = app.layoutDirection()
    previous_font = app.font()
    manager = LanguageManager(app, "fa")
    label = QLabel("Disconnect")

    try:
        manager.translate_tree(label)

        assert label.text() == "قطع اتصال"
        assert app.layoutDirection() == Qt.LayoutDirection.LeftToRight

        manager.set_language("en")
        assert label.text() == "Disconnect"
        assert app.layoutDirection() == Qt.LayoutDirection.LeftToRight
    finally:
        app.removeEventFilter(manager)
        app.setFont(previous_font)
        app.setLayoutDirection(previous_direction)


def test_persian_translation_keeps_technical_values_and_translates_dynamic_counts():
    from ui_.window.i18n import translate_text

    assert translate_text("0 bridges", "fa") == "0 پل"
    assert translate_text("3 profiles", "fa") == "3 پروفایل"
    assert translate_text("2 / 5 rules", "fa") == "2 / 5 قانون"
    assert translate_text("2 installed bundle(s)", "fa") == "2 بستهٔ نصب‌شده"

    assert translate_text("SOCKS5", "fa") == "SOCKS5"
    assert translate_text("127.0.0.1:9050", "fa") == "127.0.0.1:9050"
    assert translate_text("Disconnect", "en") == "Disconnect"



def test_persian_system_tray_term_remains_english():
    from ui_.window.i18n import translate_text

    assert translate_text(
        "Set the system proxy when Tor connects and restore the previous settings when Tor disconnects. Turn this off to use the manual Set and Clear controls on Home or in the tray menu. Turning it off does not change a proxy that is already active.",
        "fa",
    ) == (
        "با اتصال Tor پراکسی سیستم را فعال و با قطع اتصال، تنظیمات قبلی را بازیابی می‌کند. "
        "برای کنترل دستی از دکمه‌های Set و Clear در صفحهٔ خانه یا منوی System Tray استفاده کنید. "
        "خاموش‌کردن این گزینه پراکسی فعال را تغییر نمی‌دهد."
    )
    assert translate_text("Pin to tray", "fa") == "فرستادن به System Tray"
    assert translate_text(
        "Hide TorProxy to the system tray", "fa"
    ) == "فرستادن TorProxy به System Tray"

def test_persian_button_text_is_rtl_isolated_without_moving_its_icon():
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QPushButton, QWidget
    from PySide6.QtGui import QIcon

    from ui_.window.i18n import LanguageManager

    app = QApplication.instance() or QApplication([])
    previous_direction = app.layoutDirection()
    previous_font = app.font()
    manager = LanguageManager(app, "fa")
    parent = QWidget()
    parent.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
    button = QPushButton("Disconnect", parent)
    button.setIcon(QIcon())

    try:
        manager.translate_tree(parent)
        assert button.text() == "\u2067قطع اتصال\u2069"
        assert button.layoutDirection() == Qt.LayoutDirection.LeftToRight

        manager.set_language("en")
        assert button.text() == "Disconnect"
        assert button.layoutDirection() == Qt.LayoutDirection.LeftToRight
    finally:
        app.removeEventFilter(manager)
        app.setFont(previous_font)
        app.setLayoutDirection(previous_direction)


def test_managed_dynamic_button_and_label_text_do_not_toggle_on_refresh():
    from PySide6.QtWidgets import QApplication, QLabel, QPushButton

    from ui_.window.i18n import LanguageManager, set_localized_text

    app = QApplication.instance() or QApplication([])
    previous_direction = app.layoutDirection()
    previous_font = app.font()
    previous_manager = getattr(app, "_torproxy_language_manager", None)
    manager = LanguageManager(app, "fa")
    setattr(app, "_torproxy_language_manager", manager)
    button = QPushButton()
    label = QLabel()

    try:
        set_localized_text(button, "Waiting for Tor")
        set_localized_text(label, "PROXY STOPPED")
        expected_button = "\u2067در انتظار Tor\u2069"
        expected_label = "پراکسی متوقف است"
        assert button.text() == expected_button
        assert label.text() == expected_label

        for _ in range(5):
            set_localized_text(button, "Waiting for Tor")
            set_localized_text(label, "PROXY STOPPED")
            assert button.text() == expected_button
            assert label.text() == expected_label

        manager.set_language("en")
        assert button.text() == "Waiting for Tor"
        assert label.text() == "PROXY STOPPED"
    finally:
        app.removeEventFilter(manager)
        if previous_manager is None:
            try:
                delattr(app, "_torproxy_language_manager")
            except AttributeError:
                pass
        else:
            setattr(app, "_torproxy_language_manager", previous_manager)
        app.setFont(previous_font)
        app.setLayoutDirection(previous_direction)


def test_rule_translation_uses_common_persian_host_rule_term():
    from ui_.window.i18n import translate_text

    assert translate_text("Add rule", "fa") == "افزودن قانون"
    assert translate_text("Invalid host rule", "fa") == "قانون میزبان معتبر نیست"
    assert translate_text("2 / 5 rules", "fa") == "2 / 5 قانون"



def test_persian_translations_avoid_ambiguous_literal_host_rule_wording():
    from ui_.window.i18n import _FA, translate_text

    assert not any("قاعده" in value for value in _FA.values())
    assert translate_text("1 rule", "fa") == "1 قانون"
    assert translate_text("4 rules", "fa") == "4 قانون"
    assert translate_text("Check for updates", "fa") == "بررسی نسخهٔ جدید"
    assert translate_text("No updates available.", "fa") == "نسخهٔ جدیدی در دسترس نیست."


def test_custom_tor_and_developer_tor_copy_uses_natural_persian_labels():
    from ui_.window.i18n import translate_text

    assert translate_text("Port", "fa") == "پورت"
    assert translate_text("Ports", "fa") == "پورت‌ها"
    assert translate_text("SOCKS port", "fa") == "پورت SOCKS"
    assert translate_text("Proxy port", "fa") == "پورت پراکسی"
    assert translate_text("No isolated Tor profiles yet. Add one to create a separate Tor instance.", "fa") == (
        "هنوز هیچ پروفایل Tor سفارشی نساخته‌اید. برای شروع، یک پروفایل جدید بسازید."
    )
    assert translate_text("No Onion Services yet. Create one to publish a local web application.", "fa") == (
        "هنوز هیچ سرویس Onion نساخته‌اید. برای انتشار برنامهٔ محلی خود، یک سرویس بسازید."
    )
    assert translate_text("No services match the current search or state filter.", "fa") == (
        "با جست‌وجو یا فیلتر وضعیت فعلی، سرویسی پیدا نشد."
    )


def test_numeric_control_suffixes_are_localized_without_changing_values():
    from PySide6.QtWidgets import QApplication, QSpinBox
    from ui_.window.i18n import LanguageManager

    app = QApplication.instance() or QApplication([])
    previous_font = app.font()
    previous_direction = app.layoutDirection()
    manager = LanguageManager(app, "fa")
    spin = QSpinBox()
    spin.setSuffix(" instances")
    try:
        manager.translate_tree(spin)
        assert spin.suffix() == " نمونه"
        manager.set_language("en")
        assert spin.suffix() == " instances"
    finally:
        app.removeEventFilter(manager)
        app.setFont(previous_font)
        app.setLayoutDirection(previous_direction)


def test_custom_tor_and_developer_tor_form_help_and_placeholders_are_translated():
    from ui_.window.i18n import translate_text

    pairs = {
        "Profile ID": "شناسهٔ پروفایل",
        "Display name": "نام نمایشی",
        "Tor Expert Bundle": "بستهٔ تخصصی Tor",
        "A readable name": "یک نام قابل‌تشخیص",
        "Publish a local development service through its own v3 Onion address. Only loopback targets are accepted; start your web server before enabling the service.": (
            "سرویس محلی خود را با یک نشانی مستقل Onion نسخهٔ ۳ منتشر کنید. فقط نشانی‌های loopback پذیرفته می‌شوند؛ پیش از فعال‌کردن سرویس، وب‌سرور محلی را اجرا کنید."
        ),
        "WebTunnel SNI imitation": "شبیه‌سازی SNI در WebTunnel",
        "Connection mode": "حالت اتصال",
        "No isolated Tor profiles yet. Add one to create a separate Tor instance.": (
            "هنوز هیچ پروفایل Tor سفارشی نساخته‌اید. برای شروع، یک پروفایل جدید بسازید."
        ),
        "No Onion Services yet. Create one to publish a local web application.": (
            "هنوز هیچ سرویس Onion نساخته‌اید. برای انتشار برنامهٔ محلی خود، یک سرویس بسازید."
        ),
    }
    for source, expected in pairs.items():
        assert translate_text(source, "fa") == expected


def test_custom_tor_and_developer_tor_tooltips_have_persian_translations():
    from ui_.window.i18n import translate_text

    pairs = {
        "Copy the loopback SOCKS endpoint for this isolated Tor profile.": "کپی نشانی محلی SOCKS برای این پروفایل مستقل Tor.",
        "Stop this service, including cancelling an ongoing startup.": "این سرویس را متوقف می‌کند و در صورت در حال اجرا بودن فرایند شروع، آن را نیز لغو می‌کند.",
        "Immediately terminate the managed Tor process. Use if normal Stop does not complete.": "پردازهٔ Tor تحت مدیریت را فوراً خاتمه می‌دهد. اگر توقف عادی کامل نشد، از این گزینه استفاده کنید.",
        "View this service's live Tor log, including startup output.": "گزارش زندهٔ Tor این سرویس، از جمله خروجی زمان شروع را نمایش می‌دهد.",
        "Copy Onion address": "کپی نشانی Onion",
        "Show Onion address as a QR code": "نمایش نشانی Onion به‌صورت کد QR",
        "Open request and traffic history for this Onion Service": "نمایش تاریخچهٔ درخواست‌ها و ترافیک این سرویس Onion",
        "Rotate the identity. A running service is stopped and republished with a short interruption.": "هویت سرویس را عوض می‌کند. سرویس در حال اجرا برای مدت کوتاهی متوقف و سپس با نشانی تازه منتشر می‌شود.",
        "Switch between dark and light themes": "تغییر بین تم روشن و تیره",
        "Check GitHub for the latest stable sing-box release.": "بررسی GitHub برای یافتن جدیدترین نسخهٔ پایدار sing-box",
    }
    for source, expected in pairs.items():
        assert translate_text(source, "fa") == expected


def test_application_name_stays_literal_and_menu_help_is_translated():
    from ui_.window.i18n import _FA, translate_text

    assert translate_text("TorProxy", "fa") == "TorProxy"
    assert translate_text("TorProxy application icon", "fa") == "نماد برنامهٔ TorProxy"
    assert translate_text("You're all caught up", "fa") == "فعلاً اعلان تازه‌ای ندارید."
    assert translate_text("Follow the operating system appearance", "fa") == "پیروی از ظاهر سیستم‌عامل"
    assert translate_text("Always use the light theme", "fa") == "همیشه از تم روشن استفاده شود"
    assert translate_text("Always use the dark theme", "fa") == "همیشه از تم تیره استفاده شود"
    assert all("تورپراکسی" not in value for value in _FA.values())


def test_excluded_hosts_use_common_direct_connection_wording():
    from ui_.window.i18n import translate_text

    assert translate_text("Exclude Host", "fa") == "اتصال مستقیم میزبان"
    assert translate_text("Excluded Hosts", "fa") == "میزبان‌های با اتصال مستقیم"
    assert translate_text("Add an exclusion", "fa") == "افزودن میزبان با اتصال مستقیم"
    assert translate_text("Search excluded hosts…", "fa") == "جست‌وجوی میزبان‌های با اتصال مستقیم…"
    assert "مستثنا" not in translate_text(
        "No excluded hosts yet. Add a hostname below to create your first rule.", "fa"
    )


def test_runtime_tooltips_are_reconciled_for_combo_spin_and_non_text_widgets():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src/ui_/window/i18n.py").read_text(encoding="utf-8")

    assert "QAbstractSpinBox, QTextEdit, QPlainTextEdit, QProgressBar," in source
    assert 'self._translate_property(watched, "toolTip", "setToolTip")' in source
    assert 'self._read(watched, "toolTip")' in source


def test_direct_connect_wording_has_no_obsolete_exclusion_term():
    from ui_.window.i18n import translate_text

    for source in (
        "Exclude Host",
        "Excluded Hosts",
        "Search excluded hosts…",
        "No excluded hosts yet. Add a hostname below to create your first rule.",
    ):
        assert "مستثنا" not in translate_text(source, "fa")


def test_main_navigation_hover_help_is_fully_persian_and_keeps_shortcuts():
    from ui_.window.i18n import translate_text

    pairs = {
        "Home (Ctrl+H)": "خانه (Ctrl+H)",
        "Settings (Ctrl+S)": "تنظیمات (Ctrl+S)",
        "Host Onion Services with an isolated Tor runtime (Ctrl+Alt+D)": (
            "میزبانی سرویس‌های Onion در محیط اجرای مستقل Tor (Ctrl+Alt+D)"
        ),
        "Manage independent Tor services and profiles (Ctrl+Alt+T)": (
            "مدیریت سرویس‌ها و پروفایل‌های مستقل Tor (Ctrl+Alt+T)"
        ),
        "Keyboard shortcuts (F1)": "میانبرهای صفحه‌کلید (F1)",
    }
    for source, expected in pairs.items():
        assert translate_text(source, "fa") == expected


def test_global_tor_status_chip_translates_runtime_states():
    from ui_.window.i18n import translate_text

    pairs = {
        "●  Initializing": "●  در حال راه‌اندازی",
        "●  Bootstrapping": "●  در حال برقراری اتصال اولیه",
        "●  Ready": "●  آماده",
        "●  Stopped": "●  متوقف",
        "●  Failed": "●  ناموفق",
        "●  Stopping": "●  در حال توقف",
        "●  Starting": "●  در حال شروع",
    }
    for source, expected in pairs.items():
        assert translate_text(source, "fa") == expected


def test_settings_runtime_statuses_translate_without_touching_endpoints():
    from ui_.window.i18n import translate_text

    pairs = {
        "Listening · 127.0.0.1:9050 · waiting for a verified Tor network connection.": (
            "در حال گوش‌دادن روی 127.0.0.1:9050 · تا تأیید اتصال Tor به شبکه منتظر بمانید."
        ),
        "Disabled · Tor SOCKS and System Tunnel are unaffected.": (
            "غیرفعال · SOCKS مربوط به Tor و تونل سیستم بدون تغییر به کار خود ادامه می‌دهند."
        ),
        "Verified · HTTP CONNECT reached an external HTTPS endpoint through Tor.": (
            "تأیید شد · درخواست HTTP CONNECT از طریق Tor به یک مقصد HTTPS خارجی رسید."
        ),
        "Test incomplete · no Tor exit response was verified.": (
            "آزمایش کامل نشد · پاسخ خروجی Tor تأیید نشد."
        ),
    }
    for source, expected in pairs.items():
        assert translate_text(source, "fa") == expected


def test_dynamic_host_and_port_messages_are_translated_naturally():
    from ui_.window.i18n import translate_text

    assert translate_text("Remove 'example.org' from blocked hosts?", "fa") == (
        "میزبان «example.org» از فهرست میزبان‌های مسدودشده حذف شود؟"
    )
    assert translate_text(
        "Added example.org. Saved. New SOCKS5 and HTTP proxy connections use it immediately; "
        "System Tunnel loads it on its next start.",
        "fa",
    ) == (
        "میزبان example.org اضافه و تغییرات ذخیره شد. اتصال‌های جدید SOCKS5 و پراکسی HTTP "
        "بلافاصله این تغییر را اعمال می‌کنند؛ تونل سیستم آن را در اجرای بعدی بارگذاری می‌کند."
    )
    assert translate_text("Port 9050 is already assigned to enabled setting 'tor_port'.", "fa") == (
        "پورت 9050 از قبل به تنظیم فعال «پورت SOCKS مربوط به Tor» اختصاص یافته است."
    )


def test_custom_tor_bridge_validation_details_are_natural_persian():
    from ui_.window.i18n import translate_text

    source = (
        "Could not use 1 bridge item(s). Item 1: A bridge must contain an address and port. "
        "Copy the complete bridge line from Tor's bridge source. Fingerprints, when present, "
        "must be 40 hex characters. A direct bridge without a transport label is accepted, "
        "and IPv6 endpoints are normalized automatically. The last valid saved bridge list "
        "remains active until the input is fixed."
    )
    translated = translate_text(source, "fa")
    assert translated.startswith(
        "استفاده از 1 رکورد پل ممکن نیست. رکورد 1: رکورد پل باید نشانی و پورت داشته باشد."
    )
    assert "اثر انگشت" in translated
    assert "IPv6" in translated
    assert "آخرین پل‌های معتبر ذخیره‌شده" in translated
    assert "Could not use" not in translated
    assert "A bridge must" not in translated


def test_settings_bridge_errors_and_tor_socks_port_conflicts_are_localized():
    from ui_.window.i18n import translate_text

    assert translate_text(
        "One or more bridge records are invalid. Item 2: Bridge ports must be between 1 and 65535.",
        "fa",
    ) == (
        "یک یا چند رکورد پل معتبر نیستند. رکورد 2: شمارهٔ پورت پل باید بین ۱ تا ۶۵۵۳۵ باشد."
    )
    assert translate_text(
        "Port 9050 is already assigned to enabled setting 'tor_port'.", "fa"
    ) == "پورت 9050 از قبل به تنظیم فعال «پورت SOCKS مربوط به Tor» اختصاص یافته است."


def test_live_log_status_and_traffic_history_explanation_are_translated():
    from ui_.window.i18n import translate_text

    log_status = translate_text(
        "Streaming · 1,250/2,000 lines visible · 64,000 bytes in file", "fa"
    )
    assert log_status == (
        "دریافت زنده · 1,250 از 2,000 خط قابل نمایش · 64,000 بایت در فایل"
    )
    assert translate_text("Opening log file…", "fa") == "در حال بازکردن فایل گزارش…"
    assert translate_text("Resume stream", "fa") == "ادامهٔ دریافت زنده"

    note = translate_text(
        "The legacy all-time total is preserved; directional history starts with this tracking version. "
        "History records HTTP proxy traffic and cumulative TorProxy TUN adapter counters, with upload and "
        "download shown separately. Minute-level history is kept for up to 180 days; live rate and peak "
        "reset each launch. TUN counters are sampled in the background, independent of this page, and "
        "exclude unrelated system traffic.",
        "fa",
    )
    assert note.startswith("مجموع کل ترافیک از نسخه‌های قبلی حفظ شده است")
    assert "۱۸۰ روز" in note
    assert "TorProxy" in note
    assert "The legacy" not in note


def test_updater_and_system_tunnel_consent_copy_keeps_security_warning():
    from ui_.window.i18n import translate_text

    source = (
        "Tor is not connected. Tor bundle download needs to contact the official Tor distribution service. "
        "Allow this operation to connect directly, outside Tor? Your network provider may see the destination "
        "and traffic metadata. No automatic direct fallback will occur if a Tor connection fails."
    )
    translated = translate_text(source, "fa")
    assert translated.startswith("Tor متصل نیست. برای دریافت بستهٔ Tor باید به سرویس رسمی توزیع Tor متصل شوید.")
    assert "ارائه‌دهندهٔ اینترنت" in translated
    assert "به‌طور خودکار جایگزین نخواهد شد" in translated
    assert "Allow this operation" not in translated


def test_dynamic_download_dialogs_preserve_archive_names_and_versions():
    from ui_.window.i18n import translate_text

    source = "Delete this verified local bundle and its downloaded archive?\n\nTor Expert Bundle 15.0.2.tar.gz"
    assert translate_text(source, "fa") == (
        "بستهٔ محلی تأییدشده و آرشیو دریافت‌شدهٔ آن حذف شوند؟\n\nTor Expert Bundle 15.0.2.tar.gz"
    )
    assert translate_text(
        "Latest verified stable release: v15.0.2", "fa"
    ) == "جدیدترین نسخهٔ پایدارِ تأییدشده: v15.0.2"


def test_event_log_browser_picker_and_shortcut_capture_copy_are_localized():
    from ui_.window.i18n import translate_text

    assert translate_text("EVENT LOG", "fa") == "گزارش رویدادها"
    assert translate_text("Live Tor and proxy events", "fa") == "رویدادهای زندهٔ Tor و پراکسی"
    assert translate_text("TOR READY", "fa") == "Tor آماده است"
    assert translate_text("2 browsers found", "fa") == "2 مرورگر پیدا شد"
    assert translate_text("3 of 5 cached", "fa") == "3 از 5 مرورگر ذخیره‌شده"
    assert translate_text("CURRENT  ·  Ctrl+Alt+T", "fa") == "میانبر فعلی · Ctrl+Alt+T"
    assert translate_text("●  LISTENING FOR INPUT", "fa") == "●  در انتظار دریافت کلید"
    assert translate_text("✓  COMBINATION CAPTURED", "fa") == "✓  ترکیب ثبت شد"
    assert translate_text("Maximize", "fa") == "بیشینه‌سازی"


def test_global_status_tooltip_keeps_changing_error_separate_from_persian_help():
    from ui_.window.i18n import translate_text

    source = (
        "Tor bootstrap failed. "
        "State is derived from TorRunner lifecycle and bootstrap/control-port checks. "
        "A running local HTTP proxy alone is not shown as Tor-ready."
    )
    translated = translate_text(source, "fa")
    assert translated.startswith("راه‌اندازی اولیهٔ Tor ناموفق بود.")
    assert "وضعیت بر اساس چرخهٔ اجرای TorRunner" in translated
    assert "آماده بودن Tor نیست" in translated


def test_notification_count_and_deferred_page_states_translate_dynamically():
    from ui_.window.i18n import translate_text

    assert translate_text("4 stored notifications", "fa") == "4 اعلان ذخیره‌شده"
    assert translate_text(
        "This section will prepare automatically after Home is ready.", "fa"
    ) == "این بخش پس از آماده‌شدن صفحهٔ خانه به‌صورت خودکار آماده می‌شود."
    assert translate_text(
        "Preparing this section. It will appear here automatically when it is ready.", "fa"
    ) == "این بخش در حال آماده‌سازی است و پس از تکمیل، به‌طور خودکار همین‌جا نمایش داده می‌شود."
    assert translate_text(
        "Settings could not be loaded", "fa"
    ) == "بارگذاری تنظیمات ممکن نشد"
    tooltip = translate_text(
        "Tor bootstrap failed. State is derived from TorRunner lifecycle and bootstrap/control-port checks. "
        "A running local HTTP proxy alone is not shown as Tor-ready.",
        "fa",
    )
    assert "راه‌اندازی اولیهٔ Tor ناموفق بود." in tooltip
    assert "آماده بودن Tor نیست" in tooltip


def test_custom_tor_live_pool_health_and_profile_labels_stay_persian():
    from ui_.window.i18n import translate_text

    assert translate_text("TOR VERIFIED", "fa") == "اتصال Tor تأیید شد"
    assert translate_text("NO TOR EGRESS", "fa") == "خروجی Tor وجود ندارد"
    assert translate_text("4 profiles", "fa") == "4 پروفایل"
    assert translate_text("4 services", "fa") == "4 سرویس"

    details = translate_text(
        "Primary connection · 1/2 usable instances\n"
        "Instance 1: Tor Check verified · P50 45 ms · PID 231 (verified) · "
        "1 bridge record(s) · 2 active connection(s)",
        "fa",
    )
    assert details.startswith("اتصال اصلی · 1/2 نمونهٔ قابل استفاده")
    assert "نمونهٔ 1" in details
    assert "میانهٔ تأخیر (P50) 45 میلی‌ثانیه" in details
    assert "PID 231 · هویت تأییدشده" in details
    assert "1 رکورد پل" in details


def test_onion_hosting_and_home_runtime_counters_translate_dynamically():
    from ui_.window.i18n import translate_text

    assert translate_text("3 services", "fa") == "3 سرویس"
    assert translate_text("Proxy traffic  ·  12.50 MiB", "fa") == (
        "ترافیک پراکسی  ·  12.50 مگابایت"
    )
    assert translate_text(
        "System proxy active at 127.0.0.1:9050", "fa"
    ) == "پراکسی سیستم روی 127.0.0.1:9050 فعال است."
    assert translate_text(
        "No services match the current search or state filter.", "fa"
    ) == "با جست‌وجو یا فیلتر وضعیت فعلی، سرویسی پیدا نشد."


def test_main_navigation_hover_tooltips_translate_labels_but_preserve_shortcuts():
    from ui_.window.i18n import translate_text

    pairs = {
        "Home (Ctrl+H)": "خانه (Ctrl+H)",
        "Settings (Ctrl+S)": "تنظیمات (Ctrl+S)",
        "Host Onion Services with an isolated Tor runtime (Ctrl+Alt+D)": (
            "میزبانی سرویس‌های Onion در محیط اجرای مستقل Tor (Ctrl+Alt+D)"
        ),
        "Manage independent Tor services and profiles (Ctrl+Alt+T)": (
            "مدیریت سرویس‌ها و پروفایل‌های مستقل Tor (Ctrl+Alt+T)"
        ),
    }
    for source, expected in pairs.items():
        assert translate_text(source, "fa") == expected


def test_qr_display_and_live_bridge_camera_scanner_are_localized():
    from ui_.window.i18n import translate_text

    assert translate_text("SCAN TO OPEN", "fa") == "برای بازکردن اسکن کنید"
    assert translate_text("CONNECTING", "fa") == "در حال اتصال"
    assert translate_text("QR FOUND", "fa") == "کد QR پیدا شد"
    assert translate_text("NOT A BRIDGE", "fa") == "کد پل نیست"
    assert translate_text(
        "Found 2 Tor bridge lines. Review the result below.", "fa"
    ) == "2 خط پل Tor پیدا شد. نتیجه را در بخش زیر بررسی کنید."
    assert translate_text("2 verified bridge line(s)", "fa") == "2 خط پل تأییدشده"
    assert translate_text(
        "Detected bridges · 2", "fa"
    ) == "پل‌های شناسایی‌شده · 2"
    assert translate_text(
        "MSMF · Live preview. Center the QR code in the frame.", "fa"
    ) == "MSMF · پیش‌نمایش زنده. کد QR را در مرکز کادر قرار دهید."


def test_missing_settings_descriptions_and_long_security_copy_are_translated():
    from ui_.window.i18n import translate_text

    bridge_cleanup = translate_text(
        "OFF by default. When enabled, TorProxy checks multiple bridges independently before connecting, "
        "and may run one fresh check if the real Tor bootstrap times out. Startup can take longer. "
        "Only explicit per-bridge dial failures are eligible for removal, and only if at least one other "
        "bridge completes Tor bootstrap. Unsupported Lyrebird/TLS options, generic SOCKS errors, DNS-leak "
        "warnings, missing relay descriptors, and inconclusive results preserve the list. If every check "
        "fails or is uncertain, nothing is deleted and the list remains intact.",
        "fa",
    )
    assert bridge_cleanup.startswith("این قابلیت به‌طور پیش‌فرض خاموش است.")
    assert "هر پل را جداگانه بررسی می‌کند" in bridge_cleanup
    assert "هیچ پلی حذف نمی‌شود" in bridge_cleanup
    assert "OFF by default" not in bridge_cleanup

    http_description = translate_text(
        "When enabled, TorProxy starts an HTTP proxy with the primary Tor session. It is loopback-only "
        "unless LAN access is explicitly enabled below. HTTPS and raw TCP applications use HTTP CONNECT; "
        "the listener is not a direct Internet proxy.",
        "fa",
    )
    assert http_description.startswith("با فعال‌بودن این گزینه، TorProxy")
    assert "HTTP CONNECT" in http_description
    assert "پراکسی مستقیم اینترنت نیست" in http_description

    assert translate_text(
        "Allow HTTP proxy connections from the local network (0.0.0.0)", "fa"
    ) == "اجازهٔ اتصال دستگاه‌های شبکهٔ محلی به پراکسی HTTP (0.0.0.0)"
    assert translate_text(
        "Security: this proxy has no username/password authentication. When enabled, any reachable "
        "device may send traffic through your Tor connection. Do not expose it to the public Internet.",
        "fa",
    ).endswith("آن را در معرض اینترنت عمومی قرار ندهید.")

    listener_ports = translate_text(
        "TorProxy automatically selects and remembers distinct loopback ports. The displayed values are "
        "reused on later launches. Use Fixed only when you want to pin a listener to a manual port; a busy "
        "fixed port is reported instead of silently changed. Port changes are applied on the next connection.",
        "fa",
    )
    assert "پورت‌های محلیِ متمایز" in listener_ports
    assert "از اتصال بعدی اعمال خواهد شد" in listener_ports
    assert "Port changes" not in listener_ports


def test_main_socks_and_openpgp_settings_copy_are_translated():
    from ui_.window.i18n import translate_text

    assert translate_text(
        "This stable port belongs to TorProxy's failover gateway, not to a Tor process. Each Main Tor "
        "worker has its own randomly allocated private SOCKS port. LAN mode binds the gateway to 0.0.0.0 "
        "and requires SOCKS5 username/password authentication for non-local clients.",
        "fa",
    ).startswith("این پورت ثابت متعلق به درگاه جایگزین TorProxy است")
    assert translate_text(
        "Allow Main SOCKS connections from the local network (0.0.0.0)", "fa"
    ) == "اجازهٔ اتصال دستگاه‌های شبکهٔ محلی به درگاه SOCKS اصلی (0.0.0.0)"
    assert translate_text(
        "Verify Tor bundle signatures with OpenPGP (GnuPG)", "fa"
    ) == "بررسی امضای بسته‌های Tor با OpenPGP (GnuPG)"

    signature_details = (
        "OFF (default): TorProxy downloads from the official HTTPS host and safely extracts the archive, "
        "but does not authenticate the publisher's cryptographic signature.\n\n"
        "ON: TorProxy requires the matching detached .asc signature and checks it against Tor's pinned "
        "signing key. A working GnuPG installation is required; missing or invalid signatures stop "
        "installation.\n\n"
        "The same preference applies to manually imported bundles when a matching .asc file is available."
    )
    localized = translate_text(signature_details, "fa")
    assert localized.startswith("خاموش (پیش‌فرض)")
    assert "روشن:" in localized
    assert "نصب GnuPG" in localized
    assert "OFF (default)" not in localized
    assert "ON:" not in localized


def test_system_tunnel_recovery_copy_and_dynamic_main_socks_status_are_fa():
    from ui_.window.i18n import translate_text

    recovery = translate_text(
        "Check for a sing-box process or TUN session left behind by an interrupted TorProxy run. "
        "Cleanup is limited to a process whose saved PID, executable, start time and config identity match. "
        "An untracked adapter or unknown process is never terminated or removed automatically.",
        "fa",
    )
    assert recovery.startswith("وجود پردازهٔ sing-box یا نشست TUN")
    assert "هرگز به‌صورت خودکار متوقف یا حذف نمی‌شود" in recovery
    assert translate_text("No cleanup has been requested.", "fa") == (
        "هنوز درخواستی برای پاک‌سازی ثبت نشده است."
    )
    assert translate_text("Check / clean up", "fa") == "بررسی و پاک‌سازی"

    assert translate_text(
        "Not connected · next Main Tor start will bind 127.0.0.1:9155.", "fa"
    ) == (
        "هنوز اتصال برقرار نیست؛ با راه‌اندازی بعدی Tor اصلی، درگاه 127.0.0.1:9155 فعال می‌شود."
    )
    assert translate_text(
        "Enabled · the listener starts automatically when you connect to Tor.", "fa"
    ) == "فعال است؛ با اتصال به Tor، شنونده به‌طور خودکار راه‌اندازی می‌شود."


def test_theme_is_consistently_called_tem_in_persian():
    from ui_.window.i18n import translate_text

    pairs = {
        "Color theme": "تم",
        "Always use the light theme": "همیشه از تم روشن استفاده شود",
        "Always use the dark theme": "همیشه از تم تیره استفاده شود",
        "Follow your operating system appearance, or choose a fixed light or dark theme.": (
            "از ظاهر سیستم‌عامل پیروی کنید یا تم روشن یا تیرهٔ دلخواه را انتخاب کنید."
        ),
        "Theme preference": "تنظیم تم",
        "Toggle light/dark appearance": "تغییر تم روشن/تیره",
    }
    for source, expected in pairs.items():
        translated = translate_text(source, "fa")
        assert translated == expected
        assert "پوسته" not in translated


def test_global_status_button_uses_one_renderer_without_paint_translation_flicker():
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication, QPushButton, QWidget

    from ui_.window.i18n import LanguageManager, translate_text

    app = QApplication.instance() or QApplication([])
    previous_direction = app.layoutDirection()
    previous_font = app.font()
    manager = LanguageManager(app, "en")

    class _StatusHost(QWidget):
        def __init__(self):
            super().__init__()
            self.status = QPushButton("●  Stopped", self)
            self.status.setObjectName("globalState")
            self.refresh_count = 0

        def _refresh_global_state_button_text(self):
            self.refresh_count += 1
            language = manager.language
            value = translate_text("●  Stopped", language)
            if language == "fa":
                value = chr(0x2067) + value + chr(0x2069)
            self.status.setText(value)

    host = _StatusHost()
    host.show()
    try:
        manager.translate_tree(host)
        assert host.status.text() == "●  Stopped"

        manager.set_language("fa")
        manager.translate_tree(host)
        expected = chr(0x2067) + "●  متوقف" + chr(0x2069)
        assert host.status.text() == expected

        for _ in range(8):
            manager.translate_tree(host)
            assert host.status.text() == expected
            assert manager.eventFilter(
                host.status, QEvent(QEvent.Type.Paint)
            ) is False
            assert host.status.text() == expected

        manager.set_language("en")
        manager.translate_tree(host)
        assert host.status.text() == "●  Stopped"
        assert host.refresh_count >= 2
    finally:
        host.close()
        app.removeEventFilter(manager)
        app.setFont(previous_font)
        app.setLayoutDirection(previous_direction)

