"""Lightweight runtime localization for TorProxy's Qt interface.

The application shell and feature pages keep their existing left-to-right layout.
Only the Settings and Help pages follow Persian right-to-left reading direction.
Protocol values, paths, ports, and logs remain left-to-right.
"""
from __future__ import annotations

import re
import weakref
from typing import Any

from PySide6.QtCore import QEvent, QObject, QTimer, Qt
from PySide6.QtGui import QAction, QFont
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QGroupBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QMenu,
    QMenuBar,
    QPlainTextEdit,
    QProgressBar,
    QSystemTrayIcon,
    QTabWidget,
    QTableWidget,
    QTextEdit,
    QToolBar,
    QTreeWidget,
    QWidget,
)


_FA = {
    "TorProxy": "TorProxy",
    "Home": "خانه",
    "Settings": "تنظیمات",
    "Appearance": "ظاهر",
    "Color theme": "تم",
    "Light and dark mode": "حالت روشن و تیره",
    "Visual theme": "تم ظاهری",
    "Connect button image": "تصویر دکمهٔ اتصال",
    "Show image": "نمایش تصویر",
    "Show the TorProxy icon on the Home Connect and Disconnect button.": "نمایش آیکون TorProxy روی دکمهٔ اتصال و قطع اتصال در صفحهٔ خانه.",
    "Choose a color palette and Connect animation. Works in light and dark mode.": "ترکیب رنگ و پویانمایی دکمهٔ اتصال را انتخاب کنید. در هر دو حالت روشن و تیره کار می‌کند.",
    "Violet": "بنفش",
    "Lagoon": "تالاب",
    "Ember": "اخگر",
    "Glacier": "یخچال طبیعی",
    "Window border thickness": "ضخامت حاشیهٔ پنجره",
    "Automatic system proxy": "پراکسی سیستم خودکار",
    "Set the system proxy when Tor connects and restore the previous settings when Tor disconnects. Turn this off to use the manual Set and Clear controls on Home or in the tray menu. Turning it off does not change a proxy that is already active.": "با اتصال Tor پراکسی سیستم را فعال و با قطع اتصال، تنظیمات قبلی را بازیابی می‌کند. برای کنترل دستی از دکمه‌های Set و Clear در صفحهٔ خانه یا منوی System Tray استفاده کنید. خاموش‌کردن این گزینه پراکسی فعال را تغییر نمی‌دهد.",
    "Manage automatically": "مدیریت خودکار",
    "Automatic mode sets the proxy on Tor connection and restores it on disconnect.": "حالت خودکار با اتصال Tor پراکسی را فعال و هنگام قطع اتصال، تنظیمات قبلی را بازیابی می‌کند.",
    "Manual mode: choose Set, Do not change, or Clear to select the system proxy policy.": "حالت دستی: برای انتخاب سیاست پراکسی سیستم، Set، Do not change یا Clear را انتخاب کنید.",
    "Connect to Tor first, then choose Set system proxy.": "ابتدا به Tor متصل شوید و سپس Set system proxy را انتخاب کنید.",
    "Manual mode · Clear system proxy will be applied when Tor connects.": "حالت دستی · با اتصال Tor، گزینهٔ Clear system proxy اجرا می‌شود.",
    "Manual mode · System proxy will be left unchanged.": "حالت دستی · پراکسی سیستم بدون تغییر باقی می‌ماند.",
    "Manual mode · Set system proxy will be applied when Tor connects.": "حالت دستی · با اتصال Tor، گزینهٔ Set system proxy اجرا می‌شود.",
    "The system proxy will be set after Tor reaches its verified connected state.": "پس از تأیید اتصال Tor، پراکسی سیستم فعال می‌شود.",
    "TorProxy has no active system proxy to restore; existing external settings were left untouched.": "پراکسی فعالی که توسط TorProxy تنظیم شده باشد وجود ندارد؛ تنظیمات برنامه‌های دیگر دست‌نخورده باقی ماند.",
    "System proxy will be set when Tor connects and restored when Tor disconnects.": "با اتصال Tor پراکسی سیستم فعال و با قطع اتصال، تنظیمات قبلی بازیابی می‌شود.",
    "Manual mode · choose Set or Clear to manage the system proxy yourself.": "حالت دستی: برای مدیریت پراکسی سیستم، خودتان Set یا Clear را انتخاب کنید.",
    "System proxy remains active; choose Clear to restore it manually.": "پراکسی سیستم همچنان فعال است؛ برای بازیابی دستی تنظیمات قبلی، Clear را انتخاب کنید.",
    "Adjust the visible outline around the entire TorProxy window. Set to 0 to hide it.": "ضخامت خط دور کل پنجرهٔ TorProxy را تنظیم کنید. برای پنهان‌کردن آن، مقدار را ۰ قرار دهید.",
    "Set to 0 to hide the window border.": "برای پنهان‌کردن حاشیهٔ پنجره، مقدار را ۰ قرار دهید.",
    "Follow your operating system appearance, or choose a fixed light or dark theme.": "از ظاهر سیستم‌عامل پیروی کنید یا تم روشن یا تیرهٔ دلخواه را انتخاب کنید.",
    "System follows your desktop setting and updates when it changes.": "حالت سیستم با ظاهر دسکتاپ هماهنگ می‌شود و با تغییر آن، خودکار عوض می‌شود.",
    "System": "سیستم",
    "Light": "روشن",
    "Dark": "تیره",
    "Follow the operating system appearance": "پیروی از ظاهر سیستم‌عامل",
    "Always use the light theme": "همیشه از تم روشن استفاده شود",
    "Always use the dark theme": "همیشه از تم تیره استفاده شود",
    "Language": "زبان",
    "Application language": "زبان برنامه",
    "Choose the language used by TorProxy. Settings and Help follow the selected language's reading direction; other pages remain left-to-right.": "زبان مورد استفاده در TorProxy را انتخاب کنید. جهت چیدمان تنظیمات و راهنما با زبان انتخابی هماهنگ می‌شود؛ سایر صفحه‌ها چپ‌به‌راست باقی می‌مانند.",
    "English": "انگلیسی",
    "Persian": "فارسی",
    "فارسی": "فارسی",
    "Exit confirmation": "تأیید خروج",
    "Application behavior": "رفتار برنامه",
    "Application logging": "گزارش‌گیری برنامه",
    "Log level": "سطح گزارش‌گیری",
    "Choose how much detail TorProxy writes to its log. Debug mode adds diagnostic detail; review logs before sharing them.": "میزان جزئیات ثبت‌شده در گزارش TorProxy را انتخاب کنید. حالت اشکال‌زدایی اطلاعات بیشتری ثبت می‌کند؛ پیش از اشتراک‌گذاری گزارش‌ها آن‌ها را بازبینی کنید.",
    "Open application log": "باز کردن گزارش برنامه",
    "Application log": "گزارش برنامه",
    "The application log file has not been created yet.": "فایل گزارش برنامه هنوز ایجاد نشده است.",
    "Could not open the application log file.": "باز کردن فایل گزارش برنامه ممکن نبود.",
    "Debug": "اشکال‌زدایی",
    "Info": "اطلاعات",
    "Warning": "هشدار",
    "Error": "خطا",
    "Critical": "بحرانی",
    "Connection behavior": "رفتار اتصال",
    
    "The legacy all-time total is preserved; directional history starts with this tracking version. History records HTTP proxy traffic and cumulative TorProxy TUN adapter counters, with upload and download shown separately. Minute-level history is kept for up to 180 days; live rate and peak reset each launch. TUN counters are sampled in the background, independent of this page, and exclude unrelated system traffic.": "مجموع کل ترافیک از نسخه‌های قبلی حفظ شده است؛ تاریخچهٔ تفکیک‌شده از این نسخهٔ رهگیری آغاز می‌شود. تاریخچه، ترافیک پراکسی HTTP و شمارنده‌های تجمعی آداپتور TUN متعلق به TorProxy را ثبت می‌کند و بارگذاری و دریافت را جداگانه نشان می‌دهد. تاریخچهٔ دقیقه‌ای تا ۱۸۰ روز نگهداری می‌شود؛ نرخ زنده و بیشینه با هر بار اجرای برنامه بازنشانی می‌شوند. شمارنده‌های TUN در پس‌زمینه و مستقل از این صفحه نمونه‌برداری می‌شوند و شامل ترافیک نامرتبط سیستم نیستند.",
    "Ask before shutting down TorProxy. This setting is saved and can be changed later.": "پیش از بستن TorProxy تأیید گرفته شود. این تنظیم ذخیره می‌شود.",
    "Ask before exit": "پیش از خروج سؤال شود",
    "Circuit behavior": "رفتار مدار",
    "These values are used when Tor starts. Changing them while connected applies them on the next connection.": "این مقادیر هنگام شروع Tor استفاده می‌شوند. تغییر آن‌ها هنگام اتصال، از اتصال بعدی اعمال می‌شود.",
    "Max circuit dirtiness (seconds)": "حداکثر مدت استفاده از هر مدار (ثانیه)",
    "New circuit period (seconds)": "فاصلهٔ ساخت مدار تازه (ثانیه)",
    "How long a circuit may be reused before Tor considers building another one.": "مدتی که یک مدار پیش از ساخت مدار جایگزین قابل استفاده است.",
    "Tor's circuit-building interval; this does not automatically request NEWNYM.": "فاصلهٔ زمانی ساخت مدار در Tor؛ این گزینه به‌طور خودکار NEWNYM درخواست نمی‌کند.",
    "Identity changes remain manual. Tor rate-limits NEWNYM; requesting it does not guarantee a new exit IP.": "تغییر هویت همچنان دستی است. Tor تعداد درخواست‌های NEWNYM را محدود می‌کند و درخواست آن، IP خروجی جدید را تضمین نمی‌کند.",
    "Bridge configuration": "پیکربندی پل",
    "Paste complete Tor bridge records below. TorProxy detects adjacent records, fixes spacing, and stores one bridge per line. Each saved bridge appears as its own card so you can copy or remove it separately.": "رکوردهای کامل پل Tor را در این قسمت وارد کنید. TorProxy رکوردهای متوالی را تشخیص می‌دهد، فاصله‌ها را اصلاح می‌کند و هر پل را در یک خط ذخیره می‌کند.",
    "How to get Tor bridges?": "چطور پل‌های Tor را دریافت کنیم؟",
    "Open official Tor Project bridge sources": "باز کردن منابع رسمی دریافت پل Tor",
    "Tor Project bridge website": "وب‌سایت دریافت پل Tor",
    "Telegram bot (@GetBridgesBot)": "بات تلگرام (@GetBridgesBot)",
    "Bridge transport": "نوع انتقال پل",
    "Custom bridge profile": "نمایهٔ پل سفارشی",
    "Bridge mode": "حالت پل",
    "Custom bridge records": "رکوردهای پل سفارشی",
    "Built-in transport": "انتقال‌گر داخلی",
    "Built-in bridge transport": "انتقال‌گر پل داخلی",
    "Built-in Snowflake": "اسنوفلیک داخلی",
    "Built-in Meek": "میک داخلی",
    "Built-in Snowflake (no manual lines)": "اسنوفلیک داخلی (بدون خط پل دستی)",
    "Built-in Meek (no manual lines)": "میک داخلی (بدون خط پل دستی)",
    "Manual direct bridge records": "رکوردهای دستی پل مستقیم",
    "Manual obfs4 records": "رکوردهای دستی obfs4",
    "Manual Snowflake records": "رکوردهای دستی Snowflake",
    "Manual WebTunnel records": "رکوردهای دستی WebTunnel",
    "Manual Meek records (meek_lite)": "رکوردهای دستی Meek (meek_lite)",
    "Mixed manual bridge records": "رکوردهای دستی ترکیبی",
    "Choose one connection mode. Built-in Snowflake and Meek do not need pasted bridge lines; Custom mode does.": "یک حالت اتصال انتخاب کنید. در Snowflake و Meek داخلی نیازی به واردکردن خط پل نیست؛ فقط حالت سفارشی به رکوردهای دستی نیاز دارد.",
    "Uses the preset included in the installed Tor Expert Bundle. Availability is checked when Tor starts.": "از پیش‌تنظیم موجود در Tor Expert Bundle نصب‌شده استفاده می‌کند. موجود بودن آن هنگام شروع Tor بررسی می‌شود.",
    "No manual bridge lines are required in Built-in mode. TorProxy reads the selected preset from the installed Tor Expert Bundle and checks the preset, the transport declaration, and the transport executable before Tor starts. If that bundle does not contain the selected preset, TorProxy reports an error instead of starting with an incomplete configuration.": "در حالت انتقال‌گر داخلی نیازی به واردکردن دستی خط پل نیست. TorProxy پیش‌تنظیم انتخاب‌شده را از Tor Expert Bundle نصب‌شده می‌خواند و پیش از شروع Tor، پیش‌تنظیم، فرمان انتقال‌گر و فایل اجرایی آن را بررسی می‌کند. اگر بستهٔ نصب‌شده پیش‌تنظیم انتخاب‌شده را نداشته باشد، برنامه خطا می‌دهد و با پیکربندی ناقص شروع نمی‌کند.",
    "Bridge mode saved. It will be used the next time Main Tor starts.": "حالت پل ذخیره شد و هنگام شروع بعدی Tor اصلی اعمال می‌شود.",
    "The selected built-in preset could not be saved.": "ذخیرهٔ پیش‌تنظیم داخلی انتخاب‌شده انجام نشد.",
    "Detected from pasted bridge records automatically. Select a type to restore its separately saved bridge list.": "نوع پل از متن واردشده به‌صورت خودکار تشخیص داده می‌شود. با انتخاب هر نوع، فهرست ذخیره‌شدهٔ جداگانهٔ همان نوع بازیابی می‌شود.",
    "Direct (no pluggable transport)": "مستقیم (بدون انتقال‌گر قابل‌جایگزینی)",
    "Snowflake": "اسنوفلیک (Snowflake)",
    "WebTunnel": "وب‌تونل (WebTunnel)",
    "Meek (meek_lite)": "میک (meek_lite)",
    "Mixed transports": "ترکیبی از چند نوع انتقال",
    "Could not open link": "باز کردن پیوند ممکن نبود",
    "Fix the incomplete or unsupported bridge text before switching transport. Your current editor contents were kept.": "پیش از تغییر نوع انتقال، متن ناقص یا پشتیبانی‌نشدهٔ پل را اصلاح کنید. محتوای فعلی ویرایشگر حفظ شد.",
    "Bridge settings could not be saved. Your previous bridge profile remains active.": "ذخیرهٔ تنظیمات پل ممکن نبود. نمایهٔ قبلی همچنان فعال است.",
    "Loaded the selected bridge profile. It will be used the next time Tor starts.": "فهرست ذخیره‌شدهٔ این نوع پل بارگذاری شد و در اجرای بعدی Tor استفاده می‌شود.",
    "WebTunnel SNI imitation (optional)": "شبیه‌سازی SNI در WebTunnel (اختیاری)",
    "Updates": "نسخه‌ها",
    "System Tunnel": "تونل سیستم",
    "Main Tor settings": "تنظیمات اصلی Tor",
    "Recovery": "بازیابی",
    "System proxy integration": "یکپارچگی پراکسی سیستم",
    "Tor runtime configuration": "پیکربندی زمان اجرای Tor",
    "Main Tor worker pool": "مجموعهٔ پردازش‌های اصلی Tor",
    "Bridge processing": "پردازش پل‌ها",
    "STARTUP READINESS": "آمادگی راه‌اندازی",
    "TOR CONNECTION": "اتصال Tor",
    "ENGINE INTEGRITY": "یکپارچگی موتور",
    "PLATFORM": "سیستم‌عامل",
    "Connected and verified": "متصل و تأییدشده",
    "Supported": "پشتیبانی می‌شود",
    "Unsupported": "پشتیبانی نمی‌شود",
    "Checking integrity…": "در حال بررسی یکپارچگی…",
    "Verified": "تأییدشده",
    "Not installed or not verified": "نصب نشده یا تأیید نشده",
    "Tunnel manager unavailable": "مدیر تونل سیستم در دسترس نیست",
    "Keyboard Shortcuts": "میانبرهای صفحه‌کلید",
    "Statistics": "آمار",
    "Custom Tor": "Tor سفارشی",
    "Developer Tor": "Tor توسعه‌دهنده",
    "Connect": "اتصال",
    "Disconnect": "قطع اتصال",
    "Connecting": "در حال اتصال",
    "Connected": "متصل",
    "Connecting to Tor": "در حال اتصال به Tor",
    "TorProxy is preparing the Tor connection.": "TorProxy در حال آماده‌سازی اتصال Tor است.",
    "Connected to Tor": "به Tor متصل شد",
    "Tor is connected and ready.": "اتصال Tor برقرار و آماده است.",
    "Disconnected": "قطع‌شده",
    "Not connected": "متصل نیست",
    "Connection": "اتصال",
    "Connection status": "وضعیت اتصال",
    "Status": "وضعیت",
    "Start": "شروع",
    "Stop": "توقف",
    "Restart": "راه‌اندازی مجدد",
    "Reconnect": "اتصال مجدد",
    "New Identity": "هویت جدید",
    "Request a new Tor circuit": "درخواست مدار جدید Tor",
    "Copy": "کپی",
    "Copied": "کپی شد",
    "Cancel": "لغو",
    "Save": "ذخیره",
    "Apply": "اعمال",
    "Close": "بستن",
    "Exit": "خروج",
    "Quit": "خروج",
    "Open": "باز کردن",
    "Browse": "مرور",
    "Refresh": "تازه‌سازی",
    "Use system proxy": "استفاده از پراکسی سیستم",
    "Retry": "تلاش دوباره",
    "Try again": "تلاش دوباره",
    "Open logs": "باز کردن گزارش‌ها",
    "Logs": "گزارش‌ها",
    "General": "عمومی",
    "Network": "شبکه",
    "Advanced": "پیشرفته",
    "Privacy": "حریم خصوصی",
    "Security": "امنیت",
    "About": "درباره",
    "Help": "راهنما",
    "Enabled": "فعال",
    "Disabled": "غیرفعال",
    "Enable": "فعال‌سازی",
    "Disable": "غیرفعال‌سازی",
    "Automatic": "خودکار",
    "Manual": "دستی",
    "Optional": "اختیاری",
    "Required": "ضروری",
    "Default": "پیش‌فرض",
    "None": "هیچ‌کدام",
    "Unknown": "نامشخص",
    "Available": "در دسترس",
    "Unavailable": "در دسترس نیست",
    "Loading": "در حال بارگذاری",
    "Please wait": "لطفاً صبر کنید",
    "Ready": "آماده",
    "Error": "خطا",
    "Warning": "هشدار",
    "Information": "اطلاعات",
    "Success": "موفق",
    "Failed": "ناموفق",
    "Details": "جزئیات",
    "Name": "نام",
    "Type": "نوع",
    "Port": "درگاه",
    "Host": "میزبان",
    "Address": "نشانی",
    "Path": "مسیر",
    "Value": "مقدار",
    "Description": "توضیحات",
    "Enabled status": "وضعیت فعال‌بودن",
    "Proxy": "پراکسی",
    "HTTP proxy": "پراکسی HTTP",
    "SOCKS proxy": "پراکسی SOCKS",
    "SOCKS5": "SOCKS5",
    "DNS": "DNS",
    "Tor": "Tor",
    "Tor services": "سرویس‌های Tor",
    "Bridge": "پل",
    "Bridges": "پل‌ها",
    "Use bridges": "استفاده از پل‌ها",
    "Add bridge": "افزودن پل",
    "Remove": "حذف",
    "Delete": "حذف",
    "Edit": "ویرایش",
    "Test": "آزمایش",
    "Test connection": "آزمایش اتصال",
    "Check": "بررسی",
    "Check for updates": "بررسی نسخهٔ جدید",
    "Download": "بارگیری",
    "Install": "نصب",
    "Update": "ارتقا",
    "Version": "نسخه",
    "Current version": "نسخهٔ فعلی",
    "Latest version": "آخرین نسخه",
    "No updates available.": "نسخهٔ جدیدی در دسترس نیست.",
    "Settings could not be saved": "تنظیمات ذخیره نشد",
    "Settings could not be saved.": "تنظیمات ذخیره نشد.",
    "Theme preference": "تنظیم تم",
    "Could not save the theme preference.": "ذخیرهٔ تنظیم تم انجام نشد.",
    "Could not save exit confirmation preference.": "ذخیرهٔ تنظیم تأیید خروج انجام نشد.",
    "Could not save the language preference.": "ذخیرهٔ تنظیم زبان انجام نشد.",
    "Configuration error": "خطای پیکربندی",
    "Configuration could not be loaded.": "بارگذاری پیکربندی انجام نشد.",
    "Are you sure?": "آیا مطمئن هستید؟",
    "Are you sure you want to exit TorProxy?": "آیا از خروج از TorProxy مطمئن هستید؟",
    "No": "خیر",
    "Yes": "بله",
    "OK": "تأیید",
    "Confirm": "تأیید",
    "Back": "بازگشت",
    "Next": "بعدی",
    "Previous": "قبلی",
    "Search": "جست‌وجو",
    "Filter": "فیلتر",
    "Clear": "پاک کردن",
    "Select all": "انتخاب همه",
    "Select": "انتخاب",
    "Import": "درون‌ریزی",
    "Export": "برون‌بری",
    "Reset": "بازنشانی",
    "Restore defaults": "بازگردانی پیش‌فرض‌ها",
    "System proxy": "پراکسی سیستم",
    "Replace existing system proxy?": "جایگزینی پراکسی فعلی سیستم؟",
    "The current system proxy ({current}) is active. TorProxy wants to use {target}. Replace it? The current settings will be restored when Tor disconnects.": "پراکسی فعلی سیستم ({current}) فعال است. TorProxy می‌خواهد از {target} استفاده کند. آیا جایگزین شود؟ هنگام قطع اتصال Tor، تنظیمات فعلی بازیابی خواهند شد.",
    "Existing system proxy was left unchanged.": "پراکسی فعلی سیستم بدون تغییر باقی ماند.",
    "Could not save the Do not change system proxy preference. The existing system proxy was left untouched. TorProxy may ask again on the next connection. Details: {error}": "امکان ذخیره ترجیح «پراکسی سیستم تغییر نکند» وجود نداشت. پراکسی فعلی سیستم بدون تغییر باقی ماند. ممکن است TorProxy در اتصال بعدی دوباره سؤال کند. جزئیات: {error}",
    "Set system proxy": "تنظیم پراکسی سیستم",
    "Do not change system proxy": "پراکسی سیستم تغییر نکند",
    "Clear system proxy": "پاک کردن تنظیم پراکسی سیستم",
    "Follow system": "پیروی از سیستم",
    "Use the system proxy": "استفاده از پراکسی سیستم",
    "Kill switch": "قطع اضطراری ارتباط",
    "Enable kill switch": "فعال‌سازی قطع اضطراری ارتباط",
    "Verify Tor signatures": "بررسی امضای Tor",
    "Confirm before exit": "تأیید پیش از خروج",
    "Global shortcut": "میانبر سراسری",
    "Keyboard shortcut": "میانبر صفحه‌کلید",
    "Press the key combination you want to use. The preview updates while you press and hold keys; release the main key, then press Enter to save.": "ترکیب کلید موردنظر را فشار دهید. پیش‌نمایش هم‌زمان با نگه‌داشتن کلیدها تغییر می‌کند؛ کلید اصلی را رها کنید و برای ذخیره Enter را بزنید.",
    "Private connections, simplified": "اتصال خصوصی، ساده‌تر",
    "Couldn't start TorProxy": "TorProxy شروع نشد",
    "The desktop process stopped before it became ready.": "فرایند برنامه پیش از آماده‌شدن متوقف شد.",
    "The desktop experience is preparing.": "محیط برنامه در حال آماده‌سازی است.",
    "Preparing the desktop experience": "در حال آماده‌سازی محیط برنامه",
    "Preparing TorProxy…": "در حال آماده‌سازی TorProxy…",
    "Loading Tor and proxy components…": "در حال بارگذاری اجزای Tor و پراکسی…",
    "Preparing connection services…": "در حال آماده‌سازی سرویس‌های اتصال…",
    "Initializing keyboard shortcuts…": "در حال راه‌اندازی میانبرهای صفحه‌کلید…",
    "Loading Python and desktop components…": "در حال بارگذاری پایتون و اجزای دسکتاپ…",
    "Preparing TorProxy settings…": "در حال آماده‌سازی تنظیمات TorProxy…",
    "STARTUP CHECKS TAKING LONGER…": "بررسی‌های شروع برنامه بیشتر از حد معمول طول کشیده است…",
    "Current stage": "مرحلهٔ فعلی",
    "Elapsed": "زمان سپری‌شده",
    "Loading host rules": "بارگذاری فهرست میزبان‌ها",
    "Checking listener ports": "بررسی درگاه‌های شنونده",
    "Inspecting the Tor installation": "بررسی نصب Tor",
    "Checking the previous system-proxy state": "بررسی وضعیت قبلی پراکسی سیستم",
    "Initializing the system-tunnel manager": "راه‌اندازی مدیر تونل سیستم",
    "Completing startup checks": "تکمیل بررسی‌های شروع برنامه",
    "Loading monthly traffic…": "در حال بارگذاری آمار ترافیک ماهانه…",
    "Monthly traffic unavailable": "آمار ترافیک ماهانه در دسترس نیست",
    "TorProxy is preparing the connection services.": "TorProxy در حال آماده‌سازی سرویس‌های اتصال است.",
    "Connect to the verified Tor service.": "اتصال به سرویس تأییدشدهٔ Tor",
    "Install a Tor Expert Bundle from Updates": "نصب بستهٔ Tor از بخش نسخه‌ها",
    "Retry startup checks": "تلاش دوباره برای بررسی‌های شروع برنامه",
    "System tunnel information is loading in the background.": "اطلاعات تونل سیستم در پس‌زمینه در حال بارگذاری است.",
    "Startup needs attention": "شروع برنامه به بررسی نیاز دارد",
    "Try Close again to attempt cleanup.": "برای تلاش دوباره جهت پاک‌سازی، روی بستن کلیک کنید.",
    "Startup is taking longer than usual — still starting…": "شروع برنامه بیشتر از حد معمول طول کشیده است؛ همچنان در حال شروع…",
    "TorProxy reported a startup failure. Open the log for details.": "TorProxy خطایی هنگام شروع گزارش کرد. برای جزئیات، گزارش را باز کنید.",
    "TorProxy exited before its main window reported READY": "TorProxy پیش از اعلام آماده‌بودن پنجرهٔ اصلی خارج شد",
    "Could not prepare TorProxy's per-user startup paths.": "آماده‌سازی مسیرهای شروع برنامه برای کاربر انجام نشد.",
    "Could not locate the TorProxy launcher.": "لانچر TorProxy پیدا نشد.",
    "The launcher has retained its process reference.": "لانچر همچنان مرجع فرایند را نگه داشته است.",
    "This section will prepare automatically after Home is ready.": "این بخش پس از آماده‌شدن صفحهٔ خانه به‌صورت خودکار آماده می‌شود.",
    "Hide window": "پنهان‌کردن پنجره",
    "SYSTEM PROXY": "پراکسی سیستم",
    "Blocked Hosts": "میزبان‌های مسدودشده",
    "Excluded Hosts": "میزبان‌های با اتصال مستقیم",
    "Excluded Apps": "برنامه‌های مستثناشده",
    "Exclude Apps": "استثنای برنامه‌ها",
    "Explain application exclusions": "توضیح نحوهٔ کار استثنای برنامه‌ها",
    "Exclude Apps Help": "راهنمای استثنای برنامه‌ها",
    "Important": "نکتهٔ مهم",
    "Done": "انجام شد",
    "Saved. New HTTP/SOCKS5 proxy and SOCKS gateway connections use the updated host policy immediately. Existing TCP sessions keep their current route.": "ذخیره شد. اتصال‌های جدید HTTP/SOCKS5 و درگاه SOCKS فوراً از قوانین جدید استفاده می‌کنند؛ نشست‌های TCP فعلی با مسیر قبلی ادامه می‌یابند.",
    "Saved. Proxy and SOCKS gateway use the new host policy on new connections. System Tunnel will load it the next time it starts.": "ذخیره شد. پراکسی و درگاه SOCKS در اتصال‌های جدید از قوانین تازه استفاده می‌کنند؛ System Tunnel هنگام اجرای بعدی آن‌ها را بارگذاری می‌کند.",
    "Saved, but System Tunnel state could not be verified. No automatic restart was attempted.": "ذخیره شد، اما وضعیت System Tunnel قابل‌تأیید نبود؛ راه‌اندازی دوبارهٔ خودکار انجام نشد.",
    "Saved, but System Tunnel state is not verified. No automatic restart was attempted.": "ذخیره شد، اما وضعیت System Tunnel تأیید نشده است؛ راه‌اندازی دوبارهٔ خودکار انجام نشد.",
    "Saved. A Tor or tunnel operation is already running; restart System Tunnel after it finishes to apply host rules.": "ذخیره شد. عملیات Tor یا تونل در حال اجراست؛ پس از پایان آن برای اعمال قوانین میزبان، System Tunnel را دوباره راه‌اندازی کنید.",
    "Apply host rules to System Tunnel now?": "قوانین میزبان اکنون روی System Tunnel اعمال شوند؟",
    "System Tunnel is active. Restart only the tunnel to apply updated blocked/excluded hosts? Existing tunnel connections will be interrupted briefly; Tor and HTTP Proxy will stay running.": "System Tunnel فعال است. آیا فقط خود تونل برای اعمال قوانین جدید میزبان‌های مسدود و مستثنا دوباره راه‌اندازی شود؟ اتصال‌های فعلی تونل برای مدت کوتاهی قطع می‌شوند، اما Tor و پراکسی HTTP فعال می‌مانند.",
    "Restarting System Tunnel to apply updated host rules…": "در حال راه‌اندازی دوبارهٔ System Tunnel برای اعمال قوانین جدید میزبان‌ها…",
    "System Tunnel host rules are now active.": "قوانین میزبان اکنون در System Tunnel فعال هستند.",
    "System Tunnel could not apply the updated host rules.": "اعمال قوانین جدید میزبان در System Tunnel انجام نشد.",
    "Saved. Existing proxy sessions for changed apps are disconnected to use the new route. Tunnel exclusions are applied after an accepted tunnel restart or its next start.": "ذخیره شد. نشست‌های پراکسی برنامه‌های تغییرکرده قطع می‌شوند تا از مسیر جدید استفاده کنند. قوانین تونل پس از تأیید راه‌اندازی دوباره یا اجرای بعدی تونل اعمال می‌شوند.",
    "Only connections using TorProxy's local HTTP or SOCKS5 proxy are affected. TorProxy checks the selected process against the live local socket; if it cannot verify the process, it keeps the normal Tor route. A different proxy endpoint is not affected. Existing proxy sessions are closed when the rule changes so the app reconnects with the selected policy.": "این گزینه فقط اتصال‌هایی را تغییر می‌دهد که از پراکسی محلی HTTP یا SOCKS5 خود TorProxy استفاده می‌کنند. TorProxy هویت فرایند را با سوکت محلی تطبیق می‌دهد؛ اگر نتواند برنامه را تأیید کند، مسیر عادی Tor حفظ می‌شود. پراکسی‌های دیگر تحت‌تأثیر نیستند. هنگام تغییر قانون، نشست‌های قبلی همان برنامه بسته می‌شوند تا با مسیر جدید دوباره وصل شود.",
    "The selected executable path is added to System Tunnel's direct route. Changes are saved immediately; when the tunnel is active, TorProxy asks before restarting only the tunnel. Tor and the HTTP proxy remain running, but active tunnel connections are interrupted briefly.": "مسیر فایل اجرایی انتخاب‌شده به مسیر مستقیم System Tunnel اضافه می‌شود. تغییرات فوراً ذخیره می‌شوند؛ اگر تونل فعال باشد، TorProxy پیش از راه‌اندازی دوبارهٔ فقط خود تونل از شما اجازه می‌گیرد. Tor و پراکسی HTTP روشن می‌مانند، اما اتصال‌های فعلی تونل برای مدت کوتاهی قطع می‌شوند.",
    "Within TorProxy's HTTP/SOCKS routes, Blocked Hosts take priority over Exclude Hosts and Bypass Proxy. Onion destinations stay on Tor through the proxy even if a direct-exclusion rule would otherwise match. Bypass Tunnel is different: it sends that process outside System Tunnel entirely, so Tunnel host rules cannot inspect or block that process. Do not enable it for applications whose traffic must follow or be restricted by Tunnel host rules. A separate OS firewall or VPN policy may still restrict direct access.": "در مسیرهای HTTP/SOCKS خود TorProxy، قوانین Blocked Hosts بر Exclude Hosts و Bypass Proxy اولویت دارند. مقصدهای Onion از طریق پراکسی همچنان از Tor عبور می‌کنند، حتی اگر قانون اتصال مستقیم با آن‌ها مطابقت داشته باشد. Bypass Tunnel متفاوت است: این گزینه کل مسیر System Tunnel را برای آن برنامه دور می‌زند؛ بنابراین قوانین میزبان تونل نمی‌توانند ترافیک آن برنامه را بررسی یا مسدود کنند. برای برنامه‌هایی که باید تابع قوانین میزبان تونل باشند، این گزینه را فعال نکنید. ممکن است دیوارهٔ آتش سیستم‌عامل یا VPN جداگانه همچنان دسترسی مستقیم را محدود کند.",
    "Choose which applications should connect directly instead of using TorProxy routing.": "مشخص کنید کدام برنامه‌ها به‌جای استفاده از مسیر TorProxy مستقیماً به اینترنت وصل شوند.",
    "Proxy: applies to local connections that use TorProxy's HTTP or SOCKS5 proxy. Apps using another proxy are unaffected.": "پراکسی: برای اتصال‌های محلی از طریق پراکسی HTTP یا SOCKS5 خود TorProxy اعمال می‌شود؛ برنامه‌هایی که از پراکسی دیگری استفاده می‌کنند تحت‌تأثیر قرار نمی‌گیرند.",
    "Tunnel: matches the executable path and takes effect the next time System Tunnel starts. A separate firewall policy may still block direct traffic.": "تونل: مسیر فایل اجرایی را شناسایی می‌کند و از اجرای بعدی System Tunnel اعمال می‌شود. ممکن است سیاست جداگانهٔ دیوارهٔ آتش همچنان ترافیک مستقیم را مسدود کند.",
    "Application": "برنامه",
    "Bypass Proxy": "عبور از پراکسی",
    "Bypass Tunnel": "عبور از تونل",
    "Tunnel: matches the executable path. When System Tunnel is active, TorProxy can restart only the tunnel to apply changes now. A separate firewall policy may still block direct traffic.": "تونل: مسیر فایل اجرایی را شناسایی می‌کند. اگر تونل سیستم فعال باشد، TorProxy می‌تواند فقط خود تونل را برای اعمال فوری تغییرات دوباره راه‌اندازی کند. ممکن است سیاست جداگانهٔ دیوارهٔ آتش همچنان ترافیک مستقیم را مسدود کند.",
    "Saved. Existing proxy sessions for the changed app are being reconnected using the new route.": "ذخیره شد. نشست‌های پراکسیِ برنامهٔ تغییرکرده قطع می‌شوند تا با مسیر جدید دوباره وصل شوند.",
    "Saved. System Tunnel will load the new application exclusions the next time it starts.": "ذخیره شد. استثناهای جدید برنامه هنگام اجرای بعدی System Tunnel بارگذاری می‌شوند.",
    "Saved, but System Tunnel state is not verified. Inspect tunnel recovery before restarting it.": "ذخیره شد، اما وضعیت System Tunnel تأیید نشده است. پیش از راه‌اندازی دوباره، وضعیت بازیابی تونل را بررسی کنید.",
    "Saved, but the active System Tunnel could not be verified. No automatic restart was attempted.": "ذخیره شد، اما فعال‌بودن System Tunnel قابل‌تأیید نبود؛ راه‌اندازی خودکار انجام نشد.",
    "Saved. A Tor or tunnel operation is already running; restart System Tunnel after it finishes to apply this change.": "ذخیره شد. عملیات Tor یا تونل در حال اجراست؛ پس از پایان آن برای اعمال تغییرات System Tunnel را دوباره راه‌اندازی کنید.",
    "Apply application exclusions to System Tunnel now?": "استثناهای برنامه اکنون روی System Tunnel اعمال شوند؟",
    "System Tunnel is active. Restart only the tunnel now to apply the updated application rules? Existing tunnel connections will be interrupted briefly; Tor and the HTTP proxy will stay running.": "System Tunnel فعال است. آیا فقط خود تونل برای اعمال قوانین جدید برنامه‌ها دوباره راه‌اندازی شود؟ اتصال‌های فعلی تونل برای مدت کوتاهی قطع می‌شوند، اما Tor و پراکسی HTTP فعال باقی می‌مانند.",
    "The new Tunnel exclusions will apply the next time System Tunnel starts.": "استثناهای جدید تونل هنگام اجرای بعدی System Tunnel اعمال می‌شوند.",
    "Saved, but Tor's verified SOCKS endpoint or executable paths are unavailable. Restart the tunnel manually after Tor is ready.": "ذخیره شد، اما درگاه SOCKS تأییدشده یا مسیر فایل‌های اجرایی Tor در دسترس نیست. پس از آماده‌شدن Tor، تونل را دستی راه‌اندازی مجدد کنید.",
    "Restarting System Tunnel to apply the new application exclusions…": "در حال راه‌اندازی دوبارهٔ System Tunnel برای اعمال استثناهای جدید برنامه‌ها…",
    "System Tunnel is no longer active and verified.": "System Tunnel دیگر فعال و تأییدشده نیست.",
    "System Tunnel restart failed": "راه‌اندازی دوبارهٔ System Tunnel ناموفق بود",
    "Add application…": "افزودن برنامه…",
    "Remove selected": "حذف انتخاب‌شده",
    "No application exclusions have been configured.": "هنوز هیچ برنامه‌ای برای استثنا انتخاب نشده است.",
    "Saved. Existing proxy sessions for the changed app are disconnected so it reconnects using the new route. Restart System Tunnel to load tunnel exclusions.": "ذخیره شد. نشست‌های پراکسی برنامهٔ تغییرکرده قطع می‌شوند تا برنامه با مسیر جدید دوباره وصل شود. برای اعمال استثناهای تونل، System Tunnel را دوباره راه‌اندازی کنید.",
    "Select application executables": "انتخاب فایل اجرایی برنامه‌ها",
    "Some applications could not be added": "افزودن بعضی از برنامه‌ها انجام نشد",
    "The selected application is already in the exclusion list.": "این برنامه از قبل در فهرست استثناها وجود دارد.",
    "Could not save application exclusions": "ذخیرهٔ استثناهای برنامه انجام نشد",
    "Remove excluded application": "حذف برنامهٔ مستثناشده",
    "Remove {0} from application exclusions?": "آیا {0} از فهرست برنامه‌های مستثنا حذف شود؟",
    "Could not remove application": "حذف برنامه انجام نشد",
    "Manage Tor bundles and the system tunnel": "مدیریت بسته‌های Tor و تونل سیستم",
    "UPDATES": "نسخه‌ها",
    "Download and manage Tor Expert Bundles": "دریافت و مدیریت بسته‌های تخصصی Tor",
    "Install and manage the system tunnel engine": "نصب و مدیریت موتور تونل سیستم",
    "Exit TorProxy": "خروج از TorProxy",
    "Exit TorProxy (Ctrl+Q)": "خروج از TorProxy (Ctrl+Q)",
    "● Checking Tor state…": "● در حال بررسی وضعیت Tor…",
    "Tor status: {status}": "وضعیت Tor: {status}",
    "Open the Home Event Log when Tor reports a failure.": "هنگام گزارش خطا از سوی Tor، گزارش رویدادهای خانه را باز کنید.",
    "Notifications": "اعلان‌ها",
    "Clear all": "پاک‌کردن همه",
    "Toggle light/dark appearance": "تغییر تم روشن/تیره",
    "New TorProxy activity will appear here.": "فعالیت‌های جدید TorProxy در اینجا نمایش داده می‌شوند.",
    "No new notifications": "اعلان جدیدی وجود ندارد",
    "● Initializing": "● در حال راه‌اندازی",
    "Open live proxy traffic statistics and charts": "نمایش زندهٔ آمار ترافیک پراکسی و نمودارها",
    "BOOTSTRAP": "راه‌اندازی اولیه",
    "Tor bootstrap progress": "پیشرفت راه‌اندازی Tor",
    "System tunnel is not installed · Manage it in Updates": "تونل سیستم نصب نشده است · آن را از بخش نسخه‌ها مدیریت کنید",
    "Manage": "مدیریت",
    "TOR EXIT IP": "IP خروجی Tor",
    "Not checked yet": "هنوز بررسی نشده است",
    "Request a new Tor circuit identity.": "درخواست هویت جدید برای مدار Tor.",
    "Event Log": "گزارش رویدادها",
    "Show or hide the live Tor and proxy event log.": "نمایش یا پنهان‌کردن گزارش زندهٔ رویدادهای Tor و پراکسی.",
    "Check Exit IP": "بررسی IP خروجی",
    "Check the public IP observed through the Tor HTTP proxy.": "بررسی IP عمومی مشاهده‌شده از طریق پراکسی HTTP تور.",
    "ADDRESS": "نشانی",
    "Copy IP address": "کپی نشانی IP",
    "PORT": "درگاه",
    "Copy port": "کپی درگاه",
    "Copy the complete host:port endpoint": "کپی کامل نشانی میزبان و درگاه",
    "Open Browser": "بازکردن مرورگر",
    "Unavailable · Tor is not ready": "در دسترس نیست · Tor آماده نیست",
    "Unavailable · HTTP proxy is disabled": "در دسترس نیست · پراکسی HTTP غیرفعال است",
    "Checking via Tor proxy…": "در حال بررسی از طریق پراکسی Tor…",
    "Unverified": "تأییدنشده",
    "Could not display result · See Event Log": "نمایش نتیجه ممکن نبود · گزارش رویدادها را ببینید",
    "Check failed · no direct fallback used": "بررسی ناموفق بود · از اتصال مستقیم جایگزین استفاده نشد",
    "Timed out · Retry the exit-IP check": "مهلت بررسی پایان یافت · بررسی IP خروجی را دوباره اجرا کنید",
    "System proxy setting": "تنظیم پراکسی سیستم",
    "Will apply the system proxy automatically after Tor connects.": "پس از اتصال Tor، پراکسی سیستم به‌صورت خودکار اعمال می‌شود.",
    "TorProxy will not change the system proxy automatically.": "TorProxy پراکسی سیستم را به‌صورت خودکار تغییر نمی‌دهد.",
    "Clearing the system proxy…": "در حال پاک‌کردن تنظیم پراکسی سیستم…",
    "System proxy cleared; direct mode is active.": "تنظیم پراکسی سیستم پاک شد؛ حالت اتصال مستقیم فعال است.",
    "Could not clear the system proxy. Check the event log.": "پاک‌کردن پراکسی سیستم ممکن نبود. گزارش رویدادها را بررسی کنید.",
    "Connection preflight": "بررسی‌های پیش از اتصال",
    "Start failed: {e}": "شروع ناموفق بود: {e}",
    "System proxy active at 127.0.0.1:{self.proxy.port}": "پراکسی سیستم در نشانی 127.0.0.1:{self.proxy.port} فعال است",
    "Proxy Error": "خطای پراکسی",
    "Failed to set proxy: {err}": "تنظیم پراکسی ناموفق بود: {err}",
    "System proxy: original settings restored": "پراکسی سیستم: تنظیمات اولیه بازیابی شدند",
    "Failed to clear proxy: {err}": "پاک‌کردن پراکسی ناموفق بود: {err}",
    "Use the hostname in url= (default; no override)": "استفاده از نام میزبان در url= (پیش‌فرض؛ بدون بازنویسی)",
    "Use Tor bridges": "استفاده از پل‌های Tor",
    "Saved bridge cards": "پل‌های ذخیره‌شده",
    "Import bridges from QR code": "درون‌ریزی پل‌ها از کد QR",
    "Copy full bridge record": "کپی رکورد کامل پل",
    "Remove this bridge": "حذف این پل",
    "Copied one complete bridge record to the clipboard.": "یک رکورد کامل پل در حافظهٔ موقت کپی شد.",
    "Address": "نشانی",
    "IP address": "نشانی IP",
    "Local HTTP proxy": "پراکسی HTTP محلی",
    "Enable local HTTP proxy": "فعال‌سازی پراکسی HTTP محلی",
    "HTTP proxy status will appear here.": "وضعیت پراکسی HTTP در اینجا نمایش داده می‌شود.",
    "Test HTTP CONNECT": "آزمایش HTTP CONNECT",
    "Listener ports": "درگاه‌های شنونده",
    "Port 1–65535": "درگاه ۱ تا ۶۵۵۳۵",
    "Fixed": "ثابت",
    "Main Tor SOCKS Gateway": "درگاه SOCKS اصلی Tor",
    "SOCKS username": "نام کاربری SOCKS",
    "Generated when LAN access is enabled": "هنگام فعال‌سازی دسترسی شبکهٔ محلی ساخته می‌شود",
    "SOCKS password": "گذرواژهٔ SOCKS",
    "Stored outside config.json": "خارج از config.json ذخیره می‌شود",
    "Show": "نمایش",
    "Generate new credentials": "ساخت اطلاعات ورود جدید",
    "Save credentials": "ذخیرهٔ اطلاعات ورود",
    "Main SOCKS gateway is restricted to this device by default.": "درگاه SOCKS اصلی به‌طور پیش‌فرض فقط برای همین دستگاه قابل دسترسی است.",
    "AUTO": "خودکار",
    "Main SOCKS gateway": "درگاه SOCKS اصلی",
    "Main SOCKS credentials": "اطلاعات ورود SOCKS اصلی",
    "HTTP listener change failed · ": "تغییر شنوندهٔ HTTP ناموفق بود · ",
    "HTTP proxy LAN access": "دسترسی شبکهٔ محلی به پراکسی HTTP",
    "Connect to Tor and start the HTTP proxy before running this test.": "پیش از اجرای این آزمایش، به Tor متصل شوید و پراکسی HTTP را راه‌اندازی کنید.",
    "Testing…": "در حال آزمایش…",
    "Verified · HTTP CONNECT reached an external HTTPS endpoint through Tor.": "تأیید شد · درخواست HTTP CONNECT از طریق Tor به یک مقصد HTTPS خارجی رسید.",
    "Test incomplete · no Tor exit response was verified.": "آزمایش کامل نشد · پاسخ خروجی Tor تأیید نشد.",
    "HTTP CONNECT test failed · ": "آزمایش HTTP CONNECT ناموفق بود · ",
    "Optional publisher signature verification": "بررسی اختیاری امضای ناشر",
    "OpenPGP verification is OFF by default. Enable it only when you explicitly want the additional publisher-signature check.": "بررسی OpenPGP به‌صورت پیش‌فرض خاموش است. تنها در صورت نیاز به بررسی اضافهٔ امضای ناشر آن را فعال کنید.",
    "System tunnel recovery": "بازیابی تونل سیستم",
    "Emergency sing-box cleanup": "پاک‌سازی اضطراری sing-box",
    "Check / clean up": "بررسی و پاک‌سازی",
    "The system tunnel manager is unavailable.": "مدیر تونل سیستم در دسترس نیست.",
    "Inspecting saved process identity and TUN state…": "در حال بررسی هویت فرایند ذخیره‌شده و وضعیت TUN…",
    "Cleanup could not be verified. See Event Log.": "تأیید پاک‌سازی ممکن نبود. گزارش رویدادها را ببینید.",
    "Bridge records could not be saved. Your previous settings were preserved.": "ذخیرهٔ رکوردهای پل ممکن نبود. تنظیمات قبلی شما حفظ شدند.",
    "No bridge addresses saved.": "هیچ نشانی پلی ذخیره نشده است.",
    "SNI setting could not be saved. The previous setting remains active.": "ذخیرهٔ تنظیم SNI ممکن نبود. تنظیم قبلی همچنان فعال است.",
    "System Tunnel · sing-box": "تونل سیستم · sing-box",
    "Install and manage the system-wide Tor tunnel engine.": "موتور تونل سراسری مبتنی بر Tor را نصب و مدیریت کنید.",
    "Official releases": "نسخه‌های رسمی",
    "Available releases": "نسخه‌های موجود",
    "Check latest": "بررسی آخرین نسخه",
    "Check GitHub for the latest stable sing-box release.": "برای یافتن آخرین نسخهٔ پایدار sing-box، گیت‌هاب را بررسی کنید.",
    "Checking engine installation…": "در حال بررسی نصب موتور…",
    "WHAT THE TUNNEL DOES": "عملکرد تونل",
    "Install selected version": "نصب نسخهٔ انتخاب‌شده",
    "Start system tunnel": "شروع تونل سیستم",
    "Test traffic": "آزمایش ترافیک",
    "Select a verified version to install or manage the tunnel.": "برای نصب یا مدیریت تونل، یک نسخهٔ تأییدشده انتخاب کنید.",
    "Tunnel state is unavailable · inspect the event log": "وضعیت تونل در دسترس نیست · گزارش رویدادها را بررسی کنید",
    "Status unavailable": "وضعیت در دسترس نیست",
    "Verifying the local sing-box archive and engine files…": "در حال تأیید بایگانی محلی sing-box و فایل‌های موتور…",
    "Not installed · Download the selected engine to enable the tunnel.": "نصب نشده است · برای فعال‌کردن تونل، موتور انتخاب‌شده را دریافت کنید.",
    "Stop / reconcile tunnel": "توقف / همگام‌سازی وضعیت تونل",
    "Unsupported platform": "سیستم‌عامل پشتیبانی نمی‌شود",
    "Install engine first": "ابتدا موتور را نصب کنید",
    "TorProxy is busy": "TorProxy مشغول است",
    "Waiting for Tor": "در انتظار Tor",
    "Could not verify the local sing-box installation: {error}": "تأیید نصب محلی sing-box ممکن نبود: {error}",
    "Tunnel engine": "موتور تونل",
    "Wait for the current Tor or tunnel recovery operation to finish.": "منتظر بمانید تا عملیات فعلی Tor یا بازیابی تونل تمام شود.",
    "Tor executable unavailable": "فایل اجرایی Tor در دسترس نیست",
    "Choose a verified Tor Expert Bundle first.": "ابتدا یک بستهٔ تخصصی تأییدشدهٔ Tor انتخاب کنید.",
    "{operation.title()} failed: {detail}": "عملیات {operation} ناموفق بود: {detail}",
    "System tunnel": "تونل سیستم",
    "Checking the official sing-box stable release…": "در حال بررسی آخرین نسخهٔ پایدار رسمی sing-box…",
    "The upstream release response was not valid.": "پاسخ نسخه از منبع اصلی معتبر نبود.",
    "Tor Bundles & Updates": "بسته‌ها و نسخه‌های Tor",
    "Official source": "منبع رسمی",
    "Copy the official Tor release index URL": "کپی نشانی فهرست رسمی انتشار Tor",
    "Search versions…": "جست‌وجوی نسخه‌ها…",
    "Include alpha prereleases": "نمایش نسخه‌های پیش‌انتشار آلفا",
    "Refresh to retrieve the official Tor release directories.": "برای دریافت فهرست پوشه‌های انتشار رسمی Tor، تازه‌سازی کنید.",
    "Refresh to retrieve official Tor release directories. Stable releases are sorted before alpha prereleases.": "برای دریافت فهرست پوشه‌های انتشار رسمی Tor، تازه‌سازی کنید. نسخه‌های پایدار پیش از نسخه‌های آلفا مرتب می‌شوند.",
    "Installed bundles": "بسته‌های نصب‌شده",
    "Import .tar.gz": "درون‌ریزی .tar.gz",
    "Rescan": "اسکن دوباره",
    "Use as default": "استفاده به‌عنوان پیش‌فرض",
    "Ready. Select a release to check whether a signed bundle is available.": "آماده است. یک نسخه انتخاب کنید تا وجود بستهٔ امضاشده بررسی شود.",
    "Get GnuPG": "دریافت GnuPG",
    "Open the official GnuPG download page.": "بازکردن صفحهٔ رسمی دریافت GnuPG.",
    "Transfer details, speed and estimated time remain available here during an operation.": "هنگام انجام عملیات، جزئیات انتقال، سرعت و زمان تخمینی در اینجا نمایش داده می‌شوند.",
    "Copied the official Tor release index URL to the clipboard.": "نشانی فهرست رسمی انتشار Tor در حافظهٔ موقت کپی شد.",
    "CHECKING LOCAL BUNDLES": "در حال بررسی بسته‌های محلی",
    "No compatible bundle installed": "هیچ بستهٔ سازگاری نصب نشده است",
    "Default: not configured": "پیش‌فرض: پیکربندی نشده",
    "Checking installed bundle metadata and archive digests…": "در حال بررسی فرادادهٔ بسته‌های نصب‌شده و چکیدهٔ بایگانی…",
    "Bundle inspection failed": "بررسی بسته ناموفق بود",
    "Could not verify local bundle metadata. Rescan or inspect the application log.": "تأیید فرادادهٔ بستهٔ محلی ممکن نبود. دوباره اسکن کنید یا گزارش برنامه را بررسی کنید.",
    "Select a bundle": "انتخاب بسته",
    "Select an installed bundle first.": "ابتدا یک بستهٔ نصب‌شده انتخاب کنید.",
    "Bundle unavailable": "بسته در دسترس نیست",
    "This bundle is not in the latest compatible scan. Rescan the list.": "این بسته در آخرین اسکن سازگاری وجود ندارد. فهرست را دوباره اسکن کنید.",
    "Default bundle saved. Restart Tor if a process is already running.": "بستهٔ پیش‌فرض ذخیره شد. اگر Tor در حال اجراست، آن را دوباره راه‌اندازی کنید.",
    "Could not select bundle": "انتخاب بسته ممکن نبود",
    "Select an installed bundle to delete.": "برای حذف، یک بستهٔ نصب‌شده انتخاب کنید.",
    "Select a local verified bundle to delete.": "برای حذف، یک بستهٔ محلی و تأییدشده انتخاب کنید.",
    "Bundle deleted.": "بسته حذف شد.",
    "Could not delete bundle": "حذف بسته ممکن نبود",
    "Invalid Tor bundle": "بستهٔ Tor نامعتبر است",
    "Importing local Tor bundle…": "در حال درون‌ریزی بستهٔ محلی Tor…",
    "The local bundle was not installed.": "بستهٔ محلی نصب نشد.",
    "Local Tor bundle import failed": "درون‌ریزی بستهٔ محلی Tor ناموفق بود",
    "Contacting the official Tor distribution index…": "در حال ارتباط با فهرست رسمی توزیع Tor…",
    "Discovering release directories. Artifact checks happen only when a release is selected.": "در حال یافتن پوشه‌های انتشار. بررسی فایل‌ها فقط پس از انتخاب یک نسخه انجام می‌شود.",
    "Release directory found. Select to check a compatible Expert Bundle using the current Advanced signature-verification setting.": "پوشهٔ انتشار پیدا شد. آن را انتخاب کنید تا سازگاری بستهٔ تخصصی با تنظیم فعلی بررسی امضای پیشرفته بررسی شود.",
    "Choose a release to check compatible artifact availability and the selected trust method.": "برای بررسی موجودبودن فایل سازگار و روش اعتماد انتخاب‌شده، یک نسخه انتخاب کنید.",
    "The official release list could not be retrieved.": "دریافت فهرست رسمی انتشار ممکن نبود.",
    "Tor release discovery failed": "یافتن نسخه‌های Tor ناموفق بود",
    "A release directory alone does not mean a compatible archive is available.": "وجود پوشهٔ انتشار به‌تنهایی به معنای موجودبودن بایگانی سازگار نیست.",
    "No compatible bundle": "بستهٔ سازگاری وجود ندارد",
    "Download cancelled before starting.": "بارگیری پیش از شروع لغو شد.",
    "Preparing Tor bundle download…": "در حال آماده‌سازی بارگیری بستهٔ Tor…",
    "Cancellation requested; waiting for the current network read to return.": "درخواست لغو ثبت شد؛ در انتظار پایان خواندن فعلی شبکه.",
    "The partial archive will not be installed or marked as verified.": "بایگانی ناقص نصب یا به‌عنوان تأییدشده علامت‌گذاری نمی‌شود.",
    "Operation cancelled. Temporary download files were removed; no bundle was installed.": "عملیات لغو شد. فایل‌های موقت بارگیری حذف شدند و هیچ بسته‌ای نصب نشد.",
    "Download or installation failed. The bundle was not reported as installed.": "بارگیری یا نصب ناموفق بود. بسته به‌عنوان نصب‌شده ثبت نشد.",
    "Tor bundle operation failed": "عملیات بستهٔ Tor ناموفق بود",
    "Back to Home": "بازگشت به خانه",
    "Traffic statistics": "آمار ترافیک",
    "Network status": "وضعیت شبکه",
    "Live Tor lifecycle · instance health · bridge activity": "چرخهٔ زندهٔ Tor · سلامت اینستنس‌ها · فعالیت بریج‌ها",
    "Open live Tor status": "نمایش وضعیت زندهٔ Tor",
    "STATUS": "وضعیت",
    "CONNECTION PIPELINE": "مراحل اتصال",
    "NETWORK PATH": "مسیر شبکه",
    "LIVE TELEMETRY": "داده‌های زنده",
    "TOR INSTANCES": "اینستنس‌های Tor",
    "LIVE TOR LATENCY": "تأخیر زندهٔ Tor",
    "ASSIGNED BRIDGES": "بریج‌های اختصاص‌یافته",
    "BRIDGE MODE": "حالت بریج",
    "IN CIRCUIT": "در مدار",
    "CONFIGURED": "پیکربندی‌شده",
    "NOT CONNECTED": "متصل نیست",
    "CONNECTED TO TOR": "متصل به Tor",
    "PARTIALLY CONNECTED": "اتصال ناقص",
    "DISCONNECTING": "در حال قطع اتصال",
    "BOOTSTRAPPING": "در حال راه‌اندازی Tor",
    "VERIFYING TOR ACCESS": "در حال بررسی دسترسی Tor",
    "STARTING TOR INSTANCES": "در حال شروع اینستنس‌های Tor",
    "CONNECTION FAILED": "اتصال ناموفق بود",
    "UP NEXT": "مرحلهٔ بعد",
    "VERIFIED TOR ROUTE": "مسیر تأییدشدهٔ Tor",
    "TOR BOOTSTRAP": "راه‌اندازی Tor",
    "ACTIVE STREAMS": "جریان‌های فعال",
    "MEDIAN LATENCY": "میانهٔ تأخیر",
    "UNHEALTHY WORKERS": "اینستنس‌های ناسالم",
    "BRIDGES IN CIRCUIT": "بریج‌های حاضر در مدار",
    "HEALTHY INSTANCES": "اینستنس‌های سالم",
    "Preflight": "بررسی اولیه",
    "Launch": "راه‌اندازی",
    "Bootstrap": "راه‌اندازی Tor",
    "Verify": "تأیید",
    "Route": "مسیر",
    "Ports & prerequisites": "درگاه‌ها و پیش‌نیازها",
    "Isolated Tor processes": "پردازه‌های مجزای Tor",
    "Build Tor circuits": "ساخت مدارهای Tor",
    "Real SOCKS egress": "خروجی واقعی SOCKS",
    "Gateway ready": "درگاه آماده",
    "Set Proxy": "تنظیم پراکسی",
    "Apply OS proxy": "اعمال پراکسی سیستم",
    "APPLYING SYSTEM PROXY": "در حال اعمال پراکسی سیستم",
    "TOR READY · SET PROXY": "Tor آماده است · تنظیم پراکسی",
    "TOR READY · PROXY FAILED": "Tor آماده است · تنظیم پراکسی ناموفق بود",
    "CONNECTED · SYSTEM PROXY ACTIVE": "متصل · پراکسی سیستم فعال است",
    "PARTIALLY CONNECTED · PROXY ACTIVE": "اتصال ناقص · پراکسی فعال است",
    "SYSTEM PROXY ACTIVE": "پراکسی سیستم فعال است",
    "SYSTEM PROXY": "پراکسی سیستم",
    "Show less": "نمایش کمتر",
    "Disconnect": "قطع اتصال",
    "Disconnecting…": "در حال قطع اتصال…",
    "Preparing…": "در حال آماده‌سازی…",
    "Live throughput · persistent traffic history across restarts": "سرعت انتقال زنده · تاریخچهٔ ترافیک که پس از بستن برنامه هم حفظ می‌شود",
    "TRAFFIC HISTORY": "تاریخچهٔ ترافیک",
    "PROXY STOPPED": "پراکسی متوقف است",
    "lifetime": "کل دوره",
    "session": "نشست",
    "upload": "بارگذاری",
    "download": "بارگیری",
    "current": "فعلی",
    "peak": "اوج",
    "Keyboard shortcuts": "میانبرهای صفحه‌کلید",
    "F1  ·  SHORTCUTS": "F1 · میانبرها",
    "Change": "تغییر",
    "Copy the complete message to the clipboard": "کپی کامل پیام در حافظهٔ موقت",
    "Copy text": "کپی متن",
    "Don't ask me again": "دوباره سؤال نکن",
    "CURRENT  ·  {current_shortcut}": "فعلی · {current_shortcut}",
    "●  LISTENING FOR INPUT": "●  در انتظار دریافت کلید",
    "Press a modifier and a key…": "یک کلید کمکی و سپس یک کلید را فشار دهید…",
    "✓  COMBINATION CAPTURED": "✓  ترکیب ثبت شد",
    "●  KEYS HELD": "● کلیدها نگه داشته شده‌اند",
    "Modifier detected. Keep it held and press the main key.": "کلید کمکی تشخیص داده شد. آن را نگه دارید و کلید اصلی را فشار دهید.",
    "●  TRY ANOTHER KEY": "● کلید دیگری را امتحان کنید",
    "●  INPUT PREVIEW": "● پیش‌نمایش ورودی",
    "●  COMBINATION HELD": "● ترکیب کلید نگه داشته شده است",
    "Custom Tor configuration": "تنظیمات Tor سفارشی",
    "Settings are saved automatically when changed.": "با هر تغییر، تنظیمات به‌صورت خودکار ذخیره می‌شوند.",
    "Primary connection health": "وضعیت اتصال اصلی",
    "Primary Tor pool is not running.": "هیچ‌یک از پردازه‌های Tor اصلی در حال اجرا نیست.",
    "Manage custom Tor services": "مدیریت سرویس‌های Tor سفارشی",
    "Create profiles, assign listener ports, start or stop Tor processes and inspect live logs from the Custom Tor page.": "از صفحهٔ Tor سفارشی، پروفایل بسازید، درگاه شنونده اختصاص دهید، فرایندهای Tor را شروع یا متوقف کنید و گزارش زنده را ببینید.",
    "Open Custom Tor": "بازکردن Tor سفارشی",
    "e.g. personal or work": "مثلاً شخصی یا کاری",
    "A readable name": "نامی قابل‌تشخیص",
    "Use Main Tor's default bundle": "استفاده از بستهٔ انتخاب‌شده برای Tor اصلی",
    "0 disables DNSPort": "عدد ۰، درگاه DNS را غیرفعال می‌کند",
    "Enable bridges for this profile": "استفاده از پل‌ها برای این پروفایل",
    "Browse…": "مرور…",
    "Advanced network options": "تنظیمات پیشرفتهٔ شبکه",
    "Network options": "تنظیمات شبکه",
    "Direct · no upstream proxy": "اتصال مستقیم · بدون پراکسی واسط",
    "127.0.0.1 or proxy.example.net": "127.0.0.1 یا proxy.example.net",
    "Allow IPv4": "اجازهٔ IPv4",
    "Allow IPv6": "اجازهٔ IPv6",
    "Independent Tor profiles": "پروفایل‌های مستقل Tor",
    "Primary connection redundancy": "افزونگی اتصال اصلی",
    "Main Tor instances": "پردازه‌های Tor اصلی",
    "Number of Tor workers backing the primary connection. Allowed range: 1–4.": "تعداد پردازه‌های Tor که اتصال اصلی را پشتیبانی می‌کنند. بازهٔ مجاز: ۱ تا ۴.",
    "Parallel bridge checks": "بررسی موازی پل‌ها",
    "Concurrent bridge probes": "آزمایش‌های هم‌زمان پل",
    "Maximum parallel bridge checks. Allowed range: 1–8.": "حداکثر تعداد بررسی موازی پل‌ها. بازهٔ مجاز: ۱ تا ۸.",
    "Service operations": "عملیات سرویس",
    "Concurrent service operations": "عملیات هم‌زمان سرویس‌ها",
    "Create service": "ایجاد سرویس",
    "Create a new isolated Custom Tor profile.": "ساخت پروفایل مستقل جدید برای Tor سفارشی.",
    "Start all": "شروع همه",
    "Stop all": "توقف همه",
    "Service concurrency": "هم‌زمانی سرویس‌ها",
    "Proxy credentials unavailable": "اطلاعات ورود پراکسی در دسترس نیست",
    "Duplicate profile": "پروفایل تکراری",
    "Cannot edit active service": "سرویس فعال قابل ویرایش نیست",
    "Tor profile could not be saved": "ذخیرهٔ پروفایل Tor ممکن نبود",
    "Cannot remove active service": "سرویس فعال قابل حذف نیست",
    "Profile could not be removed": "حذف پروفایل ممکن نبود",
    "Tor service operation failed": "عملیات سرویس Tor ناموفق بود",
    "Tor service stop": "توقف سرویس Tor",
    "Tor service force-stop failed": "توقف اجباری سرویس Tor ناموفق بود",
    "Tor service stop failed": "توقف سرویس Tor ناموفق بود",
    "Create an isolated Tor profile before using Start all.": "پیش از استفاده از «شروع همه»، یک پروفایل مستقل Tor بسازید.",
    "Restoring saved profiles before starting them…": "پیش از شروع، پروفایل‌های ذخیره‌شده در حال بازیابی هستند…",
    "No isolated Tor profiles yet. Add one to create a separate Tor instance.": "هنوز پروفایل مستقلی برای Tor وجود ندارد. برای ساخت یک نمونهٔ جداگانه، پروفایلی اضافه کنید.",
    "TOR VERIFIED": "اتصال Tor تأیید شد",
    "SOCKS REACHABLE · UNVERIFIED": "SOCKS در دسترس است · تأییدنشده",
    "NO TOR EGRESS": "خروجی Tor وجود ندارد",
    "DEGRADED": "دارای اختلال",
    "CHECKING NETWORK": "در حال بررسی شبکه",
    "PROCESS EXITED · STOP TO RECONCILE": "فرایند خارج شده است · برای همگام‌سازی وضعیت، توقف را بزنید",
    "PREVIOUS SESSION PROCESS · STOP TO RECONCILE": "فرایند نشست قبلی · برای همگام‌سازی وضعیت، توقف را بزنید",
    "PROCESS IDENTITY UNVERIFIED · MANUAL INSPECTION": "هویت فرایند تأیید نشده است · بررسی دستی لازم است",
    "Copy SOCKS endpoint": "کپی نشانی SOCKS",
    "Copy the loopback SOCKS endpoint for this isolated Tor profile.": "کپی نشانی محلی SOCKS برای این پروفایل مستقل Tor.",
    "Stop this service, including cancelling an ongoing startup.": "این سرویس را متوقف کنید؛ فرایند شروع در حال اجرا نیز لغو می‌شود.",
    "Force stop": "توقف اجباری",
    "Immediately terminate the managed Tor process. Use if normal Stop does not complete.": "فرایند مدیریت‌شدهٔ Tor را فوراً خاتمه می‌دهد. اگر توقف عادی کامل نشد از آن استفاده کنید.",
    "View this service's live Tor log, including startup output.": "گزارش زندهٔ Tor این سرویس، شامل خروجی شروع، را مشاهده کنید.",
    "My local website": "وب‌سایت محلی من",
    "Persistent · keep the same Onion address": "پایدار · حفظ همان نشانی Onion",
    "Temporary · remove when TorProxy exits": "موقت · هنگام خروج از TorProxy حذف شود",
    "Public · anyone with the address": "عمومی · برای هرکسی که نشانی را دارد",
    "Private · requires a client authorization key": "خصوصی · نیازمند کلید مجوزدهی کاربر",
    "Start this service automatically when Developer Tor starts": "با شروع Tor توسعه‌دهنده، این سرویس نیز خودکار شروع شود",
    "Service name required": "نام سرویس الزامی است",
    "Enter a name for this Onion Service.": "برای این سرویس Onion نامی وارد کنید.",
    "Local address required": "نشانی محلی الزامی است",
    "Enter 127.0.0.1 or ::1 as the local target.": "برای مقصد محلی، 127.0.0.1 یا ::1 را وارد کنید.",
    "Invalid port mappings": "نگاشت درگاه‌ها نامعتبر است",
    "Connection and bridges": "روش اتصال و پل‌ها",
    "Direct connection": "اتصال مستقیم (بدون استفاده از پل)",
    "Use custom Developer Tor bridges": "استفاده از پل‌های اختصاصی Tor توسعه‌دهنده",
    "Reuse the saved Main Tor bridge list": "استفاده از فهرست پل‌های ذخیره‌شدهٔ Tor اصلی",
    "Use the hostname from each WebTunnel url= field": "نام میزبان را از فیلد url= هر رکورد WebTunnel بردارید",
    "Advanced network": "تنظیمات پیشرفتهٔ شبکه",
    "Upstream proxy (optional)": "پراکسی بالادستی (اختیاری)",
    "No upstream proxy": "بدون پراکسی بالادستی",
    "Proxy host required": "میزبان پراکسی الزامی است",
    "Enter the upstream proxy host.": "میزبان پراکسی بالادستی را وارد کنید.",
    "Proxy authentication": "احراز هویت پراکسی",
    "Enter both username and password, or leave both empty.": "هر دو نام کاربری و گذرواژه را وارد کنید یا هر دو را خالی بگذارید.",
    "HTTP CONNECT proxy credentials cannot contain a colon.": "اطلاعات ورود پراکسی HTTP CONNECT نمی‌تواند شامل دونقطه باشد.",
    "DEVELOPER TOR RUNTIME": "محیط اجرای Tor توسعه‌دهنده",
    "STOPPED": "متوقف",
    "Developer Tor is stopped.": "Tor توسعه‌دهنده متوقف است.",
    "Start runtime": "اجرای Tor توسعه‌دهنده",
    "Stop runtime": "توقف Tor توسعه‌دهنده",
    "Tor runtime logs": "گزارش‌های Tor توسعه‌دهنده",
    "Bytes received from Onion visitors by the hosted applications.": "بایت‌های دریافت‌شده از بازدیدکنندگان Onion توسط برنامه‌های میزبانی‌شده.",
    "Bytes sent from the hosted applications back to Onion visitors.": "بایت‌های ارسال‌شده از برنامه‌های میزبانی‌شده به بازدیدکنندگان Onion.",
    "Detected plaintext HTTP sessions, one first request line per TCP connection.": "نشست‌های HTTP متنی شناسایی‌شده؛ یک خط نخست درخواست برای هر اتصال TCP.",
    "Onion Services": "سرویس‌های Onion",
    "Filter services…": "فیلتر سرویس‌ها…",
    "All states": "همهٔ وضعیت‌ها",
    "Running": "در حال اجرا",
    "Stopped": "متوقف",
    "Errors": "خطاها",
    "Create Onion Service": "ایجاد سرویس Onion",
    "Developer Tor operation cancelled.": "عملیات Tor توسعه‌دهنده لغو شد.",
    "Starting the independent Developer Tor process…": "در حال شروع فرایند مستقل Tor توسعه‌دهنده…",
    "Developer Tor is ready.": "Tor توسعه‌دهنده آماده است.",
    "Stopping Onion Services and Developer Tor…": "در حال توقف سرویس‌های Onion و Tor توسعه‌دهنده…",
    "Developer Tor has stopped.": "Tor توسعه‌دهنده متوقف شد.",
    "Restarting Developer Tor…": "در حال راه‌اندازی مجدد Tor توسعه‌دهنده…",
    "Developer Tor restarted.": "Tor توسعه‌دهنده دوباره راه‌اندازی شد.",
    "Developer Tor settings unavailable": "تنظیمات Tor توسعه‌دهنده در دسترس نیست",
    "Developer Tor settings saved. They will apply on the next start.": "تنظیمات Tor توسعه‌دهنده ذخیره شد و از شروع بعدی اعمال می‌شوند.",
    "Developer Tor settings saved. Restart the runtime to apply them.": "تنظیمات Tor توسعه‌دهنده ذخیره شد. برای اعمال آن‌ها محیط اجرا را دوباره راه‌اندازی کنید.",
    "Could not save Developer Tor settings": "ذخیرهٔ تنظیمات Tor توسعه‌دهنده ممکن نبود",
    "Onion Service profile saved.": "پروفایل سرویس Onion ذخیره شد.",
    "Could not create Onion Service": "ایجاد سرویس Onion ممکن نبود",
    "Stop before editing": "پیش از ویرایش متوقف کنید",
    "Stop this Onion Service before changing its settings.": "پیش از تغییر تنظیمات این سرویس Onion، آن را متوقف کنید.",
    "Onion Service settings saved.": "تنظیمات سرویس Onion ذخیره شد.",
    "Could not update Onion Service": "اعمال تغییرات روی سرویس Onion ممکن نشد",
    "Checking the local web server and creating the Onion Service…": "در حال بررسی وب‌سرور محلی و ایجاد سرویس Onion…",
    "Rotating the Onion Service identity…": "در حال تغییر هویت سرویس Onion…",
    "Rules that prevent selected hosts from using the TorProxy route.": "قوانینی که اجازه نمی‌دهند میزبان‌های انتخاب‌شده از مسیر TorProxy استفاده کنند.",
    "Search blocked hosts…": "جست‌وجوی میزبان‌های مسدودشده…",
    "No blocked hosts yet. Add a hostname below to create your first rule.": "هنوز میزبانی مسدود نشده است. برای افزودن اولین قانون، نام میزبان را در پایین وارد کنید.",
    "Add a host rule": "افزودن قانون میزبان",
    "Examples: *.ir, *.x.com, *-api.example.com; =host matches exactly.": "نمونه‌ها: ‎*.ir، ‎*.x.com، ‎*-api.example.com؛ ‎=host فقط همان میزبان را تطبیق می‌دهد.",
    "*.example.com or *-api.example.com": "‎*.example.com یا ‎*-api.example.com",
    "Add rule": "افزودن قانون",
    "Changes are saved to the current host-rule list.": "تغییرات در فهرست فعلی قوانین میزبان ذخیره می‌شوند.",
    "No rules match this search. Try another hostname.": "هیچ قانونی با این جست‌وجو پیدا نشد. نام میزبان دیگری را امتحان کنید.",
    "Could not remove rule": "حذف قانون ممکن نشد",
    "Enter a hostname first.": "ابتدا نام میزبان را وارد کنید.",
    "Invalid host rule": "قانون میزبان معتبر نیست",
    "Rules for destinations that should bypass the TorProxy routing policy.": "قوانین مربوط به مقصدهایی که باید مستقیماً و خارج از مسیر TorProxy متصل شوند.",
    "Search excluded hosts…": "جست‌وجوی میزبان‌های با اتصال مستقیم…",
    "No excluded hosts yet. Add a hostname below to create your first rule.": "هنوز میزبانی برای اتصال مستقیم تعریف نشده است. برای افزودن اولین میزبان، نام آن را وارد کنید.",
    "Add an exclusion": "افزودن استثنا",
    "Direct bypass (outside Tor). Patterns: *.ir, *.x.com, *-api.example.com; =host is exact.": "عبور مستقیم (خارج از Tor). الگوها: ‎*.ir، ‎*.x.com، ‎*-api.example.com؛ ‎=host فقط میزبان دقیق است.",
    "Excluded rules connect directly outside Tor. host.com: host and subdomains; =host.com: exact; *.host.com: subdomains only; *-api.host.com: wildcard within one DNS label.": "میزبان‌های این فهرست مستقیماً و خارج از Tor متصل می‌شوند. host.com: میزبان و زیردامنه‌ها؛ =host.com: فقط همین میزبان؛ *.host.com: فقط زیردامنه‌ها؛ *-api.host.com: الگو در یک بخش از نام دامنه.",
    "Onion URL copied.": "نشانی Onion کپی شد.",
    "Direct mode does not configure Bridge records.": "حالت مستقیم، رکوردهای Bridge را پیکربندی نمی‌کند.",
    "Bridge list required": "فهرست پل الزامی است",
    "Add at least one complete Bridge record or choose another connection mode.": "حداقل یک رکورد کامل Bridge اضافه کنید یا حالت اتصال دیگری انتخاب کنید.",
    "Invalid WebTunnel SNI": "SNI مربوط به WebTunnel نامعتبر است",
    "Address family required": "نوع نشانی الزامی است",
    "Enable IPv4, IPv6, or both.": "IPv4، IPv6 یا هر دو را فعال کنید.",
    "The default browser must be configured to route .onion addresses through Tor.": "مرورگر پیش‌فرض باید برای مسیریابی نشانی‌های ‎.onion از طریق Tor پیکربندی شده باشد.",
    "Request logs": "گزارش درخواست‌ها",
    "Open request and traffic history for this Onion Service": "بازکردن تاریخچهٔ درخواست‌ها و ترافیک این سرویس Onion",
    "New address": "نشانی جدید",
    "Copy Onion address": "کپی نشانی Onion",
    "Show Onion address as a QR code": "نمایش نشانی Onion به‌صورت کد QR",
    "Copy client key": "کپی کلید کاربر",
    "Open address": "بازکردن نشانی",
    "Client authorization unavailable": "مجوزدهی کاربر در دسترس نیست",
    "Network diagnostics unavailable.": "عیب‌یابی شبکه در دسترس نیست.",
    "Dashboard refresh failed: {error}": "تازه‌سازی داشبورد ناموفق بود: {error}",
    "connected": "متصل",
    "connecting": "در حال اتصال",
    "disconnected": "قطع‌شده",
    "ready": "آماده",
    "failed": "ناموفق",
    "active": "فعال",
    "waiting": "در انتظار",
    "inactive": "غیرفعال",
    "username": "نام کاربری",
    "password": "گذرواژه",
    "SOCKS5 proxy": "پراکسی SOCKS5",
    "HTTP CONNECT proxy": "پراکسی HTTP CONNECT",
    "Stored separately from config.json": "جدا از config.json ذخیره می‌شود",
    "Primary Tor pool": "مجموعهٔ Tor اصلی",
    "Tor service": "سرویس Tor",
    "Tor profile": "پروفایل Tor",
    "System proxy active": "پراکسی سیستم فعال است",
    "Tunnel state is unavailable": "وضعیت تونل در دسترس نیست",
    "Connection state": "وضعیت اتصال",
    "Proxy stopped": "پراکسی متوقف است",
    "PROXY RUNNING": "پراکسی در حال اجرا",
    "PROXY CONNECTING": "پراکسی در حال اتصال",
    "Tor bootstrap": "راه‌اندازی اولیهٔ Tor",
    "Bootstrap": "راه‌اندازی اولیه",
    "No bridge addresses saved": "هیچ نشانی پلی ذخیره نشده است",
    "System proxy unchanged": "پراکسی سیستم بدون تغییر باقی می‌ماند",
    "System proxy cleared": "پراکسی سیستم پاک شد",
    "Traffic history": "تاریخچهٔ ترافیک",
    "Current throughput": "سرعت انتقال فعلی",
    "Network diagnostics": "عیب‌یابی شبکه",
    "Runtime status": "وضعیت محیط اجرا",
    "Restart runtime": "راه‌اندازی مجدد محیط اجرا",
    "Open event log": "بازکردن گزارش رویدادها",
    "Event log": "گزارش رویدادها",
    "Exit IP": "IP خروجی",
    "Public IP": "IP عمومی",
    "Connection details": "جزئیات اتصال",
    "Local HTTP endpoint": "نقطهٔ پایانی HTTP محلی",
    "Main Tor SOCKS endpoint": "نقطهٔ پایانی SOCKS مربوط به Tor اصلی",
    "Open official source": "بازکردن منبع رسمی",
    "View logs": "مشاهدهٔ گزارش‌ها",
    "Show logs": "نمایش گزارش‌ها",
    "Hide logs": "پنهان‌کردن گزارش‌ها",
    "Apply changes": "اعمال تغییرات",
    "Use selected version": "استفاده از نسخهٔ انتخاب‌شده",
    "Selected version": "نسخهٔ انتخاب‌شده",
    "Installed version": "نسخهٔ نصب‌شده",
    "No compatible release found": "نسخهٔ سازگاری پیدا نشد",
    "No bundles installed": "هیچ بسته‌ای نصب نشده است",
    "No profiles yet": "هنوز پروفایلی وجود ندارد",
    "No services yet": "هنوز سرویسی وجود ندارد",
    "No rules yet": "هنوز قانونی ثبت نشده است",
    "10–86400 seconds": "۱۰ تا ۸۶۴۰۰ ثانیه",
    "host.com: host and subdomains; =host.com: exact host; *.host.com: subdomains only; *-api.host.com: wildcard within one DNS label.": "host.com: میزبان و زیردامنه‌ها؛ =host.com: فقط میزبان دقیق؛ *.host.com: فقط زیردامنه‌ها؛ *-api.host.com: الگو در یک بخش نام دامنه.",
    "0 bridges": "0 پل",
    "0 profiles": "0 پروفایل",
    "0 services": "0 سرویس",
    "0 rules": "۰ قانون",
    "Tor bootstrap completed": "راه‌اندازی Tor کامل شد",
    "Connection established": "اتصال برقرار شد",
    "Tor is connected": "Tor متصل شد",
    "Automatic mode is on.": "حالت خودکار روشن است.",
    "Go to Settings": "رفتن به تنظیمات",
    "Global shortcut issue": "مشکل میانبر سراسری",
    "all": "همه",
    "running": "در حال اجرا",
    "stopped": "متوقف",
    "error": "خطا",
    "paused": "متوقف‌شده",
    "empty": "خالی",
    "other": "سایر",
    "local": "محلی",
    "remote": "راه‌دور",
    "automatic": "خودکار",
    "manual": "دستی",
    "direct": "مستقیم",
    "custom": "سفارشی",
    "public": "عمومی",
    "private": "خصوصی",
    "temporary": "موقت",
    "persistent": "پایدار",
    "none": "هیچ‌کدام",
    "main": "اصلی",
    "system": "سیستم",
    "unknown": "نامشخص",
    "yes": "بله",
    "no": "خیر",
    "On": "روشن",
    "Off": "خاموش",
    "Could not create the private startup channel: %1": "ایجاد کانال خصوصی شروع برنامه ممکن نبود: %1",
    "Could not create the per-user startup log directory.": "ایجاد پوشهٔ گزارش شروع برنامه برای کاربر ممکن نبود.",
    "The operating system could not start TorProxy: %1": "سیستم‌عامل نتوانست TorProxy را شروع کند: %1",
    "TorProxy reported a startup failure.": "TorProxy خطایی هنگام شروع گزارش کرد.",
    "The launcher could not verify ownership of the startup process.": "لانچر نتوانست مالکیت فرایند شروع را تأیید کند.",
    "The launcher lost supervision of the TorProxy startup process.": "لانچر نظارت بر فرایند شروع TorProxy را از دست داد.",
    "TorProxy is ready": "TorProxy آماده است",
    "The TorProxy process crashed before startup completed.": "فرایند TorProxy پیش از تکمیل شروع، از کار افتاد.",
    "The main TorProxy executable is missing or is not executable: %1": "فایل اجرایی اصلی TorProxy پیدا نشد یا قابل اجرا نیست: %1",
    "The TorProxy process exited before reporting READY (exit code %1).": "فرایند TorProxy پیش از اعلام آمادگی خارج شد (کد خروج %1).",
    "Starting the TorProxy desktop process…": "در حال شروع فرایند دسکتاپ TorProxy…",
    "This page could not be loaded": "بارگذاری این صفحه ممکن نبود.",
    "Overview": "نمای کلی",
    "Show window": "نمایش پنجره",
    "Minimize": "کمینه‌سازی",
    "Maximize": "بیشینه‌سازی",
    "Restore window": "بازگردانی پنجره",
    "Restore down": "بازگردانی اندازهٔ پنجره",
    "Pin to tray": "فرستادن به System Tray",
    "Quit application": "خروج از برنامه",
    "Application menu": "منوی برنامه",
    "Window": "پنجره",
    "Window controls": "کنترل‌های پنجره",
    "Open settings": "بازکردن تنظیمات",
    "Open Home": "بازکردن خانه",
    "Onion hosting": "میزبانی Onion",
    # Remaining navigation, notification and connection-state labels.
    "Bundles": "بسته‌ها",
    "Tunnel": "تونل",
    "Manage software components": "مدیریت اجزای نرم‌افزار",
    "Recent activity": "فعالیت‌های اخیر",
    "You're all caught up": "همهٔ اعلان‌ها را دیده‌اید",
    "Tor startup failed": "شروع Tor ناموفق بود",
    "A quick reference for navigating TorProxy and controlling the application.": "راهنمایی سریع برای پیمایش در TorProxy و کنترل برنامه.",
    "NAVIGATION": "پیمایش",
    "APPLICATION": "برنامه",
    "GLOBAL": "سراسری",
    "Open the connection dashboard": "بازکردن داشبورد اتصال",
    "Configure Tor and application behavior": "پیکربندی رفتار Tor و برنامه",
    "Block Host": "مسدودسازی میزبان",
    "Manage blocked host rules": "مدیریت قوانین میزبان‌های مسدودشده",
    "Exclude Host": "اتصال مستقیم میزبان",
    "Manage bypass rules": "مدیریت قوانین عبور مستقیم",
    "Browse Tor releases and local bundles": "مشاهدهٔ نسخه‌های Tor و بسته‌های محلی",
    "Open this reference page": "بازکردن این صفحهٔ راهنما",
    "Confirm and close the application": "تأیید و بستن برنامه",
    "Show / hide TorProxy": "نمایش / پنهان‌کردن TorProxy",
    "Toggle the main window from anywhere. This shortcut is configurable.": "نمایش یا پنهان‌کردن پنجرهٔ اصلی از هر بخش؛ این میانبر قابل تغییر است.",
    "Record a new global shortcut (Enter applies, Esc cancels)": "ثبت میانبر سراسری جدید (Enter اعمال می‌کند و Esc لغو می‌کند)",
    "Shortcut capture could not be started": "شروع دریافت میانبر ممکن نبود",
    "Shortcut could not be applied": "اعمال میانبر ممکن نبود",
    "NOT CONNECTED": "اتصال برقرار نیست",
    "CONNECTED TO TOR": "به شبکهٔ Tor متصل است",
    "CONNECTED · {ready}/{total} TOR INSTANCES READY": "متصل · {ready}/{total} نمونهٔ Tor آماده‌اند",
    "TOR INSTANCES RECONNECTING…": "نمونه‌های Tor در حال اتصال مجدد هستند…",
    "TOR STARTUP FAILED · SEE EVENT LOG": "شروع Tor ناموفق بود · گزارش رویدادها را ببینید",
    "TOR BUNDLE REQUIRED": "بستهٔ Tor لازم است",
    "CHECKING PORTS…": "در حال بررسی درگاه‌ها…",
    "CONNECTION CANCELLED": "اتصال لغو شد",
    "CONNECTION PREFLIGHT FAILED": "بررسی‌های پیش از اتصال ناموفق بود",
    "PORT CHECK FAILED": "بررسی درگاه‌ها ناموفق بود",
    "CONNECTING TO TOR": "در حال اتصال به Tor",
    "CONNECTION FAILED": "اتصال ناموفق بود",
    "DISCONNECTING…": "در حال قطع اتصال…",
    "Disconnecting…": "در حال قطع اتصال…",
    "Connecting…": "در حال اتصال…",
    "No bridge addresses saved yet. Paste one or more complete bridge records above.": "هنوز نشانی پلی ذخیره نشده است. یک یا چند رکورد کامل پل را در بالا وارد کنید.",
    "✓ Connected · observed as the first hop of a built circuit": "✓ متصل · به‌عنوان نخستین گام در مدار ساخته‌شده شناسایی شد",

    # Reviewed page-specific wording for ports, Custom Tor and Developer Tor.
    "Port": "پورت",
    "Ports": "پورت‌ها",
    "PORT": "پورت",
    "Copy port": "کپی پورت",
    "Copy the complete host:port endpoint": "کپی نشانی کامل میزبان و پورت",
    "Listener ports": "پورت‌های شنونده",
    "Port 1–65535": "پورت از ۱ تا ۶۵۵۳۵",
    "SOCKS port": "پورت SOCKS",
    "DNS port": "پورت DNS",
    "Proxy port": "پورت پراکسی",
    "Local port": "پورت محلی",
    "Onion port": "پورت Onion",
    "Invalid port mappings": "نگاشت پورت‌ها معتبر نیست",
    "A single Onion Service can publish at most 16 port mappings.": "هر سرویس Onion حداکثر می‌تواند ۱۶ نگاشت پورت داشته باشد.",
    " instances": " نمونه",
    " workers": " کارگر",
    " sec": " ثانیه",
    "Installed": "نصب‌شده",
    "App bundled": "همراه برنامه",
    "unavailable": "در دسترس نیست",
    "Custom Tor configuration": "تنظیمات Tor سفارشی",
    "Settings are saved automatically when changed.": "هر تغییری به‌طور خودکار ذخیره می‌شود.",
    "Primary connection health": "وضعیت اتصال اصلی",
    "Primary Tor pool is not running.": "هیچ‌یک از پردازه‌های Tor اصلی در حال اجرا نیست.",
    "Manage custom Tor services": "مدیریت سرویس‌های مستقل Tor",
    "Create profiles, assign listener ports, start or stop Tor processes and inspect live logs from the Custom Tor page.": "در صفحهٔ Tor سفارشی می‌توانید پروفایل‌های جداگانه بسازید، پورت‌ها را تنظیم کنید، پردازه‌های Tor را اجرا یا متوقف کنید و گزارش زندهٔ آن‌ها را ببینید.",
    "Open Custom Tor": "رفتن به Tor سفارشی",
    "Tor services": "سرویس‌های Tor",
    "Each profile runs its own Tor process with a separate DataDirectory, ControlPort cookie, log file and listener ports.": "هر پروفایل، یک پردازهٔ مستقل Tor با پوشهٔ داده، کوکی ControlPort، فایل گزارش و پورت‌های شنوندهٔ جداگانه دارد.",
    "e.g. personal or work": "مثلاً: شخصی یا کاری",
    "A readable name": "یک نام قابل‌تشخیص",
    "Use Main Tor's selected executable, or pin this profile to an installed, integrity-checked and platform-compatible Expert Bundle version.": "از فایل اجرایی انتخاب‌شده برای Tor اصلی استفاده کنید یا یک نسخهٔ نصب‌شده و سازگار با سیستم را که صحت فایل‌هایش بررسی شده، برای این پروفایل انتخاب کنید.",
    "Use Main Tor's default bundle": "استفاده از بستهٔ انتخاب‌شده برای Tor اصلی",
    "ControlPort": "ControlPort",
    "0 disables DNSPort": "برای غیرفعال‌کردن DNSPort مقدار ۰ را وارد کنید.",
    "Use the primary Tor service's bridge settings": "استفاده از تنظیمات پل‌های Tor اصلی",
    "Bridge source": "منبع پل‌ها",
    "Enable bridges for this profile": "استفاده از پل‌ها برای این پروفایل",
    "Profile bridges": "پل‌های این پروفایل",
    "Paste one complete Tor bridge record per line.\nUsed only when the primary bridge settings option is unchecked.": "هر رکورد کامل پل Tor را در یک سطر وارد کنید.\nاین فهرست فقط زمانی استفاده می‌شود که گزینهٔ استفاده از پل‌های Tor اصلی غیرفعال باشد.",
    "Bridge records": "رکوردهای پل",
    "Automatic: user data / tor-services / profile-id": "خودکار: پوشهٔ دادهٔ کاربر / tor-services / شناسهٔ پروفایل",
    "Data directory": "پوشهٔ داده",
    "Browse…": "انتخاب…",
    "Advanced network options": "تنظیمات پیشرفتهٔ شبکه",
    "Hide advanced network options": "بستن تنظیمات پیشرفتهٔ شبکه",
    "Network options": "تنظیمات شبکه",
    "Direct · no upstream proxy": "اتصال مستقیم · بدون پراکسی واسط",
    "127.0.0.1 or proxy.example.net": "127.0.0.1 یا proxy.example.net",
    "Stored outside config.json": "جدا از config.json ذخیره می‌شود",
    "Stored separately from config.json": "جدا از config.json ذخیره می‌شود",
    "Upstream proxy": "پراکسی واسط",
    "Proxy host": "میزبان پراکسی",
    "Proxy username": "نام کاربری پراکسی",
    "Proxy password": "گذرواژهٔ پراکسی",
    "Allow IPv4": "استفاده از IPv4",
    "Allow IPv6": "استفاده از IPv6",
    "Max circuit dirtiness": "حداکثر مدت استفاده از یک مدار",
    "New circuit period": "فاصلهٔ ساخت مدار جدید",
    "Startup timeout": "مهلت شروع",
    "Shutdown timeout": "مهلت توقف",
    "Network settings are isolated per profile. Proxy credentials are stored in a permission-restricted file, not in config.json. Changing these values requires the profile to be stopped and restarted.": "تنظیمات شبکه برای هر پروفایل جداگانه است. نام کاربری و گذرواژهٔ پراکسی در فایلی با دسترسی محدود و خارج از config.json ذخیره می‌شوند. برای اعمال تغییرات، پروفایل را متوقف و دوباره اجرا کنید.",
    "Save changes": "ذخیرهٔ تغییرات",
    "Suggest a free adjacent SOCKS/ControlPort pair for a new profile.": "پیشنهاد دو پورت آزاد و متوالی برای SOCKS و ControlPort پروفایل جدید.",
    "The profile's own bridge list is used when enabled.": "در صورت فعال‌بودن، از فهرست پل‌های همین پروفایل استفاده می‌شود.",
    "Enable profile-specific bridges and disable primary bridge inheritance to edit this list.": "برای ویرایش این فهرست، پل‌های اختصاصی پروفایل را فعال کنید تا تنظیمات پل از Tor اصلی به ارث نرسد.",
    "Choose an isolated Tor DataDirectory": "انتخاب پوشهٔ دادهٔ مستقل برای Tor",
    "Profile ID must start with a letter or digit and contain only letters, digits, '.', '_' or '-'.": "شناسهٔ پروفایل باید با حرف یا عدد شروع شود و فقط شامل حروف، اعداد و نویسه‌های نقطه، زیرخط یا خط تیره باشد.",
    "Display name must contain at most 80 characters.": "نام نمایشی نباید بیش از ۸۰ نویسه باشد.",
    "SOCKS, ControlPort and DNSPort must use different ports.": "پورت‌های SOCKS، ControlPort و DNSPort باید با هم متفاوت باشند.",
    "Add at least one valid bridge record or disable profile-specific bridges.": "حداقل یک رکورد پل معتبر وارد کنید یا استفاده از پل‌های اختصاصی پروفایل را غیرفعال کنید.",
    "Enter the upstream proxy host or choose Direct.": "میزبان پراکسی واسط را وارد کنید یا اتصال مستقیم را انتخاب کنید.",
    "Enter both upstream proxy username and password, or leave both empty.": "نام کاربری و گذرواژهٔ پراکسی واسط را هر دو وارد کنید یا هر دو را خالی بگذارید.",
    "Upstream proxy credentials must be 1–255 printable characters.": "اطلاعات ورود پراکسی واسط باید بین ۱ تا ۲۵۵ نویسهٔ قابل‌نمایش داشته باشد.",
    "At least one of IPv4 or IPv6 must be allowed.": "باید دست‌کم IPv4 یا IPv6 را فعال بگذارید.",
    "Choose an available version or use Main Tor's default bundle.": "یک نسخهٔ در دسترس انتخاب کنید یا از بستهٔ پیش‌فرض Tor اصلی استفاده کنید.",
    "Dedicated Custom Tor page for creating and managing isolated profiles.": "صفحهٔ اختصاصی Tor سفارشی برای ساخت و مدیریت پروفایل‌های مستقل.",
    "Independent Tor profiles": "پروفایل‌های مستقل Tor",
    "0 profiles": "۰ پروفایل",
    "Create and manage independent Tor processes for separate applications or identities. Each profile has its own SOCKS, ControlPort, optional DNSPort, DataDirectory, control cookie and live log.": "برای برنامه‌ها یا هویت‌های جداگانه، پردازه‌های مستقل Tor بسازید و آن‌ها را مدیریت کنید. هر پروفایل پورت SOCKS، ControlPort، DNSPort اختیاری، پوشهٔ داده، کوکی کنترل و گزارش زندهٔ جداگانه دارد.",
    "Primary connection redundancy": "پایداری اتصال اصلی",
    "Main Tor instances": "پردازه‌های Tor اصلی",
    "Number of isolated Tor processes behind the stable SOCKS endpoint used by the main HTTP proxy and System Tunnel. New connections fail over to a healthy instance; existing TCP connections cannot be moved and may need to reconnect. Applies on the next connection.": "تعداد پردازه‌های مستقل Tor که اتصال پایدار SOCKS برای پراکسی HTTP اصلی و تونل سیستم را فراهم می‌کنند. اتصال‌های جدید در صورت نیاز به پردازهٔ سالم دیگری منتقل می‌شوند؛ اتصال‌های TCP فعلی قابل‌انتقال نیستند و ممکن است نیاز به اتصال مجدد داشته باشند. این مقدار از اتصال بعدی اعمال می‌شود.",
    "Number of Tor workers backing the primary connection. Allowed range: 1–4.": "تعداد پردازه‌های Tor پشتیبان اتصال اصلی. بازهٔ مجاز: ۱ تا ۴.",
    "Parallel bridge checks": "بررسی هم‌زمان پل‌ها",
    "Concurrent bridge probes": "بررسی هم‌زمان پل‌ها",
    "When Auto prune is enabled, bridge preflight runs in parallel using a bounded thread pool: each unique record is tested once in its own temporary Tor process. Higher concurrency can finish faster, but uses more CPU, memory and sockets.": "وقتی پاک‌سازی خودکار فعال است، پل‌ها با چند کارگر هم‌زمان بررسی می‌شوند؛ هر رکورد یکتا فقط یک‌بار و در پردازهٔ موقت Tor آزمایش می‌شود. تعداد بیشتر بررسی‌های هم‌زمان کار را سریع‌تر می‌کند، اما CPU، حافظه و سوکت‌های بیشتری مصرف می‌کند.",
    "Maximum parallel bridge checks. Allowed range: 1–8.": "حداکثر تعداد بررسی هم‌زمان پل‌ها. بازهٔ مجاز: ۱ تا ۸.",
    "Service operations": "عملیات سرویس‌ها",
    "Concurrent service operations": "اجرای هم‌زمان سرویس‌ها",
    "Maximum number of isolated services started or stopped in parallel by Start all / Stop all.": "حداکثر تعداد سرویس‌های مستقلی که با گزینه‌های «شروع همه» یا «توقف همه» هم‌زمان اجرا یا متوقف می‌شوند.",
    "Create a new isolated Custom Tor profile.": "ساخت یک پروفایل مستقل جدید برای Tor سفارشی.",
    "No isolated Tor profiles yet. Add one to create a separate Tor instance.": "هنوز هیچ پروفایل Tor سفارشی نساخته‌اید. برای شروع، یک پروفایل جدید بسازید.",
    "The primary Tor bundle is ready. Additional profiles use independent Tor processes.": "بستهٔ Tor اصلی آماده است. پروفایل‌های اضافی با پردازه‌های مستقل Tor اجرا می‌شوند.",
    "Install or select a Tor Expert Bundle to start isolated service profiles.": "برای اجرای پروفایل‌های مستقل، یک بستهٔ Tor Expert نصب کنید یا نسخهٔ نصب‌شده‌ای را انتخاب کنید.",
    "Tor Check verified": "اتصال Tor با Tor Check تأیید شد",
    "Reachable · Tor Check unverified": "در دسترس است · تأییدنشده توسط Tor Check",
    "Tor process ready · checking network": "پردازهٔ Tor آماده است · در حال بررسی شبکه",
    "Process running · Tor network unavailable": "پردازه در حال اجراست · شبکهٔ Tor در دسترس نیست",
    "Starting or bootstrapping": "در حال شروع و اتصال به شبکه",
    "Waiting for instance status.": "در انتظار دریافت وضعیت پردازه‌ها.",
    "Tor egress verified": "اتصال خروجی Tor تأیید شد",
    "Tor SOCKS reachable · Tor Check unavailable (unverified)": "پورت SOCKS در دسترس است · Tor Check پاسخ نمی‌دهد و اتصال تأیید نشده است",
    "Tor egress degraded · one failed check; endpoint retained temporarily": "کیفیت اتصال Tor کاهش یافته است · یک بررسی ناموفق بود؛ نشانی اتصال موقتاً حفظ شده است",
    "Tor egress could not be verified.": "امکان تأیید اتصال خروجی Tor وجود نداشت.",
    "Tor network unavailable · ": "شبکهٔ Tor در دسترس نیست · ",
    "A verified Tor process survived the previous TorProxy session · Stop it to reconcile ownership.": "یک پردازهٔ تأییدشدهٔ Tor از نشست قبلی TorProxy باقی مانده است · برای تعیین تکلیف آن، توقف را بزنید.",
    "A saved Tor PID is alive but its identity cannot be verified · it will not be signalled or reused.": "پردازه‌ای با شناسهٔ ذخیره‌شده هنوز فعال است، اما هویت آن تأیید نشده؛ بنابراین فرمانی به آن ارسال نمی‌شود و دوباره از آن استفاده نخواهد شد.",
    "Checking real Tor network connectivity…": "در حال بررسی اتصال واقعی به شبکهٔ Tor…",
    "Tor service is stopped.": "سرویس Tor متوقف است.",
    "Tor process is not ready for network checks.": "پردازهٔ Tor هنوز برای بررسی شبکه آماده نیست.",
    "Network health has not been verified yet.": "وضعیت اتصال شبکه هنوز تأیید نشده است.",
    "Refresh health labels without rebuilding cards or disturbing scroll position.": "تازه‌کردن وضعیت اتصال بدون ساخت دوبارهٔ کارت‌ها یا تغییر موقعیت پیمایش.",
    "Stop this isolated Tor service before editing its ports or configuration.": "برای ویرایش پورت‌ها یا تنظیمات، ابتدا این سرویس مستقل Tor را متوقف کنید.",
    "Remove Tor service": "حذف سرویس Tor",
    "Its DataDirectory and log files will be left on disk.": "پوشهٔ داده و فایل‌های گزارش آن روی دیسک باقی می‌مانند.",
    "Stop the service before removing its profile.": "پیش از حذف پروفایل، سرویس را متوقف کنید.",
    "Restoring saved isolated Tor profiles. Try Start again when the list is ready.": "در حال بازیابی پروفایل‌های مستقل ذخیره‌شدهٔ Tor هستیم. پس از آماده‌شدن فهرست، دوباره شروع را بزنید.",
    "Stop independently of an in-flight start; Force Stop can escalate a graceful Stop.": "این سرویس را حتی هنگام شروع هم متوقف کنید؛ در صورت کامل‌نشدن توقف عادی، از توقف اجباری استفاده کنید.",
    "Custom Tor services are not registered; install a Tor bundle first.": "سرویس‌های Tor سفارشی ثبت نشده‌اند؛ ابتدا یک بستهٔ Tor نصب کنید.",
    "Open the real per-profile Tor log, including while startup is in progress.": "گزارش واقعی Tor همین پروفایل را باز کنید؛ حتی اگر فرایند شروع هنوز ادامه دارد.",
    "Developer Tor Settings": "تنظیمات Tor توسعه‌دهنده",
    "Configure the network used by the dedicated Developer Tor process. These preferences do not modify Main Tor or Custom Tor settings.": "شبکهٔ مورد استفادهٔ پردازهٔ مستقل Tor توسعه‌دهنده را تنظیم کنید. این گزینه‌ها تغییری در تنظیمات Tor اصلی یا Tor سفارشی ایجاد نمی‌کنند.",
    "Connection and bridges": "روش اتصال و پل‌ها",
    "Direct connection": "اتصال مستقیم (بدون استفاده از پل)",
    "Paste complete Bridge records, one per line…\nExample: obfs4 192.0.2.10:443 0123456789ABCDEF0123456789ABCDEF01234567 cert=… iat-mode=0": "رکوردهای کامل پل را وارد کنید؛ هر رکورد در یک سطر…\nنمونه: obfs4 192.0.2.10:443 0123456789ABCDEF0123456789ABCDEF01234567 cert=… iat-mode=0",
    "Use the hostname from each WebTunnel url= field": "استفاده از نام میزبان موجود در فیلد url= هر رکورد WebTunnel",
    "Optional. This is applied only to WebTunnel Bridge records and takes effect after restarting Developer Tor.": "اختیاری است. این مقدار فقط برای رکوردهای پل WebTunnel استفاده می‌شود و پس از راه‌اندازی دوبارهٔ Tor توسعه‌دهنده اعمال خواهد شد.",
    "Use Go's native TLS fingerprint (WebTunnel compatibility mode)": "استفاده از اثرانگشت TLS خود Go (حالت سازگاری WebTunnel)",
    "Adds utls=none to WebTunnel Bridge records, replacing uTLS ClientHello impersonation with Go's native TLS fingerprint. Recommended for Lyrebird unsupported-curve errors.": "با افزودن utls=none به رکوردهای پل WebTunnel، شبیه‌سازی uTLS ClientHello با اثرانگشت TLS خود Go جایگزین می‌شود. برای خطای منحنی TLS پشتیبانی‌نشده در Lyrebird پیشنهاد می‌شود.",
    "Compatibility workaround for Lyrebird's unsupported TLS curve error. Only WebTunnel records are changed; obfs4, Snowflake and vanilla bridges are unaffected. SNI is retained. Applies after restarting Developer Tor.": "راهکار سازگاری برای خطای منحنی TLS پشتیبانی‌نشده در Lyrebird. فقط رکوردهای WebTunnel تغییر می‌کنند و پل‌های obfs4، Snowflake و معمولی دست‌نخورده می‌مانند. مقدار SNI حفظ می‌شود. تغییرات پس از راه‌اندازی دوبارهٔ Tor توسعه‌دهنده اعمال می‌شوند.",
    "Advanced network": "تنظیمات پیشرفتهٔ شبکه",
    "Max circuit dirtiness (seconds)": "حداکثر مدت استفاده از یک مدار (ثانیه)",
    "New circuit period (seconds)": "فاصلهٔ ساخت مدار تازه (ثانیه)",
    "Startup timeout (seconds)": "مهلت راه‌اندازی (ثانیه)",
    "Shutdown timeout (seconds)": "مهلت توقف (ثانیه)",
    "Upstream proxy (optional)": "پراکسی واسط (اختیاری)",
    "No upstream proxy": "بدون پراکسی واسط",
    "Proxy type": "نوع پراکسی",
    "Username (optional)": "نام کاربری (اختیاری)",
    "Password (optional)": "گذرواژه (اختیاری)",
    "Tor connects to the network through this proxy. Credentials are stored in a separate per-user file with restrictive permissions and are written to the protected Developer Tor torrc only while starting. The proxy host itself is resolved by the local system.": "Tor از طریق این پراکسی به شبکه وصل می‌شود. اطلاعات ورود در فایلی جداگانه و با دسترسی محدود برای همین کاربر ذخیره می‌شود و فقط هنگام شروع، در فایل محافظت‌شدهٔ torrc مربوط به Tor توسعه‌دهنده نوشته می‌شود. نام میزبان پراکسی توسط سیستم محلی پیدا می‌شود.",
    "The saved Main Tor bridge list is read when Developer Tor starts. Main Tor must have bridge mode enabled; Main Tor's process and DataDirectory are not reused.": "فهرست پل‌های ذخیره‌شدهٔ Tor اصلی هنگام شروع Tor توسعه‌دهنده خوانده می‌شود. حالت پل باید در Tor اصلی فعال باشد؛ اما از پردازه و پوشهٔ دادهٔ Tor اصلی استفادهٔ مجدد نمی‌شود.",
    "These records are stored separately and are used only by Developer Tor. Supported transports: obfs4, Snowflake, WebTunnel and meek_lite.": "این رکوردها جداگانه ذخیره می‌شوند و فقط در Tor توسعه‌دهنده کاربرد دارند. روش‌های پشتیبانی‌شده: obfs4، Snowflake، WebTunnel و meek_lite.",
    "Direct mode does not configure Bridge records.": "در حالت اتصال مستقیم، رکورد پل تنظیم نمی‌شود.",
    "Save settings": "ذخیرهٔ تنظیمات",
    "Publish local applications as v3 Onion Services · Separate from Main and Custom Tor.": "برنامه‌های محلی را به‌صورت سرویس Onion نسخهٔ ۳ منتشر کنید · مستقل از Tor اصلی و Tor سفارشی.",
    "DEVELOPER TOR RUNTIME": "محیط اجرای Tor توسعه‌دهنده",
    "Developer Tor is stopped.": "Tor توسعه‌دهنده متوقف است.",
    "Saved connection settings will apply when Developer Tor starts.": "تنظیمات اتصال ذخیره‌شده هنگام شروع Tor توسعه‌دهنده اعمال می‌شوند.",
    "Start runtime": "اجرای Tor توسعه‌دهنده",
    "Stop runtime": "توقف Tor توسعه‌دهنده",
    "Restart runtime": "راه‌اندازی دوبارهٔ Tor توسعه‌دهنده",
    "Tor runtime logs": "گزارش‌های Tor توسعه‌دهنده",
    "TOTAL IN": "دریافتی کل",
    "TOTAL OUT": "ارسالی کل",
    "HTTP SESSIONS": "نشست‌های HTTP",
    "CONNECTIONS": "اتصال‌ها",
    "ERRORS": "خطاها",
    "ACTIVE": "فعال",
    "Onion Services": "سرویس‌های Onion",
    "0 services": "۰ سرویس",
    "Filter services…": "جست‌وجوی سرویس‌ها…",
    "All states": "همهٔ وضعیت‌ها",
    "Create Onion Service": "ساخت سرویس Onion",
    "No Onion Services yet. Create one to publish a local web application.": "هنوز هیچ سرویس Onion نساخته‌اید. برای انتشار برنامهٔ محلی خود، یک سرویس بسازید.",
    "No Onion Services yet.\nCreate an isolated v3 Onion Service to publish a local application. Map a loopback application address and choose public or private access.": "هنوز سرویس Onion ندارید.\nبرای انتشار برنامهٔ محلی، یک سرویس مستقل v3 بسازید، نشانی loopback برنامه را وارد کنید و دسترسی عمومی یا خصوصی را برگزینید.",
    "No services match the current search or state filter.\nClear the search or select All states to see your services.": "هیچ سرویسی با جست‌وجو یا فیلتر وضعیت فعلی مطابقت ندارد.\nجست‌وجو را پاک کنید یا «همهٔ وضعیت‌ها» را برگزینید.",
    "No Custom Tor profiles yet": "هنوز پروفایل Tor سفارشی ندارید",
    "Create an isolated Tor profile for a separate application or identity. Each profile gets its own SOCKS, ControlPort, optional DNSPort, data directory and log.": "برای برنامه یا هویت جداگانه، یک پروفایل مستقل Tor بسازید. هر پروفایل SOCKS، ControlPort، DNSPort اختیاری، پوشهٔ داده و گزارش مخصوص خود را دارد.",
    "Create first profile": "ساخت اولین پروفایل",
    "Publish a local development service through its own v3 Onion address. Only loopback targets are accepted; start your web server before enabling the service.": "سرویس محلی خود را با یک نشانی مستقل Onion نسخهٔ ۳ منتشر کنید. فقط نشانی‌های loopback پذیرفته می‌شوند؛ پیش از فعال‌کردن سرویس، وب‌سرور محلی را اجرا کنید.",
    "My local website": "وب‌سایت محلی من",
    "Optional additional mappings, one per line:\n443=8443  (same loopback host, local port 8443)\n8443=127.0.0.1:9443  or  [::1]:9443": "نگاشت‌های اضافی (اختیاری)، هر مورد در یک سطر:\n443=8443  (همان میزبان محلی، پورت 8443)\n8443=127.0.0.1:9443  یا  [::1]:9443",
    "Persistent · keep the same Onion address": "پایدار · حفظ همین نشانی Onion",
    "Temporary · remove when TorProxy exits": "موقت · حذف هنگام خروج از TorProxy",
    "Public · anyone with the address": "عمومی · قابل‌دسترسی برای هرکس که نشانی را دارد",
    "Private · requires a client authorization key": "خصوصی · نیازمند کلید مجوز دسترسی کاربر",
    "Start this service automatically when Developer Tor starts": "با شروع Tor توسعه‌دهنده، این سرویس هم خودکار اجرا شود",
    "Service name": "نام سرویس",
    "Local IP address": "نشانی IP محلی",
    "Lifetime": "مدت نگهداری",
    "Access": "سطح دسترسی",
    "One Onion address can expose several TCP ports, each forwarded to a local loopback service. The additional rows are validated before Tor is asked to publish anything.": "یک نشانی Onion می‌تواند چند پورت TCP را در دسترس قرار دهد و هرکدام را به یک سرویس محلی هدایت کند. سطرهای اضافی پیش از انتشار توسط Tor بررسی می‌شوند.",
    "Privacy note: Onion routing hides the host IP from visitors, but the website itself can still reveal identifying information through pages, files, analytics, or server behavior. TorProxy does not sandbox your web application.": "نکتهٔ حریم خصوصی: مسیریابی Onion نشانی IP میزبان را از بازدیدکنندگان پنهان می‌کند، اما خود وب‌سایت ممکن است از طریق صفحه‌ها، فایل‌ها، ابزارهای آمارگیری یا رفتار سرور اطلاعات شناسایی‌کننده را آشکار کند. TorProxy برای برنامهٔ وب شما محیط ایزوله فراهم نمی‌کند.",
    "Service name required": "واردکردن نام سرویس الزامی است",
    "Enter a name for this Onion Service.": "برای این سرویس Onion یک نام وارد کنید.",
    "Local address required": "نشانی محلی الزامی است",
    "Enter 127.0.0.1 or ::1 as the local target.": "برای مقصد محلی، 127.0.0.1 یا ::1 را وارد کنید.",
    "Generate a new Onion address": "ساخت نشانی Onion جدید",
    "No services match the current search or state filter.": "با جست‌وجو یا فیلتر وضعیت فعلی، سرویسی پیدا نشد.",
    "Address will be assigned when the service starts": "پس از شروع سرویس، نشانی اختصاص داده می‌شود",
    "Copy Onion address": "کپی نشانی Onion",
    "Show Onion address as a QR code": "نمایش نشانی Onion به‌صورت کد QR",
    "Scan with Tor Browser to open this Onion Service. This is a private service, so visitors also need its client authorization key.": "برای بازکردن این سرویس Onion، با Tor Browser اسکن کنید. این سرویس خصوصی است و بازدیدکنندگان به کلید مجوز دسترسی نیز نیاز دارند.",
    "Scan with Tor Browser to open this Onion Service address.": "برای بازکردن این نشانی Onion، با Tor Browser اسکن کنید.",
    "Private access": "دسترسی خصوصی",
    "Public access": "دسترسی عمومی",
    "IN": "دریافتی",
    "OUT": "ارسالی",
    "ERR": "خطا",
    "Copy client key": "کپی کلید کاربر",
    "Open address": "بازکردن نشانی",
    "The default browser must be configured to route .onion addresses through Tor.": "مرورگر پیش‌فرض باید طوری تنظیم شده باشد که نشانی‌های .onion را از طریق Tor باز کند.",
    "Request logs": "گزارش درخواست‌ها",
    "Open request and traffic history for this Onion Service": "نمایش تاریخچهٔ درخواست‌ها و ترافیک این سرویس Onion",
    "New address": "نشانی جدید",
    "Rotate the identity. A running service is stopped and republished with a short interruption.": "هویت سرویس را عوض می‌کند. سرویس در حال اجرا برای مدت کوتاهی متوقف و سپس با نشانی تازه منتشر می‌شود.",
    "Failed or aborted local relay connections.": "اتصال‌های واسط محلی ناموفق یا نیمه‌کاره.",
    "Detected plaintext HTTP sessions (one first request line per TCP connection).": "نشست‌های HTTP بدون رمزگذاری شناسایی‌شده؛ برای هر اتصال TCP فقط نخستین خط درخواست ثبت می‌شود.",
    "The old identity was removed. Start the service to create its new Onion address.": "هویت قبلی حذف شد. برای ساخت نشانی Onion تازه، سرویس را شروع کنید.",

    # Additional explanations and validation text for the Custom/Developer Tor pages.
    "Configure how the primary Tor connection and custom Tor services use system resources.": "نحوهٔ استفادهٔ اتصال اصلی Tor و سرویس‌های Tor سفارشی از منابع سیستم را تنظیم کنید.",
    "Service profiles, listener ports, bridges and start/stop controls are managed on the separate Custom Tor page.": "پروفایل سرویس‌ها، پورت‌های شنونده، پل‌ها و دکمه‌های شروع و توقف را در صفحهٔ جداگانهٔ Tor سفارشی مدیریت کنید.",
    "Number of isolated Tor workers behind the primary SOCKS endpoint.": "تعداد پردازه‌های مستقل Tor پشت درگاه SOCKS اصلی.",
    "Backend selection strategy": "روش توزیع اتصال‌ها",
    "Balanced distributes new connections across healthy instances; Low latency prefers the lowest rolling end-to-end delay.": "حالت متعادل، اتصال‌های جدید را میان نمونه‌های سالم پخش می‌کند؛ حالت کمترین تأخیر، نمونه‌ای را ترجیح می‌دهد که کمترین تأخیر پیوسته را دارد.",
    "Low latency": "کمترین تأخیر",
    "Maximum number of parallel bridge preflight checks (CPU/memory use increases with this value).": "حداکثر تعداد بررسی‌های اولیهٔ پل به‌صورت هم‌زمان (با افزایش این مقدار، مصرف پردازنده و حافظه بیشتر می‌شود).",
    "Maximum number of independent custom Tor services started or stopped together.": "حداکثر تعداد سرویس‌های مستقل Tor سفارشی که می‌توان هم‌زمان شروع یا متوقف کرد.",
    "Saved backend selection strategy. It applies immediately to new connections.": "روش توزیع اتصال‌ها ذخیره شد و بلافاصله برای اتصال‌های جدید اعمال می‌شود.",
    "Could not roll back the primary Tor backend selection strategy.": "بازگرداندن روش توزیع اتصال‌های Tor اصلی ممکن نشد.",
    "Could not roll back the custom Tor pool worker limit.": "بازگرداندن تعداد کارگرهای هم‌زمان Tor سفارشی ممکن نشد.",
    "Edit custom Tor service": "ویرایش سرویس Tor سفارشی",
    "Create custom Tor service": "ساخت سرویس Tor سفارشی",
    "Profile ID": "شناسهٔ پروفایل",
    "Display name": "نام نمایشی",
    "Tor Expert Bundle": "بستهٔ تخصصی Tor",
    "Show the individually verified state of each primary Tor worker.": "وضعیت تأییدشدهٔ هر پردازهٔ Tor اصلی را جداگانه نمایش می‌دهد.",
    "PID unavailable": "شناسهٔ پردازه در دسترس نیست",
    "assignments are isolated between instances.": "تخصیص‌ها میان نمونه‌ها مستقل از یکدیگر هستند.",
    "bundle unavailable": "بسته در دسترس نیست",
    "not registered": "ثبت‌نشده",
    "needs attention": "نیازمند بررسی",
    "READY · UNVERIFIED": "آماده · تأییدنشده",
    "identity verified": "هویت تأیید شده است",
    "identity unverified": "هویت تأیید نشده است",
    "Restoring saved isolated Tor profiles…": "در حال بازیابی پروفایل‌های مستقل ذخیره‌شدهٔ Tor…",
    "Connection mode": "حالت اتصال",
    "WebTunnel SNI imitation": "شبیه‌سازی SNI در WebTunnel",
    "SOCKS5 proxy": "پراکسی SOCKS5",
    "HTTP CONNECT proxy": "پراکسی HTTP CONNECT",
    "Invalid Bridge records": "رکوردهای پل نامعتبر هستند",
    "Correct the invalid records before saving: ": "پیش از ذخیره، رکوردهای نامعتبر را اصلاح کنید: ",
    "Developer Tor is not ready": "Tor توسعه‌دهنده آماده نیست",
    "Start Developer Tor and wait for bootstrap to reach 100% before starting an Onion Service.": "ابتدا Tor توسعه‌دهنده را شروع کنید و پیش از اجرای سرویس Onion، منتظر بمانید تا اتصال به شبکه به ۱۰۰٪ برسد.",
    "This replaces the service's Tor identity. The current .onion address will stop working and cannot be restored. If the service is running, it will be stopped and republished with a short interruption. The local target and private client authorization key will be preserved. Continue?": "با این کار هویت Tor سرویس عوض می‌شود و نشانی فعلی .onion برای همیشه از کار می‌افتد و قابل‌بازیابی نیست. اگر سرویس در حال اجرا باشد، برای مدت کوتاهی متوقف و با هویت تازه منتشر می‌شود. مقصد محلی و کلید خصوصی مجوز دسترسی حفظ می‌شوند. ادامه می‌دهید؟",
    "Export/share a fresh client authorization line.": "یک خط تازهٔ مجوز دسترسی کاربر را صادر یا به اشتراک بگذارید.",
    "The selected Onion Service no longer exists.": "سرویس Onion انتخاب‌شده دیگر وجود ندارد.",
    "Delete Onion Service": "حذف سرویس Onion",
    "Private client authorization key copied. Treat it like a password and share it only with the intended visitor.": "کلید خصوصی مجوز دسترسی کپی شد. مانند گذرواژه از آن محافظت کنید و فقط با بازدیدکنندهٔ موردنظر به اشتراک بگذارید.",
    "The active Developer Tor process is unchanged. Restart Developer Tor to apply the new network settings.": "پردازهٔ فعال Tor توسعه‌دهنده تغییری نکرده است. برای اعمال تنظیمات جدید شبکه، آن را دوباره راه‌اندازی کنید.",
    "Time (UTC)": "زمان (UTC)",
    "First request line / connection": "نخستین خط درخواست / اتصال",
    "Live, service-scoped access and connection history (never the Tor runtime log).": "تاریخچهٔ دسترسی و اتصال‌های همین سرویس (نه گزارش محیط اجرای Tor).",
    "Requests and connection activity for this Onion Service only. The Tor runtime log is available once in the Developer Tor runtime panel.": "این بخش فقط درخواست‌ها و فعالیت اتصال همین سرویس Onion را نشان می‌دهد. گزارش محیط اجرای Tor در بخش محیط اجرای Tor توسعه‌دهنده در دسترس است.",
    "Privacy: visitor IPs, headers, request bodies and query strings are not stored. HTTPS paths stay encrypted; HTTPS entries show connection and traffic details only. For plaintext HTTP, only the first HTTP request line on each TCP connection is detected; later keep-alive requests are not counted individually.": "حریم خصوصی: نشانی IP بازدیدکنندگان، سرآیندها، محتوای درخواست و پارامترهای نشانی ذخیره نمی‌شوند. مسیرهای HTTPS رمزگذاری‌شده باقی می‌مانند و فقط جزئیات اتصال و ترافیک آن‌ها نمایش داده می‌شود. در HTTP بدون رمزگذاری، فقط نخستین خط درخواست هر اتصال TCP شناسایی می‌شود؛ درخواست‌های بعدی در همان اتصال جداگانه شمرده نمی‌شوند.",
    "Version unavailable": "نسخه در دسترس نیست",
    "Settings saved": "تنظیمات ذخیره شد",

    # Remaining form labels and state captions.
    "Edit Onion Service": "ویرایش سرویس Onion",
    "SOCKS5 proxy": "پراکسی SOCKS5",
    "HTTP CONNECT proxy": "پراکسی HTTP CONNECT",
    "Proxy type": "نوع پراکسی",
    "Starting": "در حال شروع",
    "Failed": "ناموفق",
    "Unknown": "نامشخص",
    "No services match the current search or state filter.": "با جست‌وجو یا فیلتر وضعیت فعلی، سرویسی پیدا نشد.",
    "The active Developer Tor process is unchanged. Restart Developer Tor to apply the new network settings.": "پردازهٔ فعال Tor توسعه‌دهنده تغییری نکرده است. برای اعمال تنظیمات جدید شبکه، آن را دوباره راه‌اندازی کنید.",
    "Export/share a fresh client authorization line.": "یک خط تازهٔ مجوز دسترسی کاربر را صادر یا به اشتراک بگذارید.",

    # Remaining Custom Tor and Onion Service feedback.
    "Configure how the primary Tor connection and custom Tor services use system resources.": "نحوهٔ استفادهٔ اتصال اصلی Tor و سرویس‌های Tor سفارشی از منابع سیستم را تنظیم کنید.",
    "Could not restore previous Custom Tor proxy credentials.": "بازیابی اطلاعات ورود پراکسی قبلی برای Tor سفارشی ممکن نشد.",
    "Could not roll back failed Tor profile save.": "بازگرداندن تغییرات پس از ناموفق‌بودن ذخیرهٔ پروفایل Tor ممکن نشد.",
    "Could not restore the previous Tor profile after an edit failure.": "پس از ناموفق‌بودن ویرایش، بازیابی پروفایل قبلی Tor ممکن نشد.",
    "Could not create Onion Service": "ساخت سرویس Onion ممکن نشد",
    "Could not update Onion Service": "اعمال تغییرات روی سرویس Onion ممکن نشد",
    "Profile could not be removed": "حذف پروفایل ممکن نشد",
    "Tor profile could not be saved": "ذخیرهٔ پروفایل Tor ممکن نشد",

    # Common control tooltips and natural wording for direct-connect host rules.
    "Follow the operating system appearance": "پیروی از ظاهر سیستم‌عامل",
    "Always use the light theme": "همیشه از تم روشن استفاده شود",
    "Always use the dark theme": "همیشه از تم تیره استفاده شود",
    "How long a circuit may be reused before Tor considers building another one.": "مدت زمانی که Tor از یک مدار استفاده می‌کند و پس از آن ممکن است مدار تازه‌ای بسازد.",
    "Tor's circuit-building interval; this does not automatically request NEWNYM.": "فاصلهٔ زمانی ساخت مدارهای Tor؛ این گزینه به‌تنهایی فرمان NEWNYM را اجرا نمی‌کند.",
    "No override is sent by default. Select a suggested hostname or enter your own DNS hostname. This adds sni-imitation= to WebTunnel bridge lines in torrc; it does not change the original url= host.": "به‌طور پیش‌فرض مقداری جایگزین ارسال نمی‌شود. یک نام میزبان پیشنهادی انتخاب کنید یا نام دامنهٔ خود را وارد کنید. این مقدار، sni-imitation= را به خط پل WebTunnel در torrc اضافه می‌کند و نام میزبان اصلی url= را تغییر نمی‌دهد.",
    "Adds utls=none to WebTunnel Bridge records. This disables uTLS ClientHello impersonation and uses Go's native TLS fingerprint. It does not change obfs4 or Snowflake bridges.": "گزینهٔ utls=none را به رکوردهای پل WebTunnel اضافه می‌کند. با این کار شبیه‌سازی uTLS ClientHello غیرفعال می‌شود و اثرانگشت TLS خود Go به‌کار می‌رود. پل‌های obfs4 و Snowflake تغییری نمی‌کنند.",
    "Paste one or many bridges. Records can be separated by newlines or spaces; recognized bridge starts are separated automatically.": "یک یا چند پل را وارد یا جای‌گذاری کنید. رکوردها را می‌توان با فاصله یا رفتن به خط بعد از هم جدا کرد؛ شروع رکوردهای شناخته‌شده به‌طور خودکار تشخیص داده می‌شود.",
    "Check bridges independently before connecting and recheck once if real Tor bootstrap times out. A refused connection or permanent hostname-resolution failure is endpoint-specific; timeouts, resets, and EOFs need repeated failed dial attempts. Cleanup requires another bridge to complete bootstrap. Generic SOCKS warnings, DNS-leak notices, missing-hop messages, TLS/SNI errors, and local network failures do not by themselves prove a bridge is dead.": "پیش از اتصال، هر پل را جداگانه بررسی می‌کند و اگر اتصال اولیهٔ واقعی Tor با مهلت زمانی مواجه شود، یک‌بار دیگر آن را می‌آزماید. ردشدن اتصال یا ناموفق‌بودن دائمیِ پیدا کردن نام میزبان، به همان نشانی مربوط است؛ اما وقفه، قطع اتصال و EOF باید چند بار هنگام اتصال تکرار شوند تا خرابی پل تأیید شود. حذف پل فقط زمانی انجام می‌شود که پل دیگری بتواند اتصال اولیه را کامل کند. هشدارهای عمومی SOCKS، پیام‌های نشت DNS، نبودن گام‌های مسیر، خطاهای TLS/SNI یا اختلال شبکهٔ محلی به‌تنهایی نشانهٔ خرابی پل نیستند.",
    "Copy full bridge record": "کپی کامل رکورد پل",
    "Remove this bridge": "حذف این پل",
    "Enabled by default. The listener routes requests through Tor's verified SOCKS gateway; LAN exposure is a separate opt-in.": "به‌طور پیش‌فرض فعال است. این شنونده درخواست‌ها را از درگاه SOCKS تأییدشدهٔ Tor عبور می‌دهد؛ دسترسی از شبکهٔ محلی باید جداگانه فعال شود.",
    "Exposes this unauthenticated HTTP proxy to devices that can reach this computer. Use only on a trusted network and restrict access with your firewall.": "این گزینه پراکسی HTTP بدون احراز هویت را برای دستگاه‌هایی که به این رایانه دسترسی شبکه دارند قابل‌استفاده می‌کند. فقط در شبکهٔ مورداعتماد فعال کنید و دسترسی را با دیوارهٔ آتش محدود نگه دارید.",
    "Checks a real HTTPS request through HTTP CONNECT and Tor; a listening TCP port alone is not considered a pass.": "یک درخواست واقعی HTTPS را از مسیر HTTP CONNECT و Tor آزمایش می‌کند؛ صرفاً بازبودن یک پورت TCP به معنی موفقیت آزمایش نیست.",
    "Main SOCKS is a TorProxy failover gateway; each Tor worker has a separate randomly allocated private SOCKS port. Leave automatic mode selected to reuse the saved gateway port, or pin it manually.": "درگاه SOCKS اصلی، درگاه جایگزین TorProxy است؛ هر پردازهٔ Tor یک پورت SOCKS خصوصی و جداگانه دارد که به‌صورت تصادفی انتخاب می‌شود. برای استفاده از پورت ذخیره‌شدهٔ درگاه اصلی، حالت خودکار را نگه دارید؛ یا پورت دلخواه را دستی ثابت کنید.",
    "Pin the value above as a manual port. When unchecked, TorProxy chooses and remembers an available port.": "پورت بالا را ثابت و دستی تنظیم می‌کند. در صورت غیرفعال‌بودن، TorProxy یک پورت آزاد انتخاب و ذخیره می‌کند.",
    "Remote clients must authenticate with SOCKS5 username/password. Loopback clients retain no-auth access.": "دستگاه‌های راه‌دور باید با نام کاربری و گذرواژهٔ SOCKS5 احراز هویت شوند. اتصال‌های محلی loopback همچنان بدون احراز هویت هستند.",
    "Copy the loopback SOCKS endpoint for this isolated Tor profile.": "کپی نشانی محلی SOCKS برای این پروفایل مستقل Tor.",
    "Stop this service, including cancelling an ongoing startup.": "این سرویس را متوقف می‌کند و در صورت در حال اجرا بودن فرایند شروع، آن را نیز لغو می‌کند.",
    "Immediately terminate the managed Tor process. Use if normal Stop does not complete.": "پردازهٔ Tor تحت مدیریت را فوراً خاتمه می‌دهد. اگر توقف عادی کامل نشد، از این گزینه استفاده کنید.",
    "View this service's live Tor log, including startup output.": "گزارش زندهٔ Tor این سرویس، از جمله خروجی زمان شروع را نمایش می‌دهد.",
    "Bytes received from Onion visitors by the hosted applications.": "حجم داده‌ای که برنامه‌های میزبانی‌شده از بازدیدکنندگان Onion دریافت کرده‌اند.",
    "Bytes sent from the hosted applications back to Onion visitors.": "حجم داده‌ای که برنامه‌های میزبانی‌شده برای بازدیدکنندگان Onion ارسال کرده‌اند.",
    "Detected plaintext HTTP sessions, one first request line per TCP connection.": "نشست‌های HTTP بدون رمزگذاری شناسایی‌شده؛ برای هر اتصال TCP فقط نخستین خط درخواست ثبت می‌شود.",
    "Failed or aborted local relay connections.": "اتصال‌های واسط محلی ناموفق یا نیمه‌کاره.",
    "Copy Onion address": "کپی نشانی Onion",
    "Show Onion address as a QR code": "نمایش نشانی Onion به‌صورت کد QR",
    "Open request and traffic history for this Onion Service": "نمایش تاریخچهٔ درخواست‌ها و ترافیک این سرویس Onion",
    "Rotate the identity. A running service is stopped and republished with a short interruption.": "هویت سرویس را عوض می‌کند. سرویس در حال اجرا برای مدت کوتاهی متوقف و سپس با نشانی تازه منتشر می‌شود.",
    "Starting Tor and waiting for bootstrap to complete.": "Tor را اجرا می‌کند و تا تکمیل اتصال اولیه به شبکه منتظر می‌ماند.",
    "Connect to Tor.": "اتصال به Tor",
    "Tor is connected. Disconnect from Tor.": "Tor متصل است. برای قطع اتصال کلیک کنید.",
    "A TorProxy service is still active. Click to retry disconnecting it.": "یکی از سرویس‌های TorProxy هنوز فعال است. برای تلاش دوباره جهت قطع اتصال کلیک کنید.",
    "Stopping Tor and the local proxy.": "در حال توقف Tor و پراکسی محلی.",
    "Minimize": "کمینه‌کردن",
    "Maximize / restore": "بزرگ‌کردن / بازگرداندن اندازه",
    "Hide TorProxy to the system tray": "فرستادن TorProxy به System Tray",
    "Restore": "بازگرداندن اندازه",
    "Open the live Tor log file": "بازکردن فایل زندهٔ گزارش Tor",
    "Clear the visible event list (does not clear tor.log)": "پاک‌کردن فهرست رویدادهای نمایش‌داده‌شده (فایل tor.log پاک نمی‌شود)",
    "Close event log": "بستن گزارش رویدادها",
    "Primary official source. TorProxy also tries the archive.torproject.org mirror on network failures, without changing the selected network route.": "منبع رسمی اصلی. در صورت بروز مشکل شبکه، TorProxy آینهٔ archive.torproject.org را نیز امتحان می‌کند و مسیر شبکهٔ انتخاب‌شده را تغییر نمی‌دهد.",
    "Primary official Tor Expert Bundle release index. If it cannot be reached, TorProxy tries https://archive.torproject.org/tor-package-archive/torbrowser/ using the same explicitly selected network route.": "فهرست رسمی انتشار بسته‌های Tor Expert. اگر دسترسی به آن ممکن نباشد، TorProxy نشانی https://archive.torproject.org/tor-package-archive/torbrowser/ را با همان مسیر شبکهٔ انتخاب‌شده امتحان می‌کند.",
    "Copy the official Tor release index URL": "کپی نشانی فهرست رسمی انتشار Tor",
    "Alpha prereleases are hidden by default. Enable this only when you intentionally want to test an unreleased Tor channel.": "نسخه‌های آزمایشی آلفا به‌طور پیش‌فرض پنهان هستند. این گزینه را فقط زمانی فعال کنید که عمداً می‌خواهید یک نسخهٔ منتشرنشدهٔ Tor را آزمایش کنید.",
    "Refresh to retrieve official Tor release directories. Stable releases are sorted before alpha prereleases.": "برای دریافت فهرست نسخه‌های رسمی Tor، تازه‌سازی را بزنید. نسخه‌های پایدار پیش از نسخه‌های آزمایشی آلفا نمایش داده می‌شوند.",
    "Import a local Tor Expert Bundle archive. A matching .asc file is used when signature verification is enabled.": "یک فایل بستهٔ Tor Expert را از رایانه وارد می‌کند. اگر بررسی امضا فعال باشد، فایل .asc متناظر نیز استفاده می‌شود.",
    "Only bundles with a valid integrity marker, matching archive digest, compatible executable and safe layout are listed. Trust method is shown per bundle.": "فقط بسته‌هایی نمایش داده می‌شوند که نشانگر صحت معتبر، مقدار هش مطابق با آرشیو، فایل اجرایی سازگار و ساختار امن داشته باشند. روش تأیید اعتبار هر بسته نیز مشخص است.",
    "Open the official GnuPG download page.": "بازکردن صفحهٔ رسمی دریافت GnuPG",
    "Transfer details, speed and estimated time remain available here during an operation.": "هنگام انجام عملیات، جزئیات انتقال، سرعت و زمان تقریبی در این قسمت نمایش داده می‌شوند.",
    "Check GitHub for the latest stable sing-box release.": "بررسی GitHub برای یافتن جدیدترین نسخهٔ پایدار sing-box",
    "Test Tor SOCKS and active TUN traffic without restarting the tunnel or requesting Administrator approval.": "اتصال SOCKS مربوط به Tor و ترافیک فعال TUN را بدون راه‌اندازی دوبارهٔ تونل یا درخواست دسترسی مدیر سیستم آزمایش می‌کند.",
    "Switch between dark and light themes": "تغییر بین تم روشن و تیره",
    "Show this value as a QR code": "نمایش این مقدار به‌صورت کد QR",
    "Open live proxy traffic statistics and charts": "نمایش آمار زنده و نمودارهای ترافیک پراکسی",
    "Tor bootstrap progress": "درصد اتصال اولیهٔ Tor به شبکه",
    "Exit address observed through Tor using the local HTTP proxy.": "نشانی IP خروجی که از طریق Tor و پراکسی HTTP محلی مشاهده شده است.",
    "Request a new Tor circuit identity.": "درخواست هویت جدید برای مدار Tor",
    "Show or hide the live Tor and proxy event log.": "نمایش یا پنهان‌کردن گزارش زندهٔ رویدادهای Tor و پراکسی",
    "Check the public IP observed through the Tor HTTP proxy.": "بررسی نشانی IP عمومی که از طریق پراکسی HTTP مربوط به Tor مشاهده می‌شود.",
    "Connect to Tor and wait for the verified bootstrap to finish before opening a browser.": "ابتدا به Tor متصل شوید و تا تأیید کامل اتصال اولیه به شبکه منتظر بمانید؛ سپس مرورگر را باز کنید.",
    "Copy IP address": "کپی نشانی IP",
    "No physical LAN IPv4 address was detected.": "هیچ نشانی IPv4 فیزیکی برای شبکهٔ محلی پیدا نشد.",
    "Copy port": "کپی پورت",
    "Copy the complete host:port endpoint": "کپی نشانی کامل میزبان و پورت",
    "Enable the local HTTP proxy in Settings → Ports.": "پراکسی HTTP محلی را از مسیر تنظیمات ← پورت‌ها فعال کنید.",
    "Connect to Tor and wait for the verified bootstrap to finish first.": "ابتدا به Tor متصل شوید و تا تأیید کامل اتصال اولیه به شبکه منتظر بمانید.",
    "Open an installed browser through the local TorProxy HTTP proxy.": "اجرای مرورگر نصب‌شده از طریق پراکسی HTTP محلی TorProxy",
    "Local HTTP proxy": "پراکسی HTTP محلی",
    "Refresh installed browsers": "تازه‌سازی فهرست مرورگرهای نصب‌شده",
    "URL to open in the selected browser": "نشانی‌ای که در مرورگر انتخاب‌شده باز می‌شود",
    "Each browser uses a separate TorProxy profile. A normal browser does not provide Tor Browser's anti-fingerprinting protections; some WebRTC media features may also be restricted.": "هر مرورگر از پروفایل جداگانهٔ TorProxy استفاده می‌کند. مرورگرهای معمولی قابلیت‌های ضدردیابی اثرانگشت Tor Browser را ندارند؛ همچنین ممکن است بعضی امکانات رسانه‌ای WebRTC محدود باشند.",
    "Record a new global shortcut (Enter applies, Esc cancels)": "ثبت میانبر سراسری جدید (Enter برای اعمال، Esc برای لغو)",
    "host.com: host and subdomains; =host.com: exact host; *.host.com: subdomains only; *-api.host.com: wildcard within one DNS label.": "host.com: میزبان و زیردامنه‌ها؛ =host.com: فقط همین میزبان؛ *.host.com: فقط زیردامنه‌ها؛ *-api.host.com: الگو در یک بخش از نام دامنه.",
    "Excluded rules connect directly outside Tor. host.com: host and subdomains; =host.com: exact; *.host.com: subdomains only; *-api.host.com: wildcard within one DNS label.": "میزبان‌های این فهرست مستقیماً و خارج از Tor متصل می‌شوند. host.com: میزبان و زیردامنه‌ها؛ =host.com: فقط همین میزبان؛ *.host.com: فقط زیردامنه‌ها؛ *-api.host.com: الگو در یک بخش از نام دامنه.",
    "Close": "بستن",
    "Copy the complete message to the clipboard": "کپی کامل پیام در حافظهٔ موقت",
    "Save this choice. You can turn the exit confirmation back on in Settings.": "این انتخاب را ذخیره می‌کند. می‌توانید تأیید هنگام خروج را دوباره از تنظیمات فعال کنید.",
    "Excluded Hosts": "میزبان‌های با اتصال مستقیم",
    "Exclude Host": "اتصال مستقیم میزبان",
    "Add an exclusion": "افزودن میزبان با اتصال مستقیم",
    "Search excluded hosts…": "جست‌وجوی میزبان‌های با اتصال مستقیم…",
    "No excluded hosts yet. Add a hostname below to create your first rule.": "هنوز میزبانی برای اتصال مستقیم تعریف نشده است. برای افزودن اولین میزبان، نام آن را وارد کنید.",
    "Rules for destinations that should bypass the TorProxy routing policy.": "میزبان‌های این فهرست بدون عبور از Tor مستقیماً متصل می‌شوند.",
    "Direct bypass (outside Tor). Patterns: *.ir, *.x.com, *-api.example.com; =host is exact.": "اتصال مستقیم و خارج از Tor. الگوها: *.ir، *.x.com، *-api.example.com؛ ‎=host فقط همان میزبان را مشخص می‌کند.",
    "Excluded rules connect directly outside Tor.": "میزبان‌های این فهرست مستقیماً و خارج از Tor متصل می‌شوند.",
    "Manage bypass rules": "مدیریت میزبان‌های با اتصال مستقیم",

    # Remaining application and release-list tooltip copy.
    "Installed from the official GitHub release after explicit risk confirmation. The saved asset and archive verification metadata are retained locally.": "این نسخه پس از تأیید آگاهانهٔ خطر، از انتشار رسمی GitHub نصب شده است. فایل دریافت‌شده و اطلاعات بررسی صحت آرشیو به‌صورت محلی نگهداری می‌شوند.",
    "You're all caught up": "فعلاً اعلان تازه‌ای ندارید.",
    "Clear all notifications": "پاک‌کردن همهٔ اعلان‌ها",
    "TorProxy application icon": "نماد برنامهٔ TorProxy",
    "Show this reference page": "نمایش این صفحهٔ راهنما",
    "No physical LAN IPv4 address was detected.": "هیچ نشانی IPv4 فیزیکی برای شبکهٔ محلی پیدا نشد.",
    "Open the Home Event Log when Tor reports a failure.": "هنگام گزارش خطا از سوی Tor، گزارش رویدادهای خانه را باز کنید.",
    "Initializing": "در حال راه‌اندازی",
    "Bootstrapping": "در حال برقراری اتصال اولیه",
    "Stopping": "در حال توقف",
    "Persistent": "ماندگار",
    "Temporary": "موقت",
    "Healthy": "سالم",
    "reachable": "در دسترس",
    "Host Onion Services with an isolated Tor runtime": "میزبانی سرویس‌های Onion در محیط اجرای مستقل Tor",
    "Manage independent Tor services and profiles": "مدیریت سرویس‌ها و پروفایل‌های مستقل Tor",
    "State is derived from TorRunner lifecycle and bootstrap/control-port checks. A running local HTTP proxy alone is not shown as Tor-ready.": "وضعیت بر اساس چرخهٔ اجرای TorRunner و بررسی اتصال اولیه و درگاه کنترل تعیین می‌شود. فعال بودن پراکسی HTTP محلی به‌تنهایی به معنای آماده بودن Tor نیست.",
    "No Tor bundle is configured. Open Bundles or review the notification bell. State is derived from TorRunner lifecycle and bootstrap/control-port checks. A running local HTTP proxy alone is not shown as Tor-ready.": "هنوز بستهٔ Tor انتخاب نشده است. از بخش بسته‌ها یا اعلان‌ها راهنمایی بگیرید. وضعیت بر اساس چرخهٔ اجرای TorRunner و بررسی اتصال اولیه و درگاه کنترل تعیین می‌شود؛ فعال بودن پراکسی HTTP محلی به‌تنهایی به معنای آماده بودن Tor نیست.",
    "Configure how the primary Tor connection and custom Tor services use system resources. Service profiles, listener ports, bridges and start/stop controls are managed on the separate Custom Tor page.": "نحوهٔ استفادهٔ اتصال اصلی Tor و سرویس‌های Tor سفارشی از منابع سیستم را تعیین کنید. مدیریت پروفایل‌ها، پورت‌های شنونده، پل‌ها و کنترل‌های شروع و توقف در صفحهٔ جداگانهٔ Tor سفارشی انجام می‌شود.",
    "ControlPort cookie, log file and listener ports.": "کوکی ControlPort، فایل گزارش و پورت‌های شنونده.",
    "The Tor runtime log is available once in the Developer Tor runtime panel.": "گزارش اجرای Tor فقط در بخش «محیط اجرای Tor» از صفحهٔ Tor توسعه‌دهنده در دسترس است.",
    "HTTPS paths stay encrypted; HTTPS entries show connection and traffic details only. For plaintext HTTP, only the first HTTP request line on each TCP connection is detected; later keep-alive requests are not counted individually.": "مسیرهای HTTPS رمزگذاری‌شده باقی می‌مانند و برای آن‌ها فقط اطلاعات اتصال و حجم ترافیک نمایش داده می‌شود. در HTTP بدون رمزگذاری، فقط نخستین خط درخواست هر اتصال TCP شناسایی می‌شود؛ درخواست‌های بعدی در همان اتصال پایدار جداگانه شمرده نمی‌شوند.",
    "For plaintext HTTP, only the first HTTP request line on each TCP connection is detected; later keep-alive requests are not counted individually.": "در HTTP بدون رمزگذاری، فقط نخستین خط درخواست هر اتصال TCP شناسایی می‌شود؛ درخواست‌های بعدی در همان اتصال پایدار جداگانه شمرده نمی‌شوند.",
    "later keep-alive requests are not counted individually.": "درخواست‌های بعدی در همان اتصال پایدار جداگانه شمرده نمی‌شوند.",
    "Only loopback targets are accepted; start your web server before enabling the service.": "فقط مقصدهای محلی (loopback) پذیرفته می‌شوند؛ پیش از فعال‌کردن سرویس، وب‌سرور را اجرا کنید.",
    "The additional rows are validated before Tor is asked to publish anything.": "ردیف‌های اضافه پیش از درخواست انتشار به Tor اعتبارسنجی می‌شوند.",
    "TorProxy does not sandbox your web application.": "TorProxy برنامهٔ وب شما را در محیط ایزوله اجرا نمی‌کند.",
    "These preferences do not modify Main Tor or Custom Tor settings.": "این گزینه‌ها تنظیمات Tor اصلی یا Tor سفارشی را تغییر نمی‌دهند.",
    "Applies after restarting Developer Tor.": "پس از راه‌اندازی دوبارهٔ Tor توسعه‌دهنده اعمال می‌شود.",
    "The proxy host itself is resolved by the local system.": "سیستم محلی نام میزبان پراکسی را پیدا می‌کند.",
    "Remove blocked host": "حذف میزبان مسدودشده",
    "Remove excluded host": "حذف میزبان از فهرست اتصال مستقیم",
    "Port conflict": "تداخل پورت",
    "Disabled · Tor SOCKS and System Tunnel are unaffected.": "غیرفعال · SOCKS مربوط به Tor و تونل سیستم بدون تغییر به کار خود ادامه می‌دهند.",
    "Enabled · HTTP listener is not running; check the Event Log.": "فعال · شنوندهٔ HTTP اجرا نیست؛ گزارش رویدادها را بررسی کنید.",
    "Enabled · the listener starts automatically when you connect to Tor.": "فعال است؛ با اتصال به Tor، شنونده به‌طور خودکار راه‌اندازی می‌شود.",
    "Starting the local HTTP listener…": "در حال راه‌اندازی شنوندهٔ HTTP محلی…",
    "Stopping the local HTTP listener…": "در حال متوقف‌کردن شنوندهٔ HTTP محلی…",
    "SNI override disabled. Lyrebird will use each WebTunnel bridge's url= hostname.": "جعل SNI غیرفعال شد. Lyrebird از نام میزبان موجود در فیلد url= هر پل WebTunnel استفاده می‌کند.",
    "Go-native TLS mode saved (utls=none). Applies after restarting Main Tor.": "حالت TLS بومی Go ذخیره شد (utls=none). پس از راه‌اندازی دوبارهٔ Tor اصلی اعمال می‌شود.",
    "Go-native TLS compatibility mode disabled. Explicit utls= Bridge options are preserved.": "حالت سازگاری TLS بومی Go غیرفعال شد. گزینه‌های صریح utls= در رکوردهای پل حفظ می‌شوند.",
    "Recovery cancelled; no system-tunnel changes were made.": "بازیابی لغو شد؛ هیچ تغییری در تونل سیستم اعمال نشد.",
    "Remove '{host}' from blocked hosts?": "میزبان «{host}» از فهرست میزبان‌های مسدودشده حذف شود؟",
    "Remove '{host}' from excluded hosts?": "میزبان «{host}» از فهرست میزبان‌های دارای اتصال مستقیم حذف شود؟",
    "Removed {host}. Saved. New SOCKS5 and HTTP proxy connections use it immediately; System Tunnel reloads it on its next start.": "میزبان {host} حذف و تغییرات ذخیره شد. اتصال‌های جدید SOCKS5 و پراکسی HTTP بلافاصله این تغییر را اعمال می‌کنند؛ تونل سیستم آن را در اجرای بعدی بارگذاری می‌کند.",
    "Added {host}. Saved. New SOCKS5 and HTTP proxy connections use it immediately; System Tunnel loads it on its next start.": "میزبان {host} اضافه و تغییرات ذخیره شد. اتصال‌های جدید SOCKS5 و پراکسی HTTP بلافاصله این تغییر را اعمال می‌کنند؛ تونل سیستم آن را در اجرای بعدی بارگذاری می‌کند.",
    "Listener port validation failed.": "اعتبارسنجی پورت شنونده ناموفق بود.",
    "Tor proxy unavailable": "پراکسی Tor در دسترس نیست",
    "Tor is still connecting": "اتصال Tor هنوز برقرار نشده است",
    "Allow direct bootstrap connection?": "اجازهٔ برقراری اتصال اولیه به‌صورت مستقیم داده شود؟",
    "Delete Tor bundle": "حذف بستهٔ Tor",
    "Import without publisher verification?": "واردکردن بسته بدون تأیید هویت ناشر؟",
    "Latest verified stable release: v": "جدیدترین نسخهٔ پایدارِ تأییدشده: v",
    "The selected release is downloaded from the official SagerNet release and checked against a SHA-256 digest pinned in TorProxy. The privileged helper validates the same archive and executable before starting the TUN interface.": "نسخهٔ انتخاب‌شده از انتشار رسمی SagerNet دریافت و با مقدار SHA-256 ثبت‌شده در TorProxy بررسی می‌شود. ابزار دارای دسترسی مدیریتی نیز همان آرشیو و فایل اجرایی را پیش از راه‌اندازی رابط TUN اعتبارسنجی می‌کند.",
    "TCP traffic is explicitly routed through Tor. Client DNS uses local FakeIP mapping, then Tor resolves the original hostname through SOCKS. UDP and unmatched traffic are blocked.": "ترافیک TCP به‌طور مشخص از مسیر Tor عبور می‌کند. درخواست‌های DNS ابتدا با نگاشت FakeIP محلی پاسخ داده می‌شوند و سپس Tor نام میزبان اصلی را از طریق SOCKS پیدا می‌کند. ترافیک UDP و ترافیکی که با این مسیر مطابقت نداشته باشد مسدود می‌شود.",
    "Wait for the background integrity check to finish, then try again.": "صبر کنید بررسی صحت فایل در پس‌زمینه تمام شود و سپس دوباره تلاش کنید.",
    "Connect to Tor and wait for the verified SOCKS and ControlPort state before starting the system tunnel.": "به Tor متصل شوید و پیش از راه‌اندازی تونل سیستم، تأییدشدن وضعیت SOCKS و ControlPort را صبر کنید.",
    "Tunnel is not active": "تونل فعال نیست",
    "Start the system tunnel before testing its traffic.": "پیش از آزمایش ترافیک، تونل سیستم را راه‌اندازی کنید.",
    "Reconnect to Tor before testing tunnel traffic.": "پیش از آزمایش ترافیک تونل، دوباره به Tor متصل شوید.",
    "This window reads the active Tor log file directly. New lines appear automatically; older pages can be loaded without expanding the live buffer indefinitely.": "این پنجره فایل گزارش فعال Tor را مستقیماً می‌خواند. خط‌های تازه به‌طور خودکار نمایش داده می‌شوند و می‌توانید بخش‌های قدیمی‌تر را جداگانه بارگذاری کنید، بدون آنکه حافظهٔ نگهداری گزارش زنده بی‌حد بزرگ شود.",
    "Load older (500)": "بارگذاری ۵۰۰ خط قدیمی‌تر",
    "Jump to latest": "رفتن به آخرین خط",
    "Pause stream": "توقف دریافت زنده",
    "Resume stream": "ادامهٔ دریافت زنده",
    "Visible line limit": "حداکثر خط‌های قابل نمایش",
    "Opening log file…": "در حال بازکردن فایل گزارش…",
    "Opening log file in the background…": "در حال بازکردن فایل گزارش در پس‌زمینه…",
    "Tor log storage": "فضای ذخیره‌سازی گزارش Tor",
    "Set the maximum size of each Tor runtime log in megabytes. Oldest entries are trimmed first. This shared limit applies to Main Tor, every Custom Tor profile, and Developer Tor.": "حداکثر حجم هر فایل گزارش محیط اجرای Tor را برحسب مگابایت تعیین کنید. ابتدا قدیمی‌ترین ورودی‌ها حذف می‌شوند. این محدودیت به‌صورت سراسری برای Tor اصلی، تمام پروفایل‌های Tor سفارشی و Tor توسعه‌دهنده اعمال می‌شود.",
    "Maximum Tor log size": "حداکثر حجم گزارش Tor",
    "The same limit is used by Main Tor, Custom Tor, and Developer Tor.": "همین محدودیت برای Tor اصلی، Tor سفارشی و Tor توسعه‌دهنده استفاده می‌شود.",
    "Applying the Tor log size limit…": "در حال اعمال محدودیت حجم گزارش Tor…",
    "Tor log size limit applied.": "محدودیت حجم گزارش Tor اعمال شد.",
    "Could not apply the Tor log size limit. See the application log.": "اعمال محدودیت حجم گزارش Tor ممکن نشد. گزارش برنامه را بررسی کنید.",
    "Waiting for Tor to create the log file.": "در انتظار ایجاد فایل گزارش توسط Tor…",
    "No older log entries are available.": "گزارش قدیمی‌تری برای نمایش وجود ندارد.",
    "Paused · new file data will be read when streaming resumes.": "دریافت متوقف شده است · پس از ادامه، داده‌های تازهٔ فایل خوانده می‌شوند.",
    "Maximum reached": "به حداکثر تعداد رسیده‌اید",
    "No older lines": "خط قدیمی‌تری وجود ندارد",
    "Streaming": "در حال دریافت زنده",
    "Loaded older entries": "بخش‌های قدیمی‌تر بارگذاری شد",
    "lines visible": "خط قابل نمایش",
    "bytes in file": "بایت در فایل",
    "Could not refresh the upstream release information. Installed and pinned versions remain available.": "تازه‌سازی اطلاعات نسخه‌های منتشرشده ممکن نشد. نسخه‌های نصب‌شده و تأییدشده همچنان در دسترس هستند.",
    "The exact platform archive will be downloaded from the official github.com/SagerNet/sing-box release.": "آرشیو مخصوص همین سیستم‌عامل از صفحهٔ انتشار رسمی github.com/SagerNet/sing-box دریافت می‌شود.",
    "This release has not been independently reviewed or pinned by TorProxy. A GitHub API digest is served by the same release service and is not an independent publisher signature. Installing this version is your choice and risk. Continue?": "این نسخه به‌طور مستقل توسط TorProxy بررسی یا در فهرست نسخه‌های تأییدشده ثبت نشده است. مقدار هش دریافتی از API گیت‌هاب نیز از همان سرویس انتشار می‌آید و امضای مستقلی از ناشر محسوب نمی‌شود. نصب این نسخه با مسئولیت خودتان است. ادامه می‌دهید؟",
    "GitHub did not publish a SHA-256 digest for this asset. TorProxy can verify the HTTPS transfer, safe archive structure and local file hash, but cannot independently authenticate the publisher.": "گیت‌هاب برای این فایل مقدار SHA-256 منتشر نکرده است. TorProxy می‌تواند انتقال HTTPS، ساختار امن آرشیو و هش فایل محلی را بررسی کند، اما نمی‌تواند هویت ناشر را به‌طور مستقل تأیید کند.",
    "GitHub API SHA-256 available": "مقدار SHA-256 از API گیت‌هاب موجود است",
    "HTTPS only · no API digest": "فقط HTTPS · بدون مقدار هش از API",
    "New upstream": "نسخهٔ تازهٔ بالادستی",
    "Latest upstream stable": "جدیدترین نسخهٔ پایدار بالادستی",
    "Tor signing-key retrieval for local bundle verification": "دریافت کلید امضای Tor برای بررسی بستهٔ محلی",
    "Tor bundle download": "دریافت بستهٔ Tor",
    "Stable": "پایدار",
    "OpenPGP verification is enabled. The detached signature must match Tor's pinned signing key; installation stops if the check fails.": "بررسی OpenPGP فعال است. امضای جداگانه باید با کلید امضای ثبت‌شدهٔ Tor مطابقت داشته باشد؛ در صورت ناموفق‌بودن بررسی، نصب متوقف می‌شود.",
    "OpenPGP verification is disabled in Settings. TorProxy will use the official HTTPS host and safe archive checks, but will NOT authenticate the publisher's signature. This is less secure.": "بررسی OpenPGP در تنظیمات غیرفعال است. TorProxy از میزبان رسمی HTTPS و بررسی‌های ایمنی آرشیو استفاده می‌کند، اما امضای ناشر را تأیید نخواهد کرد. این روش امنیت کمتری دارد.",
    "The matching .asc file is missing.": "فایل امضای متناظر با پسوند .asc پیدا نشد.",
    "OpenPGP verification is disabled in Settings.": "بررسی OpenPGP در تنظیمات غیرفعال است.",
    "Working…": "در حال انجام…",
    "Downloading and verifying the selected sing-box release…": "در حال دریافت و بررسی نسخهٔ انتخاب‌شدهٔ sing-box…",
    "Requesting permission and creating the TUN interface…": "در حال درخواست مجوز و ایجاد رابط TUN…",
    "Stopping sing-box and verifying route cleanup…": "در حال متوقف‌کردن sing-box و بررسی پاک‌سازی مسیرهای شبکه…",
    "Testing Tor SOCKS and traffic through the active TUN…": "در حال آزمایش SOCKS مربوط به Tor و ترافیک عبوری از TUN فعال…",
    "Start cancelled · administrator approval was not granted; the tunnel was not started.": "شروع لغو شد · مجوز مدیر سیستم صادر نشد و تونل راه‌اندازی نشد.",
    "Stop cancelled · administrator approval was not granted; the tunnel state was left unchanged.": "توقف لغو شد · مجوز مدیر سیستم صادر نشد و وضعیت تونل تغییری نکرد.",
    "Traffic test cancelled.": "آزمایش ترافیک لغو شد.",
    "Installation cancelled.": "نصب لغو شد.",
    "Tunnel engine not verified": "موتور تونل تأیید نشده است",
    "Tor is not ready": "Tor هنوز آماده نیست",
    "Install newer upstream sing-box release?": "نسخهٔ جدیدتر sing-box از منبع بالادستی نصب شود؟",
    "Could not read the Tor log:": "خواندن گزارش Tor ممکن نبود:",
    "No older lines are available.": "خط قدیمی‌تری برای نمایش وجود ندارد.",
    "SNI must be a DNS hostname, not a URL.": "SNI باید نام میزبان باشد، نه نشانی وب.",
    "SNI must be a hostname only (for example, www.example.com).": "برای SNI فقط نام میزبان وارد کنید؛ مانند www.example.com.",
    "SNI imitation must be a DNS hostname, not an IP address.": "مقدار شبیه‌سازی SNI باید نام میزبان DNS باشد، نه نشانی IP.",
    "SNI hostname contains an invalid internationalized domain name.": "نام میزبان SNI شامل نام دامنهٔ بین‌المللی نامعتبر است.",
    "SNI hostname is too long.": "نام میزبان SNI بیش از حد طولانی است.",
    "SNI must be a valid fully qualified DNS hostname (for example, www.example.com).": "برای SNI یک نام میزبان کامل و معتبر DNS وارد کنید؛ مانند www.example.com.",
    "A bridge must be a single non-empty record.": "هر پل باید در یک رکورد مستقل و غیرخالی نوشته شود.",
    "A bridge must contain an address and port.": "رکورد پل باید نشانی و پورت داشته باشد.",
    "A bridge needs a transport and address:port.": "رکورد پل باید نوع انتقال و نشانی به‌همراه پورت داشته باشد.",
    "This bridge has transport options but no transport label. For WebTunnel, include 'webtunnel' before the address, or provide both url= and ver= so it can be detected.": "این پل گزینه‌های مربوط به نوع انتقال دارد، اما نوع انتقال مشخص نشده است. برای WebTunnel، واژهٔ «webtunnel» را پیش از نشانی بنویسید یا هر دو گزینهٔ url= و ver= را وارد کنید تا نوع آن شناسایی شود.",
    "The bridge contains an invalid IPv6 address.": "نشانی IPv6 این پل معتبر نیست.",
    "Bridge addresses must be IPv4:port or bracketed IPv6:port, optionally preceded by a supported transport.": "نشانی پل باید به‌شکل IPv4:port یا IPv6 داخل کروشه به‌همراه پورت باشد و در صورت نیاز، نوع انتقال پشتیبانی‌شده پیش از آن بیاید.",
    "The bridge contains an invalid IPv4 address.": "نشانی IPv4 این پل معتبر نیست.",
    "Bridge ports must be between 1 and 65535.": "شمارهٔ پورت پل باید بین ۱ تا ۶۵۵۳۵ باشد.",
    "This bridge record contains a second, different address:port after its main endpoint. Keep one complete bridge record per line.": "این رکورد پس از نشانی اصلی، یک نشانی و پورت متفاوت دیگر هم دارد. هر خط باید فقط شامل یک رکورد کامل پل باشد.",
    "The bridge fingerprint must be exactly 40 hexadecimal characters. Copy the complete bridge line; do not use a nickname, partial fingerprint, or hashed fingerprint.": "اثر انگشت پل باید دقیقاً ۴۰ نویسهٔ هگزادسیمال باشد. خط کامل پل را کپی کنید؛ از نام مستعار، اثر انگشت ناقص یا مقدار هش‌شده استفاده نکنید.",
    "Unexpected extra text after the bridge fingerprint. Bridge options must use key=value format.": "پس از اثر انگشت پل، متن اضافه وجود دارد. گزینه‌های پل باید با قالب key=value نوشته شوند.",
    "The fingerprint= bridge option must contain exactly 40 hexadecimal characters.": "مقدار گزینهٔ fingerprint= باید دقیقاً ۴۰ نویسهٔ هگزادسیمال باشد.",
    "The sni-imitation= bridge option cannot be empty.": "مقدار گزینهٔ sni-imitation= نمی‌تواند خالی باشد.",
    "One or more bridge records are invalid.": "یک یا چند رکورد پل معتبر نیستند.",
    "Correct the invalid records before saving:": "پیش از ذخیره، رکوردهای نامعتبر را اصلاح کنید:",
    "Enter a port between 1 and 65535 before marking this listener as Fixed.": "پیش از انتخاب حالت ثابت، پورتی بین ۱ تا ۶۵۵۳۵ وارد کنید.",
    "Invalid listener port": "پورت شنونده معتبر نیست",
    "EVENT LOG": "گزارش رویدادها",
    "Tor log": "گزارش Tor",
    "Open live Tor log file": "بازکردن فایل زندهٔ گزارش Tor",
    "Live Tor and proxy events": "رویدادهای زندهٔ Tor و پراکسی",
    "Events will appear here when TorProxy is active.": "وقتی TorProxy فعال باشد، رویدادها در اینجا نمایش داده می‌شوند.",
    "Minimize window": "کمینه‌کردن پنجره",
    "Maximize or restore window": "بیشینه‌کردن یا بازگرداندن پنجره",
    "Got it": "متوجه شدم",
    "Change global shortcut": "تغییر میانبر سراسری",
    "Enter  Apply     ·     Backspace  Listen again     ·     Esc  Cancel": "Enter  اعمال     ·     Backspace  گوش‌دادن دوباره     ·     Esc  لغو",
    "Global shortcuts need at least one modifier, such as Ctrl, Alt, Shift, or Win.": "میانبر سراسری باید دست‌کم یک کلید کمکی مانند Ctrl، Alt، Shift یا Win داشته باشد.",
    "Waiting for a new combination. Modifier keys alone are not saved.": "در انتظار ترکیب تازه… کلید کمکی به‌تنهایی ذخیره نمی‌شود.",
    "Press Enter or Apply shortcut to save. Use Listen again or Backspace to record another combination.": "برای ذخیره Enter یا «اعمال میانبر» را فشار دهید. برای ثبت ترکیب دیگری، «گوش‌دادن دوباره» یا Backspace را بزنید.",
    "Nothing captured yet. Press a modifier plus a key first.": "هنوز ترکیبی ثبت نشده است. ابتدا یک کلید کمکی را همراه یک کلید دیگر فشار دهید.",
    "That key cannot be represented. Try a letter, number, function key, or navigation key.": "این کلید قابل ثبت نیست. یک حرف، عدد، کلید تابع یا کلید پیمایش را امتحان کنید.",
    "Live preview — release the main key to finish capturing, then press Enter or Apply shortcut.": "پیش‌نمایش زنده — برای پایان ثبت، کلید اصلی را رها کنید و سپس Enter یا «اعمال میانبر» را بزنید.",
    "Add Ctrl, Alt, Shift, or Win to create a valid global shortcut.": "برای ساخت میانبر سراسری معتبر، Ctrl، Alt، Shift یا Win را اضافه کنید.",
    "LISTENING FOR INPUT": "در انتظار دریافت کلید",
    "COMBINATION CAPTURED": "ترکیب ثبت شد",
    "KEYS HELD": "کلیدها نگه داشته شده‌اند",
    "TRY ANOTHER KEY": "کلید دیگری را امتحان کنید",
    "INPUT PREVIEW": "پیش‌نمایش ورودی",
    "COMBINATION HELD": "ترکیب کلید نگه داشته شده است",
    "Add a browser": "افزودن مرورگر",
    "Choose the browser engine used by the executable you are adding.": "موتور مرورگری را انتخاب کنید که فایل اجراییِ در حال افزودن از آن استفاده می‌کند.",
    "Chromium-based": "مبتنی بر Chromium",
    "Firefox-based": "مبتنی بر Firefox",
    "Continue": "ادامه",
    "TOR READY": "Tor آماده است",
    "Loading saved browsers…": "در حال بارگذاری مرورگرهای ذخیره‌شده…",
    "Search browsers…": "جست‌وجوی مرورگرها…",
    "Start page URL": "نشانی صفحهٔ آغازین",
    "Regular browsers do not include Tor Browser's anti-fingerprinting protections.": "مرورگرهای معمولی قابلیت‌های ضدانگشت‌نگاری Tor Browser را ندارند.",
    "Add custom browser": "افزودن مرورگر دلخواه",
    "Chromium browsers": "مرورگرهای مبتنی بر Chromium",
    "Firefox browsers": "مرورگرهای مبتنی بر Firefox",
    "Searching for installed browsers…": "در حال جست‌وجوی مرورگرهای نصب‌شده…",
    "No supported browser was detected. Use “Add custom browser” to select an executable.": "مرورگر پشتیبانی‌شده‌ای پیدا نشد. برای انتخاب فایل اجرایی، از گزینهٔ «افزودن مرورگر دلخواه» استفاده کنید.",
    "Windows application registration": "ثبت برنامه در ویندوز",
    "Windows registered executable": "فایل اجرایی ثبت‌شده در ویندوز",
    "Windows Start Menu browser list": "فهرست مرورگرهای منوی شروع ویندوز",
    "Windows Start Menu shortcut": "میانبر مرورگر در منوی شروع ویندوز",
    "Windows installed application record": "رکورد برنامهٔ نصب‌شده در ویندوز",
    "Standard installation location": "مسیر استاندارد نصب",
    "Linux desktop application entry": "ورودی برنامه در میزکار لینوکس",
    "Detected from PATH": "شناسایی‌شده از PATH",
    "Custom executable": "فایل اجرایی دلخواه",
    "Installed browser": "مرورگر نصب‌شده",
    "Scanning…": "در حال اسکن…",
    "Scan failed · using saved list": "اسکن ناموفق بود · از فهرست ذخیره‌شده استفاده می‌شود",
    "Could not refresh the installed browser list. The last saved list is still available.": "تازه‌سازی فهرست مرورگرهای نصب‌شده ممکن نشد. آخرین فهرست ذخیره‌شده همچنان در دسترس است.",
    "Custom browser saved to this list.": "مرورگر دلخواه به این فهرست اضافه شد.",
    "Select browser executable": "انتخاب فایل اجرایی مرورگر",
    "Applications (*.exe)": "برنامه‌ها (*.exe)",
    "Applications (*)": "برنامه‌ها (*)",
    "The selected executable does not exist.": "فایل اجرایی انتخاب‌شده وجود ندارد.",
    "Tor Browser manages its own Tor process and browser profile. Launch it separately instead of routing it through this generic launcher.": "Tor Browser پردازهٔ Tor و پروفایل مرورگر خودش را مدیریت می‌کند. آن را جداگانه اجرا کنید و از این راه‌انداز عمومی برای عبور ترافیکش استفاده نکنید.",
    "Preparing this section. It will appear here automatically when it is ready.": "این بخش در حال آماده‌سازی است و پس از تکمیل، به‌طور خودکار همین‌جا نمایش داده می‌شود.",
    "No Tor bundle is configured. Open Bundles or review the notification bell.": "هنوز بستهٔ Tor پیکربندی نشده است. از بخش بسته‌ها یا اعلان‌ها راهنمایی بگیرید.",
    "Tor bootstrap failed.": "راه‌اندازی اولیهٔ Tor ناموفق بود.",
    "Bridge mode is off": "حالت استفاده از پل غیرفعال است",
    "Waiting for Tor's verified connection": "در انتظار تأیید اتصال Tor",
    "Tor is ready · this record has no matchable relay identity": "Tor آماده است · هویت رلهٔ این رکورد قابل تطبیق نیست",
    "Configured · not observed in a currently built circuit": "پیکربندی شده · در هیچ‌یک از مدارهای ساخته‌شدهٔ فعلی شناسایی نشده است",
    "Tor is ready · active bridge not yet identified": "Tor آماده است · هنوز پل فعال شناسایی نشده است",
    "Fix the incomplete or unsupported text above before removing saved bridge cards. Your last valid saved list is still preserved.": "پیش از حذف کارت‌های پل ذخیره‌شده، متن ناقص یا پشتیبانی‌نشدهٔ بالا را اصلاح کنید. آخرین فهرست معتبر شما همچنان حفظ شده است.",
    "Address unavailable": "نشانی در دسترس نیست",
    "Saved. The new Main SOCKS access policy will apply on the next connection.": "ذخیره شد. سیاست دسترسی جدید SOCKS اصلی در اتصال بعدی اعمال می‌شود.",
    "WebTunnel TLS preference could not be saved. The previous setting remains active.": "ذخیرهٔ ترجیح TLS مربوط به WebTunnel ممکن نشد. تنظیم قبلی همچنان فعال است.",
    "Detected ": "شناسایی شد ",
    " bridge(s). Standardizing spacing and separating each record…": " پل. فاصله‌گذاری در حال یکسان‌سازی و رکوردها در حال جداسازی هستند…",
    " bridge(s) saved in TorProxy format — one complete record per line.": " پل با قالب TorProxy ذخیره شد — هر خط یک رکورد کامل.",
    "System · Light": "سیستم · روشن",
    "System · Dark": "سیستم · تیره",
    "Primary connection": "اتصال اصلی",
    "starting": "در حال شروع",
    "Started": "شروع شد",
    "Force-stopped": "به‌اجبار متوقف شد",
    "Stopped profile": "پروفایل متوقف شد",
    "Service": "سرویس",
    "tor service workers": "پردازه‌های سرویس Tor",
    "primary tor instances": "نمونه‌های اصلی Tor",
    "bridge probe workers": "پردازه‌های بررسی پل",
    "Could not restore saved Tor profiles": "بازیابی پروفایل‌های ذخیره‌شدهٔ Tor ممکن نشد",
    "Unknown saved Tor service": "سرویس ذخیره‌شدهٔ Tor ناشناخته است",
    "Service is not registered": "سرویس ثبت نشده است",
    "Could not load service activity:": "بارگذاری آمار سرویس ممکن نشد:",
    "version unavailable": "نسخه در دسترس نیست",
    "Http sessions": "نشست‌های HTTP",
    "Checking Tor state…": "در حال بررسی وضعیت Tor…",
    "Enable the local HTTP proxy in Settings → Ports before applying the system proxy.": "پیش از اعمال پراکسی سیستم، پراکسی HTTP محلی را از مسیر تنظیمات ← پورت‌ها فعال کنید.",
    "System proxy unavailable · enable the local HTTP proxy in Settings → Ports.": "پراکسی سیستم در دسترس نیست · پراکسی HTTP محلی را از مسیر تنظیمات ← پورت‌ها فعال کنید.",
    "Could not clear the system proxy; it may still be enabled.": "پاک‌کردن پراکسی سیستم ممکن نشد؛ ممکن است هنوز فعال باشد.",
    "System proxy is cleared; direct mode is active.": "پراکسی سیستم پاک شده و حالت اتصال مستقیم فعال است.",
    "Clear mode selected; system proxy cleanup is pending.": "حالت پاک‌سازی انتخاب شده است؛ پاک‌سازی پراکسی سیستم هنوز انجام نشده.",
    "System proxy is currently set by TorProxy; no automatic changes will be made.": "در حال حاضر TorProxy پراکسی سیستم را تنظیم کرده است؛ تغییر خودکاری انجام نخواهد شد.",
    "System proxy will not be changed by TorProxy.": "TorProxy پراکسی سیستم را تغییر نخواهد داد.",
    "System proxy was not applied because the local HTTP proxy listener is disabled or unavailable.": "پراکسی سیستم اعمال نشد، زیرا شنوندهٔ پراکسی HTTP محلی غیرفعال است یا در دسترس نیست.",
    "Tor disconnected while the system proxy was being applied; restoring prior settings.": "هنگام اعمال پراکسی سیستم، اتصال Tor قطع شد؛ تنظیمات قبلی در حال بازیابی هستند.",
    "System tunnel is not installed · Install it from Updates → Tunnel": "تونل سیستم نصب نشده است · آن را از مسیر نسخه‌ها ← تونل نصب کنید.",
    "System tunnel status is unavailable · Open its manager to inspect it": "وضعیت تونل سیستم در دسترس نیست · برای بررسی، بخش مدیریت آن را باز کنید.",
    "System tunnel is not installed or unavailable · Open Updates → Tunnel": "تونل سیستم نصب نشده یا در دسترس نیست · بخش نسخه‌ها ← تونل را باز کنید.",
    "Open the Tunnel page to inspect the current system state.": "برای بررسی وضعیت فعلی سیستم، صفحهٔ تونل را باز کنید.",
    "Address copied to the clipboard": "نشانی در حافظهٔ موقت کپی شد",
    "Port copied to the clipboard": "پورت در حافظهٔ موقت کپی شد",
    "Endpoint copied to the clipboard": "نشانی اتصال در حافظهٔ موقت کپی شد",
    "Exit-IP check ignored because Tor is not in the verified connected state.": "بررسی IP خروجی انجام نشد، زیرا اتصال Tor هنوز تأیید نشده است.",
    "Unknown exit-IP verification failure.": "خطای نامشخص هنگام تأیید IP خروجی.",
    "Local HTTP proxy port is invalid.": "پورت پراکسی HTTP محلی معتبر نیست.",
    "Proxy traffic": "ترافیک پراکسی",
    "Monthly traffic": "مصرف ماه جاری",
    "System Proxy": "پراکسی سیستم",
    "SCAN TO OPEN": "برای بازکردن اسکن کنید",
    "Copy link": "کپی پیوند",
    "Show QR code": "نمایش کد QR",
    "Scan this code with a compatible QR scanner.": "این کد را با یک QRخوان سازگار اسکن کنید.",
    "Point your camera at a Tor bridge QR code. Keep the code inside the frame until it's recognized.": "دوربین را روبه‌روی کد QR پل Tor بگیرید و کد را تا زمان شناسایی داخل کادر نگه دارید.",
    "CAMERA PREVIEW": "پیش‌نمایش دوربین",
    "CONNECTING": "در حال اتصال",
    "SCANNING": "در حال اسکن",
    "QR FOUND": "کد QR پیدا شد",
    "CAMERA ISSUE": "مشکل دوربین",
    "NOT A BRIDGE": "کد پل نیست",
    "Waiting for camera…": "در انتظار دوربین…",
    "Your QR data is checked locally. TorProxy only imports recognized bridge lines.": "دادهٔ QR در همین دستگاه بررسی می‌شود. TorProxy فقط خط‌های شناسایی‌شدهٔ پل را وارد می‌کند.",
    "Detected bridges": "پل‌های شناسایی‌شده",
    "Recognized bridge lines": "خط‌های پل شناسایی‌شده",
    "Opening camera…": "در حال بازکردن دوربین…",
    "Connecting to your camera…": "در حال اتصال به دوربین…",
    "TorProxy couldn't open a camera. Check camera permissions or connect a webcam, then try again.": "TorProxy نتوانست دوربین را باز کند. مجوز دسترسی به دوربین را بررسی کنید یا وب‌کم را وصل کنید و دوباره تلاش کنید.",
    "Camera unavailable\n\nCheck camera access and try again.": "دوربین در دسترس نیست\n\nدسترسی به دوربین را بررسی کنید و دوباره تلاش کنید.",
    "If another app is using your camera, close it and select Scan again.": "اگر برنامهٔ دیگری از دوربین استفاده می‌کند، آن را ببندید و دوباره «اسکن» را انتخاب کنید.",
    "A QR code was found, but it doesn't contain recognizable Tor bridge lines.": "یک کد QR پیدا شد، اما خط قابل‌شناساییِ پل Tor در آن وجود ندارد.",
    "Only bridge payloads are imported. Nothing has been changed in your settings.": "فقط داده‌های مربوط به پل وارد می‌شوند. هیچ تغییری در تنظیمات شما ایجاد نشده است.",
    "The detected frame is frozen. Open the details below to review the bridge lines before importing.": "تصویر شناسایی‌شده ثابت شده است. پیش از واردکردن پل‌ها، جزئیات زیر را باز کنید و خط‌ها را بررسی کنید.",
    "CONNECTING…": "در حال اتصال…",
    "CONNECT": "اتصال",
    "CONNECTED": "متصل",
    "DISCONNECT": "قطع اتصال",
    "OFF by default. When enabled, TorProxy checks multiple bridges independently before connecting, and may run one fresh check if the real Tor bootstrap times out. Startup can take longer. Only explicit per-bridge dial failures are eligible for removal, and only if at least one other bridge completes Tor bootstrap. Unsupported Lyrebird/TLS options, generic SOCKS errors, DNS-leak warnings, missing relay descriptors, and inconclusive results preserve the list. If every check fails or is uncertain, nothing is deleted and the list remains intact.": "این قابلیت به‌طور پیش‌فرض خاموش است. با فعال‌کردن آن، TorProxy پیش از اتصال هر پل را جداگانه بررسی می‌کند و اگر اتصال اولیهٔ واقعی Tor با پایان مهلت مواجه شود، ممکن است یک بررسی تازهٔ دیگر انجام دهد. در نتیجه، راه‌اندازی می‌تواند بیشتر طول بکشد. فقط خطاهای صریح برقراری اتصال به یک پل، آن هم به شرطی که دست‌کم یک پل دیگر اتصال اولیهٔ Tor را کامل کند، می‌توانند باعث حذف آن پل شوند. گزینه‌های پشتیبانی‌نشدهٔ Lyrebird/TLS، خطاهای عمومی SOCKS، هشدارهای نشت DNS، نبود توصیف‌گر رله و نتیجه‌های نامشخص، دلیلی برای حذف پل نیستند. اگر همهٔ بررسی‌ها ناموفق یا نامشخص باشند، هیچ پلی حذف نمی‌شود و فهرست بدون تغییر باقی می‌ماند.",
    "When enabled, TorProxy starts an HTTP proxy with the primary Tor session. It is loopback-only unless LAN access is explicitly enabled below. HTTPS and raw TCP applications use HTTP CONNECT; the listener is not a direct Internet proxy.": "با فعال‌بودن این گزینه، TorProxy هم‌زمان با نشست اصلی Tor یک پراکسی HTTP راه‌اندازی می‌کند. این پراکسی فقط از طریق نشانی محلی (loopback) در دسترس است، مگر اینکه دسترسی شبکهٔ محلی را جداگانه از گزینهٔ زیر فعال کنید. برنامه‌هایی که از HTTPS یا TCP خام استفاده می‌کنند از روش HTTP CONNECT بهره می‌برند؛ این شنونده پراکسی مستقیم اینترنت نیست.",
    "Allow HTTP proxy connections from the local network (0.0.0.0)": "اجازهٔ اتصال دستگاه‌های شبکهٔ محلی به پراکسی HTTP (0.0.0.0)",
    "Security: this proxy has no username/password authentication. When enabled, any reachable device may send traffic through your Tor connection. Do not expose it to the public Internet.": "نکتهٔ امنیتی: این پراکسی با نام کاربری و گذرواژه احراز هویت نمی‌شود. با فعال‌کردن دسترسی شبکهٔ محلی، هر دستگاهی که بتواند به این رایانه دسترسی داشته باشد ممکن است ترافیک خود را از اتصال Tor شما عبور دهد. آن را در معرض اینترنت عمومی قرار ندهید.",
    "TorProxy automatically selects and remembers distinct loopback ports. The displayed values are reused on later launches. Use Fixed only when you want to pin a listener to a manual port; a busy fixed port is reported instead of silently changed. Port changes are applied on the next connection.": "TorProxy پورت‌های محلیِ متمایز را به‌طور خودکار انتخاب و ذخیره می‌کند و در اجراهای بعدی دوباره از همان مقدارهای نمایش‌داده‌شده استفاده می‌کند. فقط زمانی حالت ثابت (Fixed) را انتخاب کنید که می‌خواهید پورت شنونده را دستی مشخص کنید. اگر پورت ثابت اشغال باشد، خطا گزارش می‌شود و برنامه بی‌صدا آن را تغییر نمی‌دهد. تغییر پورت از اتصال بعدی اعمال خواهد شد.",
    "This stable port belongs to TorProxy's failover gateway, not to a Tor process. Each Main Tor worker has its own randomly allocated private SOCKS port. LAN mode binds the gateway to 0.0.0.0 and requires SOCKS5 username/password authentication for non-local clients.": "این پورت ثابت متعلق به درگاه جایگزین TorProxy است، نه یک پردازهٔ Tor. هر پردازهٔ Tor اصلی پورت SOCKS خصوصی و تصادفیِ جداگانه‌ای دارد. در حالت دسترسی شبکهٔ محلی، درگاه روی 0.0.0.0 گوش می‌دهد و اتصال‌های غیرمحلی باید با نام کاربری و گذرواژهٔ SOCKS5 احراز هویت شوند.",
    "Allow Main SOCKS connections from the local network (0.0.0.0)": "اجازهٔ اتصال دستگاه‌های شبکهٔ محلی به درگاه SOCKS اصلی (0.0.0.0)",
    "Verify Tor bundle signatures with OpenPGP (GnuPG)": "بررسی امضای بسته‌های Tor با OpenPGP (GnuPG)",
    "OFF (default): TorProxy downloads from the official HTTPS host and safely extracts the archive, but does not authenticate the publisher's cryptographic signature.\n\nON: TorProxy requires the matching detached .asc signature and checks it against Tor's pinned signing key. A working GnuPG installation is required; missing or invalid signatures stop installation.\n\nThe same preference applies to manually imported bundles when a matching .asc file is available.": "خاموش (پیش‌فرض): TorProxy بسته را از میزبان رسمی HTTPS دریافت و با رعایت نکات ایمنی استخراج می‌کند، اما امضای رمزنگاری‌شدهٔ ناشر را اعتبارسنجی نمی‌کند.\n\nروشن: TorProxy به فایل امضای جداگانهٔ متناظر با پسوند .asc نیاز دارد و آن را با کلید امضای معتبر و از پیش ثبت‌شدهٔ Tor بررسی می‌کند. نصب GnuPG و در دسترس بودن آن الزامی است؛ در صورت نبودن امضا یا نامعتبر بودن آن، نصب متوقف می‌شود.\n\nاین تنظیم برای بسته‌هایی که به‌صورت دستی وارد می‌کنید نیز اعمال می‌شود، به شرط آنکه فایل .asc متناظر موجود باشد.",
    "Check for a sing-box process or TUN session left behind by an interrupted TorProxy run. Cleanup is limited to a process whose saved PID, executable, start time and config identity match. An untracked adapter or unknown process is never terminated or removed automatically.": "وجود پردازهٔ sing-box یا نشست TUN باقی‌مانده از اجرای ناتمام TorProxy را بررسی می‌کند. پاک‌سازی فقط زمانی انجام می‌شود که PID ذخیره‌شده، فایل اجرایی، زمان شروع و شناسهٔ پیکربندی پردازه با اطلاعات ثبت‌شده مطابقت داشته باشند. آداپتور ثبت‌نشده یا پردازهٔ ناشناس هرگز به‌صورت خودکار متوقف یا حذف نمی‌شود.",
    "No cleanup has been requested.": "هنوز درخواستی برای پاک‌سازی ثبت نشده است.",
    "Check / clean up sing-box": "بررسی و پاک‌سازی sing-box",
    "System tunnel manager is unavailable.": "مدیر تونل سیستم در دسترس نیست.",
    "Wait for the current Tor or system tunnel operation to finish before starting emergency cleanup.": "پیش از شروع پاک‌سازی اضطراری، صبر کنید عملیات جاری Tor یا تونل سیستم تمام شود.",
    "Emergency sing-box recovery:": "بازیابی اضطراری sing-box:",
    "DNS listener": "شنوندهٔ DNS",
    "Control interface": "درگاه کنترل",
    "Security: SOCKS5 username/password authentication is not encrypted. Use only on a trusted private network, restrict source devices with the operating-system firewall, and never forward this port from your router to the public Internet.": "نکتهٔ امنیتی: احراز هویت SOCKS5 با نام کاربری و گذرواژه رمزگذاری نشده است. از این قابلیت فقط در شبکهٔ خصوصی و مورداعتماد استفاده کنید، دسترسی دستگاه‌های مبدأ را با دیوارهٔ آتش سیستم‌عامل محدود کنید و این پورت را از روتر به اینترنت عمومی هدایت نکنید.",
    "SOCKS credentials saved securely. Enable LAN access to apply them.": "اطلاعات ورود SOCKS به‌صورت امن ذخیره شد. برای اعمال آن‌ها، دسترسی شبکهٔ محلی را فعال کنید.",
}

# Uppercase button/status captions reuse the same Persian entries as title-case labels.
_FA_CASEFOLD: dict[str, str] = {}
for _source_text, _translated_text in _FA.items():
    _FA_CASEFOLD.setdefault(_source_text.casefold(), _translated_text)


def _translate_dynamic(text: str, language: str) -> str:
    if language != "fa":
        return text

    # Handle compound live status text before any generic separator splitting.
    primary_header, primary_separator, primary_detail = text.partition("\n")
    if not primary_separator and "\\n" in text:
        primary_header, primary_detail = text.split("\\n", 1)
        primary_separator = "\\n"
    primary_match = re.fullmatch(
        r"Primary connection · (\d+)/(\d+) usable instances", primary_header
    )
    if primary_match and primary_separator:
        ready, total = primary_match.groups()
        translated_lines = []
        for detail_line in primary_detail.splitlines():
            instance_line = re.fullmatch(r"Instance (\d+): (.+)", detail_line, re.DOTALL)
            if instance_line:
                index, instance_detail_text = instance_line.groups()
                translated_lines.append(
                    f"نمونهٔ {index}: {translate_text(instance_detail_text, language)}"
                )
            else:
                translated_lines.append(translate_text(detail_line, language))
        return (
            f"اتصال اصلی · {ready}/{total} نمونهٔ قابل استفاده\n"
            + "\n".join(translated_lines)
        )

    bridge_prefix = "One or more bridge records are invalid. "
    if text.startswith(bridge_prefix):
        details = text[len(bridge_prefix):]
        item_match = re.fullmatch(r"Item (\d+): (.+)", details, re.DOTALL)
        if item_match:
            index, detail = item_match.groups()
            return (
                "یک یا چند رکورد پل معتبر نیستند. "
                f"رکورد {index}: {translate_text(detail, language)}"
            )

    # Navigation buttons append a keyboard shortcut to the tooltip label.
    # Translate the label independently so the shortcut remains unchanged.
    shortcut_match = re.fullmatch(
        r"(.+?) \(((?:Ctrl|Alt|Shift)(?:\+[A-Za-z0-9]+)+|F\d+)\)", text
    )
    if shortcut_match:
        label, shortcut = shortcut_match.groups()
        translated_label = translate_text(label, language)
        if translated_label != label:
            return f"{translated_label} ({shortcut})"

    # The global Tor status chip prefixes the changing status with a visual dot.
    if text.startswith("●"):
        marker = "●  " if text.startswith("●  ") else "● "
        status = text[len(marker):] if text.startswith(marker) else ""
        if status:
            translated_status = translate_text(status, language)
            if translated_status != status:
                return marker + translated_status

    # Confirmation prompts are formatted with a runtime host name before display.
    host_prompt = re.fullmatch(r"Remove '(.+)' from (blocked|excluded) hosts\?", text)
    if host_prompt:
        host, rule_type = host_prompt.groups()
        destination = "فهرست میزبان‌های مسدودشده" if rule_type == "blocked" else "فهرست میزبان‌های دارای اتصال مستقیم"
        return f"میزبان «{host}» از {destination} حذف شود؟"

    # Host-rule updates include the actual hostname and a distinct next-start note.
    host_update = re.fullmatch(
        r"(Added|Removed) (.+?)\. Saved\. New SOCKS5 and HTTP proxy connections use it immediately; System Tunnel (loads|reloads) it on its next start\.",
        text,
    )
    if host_update:
        action, host, _ = host_update.groups()
        verb = "اضافه" if action == "Added" else "حذف"
        return (
            f"میزبان {host} {verb} و تغییرات ذخیره شد. اتصال‌های جدید SOCKS5 و پراکسی HTTP "
            "بلافاصله این تغییر را اعمال می‌کنند؛ تونل سیستم آن را در اجرای بعدی بارگذاری می‌کند."
        )

    port_conflict = re.fullmatch(
        r"Port (\d+) is already assigned to enabled setting '(.+)'\.", text
    )
    if port_conflict:
        port, setting = port_conflict.groups()
        setting_labels = {
            "tor_port": "پورت SOCKS مربوط به Tor",
            "proxy_port": "پورت پراکسی HTTP",
            "dns_port": "پورت DNS",
            "control_port": "پورت ControlPort",
        }
        setting_label = setting_labels.get(
            setting, translate_text(setting.replace("_", " "), language)
        )
        return f"پورت {port} از قبل به تنظیم فعال «{setting_label}» اختصاص یافته است."

    removed_bridge = re.fullmatch(r"Removed one bridge\. (\d+) bridges? remain\.", text)
    if removed_bridge:
        count = removed_bridge.group(1)
        return f"یک پل حذف شد؛ {count} پل باقی مانده است."

    sni_saved = re.fullmatch(
        r"Saved SNI override: (.+)\. Applies to WebTunnel bridges on the next Tor start\.", text
    )
    if sni_saved:
        hostname = sni_saved.group(1)
        return f"تنظیم SNI سفارشی برای «{hostname}» ذخیره شد و با اجرای بعدی Tor روی پل‌های WebTunnel اعمال می‌شود."

    if text.startswith("Default: no SNI override;"):
        return "پیش‌فرض: بدون SNI سفارشی؛ Lyrebird نام میزبان را از فیلد url= هر پل WebTunnel می‌خواند."

    # The Custom Tor health dashboard includes several runtime measurements.
    primary_count = re.fullmatch(r"(\d+)/(\d+) usable primary Tor instance\(s\)", text)
    if primary_count:
        ready, total = primary_count.groups()
        return f"{ready} از {total} نمونهٔ Tor اصلی قابل استفاده است"
    instance_detail = re.fullmatch(r"Instance (\d+): (.+)", text, re.DOTALL)
    if instance_detail:
        index, detail = instance_detail.groups()
        return f"نمونهٔ {index}: {translate_text(detail, language)}"
    median = re.fullmatch(r"median (\d+(?:\.\d+)?) ms", text)
    if median:
        return f"میانهٔ تأخیر {median.group(1)} میلی‌ثانیه"
    metric = re.fullmatch(r"(P95|jitter) (\d+(?:\.\d+)?) ms", text)
    if metric:
        name, value = metric.groups()
        return f"{'P95' if name == 'P95' else 'نوسان تأخیر'} {value} میلی‌ثانیه"
    ratio = re.fullmatch(r"(probe failures|recent circuit failures|recent OR connection failures) (\d+(?:\.\d+)?)%", text)
    if ratio:
        kind, value = ratio.groups()
        labels = {
            "probe failures": "شکست بررسی‌ها",
            "recent circuit failures": "خطاهای اخیر ساخت مدار",
            "recent OR connection failures": "خطاهای اخیر اتصال OR",
        }
        return f"{labels[kind]} {value}٪"
    circuits = re.fullmatch(
        r"circuits built (\d+) / failed (\d+) · streams failed (\d+)", text
    )
    if circuits:
        built, failed, streams = circuits.groups()
        return f"مدارهای ساخته‌شده {built} / ناموفق {failed} · جریان‌های ناموفق {streams}"

    if text.startswith("Listening · ") and text.endswith(" · waiting for a verified Tor network connection."):
        endpoint = text[len("Listening · "):-len(" · waiting for a verified Tor network connection.")]
        return f"در حال گوش‌دادن روی {endpoint} · تا تأیید اتصال Tor به شبکه منتظر بمانید."

    # Profile operations have runtime profile IDs but stable Persian action words.
    profile_action = re.fullmatch(r"(Force-stopping|Stopping) '(.+)'…", text)
    if profile_action:
        action, profile_id = profile_action.groups()
        verb = "در حال توقف اجباری" if action == "Force-stopping" else "در حال توقف"
        return f"{verb} پروفایل «{profile_id}»…"
    profile_finished = re.fullmatch(r"(Force-stopped|Stopped) '(.+)'\.", text)
    if profile_finished:
        action, profile_id = profile_finished.groups()
        verb = "به‌اجبار متوقف شد" if action == "Force-stopped" else "متوقف شد"
        return f"پروفایل «{profile_id}» {verb}."
    started_services = re.fullmatch(r"Started (\d+) isolated Tor service\(s\)\.", text)
    if started_services:
        count = started_services.group(1)
        return f"{count} سرویس مستقل Tor شروع به کار کرد."

    # Downloader and system-tunnel dialogs include runtime purpose, version,
    # archive name and error details. Translate the explanation, not these values.
    if text.startswith("Tor reports READY, but its SOCKS endpoint could not be validated: "):
        detail = text.split(": ", 1)[1]
        return "Tor وضعیت READY را گزارش می‌کند، اما اعتبار نشانی SOCKS تأیید نشد: " + detail

    wait_match = re.fullmatch(
        r"(.+?) was not started\. Wait until Tor reaches READY(?:; TorProxy will not bypass a connecting Tor instance)?\.",
        text,
    )
    if wait_match:
        purpose = translate_text(wait_match.group(1), language)
        return f"{purpose} شروع نشد. تا آماده‌شدن Tor منتظر بمانید؛ TorProxy هنگام اتصال Tor از مسیر جایگزین استفاده نمی‌کند."

    direct_prefix = "Tor is not connected. "
    if text.startswith(direct_prefix) and " needs to contact " in text and " Allow " in text:
        purpose, remainder = text[len(direct_prefix):].split(" needs to contact ", 1)
        purpose_fa = translate_text(purpose, language)
        if "Tor distribution service. Allow this operation to connect directly, outside Tor?" in remainder:
            return (
                f"Tor متصل نیست. برای {purpose_fa} باید به سرویس رسمی توزیع Tor متصل شوید. "
                "اجازه می‌دهید این عملیات خارج از مسیر Tor و به‌صورت مستقیم انجام شود؟ "
                "ارائه‌دهندهٔ اینترنت شما ممکن است مقصد و فرادادهٔ ترافیک را ببیند. "
                "اگر اتصال Tor ناموفق شود، مسیر مستقیم به‌طور خودکار جایگزین نخواهد شد."
            )
        if "official SagerNet release service. Allow this download to connect directly, outside Tor?" in remainder:
            return (
                f"Tor متصل نیست. برای {purpose_fa} باید به سرویس رسمی انتشار SagerNet متصل شوید. "
                "اجازه می‌دهید این دریافت خارج از مسیر Tor و به‌صورت مستقیم انجام شود؟ "
                "ارائه‌دهندهٔ اینترنت شما ممکن است مقصد و فرادادهٔ ترافیک را ببیند. "
                "اگر دریافت از مسیر Tor شکست بخورد، TorProxy به‌طور خودکار از مسیر مستقیم استفاده نمی‌کند."
            )

    delete_bundle = re.fullmatch(
        r"Delete this verified local bundle and its downloaded archive\?\n\n(.+)",
        text,
        re.DOTALL,
    )
    if delete_bundle:
        return f"بستهٔ محلی تأییدشده و آرشیو دریافت‌شدهٔ آن حذف شوند؟\n\n{delete_bundle.group(1)}"

    unsigned_import = re.fullmatch(
        r"(.+?) The archive will be marked LOCAL · UNSIGNED\. Its publisher identity will not be authenticated\. Only continue if you trust the source of this file\.\n\n(.+)",
        text,
        re.DOTALL,
    )
    if unsigned_import:
        reason, filename = unsigned_import.groups()
        reason_fa = translate_text(reason, language)
        return (
            f"{reason_fa} این آرشیو با برچسب LOCAL · UNSIGNED ثبت می‌شود و هویت ناشر آن تأیید نخواهد شد. "
            f"فقط زمانی ادامه دهید که به منبع این فایل اعتماد دارید.\n\n{filename}"
        )

    download_bundle = re.fullmatch(
        r"Download the (.+) release for this device\?\n\n(.+)\n\n(.+)",
        text,
        re.DOTALL,
    )
    if download_bundle:
        channel, archive, trust_note = download_bundle.groups()
        channel_fa = translate_text(channel, language)
        trust_fa = translate_text(trust_note, language)
        return (
            f"نسخهٔ {channel_fa} برای این دستگاه دریافت شود؟\n\n{archive}\n\n{trust_fa}"
        )

    latest_verified = re.fullmatch(r"Latest verified stable release: v(.+)", text)
    if latest_verified:
        return f"جدیدترین نسخهٔ پایدارِ تأییدشده: v{latest_verified.group(1)}"

    upstream_supported = re.fullmatch(
        r"Latest upstream stable: v(.+) · TorProxy-pinned and selectable", text
    )
    if upstream_supported:
        return f"جدیدترین نسخهٔ پایدار بالادستی: v{upstream_supported.group(1)} · در TorProxy تأیید و قابل انتخاب است"

    upstream_unpinned = re.fullmatch(
        r"New upstream stable v(.+) found \((.+)\)\. It can be installed after you review the warning and explicitly accept the risk\. No TorProxy update is required\.",
        text,
    )
    if upstream_unpinned:
        version, date = upstream_unpinned.groups()
        return (
            f"نسخهٔ پایدار جدید v{version} در تاریخ {date} منتشر شده است. پس از خواندن هشدار و پذیرش آگاهانهٔ خطر "
            "می‌توانید آن را نصب کنید. برای نصب این نسخه نیازی به به‌روزرسانی TorProxy نیست."
        )
    upstream_missing_asset = re.fullmatch(
        r"New upstream stable v(.+) found \((.+)\), but GitHub does not publish a matching Windows/Linux x64 asset for this device\.",
        text,
    )
    if upstream_missing_asset:
        version, date = upstream_missing_asset.groups()
        return f"نسخهٔ پایدار جدید v{version} در تاریخ {date} منتشر شده، اما گیت‌هاب فایل سازگار Windows/Linux x64 برای این دستگاه ارائه نکرده است."

    # The live Tor log viewer keeps file offsets and line counts as technical data.
    log_status = re.fullmatch(
        r"(Streaming|paused|Loaded older entries · streaming) · ([\d,]+)/([\d,]+) lines visible · ([\d,]+) bytes in file",
        text,
    )
    if log_status:
        state, visible, limit, size = log_status.groups()
        state_fa = {
            "Streaming": "دریافت زنده",
            "paused": "متوقف‌شده",
            "Loaded older entries · streaming": "بخش‌های قدیمی‌تر بارگذاری شد · دریافت زنده",
        }[state]
        return f"{state_fa} · {visible} از {limit} خط قابل نمایش · {size} بایت در فایل"
    cannot_read_log = re.fullmatch(r"Cannot read the Tor log: (.+)", text, re.DOTALL)
    if cannot_read_log:
        return "خواندن گزارش Tor ممکن نبود: " + cannot_read_log.group(1)

    # Live dashboard explanations contain measurements and changing IDs.
    if text.startswith("Could not save "):
        return "ذخیرهٔ تنظیمات ممکن نبود: " + text[len("Could not save "):]

    proxy_endpoint = re.fullmatch(r"System proxy (?:is )?(?:active )?at 127\.0\.0\.1:(\d+)\.?", text)
    if proxy_endpoint:
        return f"پراکسی سیستم روی 127.0.0.1:{proxy_endpoint.group(1)} فعال است."
    proxy_enabled = re.fullmatch(r"System proxy enabled at 127\.0\.0\.1:(\d+)", text)
    if proxy_enabled:
        return f"پراکسی سیستم روی 127.0.0.1:{proxy_enabled.group(1)} فعال شد."
    if text.startswith("System proxy setting"):
        return "تنظیم پراکسی سیستم: " + text.split(":", 1)[-1].strip()
    if text.startswith("System proxy: "):
        return "پراکسی سیستم: " + translate_text(text[len("System proxy: "):], language)
    if text.startswith("System proxy is set by TorProxy"):
        return "پراکسی سیستم توسط TorProxy تنظیم شده است؛ تغییر خودکاری انجام نخواهد شد."
    if text.startswith("Could not clear system proxy: "):
        return "پاک‌کردن پراکسی سیستم ممکن نشد: " + text[len("Could not clear system proxy: "):]
    if text.startswith("Could not set system proxy: "):
        return "تنظیم پراکسی سیستم ممکن نشد: " + text[len("Could not set system proxy: "):]
    notification_count = re.fullmatch(r"(\d+) stored notifications?", text)
    if notification_count:
        count = notification_count.group(1)
        return f"{count} اعلان ذخیره‌شده"
    if ": " in text:
        title, message = text.split(": ", 1)
        translated_title = translate_text(title, language)
        translated_message = translate_text(message, language)
        if translated_title != title or translated_message != message:
            return f"{translated_title}: {translated_message}"

    qr_camera_backend = re.fullmatch(r"(.+?) · Live preview\. Center the QR code in the frame\.", text)
    if qr_camera_backend:
        return f"{qr_camera_backend.group(1)} · پیش‌نمایش زنده. کد QR را در مرکز کادر قرار دهید."
    qr_camera_error = re.fullmatch(r"Camera error: (.+)", text, re.DOTALL)
    if qr_camera_error:
        return "خطای دوربین: " + qr_camera_error.group(1)
    qr_found = re.fullmatch(
        r"Found (\d+) Tor bridge lines?\. Review the result below\.", text
    )
    if qr_found:
        return f"{qr_found.group(1)} خط پل Tor پیدا شد. نتیجه را در بخش زیر بررسی کنید."
    qr_verified_lines = re.fullmatch(r"(\d+) verified bridge line\(s\)", text)
    if qr_verified_lines:
        return f"{qr_verified_lines.group(1)} خط پل تأییدشده"
    qr_detected_count = re.fullmatch(r"Detected bridges · (\d+)", text)
    if qr_detected_count:
        return f"پل‌های شناسایی‌شده · {qr_detected_count.group(1)}"

    p50_latency = re.fullmatch(r"P50 (\d+(?:\.\d+)?) ms", text)
    if p50_latency:
        return f"میانهٔ تأخیر (P50) {p50_latency.group(1)} میلی‌ثانیه"
    pid_identity = re.fullmatch(r"PID (\d+) \((verified|unverified)\)", text)
    if pid_identity:
        pid, identity = pid_identity.groups()
        state_fa = "تأییدشده" if identity == "verified" else "تأییدنشده"
        return f"PID {pid} · هویت {state_fa}"
    if text == "PID unavailable":
        return "PID در دسترس نیست"
    monthly_traffic = re.fullmatch(r"Monthly traffic\s+·\s+([\d.]+)\s+MiB", text)
    if monthly_traffic:
        return f"مصرف ماه جاری  ·  {monthly_traffic.group(1)} مگابایت"
    proxy_traffic = re.fullmatch(r"Proxy traffic\s+·\s+([\d.]+)\s+MiB", text)
    if proxy_traffic:
        return f"ترافیک پراکسی  ·  {proxy_traffic.group(1)} مگابایت"
    service_count = re.fullmatch(r"(\d+) services?", text)
    if service_count:
        return f"{service_count.group(1)} سرویس"
    if text.startswith("Could not load service activity: "):
        return "بارگذاری آمار سرویس ممکن نشد: " + text[len("Could not load service activity: "):]
    if text.startswith("Dashboard refresh failed: "):
        return "به‌روزرسانی داشبورد ناموفق بود: " + text[len("Dashboard refresh failed: "):]
    if text.startswith("Invalid dashboard snapshot: "):
        return "ساختار دادهٔ دریافتی داشبورد معتبر نیست: " + text[len("Invalid dashboard snapshot: "):]
    activity_summary = re.fullmatch(
        r"IN\s+(.+?)\s+OUT\s+(.+?)\s+HTTP sessions\s+([\d,]+)\s+Connections\s+([\d,]+)\s+Errors\s+([\d,]+)\s+Active\s+([\d,]+)",
        text,
    )
    if activity_summary:
        incoming, outgoing, requests, connections, errors, active = activity_summary.groups()
        return (
            f"دریافتی  {incoming}     ارسالی  {outgoing}     "
            f"نشست‌های HTTP  {requests}     اتصال‌ها  {connections}     "
            f"خطاها  {errors}     فعال  {active}"
        )
    runtime_metrics = re.fullmatch(
        r"(.+?)  ·  (.+?)  ·  (\d{2}:\d{2}:\d{2})  ·  PID (\d+)(?: · (verified|unverified))?",
        text,
    )
    if runtime_metrics:
        version, memory, uptime, pid, identity = runtime_metrics.groups()
        identity_fa = " · هویت تأییدشده" if identity == "verified" else " · هویت تأییدنشده" if identity == "unverified" else ""
        return f"{version}  ·  حافظه {memory}  ·  زمان فعالیت {uptime}  ·  PID {pid}{identity_fa}"
    if text.startswith("Could not read "):
        return "خواندن اطلاعات ممکن نشد: " + text[len("Could not read "):]
    # The global Tor status tooltip is composed from a changing error followed
    # by a stable lifecycle explanation. Translate that stable suffix every time.
    global_status_suffix = (
        "State is derived from TorRunner lifecycle and bootstrap/control-port checks. "
        "A running local HTTP proxy alone is not shown as Tor-ready."
    )
    if text.endswith(global_status_suffix):
        error_prefix = text[:-len(global_status_suffix)].rstrip()
        status_explanation = (
            "وضعیت بر اساس چرخهٔ اجرای TorRunner و بررسی اتصال اولیه و درگاه کنترل تعیین می‌شود؛ "
            "فعال بودن پراکسی HTTP محلی به‌تنهایی به معنای آماده بودن Tor نیست."
        )
        if error_prefix:
            return translate_text(error_prefix, language) + " " + status_explanation
        return status_explanation

    if text.endswith(" could not be loaded"):
        page = text[:-len(" could not be loaded")]
        return f"بارگذاری {translate_text(page, language)} ممکن نشد"
    if text.endswith("\nYou can retry without restarting TorProxy."):
        detail = text[:-len("\nYou can retry without restarting TorProxy.")]
        return translate_text(detail, language) + "\nبرای تلاش دوباره نیازی به راه‌اندازی مجدد TorProxy نیست."

    # Shortcut capture labels retain the actual key names while translating
    # their changing status and explanatory text.
    current_shortcut = re.fullmatch(r"CURRENT\s+·\s+(.+)", text)
    if current_shortcut:
        return f"میانبر فعلی · {current_shortcut.group(1)}"
    browser_count = re.fullmatch(r"(\d+) browsers? found", text)
    if browser_count:
        return f"{browser_count.group(1)} مرورگر پیدا شد"
    browser_inventory_count = re.fullmatch(r"(\d+) of (\d+)( cached| installed)", text)
    if browser_inventory_count:
        visible, total, state = browser_inventory_count.groups()
        state_fa = "ذخیره‌شده" if state.strip() == "cached" else "نصب‌شده"
        return f"{visible} از {total} مرورگر {state_fa}"
    if text.endswith(" is no longer installed or its executable was moved. The saved entry has been removed; the background scan will refresh the list."):
        browser_name = text[:-len(" is no longer installed or its executable was moved. The saved entry has been removed; the background scan will refresh the list.")]
        return f"{browser_name} دیگر نصب نیست یا فایل اجرایی آن جابه‌جا شده است. ورودی ذخیره‌شده حذف شد و اسکن پس‌زمینه فهرست را تازه می‌کند."
    if text.endswith(" was removed before it could be started. Its saved entry has been removed from the list."):
        browser_name = text[:-len(" was removed before it could be started. Its saved entry has been removed from the list.")]
        return f"{browser_name} پیش از اجرا حذف شده است. ورودی ذخیره‌شدهٔ آن نیز از فهرست حذف شد."
    if text.startswith("Could not open ") and ": " in text:
        browser_name, detail = text[len("Could not open "):].split(": ", 1)
        return f"بازکردن {browser_name} ممکن نشد: {detail}"
    if text.startswith("Could not save this browser: "):
        return "ذخیرهٔ مرورگر دلخواه ممکن نشد: " + text[len("Could not save this browser: "):]
    if text.startswith("Could not refresh the installed browser list."):
        return "تازه‌سازی فهرست مرورگرهای نصب‌شده ممکن نشد. آخرین فهرست ذخیره‌شده همچنان در دسترس است."
    if text.startswith("Could not load the cached browser inventory:"):
        return "خواندن فهرست ذخیره‌شدهٔ مرورگرها ممکن نشد: " + text.split(":", 1)[1].strip()
    if text.startswith("Could not save ") and text.endswith(" to the browser inventory."):
        browser_name = text[len("Could not save "):-len(" to the browser inventory.")]
        return f"ذخیرهٔ {browser_name} در فهرست مرورگرها ممکن نشد."

    # The help-page footer embeds the user's configured global key combination.
    footer_prefix = "Navigation shortcuts work while TorProxy is focused.  "
    footer_suffix = " is global on Windows."
    if text.startswith(footer_prefix) and text.endswith(footer_suffix):
        shortcut = text[len(footer_prefix):-len(footer_suffix)]
        return f"میانبرهای پیمایش هنگام فعال‌بودن پنجرهٔ TorProxy کار می‌کنند. میانبر {shortcut} در ویندوز سراسری است."

    profile_count = re.fullmatch(r"(\d+) profiles?", text)
    if profile_count:
        return f"{profile_count.group(1)} پروفایل"
    profile_saved = re.fullmatch(r"Saved profile '(.+)'\.", text)
    if profile_saved:
        return f"پروفایل «{profile_saved.group(1)}» ذخیره شد."
    profile_removed = re.fullmatch(
        r"Removed profile '(.+)'\. Its DataDirectory and logs were preserved\.", text
    )
    if profile_removed:
        return f"پروفایل «{profile_removed.group(1)}» حذف شد؛ پوشهٔ داده‌ها و گزارش‌های آن حفظ شدند."
    if "  |  " in text:
        parts = text.split("  |  ")
        translated_parts = [translate_text(part, language) for part in parts]
        if translated_parts != parts:
            return "  |  ".join(translated_parts)
    socks_capacity = re.fullmatch(
        r"SOCKS gateway: (\d+)/(\d+) active sessions; (\d+) rejected by the capacity limit\.",
        text,
    )
    if socks_capacity:
        active, maximum, rejected = socks_capacity.groups()
        return f"درگاه SOCKS: {active}/{maximum} نشست فعال؛ {rejected} نشست به‌دلیل محدودیت ظرفیت رد شد."
    bridge_pool = re.fullmatch(
        r"Bridge pool: (\d+) unique records in (\d+) groups; (\d+) group\(s\) are reused because the pool is small or to share verified coverage across workers\.",
        text,
    )
    if bridge_pool:
        records, groups, shared = bridge_pool.groups()
        return f"مجموعهٔ پل: {records} رکورد یکتا در {groups} گروه؛ به‌دلیل کوچک‌بودن مجموعه یا توزیع پوشش تأییدشده میان پردازه‌ها، {shared} گروه دوباره استفاده می‌شود."
    bridge_pool_isolated = re.fullmatch(
        r"Bridge pool: (\d+) unique records in (\d+) groups; assignments are isolated between instances\.",
        text,
    )
    if bridge_pool_isolated:
        records, groups = bridge_pool_isolated.groups()
        return f"مجموعهٔ پل: {records} رکورد یکتا در {groups} گروه؛ تخصیص‌ها میان نمونه‌ها مستقل است."
    bridge_records = re.fullmatch(r"(\d+) bridge record\(s\)", text)
    if bridge_records:
        return f"{bridge_records.group(1)} رکورد پل"
    active_connections = re.fullmatch(r"(\d+) active connection\(s\)", text)
    if active_connections:
        return f"{active_connections.group(1)} اتصال فعال"
    gateway_failures = re.fullmatch(r"(\d+) recent gateway failure\(s\)", text)
    if gateway_failures:
        return f"{gateway_failures.group(1)} خطای اخیر درگاه"
    cooldown = re.fullmatch(r"fallback cooldown (\d+(?:\.\d+)?)s", text)
    if cooldown:
        return f"مهلت انتظار مسیر جایگزین {cooldown.group(1)} ثانیه"
    if text == "PID unavailable":
        return "PID در دسترس نیست"
    if text.startswith("Could not save "):
        return "ذخیرهٔ تنظیمات ممکن نشد: " + text[len("Could not save "):]

    bridge_count = re.fullmatch(r"(\d+) bridges?", text)
    if bridge_count:
        return f"{bridge_count.group(1)} پل"

    # Connection and Settings statuses contain runtime endpoints or counts.
    remote_suffix = " · remote clients require SOCKS5 username/password."
    needs_remote_auth = text.endswith(remote_suffix)
    if needs_remote_auth:
        text = text[:-len(remote_suffix)]
    remote_auth_fa = " · برای دسترسی راه‌دور، نام کاربری و گذرواژهٔ SOCKS5 لازم است."

    def with_remote_auth(value: str) -> str:
        return value + (remote_auth_fa if needs_remote_auth else "")

    if text.startswith("CONNECTED · ") and text.endswith(" TOR INSTANCES READY"):
        count = text[len("CONNECTED · "):-len(" TOR INSTANCES READY")]
        if "/" in count and all(part.isdigit() for part in count.split("/", 1)):
            return f"متصل · {count} نمونهٔ Tor آماده‌اند"
    if text.startswith("Ready · "):
        ready_detail = text[len("Ready · "):]
        if ready_detail.endswith(" · HTTPS uses CONNECT."):
            ready_detail = ready_detail[:-len(" · HTTPS uses CONNECT.")] + " · درخواست‌های HTTPS از طریق CONNECT منتقل می‌شوند."
        return with_remote_auth("آماده · " + ready_detail)
    if text.startswith("Configured · "):
        parts = text.split(" · ", 2)
        if len(parts) == 3:
            return with_remote_auth(f"پیکربندی‌شده · {parts[1]} · این شنونده در شروع بعدی Tor اصلی اعمال می‌شود.")
    not_connected_prefix = "Not connected · next Main Tor start will bind "
    if text.startswith(not_connected_prefix):
        endpoint = text[len(not_connected_prefix):].rstrip(".")
        return with_remote_auth(f"هنوز اتصال برقرار نیست؛ با راه‌اندازی بعدی Tor اصلی، درگاه {endpoint} فعال می‌شود.")
    credentials_prefix = "Saved credentials could not be loaded; remote access is blocked. "
    if text.startswith(credentials_prefix):
        return "بارگذاری اطلاعات ورود ذخیره‌شده ممکن نبود؛ دسترسی راه‌دور مسدود است. " + text[len(credentials_prefix):]

    # Translate known pieces of compact status strings while preserving endpoints,
    # hostnames, IDs and other technical values verbatim.
    if "\n" in text:
        lines = text.splitlines()
        translated_lines = [translate_text(line, language) for line in lines]
        if translated_lines != lines:
            return with_remote_auth("\n".join(translated_lines))
    if " · " in text:
        parts = text.split(" · ")
        translated_parts = [translate_text(part, language) for part in parts]
        if translated_parts != parts:
            return with_remote_auth(" · ".join(translated_parts))

    # Parser errors are shown with stable item numbers and should not leak
    # English validation details into Settings, Custom Tor, or Developer Tor.
    def translate_bridge_details(raw: str) -> str:
        extra = 0
        extra_match = re.search(r"(?:^| )Plus (\d+) more item\(s\)\.$", raw)
        if extra_match:
            extra = int(extra_match.group(1))
            raw = raw[:extra_match.start()].rstrip()
        items = re.findall(r"Item (\d+): (.*?)(?= Item \d+: |$)", raw, re.DOTALL)
        if not items:
            return translate_text(raw, language)
        translated_items = [
            f"رکورد {index}: {translate_text(detail, language)}"
            for index, detail in items
        ]
        if extra:
            translated_items.append(f"و {extra} رکورد دیگر")
        return "؛ ".join(translated_items)

    bridge_invalid = re.fullmatch(
        r"Could not use (\d+) bridge item\(s\)\. (.+?) Copy the complete bridge line from Tor's bridge source\. "
        r"Fingerprints, when present, must be 40 hex characters\. A direct bridge without a transport label is accepted, "
        r"and IPv6 endpoints are normalized automatically\. The last valid saved bridge list remains active until the input is fixed\.",
        text,
        re.DOTALL,
    )
    if bridge_invalid:
        count, details = bridge_invalid.groups()
        translated_details = translate_bridge_details(details)
        detail_punctuation = "" if translated_details.endswith((".", "!", "؟")) else "."
        return (
            f"استفاده از {count} رکورد پل ممکن نیست. {translated_details}{detail_punctuation} "
            "خط کامل پل را از منبع رسمی پل‌های Tor کپی کنید. اگر اثر انگشت وجود دارد، باید دقیقاً ۴۰ نویسهٔ هگزادسیمال باشد. "
            "پل مستقیم بدون برچسب نوع انتقال هم پذیرفته می‌شود و نشانی‌های IPv6 به‌طور خودکار یکسان‌سازی می‌شوند. "
            "تا زمان اصلاح ورودی، فهرست آخرین پل‌های معتبر ذخیره‌شده فعال می‌ماند."
        )

    one_invalid_bridge = re.fullmatch(
        r"One or more bridge records are invalid\. Item (\d+): (.+)",
        text,
        re.DOTALL,
    )
    if one_invalid_bridge:
        index, detail = one_invalid_bridge.groups()
        return f"یک یا چند رکورد پل معتبر نیستند. رکورد {index}: {translate_text(detail, language)}"
    if text.startswith("One or more bridge records are invalid. "):
        details = text[len("One or more bridge records are invalid. "):]
        return "یک یا چند رکورد پل معتبر نیستند. " + translate_bridge_details(details)
    if text.startswith("Correct the invalid records before saving: "):
        details = text[len("Correct the invalid records before saving: "):]
        return "پیش از ذخیره، رکوردهای نامعتبر را اصلاح کنید: " + translate_bridge_details(details)

    service_workers = re.fullmatch(r"Saved tor service workers: (\d+)\.", text)
    if service_workers:
        return f"تعداد پردازه‌های هم‌زمان سرویس‌های Tor روی {service_workers.group(1)} تنظیم شد."
    if text.startswith("Could not save tor service workers: "):
        return "ذخیرهٔ تعداد پردازه‌های هم‌زمان سرویس‌های Tor ممکن نشد: " + text[len("Could not save tor service workers: "):]
    if text.startswith("Could not save backend selection strategy: "):
        return "ذخیرهٔ راهبرد انتخاب موتور ممکن نشد: " + text[len("Could not save backend selection strategy: "):]

    # Bridge-editor validation messages include counts and must remain natural in Persian.
    if text.startswith("Detected ") and " bridge(s)." in text:
        count = text[len("Detected "):text.index(" bridge(s).")]
        return f"{count} پل شناسایی شد. در حال یکسان‌سازی فاصله‌ها و جداسازی رکوردها…"
    saved_bridge_prefix = " bridge(s) saved in TorProxy format — one complete record per line."
    if text.endswith(saved_bridge_prefix):
        count = text[:-len(saved_bridge_prefix)]
        if count.isdigit():
            return f"{count} پل با قالب TorProxy ذخیره شد؛ هر رکورد کامل در یک خط قرار می‌گیرد."
    if text.startswith("Plus ") and text.endswith(" more item(s)."):
        count = text[len("Plus "):-len(" more item(s).")]
        if count.isdigit():
            return f"و {count} مورد دیگر."

    # Notification-menu count tooltip.
    if text.endswith(" stored notification") or text.endswith(" stored notifications"):
        count = text.split(" ", 1)[0]
        if count.isdigit():
            return f"{count} اعلان ذخیره‌شده"

    # Fast paths for the few strings containing runtime values. Most UI labels
    # are exact dictionary lookups and never enter these branches.
    count_patterns = {
        "bridge": "پل", "bridges": "پل",
        "profile": "پروفایل", "profiles": "پروفایل",
        "service": "سرویس", "services": "سرویس",
        "instance": "نمونه", "instances": "نمونه",
        "worker": "کارگر", "workers": "کارگر",
        "port": "پورت", "ports": "پورت",
        "rule": "قانون", "rules": "قانون",
    }
    if text and text[0].isdigit():
        for suffix, translated_suffix in (
            (" bridge record(s)", " رکورد پل"),
            (" active connection(s)", " اتصال فعال"),
            (" recent gateway failure(s)", " خطای اخیر در درگاه"),
        ):
            if text.endswith(suffix):
                count = text[:-len(suffix)]
                if count.isdigit():
                    return f"{count}{translated_suffix}"
        parts = text.split()
        if len(parts) == 2 and parts[0].isdigit() and parts[1] in count_patterns:
            return f"{parts[0]} {count_patterns[parts[1]]}"
        if len(parts) == 3 and parts[0].isdigit() and parts[1:] == ["installed", "bundle(s)"]:
            return f"{parts[0]} بستهٔ نصب‌شده"
        if len(parts) == 4 and parts[0].isdigit() and parts[1] == "/" and parts[2].isdigit() and parts[3] == "rules":
            return f"{parts[0]} / {parts[2]} قانون"

    stripped = text.rstrip()
    trailing_whitespace = text[len(stripped):]
    if stripped.startswith("(") and stripped.endswith(" sec)"):
        seconds = stripped[1:-5].strip()
        if seconds.isdigit():
            return f"({seconds} ثانیه)" + trailing_whitespace

    if text.startswith("Default: "):
        value = text[len("Default: "):]
        if " · " in value:
            first, second = value.split(" · ", 1)
            return f"پیش‌فرض: {translate_text(first, language)} · {translate_text(second, language)}"
        return "پیش‌فرض: " + translate_text(value, language)

    dynamic_prefixes = (
        ("Could not restore saved Custom Tor profiles: ", "بازیابی پروفایل‌های Tor سفارشی ممکن نشد: "),
        ("Some services could not start: ", "شروع بعضی از سرویس‌ها ناموفق بود: "),
        ("Developer Tor dashboard refresh failed: ", "تازه‌سازی داشبورد Tor توسعه‌دهنده ناموفق بود: "),
        ("Could not load service activity: ", "بارگذاری فعالیت سرویس ممکن نبود: "),
        ("Dashboard refresh failed: ", "تازه‌سازی داشبورد ناموفق بود: "),
        ("Could not restore saved Tor profiles: ", "بازیابی پروفایل‌های ذخیره‌شدهٔ Tor ممکن نبود: "),
        ("Failed to set proxy: ", "تنظیم پراکسی ناموفق بود: "),
        ("Failed to clear proxy: ", "پاک‌کردن پراکسی ناموفق بود: "),
        ("Start failed: ", "شروع ناموفق بود: "),
        ("HTTP listener change failed · ", "تغییر شنوندهٔ HTTP ناموفق بود · "),
    )
    for source, translated in dynamic_prefixes:
        if text.startswith(source):
            return translated + text[len(source):]
    if text.startswith("Could not save "):
        return "ذخیرهٔ تنظیمات ممکن نبود: " + text[len("Could not save "):]
    if text.startswith("Saved "):
        return "ذخیره شد: " + text[6:]
    if text.startswith("Data: "):
        return "داده‌ها: " + text[6:]
    if text.endswith(" copied to the clipboard"):
        subject = text[:-len(" copied to the clipboard")]
        translated_subject = translate_text(subject, language)
        return translated_subject + " در حافظهٔ موقت کپی شد"
    if text.endswith(" is queued"):
        subject = text[:-10]
        return f"{_FA.get(subject, subject)} در صف قرار دارد"
    if text.endswith(" is already in the blocked-host list."):
        host = text[:-len(" is already in the blocked-host list.")]
        return f"میزبان {host} از قبل در فهرست میزبان‌های مسدودشده وجود دارد."
    if text.endswith(" is already in the excluded-host list."):
        host = text[:-len(" is already in the excluded-host list.")]
        return f"میزبان {host} از قبل در فهرست میزبان‌های با اتصال مستقیم وجود دارد."
    if text.startswith("A Tor service with ID '") and text.endswith("' already exists."):
        service_id = text[len("A Tor service with ID '"):-len("' already exists.")]
        return f"سرویسی با شناسهٔ '{service_id}' از قبل وجود دارد."
    if text.startswith("Saved profile '") and text.endswith("'."):
        profile = text[len("Saved profile '"):-2]
        return f"پروفایل '{profile}' ذخیره شد."
    if text.startswith("Removed profile '") and text.endswith(". Its DataDirectory and logs were preserved."):
        profile = text[len("Removed profile '"):-len("'. Its DataDirectory and logs were preserved.")]
        return f"پروفایل '{profile}' حذف شد. پوشهٔ داده و گزارش‌های آن حفظ شدند."
    if text.endswith(" could not be loaded"):
        page = text[:-len(" could not be loaded")]
        return f"بارگذاری {translate_text(page, language)} ممکن نبود"
    if text.startswith("Could not remove saved proxy credentials for deleted profile '") and text.endswith("'."):
        profile_id = text[len("Could not remove saved proxy credentials for deleted profile '"):-2]
        return f"حذف اطلاعات ورود ذخیره‌شده برای پروفایل «{profile_id}» ممکن نشد."
    if text.startswith("Could not obtain the manager for Tor profile '") and text.endswith("'."):
        profile_id = text[len("Could not obtain the manager for Tor profile '"):-2]
        return f"دریافت مدیر سرویس برای پروفایل Tor با شناسهٔ «{profile_id}» ممکن نشد."
    if text.startswith("Delete '") and text.endswith("' and remove its stored identity keys? This cannot be undone."):
        service_name = text[len("Delete '"):-len("' and remove its stored identity keys? This cannot be undone.")]
        return f"سرویس «{service_name}» حذف شود و کلیدهای هویت ذخیره‌شدهٔ آن پاک شوند؟ این کار برگشت‌پذیر نیست."
    if text.startswith("Share · "):
        return "اشتراک‌گذاری · " + text[len("Share · "):]
    if text.startswith("New Onion address created: "):
        remainder = text[len("New Onion address created: "):]
        private_suffix = " Export/share a fresh client authorization line."
        has_private_key = remainder.endswith(private_suffix)
        if has_private_key:
            remainder = remainder[:-len(private_suffix)]
        share_suffix = ". Share the new address with visitors."
        address = remainder[:-len(share_suffix)] if remainder.endswith(share_suffix) else remainder
        result = f"نشانی Onion جدید ساخته شد: {address}. نشانی تازه را با بازدیدکنندگان به اشتراک بگذارید."
        if has_private_key:
            result += " یک خط تازهٔ مجوز دسترسی کاربر را نیز صادر یا به اشتراک بگذارید."
        return result
    if text.startswith("This run: "):
        return "در این اجرا: " + text[len("This run: "):]
    if text.startswith("Average since launch: "):
        return "میانگین از زمان شروع: " + text[len("Average since launch: "):]
    if text.startswith("This is the exact current-platform asset from the official SagerNet GitHub release."):
        return "این فایل دقیقاً برای سیستم‌عامل فعلی و از انتشار رسمی SagerNet در GitHub است. آن را انتخاب کنید و برای بررسی هشدار و تأیید آگاهانهٔ خطر، گزینهٔ نصب را بزنید."
    if text.startswith("sing-box ") and "\n" in text:
        lines = text.splitlines()
        if len(lines) >= 3:
            lines[1] = lines[1].replace("Released ", "انتشار: ", 1)
            lines[2] = lines[2].replace("TorProxy-pinned SHA-256", "SHA-256 تأییدشده توسط TorProxy")
            return "\n".join(lines)
    if text.startswith("System proxy active at "):
        return "پراکسی سیستم فعال است: " + text[len("System proxy active at "):]
    if text.startswith("v") and " · " in text:
        version, release_state = text.split(" · ", 1)
        translated_state = translate_text(release_state, language)
        if translated_state != release_state:
            return f"{version} · {translated_state}"
    if text.endswith(" · DEFAULT"):
        return text[:-len(" · DEFAULT")] + " · پیش‌فرض"
    if "% · " in text:
        progress, message = text.split("% · ", 1)
        return f"{progress}٪ · {translate_text(message, language)}"
    return text

def translate_text(value: Any, language: str = "en") -> str:
    """Translate a complete UI string; preserve unknown and technical text."""
    text = str(value or "")
    if language != "fa" or not text:
        return text
    translated = _FA.get(text)
    if translated is not None:
        return translated
    translated = _FA_CASEFOLD.get(text.casefold())
    if translated is not None:
        return translated
    dynamic = _translate_dynamic(text, language)
    if dynamic != text:
        return dynamic
    if text.startswith("Loading "):
        subject = text[8:]
        suffix = ""
        if subject.endswith("…"):
            subject, suffix = subject[:-1], "…"
        return f"در حال بارگذاری {translate_text(subject, language)}{suffix}"
    if text.startswith("Preparing "):
        subject = text[10:]
        suffix = ""
        if subject.endswith("…"):
            subject, suffix = subject[:-1], "…"
        return f"در حال آماده‌سازی {translate_text(subject, language)}{suffix}"
    if text.endswith(" is queued"):
        subject = text[:-10]
        return f"{translate_text(subject, language)} در صف قرار دارد"
    if text.startswith("Loading ") and text.endswith("…"):
        return "در حال بارگذاری " + text[8:-1] + "…"
    return text


def _get_source(obj: QObject, name: str, current: str) -> str:
    source_name = f"_torproxy_i18n_source_{name}"
    rendered_name = f"_torproxy_i18n_rendered_{name}"
    source = getattr(obj, source_name, None)
    rendered = getattr(obj, rendered_name, None)
    if source is None or current != rendered:
        source = current
        setattr(obj, source_name, source)
    return source


def _display_text(obj: QObject, value: str, language: str) -> str:
    """Isolate Persian captions while keeping button icons in their LTR position."""
    if isinstance(obj, QAbstractButton):
        # The app's controls use the same physical icon/indicator placement in
        # both languages. Only the caption's bidirectional text flow changes.
        if obj.layoutDirection() != Qt.LayoutDirection.LeftToRight:
            obj.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        if language == "fa" and value:
            return "\u2067" + value + "\u2069"
    return value


def set_localized_tooltip(obj: QObject, source_text: Any) -> None:
    """Set a changing tooltip from its source text and retain it for language switches."""
    source = str(source_text or "")
    source_name = "_torproxy_i18n_source_toolTip"
    rendered_name = "_torproxy_i18n_rendered_toolTip"
    setattr(obj, source_name, source)
    manager = get_language_manager()
    language = manager.language if manager is not None else "en"
    rendered = translate_text(source, language)
    try:
        if str(obj.toolTip()) != rendered:
            obj.setToolTip(rendered)
        setattr(obj, rendered_name, rendered)
    except (AttributeError, RuntimeError, TypeError):
        return


def set_localized_text(obj: QWidget, source_text: Any) -> None:
    """Set a changing label/button from its source text without translation flicker."""
    source = str(source_text or "")
    setattr(obj, "_torproxy_i18n_managed_text", True)
    source_name = "_torproxy_i18n_source_text"
    rendered_name = "_torproxy_i18n_rendered_text"
    if getattr(obj, source_name, None) != source:
        setattr(obj, source_name, source)
    manager = get_language_manager()
    language = manager.language if manager is not None else "en"
    rendered = _display_text(obj, translate_text(source, language), language)
    try:
        if str(obj.text()) != rendered:
            obj.setText(rendered)
        setattr(obj, rendered_name, rendered)
    except (AttributeError, RuntimeError, TypeError):
        return


class LanguageManager(QObject):
    """Translate visible Qt text while allowing the Settings and Help pages to reflow."""

    def __init__(self, app: QApplication, language: str = "en") -> None:
        super().__init__(app)
        self._app_ref = weakref.ref(app)
        self._language = "fa" if language == "fa" else "en"
        self._translating = False
        self._tracked: weakref.WeakSet[QObject] = weakref.WeakSet()
        self._original_font = QFont(app.font())
        app.installEventFilter(self)
        self._apply_application_preferences()

    @property
    def language(self) -> str:
        return self._language

    def _apply_application_preferences(self) -> None:
        app = self._app_ref()
        if app is None:
            return
        # Keep the application shell globally LTR. Settings and Help opt into
        # page-local RTL through their own refresh_localized_geometry methods.
        app.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        if self._language == "fa":
            font = QFont(self._original_font)
            try:
                font.setFamilies(["Noto Sans Arabic", "Segoe UI", "Arial", "sans-serif"])
            except AttributeError:
                font.setFamily("Segoe UI")
            app.setFont(font)
        else:
            app.setFont(self._original_font)

    @staticmethod
    def _read(obj: Any, getter: str) -> str:
        try:
            return str(getattr(obj, getter)())
        except (AttributeError, RuntimeError, TypeError):
            return ""

    @staticmethod
    def _write(obj: Any, setter: str, value: str) -> None:
        try:
            getattr(obj, setter)(value)
        except (AttributeError, RuntimeError, TypeError):
            pass

    def _translate_managed_text(self, obj: QWidget) -> None:
        source = getattr(obj, "_torproxy_i18n_source_text", None)
        if source is None:
            return
        translated = _display_text(
            obj, translate_text(source, self._language), self._language
        )
        current = self._read(obj, "text")
        if current != translated:
            self._write(obj, "setText", translated)
        setattr(obj, "_torproxy_i18n_rendered_text", translated)

    def _translate_button_text(self, obj: QAbstractButton) -> None:
        current = self._read(obj, "text")
        if not current:
            return
        source = _get_source(obj, "text", current)
        translated = _display_text(
            obj, translate_text(source, self._language), self._language
        )
        if current != translated:
            self._write(obj, "setText", translated)
        setattr(obj, "_torproxy_i18n_rendered_text", translated)

    def _translate_property(self, obj: QObject, getter: str, setter: str) -> None:
        current = self._read(obj, getter)
        if not current:
            return
        source = _get_source(obj, getter, current)
        translated = translate_text(source, self._language)
        if current != translated:
            self._write(obj, setter, translated)
        setattr(obj, f"_torproxy_i18n_rendered_{getter}", translated)

    def _translate_sequence(self, obj: QObject, getter: str, setter: str, count: int) -> None:
        try:
            current = [str(getattr(obj, getter)(i)) for i in range(count)]
        except (AttributeError, RuntimeError, TypeError, IndexError):
            return
        source_name = f"_torproxy_i18n_source_{getter}"
        rendered_name = f"_torproxy_i18n_rendered_{getter}"
        source = getattr(obj, source_name, None)
        rendered = getattr(obj, rendered_name, None)
        if source is None or current != rendered:
            source = current
            setattr(obj, source_name, source)
        for index, value in enumerate(source):
            translated = translate_text(value, self._language)
            if index < len(current) and current[index] != translated:
                try:
                    getattr(obj, setter)(index, translated)
                except (AttributeError, RuntimeError, TypeError, IndexError):
                    break
        setattr(obj, rendered_name, [translate_text(value, self._language) for value in source])

    def _translate_object(self, obj: QObject) -> None:
        if self._translating:
            return
        self._translating = True
        try:
            if isinstance(obj, QAction):
                self._translate_property(obj, "text", "setText")
                self._translate_property(obj, "toolTip", "setToolTip")
                self._translate_property(obj, "statusTip", "setStatusTip")
                return
            if isinstance(obj, QSystemTrayIcon):
                self._translate_property(obj, "toolTip", "setToolTip")
                return

            if not isinstance(obj, QWidget):
                return

            self._tracked.add(obj)
            if obj.isWindow():
                self._translate_property(obj, "windowTitle", "setWindowTitle")
        except RuntimeError:
            return
        finally:
            self._translating = False

        self._translating = True
        try:
            if isinstance(obj, QLabel):
                if getattr(obj, "_torproxy_i18n_managed_text", False):
                    self._translate_managed_text(obj)
                else:
                    # The Home connection status performs its own localized text
                    # measurement and elision.
                    self._translate_property(obj, "text", "setText")
            elif isinstance(obj, QAbstractButton):
                if obj.objectName() == "globalState":
                    # The main window owns the localized caption; the chip
                    # keeps that caption intact and elides it only when painted.
                    refresh_status = getattr(
                        obj.window(), "_refresh_global_state_button_text", None
                    )
                    if callable(refresh_status):
                        refresh_status()
                elif getattr(obj, "_torproxy_i18n_managed_text", False):
                    self._translate_managed_text(obj)
                else:
                    # Bidi isolates shape Persian text while preserving the
                    # button layout direction and its existing icon position.
                    self._translate_button_text(obj)
            elif isinstance(obj, QGroupBox):
                self._translate_property(obj, "title", "setTitle")
            elif isinstance(obj, QLineEdit):
                self._translate_property(obj, "placeholderText", "setPlaceholderText")
            elif isinstance(obj, (QTextEdit, QPlainTextEdit)):
                self._translate_property(obj, "placeholderText", "setPlaceholderText")

            self._translate_property(obj, "toolTip", "setToolTip")
            self._translate_property(obj, "statusTip", "setStatusTip")
            self._translate_property(obj, "whatsThis", "setWhatsThis")
            self._translate_property(obj, "accessibleName", "setAccessibleName")

            if isinstance(obj, QAbstractSpinBox):
                self._translate_property(obj, "prefix", "setPrefix")
                self._translate_property(obj, "suffix", "setSuffix")
            if isinstance(obj, QComboBox):
                self._translate_sequence(obj, "itemText", "setItemText", obj.count())
                self._watch_item_model(obj)
            if isinstance(obj, (QListWidget, QTreeWidget, QTableWidget)):
                self._watch_item_model(obj)
            if isinstance(obj, QMenu):
                self._translate_property(obj, "title", "setTitle")
            if isinstance(obj, (QMenu, QMenuBar, QToolBar)):
                for action in obj.actions():
                    self._translate_property(action, "text", "setText")
                    self._translate_property(action, "toolTip", "setToolTip")
                    self._translate_property(action, "statusTip", "setStatusTip")
            if isinstance(obj, QProgressBar):
                self._translate_property(obj, "format", "setFormat")
            if isinstance(obj, QTabWidget):
                self._translate_sequence(obj, "tabText", "setTabText", obj.count())
            if isinstance(obj, QListWidget):
                for index in range(obj.count()):
                    item = obj.item(index)
                    if item is None:
                        continue
                    current = item.text()
                    source = item.data(Qt.ItemDataRole.UserRole + 733)
                    rendered = item.data(Qt.ItemDataRole.UserRole + 734)
                    if source is None or current != rendered:
                        source = current
                        item.setData(Qt.ItemDataRole.UserRole + 733, source)
                    translated = translate_text(source, self._language)
                    if current != translated:
                        item.setText(translated)
                    if item.data(Qt.ItemDataRole.UserRole + 734) != translated:
                        item.setData(Qt.ItemDataRole.UserRole + 734, translated)
            if isinstance(obj, QTreeWidget):
                self._translate_tree_items(obj)
            if isinstance(obj, QTableWidget):
                self._translate_table_items(obj)
        except RuntimeError:
            pass
        finally:
            self._translating = False

    @staticmethod
    def _translate_item_text(item, column: int, language: str) -> None:
        # QTreeWidgetItem uses column-aware methods, while QTableWidgetItem
        # exposes a single text/data column. Support both without wrapping or
        # replacing the original item object (which could carry user metadata).
        try:
            current = item.text(column)
            tree_item = True
        except TypeError:
            current = item.text()
            tree_item = False

        def read_role(role):
            try:
                return item.data(column, role)
            except TypeError:
                return item.data(role)

        def write_role(role, value):
            try:
                item.setData(column, role, value)
            except TypeError:
                item.setData(role, value)

        source_role = Qt.ItemDataRole.UserRole + 733
        rendered_role = Qt.ItemDataRole.UserRole + 734
        source = read_role(source_role)
        rendered = read_role(rendered_role)
        if source is None or current != rendered:
            source = current
            if read_role(source_role) != source:
                write_role(source_role, source)
        translated = translate_text(source, language)
        if current != translated:
            if tree_item:
                item.setText(column, translated)
            else:
                item.setText(translated)
        if read_role(rendered_role) != translated:
            write_role(rendered_role, translated)

    def _translate_table_items(self, table: QTableWidget) -> None:
        for column in range(table.columnCount()):
            header = table.horizontalHeaderItem(column)
            if header is not None:
                self._translate_item_text(header, 0, self._language)
        for row in range(table.rowCount()):
            vertical_header = table.verticalHeaderItem(row)
            if vertical_header is not None:
                self._translate_item_text(vertical_header, 0, self._language)
            for column in range(table.columnCount()):
                item = table.item(row, column)
                if item is not None:
                    self._translate_item_text(item, 0, self._language)

    @staticmethod
    def _top_level_widget(obj: QObject | None) -> QWidget | None:
        current = obj
        while current is not None:
            if isinstance(current, QWidget):
                while current.parentWidget() is not None:
                    current = current.parentWidget()
                return current
            current = current.parent()
        return None

    def _schedule_tree_translation(self, root: QWidget | None) -> None:
        if root is None or getattr(root, "_torproxy_i18n_tree_pending", False):
            return
        setattr(root, "_torproxy_i18n_tree_pending", True)
        target_ref = weakref.ref(root)

        def translate_pending():
            target = target_ref()
            if target is None:
                return
            setattr(target, "_torproxy_i18n_tree_pending", False)
            self.translate_tree(target)

        QTimer.singleShot(0, translate_pending)

    def _schedule_model_translation(self, target_ref) -> None:
        target = target_ref()
        if target is None or getattr(target, "_torproxy_i18n_pending", False):
            return
        setattr(target, "_torproxy_i18n_pending", True)

        def translate_pending():
            widget = target_ref()
            if widget is None:
                return
            setattr(widget, "_torproxy_i18n_pending", False)
            self.translate_tree(widget)

        QTimer.singleShot(0, translate_pending)

    def _watch_item_model(self, widget: QWidget) -> None:
        if getattr(widget, "_torproxy_i18n_model_watched", False):
            return
        try:
            model = widget.model()
        except (AttributeError, RuntimeError):
            return
        target_ref = weakref.ref(widget)

        def schedule_inserted(*_args):
            self._schedule_model_translation(target_ref)

        def schedule_changed(_top_left, _bottom_right, roles):
            if roles and Qt.ItemDataRole.DisplayRole not in roles and Qt.ItemDataRole.EditRole not in roles:
                return
            self._schedule_model_translation(target_ref)

        try:
            model.rowsInserted.connect(schedule_inserted)
            model.modelReset.connect(schedule_inserted)
            model.dataChanged.connect(schedule_changed)
            if hasattr(model, "headerDataChanged"):
                model.headerDataChanged.connect(schedule_inserted)
            setattr(widget, "_torproxy_i18n_model_watched", True)
        except (AttributeError, RuntimeError, TypeError):
            return

    def _translate_tree_items(self, tree: QTreeWidget) -> None:
        header = tree.headerItem()
        if header is not None:
            for column in range(tree.columnCount()):
                self._translate_item_text(header, column, self._language)

        def visit(item):
            for column in range(tree.columnCount()):
                self._translate_item_text(item, column, self._language)
            for child_index in range(item.childCount()):
                visit(item.child(child_index))
        for index in range(tree.topLevelItemCount()):
            visit(tree.topLevelItem(index))

    def translate_tree(self, root: QObject) -> None:
        pending = [root]
        seen: set[int] = set()
        while pending:
            obj = pending.pop()
            if obj is None or id(obj) in seen:
                continue
            seen.add(id(obj))
            try:
                self._translate_object(obj)
                pending.extend(obj.children())
            except RuntimeError:
                continue

    def set_language(self, language: str) -> None:
        selected = "fa" if str(language).lower() in {"fa", "fa-ir", "persian"} else "en"
        if selected == self._language:
            self.retranslate_all()
            return
        self._language = selected
        self._apply_application_preferences()
        self.retranslate_all()

    def retranslate_all(self) -> None:
        app = self._app_ref()
        if app is None:
            return
        for widget in app.topLevelWidgets():
            self.translate_tree(widget)
        # A few custom-painted/status widgets size themselves from translated
        # text. Let them restore their compact geometry after all labels change.
        for widget in app.allWidgets():
            refresh_geometry = getattr(widget, "refresh_localized_geometry", None)
            if callable(refresh_geometry):
                try:
                    refresh_geometry()
                except RuntimeError:
                    pass

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if self._translating:
            return False
        event_type = event.type()
        if event_type == QEvent.Type.ChildAdded:
            child = event.child()
            if child is not None:
                root = self._top_level_widget(watched)
                if root is None and isinstance(child, QWidget):
                    root = self._top_level_widget(child)
                self._schedule_tree_translation(root)
        elif event_type in (QEvent.Type.Show, QEvent.Type.Polish):
            if isinstance(watched, QMenu):
                self.translate_tree(watched)
            elif isinstance(watched, QWidget) and watched.isWindow():
                self.translate_tree(watched)
        elif event_type == QEvent.Type.Paint and self._language == "fa":
            # The status chip paints from a localized caption owned by the
            # main window. Leave it alone so Paint cannot trigger a text update.
            if isinstance(watched, QAbstractButton) and watched.objectName() == "globalState":
                return False
            if isinstance(watched, QLabel) and watched.objectName() == "bootstrapDetail":
                # Home owns live bootstrap localization and width-aware elision.
                # Re-translating this label from a stale constructor value on
                # every Paint event used to replace "Checking bridges…" with
                # "Not connected" during bridge health checks.
                return False
            # Other text-bearing widgets may receive runtime text after being
            # shown. Reconcile only the painted widget, not the whole window.
            if isinstance(watched, (
                QLabel, QAbstractButton, QGroupBox, QLineEdit, QComboBox,
                QAbstractSpinBox, QTextEdit, QPlainTextEdit, QProgressBar,
            )):
                self._translate_object(watched)
            elif isinstance(watched, QWidget) and self._read(watched, "toolTip"):
                # Frames and other non-text widgets can also own actionable
                # tooltips; reconcile these when a runtime tooltip is repainted.
                self._translate_property(watched, "toolTip", "setToolTip")
        return False


def install_language_support(app: QApplication, language: str = "en") -> LanguageManager:
    """Install one shared translator for the application, returning its manager."""
    manager = getattr(app, "_torproxy_language_manager", None)
    if manager is None:
        manager = LanguageManager(app, language)
        setattr(app, "_torproxy_language_manager", manager)
    else:
        manager.set_language(language)
    return manager


def get_language_manager(app: QApplication | None = None) -> LanguageManager | None:
    app = app or QApplication.instance()
    if app is None:
        return None
    manager = getattr(app, "_torproxy_language_manager", None)
    return manager if isinstance(manager, LanguageManager) else None


def set_application_language(language: str) -> None:
    app = QApplication.instance()
    if app is None:
        return
    manager = get_language_manager(app) or install_language_support(app, language)
    manager.set_language(language)
