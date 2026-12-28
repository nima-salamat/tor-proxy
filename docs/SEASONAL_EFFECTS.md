# Seasonal decorations

TorProxy renders locally bundled SVG and raster artwork in a transparent,
click-through overlay attached to the shared main page stack. The effect area
covers the content region across every main page and excludes the top
navigation and window chrome. Page navigation does not reset the effect.
The selected style is stored in the user's configuration and is restored
when the application starts. **Automatic calendar** resolves the event from
the local date; a manually selected event overrides the calendar until changed.

## Motion and replacement lifecycle

Every individual decoration has its own randomized lifecycle of approximately
26–36 seconds. Its opacity fades in after appearing, it moves independently,
then it fades out near the end of its life. The engine replaces it at a newly
sampled position with a different asset from the current celebration whenever
another asset is available. Lifetimes are staggered so the whole composition
never disappears and respawns at once. New positions are sampled across the
content surface, with a soft spacing preference to avoid piles of icons.

The motion engine uses distinct movement styles:

- **Fall:** snowflakes descend with gentle wind and rotation.
- **Flutter:** Nowruz petals drift downward slowly while changing direction and
  rotating like loose flower petals.
- **Sway:** pomegranates, sabzeh, samanu, hyacinths and ribbons gently swing
  around their own positions.
- **Float / wander:** pistachios, sunflower seeds, fish, hearts and code tokens
  meander in small, smooth paths.
- **Orbit:** fruit slices and small decorative elements follow loose elliptical
  paths around their spawn points.
- **Twinkle:** stars, pomegranate arils, sumac and reflective details pulse.

## Event artwork

- **Christmas:** falling snow and faceted stars, accompanied by a downloaded
  CC0 illustration scene, candy canes, a wreath, holly, a snowman, a penguin,
  decorated tree, snowy pine and sled.
- **Yalda:** a rounded pomegranate with its characteristic crown, a layered
  watermelon wedge with seeds, ruby pomegranate arils, pistachios and striped
  sunflower seeds.
- **Nowruz:** all seven Haft-Seen symbols have individual assets: sabzeh,
  samanu, senjed, garlic (seer), apple (seeb), sumac (somagh), and vinegar
  (serkeh). The composition also includes a mirror, candle, goldfish,
  hyacinth, blossom petals, pistachios and sunflower seeds.
- **Pride Month:** the intersex-inclusive Progress Pride flag, Progress Pride
  and traditional rainbow flags, joined by transgender, bisexual, lesbian,
  nonbinary, pansexual, asexual and genderfluid flags, with subtle ribbon and
  heart accents.
- **Programmer's Day:** code tokens and sparkles.

The Christmas decorations and card artwork are sourced from
[CaptExcellent/kits-library-assets](https://github.com/CaptExcellent/kits-library-assets),
from its Winter kit. The original illustrations are dedicated to the public
domain under CC0 1.0; the license is included as
`assets/seasonal/kitbitz-CC0-LICENSE.md`.

The Pride flag SVGs are sourced from
[Yellow-Dog-Man/PrideFlags](https://github.com/Yellow-Dog-Man/PrideFlags)
and distributed under CC0 1.0 Universal. The complete CC0 license is included as
`assets/seasonal/prideflags-CC0-LICENSE.md`.

The effect layer is non-interactive. A lightweight watcher observes the
desktop Reduce Motion preference while an event is active, so turning desktop
animations on or off takes effect without restarting TorProxy. The watcher
retains the last known preference during background refreshes to avoid
periodic stop/start flicker.

Sprite entrance and exit use eased opacity curves and a subtle scale transition.
Newly spawned sprites start with their computed fade-in opacity on their first
frame, rather than flashing at full opacity before the next animation tick.
Reduced-motion preferences leave a fully composed static scene and stop the
particle animation timer. The PyInstaller spec collects SVG, PNG, JPG, JPEG and WebP files in
`assets/seasonal`, as well as third-party notices and separate artwork license
texts, so the artwork and its licensing information are included in portable
builds.
