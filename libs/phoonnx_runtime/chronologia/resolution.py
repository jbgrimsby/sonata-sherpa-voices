"""Temporal granularity enumeration.

``DateTimeResolution`` names the granularity ("width") of a temporal
reference: a day, a week, a month, a year, a decade, a century, a
millennium, a count backwards from the before-present epoch, or — for
deep time — a geological epoch, period, era or eon.

In chronologia the resolution is *derived*, never asserted: a
:class:`~chronologia.astrodate.DateSpan` computes its own resolution from
the width of its half-open interval. This enum is the vocabulary that
derivation reports.

Provenance: extracted verbatim (enum members and their integer values
unchanged) from ``ovos_date_parser.ranges``. Only the closed set of
members needed by the reckoning core is vendored here; the surrounding
range/season utilities of that module deliberately stay behind, as they
carry parser-only dependencies.
"""
from enum import Enum


class DateTimeResolution(Enum):
    """Granularity of a temporal reference.

    ``UNIT`` counts from the start of the calendar (ordinal 1 = year 1);
    ``UNIT_OF_SCOPE`` counts inside the scope containing the reference
    date; ``BEFORE_PRESENT_UNIT`` counts backwards from the before-present
    reference epoch (January 1st 1950, as in radiocarbon dating).

    Not every member is *emitted* by :attr:`DateSpan.resolution`. Width
    derivation reports only the plain magnitude tiers -- ``DAY``, ``WEEK``,
    ``MONTH``, ``YEAR``, ``DECADE``, ``CENTURY``, ``MILLENNIUM`` and the
    deep-time tiers (``PERIOD_GEOLOGICAL`` .. ``EON``) -- because a bare width
    cannot tell a calendar-aligned week from an arbitrary seven-day span. The
    compound ``UNIT_OF_SCOPE`` and ``BEFORE_PRESENT_UNIT`` members are a
    *classification and input vocabulary*: callers pass them in to compute a
    scoped or before-present range (see
    :mod:`chronologia.extract.ranges`), and scoped-ordinal resolution names
    them explicitly. They are a legitimate part of the public enum, just not
    values ``DateSpan.resolution`` derives from width alone.
    """
    DAY = 0
    DAY_OF_MONTH = 1
    DAY_OF_YEAR = 2
    DAY_OF_DECADE = 3
    DAY_OF_CENTURY = 4
    DAY_OF_MILLENNIUM = 5

    WEEK = 6
    WEEK_OF_MONTH = 7
    WEEK_OF_YEAR = 8
    WEEK_OF_DECADE = 9
    WEEK_OF_CENTURY = 10
    WEEK_OF_MILLENNIUM = 11

    MONTH = 12
    MONTH_OF_YEAR = 13
    MONTH_OF_DECADE = 14
    MONTH_OF_CENTURY = 15
    MONTH_OF_MILLENNIUM = 16

    YEAR = 17
    YEAR_OF_DECADE = 18
    YEAR_OF_CENTURY = 19
    YEAR_OF_MILLENNIUM = 20

    DECADE = 21
    DECADE_OF_CENTURY = 22
    DECADE_OF_MILLENNIUM = 23

    CENTURY = 24
    CENTURY_OF_MILLENNIUM = 25

    MILLENNIUM = 26

    BEFORE_PRESENT_DAY = 27
    BEFORE_PRESENT_WEEK = 28
    BEFORE_PRESENT_MONTH = 29
    BEFORE_PRESENT_YEAR = 30
    BEFORE_PRESENT_DECADE = 31
    BEFORE_PRESENT_CENTURY = 32
    BEFORE_PRESENT_MILLENNIUM = 33

    # -- deep-time (geological) tiers, above MILLENNIUM -------------------
    # Widths large enough that a ``timedelta`` overflows; a
    # :class:`~chronologia.astrodate.DateSpan` over a geological interval
    # derives one of these from its width.  Thresholds are chosen to sit near
    # the *order of magnitude* of the like-named divisions of the ICS
    # geologic time scale rather than to reproduce any single boundary (those
    # are irregular and revised): a geological *epoch* is Ma-scale
    # (Holocene .. Pleistocene span 10^4..10^7 yr), a *period* 10^7..10^8 yr
    # (the Jurassic is ~56 Myr), an *era* 10^8..~5x10^8 yr (the Mesozoic is
    # ~186 Myr), and an *eon* the largest division, ~5x10^8 yr and up (the
    # Phanerozoic is ~539 Myr).  Appended (never renumbered) so existing
    # members keep their integer values.
    EPOCH_GEOLOGICAL = 34
    PERIOD_GEOLOGICAL = 35
    ERA_GEOLOGICAL = 36
    EON = 37
