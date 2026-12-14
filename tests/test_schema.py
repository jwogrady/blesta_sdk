# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 John W. O'Grady
"""Tests for the Blesta API schema and its parser.

Two groups:
1. Parser unit tests — mocked HTML fixtures, no network.
2. Schema validation tests — validate the committed JSON file.
3. I/O layer tests — mocked orchestration and CLI.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from tools import extract_plugin_schema, extract_schema
from tools._floor import (
    ExtractionFloorError,
    enforce_model_floor,
    previous_model_count,
)
from tools.extract_schema import (
    _detect_pagination,
    build_schema,
    fetch_with_delay,
    parse_class_page,
    parse_class_summary,
    parse_model_list,
)

SCHEMA_PATH = (
    Path(__file__).resolve().parent.parent
    / "src"
    / "blesta_sdk"
    / "schemas"
    / "blesta_api_schema.json"
)


# ---------------------------------------------------------------------------
# HTML fixtures for parser unit tests
# ---------------------------------------------------------------------------

MINIMAL_MODEL_LIST_HTML = """
<html><body>
<div class="phpdocumentor-content">
  <ul>
    <li><a href="classes/Clients.html">Clients</a></li>
    <li><a href="classes/Invoices.html">Invoices</a></li>
    <li><a href="classes/Accounts.html">Accounts</a></li>
  </ul>
</div>
</body></html>
"""

SINGLE_METHOD_HTML = """
<html><body>
<article class="phpdocumentor-element -method -public">
  <h4 class="phpdocumentor-element__name" id="method_get">
    get()
  </h4>
  <p class="phpdocumentor-summary">Fetches a client</p>
  <code class="phpdocumentor-code phpdocumentor-signature">
    <span class="phpdocumentor-signature__visibility">public</span>
    <span class="phpdocumentor-signature__name">get</span>
    <span>(</span>
    <span class="phpdocumentor-signature__argument">
      <span class="phpdocumentor-signature__argument__return-type">int</span>
      <span class="phpdocumentor-signature__argument__name">$client_id</span>
    </span>
    <span>)</span>
    <span>:</span>
    <span class="phpdocumentor-signature__response_type">mixed</span>
  </code>
  <h5 class="phpdocumentor-argument-list__heading">Parameters</h5>
  <dl class="phpdocumentor-argument-list">
    <dt class="phpdocumentor-argument-list__entry">
      <span class="phpdocumentor-signature__argument__name">$client_id</span>
      :
      <span class="phpdocumentor-signature__argument__return-type">int</span>
    </dt>
    <dd class="phpdocumentor-argument-list__definition">
      <section class="phpdocumentor-description"><p>The client ID to fetch</p></section>
    </dd>
  </dl>
  <h5 class="phpdocumentor-return-value__heading">Return values</h5>
  <span class="phpdocumentor-signature__response_type">mixed</span>
  <section class="phpdocumentor-description">
    <p>A stdClass object representing the client</p>
  </section>
</article>
</body></html>
"""

OPTIONAL_PARAMS_HTML = """
<html><body>
<article class="phpdocumentor-element -method -public">
  <h4 class="phpdocumentor-element__name" id="method_getList">
    getList()
  </h4>
  <p class="phpdocumentor-summary">Fetches a list of all clients</p>
  <code class="phpdocumentor-code phpdocumentor-signature">
    <span class="phpdocumentor-signature__visibility">public</span>
    <span class="phpdocumentor-signature__name">getList</span>
    <span>(</span>
    <span class="phpdocumentor-signature__argument">
      <span>[</span>
      <span class="phpdocumentor-signature__argument__return-type">string</span>
      <span class="phpdocumentor-signature__argument__name">$status</span>
      <span>=</span>
      <span class="phpdocumentor-signature__argument__default-value">null</span>
      <span>]</span>
    </span>
    <span class="phpdocumentor-signature__argument">
      <span>[</span>
      <span>,</span>
      <span class="phpdocumentor-signature__argument__return-type">int</span>
      <span class="phpdocumentor-signature__argument__name">$page</span>
      <span>=</span>
      <span class="phpdocumentor-signature__argument__default-value">1</span>
      <span>]</span>
    </span>
    <span>)</span>
    <span>:</span>
    <span class="phpdocumentor-signature__response_type"
    >array&lt;string|int, mixed&gt;</span>
  </code>
  <h5 class="phpdocumentor-argument-list__heading">Parameters</h5>
  <dl class="phpdocumentor-argument-list">
    <dt class="phpdocumentor-argument-list__entry">
      <span class="phpdocumentor-signature__argument__name">$status</span>
      :
      <span class="phpdocumentor-signature__argument__return-type">string</span>
      =
      <span class="phpdocumentor-signature__argument__default-value">null</span>
    </dt>
    <dd class="phpdocumentor-argument-list__definition">
      <section class="phpdocumentor-description"><p>The status type</p></section>
    </dd>
    <dt class="phpdocumentor-argument-list__entry">
      <span class="phpdocumentor-signature__argument__name">$page</span>
      :
      <span class="phpdocumentor-signature__argument__return-type">int</span>
      =
      <span class="phpdocumentor-signature__argument__default-value">1</span>
    </dt>
    <dd class="phpdocumentor-argument-list__definition">
      <section class="phpdocumentor-description">
        <p>The page to return results for</p>
      </section>
    </dd>
  </dl>
  <h5 class="phpdocumentor-return-value__heading">Return values</h5>
  <span class="phpdocumentor-signature__response_type"
  >array&lt;string|int, mixed&gt;</span>
  <section class="phpdocumentor-description">
    <p>An array of stdClass objects</p>
  </section>
</article>
</body></html>
"""

NO_PARAMS_HTML = """
<html><body>
<article class="phpdocumentor-element -method -public">
  <h4 class="phpdocumentor-element__name" id="method_getCount">
    getCount()
  </h4>
  <p class="phpdocumentor-summary">Returns the total number</p>
  <code class="phpdocumentor-code phpdocumentor-signature">
    <span class="phpdocumentor-signature__visibility">public</span>
    <span class="phpdocumentor-signature__name">getCount</span>
    <span>(</span>
    <span>)</span>
    <span>:</span>
    <span class="phpdocumentor-signature__response_type">int</span>
  </code>
  <h5 class="phpdocumentor-return-value__heading">Return values</h5>
  <span class="phpdocumentor-signature__response_type">int</span>
  <section class="phpdocumentor-description"><p>The total count</p></section>
</article>
</body></html>
"""

CONSTRUCT_AND_METHOD_HTML = """
<html><body>
<article class="phpdocumentor-element -method -public">
  <h4 class="phpdocumentor-element__name" id="method___construct">
    __construct()
  </h4>
  <p class="phpdocumentor-summary">Initialize</p>
  <code class="phpdocumentor-code phpdocumentor-signature">
    <span class="phpdocumentor-signature__visibility">public</span>
    <span class="phpdocumentor-signature__name">__construct</span>
    <span>(</span><span>)</span>
  </code>
</article>
<article class="phpdocumentor-element -method -public">
  <h4 class="phpdocumentor-element__name" id="method_add">
    add()
  </h4>
  <p class="phpdocumentor-summary">Adds a record</p>
  <code class="phpdocumentor-code phpdocumentor-signature">
    <span class="phpdocumentor-signature__visibility">public</span>
    <span class="phpdocumentor-signature__name">add</span>
    <span>(</span>
    <span class="phpdocumentor-signature__argument">
      <span class="phpdocumentor-signature__argument__return-type"
      >array&lt;string|int, mixed&gt;</span>
      <span class="phpdocumentor-signature__argument__name">$vars</span>
    </span>
    <span>)</span>
    <span>:</span>
    <span class="phpdocumentor-signature__response_type">int</span>
  </code>
  <h5 class="phpdocumentor-argument-list__heading">Parameters</h5>
  <dl class="phpdocumentor-argument-list">
    <dt class="phpdocumentor-argument-list__entry">
      <span class="phpdocumentor-signature__argument__name">$vars</span>
      :
      <span class="phpdocumentor-signature__argument__return-type"
      >array&lt;string|int, mixed&gt;</span>
    </dt>
    <dd class="phpdocumentor-argument-list__definition">
      <section class="phpdocumentor-description"><p>The input vars</p></section>
    </dd>
  </dl>
</article>
</body></html>
"""

SUB_FIELDS_HTML = """
<html><body>
<article class="phpdocumentor-element -method -public">
  <h4 class="phpdocumentor-element__name" id="method_addAch">
    addAch()
  </h4>
  <p class="phpdocumentor-summary">Records an ACH account</p>
  <code class="phpdocumentor-code phpdocumentor-signature">
    <span class="phpdocumentor-signature__visibility">public</span>
    <span class="phpdocumentor-signature__name">addAch</span>
    <span>(</span>
    <span class="phpdocumentor-signature__argument">
      <span class="phpdocumentor-signature__argument__return-type"
      >array&lt;string|int, mixed&gt;</span>
      <span class="phpdocumentor-signature__argument__name">$vars</span>
    </span>
    <span>)</span>
    <span>:</span>
    <span class="phpdocumentor-signature__response_type">int</span>
  </code>
  <h5 class="phpdocumentor-argument-list__heading">Parameters</h5>
  <dl class="phpdocumentor-argument-list">
    <dt class="phpdocumentor-argument-list__entry">
      <span class="phpdocumentor-signature__argument__name">$vars</span>
      :
      <span class="phpdocumentor-signature__argument__return-type"
      >array&lt;string|int, mixed&gt;</span>
    </dt>
    <dd class="phpdocumentor-argument-list__definition">
      <section class="phpdocumentor-description">
        <p>An array of ACH account info including:</p>
        <ul>
          <li>contact_id The contact ID tied to this account</li>
          <li>first_name The first name on the account</li>
          <li>last_name The last name on the account</li>
        </ul>
      </section>
    </dd>
  </dl>
  <h5 class="phpdocumentor-return-value__heading">Return values</h5>
  <span class="phpdocumentor-signature__response_type">int</span>
  <section class="phpdocumentor-description">
    <p>The ACH account ID</p>
  </section>
</article>
</body></html>
"""

RETURN_SUB_FIELDS_HTML = """
<html><body>
<article class="phpdocumentor-element -method -public">
  <h4 class="phpdocumentor-element__name" id="method_getAch">
    getAch()
  </h4>
  <p class="phpdocumentor-summary">Fetches an ACH account</p>
  <code class="phpdocumentor-code phpdocumentor-signature">
    <span class="phpdocumentor-signature__visibility">public</span>
    <span class="phpdocumentor-signature__name">getAch</span>
    <span>(</span>
    <span class="phpdocumentor-signature__argument">
      <span class="phpdocumentor-signature__argument__return-type">int</span>
      <span class="phpdocumentor-signature__argument__name">$id</span>
    </span>
    <span>)</span>
    <span>:</span>
    <span class="phpdocumentor-signature__response_type">mixed</span>
  </code>
  <h5 class="phpdocumentor-argument-list__heading">Parameters</h5>
  <dl class="phpdocumentor-argument-list">
    <dt class="phpdocumentor-argument-list__entry">
      <span class="phpdocumentor-signature__argument__name">$id</span>
      :
      <span class="phpdocumentor-signature__argument__return-type">int</span>
    </dt>
    <dd class="phpdocumentor-argument-list__definition">
      <section class="phpdocumentor-description"><p>The account ID</p></section>
    </dd>
  </dl>
  <h5 class="phpdocumentor-return-value__heading">Return values</h5>
  <span class="phpdocumentor-signature__response_type">mixed</span>
  <section class="phpdocumentor-description">
    <p>An object containing:</p>
    <ul>
      <li>id The account ID</li>
      <li>routing The routing number</li>
    </ul>
  </section>
</article>
</body></html>
"""

CLASSIFICATION_HTML = """
<html><body>
<article class="phpdocumentor-element -method -public">
  <h4 class="phpdocumentor-element__name" id="method_get">get()</h4>
  <p class="phpdocumentor-summary">Fetches a record</p>
  <code class="phpdocumentor-code phpdocumentor-signature">
    <span class="phpdocumentor-signature__visibility">public</span>
    <span class="phpdocumentor-signature__name">get</span>
    <span>(</span><span>)</span>
    <span>:</span>
    <span class="phpdocumentor-signature__response_type">mixed</span>
  </code>
</article>
<article class="phpdocumentor-element -method -public">
  <h4 class="phpdocumentor-element__name" id="method_add">add()</h4>
  <p class="phpdocumentor-summary">Adds a record</p>
  <code class="phpdocumentor-code phpdocumentor-signature">
    <span class="phpdocumentor-signature__visibility">public</span>
    <span class="phpdocumentor-signature__name">add</span>
    <span>(</span><span>)</span>
    <span>:</span>
    <span class="phpdocumentor-signature__response_type">int</span>
  </code>
</article>
<article class="phpdocumentor-element -method -public">
  <h4 class="phpdocumentor-element__name" id="method_validateCreation">
    validateCreation()
  </h4>
  <p class="phpdocumentor-summary">Validates the creation</p>
  <code class="phpdocumentor-code phpdocumentor-signature">
    <span class="phpdocumentor-signature__visibility">public</span>
    <span class="phpdocumentor-signature__name">validateCreation</span>
    <span>(</span><span>)</span>
    <span>:</span>
    <span class="phpdocumentor-signature__response_type">bool</span>
  </code>
</article>
</body></html>
"""


# ---------------------------------------------------------------------------
# Parser unit tests
# ---------------------------------------------------------------------------


class TestParseModelList:
    def test_extracts_models(self):
        result = parse_model_list(MINIMAL_MODEL_LIST_HTML)
        assert len(result) == 3
        names = [m["name"] for m in result]
        assert names == ["Clients", "Invoices", "Accounts"]

    def test_urls_include_base(self):
        result = parse_model_list(MINIMAL_MODEL_LIST_HTML)
        for model in result:
            assert model["url"].startswith("https://source-docs.blesta.com/")
            assert model["url"].endswith(".html")

    def test_empty_html(self):
        result = parse_model_list("<html><body></body></html>")
        assert result == []


class TestParseClassPageBasic:
    def test_single_method(self):
        methods = parse_class_page(SINGLE_METHOD_HTML)
        assert "get" in methods
        m = methods["get"]
        assert m["description"] == "Fetches a client"
        assert m["return_type"] == "mixed"
        assert len(m["params"]) == 1

    def test_param_details(self):
        methods = parse_class_page(SINGLE_METHOD_HTML)
        param = methods["get"]["params"][0]
        assert param["name"] == "client_id"
        assert param["type"] == "int"
        assert param["required"] is True
        assert param["default"] is None
        assert param["description"] == "The client ID to fetch"

    def test_return_description(self):
        methods = parse_class_page(SINGLE_METHOD_HTML)
        assert "stdClass" in methods["get"]["return_description"]


class TestParseClassPageOptionalParams:
    def test_all_optional(self):
        methods = parse_class_page(OPTIONAL_PARAMS_HTML)
        m = methods["getList"]
        assert len(m["params"]) == 2
        for param in m["params"]:
            assert param["required"] is False

    def test_default_values(self):
        methods = parse_class_page(OPTIONAL_PARAMS_HTML)
        params = methods["getList"]["params"]
        assert params[0]["default"] == "null"
        assert params[1]["default"] == "1"

    def test_complex_return_type(self):
        methods = parse_class_page(OPTIONAL_PARAMS_HTML)
        assert methods["getList"]["return_type"] == "array<string|int, mixed>"


class TestParseClassPageNoParams:
    def test_no_params(self):
        methods = parse_class_page(NO_PARAMS_HTML)
        assert methods["getCount"]["params"] == []
        assert methods["getCount"]["return_type"] == "int"


class TestParseClassPageSkipsConstruct:
    def test_construct_filtered(self):
        methods = parse_class_page(CONSTRUCT_AND_METHOD_HTML)
        assert "__construct" not in methods
        assert "add" in methods

    def test_complex_types_preserved(self):
        methods = parse_class_page(CONSTRUCT_AND_METHOD_HTML)
        param = methods["add"]["params"][0]
        assert param["type"] == "array<string|int, mixed>"


class TestParseSubFields:
    def test_fields_extracted(self):
        methods = parse_class_page(SUB_FIELDS_HTML)
        param = methods["addAch"]["params"][0]
        assert "fields" in param
        assert len(param["fields"]) == 3
        assert param["fields"][0]["name"] == "contact_id"
        assert "contact ID" in param["fields"][0]["description"]

    def test_description_is_summary_only(self):
        methods = parse_class_page(SUB_FIELDS_HTML)
        param = methods["addAch"]["params"][0]
        assert param["description"] == "An array of ACH account info including:"
        assert "contact_id" not in param["description"]

    def test_no_fields_key_without_subfields(self):
        methods = parse_class_page(SINGLE_METHOD_HTML)
        param = methods["get"]["params"][0]
        assert "fields" not in param

    def test_return_sub_fields(self):
        methods = parse_class_page(RETURN_SUB_FIELDS_HTML)
        m = methods["getAch"]
        assert "return_fields" in m
        assert len(m["return_fields"]) == 2
        assert m["return_fields"][0]["name"] == "id"
        assert m["return_description"] == "An object containing:"

    def test_no_return_fields_without_subfields(self):
        methods = parse_class_page(SINGLE_METHOD_HTML)
        assert "return_fields" not in methods["get"]


class TestParseClassification:
    def test_api_method_has_http_method(self):
        methods = parse_class_page(CLASSIFICATION_HTML)
        assert methods["get"]["category"] == "api"
        assert methods["get"]["http_method"] == "GET"

    def test_add_method_is_post(self):
        methods = parse_class_page(CLASSIFICATION_HTML)
        assert methods["add"]["category"] == "api"
        assert methods["add"]["http_method"] == "POST"

    def test_internal_method_has_null_http_method(self):
        methods = parse_class_page(CLASSIFICATION_HTML)
        assert methods["validateCreation"]["category"] == "internal"
        assert methods["validateCreation"]["http_method"] is None


class TestParseSignatureReturnType:
    @pytest.mark.parametrize(
        "html_return_type,expected",
        [
            ("mixed", "mixed"),
            ("int", "int"),
            ("bool", "bool"),
            ("void", "void"),
            ("array&lt;string|int, mixed&gt;", "array<string|int, mixed>"),
            ("string|null", "string|null"),
        ],
    )
    def test_return_types(self, html_return_type, expected):
        html = f"""
        <html><body>
        <article class="phpdocumentor-element -method -public">
          <h4 class="phpdocumentor-element__name" id="method_test">test()</h4>
          <p class="phpdocumentor-summary">Test method</p>
          <code class="phpdocumentor-code phpdocumentor-signature">
            <span class="phpdocumentor-signature__visibility">public</span>
            <span class="phpdocumentor-signature__name">test</span>
            <span>(</span><span>)</span>
            <span>:</span>
            <span class="phpdocumentor-signature__response_type"
            >{html_return_type}</span>
          </code>
        </article>
        </body></html>
        """
        methods = parse_class_page(html)
        assert methods["test"]["return_type"] == expected


# ---------------------------------------------------------------------------
# Schema validation tests (validate the committed JSON)
# ---------------------------------------------------------------------------


class TestSchemaFile:
    @pytest.fixture(scope="class")
    def schema(self):
        assert SCHEMA_PATH.exists(), f"Schema file not found: {SCHEMA_PATH}"
        with open(SCHEMA_PATH) as f:
            return json.load(f)

    def test_schema_file_exists(self):
        assert SCHEMA_PATH.exists()

    def test_schema_is_valid_json(self):
        with open(SCHEMA_PATH) as f:
            data = json.load(f)
        assert isinstance(data, dict)

    def test_schema_has_metadata(self, schema):
        meta = schema["metadata"]
        assert "extracted_at" in meta
        assert "schema_version" in meta
        assert "model_count" in meta
        assert "total_methods" in meta
        assert meta["schema_version"] == "2.0.0"
        assert meta["source_type"] == "release_php_docblocks"

    def test_schema_records_blesta_version(self, schema):
        assert schema["metadata"]["blesta_version"].startswith("6.")

    def test_blesta_6_models_present(self, schema):
        for model_name in ["Notifications", "AnalyticsSnapshots", "EmailSnapshots"]:
            assert model_name in schema["models"], f"{model_name} not in schema"

    def test_schema_has_inference_metadata(self, schema):
        inference = schema["metadata"]["inference"]
        assert "http_method" in inference
        assert "category" in inference
        assert inference["http_method"]["source"] == "prefix_rules_v1"
        assert inference["category"]["source"] == "prefix_rules_v1"

    def test_schema_model_count(self, schema):
        assert schema["metadata"]["model_count"] >= 70

    def test_model_count_matches(self, schema):
        assert schema["metadata"]["model_count"] == len(schema["models"])

    def test_every_model_has_methods(self, schema):
        for name, model in schema["models"].items():
            assert "methods" in model, f"{name} missing 'methods'"
            assert len(model["methods"]) > 0, f"{name} has no methods"

    def test_method_structure(self, schema):
        for model_name in ["Clients", "Invoices", "Accounts"]:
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
            "Clients": ["get", "getList", "add", "edit", "delete"],
            "Invoices": ["get", "getList", "add", "edit"],
            "Accounts": ["getAch", "getCc", "getListAch", "getListCc"],
        }
        for model_name, methods in known.items():
            model = schema["models"][model_name]
            for method_name in methods:
                assert (
                    method_name in model["methods"]
                ), f"{model_name}.{method_name} not found"

    def test_schema_is_deterministic(self):
        with open(SCHEMA_PATH) as f:
            raw = f.read()
        data = json.loads(raw)
        reserialized = json.dumps(data, separators=(",", ":"), sort_keys=True)
        assert raw == reserialized, "Schema file is not deterministically sorted"

    def test_no_construct_methods(self, schema):
        for model_name, model in schema["models"].items():
            assert (
                "__construct" not in model["methods"]
            ), f"{model_name} contains __construct"

    def test_internal_methods_classified(self, schema):
        clients = schema["models"]["Clients"]
        if "validateCreation" in clients["methods"]:
            assert clients["methods"]["validateCreation"]["category"] == "internal"
            assert clients["methods"]["validateCreation"]["http_method"] is None

    def test_api_methods_have_http_method(self, schema):
        for model_name, model in schema["models"].items():
            for method_name, method in model["methods"].items():
                if method["category"] == "api" and method["http_method"] is not None:
                    assert method["http_method"] in (
                        "GET",
                        "POST",
                        "PUT",
                        "DELETE",
                    ), f"{model_name}.{method_name} has invalid http_method"

    def test_pagination_metadata(self, schema):
        # Clients should have getList/getListCount pair
        clients = schema["models"]["Clients"]
        assert "pagination" in clients
        assert "getList" in clients["pagination"]
        assert clients["pagination"]["getList"] == "getListCount"

    def test_fields_only_when_present(self, schema):
        for model_name, model in schema["models"].items():
            for method_name, method in model["methods"].items():
                for param in method["params"]:
                    if "fields" in param:
                        msg = f"{model_name}.{method_name}.{param['name']}"
                        assert len(param["fields"]) > 0, f"{msg} has empty fields"

    def test_sub_fields_extracted(self, schema):
        # Accounts.addAch should have sub-fields on its vars param
        accounts = schema["models"]["Accounts"]
        add_ach = accounts["methods"]["addAch"]
        vars_param = add_ach["params"][0]
        assert "fields" in vars_param, "Accounts.addAch.vars missing fields"
        field_names = [f["name"] for f in vars_param["fields"]]
        assert "contact_id" in field_names
        assert "first_name" in field_names


# ---------------------------------------------------------------------------
# I/O layer tests
# ---------------------------------------------------------------------------


class TestFetchWithDelay:
    def test_fetch_with_delay(self):
        mock_session = Mock()
        mock_session.get.return_value = Mock(text="<html></html>")
        mock_session.get.return_value.raise_for_status = Mock()
        with patch("tools.extract_schema.time.sleep"):
            result = fetch_with_delay("http://x.com", mock_session, delay=0)
        assert result == "<html></html>"
        mock_session.get.assert_called_once_with("http://x.com", timeout=30)

    def test_fetch_with_delay_raises(self):
        mock_session = Mock()
        mock_session.get.side_effect = Exception("fail")
        with pytest.raises(Exception, match="fail"):
            fetch_with_delay("http://x.com", mock_session)


class TestDetectPagination:
    def test_pagination_pair_found(self):
        methods = {"getList": {}, "getListCount": {}, "get": {}}
        assert _detect_pagination(methods) == {"getList": "getListCount"}

    def test_no_pagination(self):
        methods = {"get": {}, "create": {}}
        assert _detect_pagination(methods) == {}

    def test_multiple_pairs(self):
        methods = {
            "getList": {},
            "getListCount": {},
            "search": {},
            "searchCount": {},
        }
        result = _detect_pagination(methods)
        assert result == {"getList": "getListCount", "search": "searchCount"}


class TestBuildSchema:
    def test_build_schema_with_methods(self):
        models_html = MINIMAL_MODEL_LIST_HTML

        def fetch_fn(url):
            return SINGLE_METHOD_HTML

        schema = build_schema(models_html, fetch_fn)
        assert "metadata" in schema
        assert "models" in schema
        assert schema["metadata"]["schema_version"] == "2.0.0"
        assert schema["metadata"]["model_count"] > 0

    def test_build_schema_fetch_failure(self):
        models_html = MINIMAL_MODEL_LIST_HTML

        def fetch_fn(url):
            raise RuntimeError("network error")

        schema = build_schema(models_html, fetch_fn)
        assert schema["metadata"]["model_count"] == 0
        assert schema["models"] == {}

    def test_build_schema_empty_methods(self):
        models_html = MINIMAL_MODEL_LIST_HTML

        def fetch_fn(url):
            return "<html><body></body></html>"

        schema = build_schema(models_html, fetch_fn)
        assert schema["metadata"]["model_count"] == 0

    def test_build_schema_pagination_detected(self):
        pagination_html = """
        <html><body>
        <article class="phpdocumentor-element -method -public">
          <h4 id="method_getList"><a>getList</a></h4>
          <p class="phpdocumentor-summary">List items</p>
          <code class="phpdocumentor-signature">
            <span class="phpdocumentor-signature__response_type">array</span>
            getList()
          </code>
        </article>
        <article class="phpdocumentor-element -method -public">
          <h4 id="method_getListCount"><a>getListCount</a></h4>
          <p class="phpdocumentor-summary">Count items</p>
          <code class="phpdocumentor-signature">
            <span class="phpdocumentor-signature__response_type">int</span>
            getListCount()
          </code>
        </article>
        </body></html>
        """

        def fetch_fn(url):
            return pagination_html

        schema = build_schema(MINIMAL_MODEL_LIST_HTML, fetch_fn)
        for model_name in schema["models"]:
            model = schema["models"][model_name]
            if "getList" in model["methods"] and "getListCount" in model["methods"]:
                assert "pagination" in model
                assert model["pagination"]["getList"] == "getListCount"


class TestParseClassPageEdgeCases:
    def test_article_without_h4_skipped(self):
        html = """
        <html><body>
        <article class="phpdocumentor-element -method -public">
          <p>No h4 tag here</p>
        </article>
        </body></html>
        """
        assert parse_class_page(html) == {}

    def test_method_parse_failure_logged(self):
        """Methods that raise during parsing are skipped with a warning."""
        html = """
        <html><body>
        <article class="phpdocumentor-element -method -public">
          <h4 id="method_getList"><a>getList</a></h4>
          <p class="phpdocumentor-summary">List items</p>
          <code class="phpdocumentor-signature">
            <span class="phpdocumentor-signature__response_type">array</span>
            getList()
          </code>
        </article>
        </body></html>
        """
        with patch(
            "tools.extract_schema._parse_method_article",
            side_effect=ValueError("parse error"),
        ):
            result = parse_class_page(html)
        assert result == {}


# ---------------------------------------------------------------------------
# The extraction floor (issue #111)
# ---------------------------------------------------------------------------

RESTRUCTURED_MODEL_LIST_HTML = """
<html><body>
<main class="docs-shell">
  <nav class="api-index">
    <ul>
      <li><a href="/reference/Clients">Clients</a></li>
      <li><a href="/reference/Invoices">Invoices</a></li>
    </ul>
  </nav>
</main>
</body></html>
"""

UNRECOGNISED_CLASS_HTML = """
<html><body>
<main class="docs-shell">
  <section class="api-member"><h2>get</h2><p>Fetches a record.</p></section>
</main>
</body></html>
"""


def _schema_file(path, model_count):
    """Write a minimal previous-run schema so the floor has a baseline."""
    path.write_text(
        json.dumps(
            {
                "metadata": {"model_count": model_count},
                "models": {f"Model{i}": {} for i in range(model_count)},
            }
        )
    )
    return path


def _run_main(argv, class_html):
    """Run extract_schema.main() with the network mocked out."""
    from tools.extract_schema import main

    call_count = 0

    def get_side_effect(url, **kwargs):
        nonlocal call_count
        call_count += 1
        resp = Mock(text=MINIMAL_MODEL_LIST_HTML if call_count == 1 else class_html)
        resp.raise_for_status = Mock()
        return resp

    mock_session = Mock()
    mock_session.get.side_effect = get_side_effect
    mock_session.headers = {}

    with (
        patch("sys.argv", ["extract_schema", *argv]),
        patch("tools.extract_schema.time.sleep"),
        patch("requests.Session", return_value=mock_session),
    ):
        main()


class TestPreviousModelCount:
    def test_missing_file(self, tmp_path):
        assert previous_model_count(tmp_path / "nope.json") is None

    def test_unparseable_file(self, tmp_path):
        path = tmp_path / "bad.json"
        path.write_text("not json {")
        assert previous_model_count(path) is None

    def test_no_metadata(self, tmp_path):
        path = tmp_path / "empty.json"
        path.write_text(json.dumps({"models": {}}))
        assert previous_model_count(path) is None

    def test_zero_count_is_no_baseline(self, tmp_path):
        """A previously emptied schema must not become the floor to beat."""
        path = _schema_file(tmp_path / "prev.json", 0)
        assert previous_model_count(path) is None

    def test_reads_count(self, tmp_path):
        path = _schema_file(tmp_path / "prev.json", 63)
        assert previous_model_count(path) == 63

    def test_committed_schema(self):
        """The real committed schema is a usable baseline."""
        count = previous_model_count(SCHEMA_PATH)
        assert count is not None
        assert count >= 60


class TestEnforceModelFloor:
    def test_zero_always_fails(self, tmp_path):
        with pytest.raises(ExtractionFloorError) as exc:
            enforce_model_floor(0, source="src", output=tmp_path / "out.json")
        assert "Extracted 0 models" in str(exc.value)

    def test_zero_fails_even_with_allow_shrink(self, tmp_path):
        """--allow-shrink accepts a smaller schema, never an empty one."""
        with pytest.raises(ExtractionFloorError):
            enforce_model_floor(
                0, source="src", output=tmp_path / "out.json", allow_shrink=True
            )

    def test_below_fraction_fails(self, tmp_path):
        with pytest.raises(ExtractionFloorError) as exc:
            enforce_model_floor(
                20, source="src", output=tmp_path / "out.json", baseline=63
            )
        message = str(exc.value)
        assert "below the floor of 57" in message
        assert "--allow-shrink" in message

    def test_at_fraction_passes(self, tmp_path):
        enforce_model_floor(57, source="src", output=tmp_path / "out.json", baseline=63)

    def test_small_drop_passes(self, tmp_path):
        enforce_model_floor(62, source="src", output=tmp_path / "out.json", baseline=63)

    def test_growth_passes(self, tmp_path):
        enforce_model_floor(70, source="src", output=tmp_path / "out.json", baseline=63)

    def test_no_baseline_only_floors_at_zero(self, tmp_path):
        enforce_model_floor(
            1, source="src", output=tmp_path / "out.json", baseline=None
        )

    def test_allow_shrink_accepts_real_removal(self, tmp_path):
        enforce_model_floor(
            20,
            source="src",
            output=tmp_path / "out.json",
            baseline=63,
            allow_shrink=True,
        )

    def test_message_names_an_action(self, tmp_path):
        """An operator reading a red run must not have to open the source."""
        with pytest.raises(ExtractionFloorError) as exc:
            enforce_model_floor(0, source="src", output=tmp_path / "out.json")
        assert "What to do:" in str(exc.value)


class TestBuildSchemaRejectsEmptyModelList:
    def test_restructured_listing_page_raises(self):
        """A 200 whose markup parses to no models is a failure, not an empty run."""

        def fetch_fn(url):  # pragma: no cover - must never be reached
            raise AssertionError("no model page should be fetched")

        with pytest.raises(ExtractionFloorError) as exc:
            build_schema(RESTRUCTURED_MODEL_LIST_HTML, fetch_fn)
        assert "zero model links" in str(exc.value)
        assert "What to do:" in str(exc.value)

    def test_empty_html_raises(self):
        def fetch_fn(url):  # pragma: no cover - must never be reached
            raise AssertionError("no model page should be fetched")

        with pytest.raises(ExtractionFloorError):
            build_schema("<html><body></body></html>", fetch_fn)


class TestMainFloorExits:
    def test_unrecognised_class_pages_exit_nonzero(self, tmp_path):
        """Listing parses, every class page 200s with markup that yields nothing."""
        output = _schema_file(tmp_path / "out.json", 63)

        with pytest.raises(SystemExit) as exc:
            _run_main(["--output", str(output)], UNRECOGNISED_CLASS_HTML)
        assert exc.value.code == 1
        # The last good schema survives.
        assert json.loads(output.read_text())["metadata"]["model_count"] == 63

    def test_zero_models_exit_nonzero_without_previous_schema(self, tmp_path):
        output = tmp_path / "out.json"

        with pytest.raises(SystemExit) as exc:
            _run_main(["--output", str(output)], UNRECOGNISED_CLASS_HTML)
        assert exc.value.code == 1
        assert not output.exists()

    def test_shrink_below_floor_exits_nonzero(self, tmp_path):
        """3 models against a previous 63 is a collapse, not an upstream edit."""
        output = _schema_file(tmp_path / "out.json", 63)

        with pytest.raises(SystemExit) as exc:
            _run_main(["--output", str(output)], SINGLE_METHOD_HTML)
        assert exc.value.code == 1
        assert json.loads(output.read_text())["metadata"]["model_count"] == 63

    def test_allow_shrink_writes_the_smaller_schema(self, tmp_path):
        output = _schema_file(tmp_path / "out.json", 63)

        _run_main(["--output", str(output), "--allow-shrink"], SINGLE_METHOD_HTML)

        assert json.loads(output.read_text())["metadata"]["model_count"] == 3

    def test_dry_run_also_exits_nonzero(self, tmp_path):
        """--dry-run must not report a collapsed extraction as a result."""
        output = _schema_file(tmp_path / "out.json", 63)

        with pytest.raises(SystemExit) as exc:
            _run_main(["--dry-run", "--output", str(output)], UNRECOGNISED_CLASS_HTML)
        assert exc.value.code == 1

    def test_small_drop_still_writes(self, tmp_path):
        """The floor fails collapses, not the routine removal of a model."""
        output = _schema_file(tmp_path / "out.json", 3)

        _run_main(["--output", str(output)], SINGLE_METHOD_HTML)

        assert json.loads(output.read_text())["metadata"]["model_count"] == 3


class TestMainCLI:
    def test_main_dry_run(self, tmp_path, capsys):
        """main() --dry-run prints stats without writing."""
        from tools.extract_schema import main

        models_html = MINIMAL_MODEL_LIST_HTML
        class_html = SINGLE_METHOD_HTML

        mock_session = Mock()
        mock_response = Mock(text=models_html)
        mock_response.raise_for_status = Mock()

        # First call returns model list, subsequent calls return class page
        call_count = 0

        def get_side_effect(url, **kwargs):
            nonlocal call_count
            call_count += 1
            text = models_html if call_count == 1 else class_html
            resp = Mock(text=text)
            resp.raise_for_status = Mock()
            return resp

        mock_session.get.side_effect = get_side_effect
        mock_session.headers = {}

        # --output points at a path with no previous schema: the fixture
        # extracts 3 models and the floor would otherwise compare them against
        # the 63 in the committed default output.
        with (
            patch(
                "sys.argv",
                [
                    "extract_schema",
                    "--dry-run",
                    "--output",
                    str(tmp_path / "absent.json"),
                ],
            ),
            patch("tools.extract_schema.time.sleep"),
            patch("requests.Session", return_value=mock_session),
        ):
            main()

        captured = capsys.readouterr()
        output = json.loads(captured.out)
        assert "metadata" in output
        assert "model_names" in output

    def test_main_write_file(self, tmp_path):
        """main() writes schema to output file."""
        from tools.extract_schema import main

        output_file = tmp_path / "out.json"
        models_html = MINIMAL_MODEL_LIST_HTML
        class_html = SINGLE_METHOD_HTML

        mock_session = Mock()
        call_count = 0

        def get_side_effect(url, **kwargs):
            nonlocal call_count
            call_count += 1
            resp = Mock(text=models_html if call_count == 1 else class_html)
            resp.raise_for_status = Mock()
            return resp

        mock_session.get.side_effect = get_side_effect
        mock_session.headers = {}

        with (
            patch("sys.argv", ["extract_schema", "--output", str(output_file)]),
            patch("tools.extract_schema.time.sleep"),
            patch("requests.Session", return_value=mock_session),
        ):
            main()

        assert output_file.exists()
        data = json.loads(output_file.read_text())
        assert "metadata" in data
        assert "models" in data


# ---------------------------------------------------------------------------
# Documented invocation
# ---------------------------------------------------------------------------

REPO_ROOT = Path(__file__).resolve().parent.parent
EXTRACTORS = {
    "tools.extract_schema": extract_schema,
    "tools.extract_plugin_schema": extract_plugin_schema,
}

# Files that tell a human (or CI) how to run the extractors. Kept as a list so
# a new reference has to be added here deliberately rather than drifting.
INVOCATION_DOC_PATHS = (
    "CLAUDE.md",
    "tools/extract_schema.py",
    "tools/extract_plugin_schema.py",
    ".github/workflows/schema-refresh.yml",
)

# Of those, the ones that must show the module form for every extractor.
MODULE_FORM_DOC_PATHS = (
    "CLAUDE.md",
    ".github/workflows/schema-refresh.yml",
)

_FILE_PATH_FORM = re.compile(r"python3?\s+tools/extract_\w+\.py")


def _run_help(module: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "COLUMNS": "200"}
    return subprocess.run(
        [sys.executable, "-m", module, "--help"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        env=env,
    )


class TestDocumentedInvocation:
    """The extractors must be runnable exactly as documented.

    Both tools import ``tools._classify``. Running them by file path
    (``python tools/extract_schema.py``) puts ``tools/`` on ``sys.path``
    instead of the repo root, so that form dies with ``ModuleNotFoundError:
    No module named 'tools'``. Only ``python -m tools.extract_*`` works.
    """

    @pytest.mark.parametrize("module", sorted(EXTRACTORS))
    def test_module_form_runs(self, module):
        result = _run_help(module)
        assert result.returncode == 0, (
            f"'python -m {module} --help' failed with "
            f"{result.returncode}:\n{result.stderr}"
        )
        assert "--output" in result.stdout
        assert "--source" in result.stdout

    @pytest.mark.parametrize("module", sorted(EXTRACTORS))
    def test_output_help_names_real_default(self, module):
        default = EXTRACTORS[module].DEFAULT_OUTPUT.relative_to(REPO_ROOT)
        help_text = " ".join(_run_help(module).stdout.split())
        assert f"(default: {default.as_posix()})" in help_text

    @pytest.mark.parametrize("doc_path", INVOCATION_DOC_PATHS)
    def test_no_file_path_invocation_documented(self, doc_path):
        text = (REPO_ROOT / doc_path).read_text(encoding="utf-8")
        offenders = [
            line.strip() for line in text.splitlines() if _FILE_PATH_FORM.search(line)
        ]
        assert not offenders, (
            f"{doc_path} documents an invocation that cannot work: {offenders}. "
            f"Use 'python -m tools.extract_schema' instead."
        )

    @pytest.mark.parametrize("doc_path", MODULE_FORM_DOC_PATHS)
    @pytest.mark.parametrize("module", sorted(EXTRACTORS))
    def test_module_form_documented(self, doc_path, module):
        text = (REPO_ROOT / doc_path).read_text(encoding="utf-8")
        assert re.search(
            rf"python\s+-m\s+{re.escape(module)}\s+--source\b", text
        ), f"{doc_path} no longer shows 'python -m {module} --source ...'"


# ---------------------------------------------------------------------------
# Class summary from source-docs (#151)
# ---------------------------------------------------------------------------

CLASS_SUMMARY_HTML = """
<html><body><div class="phpdocumentor-content"><section>
<article class="phpdocumentor-element -class">
  <h2 class="phpdocumentor-content__title">Accounts</h2>
  <p class="phpdocumentor-summary">Accounts contain both ACH and Credit Card
account information.</p>
  <section class="phpdocumentor-description"><p>Some accounts may require
processing with remote gateways.</p></section>
  <article class="phpdocumentor-element -method -public">
    <p class="phpdocumentor-summary">A method summary</p>
  </article>
</article>
</section></div></body></html>
"""


class TestParseClassSummary:
    def test_summary_and_description(self):
        assert parse_class_summary(CLASS_SUMMARY_HTML) == (
            "Accounts contain both ACH and Credit Card account information. "
            "Some accounts may require processing with remote gateways."
        )

    def test_no_class_article(self):
        assert parse_class_summary("<html><body></body></html>") == ""

    def test_class_without_summary(self):
        html = '<article class="phpdocumentor-element -class"><h2>X</h2></article>'
        assert parse_class_summary(html) == ""

    def test_build_schema_records_description(self):
        method = SINGLE_METHOD_HTML.replace("<html><body>", "").replace(
            "</body></html>", ""
        )
        page = CLASS_SUMMARY_HTML.replace(
            "</section></div>", method + "</section></div>"
        )
        schema = build_schema(MINIMAL_MODEL_LIST_HTML, lambda url: page)
        for model in schema["models"].values():
            assert model["description"].startswith("Accounts contain")
