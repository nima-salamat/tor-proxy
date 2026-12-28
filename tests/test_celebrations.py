from datetime import date

import pytest

from ui_.window.celebrations import celebration_for_date


@pytest.mark.parametrize(
    ("day", "event_key"),
    [
        (date(2026, 12, 20), "yalda-night"),
        (date(2026, 12, 21), "yalda-night"),
        (date(2026, 12, 24), "christmas"),
        (date(2026, 12, 26), "christmas"),
        (date(2027, 3, 20), "nowruz"),
        (date(2027, 3, 23), "nowruz"),
        (date(2027, 6, 1), "pride-month"),
        (date(2027, 6, 30), "pride-month"),
    ],
)
def test_supported_event_date_ranges(day, event_key):
    event = celebration_for_date(day)
    assert event is not None
    assert event.key == event_key


@pytest.mark.parametrize(
    "day",
    [
        date(2026, 12, 19),
        date(2026, 12, 22),
        date(2026, 12, 27),
        date(2027, 3, 19),
        date(2027, 3, 24),
        date(2027, 5, 31),
        date(2027, 7, 1),
    ],
)
def test_dates_outside_event_windows_are_not_celebrations(day):
    assert celebration_for_date(day) is None


def test_programmers_day_uses_the_256th_ordinal_day_in_common_years():
    assert celebration_for_date(date(2025, 9, 13)).key == "programmers-day"
    assert celebration_for_date(date(2025, 9, 12)) is None


def test_programmers_day_uses_the_256th_ordinal_day_in_leap_years():
    assert celebration_for_date(date(2024, 9, 12)).key == "programmers-day"
    assert celebration_for_date(date(2024, 9, 13)) is None


def test_event_copy_has_persian_and_english_variants():
    event = celebration_for_date(date(2026, 12, 21))
    assert event.localized_copy("en")[0] == "Happy Yalda Night"
    assert event.localized_copy("fa")[0] == "شب یلدا مبارک"
