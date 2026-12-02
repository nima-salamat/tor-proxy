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
    assert translate_text("Always use the light theme", "fa") == "همیشه از پوستهٔ روشن استفاده شود"
    assert translate_text("Always use the dark theme", "fa") == "همیشه از پوستهٔ تیره استفاده شود"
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
    source = (repository / "ui_/window/i18n.py").read_text(encoding="utf-8")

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
        "بلافاصله این قاعده را اعمال می‌کنند؛ تونل سیستم آن را در اجرای بعدی بارگذاری می‌کند."
    )
    assert translate_text("Port 9050 is already assigned to enabled setting 'tor_port'.", "fa") == (
        "پورت 9050 از قبل به تنظیم فعال «پورت SOCKS مربوط به Tor» اختصاص یافته است."
    )
