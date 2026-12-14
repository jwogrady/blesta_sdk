# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 John W. O'Grady
"""Tests for blesta_sdk.coerce (issue #128).

The first block of each section mirrors blare's ``tests/test_util.py`` case for
case, so blare can delegate to this module without any number changing. The
rest pins edge cases that blare's tests do not cover.
"""

from __future__ import annotations

import math
from datetime import date, datetime

import pytest

import blesta_sdk
from blesta_sdk import coerce
from blesta_sdk.coerce import (
    as_float,
    as_int,
    as_list,
    blesta_date,
    days_between,
    month_key,
    year_key,
)

NULL_DATE = "0000-00-00 00:00:00"


# ---------------------------------------------------------------------------
# Public surface
# ---------------------------------------------------------------------------


def test_module_is_public_but_not_re_exported_at_root():
    """The root ``__all__`` holds clients and exceptions only; helpers stay in
    their own module so generic names like ``as_list`` don't crowd it."""
    assert "coerce" not in blesta_sdk.__all__
    assert "as_list" not in blesta_sdk.__all__


def test_module_all_lists_every_helper():
    assert sorted(coerce.__all__) == [
        "as_float",
        "as_int",
        "as_list",
        "blesta_date",
        "days_between",
        "month_key",
        "year_key",
    ]


# ---------------------------------------------------------------------------
# as_list
# ---------------------------------------------------------------------------


def test_as_list_php_associative_array_arrives_as_an_object():
    assert as_list({"0": {"id": 1}, "1": {"id": 2}}) == [{"id": 1}, {"id": 2}]


def test_as_list_list_passes_through():
    assert as_list([{"id": 1}]) == [{"id": 1}]


def test_as_list_none_is_empty():
    assert as_list(None) == []


def test_as_list_scalar_is_wrapped():
    assert as_list("x") == ["x"]


def test_as_list_dict_keeps_received_order_not_key_order():
    assert as_list({"1": "b", "0": "a", "10": "c"}) == ["b", "a", "c"]


def test_as_list_empty_dict_and_list():
    assert as_list({}) == []
    assert as_list([]) == []


def test_as_list_returns_the_same_list_object():
    data = [1, 2]
    assert as_list(data) is data


@pytest.mark.parametrize("value", [0, 1.5, False, (1, 2), {"a"}])
def test_as_list_other_values_are_wrapped(value):
    assert as_list(value) == [value]


# ---------------------------------------------------------------------------
# as_float
# ---------------------------------------------------------------------------


def test_as_float_formatted_money_from_a_report_csv():
    assert as_float("$1,234.56") == pytest.approx(1234.56)


def test_as_float_string_decimal_from_the_json_api():
    assert as_float("1234.5600") == pytest.approx(1234.56)


def test_as_float_negative():
    assert as_float("-50.00") == pytest.approx(-50.0)


@pytest.mark.parametrize("value", [None, "", "n/a", "-", "."])
def test_as_float_garbage_is_zero_not_an_exception(value):
    assert as_float(value) == 0.0


def test_as_float_bool_is_not_treated_as_a_number():
    assert as_float(True) == 0.0
    assert as_float(False) == 0.0


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0, 0.0),
        (42, 42.0),
        (-3, -3.0),
        (1.25, 1.25),
        ("0", 0.0),
        ("0.0000", 0.0),
        ("42", 42.0),
        ("  7.5 ", 7.5),
        ("-$1,234.56", -1234.56),
        ("$-1,234.56", -1234.56),
        ("1,000,000", 1000000.0),
        ("€99.00 EUR", 99.0),
        ("-.", 0.0),
        ("1.2.3", 0.0),
        ("1-2", 0.0),
        ("--5", 0.0),
        # Documented compatibility quirks: the sign of an accounting negative
        # and the exponent marker are stripped with everything else.
        ("(50.00)", 50.0),
        ("1e3", 13.0),
    ],
)
def test_as_float_edge_cases(value, expected):
    assert as_float(value) == pytest.approx(expected)


def test_as_float_returns_float_type():
    assert type(as_float(3)) is float
    assert type(as_float("3")) is float


def test_as_float_nan_passes_through():
    assert math.isnan(as_float(float("nan")))


def test_as_float_object_with_numeric_str():
    class Amount:
        def __str__(self) -> str:
            return "USD 12.50"

    assert as_float(Amount()) == pytest.approx(12.5)


# ---------------------------------------------------------------------------
# as_int
# ---------------------------------------------------------------------------


def test_as_int_string_id():
    assert as_int("42") == 42


def test_as_int_default_on_garbage():
    assert as_int(None) == 0
    assert as_int("abc", default=-1) == -1


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (7, 7),
        (" 42 ", 42),
        ("-3", -3),
        ("+5", 5),
        ("007", 7),
        ("", 0),
        ("-", 0),
        ("42.0", 0),
        ("1,000", 0),
        (3.9, 0),
        (True, 0),
        (False, 0),
        ({"id": 1}, 0),
    ],
)
def test_as_int_edge_cases(value, expected):
    assert as_int(value) == expected


def test_as_int_custom_default_is_returned_unchanged():
    assert as_int("x", default=99) == 99
    assert as_int("5", default=99) == 5


# ---------------------------------------------------------------------------
# blesta_date
# ---------------------------------------------------------------------------


def test_blesta_date_datetime_string():
    assert blesta_date("2025-04-01 09:30:00") == date(2025, 4, 1)


def test_blesta_date_the_null_sentinel_is_none():
    assert blesta_date(NULL_DATE) is None


def test_blesta_date_empty_and_none():
    assert blesta_date("") is None
    assert blesta_date(None) is None


def test_blesta_date_unparseable_is_none_not_an_exception():
    assert blesta_date("not a date") is None


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2025-04-01", date(2025, 4, 1)),
        ("2025-04-01 00:00:00", date(2025, 4, 1)),
        ("2025-04-01T09:30:00Z", date(2025, 4, 1)),
        ("2025-04-01T09:30:00+05:00", date(2025, 4, 1)),
        ("  2025-04-01 09:30:00  ", date(2025, 4, 1)),
        ("2024-02-29", date(2024, 2, 29)),
        (date(2025, 4, 1), date(2025, 4, 1)),
        (datetime(2025, 4, 1, 23, 59, 59), date(2025, 4, 1)),
    ],
)
def test_blesta_date_accepted_shapes(value, expected):
    assert blesta_date(value) == expected


def test_blesta_date_returns_a_date_not_a_datetime():
    parsed = blesta_date(datetime(2025, 4, 1, 9, 30))
    assert type(parsed) is date


@pytest.mark.parametrize(
    "value",
    [
        "0000-00-00",
        "0000-00-00 00:00:00",
        "   ",
        0,
        False,
        "2025-02-30",
        "2023-02-29",
        "2025-13-01",
        "01/04/2025",
        "20250401",
        "2025",
        "-",
        12345,
    ],
)
def test_blesta_date_rejects(value):
    assert blesta_date(value) is None


# ---------------------------------------------------------------------------
# days_between
# ---------------------------------------------------------------------------


def test_days_between_span():
    assert days_between("2023-01-01", "2023-07-01") == 181


def test_days_between_missing_end_is_none():
    assert days_between("2023-01-01", NULL_DATE) is None


def test_days_between_reversed_dates_are_negative_not_hidden():
    assert days_between("2023-07-01", "2023-01-01") == -181


def test_days_between_missing_start_is_none():
    assert days_between(None, "2023-01-01") is None
    assert days_between("garbage", "2023-01-01") is None


def test_days_between_ignores_time_of_day():
    assert days_between("2023-01-01 23:59:59", "2023-01-02 00:00:00") == 1
    assert days_between("2023-01-01 00:00:00", "2023-01-01 23:59:59") == 0


def test_days_between_mixed_types():
    assert days_between(date(2024, 2, 28), "2024-03-01 12:00:00") == 2


# ---------------------------------------------------------------------------
# month_key / year_key
# ---------------------------------------------------------------------------


def test_month_key():
    assert month_key("2025-04-15 00:00:00") == "2025-04"


def test_year_key():
    assert year_key("2025-04-15 00:00:00") == "2025"


def test_null_sentinel_yields_no_key():
    assert month_key(NULL_DATE) is None
    assert year_key(NULL_DATE) is None


@pytest.mark.parametrize("value", [None, "", "not a date", "2025-02-30"])
def test_keys_none_for_unparseable(value):
    assert month_key(value) is None
    assert year_key(value) is None


def test_keys_from_date_objects_and_zero_padding():
    assert month_key(date(2025, 1, 31)) == "2025-01"
    assert year_key(datetime(1000, 1, 1)) == "1000"
