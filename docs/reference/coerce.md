# Coercion helpers (`blesta_sdk.coerce`)

Functions that turn Blesta's loosely typed response values into plain Python
types. Tracking issue: [#128](https://github.com/jwogrady/blesta_sdk/issues/128).

```python
from blesta_sdk.coerce import as_float, as_int, as_list, blesta_date

for invoice in as_list(response.data):
    invoice_id = as_int(invoice["id"])
    total = as_float(invoice["total"])
    closed = blesta_date(invoice["date_closed"])  # None while the invoice is open
```

The module is public and typed. It is not re-exported from `blesta_sdk`
itself: the package root holds the clients and exceptions, and helpers are
imported from their own module.

## Why Blesta needs this

Blesta is PHP serialising PHP values to JSON, and the wire format shows it:

| Quirk | Where it comes from | Helper |
|---|---|---|
| A list of records is sometimes a JSON object: `{"0": {...}, "1": {...}}` | PHP has one array type; an associative (or gapped) array encodes as an object | `as_list` |
| Numbers are strings: `"1234.5600"` | MySQL `DECIMAL` columns come back from PDO as strings | `as_float` |
| Report CSV amounts are formatted: `"$1,234.56"` | Reports are formatted for people | `as_float` |
| Ids are strings: `"42"` | Same as numbers | `as_int` |
| "No date" is `"0000-00-00 00:00:00"`, not `null` | MySQL's zero date for an unset `DATETIME` | `blesta_date` and everything built on it |

None of the helpers raise on bad input. Each returns a neutral value (`[]`,
`0.0`, the default, `None`) so one odd record cannot abort an extraction.

## Functions

| Function | Returns | Input → output |
|---|---|---|
| `as_list(data)` | `list` | `dict` → its values in received order (keys are not sorted); `None` → `[]`; `list` → the same object; anything else (including a `tuple`) → `[data]` |
| `as_float(value)` | `float` | `int`/`float` → `float(value)`; otherwise every character except digits, `.` and `-` is stripped and the rest parsed; `bool`, `None`, `""`, `"-"`, `"."`, `"n/a"`, `"1.2.3"` → `0.0` |
| `as_int(value, default=0)` | `int` | `int(str(value).strip())`; anything that is not a whole number as written (`"42.0"`, `3.9`, `True`, `"1,000"`, `None`) → `default` |
| `blesta_date(value)` | `date \| None` | Reads the first ten characters as `YYYY-MM-DD`. `"2025-04-01"`, `"2025-04-01 09:30:00"`, `"2025-04-01T09:30:00Z"`, `date` and `datetime` objects all work. `None`, `""`, anything starting `0000`, and anything unparseable (`"2025-02-30"`) → `None` |
| `days_between(start, end)` | `int \| None` | `(end - start).days` on the parsed dates; `None` if either is `None` after parsing; negative when reversed |
| `month_key(value)` | `str \| None` | `"YYYY-MM"` of the parsed date, or `None` |
| `year_key(value)` | `str \| None` | `"YYYY"` of the parsed date, or `None` |

### Examples

| Call | Result |
|---|---|
| `as_list({"0": {"id": 1}, "1": {"id": 2}})` | `[{"id": 1}, {"id": 2}]` |
| `as_list(None)` | `[]` |
| `as_list("x")` | `["x"]` |
| `as_float("$1,234.56")` | `1234.56` |
| `as_float("1234.5600")` | `1234.56` |
| `as_float("-50.00")` | `-50.0` |
| `as_float(True)` | `0.0` |
| `as_int("42")` | `42` |
| `as_int("abc", default=-1)` | `-1` |
| `blesta_date("2025-04-01 09:30:00")` | `date(2025, 4, 1)` |
| `blesta_date("0000-00-00 00:00:00")` | `None` |
| `days_between("2023-01-01", "2023-07-01")` | `181` |
| `days_between("2023-01-01", "0000-00-00 00:00:00")` | `None` |
| `month_key("2025-04-15 00:00:00")` | `"2025-04"` |
| `year_key("2025-04-15 00:00:00")` | `"2025"` |

## Behaviour kept for compatibility

These results are pinned to the helpers in blare's `_util.py`, so blare can
delegate here without a reported figure changing. Some follow from the simple
rules above and are kept on purpose:

- `as_float` drops the sign of an accounting negative: `"(50.00)"` → `50.0`.
- `as_float` drops an exponent marker: `"1e3"` → `13.0`.
- `as_float(float("nan"))` returns `nan`.
- `as_int` never truncates: `as_int(3.9)` and `as_int("42.0")` return the default.
- `blesta_date` drops the time and any timezone; it never converts zones.
- `as_list` wraps a `tuple` rather than converting it.

Blesta does not emit the first two shapes. If a future change alters any of
these, it is a behaviour change for consumers and is released as one.
