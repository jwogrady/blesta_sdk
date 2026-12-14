# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 John W. O'Grady
"""Tests for the opt-in read-only mode (#129).

Each write test runs against a transport (requests adapter, httpx transport,
or ``subprocess.run``) that fails the test if it is touched, which proves the
refusal happens before any request or process is started.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import Any
from unittest.mock import MagicMock, patch

import httpx
import pytest
import requests
from requests.adapters import HTTPAdapter

from blesta_sdk import (
    AsyncBlestaRequest,
    BlestaCLIRequest,
    BlestaEnvConfig,
    BlestaError,
    BlestaReadOnlyError,
    BlestaRequest,
)
from blesta_sdk.core.read_only import parse_read_only

URL = "https://example.com/api"

# (call name, args) for every way a sync/async client can write.
WRITE_CALLS: list[tuple[str, tuple[Any, ...], str]] = [
    ("post", ("clients", "create", {"x": 1}), "POST"),
    ("put", ("clients", "edit", {"x": 1}), "PUT"),
    ("delete", ("clients", "delete", {"client_id": 1}), "DELETE"),
    ("submit", ("clients", "getList", {}, "POST"), "POST"),
    ("submit", ("clients", "getList", {}, "PUT"), "PUT"),
    ("submit", ("clients", "getList", {}, "DELETE"), "DELETE"),
    ("submit", ("clients", "getList"), "POST"),  # submit() defaults to POST
    ("call", ("clients", "create", {"x": 1}), "POST"),  # inferred from name
    ("call", ("Coupons", "incrementUsage", {}), "PUT"),  # inferred from schema
    ("call", ("clients", "getList", {}, "DELETE"), "DELETE"),  # explicit
    # GET to a method that writes: Blesta runs the method whatever the verb.
    ("get", ("clients", "delete", {"client_id": 1}), "GET"),  # name + schema
    ("get", ("client_groups", "delete", {}), "GET"),  # snake_case → schema
    ("get", ("coupons", "incrementUsage", {}), "GET"),  # schema only
    ("get", ("my_plugin.widgets", "addWidget", {}), "GET"),  # name only
    ("submit", ("clients", "edit", {}, "GET"), "GET"),
    ("call", ("clients", "edit", {}, "GET"), "GET"),
]


# ---------------------------------------------------------------------------
# Transports
# ---------------------------------------------------------------------------


class _ForbiddenAdapter(HTTPAdapter):
    """A requests adapter that fails the test if any request reaches it."""

    def send(self, request: Any, *args: Any, **kwargs: Any) -> Any:
        pytest.fail(f"read-only client sent {request.method} {request.url}")


class _ReadAdapter(HTTPAdapter):
    """A requests adapter that answers GETs and fails on anything else.

    ``pages`` controls list responses: pages 1..pages return two items each.
    """

    def __init__(self, pages: int = 2) -> None:
        super().__init__()
        self.pages = pages
        self.seen: list[str] = []

    def send(self, request: Any, *args: Any, **kwargs: Any) -> Any:
        if request.method != "GET":
            raise AssertionError("unreachable")  # pragma: no cover
        self.seen.append(request.url)
        url = request.url
        if "Count.json" in url:
            body: Any = {"response": 4}
        elif "report_manager/fetchAll" in url:
            resp = requests.Response()
            resp.status_code = 200
            resp._content = b"a,b\n1,2\n"
            resp.headers["Content-Type"] = "text/csv"
            resp.url = url
            return resp
        elif "page=" in url:
            page = int(url.split("page=")[1].split("&")[0])
            body = {"response": [page, page] if page <= self.pages else []}
        else:
            body = {"response": {"ok": True}}
        resp = requests.Response()
        resp.status_code = 200
        resp._content = json.dumps(body).encode()
        resp.url = url
        return resp


def _sync(adapter: HTTPAdapter, **kwargs: Any) -> BlestaRequest:
    api = BlestaRequest(URL, "u", "k", **kwargs)
    api.session.mount("https://", adapter)
    return api


def _forbidden_handler(request: httpx.Request) -> httpx.Response:
    pytest.fail(f"read-only client sent {request.method} {request.url}")


def _read_handler(request: httpx.Request) -> httpx.Response:
    if request.method != "GET":
        pytest.fail(f"read-only client sent {request.method} {request.url}")
    path = request.url.path
    if path.endswith("Count.json"):
        return httpx.Response(200, json={"response": 4})
    if "report_manager/fetchAll" in path:
        return httpx.Response(
            200, text="a,b\n1,2\n", headers={"Content-Type": "text/csv"}
        )
    page = request.url.params.get("page")
    if page is not None:
        n = int(page)
        return httpx.Response(200, json={"response": [n, n] if n <= 2 else []})
    return httpx.Response(200, json={"response": {"ok": True}})


def _async(handler: Any, **kwargs: Any) -> AsyncBlestaRequest:
    api = AsyncBlestaRequest(URL, "u", "k", **kwargs)
    api.client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return api


# ---------------------------------------------------------------------------
# Exception and parsing
# ---------------------------------------------------------------------------


def test_read_only_error_is_blesta_error():
    err = BlestaReadOnlyError("no", model="m", method="x", action="POST")
    assert isinstance(err, BlestaError)
    assert (err.model, err.method, err.action, err.status_code) == (
        "m",
        "x",
        "POST",
        0,
    )


def test_read_only_error_exported_from_core():
    from blesta_sdk.core import BlestaReadOnlyError as core_error

    assert core_error is BlestaReadOnlyError


@pytest.mark.parametrize("value", ["1", "true", "TRUE", " yes ", "on"])
def test_parse_read_only_true(value):
    assert parse_read_only(value, "X") is True


@pytest.mark.parametrize("value", [None, "", "0", "false", "No", "off"])
def test_parse_read_only_false(value):
    assert parse_read_only(value, "X") is False


def test_parse_read_only_rejects_unknown_value():
    with pytest.raises(ValueError, match="Invalid BLESTA_READ_ONLY 'ture'"):
        parse_read_only("ture", "BLESTA_READ_ONLY")


# ---------------------------------------------------------------------------
# Sync client
# ---------------------------------------------------------------------------


def test_sync_default_is_not_read_only():
    adapter = MagicMock(spec=HTTPAdapter)
    resp = requests.Response()
    resp.status_code = 200
    resp._content = b'{"response": 1}'
    adapter.send.return_value = resp
    api = _sync(adapter)
    assert api.read_only is False
    assert api.post("clients", "create", {"x": 1}).data == 1
    assert adapter.send.call_args.args[0].method == "POST"


def test_sync_repr_unchanged():
    api = BlestaRequest(URL, "u", "k", read_only=True)
    assert repr(api) == repr(BlestaRequest(URL, "u", "k"))


@pytest.mark.parametrize(("name", "args", "action"), WRITE_CALLS)
def test_sync_write_refused_before_request(name, args, action):
    api = _sync(_ForbiddenAdapter(), read_only=True)
    with pytest.raises(BlestaReadOnlyError) as info:
        getattr(api, name)(*args)
    assert info.value.model == args[0]
    assert info.value.method == args[1]
    assert info.value.action == action
    assert "No request was sent" in str(info.value)
    assert api.get_last_request() is None


def test_sync_refusal_keeps_previous_last_request():
    api = _sync(_ReadAdapter(), read_only=True)
    api.get("clients", "get", {"client_id": 1})
    before = api.get_last_request()
    with pytest.raises(BlestaReadOnlyError):
        api.post("clients", "create", {"password": "x"})
    assert api.get_last_request() == before


def test_sync_invalid_action_still_value_error():
    api = _sync(_ForbiddenAdapter(), read_only=True)
    action: Any = "PATCH"
    with pytest.raises(ValueError, match="Invalid HTTP action"):
        api.submit("clients", "getList", {}, action)


def test_sync_reads_work():
    adapter = _ReadAdapter()
    api = _sync(adapter, read_only=True)
    assert api.get("clients", "get", {"client_id": 1}).data == {"ok": True}
    assert api.get("custom_plugin.things", "fetchStuff").data == {"ok": True}
    assert api.submit("clients", "get", {}, "GET").status_code == 200
    assert api.call("clients", "get", {"client_id": 1}).status_code == 200
    assert api.get_all("invoices", "getList") == [1, 1, 2, 2]
    assert list(api.iter_all("invoices", "getList")) == [1, 1, 2, 2]
    assert list(api.iter_pages("invoices", "getList")) == [[1, 1], [2, 2]]
    assert api.call_all("invoices", "getList") == [1, 1, 2, 2]
    assert api.count("transactions") == 4
    assert api.count_for("invoices", "getList") == 4
    assert api.extract([("invoices", "getList")]) == {"invoices.getList": [1, 1, 2, 2]}
    assert api.get_report("tax_liability", "2025-01-01", "2025-01-31").csv_data == [
        {"a": "1", "b": "2"}
    ]
    rows = api.get_report_series("tax_liability", "2025-01", "2025-02")
    assert [r["_period"] for r in rows] == ["2025-01", "2025-02"]
    assert api.get_last_request() is not None


def test_sync_read_only_uses_injected_discovery():
    disco = MagicMock()
    disco.resolve_http_method.return_value = "POST"
    api = _sync(_ForbiddenAdapter(), read_only=True, discovery=disco)
    with pytest.raises(BlestaReadOnlyError, match="schema marks it as a POST"):
        api.get("widgets", "frob")


def test_sync_default_does_not_load_discovery_for_get():
    disco = MagicMock()
    api = _sync(_ReadAdapter(), discovery=disco)
    api.get("clients", "delete")
    disco.resolve_http_method.assert_not_called()


# ---------------------------------------------------------------------------
# Async client
# ---------------------------------------------------------------------------


async def test_async_default_is_not_read_only():
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.method)
        return httpx.Response(200, json={"response": 1})

    api = _async(handler)
    assert api.read_only is False
    assert (await api.post("clients", "create", {"x": 1})).data == 1
    assert seen == ["POST"]


def test_async_repr_unchanged():
    api = AsyncBlestaRequest(URL, "u", "k", read_only=True)
    assert repr(api) == repr(AsyncBlestaRequest(URL, "u", "k"))


@pytest.mark.parametrize(("name", "args", "action"), WRITE_CALLS)
async def test_async_write_refused_before_request(name, args, action):
    api = _async(_forbidden_handler, read_only=True)
    with pytest.raises(BlestaReadOnlyError) as info:
        await getattr(api, name)(*args)
    assert info.value.action == action
    assert api.get_last_request() is None


async def test_async_ambiguous_call_refused():
    """call() falls back to POST for an unknown name; read-only refuses it."""
    api = _async(_forbidden_handler, read_only=True)
    with pytest.raises(BlestaReadOnlyError):
        await api.call("custom_plugin.things", "frobnicate")


async def test_async_reads_work():
    api = _async(_read_handler, read_only=True)
    assert (await api.get("clients", "get", {"client_id": 1})).data == {"ok": True}
    assert (await api.call("clients", "get")).status_code == 200
    assert await api.get_all("invoices", "getList") == [1, 1, 2, 2]
    assert [p async for p in api.iter_pages("invoices", "getList")] == [
        [1, 1],
        [2, 2],
    ]
    assert await api.get_all_fast("invoices", "getList", page_size=2) == [1, 1, 2, 2]
    assert await api.call_all("invoices", "getList") == [1, 1, 2, 2]
    assert await api.count("transactions") == 4
    assert await api.count_for("invoices", "getList") == 4
    assert await api.extract([("invoices", "getList")]) == {
        "invoices.getList": [1, 1, 2, 2]
    }
    report = await api.get_report("tax_liability", "2025-01-01", "2025-01-31")
    assert report.csv_data == [{"a": "1", "b": "2"}]
    rows = await api.get_report_series("tax_liability", "2025-01", "2025-02")
    assert len(rows) == 2
    rows = await api.get_report_series_concurrent("tax_liability", "2025-01", "2025-02")
    assert len(rows) == 2
    await api.close()


# ---------------------------------------------------------------------------
# PHP CLI client
# ---------------------------------------------------------------------------


def _forbidden_run(*args: Any, **kwargs: Any) -> Any:
    pytest.fail(f"read-only client started a process: {args!r}")


def test_cli_client_repr_unchanged():
    a = BlestaCLIRequest("/blesta/index.php", "u", "k", read_only=True)
    assert repr(a) == repr(BlestaCLIRequest("/blesta/index.php", "u", "k"))
    assert a.read_only is True


@pytest.mark.parametrize(("name", "args", "action"), WRITE_CALLS)
@pytest.mark.parametrize("ssh", [None, "deploy@billing.example.com"])
def test_cli_client_write_refused_before_process(name, args, action, ssh):
    api = BlestaCLIRequest("/blesta/index.php", "u", "k", ssh=ssh, read_only=True)
    with (
        patch("blesta_sdk.core.cli_client.subprocess.run", _forbidden_run),
        pytest.raises(BlestaReadOnlyError) as info,
    ):
        getattr(api, name)(*args)
    assert info.value.action == action
    assert api.get_last_request() is None


def test_cli_client_reads_work():
    calls: list[list[str]] = []

    def run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append(argv)
        assert argv[argv.index("-m") + 1] == "GET"
        return subprocess.CompletedProcess(argv, 0, '{"response": 3}', "")

    api = BlestaCLIRequest("/blesta/index.php", "u", "k", read_only=True)
    with patch("blesta_sdk.core.cli_client.subprocess.run", run):
        assert api.get("clients", "get", {"client_id": 1}).data == 3
        assert api.count("transactions") == 3
        assert api.call("clients", "getList").data == 3
    assert len(calls) == 3


# ---------------------------------------------------------------------------
# BlestaEnvConfig
# ---------------------------------------------------------------------------

_STAGE = {
    "BLESTA_STAGE_URL": URL,
    "BLESTA_STAGE_USER": "u",
    "BLESTA_STAGE_KEY": "k",
}


def test_env_config_default_not_read_only():
    with patch.dict(os.environ, _STAGE, clear=True):
        cfg = BlestaEnvConfig("stage")
    assert cfg.read_only is False
    assert cfg.client().read_only is False


def test_env_config_read_only_from_env():
    with patch.dict(os.environ, {**_STAGE, "BLESTA_STAGE_READ_ONLY": "1"}, clear=True):
        cfg = BlestaEnvConfig("stage")
    assert cfg.read_only is True
    assert cfg.client().read_only is True


def test_env_config_read_only_is_per_env():
    """BLESTA_LIVE_READ_ONLY does not leak into stage (no cross-env fallback)."""
    env = {**_STAGE, "BLESTA_LIVE_READ_ONLY": "1"}
    with patch.dict(os.environ, env, clear=True):
        assert BlestaEnvConfig("stage").read_only is False


def test_env_config_read_only_kwarg_beats_env():
    env = {**_STAGE, "BLESTA_STAGE_READ_ONLY": "1"}
    with patch.dict(os.environ, env, clear=True):
        assert BlestaEnvConfig("stage", read_only=False).read_only is False
    with patch.dict(os.environ, _STAGE, clear=True):
        assert BlestaEnvConfig("stage", read_only=True).read_only is True


def test_env_config_client_override():
    with patch.dict(os.environ, _STAGE, clear=True):
        cfg = BlestaEnvConfig("stage", read_only=True)
    assert cfg.client(read_only=False).read_only is False


def test_env_config_invalid_read_only():
    env = {**_STAGE, "BLESTA_STAGE_READ_ONLY": "maybe"}
    with (
        patch.dict(os.environ, env, clear=True),
        pytest.raises(ValueError, match="BLESTA_STAGE_READ_ONLY"),
    ):
        BlestaEnvConfig("stage")


# ---------------------------------------------------------------------------
# blesta CLI
# ---------------------------------------------------------------------------

_CREDS = {
    "BLESTA_API_URL": URL,
    "BLESTA_API_USER": "u",
    "BLESTA_API_KEY": "k",
}


def _run_main(argv: list[str], env: dict[str, str]) -> None:
    from blesta_sdk.cli.app import main

    with (
        patch.object(sys, "argv", ["blesta", *argv]),
        patch.dict(os.environ, env, clear=True),
        patch.dict(sys.modules, {"dotenv": None}),
    ):
        main()


@pytest.mark.parametrize(
    "argv",
    [
        ["--read-only", "call", "clients", "create", "--param", "x=1"],
        ["--read-only", "call", "clients", "getList", "--action", "POST"],
        ["--read-only", "--model", "clients", "--method", "edit", "--action", "PUT"],
    ],
)
def test_cli_read_only_flag_refuses_writes(argv, capsys):
    with (
        patch.object(HTTPAdapter, "send", _ForbiddenAdapter.send),
        pytest.raises(SystemExit) as info,
    ):
        _run_main(argv, _CREDS)
    assert info.value.code == 1
    assert "Read-only client refused" in json.loads(capsys.readouterr().out)["error"]


def test_cli_read_only_env_refuses_writes(capsys):
    with (
        patch.object(HTTPAdapter, "send", _ForbiddenAdapter.send),
        pytest.raises(SystemExit) as info,
    ):
        _run_main(
            ["call", "clients", "delete", "--param", "client_id=1"],
            {**_CREDS, "BLESTA_READ_ONLY": "true"},
        )
    assert info.value.code == 1
    assert "refused DELETE" in capsys.readouterr().out


def test_cli_read_only_reads_work(capsys):
    adapter = _ReadAdapter()
    with patch.object(HTTPAdapter, "send", adapter.send):
        _run_main(["--read-only", "call", "clients", "get"], _CREDS)
    assert json.loads(capsys.readouterr().out) == {"ok": True}
    assert len(adapter.seen) == 1


def test_cli_invalid_read_only_env(capsys):
    with pytest.raises(SystemExit) as info:
        _run_main(["call", "clients", "get"], {**_CREDS, "BLESTA_READ_ONLY": "yep"})
    assert info.value.code == 1
    assert "BLESTA_READ_ONLY" in capsys.readouterr().out


def test_build_cli_client_read_only():
    from blesta_sdk.cli.formatters import _build_cli_client

    with patch.dict(os.environ, _CREDS, clear=True):
        assert _build_cli_client().read_only is False
        assert _build_cli_client(read_only=True).read_only is True
    with patch.dict(os.environ, {**_CREDS, "BLESTA_READ_ONLY": "on"}, clear=True):
        assert _build_cli_client().read_only is True


# ---------------------------------------------------------------------------
# MCP server
# ---------------------------------------------------------------------------


@pytest.fixture
def _fresh_mcp_cache():
    from blesta_sdk.mcp import schemas

    schemas._reset_client_cache()
    yield
    schemas._reset_client_cache()


@pytest.mark.usefixtures("_fresh_mcp_cache")
def test_mcp_build_client_read_only_from_env():
    from blesta_sdk.mcp.schemas import _build_client

    with patch.dict(os.environ, _CREDS, clear=True):
        writable = _build_client()
    with patch.dict(os.environ, {**_CREDS, "BLESTA_READ_ONLY": "1"}, clear=True):
        read_only = _build_client()
        # kwargs cannot switch read-only off when the env var is set.
        assert _build_client(timeout=5, read_only=False).read_only is True
    assert writable.read_only is False
    assert read_only.read_only is True
    assert writable is not read_only


@pytest.mark.usefixtures("_fresh_mcp_cache")
def test_mcp_build_client_invalid_env_fails_closed():
    from blesta_sdk.mcp.schemas import _build_client

    env = {**_CREDS, "BLESTA_READ_ONLY": "nah"}
    with patch.dict(os.environ, env, clear=True), pytest.raises(ValueError):
        _build_client()


@pytest.mark.usefixtures("_fresh_mcp_cache")
@pytest.mark.parametrize(
    ("method", "action"),
    [("create", None), ("getList", "POST"), ("edit", "put"), ("delete", "GET")],
)
def test_mcp_call_tool_refuses_writes(method, action):
    from blesta_sdk.mcp.tools import _call_handler

    with (
        patch.dict(os.environ, {**_CREDS, "BLESTA_READ_ONLY": "1"}, clear=True),
        patch.object(HTTPAdapter, "send", _ForbiddenAdapter.send),
    ):
        out = json.loads(_call_handler("clients", method, "{}", action))
    assert out["ok"] is False
    assert "Read-only client refused" in out["error"]


@pytest.mark.usefixtures("_fresh_mcp_cache")
def test_mcp_read_tools_work_read_only():
    from blesta_sdk.mcp.tools import _call_handler, _count_handler, _get_all_handler

    adapter = _ReadAdapter()
    with (
        patch.dict(os.environ, {**_CREDS, "BLESTA_READ_ONLY": "1"}, clear=True),
        patch.object(HTTPAdapter, "send", adapter.send),
    ):
        assert json.loads(_call_handler("clients", "get"))["ok"] is True
        assert json.loads(_get_all_handler("invoices", "getList"))["count"] == 4
        assert json.loads(_count_handler("transactions"))["count"] == 4


def _mock_fastmcp() -> tuple[MagicMock, dict[str, Any]]:
    cls = MagicMock()
    module = MagicMock()
    module.FastMCP = cls
    mods = {"mcp": MagicMock(), "mcp.server": MagicMock(), "mcp.server.fastmcp": module}
    return cls, mods


@pytest.mark.parametrize(("value", "expected"), [("1", True), ("0", False)])
def test_mcp_instructions_mention_read_only(value, expected):
    from blesta_sdk.mcp.server import _build_server

    cls, mods = _mock_fastmcp()
    with (
        patch.dict(sys.modules, mods),
        patch.dict(os.environ, {"BLESTA_READ_ONLY": value}, clear=True),
    ):
        _build_server()
    assert ("READ-ONLY" in cls.call_args.kwargs["instructions"]) is expected


def test_mcp_main_exits_on_invalid_read_only(capsys):
    from blesta_sdk.mcp.server import main

    _, mods = _mock_fastmcp()
    with (
        patch.dict(sys.modules, {**mods, "dotenv": None}),
        patch.dict(os.environ, {"BLESTA_READ_ONLY": "sure"}, clear=True),
        pytest.raises(SystemExit) as info,
    ):
        main()
    assert info.value.code == 1
    assert "BLESTA_READ_ONLY" in capsys.readouterr().err
