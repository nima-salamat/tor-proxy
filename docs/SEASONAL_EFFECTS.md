# Seasonal decorations

TorProxy renders locally bundled original SVG artwork in a transparent,
click-through overlay attached to the shared main page stack. The effect area
covers the content region across every main page and excludes the top
navigation and window chrome. Page navigation does not reset the effect.
The selected style is stored in the user's configuration and is restored
when the application starts. **Automatic calendar** resolves the event from
the local date; a manually selected event overrides the calendar until changed.

The particle engine supports separate movement styles instead of making every
sprite fall:

- **Fall:** snowflakes descend with gentle wind and rotation; Nowruz blossom
  petals drift down.
- **Sway:** pomegranates, watermelon slices, sabzeh, samanu, senjed and flowers
  oscillate gently around their own positions.
- **Float:** pistachios, sunflower seeds, fish and decorative elements drift
  slightly without falling through the whole screen.
- **Twinkle:** stars, pomegranate arils and reflective details pulse in place.

## Event artwork

- **Christmas:** detailed snowflakes and faceted stars.
- **Yalda:** a crowned pomegranate, layered watermelon wedge with seeds,
  ruby pomegranate arils, pistachios and striped sunflower seeds.
- **Nowruz:** all seven Haft-Seen symbols have individual assets: sabzeh,
  samanu, senjed, garlic (seer), apple (seeb), sumac (somagh), and vinegar
  (serkeh). The composition also includes a mirror, candle, goldfish,
  hyacinth, blossom petals, pistachios and sunflower seeds.
- **Pride Month:** rainbow ribbons and hearts.
- **Programmer's Day:** code tokens and sparkles.

The effect layer is non-interactive, and reduced-motion preferences leave a
static composition while stopping the animation timer. The PyInstaller spec
collects every SVG in `assets/seasonal`, so the artwork is included in
portable builds.
