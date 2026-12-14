# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 John W. O'Grady
"""The read-only guard shared by the sync, async and PHP CLI clients.

This module is not part of the public API. Pass ``read_only=True`` to a
client and catch :class:`~blesta_sdk.BlestaReadOnlyError`.

A read-only client refuses two kinds of request before anything is sent:

* any ``POST``, ``PUT`` or ``DELETE``;
* a ``GET`` to a method that writes. Blesta's API runs the named model
  method whatever the HTTP verb, so ``get("clients", "delete", ...)`` is
  still a delete. A method writes when the bundled schema gives it a
  non-GET HTTP method, or, for a method the schema does not classify, when
  its name starts with a write prefix (``add``, ``create``, ``edit``,
  ``delete``, ...).

A ``GET`` to a method neither the schema nor its name marks as a write is
allowed, so the guard is a safeguard in the client, not a substitute for a
Blesta API user that has no write permissions.
"""

from __future__ import annotations

from typing import Any

from blesta_sdk.core.errors import BlestaReadOnlyError

WRITE_ACTIONS = frozenset({"POST", "PUT", "DELETE"})

_TRUE = frozenset({"1", "true", "yes", "on"})
_FALSE = frozenset({"", "0", "false", "no", "off"})
_UNRESOLVED = "_UNRESOLVED_"


def parse_read_only(value: str | None, name: str) -> bool:
    """Parse a read-only environment variable.

    Unlike the other boolean variables, an unrecognised value is an error
    rather than ``False``: a typo must not silently leave writes enabled.

    :param value: The variable's value, or ``None`` when it is unset.
    :param name: The variable's name, for the error message.
    :return: ``True`` for ``1``/``true``/``yes``/``on``; ``False`` for
        unset, empty, ``0``/``false``/``no``/``off`` (case-insensitive).
    :raises ValueError: For any other value.
    """
    normalized = (value or "").strip().lower()
    if normalized in _TRUE:
        return True
    if normalized in _FALSE:
        return False
    raise ValueError(f"Invalid {name} {value!r}: use 1/true/yes/on or 0/false/no/off.")


def _refuse(model: str, method: str, action: str, reason: str) -> None:
    raise BlestaReadOnlyError(
        f"Read-only client refused {action} {model}/{method}: {reason}."
        " No request was sent.",
        model=model,
        method=method,
        action=action,
    )


def check_action(model: str, method: str, action: str) -> None:
    """Refuse a ``POST``, ``PUT`` or ``DELETE``.

    :raises BlestaReadOnlyError: If *action* is a write.
    """
    if action in WRITE_ACTIONS:
        _refuse(model, method, action, f"{action} is a write")


def _schema_http_method(discovery: Any, model: str, method: str) -> str | None:
    """Look *model*/*method* up in the schema, as given or in CamelCase.

    Callers write core models the way the URL does (``report_manager``);
    the schema keys them by class name (``ReportManager``).
    """
    names = [model]
    if "." not in model:
        camel = "".join(part[:1].upper() + part[1:] for part in model.split("_"))
        if camel != model:
            names.append(camel)
    for name in names:
        resolved = discovery.resolve_http_method(name, method, default=_UNRESOLVED)
        if resolved != _UNRESOLVED:
            return resolved
    return None


def check_get(model: str, method: str, discovery: Any) -> None:
    """Refuse a ``GET`` to a method that writes.

    :param discovery: A loaded :class:`~blesta_sdk.BlestaDiscovery`.
    :raises BlestaReadOnlyError: If the schema gives the method a non-GET
        HTTP method or, when it does not classify it, its name has a write
        prefix.
    """
    from blesta_sdk.discovery.registry import _infer_http_method

    schema = _schema_http_method(discovery, model, method)
    if schema is not None:
        if schema != "GET":
            _refuse(model, method, "GET", f"the schema marks it as a {schema}")
        return
    inferred = _infer_http_method(method)
    if inferred is not None and inferred != "GET":
        _refuse(model, method, "GET", f"its name marks it as a {inferred}")
