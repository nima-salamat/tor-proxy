"""Window-wide seasonal SVG and raster decorations with randomized, renewable lifecycles.

Each sprite lives for roughly thirty seconds, fades out, and respawns as a
possibly different asset at a newly sampled, well-spaced position. Motion is
specific to the sprite: snow falls, blossoms flutter, fruit sways, and small
ornaments drift, orbit or twinkle.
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
from ui_.window.theme import system_animations_enabled_live

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SeasonalSpriteSpec:
    """Artwork, density, placement and motion settings for one seasonal sprite."""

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
    age: float
    lifetime: float
    fade_in: float
    fade_out: float
    flutter_distance: float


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
    "christmas": SeasonalEffectProfile((
        _sprite("snowflake.svg", 23, "fall", (13, 25), (38, 84), (-15, 15),
                (-34, 34), (0.25, 0.46), "all", (2, 5)),
        _sprite("star.svg", 6, "twinkle", (14, 24), (0.55, 1.15), (0, 0),
                (-7, 7), (0.28, 0.50), "corners", (2, 6)),
        _sprite("christmas-candy-cane.svg", 2, "sway", (21, 30), (0.28, 0.52), (0, 0),
                (-8, 8), (0.36, 0.54), "edges", (3, 7)),
        _sprite("christmas-wreath.svg", 1, "sway", (32, 42), (0.22, 0.42), (0, 0),
                (-6, 6), (0.38, 0.56), "corners", (2, 5)),
        _sprite("christmas-holly.svg", 2, "float", (24, 34), (0.28, 0.52), (0, 0),
                (-9, 9), (0.34, 0.52), "edges", (3, 7)),
        _sprite("christmas-snowman.svg", 1, "float", (30, 40), (0.26, 0.46), (0, 0),
                (-5, 5), (0.38, 0.56), "corners", (2, 5)),
        _sprite("christmas-penguin.svg", 1, "wander", (24, 33), (0.32, 0.58), (-3, 3),
                (-8, 8), (0.34, 0.52), "edges", (4, 8)),
        _sprite("christmas-tree.svg", 1, "sway", (34, 46), (0.22, 0.42), (0, 0),
                (-5, 5), (0.36, 0.54), "corners", (2, 5)),
        _sprite("christmas-pine.svg", 1, "sway", (29, 39), (0.24, 0.44), (0, 0),
                (-6, 6), (0.32, 0.50), "edges", (2, 5)),
        _sprite("christmas-sled.svg", 1, "wander", (24, 33), (0.28, 0.52), (-4, 4),
                (-8, 8), (0.30, 0.48), "edges", (4, 8)),
    )),
    "yalda-night": SeasonalEffectProfile((
        _sprite("yalda-pomegranate.png", 2, "sway", (34, 48), (0.34, 0.62), (0, 0),
                (-10, 10), (0.42, 0.62), "corners", (4, 9)),
        _sprite("yalda-watermelon.png", 2, "orbit", (34, 46), (0.28, 0.54), (0, 0),
                (-8, 8), (0.40, 0.60), "edges", (4, 9)),
        _sprite("yalda-ajil.png", 2, "wander", (24, 34), (0.35, 0.72), (-5, 5),
                (-14, 14), (0.34, 0.52), "edges", (5, 11)),
        _sprite("yalda-candle.png", 1, "float", (22, 32), (0.30, 0.56), (0, 0),
                (-6, 6), (0.38, 0.56), "corners", (2, 5)),
        _sprite("yalda-divan.png", 1, "sway", (32, 43), (0.24, 0.46), (0, 0),
                (-6, 6), (0.34, 0.52), "corners", (2, 5)),
        _sprite("yalda-teaglass.png", 1, "float", (24, 34), (0.30, 0.55), (0, 0),
                (-7, 7), (0.36, 0.54), "edges", (3, 6)),
        _sprite("yalda-persimmon.png", 1, "orbit", (22, 32), (0.30, 0.58), (0, 0),
                (-10, 10), (0.38, 0.56), "edges", (3, 7)),
        _sprite("yalda-termeh.png", 1, "twinkle", (28, 38), (0.38, 0.72), (0, 0),
                (-5, 5), (0.30, 0.48), "corners", (2, 5)),
        _sprite("yalda-beetroot.png", 1, "sway", (26, 36), (0.28, 0.52), (0, 0),
                (-8, 8), (0.34, 0.52), "edges", (3, 7)),
        _sprite("yalda-pumpkin.png", 1, "wander", (24, 34), (0.30, 0.58), (-4, 4),
                (-10, 10), (0.32, 0.50), "edges", (4, 8)),
        _sprite("yalda-shirini.png", 1, "twinkle", (22, 32), (0.36, 0.68), (0, 0),
                (-8, 8), (0.32, 0.50), "corners", (2, 5)),
        _sprite("yalda-tangerine.png", 1, "float", (20, 30), (0.32, 0.58), (0, 0),
                (-8, 8), (0.34, 0.52), "edges", (3, 7)),
        _sprite("yalda-tea.png", 1, "twinkle", (20, 28), (0.38, 0.70), (0, 0),
                (-6, 6), (0.28, 0.46), "corners", (2, 5)),
        _sprite("yalda-basloogh.png", 1, "orbit", (22, 31), (0.30, 0.54), (0, 0),
                (-8, 8), (0.32, 0.50), "edges", (3, 7)),
        _sprite("yalda-chocolate.png", 1, "twinkle", (20, 29), (0.40, 0.72), (0, 0),
                (-7, 7), (0.28, 0.45), "all", (2, 5)),
        _sprite("yalda-flowerpot.png", 1, "sway", (26, 36), (0.26, 0.50), (0, 0),
                (-7, 7), (0.32, 0.50), "edges", (3, 7)),
        _sprite("yalda-masghati.png", 1, "orbit", (22, 31), (0.34, 0.64), (0, 0),
                (-9, 9), (0.30, 0.48), "corners", (3, 6)),
        _sprite("yalda-pinecone.png", 1, "wander", (20, 29), (0.32, 0.62), (-3, 3),
                (-12, 12), (0.28, 0.46), "all", (4, 8)),
    )),
    "nowruz": SeasonalEffectProfile((
        _sprite("sabzeh.svg", 2, "sway", (34, 46), (0.32, 0.58), (0, 0),
                (-7, 7), (0.43, 0.62), "corners", (2, 5)),
        _sprite("samanoo.svg", 1, "sway", (31, 42), (0.24, 0.48), (0, 0),
                (-6, 6), (0.40, 0.58), "edges", (2, 5)),
        _sprite("senjed.svg", 1, "wander", (28, 39), (0.34, 0.64), (-4, 4),
                (-9, 9), (0.40, 0.58), "edges", (4, 9)),
        _sprite("sir.svg", 1, "float", (27, 38), (0.32, 0.62), (0, 0),
                (-10, 10), (0.39, 0.57), "corners", (3, 7)),
        _sprite("sib.svg", 1, "orbit", (25, 36), (0.30, 0.58), (0, 0),
                (-11, 11), (0.42, 0.60), "edges", (4, 9)),
        _sprite("somagh.svg", 1, "twinkle", (28, 38), (0.28, 0.50), (0, 0),
                (-7, 7), (0.40, 0.57), "edges", (2, 6)),
        _sprite("vinegar.svg", 1, "float", (24, 35), (0.30, 0.56), (0, 0),
                (-8, 8), (0.38, 0.56), "corners", (2, 6)),
        _sprite("sonbol.svg", 2, "sway", (25, 38), (0.36, 0.66), (0, 0),
                (-8, 8), (0.36, 0.54), "edges", (3, 7)),
        _sprite("mirror.svg", 1, "twinkle", (25, 35), (0.45, 0.86), (0, 0),
                (-5, 5), (0.28, 0.48), "corners", (2, 5)),
        _sprite("candle.svg", 1, "float", (21, 31), (0.34, 0.68), (0, 0),
                (-6, 6), (0.36, 0.54), "edges", (2, 5)),
        _sprite("goldfish.svg", 1, "wander", (24, 36), (0.25, 0.48), (-6, 6),
                (-8, 8), (0.33, 0.50), "all", (6, 14)),
        _sprite("pistachio.svg", 5, "wander", (12, 18), (0.42, 0.82), (-5, 5),
                (-15, 15), (0.30, 0.48), "edges", (4, 8)),
        _sprite("sunflower-seed.svg", 6, "orbit", (8, 13), (0.46, 0.90), (-4, 4),
                (-20, 20), (0.25, 0.42), "all", (3, 8)),
        _sprite("blossom.svg", 7, "flutter", (14, 22), (0.50, 1.05), (-8, 8),
                (-34, 34), (0.30, 0.48), "all", (5, 11)),
    )),
    "pride-month": SeasonalEffectProfile((
        # The intersex-inclusive Progress Pride flag leads; a curated selection
        # of identity flags adds representation without overcrowding the scene.
        _sprite("pride-flag-intersex-inclusive-progress.svg", 3, "sway", (30, 42), (0.22, 0.42), (0, 0),
                (-5, 5), (0.36, 0.54), "corners", (2, 5)),
        _sprite("pride-flag-progress.svg", 2, "sway", (25, 36), (0.24, 0.46), (0, 0),
                (-6, 6), (0.32, 0.49), "edges", (3, 7)),
        _sprite("pride-flag-traditional.svg", 2, "float", (22, 32), (0.28, 0.52), (0, 0),
                (-8, 8), (0.30, 0.46), "edges", (3, 7)),
        _sprite("pride-flag-transgender.svg", 1, "float", (22, 31), (0.28, 0.50), (0, 0),
                (-7, 7), (0.32, 0.50), "edges", (3, 7)),
        _sprite("pride-flag-bisexual.svg", 1, "orbit", (22, 31), (0.30, 0.54), (0, 0),
                (-8, 8), (0.32, 0.50), "corners", (3, 6)),
        _sprite("pride-flag-lesbian.svg", 1, "sway", (22, 31), (0.28, 0.50), (0, 0),
                (-7, 7), (0.32, 0.50), "edges", (3, 7)),
        _sprite("pride-flag-nonbinary.svg", 1, "wander", (21, 30), (0.32, 0.60), (-3, 3),
                (-9, 9), (0.30, 0.48), "edges", (4, 8)),
        _sprite("pride-flag-pansexual.svg", 1, "orbit", (21, 30), (0.30, 0.52), (0, 0),
                (-8, 8), (0.30, 0.48), "corners", (3, 6)),
        _sprite("pride-flag-asexual.svg", 1, "twinkle", (21, 30), (0.34, 0.62), (0, 0),
                (-7, 7), (0.28, 0.46), "all", (2, 5)),
        _sprite("pride-flag-genderfluid.svg", 1, "sway", (21, 30), (0.28, 0.50), (0, 0),
                (-7, 7), (0.30, 0.48), "edges", (3, 7)),
        _sprite("rainbow-ribbon.svg", 5, "sway", (16, 25), (0.30, 0.60), (0, 0),
                (-12, 12), (0.26, 0.43), "edges", (5, 11)),
        _sprite("heart.svg", 7, "orbit", (13, 21), (0.36, 0.70), (0, 0),
                (-10, 10), (0.24, 0.42), "all", (4, 9)),
    )),
    "programmers-day": SeasonalEffectProfile((
        _sprite("code-token.svg", 9, "wander", (17, 29), (0.36, 0.76), (-6, 6),
                (-12, 12), (0.30, 0.49), "edges", (5, 10)),
        _sprite("sparkle.svg", 12, "twinkle", (12, 24), (0.48, 1.0), (0, 0),
                (-8, 8), (0.27, 0.48), "all", (2, 6)),
    )),
}


class SeasonalEffectsOverlay(QWidget):
    """Render a click-through layer that persists over every main app page."""

    FRAME_INTERVAL_MS = 40
    SVG_RENDER_SIZE = 128
    LIFETIME_SECONDS = (26.0, 36.0)
    FADE_IN_SECONDS = (3.2, 4.6)
    FADE_OUT_SECONDS = (3.4, 4.8)
    MOTION_PREFERENCE_POLL_MS = 750
    RESPAWN_GAP = 22.0
    POSITION_ATTEMPTS = 18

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

        # Keep checking the desktop motion preference even while the actual
        # particle timer is stopped for Reduce Motion. This lets users change
        # the OS setting without restarting TorProxy.
        self._motion_watch_timer = QTimer(self)
        self._motion_watch_timer.setInterval(self.MOTION_PREFERENCE_POLL_MS)
        self._motion_watch_timer.timeout.connect(self._sync_animation_state)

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
            self._motion_watch_timer.stop()
            self._animations_enabled = False
            self.hide()
            self.update()
            return

        profile = EVENT_PROFILES.get(event.key)
        if profile is None:
            logger.debug("No seasonal effect profile for %s.", event.key)
            self.set_event(None)
            return

        if self.current_event_key == event.key:
            # Applying the same event again must still refresh Reduce Motion.
            # The old early-return path skipped this and left the effect frozen
            # or running until the whole application was restarted.
            self._sync_animation_state()
            if not self._motion_watch_timer.isActive():
                self._motion_watch_timer.start()
            self.show()
            self.raise_()
            return

        self._event = event
        self._profile = profile
        self._rng = random.Random(f"{event.key}:{time.time_ns()}")
        self._load_assets(profile.assets)
        try:
            self._animations_enabled = bool(system_animations_enabled_live())
        except (AttributeError, RuntimeError, TypeError, ValueError):
            logger.debug("Could not read the animation preference.", exc_info=True)
            self._animations_enabled = False

        parent = self.parentWidget()
        if parent is not None:
            self.setGeometry(parent.rect())
        self._reset_particles()

        self.show()
        self.raise_()
        self._last_tick = time.monotonic()
        self._sync_animation_state()
        self._motion_watch_timer.start()
        self.update()

    def _sync_animation_state(self) -> None:
        """Start or stop motion as soon as the desktop preference changes."""
        if self._event is None:
            self._motion_watch_timer.stop()
            self._timer.stop()
            self._animations_enabled = False
            return
        try:
            enabled = bool(system_animations_enabled_live())
        except (AttributeError, RuntimeError, TypeError, ValueError):
            logger.debug("Could not refresh the animation preference.", exc_info=True)
            enabled = False

        self._animations_enabled = enabled
        if enabled:
            if not self._timer.isActive():
                self._last_tick = time.monotonic()
                self._timer.start()
        elif self._timer.isActive():
            self._timer.stop()
        self.update()

    def _load_assets(self, names: tuple[str, ...]) -> None:
        for name in names:
            if name in self._pixmaps:
                continue
            path = resource_path(f"assets/seasonal/{name}")
            if name.lower().endswith(".svg"):
                renderer = QSvgRenderer(path)
                if not renderer.isValid():
                    logger.warning("Seasonal SVG asset could not be loaded: %s", path)
                    continue
                pixmap = QPixmap(self.SVG_RENDER_SIZE, self.SVG_RENDER_SIZE)
                pixmap.fill(Qt.GlobalColor.transparent)
                painter = QPainter(pixmap)
                renderer.render(painter)
                painter.end()
            elif name.lower().endswith((".png", ".webp", ".jpg", ".jpeg")):
                source = QPixmap(path)
                if source.isNull():
                    logger.warning("Seasonal raster asset could not be loaded: %s", path)
                    continue
                scaled = source.scaled(
                    self.SVG_RENDER_SIZE,
                    self.SVG_RENDER_SIZE,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                pixmap = QPixmap(self.SVG_RENDER_SIZE, self.SVG_RENDER_SIZE)
                pixmap.fill(Qt.GlobalColor.transparent)
                painter = QPainter(pixmap)
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
                x = (self.SVG_RENDER_SIZE - scaled.width()) / 2.0
                y = (self.SVG_RENDER_SIZE - scaled.height()) / 2.0
                painter.drawPixmap(round(x), round(y), scaled)
                painter.end()
            else:
                logger.warning("Unsupported seasonal asset format: %s", path)
                continue

            if not pixmap.isNull():
                self._pixmaps[name] = pixmap

    def _sample_position(
        self,
        placement: str,
        width: float,
        height: float,
    ) -> tuple[float, float]:
        """Sample within a broad zone; 'all' covers the entire content canvas."""
        margin_x = max(12.0, width * 0.045)
        margin_y = max(12.0, height * 0.055)

        if placement == "corners":
            left = self._rng.random() < 0.5
            top = self._rng.random() < 0.5
            x = (
                self._rng.uniform(margin_x, width * 0.22)
                if left else self._rng.uniform(width * 0.78, width - margin_x)
            )
            y = (
                self._rng.uniform(margin_y, height * 0.24)
                if top else self._rng.uniform(height * 0.76, height - margin_y)
            )
            return x, y

        if placement == "edges":
            edge = self._rng.randrange(4)
            if edge == 0:  # top
                return self._rng.uniform(margin_x, width - margin_x), self._rng.uniform(
                    margin_y, height * 0.12
                )
            if edge == 1:  # bottom
                return self._rng.uniform(margin_x, width - margin_x), self._rng.uniform(
                    height * 0.88, height - margin_y
                )
            if edge == 2:  # left
                return self._rng.uniform(margin_x, width * 0.12), self._rng.uniform(
                    margin_y, height - margin_y
                )
            return self._rng.uniform(width * 0.88, width - margin_x), self._rng.uniform(
                margin_y, height - margin_y
            )

        if placement == "interior":
            return (
                self._rng.uniform(width * 0.18, width * 0.82),
                self._rng.uniform(height * 0.18, height * 0.82),
            )
        return (
            self._rng.uniform(margin_x, width - margin_x),
            self._rng.uniform(margin_y, height - margin_y),
        )

    def _position_for(
        self,
        placement: str,
        width: float,
        height: float,
        size: float,
        occupied: list[tuple[float, float, float]],
    ) -> tuple[float, float]:
        """Choose the best of several random samples to avoid visible clusters."""
        best_position = self._sample_position(placement, width, height)
        best_score = -1.0
        for _ in range(self.POSITION_ATTEMPTS):
            x, y = self._sample_position(placement, width, height)
            if not occupied:
                return x, y
            nearest = min(
                math.hypot(x - other_x, y - other_y)
                / max(30.0, (size + other_size) * 0.5 + self.RESPAWN_GAP)
                for other_x, other_y, other_size in occupied
            )
            if nearest > best_score:
                best_score = nearest
                best_position = (x, y)
            if nearest >= 1.0:
                return x, y
        return best_position

    def _choose_spec(self, previous_asset: str | None = None) -> SeasonalSpriteSpec | None:
        if self._profile is None:
            return None
        available = [
            spec for spec in self._profile.sprites
            if spec.asset in self._pixmaps
        ]
        if not available:
            return None
        alternatives = [spec for spec in available if spec.asset != previous_asset]
        if alternatives:
            available = alternatives
        weights = [max(1, spec.count) for spec in available]
        return self._rng.choices(available, weights=weights, k=1)[0]

    def _create_particle(
        self,
        spec: SeasonalSpriteSpec,
        width: float,
        height: float,
        occupied: list[tuple[float, float, float]] | None = None,
        *,
        initial_age: float = 0.0,
    ) -> _Particle:
        occupied = occupied or []
        size = self._rng.uniform(*spec.size_range)
        x, y = self._position_for(
            spec.placement, width, height, size, occupied
        )
        if spec.motion == "fall":
            # Falling objects enter from above, while startup snow is staggered
            # over the visible canvas so the first frame does not look empty.
            if initial_age > 0:
                y = self._rng.uniform(-height * 0.12, height * 0.94)
            else:
                y = -size - self._rng.uniform(0.0, height * 0.10)
            x = self._rng.uniform(size, max(size + 1.0, width - size))

        lifetime = self._rng.uniform(*self.LIFETIME_SECONDS)
        age = min(max(0.0, initial_age), lifetime - 0.01)
        opacity = self._rng.uniform(*spec.opacity_range)
        rotation = self._rng.uniform(0.0, 360.0)
        phase_speed = self._rng.uniform(0.45, 1.25)
        if spec.motion == "fall":
            phase_speed = self._rng.uniform(0.6, 1.4)

        particle = _Particle(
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
            opacity=0.0,
            base_opacity=opacity,
            phase=self._rng.uniform(0.0, math.tau),
            phase_speed=phase_speed,
            sway=self._rng.uniform(*spec.sway_range),
            age=age,
            lifetime=lifetime,
            fade_in=self._rng.uniform(*self.FADE_IN_SECONDS),
            fade_out=self._rng.uniform(*self.FADE_OUT_SECONDS),
            flutter_distance=self._rng.uniform(28.0, 90.0),
        )
        # Every spawn, including respawns, begins with the same calculated
        # eased opacity. Never draw the new sprite once at full alpha first.
        particle.opacity = self._particle_opacity(particle)
        return particle

    @staticmethod
    def _ease_smooth(value: float) -> float:
        """Cubic smoothstep with zero velocity at both ends."""
        value = max(0.0, min(1.0, value))
        return value * value * (3.0 - 2.0 * value)

    @classmethod
    def _particle_opacity(cls, particle: _Particle, motion_pulse: float = 1.0) -> float:
        fade_in = cls._ease_smooth(particle.age / max(0.1, particle.fade_in))
        remaining = max(0.0, particle.lifetime - particle.age)
        fade_out = cls._ease_smooth(remaining / max(0.1, particle.fade_out))
        return particle.base_opacity * fade_in * fade_out * motion_pulse

    def _reset_particles(self) -> None:
        profile = self._profile
        if profile is None:
            self._particles = []
            return

        width = max(1.0, float(self.width()))
        height = max(1.0, float(self.height()))
        area_scale = min(1.22, max(0.72, math.sqrt((width * height) / (1080.0 * 650.0))))
        self._particles = []
        occupied: list[tuple[float, float, float]] = []

        for spec in profile.sprites:
            if spec.asset not in self._pixmaps:
                continue
            count = max(1, int(round(spec.count * area_scale)))
            for _ in range(count):
                # Startup composition is staggered only across the entrance
                # window, never across most of the 30-second lifetime. This
                # prevents sprites from spawning already at their fade-out.
                initial_age = self._rng.uniform(0.35, 1.8) if self._animations_enabled else 0.8
                particle = self._create_particle(
                    spec, width, height, occupied, initial_age=initial_age
                )
                if not self._animations_enabled:
                    # Reduced motion uses a composed still frame, not invisible
                    # zero-age sprites whose animation timer is intentionally off.
                    particle.age = particle.fade_in
                    particle.opacity = self._particle_opacity(particle)
                self._particles.append(particle)
                occupied.append((particle.x, particle.y, particle.size))

    def _respawn_particle(
        self,
        index: int,
        old_particle: _Particle,
        width: float,
        height: float,
    ) -> None:
        occupied = [
            (other.x, other.y, other.size)
            for other_index, other in enumerate(self._particles)
            if other_index != index
        ]
        spec = self._choose_spec(old_particle.asset)
        if spec is None:
            return
        self._particles[index] = self._create_particle(
            spec,
            width,
            height,
            occupied,
        )

    def _advance(self) -> None:
        if self._profile is None or not self._particles:
            self._timer.stop()
            return

        now = time.monotonic()
        delta = min(0.09, max(0.008, now - self._last_tick))
        self._last_tick = now
        width = max(1.0, float(self.width()))
        height = max(1.0, float(self.height()))

        for index, particle in enumerate(tuple(self._particles)):
            particle.age += delta
            if particle.age >= particle.lifetime:
                self._respawn_particle(index, particle, width, height)
                continue

            particle.phase += delta * particle.phase_speed
            motion_pulse = 1.0

            if particle.motion == "fall":
                particle.y += particle.speed * delta
                particle.x += (
                    particle.drift + math.sin(particle.phase + particle.y * 0.012) * 7.0
                ) * delta
                particle.rotation = (particle.rotation + particle.spin * delta) % 360.0
                if particle.y > height + particle.size:
                    particle.y = -particle.size - self._rng.uniform(0.0, 70.0)
                    particle.x = self._rng.uniform(particle.size, max(particle.size + 1, width - particle.size))
                    particle.speed = self._rng.uniform(*particle.speed_range)
                    particle.drift = self._rng.uniform(*particle.drift_range)

            elif particle.motion == "sway":
                particle.x = particle.base_x + math.sin(particle.phase) * particle.sway
                particle.y = particle.base_y + math.cos(particle.phase * 0.72) * particle.sway * 0.28
                particle.rotation = (
                    particle.base_rotation + math.sin(particle.phase * 0.78) * particle.spin
                )

            elif particle.motion == "float":
                particle.x = particle.base_x + math.sin(particle.phase) * particle.sway
                particle.y = particle.base_y + math.cos(particle.phase * 0.83) * particle.sway * 0.72
                particle.rotation = (
                    particle.base_rotation + math.sin(particle.phase * 0.65) * particle.spin
                )

            elif particle.motion == "twinkle":
                particle.x = particle.base_x + math.sin(particle.phase * 0.52) * particle.sway * 0.38
                particle.y = particle.base_y + math.cos(particle.phase * 0.63) * particle.sway * 0.30
                particle.rotation = (
                    particle.base_rotation + math.sin(particle.phase * 0.72) * particle.spin
                )
                motion_pulse = 0.42 + 0.58 * (0.5 + 0.5 * math.sin(particle.phase * 2.0))

            elif particle.motion == "wander":
                particle.x = (
                    particle.base_x
                    + math.sin(particle.phase * 0.71) * particle.sway
                    + math.sin(particle.phase * 0.29) * particle.drift * 2.0
                )
                particle.y = (
                    particle.base_y
                    + math.cos(particle.phase * 0.53) * particle.sway * 0.76
                    + math.sin(particle.phase * 0.37) * particle.drift
                )
                particle.rotation = (
                    particle.base_rotation + math.sin(particle.phase * 0.61) * particle.spin
                )

            elif particle.motion == "orbit":
                radius_x = particle.sway
                radius_y = max(2.0, particle.sway * 0.68)
                particle.x = particle.base_x + math.cos(particle.phase) * radius_x
                particle.y = particle.base_y + math.sin(particle.phase) * radius_y
                particle.rotation = (
                    particle.base_rotation + math.sin(particle.phase) * particle.spin
                )

            elif particle.motion == "flutter":
                progress = min(1.0, particle.age / particle.lifetime)
                particle.x = (
                    particle.base_x
                    + math.sin(particle.phase * 1.35) * particle.sway
                    + math.sin(particle.phase * 0.42) * particle.drift * 2.0
                )
                particle.y = (
                    particle.base_y
                    + progress * particle.flutter_distance
                    + math.cos(particle.phase * 0.85) * particle.sway * 0.52
                )
                particle.rotation = (
                    particle.base_rotation + math.sin(particle.phase * 1.3) * particle.spin
                )
                motion_pulse = 0.84 + 0.16 * (0.5 + 0.5 * math.sin(particle.phase * 1.8))

            particle.x = max(-particle.size, min(width + particle.size, particle.x))
            particle.y = max(-particle.size, min(height + particle.size, particle.y))
            particle.opacity = self._particle_opacity(particle, motion_pulse)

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
            if pixmap is None or pixmap.isNull() or particle.opacity <= 0.005:
                continue
            # A very small eased scale-in complements the opacity transition;
            # it avoids the "blink" impression without making icons pop/bounce.
            entrance = self._ease_smooth(
                min(1.0, particle.age / max(0.1, particle.fade_in))
            )
            visual_size = particle.size * (0.94 + 0.06 * entrance)
            half = visual_size / 2.0
            painter.save()
            painter.setOpacity(particle.opacity)
            painter.translate(particle.x, particle.y)
            painter.rotate(particle.rotation)
            painter.drawPixmap(
                QRectF(-half, -half, visual_size, visual_size),
                pixmap,
                QRectF(pixmap.rect()),
            )
            painter.restore()
        painter.end()
