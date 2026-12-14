# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 John W. O'Grady
"""Schema-driven API discovery for the Blesta SDK."""

from __future__ import annotations

from blesta_sdk.discovery.registry import BlestaDiscovery, MethodSpec

__all__ = [
    "BlestaDiscovery",
    "MethodSpec",
]
