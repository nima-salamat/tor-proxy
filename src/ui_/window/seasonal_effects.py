"""Low-noise, click-through SVG particle layer for the active page stack."""
from __future__ import annotations

import logging
import math
import random
import time
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QRectF, QTimer, Qt
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QWidget

from torproxy.paths import resource_path
from ui_.window.celebrations import CelebrationEvent
from ui_.window.theme import system_animations_enabled

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SeasonalEffectProfile:
    assets: tuple[str, ...]
    particle_count: int
    size_range: tuple[float, float]
    speed_range: tuple[float, float]
    drift_range: tuple[float, float]
    opacity: float


@dataclass
class _Particle:
    asset: str
    x: float
    y: float
    size: float
    speed: float
    drift: float
    rotation: float
    spin: float
    opacity: float
    phase: float


EVENT_PROFILES: dict[str, SeasonalEffectProfile] = {
    "christmas": SeasonalEffectProfile(
        ("snowflake.svg", "star.svg"), 30, (13.0, 27.0), (42.0, 92.0), (-17.0, 17.0), 0.55
    ),
    "yalda-night": SeasonalEffectProfile(
        ("pomegranate.svg", "watermelon-slice.svg"), 13,
        (28.0, 43.0), (28.0, 54.0), (-20.0, 20.0), 0.52
    ),
    "nowruz": SeasonalEffectProfile(
        ("sabzeh.svg", "hyacinth.svg", "blossom.svg"), 22,
        (18.0, 35.0), (27.0, 66.0), (-30.0, 30.0), 0.48
    ),
    "pride-month": SeasonalEffectProfile(
        ("rainbow-ribbon.svg", "heart.svg"), 19,
        (19.0, 34.0), (32.0, 69.0), (-25.0, 25.0), 0.45
    ),
    "programmers-day": SeasonalEffectProfile(
        ("code-token.svg", "sparkle.svg"), 20,
        (17.0, 31.0), (33.0, 73.0), (-22.0, 22.0), 0.43
    ),
}


class SeasonalEffectsOverlay(QWidget):
    """Render subtle seasonal SVGs over the page area without blocking controls."""

    FRAME_INTERVAL_MS = 33
    SVG_RENDER_SIZE = 96

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("seasonalEffectsOverlay")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self._event: CelebrationEvent | None = None
        self._profile: SeasonalEffectProfile | None = None
        self._particles: list[_Particle] = []
        self._pixmaps: dict[str, QPixmap] = {}
        self._rng = random.Random()
        self._last_tick = time.monotonic()
        self._animations_enabled = False

        self._timer = QTimer(self)
        self._timer.setInterval(self.FRAME_INTERVAL_MS)
        self._timer.timeout.connect(self._advance)

        parent.installEventFilter(self)
        self.setGeometry(parent.rect())
        self.hide()

    @property
    def current_event_key(self) -> str | None:
        return self._event.key if self._event is not None else None

    @property
    def particle_count(self) -> int:
        return len(self._particles)

    def eventFilter(self, watched, event) -> bool:
        if watched is self.parentWidget() and event.type() == QEvent.Type.Resize:
            parent = self.parentWidget()
            if parent is not None:
                self.setGeometry(parent.rect())
            if self.isVisible():
                QTimer.singleShot(0, self.raise_)
        return super().eventFilter(watched, event)

    def set_event(self, event: CelebrationEvent | None) -> None:
        if event is None:
            self._event = None
            self._profile = None
            self._particles.clear()
            self._timer.stop()
            self.hide()
            self.update()
            return

        profile = EVENT_PROFILES.get(event.key)
        if profile is None:
            logger.debug("No seasonal effect profile for %s.", event.key)
            self.set_event(None)
            return
        if self.current_event_key == event.key and self.isVisible():
            return

        self._event = event
        self._profile = profile
        self._rng = random.Random(f"{event.key}:{time.time_ns()}")
        self._load_assets(profile.assets)
        self._reset_particles()
        parent = self.parentWidget()
        if parent is not None:
            self.setGeometry(parent.rect())

        try:
            self._animations_enabled = bool(system_animations_enabled())
        except (AttributeError, RuntimeError, TypeError, ValueError):
            logger.debug("Could not read the animation preference.", exc_info=True)
            self._animations_enabled = False

        self.show()
        self.raise_()
        self._last_tick = time.monotonic()
        if self._animations_enabled:
            self._timer.start()
        else:
            self._timer.stop()
        self.update()

    def _load_assets(self, names: tuple[str, ...]) -> None:
        for name in names:
            if name in self._pixmaps:
                continue
            path = resource_path(f"assets/seasonal/{name}")
            renderer = QSvgRenderer(path)
            if not renderer.isValid():
                logger.warning("Seasonal SVG asset could not be loaded: %s", path)
                continue
            pixmap = QPixmap(self.SVG_RENDER_SIZE, self.SVG_RENDER_SIZE)
            pixmap.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pixmap)
            renderer.render(painter)
            painter.end()
            if not pixmap.isNull():
                self._pixmaps[name] = pixmap

    def _reset_particles(self) -> None:
        profile = self._profile
        if profile is None:
            self._particles = []
            return

        width = max(1, self.width(), 780)
        height = max(1, self.height(), 520)
        area_scale = min(1.35, max(0.68, (width * height) / (1080.0 * 650.0)))
        count = max(8, int(round(profile.particle_count * area_scale)))
        assets = tuple(name for name in profile.assets if name in self._pixmaps)
        if not assets:
            self._particles = []
            return

        self._particles = []
        for _ in range(count):
            self._particles.append(
                _Particle(
                    asset=self._rng.choice(assets),
                    x=self._rng.uniform(-40.0, width + 40.0),
                    y=self._rng.uniform(-height, height),
                    size=self._rng.uniform(*profile.size_range),
                    speed=self._rng.uniform(*profile.speed_range),
                    drift=self._rng.uniform(*profile.drift_range),
                    rotation=self._rng.uniform(0.0, 360.0),
                    spin=self._rng.uniform(-42.0, 42.0),
                    opacity=profile.opacity * self._rng.uniform(0.58, 0.94),
                    phase=self._rng.uniform(0.0, math.tau),
                )
            )

    def _advance(self) -> None:
        profile = self._profile
        if profile is None or not self._particles:
            self._timer.stop()
            return

        now = time.monotonic()
        delta = min(0.085, max(0.008, now - self._last_tick))
        self._last_tick = now
        width = max(1, self.width())
        height = max(1, self.height())

        for particle in self._particles:
            particle.y += particle.speed * delta
            particle.x += (
                particle.drift + math.sin(particle.phase + particle.y * 0.012) * 7.0
            ) * delta
            particle.rotation = (particle.rotation + particle.spin * delta) % 360.0
            if particle.y > height + particle.size:
                particle.y = -particle.size - self._rng.uniform(0.0, 80.0)
                particle.x = self._rng.uniform(-particle.size, width + particle.size)
                particle.speed = self._rng.uniform(*profile.speed_range)
                particle.drift = self._rng.uniform(*profile.drift_range)
            if particle.x < -particle.size * 1.5:
                particle.x = width + particle.size
            elif particle.x > width + particle.size * 1.5:
                particle.x = -particle.size
        self.update()

    def paintEvent(self, event) -> None:
        del event
        if not self._particles:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        for particle in self._particles:
            pixmap = self._pixmaps.get(particle.asset)
            if pixmap is None or pixmap.isNull():
                continue
            half = particle.size / 2.0
            painter.save()
            painter.setOpacity(particle.opacity)
            painter.translate(particle.x + half, particle.y + half)
            painter.rotate(particle.rotation)
            painter.drawPixmap(
                QRectF(-half, -half, particle.size, particle.size),
                pixmap,
                QRectF(pixmap.rect()),
            )
            painter.restore()
        painter.end()
