# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 John W. O'Grady
"""Response parsing for the Blesta SDK.

This module is not part of the public API. Import
:class:`~blesta_sdk.BlestaResponse` from ``blesta_sdk`` directly.
"""

from __future__ import annotations

import contextlib
import csv
import enum
import io
import json
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import pandas


class _Unset(enum.Enum):
    """Sentinel type for a cache that has not been filled yet.

    An enum member rather than ``object()`` so type checkers can narrow it
    away with ``is``.
    """

    UNSET = enum.auto()


_UNSET = _Unset.UNSET


class BlestaResponse:
    """Parsed response from the Blesta API.

    Wraps the raw HTTP response text and status code. Provides
    properties for accessing parsed JSON data, CSV data, and errors.

    :param response: Raw response body text.
    :param status_code: HTTP status code.
    :param headers: HTTP response headers. Defaults to empty.
    """

    def __init__(
        self,
        response: str | None,
        status_code: int,
        headers: Mapping[str, str] | None = None,
    ):
        self._raw = response
        self._status_code = status_code
        self._headers: Mapping[str, str] = headers or {}
        self._parsed: dict[str, Any] | _Unset = _UNSET
        self._json_valid: bool | None = None
        self._is_csv: bool | None = None
        self._csv_cache: list[dict[str, str]] | None | _Unset = _UNSET

    def __repr__(self) -> str:
        if self._raw and len(self._raw) > 80:
            body = self._raw[:80] + "..."
        else:
            body = self._raw
        return f"BlestaResponse(status_code={self._status_code}, body={body!r})"

    @property
    def data(self) -> Any | None:
        """Parsed ``"response"`` field from the JSON body.

        Returns ``None`` if the key is absent or the body is not JSON.
        """
        formatted = self._format_response()
        return formatted.get("response")

    @property
    def status_code(self) -> int:
        """HTTP status code of the response."""
        return self._status_code

    @property
    def headers(self) -> Mapping[str, str]:
        """HTTP response headers."""
        return self._headers

    @property
    def raw(self) -> str | None:
        """Raw response body text."""
        return self._raw

    @property
    def is_json(self) -> bool:
        """Returns True if the raw response is valid JSON."""
        if self._json_valid is None:
            self._format_response()
        return bool(self._json_valid)

    @property
    def is_csv(self) -> bool:
        """Returns True if the raw response appears to be CSV data.

        The result is cached after the first call; subsequent accesses return
        the stored value without re-parsing the raw body.
        """
        if self._is_csv is None:
            self._is_csv = self._compute_is_csv()
        return self._is_csv

    def _compute_is_csv(self) -> bool:
        """Compute whether the raw response is CSV data (called at most once)."""
        if self._status_code != 200:
            return False
        if not self._raw or not self._raw.strip():
            return False
        if self.is_json:
            return False
        lines = self._raw.strip().splitlines()
        if len(lines) < 2:
            return False
        return "," in lines[0]

    @property
    def csv_data(self) -> list[dict[str, str]] | None:
        """Parse the raw response as CSV.

        Results are cached after the first access to avoid re-parsing.

        :return: List of dicts (one per row, keyed by header column),
            or ``None`` if :attr:`is_csv` is ``False``.
        """
        if self._csv_cache is not _UNSET:
            return self._csv_cache
        if not self.is_csv:
            self._csv_cache = None
            return None
        reader = csv.DictReader(io.StringIO(self._raw))
        self._csv_cache = list(reader)
        return self._csv_cache

    def to_dataframe(self) -> pandas.DataFrame:
        """Convert the response to a :class:`pandas.DataFrame`.

        CSV responses are parsed via :attr:`csv_data`. JSON responses
        are normalized with :func:`pandas.json_normalize`.

        Requires ``pandas`` (``pip install pandas``).

        :return: DataFrame of the response data.
        :raises ImportError: If pandas is not installed.
        :raises ValueError: If the response contains no parseable data.
        """
        try:
            import pandas as pd
        except ImportError as err:
            raise ImportError(
                "pandas is required for to_dataframe(). "
                "Install it with: pip install pandas"
            ) from err

        if self.is_csv:
            data = self.csv_data
            if not data:
                return pd.DataFrame()
            return pd.DataFrame(data)

        if self.is_json:
            data = self.data
            if data is None:
                raise ValueError("JSON response has no 'response' key (data is None)")
            if isinstance(data, (list, dict)):
                return pd.json_normalize(data)
            raise ValueError(
                f"Cannot convert response of type {type(data).__name__} "
                f"to DataFrame"
            )

        raise ValueError(
            "Response is neither CSV nor JSON; cannot convert to DataFrame"
        )

    def raise_for_status(self) -> None:
        """Raise an exception if the response indicates an error.

        No-op for successful responses (status < 400).

        :raises BlestaConnectionError: If ``status_code`` is ``0``.
        :raises BlestaAuthError: If ``status_code`` is 401 or 403.
        :raises BlestaRateLimitError: If ``status_code`` is 429.
        :raises BlestaServerError: If ``status_code`` is 500--599.
        :raises BlestaAPIError: If ``status_code`` is 400--499 (other).
        """
        from blesta_sdk.core.errors import (
            BlestaAPIError,
            BlestaAuthError,
            BlestaConnectionError,
            BlestaRateLimitError,
            BlestaServerError,
        )

        code = self._status_code
        if code == 0:
            raise BlestaConnectionError(
                self._raw or "Connection failed",
                status_code=0,
                errors=self.errors(),
                headers=self._headers,
            )
        if code in (401, 403):
            raise BlestaAuthError(
                f"Authentication failed (HTTP {code})",
                status_code=code,
                errors=self.errors(),
                headers=self._headers,
            )
        if code == 429:
            retry_after = None
            with contextlib.suppress(ValueError, TypeError):
                retry_after = int(self._headers.get("Retry-After", ""))
            raise BlestaRateLimitError(
                "Rate limited (HTTP 429)",
                status_code=429,
                errors=self.errors(),
                headers=self._headers,
                retry_after=retry_after,
            )
        if 500 <= code < 600:
            raise BlestaServerError(
                f"Server error (HTTP {code})",
                status_code=code,
                errors=self.errors(),
                headers=self._headers,
            )
        if 400 <= code < 500:
            raise BlestaAPIError(
                f"API error (HTTP {code})",
                status_code=code,
                errors=self.errors(),
                headers=self._headers,
            )
        # Blesta can return HTTP 200 with validation errors in the body.
        # These must not be silently treated as success.
        errs = self.errors()
        if errs:
            raise BlestaAPIError(
                "Blesta returned errors (HTTP 200)",
                status_code=code,
                errors=errs,
                headers=self._headers,
            )

    def errors(self) -> dict[str, Any] | None:
        """Extract error information from the response.

        For HTTP 200 responses, Blesta may still return validation errors
        in either a ``"errors"`` key (plural, Blesta validation failures)
        or an ``"error"`` key (singular, SDK parse failures).  Both are
        surfaced so callers can distinguish success from failure reliably.

        :return: Dict of errors, or ``None`` on success.
        """
        if self.is_csv:
            if self._status_code != 200:
                return {"error": f"CSV response with HTTP {self._status_code}"}
            return None
        formatted = self._format_response()
        if self._status_code != 200:
            return formatted.get(
                "errors", {"error": f"HTTP {self._status_code} with no error details"}
            )
        # HTTP 200: Blesta validation failures come back as {"errors": {...}}
        if "errors" in formatted:
            return formatted["errors"]
        # SDK-internal parse failure sentinel {"error": "..."}
        if "error" in formatted:
            return {"error": formatted["error"]}
        return None

    def free_raw(self) -> None:
        """Release the raw response text to reduce memory in long-running jobs.

        Triggers parsing of all cacheable fields (JSON data, CSV data)
        before discarding the raw text. After calling this method,
        :attr:`raw` returns an empty string but all parsed properties
        continue to work from their caches.
        """
        # Ensure caches are populated before discarding raw text.
        self._format_response()
        # Populate is_csv cache (reads raw body via splitlines).
        if self._is_csv is None:
            self._is_csv = self._compute_is_csv()
        if self._csv_cache is _UNSET:
            # Populate csv_data cache (may set to None).
            _ = self.csv_data
        self._raw = ""

    def _format_response(self) -> dict[str, Any]:
        """Parse raw response as JSON, returning a fallback on failure."""
        if self._parsed is _UNSET:
            if not self._raw or not self._raw.strip():
                self._parsed = {"error": "Empty response body"}
                self._json_valid = False
            else:
                try:
                    result = json.loads(self._raw)
                    if isinstance(result, dict):
                        self._parsed = result
                    else:
                        self._parsed = {"response": result}
                    self._json_valid = True
                except (json.JSONDecodeError, TypeError) as e:
                    self._parsed = {"error": f"Invalid JSON response: {e}"}
                    self._json_valid = False
        return self._parsed
