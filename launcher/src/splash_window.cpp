#include "splash_window.h"

#include <QHash>
#include <QFont>
#include <QFontMetrics>
#include <QGuiApplication>
#include <QKeyEvent>
#include <QLinearGradient>
#include <QMouseEvent>
#include <QCloseEvent>
#include <QPainter>
#include <QPainterPath>
#include <QPushButton>
#include <QRadialGradient>
#include <QResizeEvent>
#include <QScreen>
#include <QTimer>
#include <QStringList>
#include <QToolButton>

namespace {
QString localized(const QString &source, const QString &language) {
    if (language != QStringLiteral("fa")) {
        return source;
    }
    static const QHash<QString, QString> translations = {
        {QStringLiteral("Close"), QStringLiteral("بستن")},
        {QStringLiteral("Try again"), QStringLiteral("تلاش دوباره")},
        {QStringLiteral("Open logs"), QStringLiteral("باز کردن گزارش‌ها")},
        {QStringLiteral("Couldn't start TorProxy"), QStringLiteral("تورپراکسی شروع نشد")},
        {QStringLiteral("The desktop process stopped before it became ready."), QStringLiteral("فرایند برنامه پیش از آماده‌شدن متوقف شد.")},
        {QStringLiteral("Private connections, simplified"), QStringLiteral("اتصال خصوصی، ساده‌تر")},
        {QStringLiteral("Loading desktop components"), QStringLiteral("در حال بارگذاری اجزای دسکتاپ")},
        {QStringLiteral("Loading Python and desktop components…"), QStringLiteral("در حال بارگذاری پایتون و اجزای دسکتاپ…")},
        {QStringLiteral("Preparing the desktop experience"), QStringLiteral("در حال آماده‌سازی محیط برنامه")},
        {QStringLiteral("Preparing TorProxy…"), QStringLiteral("در حال آماده‌سازی تورپراکسی…")},
        {QStringLiteral("Preparing TorProxy settings…"), QStringLiteral("در حال آماده‌سازی تنظیمات تورپراکسی…")},
        {QStringLiteral("Startup needs attention"), QStringLiteral("شروع برنامه به بررسی نیاز دارد")},
        {QStringLiteral("Python is already starting…"), QStringLiteral("پایتون از قبل در حال شروع است…")},
        {QStringLiteral("Starting TorProxy…"), QStringLiteral("در حال شروع تورپراکسی…")},
        {QStringLiteral("Starting the TorProxy desktop process…"), QStringLiteral("در حال شروع فرایند دسکتاپ تورپراکسی…")},
        {QStringLiteral("TorProxy is ready"), QStringLiteral("تورپراکسی آماده است")},
        {QStringLiteral("The main TorProxy executable is missing or is not executable: %1"), QStringLiteral("فایل اجرایی اصلی تورپراکسی پیدا نشد یا قابل اجرا نیست: %1")},
        {QStringLiteral("The operating system could not start TorProxy: %1"), QStringLiteral("سیستم‌عامل نتوانست تورپراکسی را شروع کند: %1")},
        {QStringLiteral("The TorProxy process crashed before startup completed."), QStringLiteral("فرایند تورپراکسی پیش از تکمیل شروع، از کار افتاد.")},
        {QStringLiteral("The TorProxy process exited before reporting READY (exit code %1)."), QStringLiteral("فرایند تورپراکسی پیش از اعلام آمادگی خارج شد (کد خروج %1).")},
        {QStringLiteral("The launcher could not verify ownership of the startup process."), QStringLiteral("لانچر نتوانست مالکیت فرایند شروع را تأیید کند.")},
        {QStringLiteral("The launcher lost supervision of the TorProxy startup process."), QStringLiteral("لانچر نظارت بر فرایند شروع تورپراکسی را از دست داد.")}
    };
    if (source.startsWith(QStringLiteral("Could not create the private startup channel: "))) {
        return QStringLiteral("ایجاد کانال خصوصی شروع برنامه ممکن نبود: ") +
            source.mid(QStringLiteral("Could not create the private startup channel: ").size());
    }
    if (source.startsWith(QStringLiteral("Could not create the per-user startup log directory"))) {
        return QStringLiteral("ایجاد پوشهٔ گزارش شروع برنامه برای کاربر ممکن نبود.");
    }
    if (source.startsWith(QStringLiteral("The main TorProxy executable is missing or is not executable: "))) {
        return QStringLiteral("فایل اجرایی اصلی تورپراکسی پیدا نشد یا قابل اجرا نیست: ") +
            source.mid(QStringLiteral("The main TorProxy executable is missing or is not executable: ").size());
    }
    if (source.startsWith(QStringLiteral("The operating system could not start TorProxy: "))) {
        return QStringLiteral("سیستم‌عامل نتوانست تورپراکسی را شروع کند: ") +
            source.mid(QStringLiteral("The operating system could not start TorProxy: ").size());
    }
    return translations.value(source, source);
}
constexpr int kWindowWidth = 560;
constexpr int kWindowHeight = 360;

struct SplashTokens {
    QString canvas, surface, header, border, text, muted, disabled;
    QString accent, primary, primaryHover, selected, hover, pressed, danger;
};

SplashTokens splashTokens(const QString &mode, const QString &theme) {
    const bool dark = mode == QStringLiteral("dark");
    const QString key = theme;
    if (key == QStringLiteral("lagoon")) {
        return dark
            ? SplashTokens{"#142423", "#1c2e2e", "#172827", "#3c5452", "#e7f6f3", "#b0cbc7", "#8aaba7", "#87e1d4", "#116c65", "#13746b", "#244a46", "#28403e", "#345653", "#ff9aab"}
            : SplashTokens{"#eff7f6", "#fbfefd", "#e0f0ee", "#c7dedb", "#172e2d", "#45615f", "#607e7b", "#00615c", "#086762", "#07524e", "#d4ebe8", "#e2f2f0", "#c5e4e0", "#a62d49"};
    }
    if (key == QStringLiteral("ember")) {
        return dark
            ? SplashTokens{"#2c211d", "#382a24", "#30231e", "#564039", "#fff1e6", "#dfc0b0", "#b69a8c", "#ffb692", "#9d482b", "#a24829", "#55382c", "#44322a", "#5e4033", "#ff9aab"}
            : SplashTokens{"#fbf4ed", "#fffdf8", "#f5e7dc", "#e6d3c4", "#352520", "#6d5146", "#886e63", "#883c20", "#973f21", "#7d331b", "#f6dfd1", "#f8eade", "#f0d3c0", "#a62d49"};
    }
    if (key == QStringLiteral("glacier")) {
        return dark
            ? SplashTokens{"#182434", "#202e41", "#192737", "#3c5068", "#edf4ff", "#bbcee3", "#93abc5", "#acd4ff", "#2a5f9c", "#3267a2", "#293f5c", "#293b52", "#364f70", "#ff9aab"}
            : SplashTokens{"#eef4fb", "#fbfdff", "#e5eef9", "#ccdcec", "#1c2e42", "#495f78", "#657b94", "#155294", "#225c9a", "#194c83", "#d9e9fa", "#e4eef9", "#cedff3", "#a62d49"};
    }
    return dark
        ? SplashTokens{"#211f25", "#2a272f", "#25222b", "#443e4d", "#f4f0f8", "#c1b7cc", "#968ba2", "#d4b5ff", "#7847ad", "#8655bc", "#443354", "#37303f", "#4b3d58", "#ff9aab"}
        : SplashTokens{"#f6f5f8", "#ffffff", "#f0edf4", "#dcd7e3", "#25212c", "#625b6c", "#82798d", "#5c318d", "#673b9b", "#583184", "#eae0f5", "#f0eaf6", "#e1d6ed", "#a62d49"};
}

QColor withAlpha(QColor color, int alpha) {
    color.setAlpha(alpha);
    return color;
}

struct SplashPalette {
    QColor canvas, surface, header, border, text, muted, disabled;
    QColor accent, primary, primaryHover, selected, hover, pressed, danger;
};

SplashPalette splashPalette(const QString &mode, const QString &theme) {
    const SplashTokens t = splashTokens(mode, theme);
    return {
        QColor(t.canvas), QColor(t.surface), QColor(t.header), QColor(t.border),
        QColor(t.text), QColor(t.muted), QColor(t.disabled), QColor(t.accent),
        QColor(t.primary), QColor(t.primaryHover), QColor(t.selected),
        QColor(t.hover), QColor(t.pressed), QColor(t.danger)
    };
}

QString actionButtonStyle(const QString &background, const QString &hover,
                          const QString &foreground = QStringLiteral("#EAF4F7"),
                          const QString &pressed = QStringLiteral("#173A43"),
                          const QString &border = QStringLiteral("rgba(133,176,190,48)"),
                          const QString &hoverBorder = QStringLiteral("rgba(80,211,192,145)")) {
    return QStringLiteral(
        "QPushButton {"
        " color: %3; background: %1; border: 1px solid %4;"
        " border-radius: 10px; padding: 8px 14px; font-size: 12px; font-weight: 600;"
        " }"
        "QPushButton:hover { background: %2; border-color: %5; }"
        "QPushButton:pressed { background: %6; }"
    ).arg(background).arg(hover).arg(foreground).arg(border).arg(hoverBorder).arg(pressed);
}
} // namespace

SplashWindow::SplashWindow(const QString &iconPath, QWidget *parent)
    : QWidget(parent), m_logo(iconPath) {
    setObjectName(QStringLiteral("torProxySplash"));
#ifdef Q_OS_LINUX
    // The main Linux window keeps the desktop's native title bar and frame.
    // Give the launcher splash the same native decoration policy instead of
    // briefly showing a custom rounded border that disappears at hand-off.
    setWindowFlags(
        Qt::Window
        | Qt::CustomizeWindowHint
        | Qt::WindowTitleHint
        | Qt::WindowSystemMenuHint
        | Qt::WindowCloseButtonHint
        | Qt::WindowStaysOnTopHint
    );
    setAttribute(Qt::WA_TranslucentBackground, false);
    setAttribute(Qt::WA_NoSystemBackground, false);
    setAutoFillBackground(true);
#else
    setWindowFlags(Qt::SplashScreen | Qt::FramelessWindowHint | Qt::WindowStaysOnTopHint);
    setAttribute(Qt::WA_TranslucentBackground, true);
#endif
    setAttribute(Qt::WA_DeleteOnClose, false);
    setFixedSize(kWindowWidth, kWindowHeight);
    setWindowTitle(QStringLiteral("TorProxy"));
    setFocusPolicy(Qt::StrongFocus);

    m_closeButton = new QToolButton(this);
    m_closeButton->setText(QStringLiteral("×"));
    m_closeButton->setCursor(Qt::PointingHandCursor);
    m_closeButton->setToolTip(QStringLiteral("Close"));
    m_closeButton->setStyleSheet(QStringLiteral(
        "QToolButton { color: #8EA7B2; background: transparent; border: 0;"
        " border-radius: 9px; font-size: 21px; font-weight: 400; }"
        "QToolButton:hover { color: #F4FAFC; background: rgba(255,255,255,22); }"
    ));
    connect(m_closeButton, &QToolButton::clicked, this, &SplashWindow::closeRequested);
#ifdef Q_OS_LINUX
    // The native window manager already provides the close control.
    m_closeButton->hide();
#endif

    m_retryButton = new QPushButton(QStringLiteral("Try again"), this);
    m_retryButton->setCursor(Qt::PointingHandCursor);
    m_retryButton->setStyleSheet(actionButtonStyle(
        QStringLiteral("#176D69"), QStringLiteral("#1B817A")
    ));
    connect(m_retryButton, &QPushButton::clicked, this, &SplashWindow::retryRequested);

    m_openLogsButton = new QPushButton(QStringLiteral("Open logs"), this);
    m_openLogsButton->setCursor(Qt::PointingHandCursor);
    m_openLogsButton->setStyleSheet(actionButtonStyle(
        QStringLiteral("#1D2B37"), QStringLiteral("#263A49")
    ));
    connect(m_openLogsButton, &QPushButton::clicked, this, &SplashWindow::openLogsRequested);

    m_errorCloseButton = new QPushButton(QStringLiteral("Close"), this);
    m_errorCloseButton->setCursor(Qt::PointingHandCursor);
    m_errorCloseButton->setStyleSheet(actionButtonStyle(
        QStringLiteral("#1D2B37"), QStringLiteral("#263A49")
    ));
    connect(m_errorCloseButton, &QPushButton::clicked, this, &SplashWindow::closeRequested);

    m_retryButton->hide();
    m_openLogsButton->hide();
    m_errorCloseButton->hide();
    setThemeMode(QStringLiteral("dark"));
    updateActionGeometry();

    m_animationTimer = new QTimer(this);
    m_animationTimer->setInterval(50);
    connect(m_animationTimer, &QTimer::timeout, this, [this]() {
        m_spinnerAngle = (m_spinnerAngle + 17) % 360;
        m_progressOffset = (m_progressOffset + 8) % 500;
        update();
    });
    m_animationTimer->start();
}

bool SplashWindow::logoLoaded() const noexcept {
    return !m_logo.isNull();
}

void SplashWindow::setLanguage(const QString &language) {
    m_language = language == QStringLiteral("fa")
        ? QStringLiteral("fa")
        : QStringLiteral("en");
    QFont font = this->font();
    if (m_language == QStringLiteral("fa")) {
        font.setFamilies({QStringLiteral("Noto Sans Arabic"),
                          QStringLiteral("Segoe UI"),
                          QStringLiteral("Arial")});
    } else {
        font.setFamilies({QStringLiteral("Arial"), QStringLiteral("Segoe UI")});
    }
    setFont(font);
    m_status = localized(m_status, m_language);
    m_closeButton->setToolTip(localized(QStringLiteral("Close"), m_language));
    m_retryButton->setText(localized(QStringLiteral("Try again"), m_language));
    m_openLogsButton->setText(localized(QStringLiteral("Open logs"), m_language));
    m_errorCloseButton->setText(localized(QStringLiteral("Close"), m_language));
    update();
}

void SplashWindow::setThemeMode(const QString &mode) {
    m_themeMode = mode == QStringLiteral("light")
        ? QStringLiteral("light")
        : QStringLiteral("dark");
    applyThemePalette();
}

void SplashWindow::setVisualTheme(const QString &theme) {
    static const QStringList supported = {
        QStringLiteral("violet"), QStringLiteral("lagoon"),
        QStringLiteral("ember"), QStringLiteral("glacier")
    };
    m_visualTheme = supported.contains(theme) ? theme : QStringLiteral("violet");
    applyThemePalette();
}

void SplashWindow::applyThemePalette() {
    const SplashPalette p = splashPalette(m_themeMode, m_visualTheme);
    m_closeButton->setStyleSheet(QStringLiteral(
        "QToolButton { color: %1; background: transparent; border: 0;"
        " border-radius: 9px; font-size: 21px; font-weight: 400; }"
        "QToolButton:hover { color: %2; background: %3; }"
    ).arg(p.muted.name(), p.text.name(), withAlpha(p.hover, 110).name()));

    m_retryButton->setStyleSheet(actionButtonStyle(
        p.primary.name(), p.primaryHover.name(), QStringLiteral("#ffffff"),
        p.pressed.name(), p.border.name(), p.accent.name()));
    m_openLogsButton->setStyleSheet(actionButtonStyle(
        p.surface.name(), p.hover.name(), p.text.name(),
        p.pressed.name(), p.border.name(), p.accent.name()));
    m_errorCloseButton->setStyleSheet(actionButtonStyle(
        p.surface.name(), p.hover.name(), p.text.name(),
        p.pressed.name(), p.border.name(), p.accent.name()));

    rebuildBackgroundCache();
    update();
}

QString SplashWindow::themeMode() const {
    return m_themeMode;
}

QString SplashWindow::visualTheme() const {
    return m_visualTheme;
}

QString SplashWindow::language() const {
    return m_language;
}

void SplashWindow::centerOnPrimaryScreen() {
    QScreen *screen = QGuiApplication::primaryScreen();
    if (screen) {
        const QRect area = screen->availableGeometry();
        const QSize outerSize = frameGeometry().size();
        move(area.center() - QPoint(outerSize.width() / 2, outerSize.height() / 2));
    }
}

void SplashWindow::closeEvent(QCloseEvent *event) {
    // Let the launcher stop and reap the Python child before it exits. If
    // cleanup fails, the controller keeps this window open and shows recovery.
    emit closeRequested();
    event->ignore();
}

void SplashWindow::beginLoading() {
    m_errorState = false;
    m_errorMessage.clear();
    m_logPath.clear();
    m_status = localized(QStringLiteral("Preparing the desktop experience"), m_language);
    m_retryButton->hide();
    m_openLogsButton->hide();
    m_errorCloseButton->hide();
    update();
}

void SplashWindow::setStatus(const QString &status) {
    if (m_errorState) {
        return;
    }
    m_status = localized(status.trimmed().left(120), m_language);
    update();
}

void SplashWindow::showStartupError(const QString &message, const QString &logPath) {
    m_errorState = true;
    m_errorMessage = localized(message.trimmed().left(1800), m_language);
    m_logPath = logPath;
    m_status = localized(QStringLiteral("Startup needs attention"), m_language);
    m_retryButton->show();
    m_openLogsButton->setEnabled(!m_logPath.isEmpty());
    m_openLogsButton->show();
    m_errorCloseButton->show();
    updateActionGeometry();
    update();
}

void SplashWindow::updateActionGeometry() {
    if (!m_closeButton) {
        return;
    }
    m_closeButton->setGeometry(width() - 42, 13, 27, 27);

    const int buttonWidth = 132;
    const int gap = 10;
    const int totalWidth = buttonWidth * 3 + gap * 2;
    const int left = (width() - totalWidth) / 2;
    const int top = height() - 62;
    m_retryButton->setGeometry(left, top, buttonWidth, 38);
    m_openLogsButton->setGeometry(left + buttonWidth + gap, top, buttonWidth, 38);
    m_errorCloseButton->setGeometry(left + (buttonWidth + gap) * 2, top, buttonWidth, 38);
}

void SplashWindow::resizeEvent(QResizeEvent *event) {
    QWidget::resizeEvent(event);
    updateActionGeometry();
    rebuildBackgroundCache();
}

void SplashWindow::rebuildBackgroundCache() {
    if (size().isEmpty()) {
        m_backgroundCache = QPixmap();
        return;
    }

    QPixmap cache(size());
    cache.fill(Qt::transparent);
    QPainter painter(&cache);
    painter.setRenderHint(QPainter::Antialiasing, true);

#ifdef Q_OS_LINUX
    // The native window manager draws the outer frame. Keep the client canvas
    // opaque and square so it joins cleanly to the same native decoration used
    // by the main QMainWindow.
    const QRectF panel = QRectF(rect());
#else
    const QRectF panel = QRectF(rect()).adjusted(1.0, 1.0, -1.0, -1.0);
#endif
    QPainterPath panelPath;
#ifdef Q_OS_LINUX
    panelPath.addRect(panel);
#else
    panelPath.addRoundedRect(panel, 23.0, 23.0);
#endif

    const SplashPalette p = splashPalette(m_themeMode, m_visualTheme);
    QLinearGradient background(panel.topLeft(), panel.bottomRight());
    background.setColorAt(0.0, p.surface);
    background.setColorAt(0.52, p.header);
    background.setColorAt(1.0, p.canvas);
    painter.fillPath(panelPath, background);

    QRadialGradient accentGlow(QPointF(width() * 0.50, 113.0), 205.0);
    accentGlow.setColorAt(0.0, withAlpha(p.accent, m_themeMode == QStringLiteral("dark") ? 42 : 28));
    accentGlow.setColorAt(1.0, withAlpha(p.accent, 0));
    painter.fillPath(panelPath, accentGlow);
#ifndef Q_OS_LINUX
    painter.setPen(QPen(withAlpha(p.border, 210), 1.0));
    painter.drawPath(panelPath);
#endif
    painter.end();

    m_backgroundCache = cache;
}

void SplashWindow::paintEvent(QPaintEvent *event) {
    Q_UNUSED(event)

    QPainter painter(this);
    painter.setRenderHint(QPainter::Antialiasing, true);
    painter.setRenderHint(QPainter::SmoothPixmapTransform, true);

    if (m_backgroundCache.isNull() || m_backgroundCache.size() != size()) {
        rebuildBackgroundCache();
    }
    painter.drawPixmap(0, 0, m_backgroundCache);
    const SplashPalette p = splashPalette(m_themeMode, m_visualTheme);

    QFont eyebrow = font();
    eyebrow.setPointSize(8);
    eyebrow.setWeight(QFont::DemiBold);
    eyebrow.setLetterSpacing(QFont::AbsoluteSpacing, 2.0);
    painter.setFont(eyebrow);
    painter.setPen(p.muted);
    painter.drawText(QRectF(34, 25, 250, 18), Qt::AlignLeft | Qt::AlignVCenter,
                     QStringLiteral("TORPROXY  /  DESKTOP"));

#ifndef TORPROXY_VERSION
#define TORPROXY_VERSION "1.8.7"
#endif
    QFont versionFont = font();
    versionFont.setPointSize(8);
    versionFont.setWeight(QFont::Medium);
    painter.setFont(versionFont);
    painter.setPen(p.disabled);
    painter.drawText(QRectF(width() - 108, 25, 62, 18), Qt::AlignRight | Qt::AlignVCenter,
                     QStringLiteral("v") + QStringLiteral(TORPROXY_VERSION));

    const QRectF logoRect(width() / 2.0 - 39.0, 55.0, 78.0, 78.0);
    painter.setPen(Qt::NoPen);
    painter.setBrush(withAlpha(p.accent, 30));
    painter.drawEllipse(logoRect.adjusted(-12, -12, 12, 12));
    if (!m_logo.isNull()) {
        painter.drawPixmap(logoRect.toRect(), m_logo);
    } else {
        painter.setBrush(p.accent);
        painter.drawEllipse(logoRect.adjusted(8, 8, -8, -8));
    }

    QFont titleFont = font();
    titleFont.setPointSize(22);
    titleFont.setWeight(QFont::DemiBold);
    painter.setFont(titleFont);
    painter.setPen(p.text);
    const QString title = m_errorState
        ? localized(QStringLiteral("Couldn't start TorProxy"), m_language)
        : QStringLiteral("TorProxy");
    painter.drawText(QRectF(32, 146, width() - 64, 35), Qt::AlignHCenter | Qt::AlignVCenter, title);

    QFont subtitleFont = font();
    subtitleFont.setPointSize(9);
    subtitleFont.setWeight(QFont::Normal);
    painter.setFont(subtitleFont);
    painter.setPen(p.muted);
    painter.drawText(QRectF(42, 181, width() - 84, 24), Qt::AlignHCenter | Qt::AlignVCenter,
                     m_errorState
                         ? localized(QStringLiteral("The desktop process stopped before it became ready."), m_language)
                         : localized(QStringLiteral("Private connections, simplified"), m_language));

    if (!m_errorState) {
        const QRectF spinnerRect(width() / 2.0 - 11.0, 213.0, 22.0, 22.0);
        painter.setPen(QPen(withAlpha(p.border, 145), 2.5, Qt::SolidLine, Qt::RoundCap));
        painter.drawEllipse(spinnerRect);
        painter.setPen(QPen(p.accent, 2.8, Qt::SolidLine, Qt::RoundCap));
        painter.drawArc(spinnerRect, m_spinnerAngle * 16, 245 * 16);

        QFont statusFont = font();
        statusFont.setPointSize(9);
        statusFont.setWeight(QFont::Medium);
        painter.setFont(statusFont);
        painter.setPen(p.text);
        const QString visibleStatus = QFontMetrics(statusFont).elidedText(
            m_status, Qt::ElideRight, width() - 96
        );
        painter.drawText(QRectF(42, 243, width() - 84, 27),
                         Qt::AlignHCenter | Qt::AlignVCenter, visibleStatus);

        const QRectF track(40, 286, width() - 80, 3);
        QPainterPath trackPath;
        trackPath.addRoundedRect(track, 1.5, 1.5);
        painter.fillPath(trackPath, withAlpha(p.border, 100));

        const qreal segmentWidth = 92.0;
        const qreal trackWidth = track.width();
        const qreal x = track.left() + (m_progressOffset / 500.0) * (trackWidth + segmentWidth)
                        - segmentWidth;
        const QRectF segment(x, track.top(), segmentWidth, track.height());
        QPainterPath segmentPath;
        segmentPath.addRoundedRect(segment.intersected(track), 1.5, 1.5);
        painter.fillPath(segmentPath, p.primary);

        QFont footerFont = font();
        footerFont.setPointSize(8);
        painter.setFont(footerFont);
        painter.setPen(p.muted);
        painter.drawText(QRectF(40, 301, width() - 80, 20),
                         Qt::AlignHCenter | Qt::AlignVCenter,
                         localized(QStringLiteral("Loading desktop components"), m_language));
    } else {
        painter.setPen(QPen(p.danger, 2.6, Qt::SolidLine, Qt::RoundCap));
        const QPointF center(width() / 2.0, 223.0);
        painter.drawEllipse(center, 10.5, 10.5);
        painter.drawLine(QPointF(center.x(), center.y() - 5.0),
                         QPointF(center.x(), center.y() + 1.0));
        painter.drawPoint(QPointF(center.x(), center.y() + 5.5));

        QFont detailFont = font();
        detailFont.setPointSize(8);
        painter.setFont(detailFont);
        painter.setPen(p.muted);
        const QRectF detailRect(38, 243, width() - 76, 40);
        painter.drawText(detailRect, Qt::AlignHCenter | Qt::AlignVCenter | Qt::TextWordWrap,
                         m_errorMessage);
    }

    painter.setPen(QPen(withAlpha(p.border, 110), 1.0));
    painter.drawLine(QPointF(30, height() - 22), QPointF(width() - 30, height() - 22));
}

void SplashWindow::mousePressEvent(QMouseEvent *event) {
#ifndef Q_OS_LINUX
    if (event->button() == Qt::LeftButton && event->position().y() < 52.0) {
        m_dragging = true;
        m_dragOffset = event->globalPosition().toPoint() - frameGeometry().topLeft();
        event->accept();
        return;
    }
#endif
    QWidget::mousePressEvent(event);
}

void SplashWindow::mouseMoveEvent(QMouseEvent *event) {
    if (m_dragging && (event->buttons() & Qt::LeftButton)) {
        move(event->globalPosition().toPoint() - m_dragOffset);
        event->accept();
        return;
    }
    QWidget::mouseMoveEvent(event);
}

void SplashWindow::mouseReleaseEvent(QMouseEvent *event) {
    if (event->button() == Qt::LeftButton) {
        m_dragging = false;
    }
    QWidget::mouseReleaseEvent(event);
}

void SplashWindow::keyPressEvent(QKeyEvent *event) {
    if (event->key() == Qt::Key_Escape) {
        emit closeRequested();
        event->accept();
        return;
    }
    QWidget::keyPressEvent(event);
}
