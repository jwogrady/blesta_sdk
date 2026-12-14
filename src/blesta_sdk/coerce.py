# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 John W. O'Grady
"""Coerce Blesta's loosely typed response values into plain Python types.

Blesta's API is loosely typed on the wire because it is PHP serialising PHP
values to JSON:

* a list of records arrives as a JSON **object** keyed by index whenever the
  underlying PHP array is associative (``{"0": {...}, "1": {...}}``), and as a
  JSON array otherwise, for the same endpoint;
* numbers arrive as **strings**: ``"1234.5600"`` from the JSON API (MySQL
  ``DECIMAL`` columns are returned as strings by PDO) and ``"$1,234.56"`` in
  report CSVs (formatted for people, not machines);
* ids arrive as strings (``"42"``);
* "no date" arrives as ``"0000-00-00 00:00:00"`` (MySQL's zero date for an
  unset ``DATETIME``) rather than ``null``.

Every one of these has to be handled at the edge or it becomes a wrong number
three layers up. The helpers here never raise on bad input: they return a
neutral value (``[]``, ``0.0``, *default*, ``None``) so a single odd record
cannot abort a whole extraction.

The contract is the behaviour documented on each function, quirks included,
and ``tests/test_coerce.py`` pins it. Some quirks follow from the simple rules
above and are kept on purpose, so that a caller that moves its own coercion
onto these helpers sees the same results, and a figure it already reports does
not change.

Usage::

    from blesta_sdk.coerce import as_float, as_list, blesta_date

    for invoice in as_list(response.data):
        total = as_float(invoice["total"])
        closed = blesta_date(invoice["date_closed"])  # None while open
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

__all__ = [
    "as_float",
    "as_int",
    "as_list",
    "blesta_date",
    "days_between",
    "month_key",
    "year_key",
]

# MySQL's zero date, which Blesta emits for an unset DATETIME instead of null.
# Matched with ``startswith`` rather than equality because the time portion
# varies (``0000-00-00``, ``0000-00-00 00:00:00``).
_NULL_DATE_PREFIX = "0000"

# Everything that cannot be part of a plain decimal number: currency symbols,
# thousands separators, spaces, letters.
_NON_NUMERIC = re.compile(r"[^0-9.\-]")

# What is left of a value with no digits in it; parsed as 0.0, not an error.
_EMPTY_NUMBERS = ("", "-", ".", "-.")


def as_list(data: Any) -> list[Any]:
    """Normalise a Blesta collection to a list.

    PHP has one array type. When it is associative (or a numerically indexed
    array with gaps), ``json_encode`` writes a JSON object keyed by index, so
    the same endpoint returns ``{"0": {...}, "1": {...}}`` or
    ``[{...}, {...}]`` depending on the records. Callers must not care which.

    * ``dict`` → its values, in the order received (keys are not sorted);
    * ``None`` → ``[]``;
    * ``list`` → returned as is (the same object, not a copy);
    * anything else, including a ``tuple`` or a single record → wrapped in a
      one-item list.

    :param data: A decoded Blesta collection, typically ``response.data``.
    :return: The records as a list.
    """
    if isinstance(data, dict):
        return list(data.values())
    if data is None:
        return []
    if isinstance(data, list):
        return data
    return [data]


def as_float(value: Any) -> float:
    """Parse a Blesta money or number field, which may be a formatted string.

    The JSON API carries ``DECIMAL`` columns as strings such as
    ``"1234.5600"``; report CSVs carry them formatted, as ``"$1,234.56"``.
    Rather than trusting either shape, everything that is not a digit, ``.`` or
    ``-`` is stripped and the rest parsed.

    * ``int`` / ``float`` → ``float(value)``;
    * ``bool`` → ``0.0``: ``True`` is an ``int`` in Python, but a flag is not an
      amount, so it goes through the string path (``"True"`` → ``""``);
    * ``None``, ``""``, ``"-"``, ``"."``, ``"n/a"`` and anything else that
      does not parse (``"1.2.3"``) → ``0.0``.

    Known consequences of the stripping, kept for compatibility: accounting
    negatives lose their sign (``"(50.00)"`` → ``50.0``) and exponents lose
    their ``e`` (``"1e3"`` → ``13.0``). Blesta does not emit either.

    :param value: The raw field value.
    :return: The number, or ``0.0`` when there is none.
    """
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    try:
        cleaned = _NON_NUMERIC.sub("", str(value if value is not None else ""))
        return float(cleaned) if cleaned not in _EMPTY_NUMBERS else 0.0
    except (TypeError, ValueError):
        return 0.0


def as_int(value: Any, default: int = 0) -> int:
    """Parse a Blesta integer id, which arrives as a string.

    Surrounding whitespace is ignored. The value must be a whole number as
    written: ``"42.0"``, ``3.9`` and ``True`` all return *default* (they are
    parsed via ``int(str(value))``), so a float or flag is never silently
    truncated into an id.

    :param value: The raw field value.
    :param default: Returned when *value* is not an integer.
    :return: The integer, or *default*.
    """
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def blesta_date(value: Any) -> date | None:
    """Parse a Blesta date or datetime, returning ``None`` for its null sentinel.

    Blesta writes MySQL's zero date, ``"0000-00-00 00:00:00"``, for an unset
    ``DATETIME``. Parsed naively that raises; treated as a real date it becomes
    year zero and every tenure calculation involving it is nonsense.

    Only the first ten characters (``YYYY-MM-DD``) are read, so
    ``"2025-04-01"``, ``"2025-04-01 09:30:00"`` and ``"2025-04-01T09:30:00Z"``
    all give ``date(2025, 4, 1)``; the time and any timezone are dropped.
    ``date`` and ``datetime`` objects work too, via ``str()``.

    Returning ``None`` rather than raising is deliberate: an unset
    ``date_canceled`` is the normal state of a live service, not an error.
    ``None``, ``""``, the zero date, and anything unparseable (``"not a
    date"``, ``"2025-02-30"``) all return ``None``.

    :param value: The raw field value.
    :return: The calendar date, or ``None``.
    """
    text = str(value or "").strip()
    if not text or text.startswith(_NULL_DATE_PREFIX):
        return None
    try:
        return datetime.strptime(text[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def days_between(start: Any, end: Any) -> int | None:
    """Whole days from *start* to *end*, or ``None`` if either is unparseable.

    Both values go through :func:`blesta_date`, so a live service with an
    unset end date gives ``None`` rather than an error. Reversed dates give a
    negative number: bad data is surfaced, not absorbed.

    :param start: The earlier date, as Blesta sends it.
    :param end: The later date, as Blesta sends it.
    :return: ``(end - start).days``, or ``None``.
    """
    a, b = blesta_date(start), blesta_date(end)
    if a is None or b is None:
        return None
    return (b - a).days


def month_key(value: Any) -> str | None:
    """``YYYY-MM`` for a Blesta date, or ``None``, for grouping by month.

    :param value: The raw field value, parsed by :func:`blesta_date`.
    :return: For example ``"2025-04"``, or ``None``.
    """
    parsed = blesta_date(value)
    return parsed.strftime("%Y-%m") if parsed else None


def year_key(value: Any) -> str | None:
    """``YYYY`` for a Blesta date, or ``None``, for grouping by year.

    :param value: The raw field value, parsed by :func:`blesta_date`.
    :return: For example ``"2025"``, or ``None``.
    """
    parsed = blesta_date(value)
    return parsed.strftime("%Y") if parsed else None
