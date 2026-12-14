# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 John W. O'Grady
"""API discovery module for Blesta schema introspection.

Loads machine-readable JSON schemas (core API and plugin) and exposes
methods for listing models, methods, resolving HTTP verbs, and
generating capability reports.

This module uses only the standard library. Schemas are bundled inside
the ``blesta_sdk.schemas`` package and loaded lazily on first access
via :mod:`importlib.resources` so they work in installed wheels,
editable installs, and zipapps.

Usage::

    from blesta_sdk._discovery import BlestaDiscovery

    disco = BlestaDiscovery()
    disco.list_models()
    disco.list_methods("Clients")
    disco.get_method_spec("Clients", "getList")
"""

from __future__ import annotations

import importlib.resources
import json
import logging
import threading
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

logger = logging.getLogger(__name__)


def _bundled_schema_text(filename: str) -> str | None:
    """Read a bundled schema file from the ``blesta_sdk.schemas`` package.

    Uses :mod:`importlib.resources` so the lookup works in installed
    wheels, editable installs, and zipapps.

    :param filename: Schema filename (e.g. ``"blesta_api_schema.json"``).
    :return: File contents as a string, or ``None`` if unavailable.
    """
    try:
        ref = importlib.resources.files("blesta_sdk.schemas").joinpath(filename)
        return ref.read_text(encoding="utf-8")
    except (FileNotFoundError, ModuleNotFoundError, TypeError):
        return None


# Prefix-based heuristic for HTTP method inference when schema is
# unavailable.  Tuples are checked with str.startswith().
_GET_PREFIXES = ("get", "count", "search")
_POST_PREFIXES = ("add", "create", "renew", "process", "send", "verify")
_PUT_PREFIXES = ("edit", "update", "set")
_DELETE_PREFIXES = ("delete", "remove", "unset", "cancel")


def _model_lookup_key(model: str) -> str:
    """Fold a model name to the form used for case-insensitive lookup.

    Callers write core models the way the API URL does (``clients``,
    ``report_manager``) while the schema keys them by class name
    (``Clients``, ``ReportManager``). Lowercasing and dropping underscores
    maps both spellings to the same key.

    :param model: Model name as passed by the caller.
    :return: The folded lookup key.
    """
    return model.lower().replace("_", "")


def _infer_http_method(method: str) -> str | None:
    """Infer the HTTP method from a Blesta API method name.

    Uses safe prefix heuristics based on common Blesta naming
    conventions. Returns ``None`` if the method name is ambiguous.

    :param method: API method name (e.g. ``"getList"``, ``"create"``).
    :return: ``"GET"``, ``"POST"``, ``"PUT"``, ``"DELETE"``, or ``None``.
    """
    lower = method.lower()
    if lower.startswith(_GET_PREFIXES):
        return "GET"
    if lower.startswith(_POST_PREFIXES):
        return "POST"
    if lower.startswith(_PUT_PREFIXES):
        return "PUT"
    if lower.startswith(_DELETE_PREFIXES):
        return "DELETE"
    return None


@dataclass(frozen=True)
class MethodSpec:
    """Specification for a single API method.

    :param model: Model name (e.g. ``"Clients"``).
    :param method: Method name (e.g. ``"getList"``).
    :param http_method: Inferred HTTP method, or ``None``.
    :param category: ``"api"`` or ``"internal"``.
    :param description: Summary description from the schema.
    :param params: List of parameter dicts from the schema.
    :param return_type: Return type string from the schema.
    :param return_description: Description of the return value.
    :param source: ``"core"`` or ``"plugin"``.
    :param signature: PHP-style signature string.
    """

    model: str
    method: str
    http_method: str | None
    category: str
    description: str
    params: list[dict[str, Any]] = field(default_factory=list)
    return_type: str = ""
    return_description: str = ""
    source: str = "core"
    signature: str = ""


class BlestaDiscovery:
    """Schema-driven API discovery for Blesta.

    Loads core and plugin schemas from JSON files and provides methods
    for introspecting the available API surface.

    :param core_schema_path: Path to the core API schema JSON.
        Defaults to the bundled ``schemas/blesta_api_schema.json``.
    :param plugin_schema_path: Path to the plugin schema JSON.
        Defaults to the bundled ``schemas/blesta_plugin_schema.json``.
    """

    def __init__(
        self,
        core_schema_path: str | Path | None = None,
        plugin_schema_path: str | Path | None = None,
    ) -> None:
        self._core_path = Path(core_schema_path) if core_schema_path else None
        self._plugin_path = Path(plugin_schema_path) if plugin_schema_path else None
        self._registry: dict[str, dict[str, Any]] | None = None
        self._source_map: dict[str, str] | None = None
        self._pagination_map: dict[str, dict[str, str]] | None = None
        self._folded_names: dict[str, str] = {}
        self._metadata: dict[str, dict[str, Any]] = {}
        self._loaded = False
        self._load_lock = threading.Lock()

    @property
    def is_loaded(self) -> bool:
        """Whether the bundled schemas have been parsed yet."""
        return self._loaded

    def ensure_loaded(self) -> None:
        """Parse the bundled schemas if not already loaded.

        Public entry point so async callers can offload the (large) parse to a
        worker thread via :func:`asyncio.to_thread` before doing lookups, keeping
        the event loop unblocked.
        """
        self._ensure_loaded()

    def _ensure_loaded(self) -> None:
        """Load schemas lazily on first access (thread-safe)."""
        if self._loaded:
            return

        # Double-checked locking: the parse can now be triggered concurrently
        # (e.g. offloaded to a worker thread), so serialize it and only expose
        # the registry once fully populated — never a partial dict.
        with self._load_lock:
            if self._loaded:
                return

            self._registry = {}
            self._source_map = {}
            self._pagination_map = {}

            if self._core_path:
                self._load_schema_file(self._core_path, "core")
            else:
                self._load_bundled_schema("blesta_api_schema.json", "core")

            if self._plugin_path:
                self._load_schema_file(self._plugin_path, "plugin")
            else:
                self._load_bundled_schema("blesta_plugin_schema.json", "plugin")

            self._loaded = True

    def _load_bundled_schema(self, filename: str, source: str) -> None:
        """Load a bundled schema from the ``blesta_sdk.schemas`` package.

        :param filename: Schema filename inside the package.
        :param source: Source label (``"core"`` or ``"plugin"``).
        """
        text = _bundled_schema_text(filename)
        if text is None:
            logger.warning("Bundled schema not found: %s", filename)
            return
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            logger.warning("Invalid JSON in bundled schema: %s", filename)
            return
        self._ingest_schema(data, source)

    def _load_schema_file(self, path: Path, source: str) -> None:
        """Load a single schema file from the filesystem.

        :param path: Path to the JSON schema file.
        :param source: Source label (``"core"`` or ``"plugin"``).
        """
        try:
            with open(path) as f:
                data = json.load(f)
        except OSError:
            logger.warning("Cannot read schema file: %s", path)
            return
        except json.JSONDecodeError:
            logger.warning("Invalid JSON in schema file: %s", path)
            return
        self._ingest_schema(data, source)

    def _ingest_schema(self, data: dict[str, Any], source: str) -> None:
        """Register models from parsed schema data.

        :param data: Parsed schema dict with a ``"models"`` key.
        :param source: Source label (``"core"`` or ``"plugin"``).
        """
        if (
            self._registry is None
            or self._source_map is None
            or self._pagination_map is None
        ):  # pragma: no cover
            raise RuntimeError(
                "BlestaDiscovery: internal state not initialised — "
                "_ingest_schema called before _registry was set up"
            )

        metadata = data.get("metadata")
        if isinstance(metadata, dict):
            self._metadata[source] = metadata

        models = data.get("models", {})
        if not isinstance(models, dict):
            logger.warning("Invalid schema structure: 'models' must be a dict")
            return

        for model_name, model_data in models.items():
            if model_name in self._registry:
                logger.warning(
                    "Model collision detected: %s from %s overwriting "
                    "previous definition",
                    model_name,
                    source,
                )
            methods = model_data.get("methods", {})
            if not isinstance(methods, dict):
                logger.warning(
                    "Invalid schema structure: methods for %s must be a dict",
                    model_name,
                )
                continue
            self._registry[model_name] = model_data
            self._source_map[model_name] = source
            self._folded_names[_model_lookup_key(model_name)] = model_name
            pagination = model_data.get("pagination")
            if pagination:
                self._pagination_map[model_name] = pagination

    def _schema_key(self, model: str) -> str:
        """Return the schema key for *model*, matched case-insensitively.

        An exact key wins; otherwise ``clients`` finds ``Clients`` and
        ``report_manager`` finds ``ReportManager``. A name that matches
        nothing is returned unchanged, so lookups miss as before.

        :param model: Model name as passed by the caller.
        :return: The registry key, or *model* if there is none.
        """
        if self._registry is not None and model in self._registry:
            return model
        return self._folded_names.get(_model_lookup_key(model), model)

    def get_schema_metadata(self, source: str = "core") -> dict[str, Any]:
        """Return the ``metadata`` block of a loaded schema.

        Includes ``blesta_version`` (the Blesta release the schema was
        extracted from, when known), ``extracted_at``, ``model_count``, and
        ``total_methods``. The plugin schema also carries ``plugin_versions``.

        :param source: ``"core"`` or ``"plugin"``.
        :return: A copy of the metadata dict, or an empty dict if that schema
            was not loaded or has no metadata.
        """
        self._ensure_loaded()
        return dict(self._metadata.get(source, {}))

    def list_models(self, source: str | None = None) -> list[str]:
        """List all available model names.

        :param source: Filter by source: ``"core"``, ``"plugin"``, or
            ``None`` for all.
        :return: Sorted list of model names.
        """
        self._ensure_loaded()
        if self._registry is None or self._source_map is None:  # pragma: no cover
            raise RuntimeError(
                "BlestaDiscovery: schema data unavailable after load attempt"
            )

        if source is None:
            return sorted(self._registry.keys())
        return sorted(name for name, src in self._source_map.items() if src == source)

    def describe_models(self, source: str | None = None) -> list[dict[str, str]]:
        """List models with their source and description.

        :param source: Filter by source: ``"core"``, ``"plugin"``, or
            ``None`` for all.
        :return: One ``{"model", "source", "description"}`` dict per model,
            sorted by model name. ``description`` is the class docblock text
            from the Blesta release, or ``""`` where upstream has none.
        """
        self._ensure_loaded()
        if self._registry is None or self._source_map is None:  # pragma: no cover
            raise RuntimeError(
                "BlestaDiscovery: schema data unavailable after load attempt"
            )

        return [
            {
                "model": name,
                "source": self._source_map.get(name, "unknown"),
                "description": self._registry[name].get("description", ""),
            }
            for name in self.list_models(source)
        ]

    def get_model_description(self, model: str) -> str:
        """Return a model's description from the schema.

        :param model: Model name (e.g. ``"Accounts"``).
        :return: The class docblock text, or ``""`` where upstream has none.
        :raises KeyError: If the model is not found.
        """
        self._ensure_loaded()
        if self._registry is None:  # pragma: no cover
            raise RuntimeError(
                "BlestaDiscovery: schema data unavailable after load attempt"
            )

        model_data = self._registry.get(self._schema_key(model))
        if model_data is None:
            raise KeyError(f"Model {model!r} not found in schema")
        return model_data.get("description", "")

    def list_methods(self, model: str) -> list[str]:
        """List all method names for a model.

        :param model: Model name (e.g. ``"Clients"``).
        :return: Sorted list of method names.
        :raises KeyError: If the model is not found.
        """
        self._ensure_loaded()
        if self._registry is None:  # pragma: no cover
            raise RuntimeError(
                "BlestaDiscovery: schema data unavailable after load attempt"
            )

        model = self._schema_key(model)
        model_data = self._registry.get(model)
        if model_data is None:
            raise KeyError(f"Model {model!r} not found in schema")
        return sorted(model_data.get("methods", {}).keys())

    def get_method_spec(self, model: str, method: str) -> MethodSpec:
        """Get the full specification for a method.

        :param model: Model name (e.g. ``"Clients"``).
        :param method: Method name (e.g. ``"getList"``).
        :return: :class:`MethodSpec` dataclass.
        :raises KeyError: If the model or method is not found.
        """
        self._ensure_loaded()
        if self._registry is None or self._source_map is None:  # pragma: no cover
            raise RuntimeError(
                "BlestaDiscovery: schema data unavailable after load attempt"
            )

        model = self._schema_key(model)
        model_data = self._registry.get(model)
        if model_data is None:
            raise KeyError(f"Model {model!r} not found in schema")

        methods = model_data.get("methods", {})
        method_data = methods.get(method)
        if method_data is None:
            raise KeyError(f"Method {method!r} not found in model {model!r}")

        return MethodSpec(
            model=model,
            method=method,
            http_method=method_data.get("http_method"),
            category=method_data.get("category", "api"),
            description=method_data.get("description", ""),
            params=method_data.get("params", []),
            return_type=method_data.get("return_type", ""),
            return_description=method_data.get("return_description", ""),
            source=self._source_map.get(model, "unknown"),
            signature=method_data.get("signature", ""),
        )

    def resolve_http_method(
        self,
        model: str,
        method: str,
        default: str = "POST",
    ) -> str:
        """Resolve the HTTP method for an API call.

        :param model: Model name.
        :param method: Method name.
        :param default: Fallback HTTP method if not found.
        :return: HTTP method string (``"GET"``, ``"POST"``, etc.).
        """
        self._ensure_loaded()
        if self._registry is None:  # pragma: no cover
            raise RuntimeError(
                "BlestaDiscovery: schema data unavailable after load attempt"
            )

        model = self._schema_key(model)
        model_data = self._registry.get(model)
        if model_data is None:
            return default

        method_data = model_data.get("methods", {}).get(method)
        if method_data is None:
            return default

        return method_data.get("http_method") or default

    def suggest_pagination_pair(
        self, model: str, list_method: str = "getList"
    ) -> str | None:
        """Suggest the count method for a paginated list method.

        :param model: Model name.
        :param list_method: The list method name to find a count pair for.
        :return: The count method name, or ``None`` if no pair found.
        """
        self._ensure_loaded()
        if self._pagination_map is None:  # pragma: no cover
            raise RuntimeError(
                "BlestaDiscovery: schema data unavailable after load attempt"
            )

        model = self._schema_key(model)
        pagination = self._pagination_map.get(model)
        if pagination is None:
            return None
        return pagination.get(list_method)

    def generate_capabilities_report(
        self,
        output_format: Literal["markdown", "json"] = "markdown",
    ) -> str:
        """Generate a capabilities report of the full API surface.

        :param output_format: Output format — ``"markdown"`` or ``"json"``.
        :return: Report string.
        """
        self._ensure_loaded()
        if self._registry is None or self._source_map is None:  # pragma: no cover
            raise RuntimeError(
                "BlestaDiscovery: schema data unavailable after load attempt"
            )

        report_data: list[dict[str, Any]] = []
        for model_name in sorted(self._registry.keys()):
            model_data = self._registry[model_name]
            methods = model_data.get("methods", {})
            api_methods = [
                name
                for name, data in sorted(methods.items())
                if data.get("category") == "api"
            ]
            report_data.append(
                {
                    "model": model_name,
                    "source": self._source_map.get(model_name, "unknown"),
                    "description": model_data.get("description", ""),
                    "total_methods": len(methods),
                    "api_methods": len(api_methods),
                    "method_names": api_methods,
                }
            )

        if output_format == "json":
            return json.dumps(report_data, indent=2, sort_keys=True)

        # Markdown
        lines = ["# Blesta API Capabilities Report", ""]
        blesta_version = self._metadata.get("core", {}).get("blesta_version")
        if blesta_version:
            lines.append(f"Schema extracted from Blesta {blesta_version}.")
            lines.append("")
        total_models = len(report_data)
        total_api = sum(m["api_methods"] for m in report_data)
        lines.append(f"**{total_models} models**, **{total_api} API methods**")
        lines.append("")

        for entry in report_data:
            source_tag = f" ({entry['source']})" if entry["source"] != "core" else ""
            lines.append(f"## {entry['model']}{source_tag}")
            lines.append("")
            if entry["description"]:
                lines.append(entry["description"])
                lines.append("")
            for method_name in entry["method_names"]:
                lines.append(f"- `{method_name}`")
            lines.append("")

        return "\n".join(lines)

    def generate_ai_index(self, path: str | Path) -> int:
        """Generate a JSONL index file for AI embeddings.

        Each line is a JSON object with model, method, description,
        http_method, params, and return_type fields — suitable for
        embedding pipelines.

        :param path: Output file path.
        :return: Number of entries written.
        """
        self._ensure_loaded()
        if self._registry is None or self._source_map is None:  # pragma: no cover
            raise RuntimeError(
                "BlestaDiscovery: schema data unavailable after load attempt"
            )

        count = 0
        with open(path, "w") as f:
            for model_name in sorted(self._registry.keys()):
                model_data = self._registry[model_name]
                for method_name, method_data in sorted(
                    model_data.get("methods", {}).items()
                ):
                    if method_data.get("category") != "api":
                        continue
                    entry = {
                        "model": model_name,
                        "method": method_name,
                        "source": self._source_map.get(model_name, "unknown"),
                        "http_method": method_data.get("http_method"),
                        "description": method_data.get("description", ""),
                        "params": [
                            p.get("name", "") for p in method_data.get("params", [])
                        ],
                        "return_type": method_data.get("return_type", ""),
                    }
                    f.write(json.dumps(entry, sort_keys=True) + "\n")
                    count += 1
        return count


@lru_cache(maxsize=1)
def _get_discovery() -> BlestaDiscovery:
    """Return a cached :class:`BlestaDiscovery` singleton.

    Uses :func:`functools.lru_cache` so the bundled schemas are parsed
    only once per process, regardless of how many client instances call
    :meth:`~BlestaRequest.call` or :meth:`~BlestaRequest.count_for`.
    """
    return BlestaDiscovery()
