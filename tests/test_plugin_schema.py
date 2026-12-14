# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 John W. O'Grady
"""Tests for the Blesta plugin schema PHP parser.

Two groups:
1. Parser unit tests — mocked PHP fixtures, no network.
2. Schema validation tests — validate the committed JSON file.
3. I/O layer tests — mocked orchestration and CLI.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from tools.extract_plugin_schema import (
    PLUGIN_REGISTRY,
    _detect_pagination,
    build_plugin_schema,
    fetch_with_delay,
    parse_class_description,
    parse_php_file,
)

PLUGIN_SCHEMA_PATH = (
    Path(__file__).resolve().parent.parent
    / "src"
    / "blesta_sdk"
    / "schemas"
    / "blesta_plugin_schema.json"
)


# ---------------------------------------------------------------------------
# PHP fixtures for parser unit tests
# ---------------------------------------------------------------------------

SIMPLE_METHOD_PHP = """\
<?php
class Example extends AppModel
{
    /**
     * Fetches a record by ID
     *
     * @param int $id The record ID
     * @return mixed The record object or false
     */
    public function get($id)
    {
        return $this->Record->select()->fetch();
    }
}
"""

OPTIONAL_PARAMS_PHP = """\
<?php
class Example extends AppModel
{
    /**
     * Returns a list of records
     *
     * @param int $company_id The company ID
     * @param int $page The page number
     * @param array $order Sort order
     * @return array An array of stdClass objects
     */
    public function getList(
        $company_id,
        $page = 1,
        array $order = ['date_updated' => 'desc']
    )
    {
        return [];
    }
}
"""

NO_PARAMS_PHP = """\
<?php
class Example extends AppModel
{
    /**
     * Returns the total count
     *
     * @return int The total number
     */
    public function getCount()
    {
        return 0;
    }
}
"""

MULTILINE_PARAM_PHP = """\
<?php
class Example extends AppModel
{
    /**
     * Adds a new record
     *
     * @param array $vars A list of input vars including:
     *
     *  - service_id The ID of the service
     *  - company_id The ID of the company
     *  - errors The errors encountered
     * @return stdClass The newly created object
     */
    public function add(array $vars)
    {
        return new stdClass();
    }
}
"""

MIXED_VISIBILITY_PHP = """\
<?php
class Example extends AppModel
{
    /**
     * Initialize
     */
    public function __construct()
    {
        parent::__construct();
    }

    /**
     * A public method
     *
     * @param int $id The ID
     * @return mixed The result
     */
    public function get($id)
    {
        return null;
    }

    /**
     * A private helper
     *
     * @param array $vars Input vars
     * @return array Validation rules
     */
    private function getRules(array $vars)
    {
        return [];
    }

    /**
     * A protected method
     *
     * @param string $event The event name
     */
    protected function triggerEvent($event)
    {
    }
}
"""

NO_DOCBLOCK_PHP = """\
<?php
class Example extends AppModel
{
    public function undocumented($id)
    {
        return null;
    }

    /**
     * A documented method
     *
     * @param int $id The record ID
     * @return mixed The record
     */
    public function get($id)
    {
        return null;
    }
}
"""

RETURN_TYPE_HINT_PHP = """\
<?php
class Example extends AppModel
{
    /**
     * Checks availability
     *
     * @param string $domain The domain name
     * @return bool True if available
     */
    public function checkAvailability($domain): bool
    {
        return true;
    }
}
"""

NULLABLE_TYPE_PHP = """\
<?php
class Example extends AppModel
{
    /**
     * Gets a record with optional company
     *
     * @param string $tld The TLD
     * @param int $company_id The company ID
     * @return mixed A TLD object or null
     */
    public function get($tld, $company_id = null)
    {
        return null;
    }
}
"""

MULTIPLE_METHODS_PHP = """\
<?php
class Example extends AppModel
{
    /**
     * Adds a record
     *
     * @param array $vars Input variables
     * @return int The new record ID
     */
    public function add(array $vars)
    {
        return 1;
    }

    /**
     * Edits a record
     *
     * @param int $id The record ID
     * @param array $vars Updated variables
     */
    public function edit($id, array $vars)
    {
    }

    /**
     * Deletes a record
     *
     * @param int $id The record ID
     */
    public function delete($id)
    {
    }
}
"""

NO_RETURN_DESC_PHP = """\
<?php
class Example extends AppModel
{
    /**
     * Removes a record
     *
     * @param int $id The record ID to remove
     */
    public function delete($id)
    {
    }
}
"""

SUB_FIELDS_PHP = """\
<?php
class Example extends AppModel
{
    /**
     * Adds a new TLD
     *
     * @param array $vars An array of input data including:
     *
     *  - tld The TLD to add
     *  - ns A numerically indexed array of nameservers
     *  - company_id The ID of the company (optional)
     * @return int The new TLD ID
     */
    public function add(array $vars)
    {
        return 1;
    }
}
"""

DASH_IN_DESCRIPTION_PHP = """\
<?php
class Example extends AppModel
{
    /**
     * Fetches a record - or null
     *
     * @param int $id The record ID
     * @return mixed The record or null
     */
    public function get($id)
    {
        return null;
    }
}
"""

CLASSIFICATION_PHP = """\
<?php
class Example extends AppModel
{
    /**
     * Gets a record
     *
     * @param int $id The ID
     * @return mixed The record
     */
    public function get($id)
    {
        return null;
    }

    /**
     * Adds a record
     *
     * @param array $vars Input variables
     * @return int The new ID
     */
    public function add(array $vars)
    {
        return 1;
    }

    /**
     * Validates input data
     *
     * @param array $vars Input variables
     * @return bool True if valid
     */
    public function validateData(array $vars)
    {
        return true;
    }
}
"""


# ---------------------------------------------------------------------------
# Parser unit tests
# ---------------------------------------------------------------------------


class TestParsePhpFileSimple:
    def test_single_method_extracted(self):
        methods = parse_php_file(SIMPLE_METHOD_PHP)
        assert "get" in methods

    def test_description(self):
        methods = parse_php_file(SIMPLE_METHOD_PHP)
        assert methods["get"]["description"] == "Fetches a record by ID"

    def test_return_type(self):
        methods = parse_php_file(SIMPLE_METHOD_PHP)
        assert methods["get"]["return_type"] == "mixed"

    def test_return_description(self):
        methods = parse_php_file(SIMPLE_METHOD_PHP)
        assert "record object" in methods["get"]["return_description"]

    def test_param_details(self):
        methods = parse_php_file(SIMPLE_METHOD_PHP)
        param = methods["get"]["params"][0]
        assert param["name"] == "id"
        assert param["type"] == "int"
        assert param["required"] is True
        assert param["default"] is None
        assert "record ID" in param["description"]

    def test_signature(self):
        methods = parse_php_file(SIMPLE_METHOD_PHP)
        sig = methods["get"]["signature"]
        assert sig.startswith("public get(")
        assert ": mixed" in sig


class TestParsePhpFileOptionalParams:
    def test_param_count(self):
        methods = parse_php_file(OPTIONAL_PARAMS_PHP)
        assert len(methods["getList"]["params"]) == 3

    def test_required_param(self):
        methods = parse_php_file(OPTIONAL_PARAMS_PHP)
        p = methods["getList"]["params"][0]
        assert p["name"] == "company_id"
        assert p["required"] is True
        assert p["default"] is None

    def test_optional_int_default(self):
        methods = parse_php_file(OPTIONAL_PARAMS_PHP)
        p = methods["getList"]["params"][1]
        assert p["name"] == "page"
        assert p["required"] is False
        assert p["default"] == "1"

    def test_optional_array_default(self):
        methods = parse_php_file(OPTIONAL_PARAMS_PHP)
        p = methods["getList"]["params"][2]
        assert p["name"] == "order"
        assert p["required"] is False
        assert p["default"] is not None
        assert "date_updated" in p["default"]

    def test_return_type(self):
        methods = parse_php_file(OPTIONAL_PARAMS_PHP)
        assert methods["getList"]["return_type"] == "array"


class TestParsePhpFileNoParams:
    def test_empty_params(self):
        methods = parse_php_file(NO_PARAMS_PHP)
        assert methods["getCount"]["params"] == []

    def test_return_type(self):
        methods = parse_php_file(NO_PARAMS_PHP)
        assert methods["getCount"]["return_type"] == "int"


class TestParsePhpFileMultilineParam:
    def test_sub_fields_extracted(self):
        methods = parse_php_file(MULTILINE_PARAM_PHP)
        param = methods["add"]["params"][0]
        assert "fields" in param
        field_names = [f["name"] for f in param["fields"]]
        assert "service_id" in field_names
        assert "company_id" in field_names

    def test_description_is_summary(self):
        methods = parse_php_file(MULTILINE_PARAM_PHP)
        param = methods["add"]["params"][0]
        assert "including" in param["description"]
        assert "service_id" not in param["description"]


class TestParsePhpFileVisibility:
    def test_skips_construct(self):
        methods = parse_php_file(MIXED_VISIBILITY_PHP)
        assert "__construct" not in methods

    def test_skips_private(self):
        methods = parse_php_file(MIXED_VISIBILITY_PHP)
        assert "getRules" not in methods

    def test_skips_protected(self):
        methods = parse_php_file(MIXED_VISIBILITY_PHP)
        assert "triggerEvent" not in methods

    def test_keeps_public(self):
        methods = parse_php_file(MIXED_VISIBILITY_PHP)
        assert "get" in methods


class TestParsePhpFileNoDocblock:
    def test_skips_undocumented(self):
        methods = parse_php_file(NO_DOCBLOCK_PHP)
        assert "undocumented" not in methods

    def test_keeps_documented(self):
        methods = parse_php_file(NO_DOCBLOCK_PHP)
        assert "get" in methods


class TestParsePhpFileReturnHint:
    def test_return_type_from_docblock(self):
        methods = parse_php_file(RETURN_TYPE_HINT_PHP)
        assert methods["checkAvailability"]["return_type"] == "bool"


class TestParsePhpFileNullable:
    def test_nullable_default(self):
        methods = parse_php_file(NULLABLE_TYPE_PHP)
        p = methods["get"]["params"][1]
        assert p["name"] == "company_id"
        assert p["required"] is False
        assert p["default"] == "null"


class TestParsePhpFileMultipleMethods:
    def test_all_methods_extracted(self):
        methods = parse_php_file(MULTIPLE_METHODS_PHP)
        assert set(methods.keys()) == {"add", "edit", "delete"}

    def test_method_structures(self):
        methods = parse_php_file(MULTIPLE_METHODS_PHP)
        for name, method in methods.items():
            assert "description" in method, f"{name} missing description"
            assert "signature" in method
            assert "params" in method
            assert "return_type" in method
            assert "return_description" in method
            assert isinstance(method["params"], list)


class TestParsePhpFileNoReturnDesc:
    def test_no_return_type(self):
        methods = parse_php_file(NO_RETURN_DESC_PHP)
        assert methods["delete"]["return_type"] == ""

    def test_empty_return_description(self):
        methods = parse_php_file(NO_RETURN_DESC_PHP)
        assert methods["delete"]["return_description"] == ""


class TestParsePhpFileSubFields:
    def test_fields_extracted(self):
        methods = parse_php_file(SUB_FIELDS_PHP)
        param = methods["add"]["params"][0]
        assert "fields" in param
        assert len(param["fields"]) == 3
        assert param["fields"][0]["name"] == "tld"
        assert "TLD to add" in param["fields"][0]["description"]

    def test_description_is_summary_only(self):
        methods = parse_php_file(SUB_FIELDS_PHP)
        param = methods["add"]["params"][0]
        assert (
            "tld" not in param["description"].lower()
            or "including" in param["description"].lower()
        )
        assert "- tld" not in param["description"]

    def test_no_fields_without_sub_field_markers(self):
        methods = parse_php_file(SIMPLE_METHOD_PHP)
        param = methods["get"]["params"][0]
        assert "fields" not in param

    def test_dash_in_description_not_treated_as_field(self):
        methods = parse_php_file(DASH_IN_DESCRIPTION_PHP)
        assert "get" in methods
        param = methods["get"]["params"][0]
        assert "fields" not in param


class TestParsePhpFileClassification:
    def test_api_get_method(self):
        methods = parse_php_file(CLASSIFICATION_PHP)
        assert methods["get"]["category"] == "api"
        assert methods["get"]["http_method"] == "GET"

    def test_api_add_method(self):
        methods = parse_php_file(CLASSIFICATION_PHP)
        assert methods["add"]["category"] == "api"
        assert methods["add"]["http_method"] == "POST"

    def test_internal_validate_method(self):
        methods = parse_php_file(CLASSIFICATION_PHP)
        assert methods["validateData"]["category"] == "internal"
        assert methods["validateData"]["http_method"] is None


# ---------------------------------------------------------------------------
# Schema validation tests (validate the committed JSON)
# ---------------------------------------------------------------------------


class TestPluginSchemaFile:
    @pytest.fixture(scope="class")
    def schema(self):
        assert (
            PLUGIN_SCHEMA_PATH.exists()
        ), f"Schema file not found: {PLUGIN_SCHEMA_PATH}"
        with open(PLUGIN_SCHEMA_PATH) as f:
            return json.load(f)

    def test_schema_file_exists(self):
        assert PLUGIN_SCHEMA_PATH.exists()

    def test_schema_is_valid_json(self):
        with open(PLUGIN_SCHEMA_PATH) as f:
            data = json.load(f)
        assert isinstance(data, dict)

    def test_schema_has_metadata(self, schema):
        meta = schema["metadata"]
        assert "source_type" in meta
        assert "extracted_at" in meta
        assert "schema_version" in meta
        assert "model_count" in meta
        assert "total_methods" in meta
        assert "plugins" in meta
        assert meta["source_type"] == "release_php_docblocks"
        assert meta["schema_version"] == "2.0.0"

    def test_schema_records_versions(self, schema):
        meta = schema["metadata"]
        assert meta["blesta_version"].startswith("6.")
        assert set(meta["plugin_versions"]) == set(meta["plugins"])

    def test_bundled_plugins_present(self, schema):
        for plugin in ["support_manager", "order", "domains"]:
            assert plugin in schema["metadata"]["plugins"]

    def test_schema_has_inference_metadata(self, schema):
        inference = schema["metadata"]["inference"]
        assert "http_method" in inference
        assert "category" in inference
        assert inference["http_method"]["source"] == "prefix_rules_v1"

    def test_plugin_model_count(self, schema):
        assert schema["metadata"]["model_count"] >= 50

    def test_model_count_matches(self, schema):
        assert schema["metadata"]["model_count"] == len(schema["models"])

    def test_every_model_has_methods(self, schema):
        for name, model in schema["models"].items():
            assert "methods" in model, f"{name} missing 'methods'"
            assert len(model["methods"]) > 0, f"{name} has no methods"

    def test_method_structure(self, schema):
        for model_name in [
            "domains.domains_domains",
            "webhooks.webhooks_webhooks",
        ]:
            assert model_name in schema["models"], f"{model_name} not in schema"
            model = schema["models"][model_name]
            for method_name, method in model["methods"].items():
                assert (
                    "description" in method
                ), f"{model_name}.{method_name} missing description"
                assert "signature" in method
                assert "params" in method
                assert "return_type" in method
                assert "category" in method
                assert "http_method" in method
                assert method["category"] in ("api", "internal")
                assert isinstance(method["params"], list)

    def test_known_methods_exist(self, schema):
        known = {
            "domains.domains_domains": [
                "getAll",
                "getList",
                "getListCount",
            ],
            "domains.domains_tlds": ["getList", "get", "add"],
            "cms.cms_pages": ["add", "edit"],
            "softaculous.softaculous_queued_services": [
                "add",
                "get",
                "delete",
            ],
            "webhooks.webhooks_webhooks": ["add", "edit"],
        }
        for model_name, method_names in known.items():
            model = schema["models"][model_name]
            for method_name in method_names:
                assert (
                    method_name in model["methods"]
                ), f"{model_name}.{method_name} not found"

    def test_schema_is_deterministic(self):
        with open(PLUGIN_SCHEMA_PATH) as f:
            raw = f.read()
        data = json.loads(raw)
        reserialized = json.dumps(data, separators=(",", ":"), sort_keys=True)
        assert raw == reserialized, "Schema file is not deterministically sorted"

    def test_no_construct_methods(self, schema):
        for model_name, model in schema["models"].items():
            assert (
                "__construct" not in model["methods"]
            ), f"{model_name} contains __construct"

    def test_model_keys_use_dot_notation(self, schema):
        for key in schema["models"]:
            assert re.match(
                r"\w+\.\w+", key
            ), f"Model key '{key}' does not use dot notation"

    def test_pagination_metadata(self, schema):
        # domains.domains_domains has getList/getListCount
        domains = schema["models"]["domains.domains_domains"]
        assert "pagination" in domains
        assert "getList" in domains["pagination"]
        assert domains["pagination"]["getList"] == "getListCount"

    def test_fields_only_when_present(self, schema):
        for model_name, model in schema["models"].items():
            for method_name, method in model["methods"].items():
                for param in method["params"]:
                    if "fields" in param:
                        msg = f"{model_name}.{method_name}.{param['name']}"
                        assert len(param["fields"]) > 0, f"{msg} has empty fields"


# ---------------------------------------------------------------------------
# I/O layer tests
# ---------------------------------------------------------------------------

PLUGIN_PHP_SOURCE = """\
<?php
class CmsPages extends AppModel
{
    /**
     * Get all CMS pages
     *
     * @return array A list of pages
     */
    public function getList() : array
    {
        return [];
    }

    /**
     * Get total page count
     *
     * @return int The count
     */
    public function getListCount() : int
    {
        return 0;
    }
}
"""


class TestPluginFetchWithDelay:
    def test_fetch_with_delay(self):
        mock_session = Mock()
        resp = Mock(text="<?php // code")
        resp.raise_for_status = Mock()
        mock_session.get.return_value = resp
        with patch("tools.extract_plugin_schema.time.sleep"):
            result = fetch_with_delay("http://x.com", mock_session, delay=0)
        assert result == "<?php // code"

    def test_fetch_with_delay_raises(self):
        mock_session = Mock()
        mock_session.get.side_effect = RuntimeError("network error")
        with pytest.raises(RuntimeError, match="network error"):
            fetch_with_delay("http://x.com", mock_session)


class TestPluginDetectPagination:
    def test_pagination_pair_found(self):
        methods = {"getList": {}, "getListCount": {}, "add": {}}
        assert _detect_pagination(methods) == {"getList": "getListCount"}

    def test_no_pagination(self):
        assert _detect_pagination({"add": {}, "edit": {}}) == {}


class TestBuildPluginSchema:
    def test_build_plugin_schema_success(self):
        def fetch_fn(url):
            return PLUGIN_PHP_SOURCE

        schema = build_plugin_schema(fetch_fn)
        assert "metadata" in schema
        assert "models" in schema
        assert schema["metadata"]["schema_version"] == "2.0.0"
        assert schema["metadata"]["model_count"] > 0
        assert schema["metadata"]["total_methods"] > 0

    def test_build_plugin_schema_fetch_failure(self):
        def fetch_fn(url):
            raise RuntimeError("fail")

        schema = build_plugin_schema(fetch_fn)
        assert schema["metadata"]["model_count"] == 0
        assert schema["models"] == {}

    def test_build_plugin_schema_empty_methods(self):
        def fetch_fn(url):
            return "<?php\nclass Foo {}\n"

        schema = build_plugin_schema(fetch_fn)
        assert schema["metadata"]["model_count"] == 0

    def test_build_plugin_schema_pagination_detected(self):
        def fetch_fn(url):
            return PLUGIN_PHP_SOURCE

        schema = build_plugin_schema(fetch_fn)
        for model_data in schema["models"].values():
            methods = model_data.get("methods", {})
            if "getList" in methods and "getListCount" in methods:
                assert "pagination" in model_data
                assert model_data["pagination"]["getList"] == "getListCount"


# ---------------------------------------------------------------------------
# The extraction floor (issue #111)
# ---------------------------------------------------------------------------

UNRECOGNISED_PHP_SOURCE = """\
<?php
class CmsPages extends AppModel
{
    public function getList()
    {
        return [];
    }
}
"""

REGISTRY_MODEL_COUNT = sum(len(models) for models in PLUGIN_REGISTRY.values())


def _plugin_schema_file(path, model_count):
    """Write a minimal previous-run schema so the floor has a baseline."""
    path.write_text(
        json.dumps(
            {
                "metadata": {"model_count": model_count},
                "models": {f"p.model{i}": {} for i in range(model_count)},
            }
        )
    )
    return path


def _run_plugin_main(argv, source_for_url):
    """Run extract_plugin_schema.main() with the network mocked out."""
    from tools.extract_plugin_schema import main

    def get_side_effect(url, **kwargs):
        resp = Mock(text=source_for_url(url))
        resp.raise_for_status = Mock()
        return resp

    mock_session = Mock()
    mock_session.get.side_effect = get_side_effect
    mock_session.headers = {}

    with (
        patch("sys.argv", ["extract_plugin_schema", *argv]),
        patch("tools.extract_plugin_schema.time.sleep"),
        patch("requests.Session", return_value=mock_session),
    ):
        main()


class TestPluginMainFloorExits:
    def test_unrecognised_sources_exit_nonzero(self, tmp_path):
        """Every file 200s, none carries a docblock the parser recognises."""
        output = _plugin_schema_file(tmp_path / "out.json", REGISTRY_MODEL_COUNT)

        with pytest.raises(SystemExit) as exc:
            _run_plugin_main(
                ["--output", str(output)], lambda url: UNRECOGNISED_PHP_SOURCE
            )
        assert exc.value.code == 1
        meta = json.loads(output.read_text())["metadata"]
        assert meta["model_count"] == REGISTRY_MODEL_COUNT

    def test_registry_is_the_baseline_without_a_previous_schema(self, tmp_path):
        """A first run is still floored: the registry says what should be there."""
        output = tmp_path / "out.json"

        def source_for_url(url):
            # Only the cms model still parses; the rest of the registry is lost.
            return PLUGIN_PHP_SOURCE if "plugin-cms/" in url else "<?php\n"

        with pytest.raises(SystemExit) as exc:
            _run_plugin_main(["--output", str(output)], source_for_url)
        assert exc.value.code == 1
        assert not output.exists()

    def test_allow_shrink_writes_the_smaller_schema(self, tmp_path):
        output = _plugin_schema_file(tmp_path / "out.json", REGISTRY_MODEL_COUNT)

        def source_for_url(url):
            return PLUGIN_PHP_SOURCE if "plugin-cms/" in url else "<?php\n"

        _run_plugin_main(["--output", str(output), "--allow-shrink"], source_for_url)

        assert json.loads(output.read_text())["metadata"]["model_count"] == 1

    def test_dry_run_also_exits_nonzero(self, tmp_path):
        output = _plugin_schema_file(tmp_path / "out.json", REGISTRY_MODEL_COUNT)

        with pytest.raises(SystemExit) as exc:
            _run_plugin_main(
                ["--dry-run", "--output", str(output)],
                lambda url: UNRECOGNISED_PHP_SOURCE,
            )
        assert exc.value.code == 1

    def test_full_extraction_still_writes(self, tmp_path):
        output = _plugin_schema_file(tmp_path / "out.json", REGISTRY_MODEL_COUNT)

        _run_plugin_main(["--output", str(output)], lambda url: PLUGIN_PHP_SOURCE)

        meta = json.loads(output.read_text())["metadata"]
        assert meta["model_count"] == REGISTRY_MODEL_COUNT


class TestPluginMainCLI:
    def test_main_dry_run(self, capsys, tmp_path):
        from tools.extract_plugin_schema import main

        mock_session = Mock()
        resp = Mock(text=PLUGIN_PHP_SOURCE)
        resp.raise_for_status = Mock()
        mock_session.get.return_value = resp
        mock_session.headers = {}

        # A fresh output path: the bundled schema comes from a full release, so
        # a GitHub-only run against it would (correctly) trip the floor.
        argv = ["extract_plugin_schema", "--dry-run", "--output", str(tmp_path / "x")]
        with (
            patch("sys.argv", argv),
            patch("tools.extract_plugin_schema.time.sleep"),
            patch("requests.Session", return_value=mock_session),
        ):
            main()

        captured = capsys.readouterr()
        output = json.loads(captured.out)
        assert "metadata" in output
        assert "model_keys" in output

    def test_main_write_file(self, tmp_path):
        from tools.extract_plugin_schema import main

        output_file = tmp_path / "plugin.json"

        mock_session = Mock()
        resp = Mock(text=PLUGIN_PHP_SOURCE)
        resp.raise_for_status = Mock()
        mock_session.get.return_value = resp
        mock_session.headers = {}

        with (
            patch(
                "sys.argv",
                ["extract_plugin_schema", "--output", str(output_file)],
            ),
            patch("tools.extract_plugin_schema.time.sleep"),
            patch("requests.Session", return_value=mock_session),
        ):
            main()

        assert output_file.exists()
        data = json.loads(output_file.read_text())
        assert "metadata" in data
        assert "models" in data


class TestParsePhpEdgeCases:
    def test_method_without_docblock_skipped(self):
        source = """\
<?php
class Foo extends AppModel
{
    public function noDoc() : void {}
}
"""
        result = parse_php_file(source)
        assert result == {}

    def test_method_parse_exception_logged(self):
        source = """\
<?php
class Foo extends AppModel
{
    /**
     * Broken method
     */
    public function broken()
    {
    }
}
"""
        with patch(
            "tools.extract_plugin_schema._build_method_entry",
            side_effect=ValueError("parse error"),
        ):
            result = parse_php_file(source)
        assert result == {}

    def test_balanced_parens_no_close(self):
        from tools.extract_plugin_schema import _extract_balanced_parens

        # Handles missing close paren gracefully
        result = _extract_balanced_parens("(abc", 0)
        assert result == "abc"


# ---------------------------------------------------------------------------
# Support Manager ticket surface (issue #108)
# ---------------------------------------------------------------------------

TICKETS_MODEL = "support_manager.support_manager_tickets"

SUPPORT_MANAGER_MODELS = [
    "support_manager.support_manager_ai_response_analyses",
    "support_manager.support_manager_ai_tool_analyses",
    "support_manager.support_manager_ai_tool_uses",
    "support_manager.support_manager_departments",
    "support_manager.support_manager_kb_articles",
    "support_manager.support_manager_kb_categories",
    "support_manager.support_manager_responses",
    "support_manager.support_manager_settings",
    "support_manager.support_manager_staff",
    TICKETS_MODEL,
]


def _param(method, name):
    """Return the named parameter of a schema method, or None."""
    return next((p for p in method["params"] if p["name"] == name), None)


def _field_names(param):
    """Return the documented sub-field names of an array parameter."""
    return [f["name"] for f in (param or {}).get("fields", [])]


class TestSupportManagerCoverage:
    """Support Manager must stay discoverable for ticket extraction.

    Model keys are the API path segments: a request goes to
    ``/support_manager.support_manager_tickets/getList.json``. The gaps these
    tests pin are recorded in ``docs/reference/support-manager.md``.
    """

    @pytest.fixture(scope="class")
    def schema(self):
        with open(PLUGIN_SCHEMA_PATH) as f:
            return json.load(f)

    @pytest.fixture(scope="class")
    def tickets(self, schema):
        return schema["models"][TICKETS_MODEL]["methods"]

    def test_exactly_the_expected_models(self, schema):
        found = sorted(k for k in schema["models"] if k.startswith("support_manager."))
        assert found == SUPPORT_MANAGER_MODELS

    @pytest.mark.parametrize("model_key", SUPPORT_MANAGER_MODELS)
    def test_provenance_recorded(self, schema, model_key):
        model = schema["models"][model_key]
        assert model["methods"], f"{model_key} has no methods"
        basename = model_key.split(".", 1)[1]
        assert model["source"] == f"plugins/support_manager/models/{basename}.php"

    def test_ticket_read_surface(self, tickets):
        for name in ("get", "getList", "getListCount", "getTicketByCode"):
            assert name in tickets, f"{TICKETS_MODEL}.{name} missing"
            assert tickets[name]["http_method"] == "GET"
            assert tickets[name]["category"] == "api"
            assert tickets[name]["signature"]
            assert tickets[name]["return_type"]

    def test_ticket_client_filtering(self, tickets):
        # The consumer requirement: tickets for one Blesta client.
        for name in ("getList", "getListCount", "getStatusCount"):
            client_id = _param(tickets[name], "client_id")
            assert client_id is not None, f"{name} has no client_id parameter"
            assert client_id["type"] == "int"
            assert client_id["required"] is False

    def test_ticket_pagination_pair(self, schema):
        pagination = schema["models"][TICKETS_MODEL]["pagination"]
        assert pagination["getList"] == "getListCount"

    def test_ticket_status_department_and_date_metadata(self, tickets):
        status = _param(tickets["getList"], "status")
        assert status is not None and status["required"] is True
        filters = _field_names(_param(tickets["getList"], "filters"))
        for field in ("department_id", "priority", "last_reply", "assigned_staff"):
            assert field in filters, f"getList filters lost {field}"
        for name in ("getStatuses", "getPriorities", "getReplyTypes"):
            assert name in tickets

    def test_ticket_history_is_reachable(self, tickets):
        # Replies, notes and logs are the ticket history; they arrive through
        # get/getList rather than a separate replies model.
        for name in ("get", "getList"):
            assert _param(tickets[name], "get_replies") is not None
            assert _param(tickets[name], "reply_types") is not None

    def test_ticket_service_linkage_where_upstream_exposes_it(self, tickets):
        for name in ("add", "edit"):
            assert "service_id" in _field_names(
                _param(tickets[name], "vars")
            ), f"{name} no longer documents the service_id var"
        assert "validateClientService" in tickets

    def test_documented_gaps_still_hold(self, tickets):
        """Guards the gaps recorded in docs/reference/support-manager.md.

        These assert an absence upstream, so they go red when Blesta starts
        documenting the surface. Then the doc is wrong, not the schema: update
        both together.
        """
        filters = _field_names(_param(tickets["getList"], "filters"))
        assert "service_id" not in filters, (
            "upstream now documents a service_id ticket filter; "
            "update docs/reference/support-manager.md"
        )
        takes_service = [
            name
            for name, method in tickets.items()
            if method["category"] == "api" and _param(method, "service_id")
        ]
        assert takes_service == [], (
            "upstream now exposes an API method taking service_id; "
            "update docs/reference/support-manager.md"
        )
        # The ticket object has no documented field list.
        assert tickets["get"]["return_type"] == "mixed"
        assert "return_fields" not in tickets["get"]
        assert "return_fields" not in tickets["getList"]
        # reply_types' values are one docblock line, so they parse as one
        # malformed field; getReplyTypes() is the reliable source.
        assert _field_names(_param(tickets["get"], "reply_types")) == ['"reply",']


# ---------------------------------------------------------------------------
# Class descriptions (#151)
# ---------------------------------------------------------------------------


class TestParseClassDescription:
    def test_summary_and_long_description_before_tags(self):
        source = (
            "<?php\n/**\n * Accounts contain ACH and card details.\n *\n"
            " * Some accounts are stored off-site.\n *\n * @package blesta\n"
            " */\nclass Accounts extends AppModel {}\n"
        )
        assert parse_class_description(source) == (
            "Accounts contain ACH and card details. "
            "Some accounts are stored off-site."
        )

    def test_attribute_between_docblock_and_class(self):
        source = "<?php\n/**\n * Pages\n */\n#[Attr]\nfinal class Pages {}\n"
        assert parse_class_description(source) == "Pages"

    def test_file_header_separated_by_code_is_not_the_class_docblock(self):
        # As in feed_reader_feeds.php: the only docblock belongs to a
        # require_once line, not the class.
        source = (
            "<?php\n/**\n * Feed reader\n */\nrequire_once 'x.php';\n\n"
            "class FeedReaderFeeds extends FeedReaderModel {}\n"
        )
        assert parse_class_description(source) == ""

    def test_no_docblock(self):
        assert parse_class_description("<?php\nclass Foo {}\n") == ""

    def test_method_docblock_is_not_taken(self):
        source = (
            "<?php\nclass Foo\n{\n    /**\n     * Gets\n     */\n"
            "    public function get() {}\n}\n"
        )
        assert parse_class_description(source) == ""

    def test_github_builder_records_description(self):
        source = (
            "<?php\n/**\n * Pages model\n */\n" + PLUGIN_PHP_SOURCE.split("<?php", 1)[1]
        )
        schema = build_plugin_schema(lambda url: source)
        for model in schema["models"].values():
            assert model["description"] == "Pages model"
