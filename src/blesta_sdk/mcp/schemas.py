# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 John W. O'Grady
"""Input schema helpers for MCP tool parameters.

These are plain dataclasses / typed dicts to keep the schema definitions
independent of whether pydantic is available.
"""

from __future__ import annotations

import os
from typing import Any, Literal

from blesta_sdk.core.client import BlestaRequest
from blesta_sdk.core.read_only import parse_read_only

#: Cache of clients keyed by resolved configuration. The MCP server is
#: long-lived and handles many tool calls; reusing one client per config keeps
#: HTTP connection pooling alive instead of discarding a Session per call.
_CLIENT_CACHE: dict[tuple[str, str, str, str, bool, bool], BlestaRequest] = {}


def _reset_client_cache() -> None:
    """Clear the cached clients. Primarily for tests."""
    _CLIENT_CACHE.clear()


def _creds_from_env() -> tuple[str, str, str]:
    """Read API credentials from environment variables.

    :return: Tuple of (url, user, key).
    :raises RuntimeError: If any credential is missing.
    """
    url = os.getenv("BLESTA_API_URL", "")
    user = os.getenv("BLESTA_API_USER", "")
    key = os.getenv("BLESTA_API_KEY", "")
    missing = [
        name for name, val in [("URL", url), ("USER", user), ("KEY", key)] if not val
    ]
    if missing:
        raise RuntimeError(
            "Missing Blesta API credentials: "
            f"BLESTA_API_{', BLESTA_API_'.join(missing)}"
        )
    return url, user, key


def read_only_from_env() -> bool:
    """Return whether ``BLESTA_READ_ONLY`` asks for a read-only server.

    :raises ValueError: If the variable holds an unrecognised value, so a
        typo fails closed instead of leaving writes enabled.
    """
    return parse_read_only(os.getenv("BLESTA_READ_ONLY"), "BLESTA_READ_ONLY")


def _build_client(**kwargs: Any) -> Any:
    """Return a :class:`~blesta_sdk.core.client.BlestaRequest` from env creds.

    Clients are cached per resolved configuration so repeated MCP tool calls
    reuse one client (and its pooled HTTP session) rather than opening a new
    connection each time. Calls that pass extra *kwargs* are never cached, since
    those may vary per call.

    When ``BLESTA_READ_ONLY`` is true the client is read-only, and a
    ``read_only=False`` in *kwargs* cannot turn that off.

    :param kwargs: Extra kwargs forwarded to :class:`BlestaRequest`.
    :return: Configured client instance.
    """
    url, user, key = _creds_from_env()
    # BlestaRequest treats anything other than "header" as basic auth; spell
    # that out so the value has the Literal type BlestaRequest declares.
    auth_method: Literal["basic", "header"] = (
        "header"
        if os.getenv("BLESTA_AUTH_METHOD", "basic").strip().lower() == "header"
        else "basic"
    )
    allow_http = os.getenv("BLESTA_ALLOW_HTTP", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    requested = bool(kwargs.pop("read_only", False))
    read_only = read_only_from_env() or requested
    if kwargs:
        return BlestaRequest(
            url,
            user,
            key,
            auth_method=auth_method,
            allow_http=allow_http,
            read_only=read_only,
            **kwargs,
        )
    cache_key = (url, user, key, auth_method, allow_http, read_only)
    client = _CLIENT_CACHE.get(cache_key)
    if client is None:
        client = BlestaRequest(
            url,
            user,
            key,
            auth_method=auth_method,
            allow_http=allow_http,
            read_only=read_only,
        )
        _CLIENT_CACHE[cache_key] = client
    return client
