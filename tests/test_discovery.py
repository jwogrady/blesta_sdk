# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 John W. O'Grady
"""Tests for BlestaDiscovery — schema-driven API introspection."""

import json
import logging
from unittest.mock import patch

import pytest

from blesta_sdk import BlestaDiscovery, MethodSpec

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

CORE_SCHEMA = {
    "metadata": {
        "schema_version": "2.0.0",
        "model_count": 2,
        "total_methods": 5,
    },
    "models": {
        "Clients": {
            "description": "Client management",
            "methods": {
                "getList": {
                    "category": "api",
                    "description": "Get a list of clients",
                    "http_method": "GET",
                    "params": [
                        {
                            "name": "status",
                            "type": "string",
                            "required": False,
                            "default": "null",
                            "description": "Filter by status",
                        }
                    ],
                    "return_type": "array",
                    "return_description": "A list of client objects",
                    "signature": "public getList(string $status = null) : array",
                },
                "getListCount": {
                    "category": "api",
                    "description": "Get total number of clients",
                    "http_method": "GET",
                    "params": [],
                    "return_type": "int",
                    "return_description": "The total count",
                    "signature": "public getListCount() : int",
                },
                "create": {
                    "category": "api",
                    "description": "Create a new client",
                    "http_method": "POST",
                    "params": [
                        {
                            "name": "vars",
                            "type": "array",
                            "required": True,
                            "default": None,
                            "description": "Client data",
                        }
                    ],
                    "return_type": "int",
                    "return_description": "The client ID",
                    "signature": "public create(array $vars) : int",
                },
                "validateCreation": {
                    "category": "internal",
                    "description": "Validate client creation input",
                    "http_method": None,
                    "params": [],
                    "return_type": "bool",
                    "return_description": "",
                    "signature": "",
                },
            },
            "pagination": {"getList": "getListCount"},
        },
        "Invoices": {
            "methods": {
                "getList": {
                    "category": "api",
                    "description": "Get a list of invoices",
                    "http_method": "GET",
                    "params": [],
                    "return_type": "array",
                    "return_description": "A list of invoices",
                    "signature": "public getList() : array",
                },
            },
        },
    },
}

PLUGIN_SCHEMA = {
    "metadata": {
        "schema_version": "2.0.0",
        "model_count": 1,
        "plugins": ["cms"],
        "total_methods": 2,
    },
    "models": {
        "cms.cms_pages": {
            "methods": {
                "add": {
                    "category": "api",
                    "description": "Add a CMS page",
                    "http_method": "POST",
                    "params": [],
                    "return_type": "void",
                    "return_description": "",
                    "signature": "public add(array $vars)",
                },
                "getList": {
                    "category": "api",
                    "description": "Get CMS pages",
                    "http_method": "GET",
                    "params": [],
                    "return_type": "array",
                    "return_description": "",
                    "signature": "public getList() : array",
                },
            },
        },
    },
}


@pytest.fixture
def schema_dir(tmp_path):
    """Create temp schema files and return (core_path, plugin_path)."""
    core_path = tmp_path / "core.json"
    plugin_path = tmp_path / "plugin.json"
    core_path.write_text(json.dumps(CORE_SCHEMA))
    plugin_path.write_text(json.dumps(PLUGIN_SCHEMA))
    return core_path, plugin_path


@pytest.fixture
def disco(schema_dir):
    """BlestaDiscovery loaded with test schemas."""
    core_path, plugin_path = schema_dir
    return BlestaDiscovery(
        core_schema_path=core_path,
        plugin_schema_path=plugin_path,
    )


# ---------------------------------------------------------------------------
# list_models
# ---------------------------------------------------------------------------


def test_list_models_all(disco):
    models = disco.list_models()
    assert models == ["Clients", "Invoices", "cms.cms_pages"]


def test_list_models_core_only(disco):
    models = disco.list_models(source="core")
    assert models == ["Clients", "Invoices"]


def test_list_models_plugin_only(disco):
    models = disco.list_models(source="plugin")
    assert models == ["cms.cms_pages"]


def test_list_models_unknown_source(disco):
    models = disco.list_models(source="nonexistent")
    assert models == []


# ---------------------------------------------------------------------------
# list_methods
# ---------------------------------------------------------------------------


def test_list_methods(disco):
    methods = disco.list_methods("Clients")
    assert methods == ["create", "getList", "getListCount", "validateCreation"]


def test_list_methods_unknown_model(disco):
    with pytest.raises(KeyError, match="not found"):
        disco.list_methods("NonExistent")


# ---------------------------------------------------------------------------
# get_method_spec
# ---------------------------------------------------------------------------


def test_get_method_spec(disco):
    spec = disco.get_method_spec("Clients", "getList")
    assert isinstance(spec, MethodSpec)
    assert spec.model == "Clients"
    assert spec.method == "getList"
    assert spec.http_method == "GET"
    assert spec.category == "api"
    assert spec.description == "Get a list of clients"
    assert spec.return_type == "array"
    assert spec.source == "core"
    assert len(spec.params) == 1
    assert spec.params[0]["name"] == "status"


def test_get_method_spec_plugin(disco):
    spec = disco.get_method_spec("cms.cms_pages", "add")
    assert spec.source == "plugin"
    assert spec.http_method == "POST"


def test_get_method_spec_internal(disco):
    spec = disco.get_method_spec("Clients", "validateCreation")
    assert spec.category == "internal"
    assert spec.http_method is None


def test_get_method_spec_unknown_model(disco):
    with pytest.raises(KeyError, match="Model.*not found"):
        disco.get_method_spec("Unknown", "getList")


def test_get_method_spec_unknown_method(disco):
    with pytest.raises(KeyError, match="Method.*not found"):
        disco.get_method_spec("Clients", "nonExistent")


# ---------------------------------------------------------------------------
# resolve_http_method
# ---------------------------------------------------------------------------


def test_resolve_http_method(disco):
    assert disco.resolve_http_method("Clients", "getList") == "GET"
    assert disco.resolve_http_method("Clients", "create") == "POST"


def test_resolve_http_method_default(disco):
    assert disco.resolve_http_method("Unknown", "x") == "POST"
    assert disco.resolve_http_method("Unknown", "x", "GET") == "GET"


def test_resolve_http_method_missing_method(disco):
    assert disco.resolve_http_method("Clients", "nonExistent") == "POST"


def test_resolve_http_method_null_in_schema(disco):
    """Internal methods have http_method=None in schema, should use default."""
    assert disco.resolve_http_method("Clients", "validateCreation") == "POST"


# ---------------------------------------------------------------------------
# suggest_pagination_pair
# ---------------------------------------------------------------------------


def test_suggest_pagination_pair(disco):
    assert disco.suggest_pagination_pair("Clients", "getList") == "getListCount"


def test_suggest_pagination_pair_no_pair(disco):
    assert disco.suggest_pagination_pair("Clients", "create") is None


def test_suggest_pagination_pair_unknown_model(disco):
    assert disco.suggest_pagination_pair("Unknown") is None


def test_suggest_pagination_pair_no_pagination_key(disco):
    """Invoices model has no pagination key in test schema."""
    assert disco.suggest_pagination_pair("Invoices") is None


# ---------------------------------------------------------------------------
# generate_capabilities_report
# ---------------------------------------------------------------------------


def test_capabilities_report_markdown(disco):
    report = disco.generate_capabilities_report(output_format="markdown")
    assert "# Blesta API Capabilities Report" in report
    assert "## Clients" in report
    assert "## Invoices" in report
    assert "## cms.cms_pages (plugin)" in report
    assert "`getList`" in report
    assert "`create`" in report
    # Internal methods should not appear
    assert "validateCreation" not in report


def test_capabilities_report_markdown_shows_model_description(disco):
    report = disco.generate_capabilities_report(output_format="markdown")
    assert "## Clients\n\nClient management\n" in report
    # A model without a description gets no blank paragraph.
    assert "## Invoices\n\n- `" in report


def test_capabilities_report_json_includes_description(disco):
    entries = json.loads(disco.generate_capabilities_report(output_format="json"))
    by_model = {e["model"]: e for e in entries}
    assert by_model["Clients"]["description"] == "Client management"
    assert by_model["Invoices"]["description"] == ""


def test_capabilities_report_no_version_line_without_metadata(disco):
    report = disco.generate_capabilities_report(output_format="markdown")
    assert "Schema extracted from Blesta" not in report


def test_capabilities_report_shows_blesta_version(tmp_path):
    core_path = tmp_path / "core.json"
    core_path.write_text(
        json.dumps({**CORE_SCHEMA, "metadata": {"blesta_version": "6.0.4"}})
    )
    d = BlestaDiscovery(core_schema_path=core_path, plugin_schema_path=core_path)
    report = d.generate_capabilities_report(output_format="markdown")
    assert "Schema extracted from Blesta 6.0.4." in report


# ---------------------------------------------------------------------------
# get_schema_metadata
# ---------------------------------------------------------------------------


def test_get_schema_metadata_unknown_source(disco):
    assert disco.get_schema_metadata("unknown") == {}


def test_get_schema_metadata_without_version(disco):
    assert "blesta_version" not in disco.get_schema_metadata("core")


def test_get_schema_metadata_returns_copy(tmp_path):
    core_path = tmp_path / "core.json"
    plugin_path = tmp_path / "plugin.json"
    core_path.write_text(
        json.dumps({**CORE_SCHEMA, "metadata": {"blesta_version": "6.0.4"}})
    )
    plugin_path.write_text(
        json.dumps({**PLUGIN_SCHEMA, "metadata": {"plugin_versions": {"cms": "4.0.1"}}})
    )
    d = BlestaDiscovery(core_schema_path=core_path, plugin_schema_path=plugin_path)
    meta = d.get_schema_metadata("core")
    assert meta == {"blesta_version": "6.0.4"}
    meta["blesta_version"] = "mutated"
    assert d.get_schema_metadata()["blesta_version"] == "6.0.4"
    assert d.get_schema_metadata("plugin")["plugin_versions"] == {"cms": "4.0.1"}


def test_bundled_schema_metadata_is_blesta_6():
    d = BlestaDiscovery()
    assert d.get_schema_metadata("core")["blesta_version"].startswith("6.")
    assert "support_manager" in d.get_schema_metadata("plugin")["plugin_versions"]


def test_capabilities_report_json(disco):
    report = disco.generate_capabilities_report(output_format="json")
    data = json.loads(report)
    assert isinstance(data, list)
    model_names = [m["model"] for m in data]
    assert "Clients" in model_names
    assert "cms.cms_pages" in model_names


# ---------------------------------------------------------------------------
# generate_ai_index
# ---------------------------------------------------------------------------


def test_generate_ai_index(disco, tmp_path):
    out = tmp_path / "index.jsonl"
    count = disco.generate_ai_index(out)
    assert count > 0

    lines = out.read_text().strip().splitlines()
    assert len(lines) == count

    first = json.loads(lines[0])
    assert "model" in first
    assert "method" in first
    assert "http_method" in first
    assert "description" in first


def test_ai_index_excludes_internal(disco, tmp_path):
    out = tmp_path / "index.jsonl"
    disco.generate_ai_index(out)

    lines = out.read_text().strip().splitlines()
    for line in lines:
        entry = json.loads(line)
        assert entry["method"] != "validateCreation"


# ---------------------------------------------------------------------------
# Graceful fallback on missing schemas
# ---------------------------------------------------------------------------


def test_missing_core_schema(tmp_path):
    """Graceful fallback if core schema is missing."""
    plugin_path = tmp_path / "plugin.json"
    plugin_path.write_text(json.dumps(PLUGIN_SCHEMA))

    disco = BlestaDiscovery(
        core_schema_path=tmp_path / "nonexistent.json",
        plugin_schema_path=plugin_path,
    )
    models = disco.list_models()
    assert "cms.cms_pages" in models
    assert "Clients" not in models


def test_missing_both_schemas(tmp_path):
    """Graceful fallback if both schemas are missing."""
    disco = BlestaDiscovery(
        core_schema_path=tmp_path / "nope1.json",
        plugin_schema_path=tmp_path / "nope2.json",
    )
    assert disco.list_models() == []


def test_invalid_json_schema(tmp_path):
    """Graceful fallback if schema has invalid JSON."""
    bad = tmp_path / "bad.json"
    bad.write_text("{invalid json")

    disco = BlestaDiscovery(
        core_schema_path=bad,
        plugin_schema_path=tmp_path / "nope.json",
    )
    assert disco.list_models() == []


# ---------------------------------------------------------------------------
# Lazy loading
# ---------------------------------------------------------------------------


def test_lazy_loading(schema_dir):
    """Registry is not loaded until first access."""
    core_path, plugin_path = schema_dir
    disco = BlestaDiscovery(
        core_schema_path=core_path,
        plugin_schema_path=plugin_path,
    )
    assert disco._registry is None  # not loaded yet
    disco.list_models()
    assert disco._registry is not None  # loaded after first call


# ---------------------------------------------------------------------------
# Integration with bundled schemas
# ---------------------------------------------------------------------------


def test_default_schemas_load():
    """Bundled schemas load via importlib.resources without error."""
    disco = BlestaDiscovery()
    models = disco.list_models()
    # Schemas are bundled inside the package, should always have models
    assert len(models) > 0


def test_bundled_schemas_via_importlib_resources():
    """Schemas are loadable via importlib.resources (pip-install path)."""
    from blesta_sdk._discovery import _bundled_schema_text

    text = _bundled_schema_text("blesta_api_schema.json")
    assert text is not None
    data = json.loads(text)
    assert "models" in data
    assert len(data["models"]) > 0

    plugin_text = _bundled_schema_text("blesta_plugin_schema.json")
    assert plugin_text is not None
    plugin_data = json.loads(plugin_text)
    assert "models" in plugin_data


def test_bundled_schema_missing_file():
    """_bundled_schema_text returns None for non-existent files."""
    from blesta_sdk._discovery import _bundled_schema_text

    assert _bundled_schema_text("nonexistent.json") is None


def test_load_bundled_schema_none_text(caplog):
    """_load_bundled_schema logs a warning when _bundled_schema_text returns None.

    Covers _discovery.py lines 158-159.
    """
    from blesta_sdk._discovery import BlestaDiscovery

    disco = BlestaDiscovery()
    disco._registry = {}
    disco._source_map = {}
    disco._pagination_map = {}

    with (
        patch("blesta_sdk.discovery.registry._bundled_schema_text", return_value=None),
        caplog.at_level(logging.WARNING),
    ):
        disco._load_bundled_schema("nonexistent.json", "core")

    assert any("not found" in r.message for r in caplog.records)


def test_load_bundled_schema_invalid_json(caplog):
    """_load_bundled_schema logs a warning and returns on JSONDecodeError.

    Covers _discovery.py lines 162-164.
    """
    import logging

    from blesta_sdk._discovery import BlestaDiscovery

    disco = BlestaDiscovery()
    disco._registry = {}
    disco._source_map = {}
    disco._pagination_map = {}

    with (
        patch(
            "blesta_sdk.discovery.registry._bundled_schema_text",
            return_value="not valid json {{{",
        ),
        caplog.at_level(logging.WARNING),
    ):
        disco._load_bundled_schema("bad.json", "core")

    assert any("Invalid JSON" in r.message for r in caplog.records)


def test_method_spec_is_frozen():
    """MethodSpec is a frozen dataclass."""
    spec = MethodSpec(
        model="X",
        method="y",
        http_method="GET",
        category="api",
        description="test",
    )
    with pytest.raises(AttributeError):
        # Deliberate write to a frozen dataclass: checks that it raises.
        spec.model = "Z"  # pyright: ignore[reportAttributeAccessIssue]


# ---------------------------------------------------------------------------
# _infer_http_method
# ---------------------------------------------------------------------------


class TestInferHttpMethod:
    """Tests for the prefix-based HTTP method heuristic."""

    def test_get_prefixes(self):
        from blesta_sdk._discovery import _infer_http_method

        assert _infer_http_method("getList") == "GET"
        assert _infer_http_method("get") == "GET"
        assert _infer_http_method("countAll") == "GET"
        assert _infer_http_method("searchClients") == "GET"

    def test_post_prefixes(self):
        from blesta_sdk._discovery import _infer_http_method

        assert _infer_http_method("create") == "POST"
        assert _infer_http_method("addPackage") == "POST"
        assert _infer_http_method("renewService") == "POST"
        assert _infer_http_method("processPayment") == "POST"
        assert _infer_http_method("sendNotification") == "POST"
        assert _infer_http_method("verifyEmail") == "POST"

    def test_put_prefixes(self):
        from blesta_sdk._discovery import _infer_http_method

        assert _infer_http_method("editClient") == "PUT"
        assert _infer_http_method("updateSettings") == "PUT"
        assert _infer_http_method("setStatus") == "PUT"

    def test_delete_prefixes(self):
        from blesta_sdk._discovery import _infer_http_method

        assert _infer_http_method("deleteInvoice") == "DELETE"
        assert _infer_http_method("removePackage") == "DELETE"
        assert _infer_http_method("unsetValue") == "DELETE"
        assert _infer_http_method("cancelService") == "DELETE"

    def test_ambiguous_returns_none(self):
        from blesta_sdk._discovery import _infer_http_method

        assert _infer_http_method("doSomething") is None
        assert _infer_http_method("validateCreation") is None
        assert _infer_http_method("run") is None

    def test_case_insensitive(self):
        from blesta_sdk._discovery import _infer_http_method

        assert _infer_http_method("GetList") == "GET"
        assert _infer_http_method("CREATE") == "POST"
        assert _infer_http_method("EDIT") == "PUT"
        assert _infer_http_method("DELETE") == "DELETE"


# ---------------------------------------------------------------------------
# _get_discovery module-level singleton (Fix A)
# ---------------------------------------------------------------------------


def test_get_discovery_singleton():
    """Module-level _get_discovery returns the same instance."""
    from blesta_sdk._discovery import _get_discovery

    _get_discovery.cache_clear()
    d1 = _get_discovery()
    d2 = _get_discovery()
    assert d1 is d2
    _get_discovery.cache_clear()


# ---------------------------------------------------------------------------
# OSError handling in _load_schema_file (Fix B)
# ---------------------------------------------------------------------------


def test_schema_path_is_directory(tmp_path):
    """Passing a directory as schema path degrades gracefully."""
    plugin_path = tmp_path / "plugin.json"
    plugin_path.write_text(json.dumps(PLUGIN_SCHEMA))

    disco = BlestaDiscovery(
        core_schema_path=tmp_path,  # a directory, not a file
        plugin_schema_path=plugin_path,
    )
    models = disco.list_models()
    assert "Clients" not in models
    assert "cms.cms_pages" in models


def test_schema_path_permission_error(tmp_path, monkeypatch):
    """Simulated PermissionError degrades gracefully."""
    import builtins

    real_open = builtins.open

    def mock_open(path, *args, **kwargs):
        if str(path) == str(tmp_path / "core.json"):
            raise PermissionError("denied")
        return real_open(path, *args, **kwargs)

    plugin_path = tmp_path / "plugin.json"
    plugin_path.write_text(json.dumps(PLUGIN_SCHEMA))
    # Create the file so it exists
    (tmp_path / "core.json").write_text(json.dumps(CORE_SCHEMA))

    monkeypatch.setattr(builtins, "open", mock_open)
    disco = BlestaDiscovery(
        core_schema_path=tmp_path / "core.json",
        plugin_schema_path=plugin_path,
    )
    models = disco.list_models()
    assert "Clients" not in models
    assert "cms.cms_pages" in models


# ---------------------------------------------------------------------------
# Model name collision warning (Fix C)
# ---------------------------------------------------------------------------


def test_model_collision_logs_warning(tmp_path, caplog):
    """Plugin model overwriting core model logs a warning."""
    # Plugin schema that duplicates a core model name
    colliding_plugin = {
        "metadata": {"schema_version": "2.0.0"},
        "models": {
            "Clients": {
                "methods": {
                    "getAll": {
                        "category": "api",
                        "description": "Plugin version",
                        "http_method": "GET",
                        "params": [],
                        "return_type": "array",
                        "return_description": "",
                        "signature": "",
                    }
                }
            }
        },
    }
    core_path = tmp_path / "core.json"
    plugin_path = tmp_path / "plugin.json"
    core_path.write_text(json.dumps(CORE_SCHEMA))
    plugin_path.write_text(json.dumps(colliding_plugin))

    with caplog.at_level(logging.WARNING, logger="blesta_sdk.discovery.registry"):
        disco = BlestaDiscovery(
            core_schema_path=core_path,
            plugin_schema_path=plugin_path,
        )
        disco.list_models()

    assert any("Model collision detected: Clients" in m for m in caplog.messages)
    # The plugin version should have overwritten core
    methods = disco.list_methods("Clients")
    assert "getAll" in methods
    assert "getList" not in methods


# ---------------------------------------------------------------------------
# Schema structure validation (Fix D)
# ---------------------------------------------------------------------------


def test_models_not_dict(tmp_path, caplog):
    """Schema with 'models' as a list does not crash."""
    bad_schema = {"models": ["not", "a", "dict"]}
    core_path = tmp_path / "core.json"
    plugin_path = tmp_path / "plugin.json"
    core_path.write_text(json.dumps(bad_schema))
    plugin_path.write_text(json.dumps(PLUGIN_SCHEMA))

    with caplog.at_level(logging.WARNING, logger="blesta_sdk.discovery.registry"):
        disco = BlestaDiscovery(
            core_schema_path=core_path,
            plugin_schema_path=plugin_path,
        )
        models = disco.list_models()

    assert "cms.cms_pages" in models
    assert any("'models' must be a dict" in m for m in caplog.messages)


def test_methods_not_dict(tmp_path, caplog):
    """Model with 'methods' as a list skips that model without crash."""
    bad_schema = {
        "models": {
            "Broken": {"methods": ["not", "a", "dict"]},
            "Invoices": CORE_SCHEMA["models"]["Invoices"],
        }
    }
    core_path = tmp_path / "core.json"
    plugin_path = tmp_path / "plugin.json"
    core_path.write_text(json.dumps(bad_schema))
    plugin_path.write_text(json.dumps(PLUGIN_SCHEMA))

    with caplog.at_level(logging.WARNING, logger="blesta_sdk.discovery.registry"):
        disco = BlestaDiscovery(
            core_schema_path=core_path,
            plugin_schema_path=plugin_path,
        )
        models = disco.list_models()

    assert "Broken" not in models
    assert "Invoices" in models
    assert any("methods for Broken must be a dict" in m for m in caplog.messages)


def test_is_loaded_and_ensure_loaded(tmp_path):
    """ensure_loaded() parses lazily and is_loaded reflects state (#103)."""
    core_path = tmp_path / "core.json"
    plugin_path = tmp_path / "plugin.json"
    core_path.write_text(json.dumps(CORE_SCHEMA))
    plugin_path.write_text(json.dumps(PLUGIN_SCHEMA))

    disco = BlestaDiscovery(core_schema_path=core_path, plugin_schema_path=plugin_path)
    assert disco.is_loaded is False
    disco.ensure_loaded()
    assert disco.is_loaded is True
    # Idempotent — a second call is a no-op and stays loaded.
    disco.ensure_loaded()
    assert disco.is_loaded is True
    assert "Clients" in disco.list_models()


# ---------------------------------------------------------------------------
# Support Manager discovery against the bundled schema (issue #108)
# ---------------------------------------------------------------------------

SUPPORT_TICKETS = "support_manager.support_manager_tickets"


class TestBundledSupportManagerDiscovery:
    """What a consumer calls to extract tickets, against the shipped schema."""

    @pytest.fixture(scope="class")
    def bundled(self):
        return BlestaDiscovery()

    def test_ticket_model_is_a_plugin_model(self, bundled):
        assert SUPPORT_TICKETS in bundled.list_models(source="plugin")
        assert SUPPORT_TICKETS in bundled.list_models()

    def test_all_support_manager_models_listed(self, bundled):
        found = [
            m for m in bundled.list_models("plugin") if m.startswith("support_manager.")
        ]
        assert len(found) == 10, found

    def test_ticket_read_methods_listed(self, bundled):
        methods = bundled.list_methods(SUPPORT_TICKETS)
        for name in ("get", "getList", "getListCount", "getTicketByCode"):
            assert name in methods

    def test_ticket_methods_resolve_http_action(self, bundled):
        # POST is the fallback default; GET proves the schema answered.
        assert bundled.resolve_http_method(SUPPORT_TICKETS, "getList") == "GET"
        assert bundled.resolve_http_method(SUPPORT_TICKETS, "get") == "GET"
        assert bundled.resolve_http_method(SUPPORT_TICKETS, "add") == "POST"
        assert bundled.resolve_http_method(SUPPORT_TICKETS, "edit") == "PUT"
        assert bundled.resolve_http_method(SUPPORT_TICKETS, "delete") == "DELETE"

    def test_ticket_list_spec_supports_client_filtering(self, bundled):
        spec = bundled.get_method_spec(SUPPORT_TICKETS, "getList")
        assert spec.source == "plugin"
        assert spec.http_method == "GET"
        assert spec.category == "api"
        assert spec.description
        assert spec.return_type
        assert spec.signature
        names = [p["name"] for p in spec.params]
        assert "client_id" in names
        assert "status" in names

    def test_ticket_get_spec(self, bundled):
        spec = bundled.get_method_spec(SUPPORT_TICKETS, "get")
        assert spec.http_method == "GET"
        assert [p["name"] for p in spec.params][0] == "ticket_id"

    def test_ticket_pagination_pair_available(self, bundled):
        assert bundled.suggest_pagination_pair(SUPPORT_TICKETS) == "getListCount"

    def test_capabilities_report_names_support_manager(self, bundled):
        report = bundled.generate_capabilities_report()
        assert SUPPORT_TICKETS in report

    def test_ai_index_includes_ticket_methods(self, bundled, tmp_path):
        path = tmp_path / "index.jsonl"
        bundled.generate_ai_index(path)
        entries = [json.loads(line) for line in path.read_text().splitlines()]
        ticket_methods = {e["method"] for e in entries if e["model"] == SUPPORT_TICKETS}
        assert "getList" in ticket_methods
        assert all(
            e["source"] == "plugin"
            for e in entries
            if e["model"].startswith("support_manager.")
        )


# ---------------------------------------------------------------------------
# Model names are matched case-insensitively (#155)
# ---------------------------------------------------------------------------


class TestModelNameLookup:
    """Callers write models as the URL does; the core schema keys class names."""

    @pytest.fixture(scope="class")
    def bundled(self):
        return BlestaDiscovery()

    @pytest.mark.parametrize("name", ["clients", "Clients", "CLIENTS"])
    def test_core_model_resolves_any_case(self, bundled, name):
        # The name heuristic cannot classify clearClientCache; the schema can.
        sentinel = "_UNRESOLVED_"
        assert bundled.resolve_http_method(name, "clearClientCache", sentinel) == (
            "DELETE"
        )

    def test_snake_case_core_model_resolves(self, bundled):
        assert bundled.resolve_http_method("report_manager", "fetchAll", "X") == "GET"

    def test_lookups_return_the_schema_key(self, bundled):
        assert bundled.get_method_spec("clients", "getList").model == "Clients"
        assert bundled.list_methods("clients") == bundled.list_methods("Clients")
        assert bundled.suggest_pagination_pair("clients") == "getListCount"

    @pytest.mark.parametrize(
        "name", [SUPPORT_TICKETS, "Support_Manager.Support_Manager_Tickets"]
    )
    def test_plugin_model_resolves(self, bundled, name):
        sentinel = "_UNRESOLVED_"
        assert bundled.resolve_http_method(name, "checkLoopBack", sentinel) == "GET"
        assert bundled.get_method_spec(name, "getList").model == SUPPORT_TICKETS

    def test_unknown_model_still_misses(self, bundled):
        assert bundled.resolve_http_method("nosuchmodel", "getList", "X") == "X"
        with pytest.raises(KeyError, match="nosuchmodel"):
            bundled.list_methods("nosuchmodel")


# ---------------------------------------------------------------------------
# Model descriptions (#151)
# ---------------------------------------------------------------------------


def test_describe_models(disco):
    assert disco.describe_models() == [
        {"model": "Clients", "source": "core", "description": "Client management"},
        {"model": "Invoices", "source": "core", "description": ""},
        {"model": "cms.cms_pages", "source": "plugin", "description": ""},
    ]


def test_describe_models_filters_by_source(disco):
    assert [m["model"] for m in disco.describe_models("plugin")] == ["cms.cms_pages"]


def test_get_model_description(disco):
    assert disco.get_model_description("Clients") == "Client management"
    assert disco.get_model_description("Invoices") == ""


def test_get_model_description_unknown(disco):
    with pytest.raises(KeyError, match="Nope"):
        disco.get_model_description("Nope")


class TestBundledModelDescriptions:
    """The shipped schemas carry the class docblock text from Blesta 6.0.6."""

    @pytest.fixture(scope="class")
    def bundled(self):
        return BlestaDiscovery()

    def test_core_model_description(self, bundled):
        assert bundled.get_model_description("Accounts").startswith(
            "Accounts contain both ACH and Credit Card account information."
        )

    def test_plugin_model_description(self, bundled):
        assert bundled.get_model_description(SUPPORT_TICKETS) == (
            "SupportManagerTickets model"
        )

    def test_description_lookup_ignores_case(self, bundled):
        assert bundled.get_model_description("accounts") == (
            bundled.get_model_description("Accounts")
        )

    def test_every_model_has_the_key(self, bundled):
        described = bundled.describe_models()
        assert len(described) == len(bundled.list_models())
        assert all(isinstance(m["description"], str) for m in described)
