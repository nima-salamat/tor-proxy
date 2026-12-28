# Seasonal celebrations

TorProxy has a small, date-driven celebration layer in
src/ui_/window/celebrations.py. It is presentation-only: it does not start
network work, change proxy settings, alter Tor circuits, or touch firewall state.

## Calendar

| Occasion | Active window |
| --- | --- |
| Yalda Night | December 20–21 |
| Christmas | December 24–26 |
| Nowruz | March 20–23 |
| Pride Month | June 1–30 |
| Programmer's Day | The 256th day of each year |

The Yalda and Nowruz windows intentionally cover adjacent Gregorian dates to
accommodate Solar Hijri calendar boundaries. Programmer's Day is calculated
from the ordinal day, so it falls on September 13 in common years and
September 12 in leap years.

## Behavior

When an occasion is active, TorProxy shows a small, dismissible animated card
over the Home surface. The card uses event-specific colors and bilingual
English/Persian copy. It auto-dismisses, can be closed immediately, and is
announced at most once per event per calendar year using per-user QSettings.
A lightweight hourly check also handles an app that remains open across a
calendar boundary. Reduced-motion preferences disable the entry/exit animation.

## Adding an occasion

Add a CelebrationEvent to EVENTS with a stable key, English and Persian
copy, a small emoji, and its visual colors. Use month, start_day, and
end_day for a Gregorian date range, or ordinal_day for an ordinal date.
Add a date-boundary test in tests/test_celebrations.py. No networking or
Tor lifecycle code should be added to this module.
