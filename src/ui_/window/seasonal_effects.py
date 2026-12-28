"""Window-wide seasonal SVG decorations with event-specific motion styles.

The overlay is a transparent child of the main page stack, so it remains in
place while the user changes pages. Each event composes several sprite motion
types instead of treating every decoration as a falling particle.
"""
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
class SeasonalSpriteSpec:
    """One visual element and the way it should move."""

    asset: str
    count: int
    motion: str
    size_range: tuple[float, float]
    speed_range: tuple[float, float]
    drift_range: tuple[float, float]
    rotation_range: tuple[float, float]
    opacity_range: tuple[float, float]
    placement: str = "edges"
    sway_range: tuple[float, float] = (3.0, 10.0)


@dataclass(frozen=True)
class SeasonalEffectProfile:
    sprites: tuple[SeasonalSpriteSpec, ...]

    @property
    def assets(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(sprite.asset for sprite in self.sprites))

    @property
    def particle_count(self) -> int:
        return sum(sprite.count for sprite in self.sprites)

    @property
    def motion_types(self) -> frozenset[str]:
        return frozenset(sprite.motion for sprite in self.sprites)


@dataclass
class _Particle:
    asset: str
    motion: str
    x: float
    y: float
    base_x: float
    base_y: float
    size: float
    speed: float
    speed_range: tuple[float, float]
    drift: float
    drift_range: tuple[float, float]
    rotation: float
    base_rotation: float
    spin: float
    opacity: float
    base_opacity: float
    phase: float
    phase_speed: float
    sway: float


def _sprite(
    asset: str,
    count: int,
    motion: str,
    size: tuple[float, float],
    speed: tuple[float, float],
    drift: tuple[float, float],
    rotation: tuple[float, float],
    opacity: tuple[float, float],
    placement: str = "edges",
    sway: tuple[float, float] = (3.0, 10.0),
) -> SeasonalSpriteSpec:
    return SeasonalSpriteSpec(
        asset, count, motion, size, speed, drift, rotation, opacity, placement, sway
    )


EVENT_PROFILES: dict[str, SeasonalEffectProfile] = {
    # Snow actually falls and slowly rotates; stars stay in place and twinkle.
    "christmas": SeasonalEffectProfile((
        _sprite("snowflake.svg", 30, "fall", (13, 25), (38, 84), (-15, 15),
                (-34, 34), (0.26, 0.48), "all", (2, 5)),
        _sprite("star.svg", 7, "twinkle", (14, 24), (0.55, 1.15), (0, 0),
                (-7, 7), (0.28, 0.50), "corners", (2, 6)),
    )),
    # Yalda fruit remains around the edges; small seeds and nuts drift gently.
    "yalda-night": SeasonalEffectProfile((
        _sprite("pomegranate.svg", 3, "sway", (34, 48), (0.34, 0.62), (0, 0),
                (-9, 9), (0.42, 0.64), "corners", (3, 8)),
        _sprite("watermelon-slice.svg", 3, "sway", (32, 46), (0.28, 0.54), (0, 0),
                (-8, 8), (0.40, 0.62), "edges", (3, 7)),
        _sprite("pomegranate-arils.svg", 4, "twinkle", (13, 21), (0.55, 1.05), (0, 0),
                (-12, 12), (0.30, 0.52), "corners", (2, 5)),
        _sprite("pistachio.svg", 8, "float", (13, 20), (0.35, 0.78), (0, 0),
                (-15, 15), (0.34, 0.55), "edges", (4, 10)),
        _sprite("sunflower-seed.svg", 10, "float", (8, 14), (0.42, 0.92), (0, 0),
                (-24, 24), (0.28, 0.46), "all", (3, 8)),
    )),
    # The seven Haft-Seen symbols are all represented, with flowers and seeds
    # adding a little motion without making the whole table rain down.
    "nowruz": SeasonalEffectProfile((
        _sprite("sabzeh.svg", 2, "sway", (34, 46), (0.32, 0.58), (0, 0),
                (-7, 7), (0.43, 0.62), "corners", (2, 5)),
        _sprite("samanu.svg", 1, "sway", (31, 42), (0.24, 0.48), (0, 0),
                (-6, 6), (0.40, 0.58), "edges", (2, 5)),
        _sprite("senjed.svg", 1, "sway", (28, 39), (0.34, 0.64), (0, 0),
                (-9, 9), (0.40, 0.58), "edges", (3, 7)),
        _sprite("garlic.svg", 1, "float", (27, 38), (0.32, 0.62), (0, 0),
                (-10, 10), (0.39, 0.57), "corners", (3, 7)),
        _sprite("apple.svg", 1, "float", (25, 36), (0.30, 0.58), (0, 0),
                (-11, 11), (0.42, 0.60), "edges", (3, 8)),
        _sprite("sumac.svg", 1, "sway", (28, 38), (0.28, 0.50), (0, 0),
                (-7, 7), (0.40, 0.57), "edges", (2, 6)),
        _sprite("vinegar.svg", 1, "float", (24, 35), (0.30, 0.56), (0, 0),
                (-8, 8), (0.38, 0.56), "corners", (2, 6)),
        _sprite("hyacinth.svg", 2, "sway", (25, 38), (0.36, 0.66), (0, 0),
                (-8, 8), (0.36, 0.54), "edges", (3, 7)),
        _sprite("mirror.svg", 1, "twinkle", (25, 35), (0.45, 0.86), (0, 0),
                (-5, 5), (0.28, 0.48), "corners", (2, 5)),
        _sprite("candle.svg", 1, "float", (21, 31), (0.34, 0.68), (0, 0),
                (-6, 6), (0.36, 0.54), "edges", (2, 5)),
        _sprite("goldfish.svg", 1, "float", (24, 36), (0.25, 0.48), (0, 0),
                (-8, 8), (0.33, 0.50), "all", (5, 12)),
        _sprite("pistachio.svg", 5, "float", (12, 18), (0.42, 0.82), (0, 0),
                (-15, 15), (0.30, 0.48), "edges", (3, 7)),
        _sprite("sunflower-seed.svg", 6, "float", (8, 13), (0.46, 0.90), (0, 0),
                (-20, 20), (0.25, 0.42), "all", (3, 8)),
        _sprite("blossom.svg", 6, "fall", (14, 22), (17, 34), (-8, 8),
                (-24, 24), (0.30, 0.48), "all", (2, 5)),
    )),
    "pride-month": SeasonalEffectProfile((
        _sprite("rainbow-ribbon.svg", 8, "sway", (18, 30), (0.30, 0.62), (0, 0),
                (-12, 12), (0.30, 0.50), "edges", (5, 12)),
        _sprite("heart.svg", 11, "float", (15, 25), (0.38, 0.78), (0, 0),
                (-12, 12), (0.28, 0.48), "all", (3, 8)),
    )),
    "programmers-day": SeasonalEffectProfile((
        _sprite("code-token.svg", 9, "float", (17, 29), (0.36, 0.76), (0, 0),
                (-12, 12), (0.30, 0.49), "edges", (4, 9)),
        _sprite("sparkle.svg", 12, "twinkle", (12, 24), (0.48, 1.0), (0, 0),
                (-8, 8), (0.27, 0.48), "all", (2, 6)),
    )),
}


class SeasonalEffectsOverlay(QWidget):
    """Render a click-through layer that persists over every main app page."""

    FRAME_INTERVAL_MS = 40
    SVG_RENDER_SIZE = 128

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

    @property
    def active_motion_types(self) -> frozenset[str]:
        return self._profile.motion_types if self._profile is not None else frozenset()

    def eventFilter(self, watched, event) -> bool:
        if watched is self.parentWidget():
            event_type = event.type()
            if event_type == QEvent.Type.Resize:
                parent = self.parentWidget()
                if parent is not None:
                    self.setGeometry(parent.rect())
                    self._reset_particles()
            # At startup the stack and its current page can be shown after this
            # overlay was created while the top-level window was hidden. Defer
            # the raise until Qt has completed the whole show/layout transaction.
            if event_type in {
                QEvent.Type.Resize,
                QEvent.Type.Show,
                QEvent.Type.LayoutRequest,
            }:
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

    def _position_for(self, placement: str, width: float, height: float) -> tuple[float, float]:
        if placement == "corners":
            left = self._rng.random() < 0.5
            top = self._rng.random() < 0.5
            x_band = (width * 0.035, width * 0.18)
            y_band = (height * 0.04, height * 0.22)
            if left:
                x = self._rng.uniform(*x_band)
            else:
                x = self._rng.uniform(width - x_band[1], width - x_band[0])
            if top:
                y = self._rng.uniform(*y_band)
            else:
                y = self._rng.uniform(height - y_band[1], height - y_band[0])
            return x, y
        if placement == "edges":
            if self._rng.random() < 0.5:
                x = self._rng.uniform(width * 0.025, width * 0.13)
            else:
                x = self._rng.uniform(width * 0.87, width * 0.975)
            return x, self._rng.uniform(height * 0.10, height * 0.90)
        return self._rng.uniform(0, width), self._rng.uniform(0, height)

    def _reset_particles(self) -> None:
        profile = self._profile
        if profile is None:
            self._particles = []
            return

        width = max(1.0, float(self.width()))
        height = max(1.0, float(self.height()))
        area_scale = min(1.28, max(0.72, math.sqrt((width * height) / (1080.0 * 650.0))))
        self._particles = []

        for spec in profile.sprites:
            if spec.asset not in self._pixmaps:
                continue
            count = max(1, int(round(spec.count * area_scale)))
            for _ in range(count):
                size = self._rng.uniform(*spec.size_range)
                x, y = self._position_for(spec.placement, width, height)
                if spec.motion == "fall":
                    y = self._rng.uniform(-height, height)
                    x = self._rng.uniform(0, width)
                rotation = self._rng.uniform(0.0, 360.0)
                opacity = self._rng.uniform(*spec.opacity_range)
                self._particles.append(
                    _Particle(
                        asset=spec.asset,
                        motion=spec.motion,
                        x=x,
                        y=y,
                        base_x=x,
                        base_y=y,
                        size=size,
                        speed=self._rng.uniform(*spec.speed_range),
                        speed_range=spec.speed_range,
                        drift=self._rng.uniform(*spec.drift_range),
                        drift_range=spec.drift_range,
                        rotation=rotation,
                        base_rotation=rotation,
                        spin=self._rng.uniform(*spec.rotation_range),
                        opacity=opacity,
                        base_opacity=opacity,
                        phase=self._rng.uniform(0.0, math.tau),
                        phase_speed=(
                            self._rng.uniform(*spec.speed_range)
                            if spec.motion != "fall"
                            else self._rng.uniform(0.45, 1.05)
                        ),
                        sway=self._rng.uniform(*spec.sway_range),
                    )
                )

    def _advance(self) -> None:
        profile = self._profile
        if profile is None or not self._particles:
            self._timer.stop()
            return

        now = time.monotonic()
        delta = min(0.09, max(0.008, now - self._last_tick))
        self._last_tick = now
        width = max(1.0, float(self.width()))
        height = max(1.0, float(self.height()))

        for particle in self._particles:
            particle.phase += delta * particle.phase_speed
            if particle.motion == "fall":
                particle.y += particle.speed * delta
                particle.x += (
                    particle.drift + math.sin(particle.phase + particle.y * 0.012) * 5.0
                ) * delta
                particle.rotation = (particle.rotation + particle.spin * delta) % 360.0
                if particle.y > height + particle.size:
                    particle.y = -particle.size - self._rng.uniform(0.0, 90.0)
                    particle.x = self._rng.uniform(-particle.size, width + particle.size)
                    particle.speed = self._rng.uniform(*particle.speed_range)
                    particle.drift = self._rng.uniform(*particle.drift_range)
            elif particle.motion == "sway":
                particle.x = particle.base_x + math.sin(particle.phase) * particle.sway
                particle.y = particle.base_y + (
                    math.cos(particle.phase * 0.72) * particle.sway * 0.24
                )
                particle.rotation = (
                    particle.base_rotation + math.sin(particle.phase * 0.78) * particle.spin
                )
            elif particle.motion == "float":
                particle.x = particle.base_x + math.sin(particle.phase) * particle.sway
                particle.y = particle.base_y + (
                    math.cos(particle.phase * 0.83) * particle.sway * 0.68
                )
                particle.rotation = (
                    particle.base_rotation + math.sin(particle.phase * 0.65) * particle.spin
                )
            elif particle.motion == "twinkle":
                particle.x = (
                    particle.base_x + math.sin(particle.phase * 0.52) * particle.sway * 0.38
                )
                particle.y = (
                    particle.base_y + math.cos(particle.phase * 0.63) * particle.sway * 0.30
                )
                particle.rotation = (
                    particle.base_rotation + math.sin(particle.phase * 0.72) * particle.spin
                )
                pulse = 0.38 + 0.62 * (
                    0.5 + 0.5 * math.sin(particle.phase * 2.0)
                )
                particle.opacity = particle.base_opacity * pulse

            particle.x = max(-particle.size, min(width, particle.x))
            particle.y = max(-particle.size, min(height, particle.y))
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
            painter.translate(particle.x, particle.y)
            painter.rotate(particle.rotation)
            painter.drawPixmap(
                QRectF(-half, -half, particle.size, particle.size),
                pixmap,
                QRectF(pixmap.rect()),
            )
            painter.restore()
        painter.end()
