# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 John W. O'Grady
"""Environment-keyed configuration for dev/stage/live Blesta deployments.

Provides :class:`BlestaEnvConfig` which resolves credentials from constructor
keyword arguments first, then falls back to environment variables of the form
``BLESTA_{ENV}_URL``, ``BLESTA_{ENV}_USER``, and ``BLESTA_{ENV}_KEY`` — where
``{ENV}`` is the upper-cased environment name (``DEV``, ``STAGE``, or
``LIVE``).

There is **no fallback between environments**: credentials for ``live`` are
never read when ``stage`` is requested, and so on.

Usage::

    from blesta_sdk import BlestaEnvConfig

    cfg = BlestaEnvConfig("stage")
    client = cfg.client()
    resp = client.get("clients", "getList")
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any, Literal

from blesta_sdk.core.read_only import parse_read_only

if TYPE_CHECKING:
    from blesta_sdk.core.client import BlestaRequest

_VALID_ENVS = ("dev", "stage", "live")
_VALID_AUTH_METHODS = ("basic", "header")
_EnvLiteral = Literal["dev", "stage", "live"]
_AuthMethodLiteral = Literal["basic", "header"]


class BlestaEnvConfig:
    """Resolve Blesta credentials for a named environment and create a client.

    :param env: One of ``"dev"``, ``"stage"``, or ``"live"``.
    :param url: API base URL.  If omitted, read from ``BLESTA_{ENV}_URL``.
    :param user: API user.  If omitted, read from ``BLESTA_{ENV}_USER``.
    :param key: API key.  If omitted, read from ``BLESTA_{ENV}_KEY``.
    :param auth_method: ``"basic"`` or ``"header"``.  If omitted, read from
        ``BLESTA_{ENV}_AUTH_METHOD``; defaults to ``"basic"``.
    :param read_only: Build read-only clients (see
        :class:`~blesta_sdk.BlestaRequest`).  If omitted, read from
        ``BLESTA_{ENV}_READ_ONLY`` (``1``/``true``/``yes``/``on`` or
        ``0``/``false``/``no``/``off``); defaults to ``False``.
    :raises ValueError: If *env* is not one of the three valid values, if
        any credential cannot be resolved, if *auth_method* is invalid, or
        if ``BLESTA_{ENV}_READ_ONLY`` holds any other value.
    """

    def __init__(
        self,
        env: _EnvLiteral,
        *,
        url: str | None = None,
        user: str | None = None,
        key: str | None = None,
        auth_method: _AuthMethodLiteral | None = None,
        read_only: bool | None = None,
    ) -> None:
        if env not in _VALID_ENVS:
            raise ValueError(f"env must be one of {_VALID_ENVS!r}, got {env!r}")
        self._env = env
        prefix = f"BLESTA_{env.upper()}"

        self._url = url or os.environ.get(f"{prefix}_URL") or ""
        self._user = user or os.environ.get(f"{prefix}_USER") or ""
        self._key = key or os.environ.get(f"{prefix}_KEY") or ""

        resolved_auth = (
            auth_method or os.environ.get(f"{prefix}_AUTH_METHOD") or "basic"
        )
        if resolved_auth not in _VALID_AUTH_METHODS:
            raise ValueError(
                f"auth_method must be one of {_VALID_AUTH_METHODS!r},"
                f" got {resolved_auth!r}"
            )
        self._auth_method: _AuthMethodLiteral = resolved_auth

        if read_only is None:
            name = f"{prefix}_READ_ONLY"
            read_only = parse_read_only(os.environ.get(name), name)
        self._read_only = read_only

        missing: list[str] = []
        if not self._url:
            missing.append(f"{prefix}_URL")
        if not self._user:
            missing.append(f"{prefix}_USER")
        if not self._key:
            missing.append(f"{prefix}_KEY")

        if missing:
            raise ValueError(
                f"Missing required configuration for env={env!r}: " + ", ".join(missing)
            )

    @property
    def env(self) -> str:
        """The environment name (``'dev'``, ``'stage'``, or ``'live'``)."""
        return self._env

    @property
    def auth_method(self) -> str:
        """Resolved authentication method (``'basic'`` or ``'header'``)."""
        return self._auth_method

    @property
    def read_only(self) -> bool:
        """Whether :meth:`client` builds read-only clients."""
        return self._read_only

    @property
    def url(self) -> str:
        """Resolved API base URL."""
        return self._url

    @property
    def user(self) -> str:
        """Resolved API user."""
        return self._user

    def client(self, **kwargs: Any) -> BlestaRequest:
        """Construct and return a :class:`~blesta_sdk.BlestaRequest` for this env.

        Any keyword arguments are forwarded to :class:`~blesta_sdk.BlestaRequest`
        (e.g. ``retry_mutations=True``, ``allow_http=True``).  Passing
        ``auth_method`` or ``read_only`` here overrides the value resolved at
        construction time.

        :return: A configured :class:`~blesta_sdk.BlestaRequest` instance.
        """
        from blesta_sdk.core.client import BlestaRequest

        auth_method = kwargs.pop("auth_method", self._auth_method)
        read_only = kwargs.pop("read_only", self._read_only)
        return BlestaRequest(
            url=self._url,
            user=self._user,
            key=self._key,
            auth_method=auth_method,
            read_only=read_only,
            **kwargs,
        )

    def __repr__(self) -> str:  # pragma: no cover
        return f"BlestaEnvConfig(env={self._env!r}, url={self._url!r})"
