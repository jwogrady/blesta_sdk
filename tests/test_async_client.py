# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 John W. O'Grady
"""Tests for AsyncBlestaRequest — async HTTP client."""

import asyncio
import json
from unittest.mock import AsyncMock, Mock, patch

import httpx
import pytest

from blesta_sdk import AsyncBlestaRequest
from blesta_sdk._response import BlestaResponse


@pytest.fixture
def async_api():
    return AsyncBlestaRequest("https://example.com/api", "user", "key")


# --- Auth method ---


def test_async_header_auth_sets_headers():
    """auth_method='header' sets custom headers, no BasicAuth."""
    api = AsyncBlestaRequest(
        "https://example.com/api", "myuser", "mykey", auth_method="header"
    )
    assert api.auth_method == "header"
    assert api.client.headers["BLESTA-API-USER"] == "myuser"
    assert api.client.headers["BLESTA-API-KEY"] == "mykey"


def test_async_header_auth_default_is_basic():
    """Default auth_method is 'basic' (backward-compatible)."""
    api = AsyncBlestaRequest("https://example.com/api", "user", "key")
    assert api.auth_method == "basic"


async def test_async_header_auth_request_succeeds():
    """Header auth sends requests successfully."""
    api = AsyncBlestaRequest(
        "https://example.com/api", "user", "key", auth_method="header"
    )
    mock_response = Mock(text='{"response": {}}', status_code=200)
    with patch.object(
        api.client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        response = await api.get("clients", "getList")
    assert response.status_code == 200


# --- Constructor / repr ---


def test_async_repr():
    api = AsyncBlestaRequest("https://example.com/api", "user", "key")
    assert (
        repr(api) == "AsyncBlestaRequest(url='https://example.com/api/', user='user')"
    )


def test_async_base_url_normalization():
    api = AsyncBlestaRequest("https://example.com/api/", "u", "k")
    assert api.base_url == "https://example.com/api/"


def test_async_get_last_request_none():
    api = AsyncBlestaRequest("https://example.com/api", "u", "k")
    assert api.get_last_request() is None


# --- HTTP method dispatch ---


@pytest.mark.parametrize(
    "method_name,http_method",
    # DELETE goes through client.request(): httpx's delete() takes no body.
    [("get", "get"), ("post", "post"), ("put", "put"), ("delete", "request")],
)
async def test_async_http_methods(async_api, method_name, http_method):
    """Each HTTP method dispatches to the correct httpx client method."""
    mock_response = Mock(text='{"response": {"ok": true}}', status_code=200)
    with patch.object(
        async_api.client,
        http_method,
        new_callable=AsyncMock,
        return_value=mock_response,
    ):
        response = await getattr(async_api, method_name)("clients", "getList")
    assert isinstance(response, BlestaResponse)
    assert response.status_code == 200


async def test_async_delete_sends_body_over_real_transport():
    """DELETE sends its args as a JSON body through a real httpx client.

    httpx.AsyncClient.delete() accepts no body, so this goes through the
    transport rather than mocking a client method.
    """
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"response": {"ok": True}})

    api = AsyncBlestaRequest("https://example.com/api", "u", "k")
    api.client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), auth=api.client.auth
    )
    response = await api.delete("clients", "delete", {"client_id": 7})

    assert response.status_code == 200
    assert seen[0].method == "DELETE"
    assert json.loads(seen[0].content) == {"client_id": 7}


async def test_async_get_passes_params(async_api):
    """GET passes args as query params."""
    mock_response = Mock(text='{"response": {}}', status_code=200)
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, return_value=mock_response
    ) as mock_get:
        await async_api.get("clients", "getList", {"status": "active"})
    mock_get.assert_called_once_with(
        "https://example.com/api/clients/getList.json",
        params={"status": "active"},
    )


async def test_async_post_passes_json(async_api):
    """POST passes args as JSON body."""
    mock_response = Mock(text='{"response": {}}', status_code=200)
    with patch.object(
        async_api.client, "post", new_callable=AsyncMock, return_value=mock_response
    ) as mock_post:
        await async_api.post("clients", "create", {"name": "Test"})
    mock_post.assert_called_once_with(
        "https://example.com/api/clients/create.json",
        json={"name": "Test"},
    )


async def test_async_submit_invalid_action(async_api):
    """Invalid action raises ValueError."""
    with pytest.raises(ValueError, match="Invalid HTTP action"):
        await async_api.submit("clients", "getList", action="PATCH")


async def test_async_submit_tracks_last_request(async_api):
    """submit() updates get_last_request()."""
    mock_response = Mock(text='{"response": {}}', status_code=200)
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        await async_api.get("clients", "getList", {"page": 1})
    last = async_api.get_last_request()
    assert last["url"] == "https://example.com/api/clients/getList.json"
    assert last["args"] == {"page": 1}


# --- Error handling ---


async def test_async_network_error(async_api):
    """Network error returns BlestaResponse with status_code=0."""
    import httpx

    with patch.object(
        async_api.client,
        "get",
        new_callable=AsyncMock,
        side_effect=httpx.ConnectError("connection refused"),
    ):
        response = await async_api.get("clients", "getList")
    assert response.status_code == 0


# --- Retry ---


@patch("blesta_sdk._retry.random.random", return_value=1.0)
@patch("blesta_sdk._async_client.asyncio.sleep", new_callable=AsyncMock)
async def test_async_retry_on_500(mock_sleep, _mock_random):
    """Retries on 5xx, succeeds on second attempt."""
    api = AsyncBlestaRequest("https://example.com/api", "u", "k", max_retries=2)
    responses = [
        Mock(text="error", status_code=500),
        Mock(text='{"response": []}', status_code=200),
    ]
    with patch.object(api.client, "get", new_callable=AsyncMock, side_effect=responses):
        response = await api.get("clients", "getList")
    assert response.status_code == 200
    mock_sleep.assert_called_once_with(1)


@patch("blesta_sdk._retry.random.random", return_value=1.0)
@patch("blesta_sdk._async_client.asyncio.sleep", new_callable=AsyncMock)
async def test_async_retry_exhausted(mock_sleep, _mock_random):
    """Returns last response after all retries fail."""
    api = AsyncBlestaRequest("https://example.com/api", "u", "k", max_retries=2)
    mock_response = Mock(text="error", status_code=502)
    with patch.object(
        api.client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        response = await api.get("clients", "getList")
    assert response.status_code == 502
    assert mock_sleep.call_count == 2


async def test_async_no_retry_on_4xx(async_api):
    """4xx responses are not retried."""
    mock_response = Mock(text='{"errors": {"message": "not found"}}', status_code=404)
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        response = await async_api.get("clients", "get", {"id": 999})
    assert response.status_code == 404


# --- Pagination ---


async def test_async_iter_all(async_api):
    """iter_all yields items across pages and stops on empty."""
    responses = [
        Mock(text=json.dumps({"response": [{"id": 1}, {"id": 2}]}), status_code=200),
        Mock(text=json.dumps({"response": [{"id": 3}]}), status_code=200),
        Mock(text=json.dumps({"response": []}), status_code=200),
    ]
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, side_effect=responses
    ):
        result = [item async for item in async_api.iter_all("clients", "getList")]
    assert result == [{"id": 1}, {"id": 2}, {"id": 3}]


async def test_async_get_all(async_api):
    """get_all returns a flat list from all pages."""
    responses = [
        Mock(text=json.dumps({"response": [{"id": 1}]}), status_code=200),
        Mock(text=json.dumps({"response": []}), status_code=200),
    ]
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, side_effect=responses
    ):
        result = await async_api.get_all("clients", "getList")
    assert result == [{"id": 1}]


async def test_async_iter_all_stops_on_error(async_api):
    """iter_all stops on non-200 status."""
    responses = [
        Mock(text=json.dumps({"response": [{"id": 1}]}), status_code=200),
        Mock(text="error", status_code=500),
    ]
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, side_effect=responses
    ):
        result = [item async for item in async_api.iter_all("clients", "getList")]
    assert result == [{"id": 1}]


async def test_async_iter_all_single_object(async_api):
    """iter_all yields a single object and stops."""
    mock_response = Mock(
        text=json.dumps({"response": {"id": 1, "name": "test"}}), status_code=200
    )
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        result = [item async for item in async_api.iter_all("clients", "get")]
    assert result == [{"id": 1, "name": "test"}]


# --- count() ---


async def test_async_count(async_api):
    """count() returns integer from API response."""
    mock_response = Mock(text=json.dumps({"response": 22376}), status_code=200)
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        result = await async_api.count("transactions")
    assert result == 22376


async def test_async_count_returns_zero_on_error(async_api):
    """count() returns 0 on non-200."""
    mock_response = Mock(text="error", status_code=500)
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        assert await async_api.count("transactions") == 0


# --- extract() ---


async def test_async_extract(async_api):
    """extract() fetches multiple targets and returns dict."""
    responses = [
        # clients: 1 page + empty
        Mock(text=json.dumps({"response": [{"id": 1}]}), status_code=200),
        Mock(text=json.dumps({"response": []}), status_code=200),
        # invoices: 1 page + empty
        Mock(text=json.dumps({"response": [{"id": 10}]}), status_code=200),
        Mock(text=json.dumps({"response": []}), status_code=200),
    ]
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, side_effect=responses
    ):
        result = await async_api.extract(
            [
                ("clients", "getList"),
                ("invoices", "getList"),
            ]
        )
    assert "clients.getList" in result
    assert "invoices.getList" in result


async def test_async_extract_with_args(async_api):
    """extract() passes args through to get_all."""
    responses = [
        Mock(text=json.dumps({"response": [{"id": 1}]}), status_code=200),
        Mock(text=json.dumps({"response": []}), status_code=200),
    ]
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, side_effect=responses
    ):
        result = await async_api.extract(
            [
                ("transactions", "getList", {"status": "approved"}),
            ]
        )
    assert "transactions.getList" in result


# --- Context manager ---


async def test_async_context_manager():
    """async with closes the client."""
    api = AsyncBlestaRequest("https://example.com/api", "user", "key")
    with patch.object(api.client, "aclose", new_callable=AsyncMock) as mock_close:
        async with api as ctx:
            assert ctx is api
            mock_close.assert_not_called()
        mock_close.assert_called_once()


# --- Report methods ---


async def test_async_get_report(async_api):
    """get_report builds correct vars[] args."""
    mock_response = Mock(text="Package,Revenue\nPkg1,100", status_code=200)
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, return_value=mock_response
    ) as mock_get:
        await async_api.get_report("package_revenue", "2025-01-01", "2025-01-31")
    call_args = mock_get.call_args
    assert "vars[start_date]" in call_args.kwargs["params"]
    assert "vars[end_date]" in call_args.kwargs["params"]


async def test_async_get_report_series(async_api):
    """get_report_series returns flat list with _period keys."""
    csv_text = "Package,Revenue\nPkg1,100"
    mock_response = Mock(text=csv_text, status_code=200)
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        rows = await async_api.get_report_series(
            "package_revenue", "2025-01", "2025-02"
        )
    assert len(rows) == 2
    assert rows[0]["_period"] == "2025-01"
    assert rows[1]["_period"] == "2025-02"


async def test_async_get_report_with_extra_vars(async_api):
    """get_report wraps extra_vars keys in vars[]."""
    mock_response = Mock(text="Package,Revenue\nPkg1,100", status_code=200)
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, return_value=mock_response
    ) as mock_get:
        await async_api.get_report(
            "pkg_rev", "2025-01-01", "2025-01-31", {"currency": "USD"}
        )
    params = mock_get.call_args.kwargs["params"]
    assert params["vars[currency]"] == "USD"


async def test_async_get_report_series_skips_http_errors(async_api):
    """get_report_series skips months with non-200 status."""
    responses = [
        Mock(text="Package,Revenue\nPkg1,100", status_code=200),
        Mock(text="error", status_code=500),
    ]
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, side_effect=responses
    ):
        rows = await async_api.get_report_series(
            "package_revenue", "2025-01", "2025-02"
        )
    assert len(rows) == 1
    assert rows[0]["_period"] == "2025-01"


async def test_async_get_report_series_skips_non_csv(async_api):
    """get_report_series skips months with non-CSV responses."""
    responses = [
        Mock(text='{"response": "not csv"}', status_code=200),
        Mock(text="Package,Revenue\nPkg1,100", status_code=200),
    ]
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, side_effect=responses
    ):
        rows = await async_api.get_report_series(
            "package_revenue", "2025-01", "2025-02"
        )
    assert len(rows) == 1
    assert rows[0]["_period"] == "2025-02"


# --- get_report_series_concurrent() ---


async def test_async_get_report_series_concurrent(async_api):
    """Concurrent report series returns flat list with _period keys."""
    csv_text = '"Package","Revenue"\n"Hosting","100"\n'
    mock_response = Mock(text=csv_text, status_code=200)
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        rows = await async_api.get_report_series_concurrent(
            "package_revenue", "2025-01", "2025-03"
        )
    assert len(rows) == 3
    periods = [r["_period"] for r in rows]
    assert periods == ["2025-01", "2025-02", "2025-03"]


async def test_async_get_report_series_concurrent_skips_errors(async_api):
    """Concurrent report series skips months with non-200 status."""
    csv_ok = Mock(text='"Package","Revenue"\n"Hosting","100"\n', status_code=200)
    csv_err = Mock(text='{"errors": {"msg": "fail"}}', status_code=500)
    with patch.object(
        async_api.client,
        "get",
        new_callable=AsyncMock,
        side_effect=[csv_ok, csv_err, csv_ok],
    ):
        rows = await async_api.get_report_series_concurrent(
            "package_revenue", "2025-01", "2025-03"
        )
    assert len(rows) == 2
    assert rows[0]["_period"] == "2025-01"
    assert rows[1]["_period"] == "2025-03"


async def test_async_get_report_series_concurrent_with_semaphore(async_api):
    """max_concurrency limits parallel requests via semaphore."""
    csv_text = '"Package","Revenue"\n"Hosting","100"\n'
    mock_response = Mock(text=csv_text, status_code=200)
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        rows = await async_api.get_report_series_concurrent(
            "package_revenue", "2025-01", "2025-06", max_concurrency=2
        )
    assert len(rows) == 6


async def test_async_get_report_series_concurrent_invalid_range(async_api):
    """Invalid range raises ValueError."""
    with pytest.raises(ValueError):
        await async_api.get_report_series_concurrent(
            "package_revenue", "2025-06", "2025-01"
        )


# --- get_all_fast ---


async def test_async_get_all_fast(async_api):
    """get_all_fast fetches pages in parallel after count."""
    count_resp = Mock(text=json.dumps({"response": 50}), status_code=200)
    page1 = [{"id": i} for i in range(1, 26)]
    page2 = [{"id": i} for i in range(26, 51)]
    page1_resp = Mock(text=json.dumps({"response": page1}), status_code=200)
    page2_resp = Mock(text=json.dumps({"response": page2}), status_code=200)

    with patch.object(
        async_api.client,
        "get",
        new_callable=AsyncMock,
        side_effect=[count_resp, page1_resp, page2_resp],
    ):
        result = await async_api.get_all_fast("transactions", "getList", page_size=25)

    assert len(result) == 50
    assert result[0]["id"] == 1
    assert result[-1]["id"] == 50


async def test_async_get_all_fast_fallback_on_zero_count(async_api):
    """get_all_fast falls back to get_all when count is 0."""
    count_resp = Mock(text=json.dumps({"response": 0}), status_code=200)
    page1 = [{"id": 1}, {"id": 2}]
    page1_resp = Mock(text=json.dumps({"response": page1}), status_code=200)
    empty_resp = Mock(text=json.dumps({"response": None}), status_code=200)

    with patch.object(
        async_api.client,
        "get",
        new_callable=AsyncMock,
        side_effect=[count_resp, page1_resp, empty_resp],
    ):
        result = await async_api.get_all_fast("transactions", "getList")

    assert len(result) == 2
    assert result[0]["id"] == 1


async def test_async_get_all_fast_fallback_on_count_error(async_api):
    """get_all_fast falls back to get_all when count returns HTTP error."""
    count_resp = Mock(text='{"errors": {}}', status_code=500)
    page1 = [{"id": 1}]
    page1_resp = Mock(text=json.dumps({"response": page1}), status_code=200)
    empty_resp = Mock(text=json.dumps({"response": None}), status_code=200)

    with patch.object(
        async_api.client,
        "get",
        new_callable=AsyncMock,
        side_effect=[count_resp, page1_resp, empty_resp],
    ):
        result = await async_api.get_all_fast("transactions", "getList")

    assert len(result) == 1
    assert result[0]["id"] == 1


async def test_async_get_all_fast_batch_size(async_api):
    """get_all_fast accepts batch_size (kept for compatibility) and returns all."""
    count_resp = Mock(text=json.dumps({"response": 75}), status_code=200)
    pages = []
    for p in range(3):
        items = [{"id": p * 25 + i} for i in range(1, 26)]
        pages.append(Mock(text=json.dumps({"response": items}), status_code=200))

    with patch.object(
        async_api.client,
        "get",
        new_callable=AsyncMock,
        side_effect=[count_resp] + pages,
    ):
        result = await async_api.get_all_fast(
            "transactions", "getList", page_size=25, batch_size=2
        )

    assert len(result) == 75


async def test_async_get_all_fast_concurrency_not_capped_by_batch_size():
    """Concurrency is bounded by max_concurrency, not batch_size (#102).

    With batch_size(2) < max_concurrency(5), the old per-batch code capped
    parallelism at 2; now all pages launch under the semaphore, so peak
    in-flight requests reach max_concurrency.
    """
    api = AsyncBlestaRequest(
        "https://example.com/api", "user", "key", max_concurrency=5
    )
    concurrent = 0
    peak = 0

    async def fake_get(url: str, **kwargs: object) -> object:
        nonlocal concurrent, peak
        if "getListCount" in url:
            return Mock(text=json.dumps({"response": 250}), status_code=200, headers={})
        concurrent += 1
        peak = max(peak, concurrent)
        await asyncio.sleep(0.01)
        concurrent -= 1
        return Mock(
            text=json.dumps({"response": [{"id": 1}]}), status_code=200, headers={}
        )

    with patch.object(api.client, "get", side_effect=fake_get):
        result = await api.get_all_fast(
            "transactions", "getList", page_size=25, batch_size=2
        )
    await api.close()

    assert len(result) == 10  # 250 / 25 = 10 pages, one item each
    assert peak > 2  # exceeded batch_size -> not batch-capped
    assert peak <= 5  # bounded by max_concurrency


# --- discovery parse offload (#103) ---


async def test_resolve_discovery_offloads_parse_once(async_api):
    """The one-time schema parse runs in a worker thread, not on the loop (#103).

    Only the first call offloads; once loaded, the cheap is_loaded check skips
    the thread hop.
    """
    from blesta_sdk.discovery.registry import BlestaDiscovery

    disco = BlestaDiscovery()
    async_api._discovery = disco
    assert disco.is_loaded is False

    real_to_thread = asyncio.to_thread
    with patch(
        "blesta_sdk.core.async_client.asyncio.to_thread", wraps=real_to_thread
    ) as spy:
        first = await async_api._resolve_discovery()
        second = await async_api._resolve_discovery()

    assert first is disco and second is disco
    assert disco.is_loaded is True
    spy.assert_called_once()  # only the first call offloads the parse


# --- close() ---


async def test_async_close():
    """close() calls aclose on the httpx client."""
    api = AsyncBlestaRequest("https://example.com/api", "user", "key")
    with patch.object(api.client, "aclose", new_callable=AsyncMock) as mock_close:
        await api.close()
    mock_close.assert_called_once()


# --- count() edge cases ---


async def test_async_count_none_data(async_api):
    """count() returns 0 when response has no 'response' key."""
    mock_response = Mock(text='{"other": "data"}', status_code=200)
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        assert await async_api.count("transactions") == 0


async def test_async_count_non_numeric(async_api):
    """count() returns 0 for non-numeric response data."""
    mock_response = Mock(
        text=json.dumps({"response": {"unexpected": "dict"}}), status_code=200
    )
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        assert await async_api.count("transactions") == 0


# --- retry edge cases ---


@patch("blesta_sdk._retry.random.random", return_value=1.0)
@patch("blesta_sdk._async_client.asyncio.sleep", new_callable=AsyncMock)
async def test_async_retry_on_network_error(mock_sleep, _mock_random):
    """Retries on network error, succeeds on second attempt."""
    import httpx

    api = AsyncBlestaRequest("https://example.com/api", "u", "k", max_retries=1)
    mock_response = Mock(text='{"response": []}', status_code=200)
    with patch.object(
        api.client,
        "get",
        new_callable=AsyncMock,
        side_effect=[httpx.ConnectError("refused"), mock_response],
    ):
        response = await api.get("clients", "getList")
    assert response.status_code == 200
    mock_sleep.assert_called_once()


# --- Pagination edge cases ---


async def test_async_iter_all_forwards_args(async_api):
    """iter_all passes args through to get."""
    responses = [
        Mock(text=json.dumps({"response": []}), status_code=200),
    ]
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, side_effect=responses
    ) as mock_get:
        _ = [
            item
            async for item in async_api.iter_all(
                "invoices", "getList", {"status": "active"}
            )
        ]
    mock_get.assert_called_once_with(
        "https://example.com/api/invoices/getList.json",
        params={"status": "active", "page": 1},
    )


async def test_async_iter_all_start_page(async_api):
    """iter_all respects start_page parameter."""
    responses = [
        Mock(text=json.dumps({"response": []}), status_code=200),
    ]
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, side_effect=responses
    ) as mock_get:
        _ = [
            item
            async for item in async_api.iter_all("invoices", "getList", start_page=5)
        ]
    mock_get.assert_called_once_with(
        "https://example.com/api/invoices/getList.json",
        params={"page": 5},
    )


async def test_async_iter_all_yields_falsy_scalar_data(async_api):
    """iter_all yields falsy scalars (0, False) rather than treating them as empty.

    Previously this test asserted result == [] which was the buggy behavior:
    falsy scalars were silently dropped instead of being yielded (#10).
    Non-list responses are yielded as a single item and stop pagination.
    """
    mock_response = Mock(text=json.dumps({"response": 0}), status_code=200)
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        result = [item async for item in async_api.iter_all("invoices", "getList")]
    assert result == [0]


# --- extract() edge cases ---


async def test_async_extract_empty_targets(async_api):
    """extract([]) returns empty dict."""
    result = await async_api.extract([])
    assert result == {}


# --- count() edge cases ---


async def test_async_count_custom_method(async_api):
    """count() respects custom method name."""
    mock_response = Mock(text=json.dumps({"response": 5}), status_code=200)
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, return_value=mock_response
    ) as mock_get:
        result = await async_api.count(
            "clients", "getStatusCount", {"status": "active"}
        )
    mock_get.assert_called_once_with(
        "https://example.com/api/clients/getStatusCount.json",
        params={"status": "active"},
    )
    assert result == 5


async def test_async_count_handles_string_number(async_api):
    """count() converts string '100' to int 100."""
    mock_response = Mock(text=json.dumps({"response": "100"}), status_code=200)
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        assert await async_api.count("transactions") == 100


async def test_async_count_returns_zero_for_zero(async_api):
    """count() returns 0 when API returns 0."""
    mock_response = Mock(text=json.dumps({"response": 0}), status_code=200)
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        assert await async_api.count("transactions") == 0


# --- get_report_series_pages ---


async def test_async_get_report_series_pages(async_api):
    """get_report_series_pages yields (period, response) tuples."""
    csv_text = "Package,Revenue\nPkg1,100"
    responses = [
        Mock(text=csv_text, status_code=200),
        Mock(text=csv_text, status_code=200),
        Mock(text=csv_text, status_code=200),
    ]
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, side_effect=responses
    ):
        result = [
            (period, resp)
            async for period, resp in async_api.get_report_series_pages(
                "package_revenue", "2025-01", "2025-03"
            )
        ]
    assert len(result) == 3
    assert result[0][0] == "2025-01"
    assert result[1][0] == "2025-02"
    assert result[2][0] == "2025-03"
    assert all(isinstance(r[1], BlestaResponse) for r in result)


# --- call() helpers ---


async def test_async_call_infers_http_method(async_api):
    """call() with no action infers from discovery schema."""
    mock_response = Mock(text='{"response": []}', status_code=200)
    with (
        patch.object(
            async_api.client,
            "get",
            new_callable=AsyncMock,
            return_value=mock_response,
        ),
        patch(
            "blesta_sdk._discovery.BlestaDiscovery.resolve_http_method",
            return_value="GET",
        ),
    ):
        response = await async_api.call("clients", "getList")
    assert response.status_code == 200


async def test_async_call_explicit_action(async_api):
    """call() with explicit action skips discovery."""
    mock_response = Mock(text='{"response": 1}', status_code=200)
    with patch.object(
        async_api.client, "post", new_callable=AsyncMock, return_value=mock_response
    ):
        response = await async_api.call("clients", "create", action="POST")
    assert response.status_code == 200


async def test_async_call_all(async_api):
    """call_all() delegates to get_all()."""
    with patch.object(
        async_api, "get_all", new_callable=AsyncMock, return_value=[{"id": 1}]
    ) as mock:
        result = await async_api.call_all("clients", "getList")
    assert result == [{"id": 1}]
    mock.assert_called_once_with("clients", "getList", None, 1)


async def test_async_count_for(async_api):
    """count_for() resolves the count method via discovery."""
    with (
        patch(
            "blesta_sdk._discovery.BlestaDiscovery.suggest_pagination_pair",
            return_value="getListCount",
        ),
        patch.object(
            async_api, "count", new_callable=AsyncMock, return_value=42
        ) as mock_count,
    ):
        result = await async_api.count_for("clients")
    assert result == 42
    mock_count.assert_called_once_with("clients", "getListCount", None)


async def test_async_count_for_fallback(async_api):
    """count_for() falls back to method + 'Count' if discovery returns None."""
    with (
        patch(
            "blesta_sdk._discovery.BlestaDiscovery.suggest_pagination_pair",
            return_value=None,
        ),
        patch.object(
            async_api, "count", new_callable=AsyncMock, return_value=5
        ) as mock_count,
    ):
        result = await async_api.count_for("clients", "getAll")
    assert result == 5
    mock_count.assert_called_once_with("clients", "getAllCount", None)


async def test_async_call_heuristic_fallback(async_api):
    """call() uses prefix heuristic when schema cannot resolve the method."""
    mock_response = Mock(text='{"response": null}', status_code=200)
    with (
        patch.object(
            async_api.client,
            "request",
            new_callable=AsyncMock,
            return_value=mock_response,
        ) as mock_delete,
        patch(
            "blesta_sdk._discovery.BlestaDiscovery.resolve_http_method",
            return_value="_UNRESOLVED_",
        ),
    ):
        response = await async_api.call("clients", "deleteService")
    assert response.status_code == 200
    mock_delete.assert_called_once()


async def test_async_call_ambiguous_method_defaults_to_post(async_api):
    """call() defaults to POST with warning when method name is ambiguous."""
    mock_response = Mock(text='{"response": null}', status_code=200)
    with (
        patch.object(
            async_api.client,
            "post",
            new_callable=AsyncMock,
            return_value=mock_response,
        ) as mock_post,
        patch(
            "blesta_sdk._discovery.BlestaDiscovery.resolve_http_method",
            return_value="_UNRESOLVED_",
        ),
    ):
        response = await async_api.call("clients", "doSomething")
    assert response.status_code == 200
    mock_post.assert_called_once()


# --- PaginationError (async) ---


async def test_async_iter_all_on_error_raise(async_api):
    """iter_all with on_error='raise' raises PaginationError with partial items."""
    from blesta_sdk import PaginationError

    responses = [
        Mock(text=json.dumps({"response": [{"id": 1}]}), status_code=200),
        Mock(text="error", status_code=500),
    ]
    with (
        patch.object(
            async_api.client, "get", new_callable=AsyncMock, side_effect=responses
        ),
        pytest.raises(PaginationError) as exc_info,
    ):
        _ = [
            item
            async for item in async_api.iter_all("clients", "getList", on_error="raise")
        ]
    assert exc_info.value.page == 2
    assert exc_info.value.status_code == 500
    assert exc_info.value.partial_items == [{"id": 1}]


# --- max_pages (async) ---


async def test_async_iter_all_max_pages(async_api):
    """iter_all stops after max_pages."""
    responses = [
        Mock(text=json.dumps({"response": [{"id": 1}]}), status_code=200),
        Mock(text=json.dumps({"response": [{"id": 2}]}), status_code=200),
        Mock(text=json.dumps({"response": [{"id": 3}]}), status_code=200),
    ]
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, side_effect=responses
    ):
        result = [
            item async for item in async_api.iter_all("clients", "getList", max_pages=2)
        ]
    assert result == [{"id": 1}, {"id": 2}]


async def test_async_get_all_max_pages(async_api):
    """get_all passes max_pages through."""
    responses = [
        Mock(text=json.dumps({"response": [{"id": 1}]}), status_code=200),
    ]
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, side_effect=responses
    ):
        result = await async_api.get_all("clients", "getList", max_pages=1)
    assert result == [{"id": 1}]


async def test_async_get_all_on_error_raise(async_api):
    """get_all passes on_error='raise' through to iter_all."""
    from blesta_sdk import PaginationError

    responses = [
        Mock(text=json.dumps({"response": [{"id": 1}]}), status_code=200),
        Mock(text="error", status_code=500),
    ]
    with (
        patch.object(
            async_api.client, "get", new_callable=AsyncMock, side_effect=responses
        ),
        pytest.raises(PaginationError) as exc_info,
    ):
        await async_api.get_all("clients", "getList", on_error="raise")
    assert exc_info.value.page == 2
    assert exc_info.value.status_code == 500
    assert exc_info.value.partial_items == [{"id": 1}]


async def test_async_get_all_on_error_warn_default(async_api):
    """get_all default on_error='warn' stops silently on non-200."""
    responses = [
        Mock(text=json.dumps({"response": [{"id": 1}]}), status_code=200),
        Mock(text="error", status_code=500),
    ]
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, side_effect=responses
    ):
        result = await async_api.get_all("clients", "getList")
    assert result == [{"id": 1}]


# --- extract() semaphore ---


async def test_async_extract_uses_semaphore(async_api):
    """extract() gates concurrent targets through the client semaphore."""
    responses = [
        Mock(text=json.dumps({"response": [{"id": 1}]}), status_code=200),
        Mock(text=json.dumps({"response": []}), status_code=200),
        Mock(text=json.dumps({"response": [{"id": 2}]}), status_code=200),
        Mock(text=json.dumps({"response": []}), status_code=200),
    ]
    # Use a semaphore with value 1 to force serial execution
    async_api._semaphore = asyncio.Semaphore(1)
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, side_effect=responses
    ):
        result = await async_api.extract(
            [("clients", "getList"), ("invoices", "getList")]
        )
    assert "clients.getList" in result
    assert "invoices.getList" in result


async def test_async_extract_no_semaphore_starvation():
    """extract() semaphore is held per-request, not per-target.

    With max_concurrency=1, a slow multi-page target must not block a
    fast single-page target from making progress.  The requests from
    both targets should interleave rather than all pages of target-1
    completing before target-2 makes any request.

    We verify interleaving by recording request call order and checking
    that the fast target's request is NOT the very last call (i.e. it
    was not forced to wait for all slow-target pages to finish).
    """
    call_log: list[str] = []
    # Slow target: 3 pages then empty terminator
    # Fast target: 1 page then empty terminator
    # With starvation (old code): slow p1, slow p2, slow p3, slow empty,
    #   fast p1, fast empty  → fast target's first request is call #5
    # Without starvation (new code): interleaved, fast target appears early.

    slow_pages = [
        Mock(text=json.dumps({"response": [{"id": i}]}), status_code=200, headers={})
        for i in range(1, 4)
    ]
    slow_pages.append(
        Mock(text=json.dumps({"response": []}), status_code=200, headers={})
    )
    fast_pages = [
        Mock(text=json.dumps({"response": [{"id": 10}]}), status_code=200, headers={}),
        Mock(text=json.dumps({"response": []}), status_code=200, headers={}),
    ]

    slow_iter = iter(slow_pages)
    fast_iter = iter(fast_pages)

    async def fake_get(url: str, **kwargs: object) -> object:
        if "slow" in url:
            call_log.append("slow")
            return next(slow_iter)
        else:
            call_log.append("fast")
            return next(fast_iter)

    api = AsyncBlestaRequest(
        "https://example.com/api", "user", "key", max_concurrency=1
    )
    with patch.object(api.client, "get", side_effect=fake_get):
        result = await api.extract([("slow", "getList"), ("fast", "getList")])

    assert len(result["slow.getList"]) == 3
    assert len(result["fast.getList"]) == 1

    # With per-request semaphore, the fast target's request must NOT wait
    # until all slow pages are done.  Confirm interleaving: the fast target
    # should appear before the final slow call.
    first_fast_idx = next(i for i, v in enumerate(call_log) if v == "fast")
    last_slow_idx = max(i for i, v in enumerate(call_log) if v == "slow")
    # If there were starvation, first_fast_idx > last_slow_idx (fast waits
    # for all slow pages).  With interleaving, fast appears before some slow.
    assert first_fast_idx < last_slow_idx, (
        f"Semaphore starvation detected: fast target's first request (index "
        f"{first_fast_idx}) came after all slow-target requests (last slow "
        f"at index {last_slow_idx}). call_log={call_log}"
    )


# --- Repeat page detection (async) ---


async def test_async_iter_all_repeat_detection(async_api):
    """iter_all stops after 3 identical consecutive pages."""
    same_data = [{"id": 1}]
    responses = [
        Mock(text=json.dumps({"response": same_data}), status_code=200)
        for _ in range(5)
    ]
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, side_effect=responses
    ):
        result = [item async for item in async_api.iter_all("clients", "getList")]
    assert result == [{"id": 1}, {"id": 1}, {"id": 1}]


# --- iter_pages (async) ---


async def test_async_iter_pages(async_api):
    """iter_pages yields each page as a list."""
    responses = [
        Mock(text=json.dumps({"response": [{"id": 1}, {"id": 2}]}), status_code=200),
        Mock(text=json.dumps({"response": [{"id": 3}]}), status_code=200),
        Mock(text=json.dumps({"response": []}), status_code=200),
    ]
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, side_effect=responses
    ):
        pages = [p async for p in async_api.iter_pages("clients", "getList")]
    assert pages == [[{"id": 1}, {"id": 2}], [{"id": 3}]]


async def test_async_iter_pages_max_pages(async_api):
    """iter_pages stops after max_pages."""
    responses = [
        Mock(text=json.dumps({"response": [{"id": 1}]}), status_code=200),
        Mock(text=json.dumps({"response": [{"id": 2}]}), status_code=200),
    ]
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, side_effect=responses
    ):
        pages = [
            p async for p in async_api.iter_pages("clients", "getList", max_pages=1)
        ]
    assert pages == [[{"id": 1}]]


async def test_async_iter_pages_single_object(async_api):
    """iter_pages wraps single object in list."""
    mock_resp = Mock(text=json.dumps({"response": {"id": 1}}), status_code=200)
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, return_value=mock_resp
    ):
        pages = [p async for p in async_api.iter_pages("clients", "get")]
    assert pages == [[{"id": 1}]]


async def test_async_iter_pages_on_error_raise(async_api):
    """iter_pages with on_error='raise' raises PaginationError with partial_items."""
    from blesta_sdk import PaginationError

    responses = [
        Mock(text=json.dumps({"response": [{"id": 1}]}), status_code=200),
        Mock(text="error", status_code=500),
    ]
    with (
        patch.object(
            async_api.client, "get", new_callable=AsyncMock, side_effect=responses
        ),
        pytest.raises(PaginationError) as exc_info,
    ):
        _ = [
            p
            async for p in async_api.iter_pages("clients", "getList", on_error="raise")
        ]
    assert exc_info.value.page == 2
    assert exc_info.value.status_code == 500
    assert exc_info.value.partial_items == [{"id": 1}]


async def test_async_iter_pages_repeat_detection(async_api):
    """iter_pages stops after 3 identical consecutive pages."""
    same_data = [{"id": 1}]
    responses = [
        Mock(text=json.dumps({"response": same_data}), status_code=200)
        for _ in range(5)
    ]
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, side_effect=responses
    ):
        pages = [p async for p in async_api.iter_pages("clients", "getList")]
    assert pages == [[{"id": 1}], [{"id": 1}], [{"id": 1}]]


async def test_async_iter_pages_on_error_raise_page1(async_api):
    """iter_pages on_error='raise' on page 1 returns empty partial_items."""
    from blesta_sdk import PaginationError

    responses = [Mock(text="error", status_code=500)]
    with (
        patch.object(
            async_api.client, "get", new_callable=AsyncMock, side_effect=responses
        ),
        pytest.raises(PaginationError) as exc_info,
    ):
        _ = [
            p
            async for p in async_api.iter_pages("clients", "getList", on_error="raise")
        ]
    assert exc_info.value.page == 1
    assert exc_info.value.partial_items == []


async def test_async_iter_all_warn_does_not_accumulate(async_api):
    """iter_all with on_error='warn' does not accumulate a collected list."""
    responses = [
        Mock(text=json.dumps({"response": [{"id": i}]}), status_code=200)
        for i in range(1, 4)
    ] + [Mock(text=json.dumps({"response": []}), status_code=200)]
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, side_effect=responses
    ):
        items = [item async for item in async_api.iter_all("clients", "getList")]
    assert items == [{"id": 1}, {"id": 2}, {"id": 3}]


async def test_async_iter_all_raise_accumulates_partial_items(async_api):
    """iter_all with on_error='raise' accumulates items for PaginationError."""
    from blesta_sdk import PaginationError

    responses = [
        Mock(text=json.dumps({"response": [{"id": 1}, {"id": 2}]}), status_code=200),
        Mock(text=json.dumps({"response": [{"id": 3}]}), status_code=200),
        Mock(text="error", status_code=500),
    ]
    with (
        patch.object(
            async_api.client, "get", new_callable=AsyncMock, side_effect=responses
        ),
        pytest.raises(PaginationError) as exc_info,
    ):
        _ = [
            item
            async for item in async_api.iter_all("clients", "getList", on_error="raise")
        ]
    assert exc_info.value.partial_items == [{"id": 1}, {"id": 2}, {"id": 3}]


async def test_async_get_last_request_contextvar_only(async_api):
    """get_last_request returns only ContextVar value, not instance attr."""
    from blesta_sdk._async_client import _last_request_var

    # Manually set instance attr but not ContextVar
    async_api._last_request = {"url": "stale", "args": {}}
    _last_request_var.set(None)
    assert async_api.get_last_request() is None


async def test_async_get_last_request_concurrent_determinism(async_api):
    """get_last_request returns per-task value under asyncio.gather."""
    results = {}

    async def _task(model: str, method: str, label: str):
        mock_resp = Mock(text='{"response": {}}', status_code=200)
        with patch.object(
            async_api.client, "get", new_callable=AsyncMock, return_value=mock_resp
        ):
            await async_api.get(model, method)
        results[label] = async_api.get_last_request()

    await asyncio.gather(
        _task("clients", "getList", "a"),
        _task("invoices", "getAll", "b"),
    )
    assert results["a"]["url"].endswith("clients/getList.json")
    assert results["b"]["url"].endswith("invoices/getAll.json")


# --- Retry safety (async, idempotent-only) ---


@patch("blesta_sdk._retry.random.random", return_value=1.0)
@patch("blesta_sdk._async_client.asyncio.sleep", new_callable=AsyncMock)
async def test_async_post_not_retried_by_default(mock_sleep, _mock_random):
    """POST is not retried when retry_mutations=False (default)."""
    api = AsyncBlestaRequest("https://example.com/api", "u", "k", max_retries=3)
    mock_response = Mock(text="error", status_code=500)
    with patch.object(
        api.client, "post", new_callable=AsyncMock, return_value=mock_response
    ) as mock_post:
        response = await api.post("clients", "create")
    assert response.status_code == 500
    assert mock_post.call_count == 1
    mock_sleep.assert_not_called()


@patch("blesta_sdk._retry.random.random", return_value=1.0)
@patch("blesta_sdk._async_client.asyncio.sleep", new_callable=AsyncMock)
async def test_async_retry_mutations_does_not_retry_on_5xx(mock_sleep, _mock_random):
    """POST with retry_mutations=True must NOT retry on 5xx (#12).

    A 5xx does not guarantee the write never reached Blesta; retrying
    risks duplicating billing records.
    """
    api = AsyncBlestaRequest(
        "https://example.com/api",
        "u",
        "k",
        max_retries=3,
        retry_mutations=True,
    )
    with patch.object(
        api.client,
        "post",
        new_callable=AsyncMock,
        return_value=Mock(text="error", status_code=500),
    ) as mock_post:
        response = await api.post("clients", "create")
    assert response.status_code == 500
    assert mock_post.call_count == 1, "POST must not be retried on 5xx"
    mock_sleep.assert_not_called()


@patch("blesta_sdk._retry.random.random", return_value=1.0)
@patch("blesta_sdk._async_client.asyncio.sleep", new_callable=AsyncMock)
async def test_async_retry_mutations_retries_on_429(mock_sleep, _mock_random):
    """POST with retry_mutations=True DOES retry on 429 (rate-limit)."""
    api = AsyncBlestaRequest(
        "https://example.com/api",
        "u",
        "k",
        max_retries=1,
        retry_mutations=True,
    )
    responses = [
        Mock(text='{"error": "rate limited"}', status_code=429, headers={}),
        Mock(text='{"response": "ok"}', status_code=200, headers={}),
    ]
    with patch.object(
        api.client, "post", new_callable=AsyncMock, side_effect=responses
    ):
        response = await api.post("clients", "create")
    assert response.status_code == 200


# --- get_all_fast verify ---


async def test_async_get_all_fast_verify_detects_change(async_api):
    """get_all_fast with verify=True re-counts and logs on count change."""
    count_resp1 = Mock(text=json.dumps({"response": 25}), status_code=200)
    page1 = [{"id": i} for i in range(1, 26)]
    page1_resp = Mock(text=json.dumps({"response": page1}), status_code=200)
    count_resp2 = Mock(text=json.dumps({"response": 30}), status_code=200)

    with patch.object(
        async_api.client,
        "get",
        new_callable=AsyncMock,
        side_effect=[count_resp1, page1_resp, count_resp2],
    ):
        result = await async_api.get_all_fast(
            "transactions", "getList", page_size=25, verify=True
        )
    assert len(result) == 25


async def test_async_get_all_fast_verify_no_warning_on_match(async_api):
    """get_all_fast with verify=True does not warn when counts match."""
    count_resp = Mock(text=json.dumps({"response": 25}), status_code=200)
    page1 = [{"id": i} for i in range(1, 26)]
    page1_resp = Mock(text=json.dumps({"response": page1}), status_code=200)

    with patch.object(
        async_api.client,
        "get",
        new_callable=AsyncMock,
        side_effect=[count_resp, page1_resp, count_resp],
    ):
        result = await async_api.get_all_fast(
            "transactions", "getList", page_size=25, verify=True
        )
    assert len(result) == 25


# --- Concurrency control ---


def test_async_default_max_concurrency():
    """Default max_concurrency is 10."""
    api = AsyncBlestaRequest("https://example.com/api", "u", "k")
    assert api._semaphore._value == 10


def test_async_custom_max_concurrency():
    """Custom max_concurrency is respected."""
    api = AsyncBlestaRequest("https://example.com/api", "u", "k", max_concurrency=5)
    assert api._semaphore._value == 5


# --- ContextVar last_request ---


async def test_async_last_request_contextvar(async_api):
    """submit() sets ContextVar for task-safe last_request."""
    from blesta_sdk._async_client import _last_request_var

    mock_response = Mock(text='{"response": {}}', status_code=200)
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        await async_api.get("clients", "getList", {"page": 1})
    ctx_val = _last_request_var.get(None)
    assert ctx_val is not None
    assert ctx_val["url"] == "https://example.com/api/clients/getList.json"


# --- Discovery caching (async) ---


def test_async_discovery_cached():
    """_get_discovery() returns the same module-level singleton."""
    from blesta_sdk._discovery import _get_discovery

    _get_discovery.cache_clear()
    api = AsyncBlestaRequest("https://example.com/api", "u", "k")
    d1 = api._get_discovery()
    d2 = api._get_discovery()
    assert d1 is d2
    _get_discovery.cache_clear()


# --- CSV mutation fix (async) ---


async def test_async_report_series_no_csv_mutation(async_api):
    """get_report_series does not mutate cached CSV row dicts."""
    csv_text = "Package,Revenue\nPkg1,100"
    mock_resp = Mock(text=csv_text, status_code=200)
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, return_value=mock_resp
    ):
        rows = await async_api.get_report_series("pkg_rev", "2025-01", "2025-02")
    assert rows[0]["_period"] == "2025-01"
    assert rows[1]["_period"] == "2025-02"

    # Verify fresh csv_data is not mutated
    from blesta_sdk._response import BlestaResponse as BR

    original = BR(csv_text, 200)
    assert original.csv_data is not None
    assert "_period" not in original.csv_data[0]


# --- URL validation (security) ---


@pytest.mark.parametrize(
    "model,method",
    [
        ("http://evil.com/x", "getList"),
        ("//evil.com/x", "getList"),
        ("/admin", "getList"),
        ("../internal", "getList"),
        ("clients", "../../etc/passwd"),
        ("clients", "/deleteAll"),
        ("clients", "http://evil.com"),
        ("..\\internal", "getList"),
        ("clients", "..\\secret"),
        ("", "getList"),
        ("clients", ""),
        ("clients ", "getList"),
        ("clients", "get List"),
        ("clients\t", "getList"),
        ("clients\n", "getList"),
        ("clients\x00", "getList"),
        ("clients", "\x00getList"),
        ("clients?foo=1", "getList"),
        ("clients", "getList?x=1"),
        ("clients#frag", "getList"),
        ("clients", "getList#frag"),
    ],
)
async def test_async_url_validation_rejects_unsafe_segments(async_api, model, method):
    with pytest.raises(ValueError):
        await async_api.submit(model, method)


def test_async_url_validation_allows_valid_segments():
    api = AsyncBlestaRequest("https://example.com/api", "u", "k")
    api._validate_segment("clients", "model")
    api._validate_segment("plugin.model", "model")
    api._validate_segment("getList", "method")
    api._validate_segment("getListCount", "method")
    api._validate_segment("report_manager", "model")


async def test_async_url_construction_uses_concatenation(async_api):
    """Constructed URL uses string concat, not urljoin."""
    mock_response = Mock(text='{"response": {}}', status_code=200)
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, return_value=mock_response
    ) as mock_get:
        await async_api.get("clients", "getList")
    called_url = mock_get.call_args[0][0]
    assert called_url == "https://example.com/api/clients/getList.json"


async def test_async_url_construction_plugin_model(async_api):
    """Plugin dot notation produces correct URL."""
    mock_response = Mock(text='{"response": {}}', status_code=200)
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, return_value=mock_response
    ) as mock_get:
        await async_api.get("support_manager.tickets", "getList")
    called_url = mock_get.call_args[0][0]
    assert called_url == (
        "https://example.com/api/support_manager.tickets/getList.json"
    )


# --- Response headers plumbing ---


async def test_async_response_headers_accessible(async_api):
    """Headers from the HTTP response are stored on BlestaResponse."""
    mock_response = Mock(
        text='{"response": {}}',
        status_code=200,
        headers={"Content-Type": "application/json", "X-Custom": "value"},
    )
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        response = await async_api.get("clients", "getList")
    assert response.headers["Content-Type"] == "application/json"
    assert response.headers["X-Custom"] == "value"


async def test_async_response_retry_after_header_readable(async_api):
    """Retry-After header is accessible as a string for downstream use."""
    mock_response = Mock(
        text='{"error": "rate limited"}',
        status_code=429,
        headers={"Retry-After": "120"},
    )
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        response = await async_api.get("clients", "getList")
    assert response.headers["Retry-After"] == "120"
    assert response.status_code == 429


async def test_async_response_network_error_has_empty_headers(async_api):
    """Network errors produce a response with empty headers."""
    import httpx

    with patch.object(
        async_api.client,
        "get",
        new_callable=AsyncMock,
        side_effect=httpx.ConnectError("connection refused"),
    ):
        response = await async_api.get("clients", "getList")
    assert response.status_code == 0
    assert response.headers == {}


# --- 429 rate-limit retry ---


@patch("blesta_sdk._retry.random.random", return_value=1.0)
@patch("blesta_sdk._async_client.asyncio.sleep", new_callable=AsyncMock)
async def test_async_retry_on_429_with_retry_after(mock_sleep, _mock_random):
    """429 with Retry-After header sleeps for the specified duration."""
    api = AsyncBlestaRequest("https://example.com/api", "u", "k", max_retries=2)
    responses = [
        Mock(
            text='{"error": "rate limited"}',
            status_code=429,
            headers={"Retry-After": "5"},
        ),
        Mock(text='{"response": []}', status_code=200, headers={}),
    ]
    with patch.object(api.client, "get", new_callable=AsyncMock, side_effect=responses):
        response = await api.get("clients", "getList")
    assert response.status_code == 200
    mock_sleep.assert_called_once_with(5)


@patch("blesta_sdk._retry.random.random", return_value=1.0)
@patch("blesta_sdk._async_client.asyncio.sleep", new_callable=AsyncMock)
async def test_async_retry_on_429_without_retry_after(mock_sleep, _mock_random):
    """429 without Retry-After falls back to exponential backoff."""
    api = AsyncBlestaRequest("https://example.com/api", "u", "k", max_retries=2)
    responses = [
        Mock(text='{"error": "rate limited"}', status_code=429, headers={}),
        Mock(text='{"response": []}', status_code=200, headers={}),
    ]
    with patch.object(api.client, "get", new_callable=AsyncMock, side_effect=responses):
        response = await api.get("clients", "getList")
    assert response.status_code == 200
    mock_sleep.assert_called_once_with(1)  # 2^0 * (0.5 + 1.0*0.5) = 1


async def test_async_no_retry_on_429_when_max_retries_zero(async_api):
    """429 is not retried when max_retries is 0 (default)."""
    mock_response = Mock(
        text='{"error": "rate limited"}',
        status_code=429,
        headers={"Retry-After": "5"},
    )
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        response = await async_api.get("clients", "getList")
    assert response.status_code == 429


@patch("blesta_sdk._retry.random.random", return_value=1.0)
@patch("blesta_sdk._async_client.asyncio.sleep", new_callable=AsyncMock)
async def test_async_429_retry_after_headers_plumbed(mock_sleep, _mock_random):
    """Retry-After header is accessible on the final 429 response."""
    api = AsyncBlestaRequest("https://example.com/api", "u", "k", max_retries=1)
    mock_response = Mock(
        text='{"error": "rate limited"}',
        status_code=429,
        headers={"Retry-After": "60"},
    )
    with patch.object(
        api.client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        response = await api.get("clients", "getList")
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "60"


# --- raise_on_error flag (async) ---


async def test_async_raise_on_error_raises_on_4xx():
    """raise_on_error=True causes submit() to raise on 4xx."""
    import blesta_sdk

    api = AsyncBlestaRequest("https://example.com/api", "u", "k", raise_on_error=True)
    mock_response = Mock(
        text='{"errors": {"field": "bad"}}', status_code=400, headers={}
    )
    with (
        patch.object(
            api.client, "get", new_callable=AsyncMock, return_value=mock_response
        ),
        pytest.raises(blesta_sdk.BlestaAPIError) as exc_info,
    ):
        await api.get("clients", "getList")
    assert exc_info.value.status_code == 400


async def test_async_raise_on_error_raises_on_connection_error():
    """raise_on_error=True causes submit() to raise on network errors."""
    import httpx

    import blesta_sdk

    api = AsyncBlestaRequest("https://example.com/api", "u", "k", raise_on_error=True)
    with (
        patch.object(
            api.client,
            "get",
            new_callable=AsyncMock,
            side_effect=httpx.ConnectError("refused"),
        ),
        pytest.raises(blesta_sdk.BlestaConnectionError),
    ):
        await api.get("clients", "getList")


async def test_async_raise_on_error_false_returns_response():
    """raise_on_error=False (default) returns BlestaResponse on error."""
    api = AsyncBlestaRequest("https://example.com/api", "u", "k")
    mock_response = Mock(
        text='{"errors": {"field": "bad"}}', status_code=400, headers={}
    )
    with patch.object(
        api.client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        response = await api.get("clients", "getList")
    assert isinstance(response, BlestaResponse)
    assert response.status_code == 400


async def test_async_raise_on_error_429_has_retry_after():
    """raise_on_error=True populates retry_after from httpx headers."""
    import blesta_sdk

    api = AsyncBlestaRequest("https://example.com/api", "u", "k", raise_on_error=True)
    mock_response = Mock(
        text='{"error": "rate limited"}',
        status_code=429,
        headers={"Retry-After": "30"},
    )
    with (
        patch.object(
            api.client, "get", new_callable=AsyncMock, return_value=mock_response
        ),
        pytest.raises(blesta_sdk.BlestaRateLimitError) as exc_info,
    ):
        await api.get("clients", "getList")
    assert exc_info.value.retry_after == 30
    assert exc_info.value.headers["Retry-After"] == "30"


# --- Lane 3: HTTP opt-in and path validation hardening (#11, #16) ---


def test_async_http_base_url_raises_by_default():
    """http:// base URL must raise ValueError without allow_http=True."""
    with pytest.raises(ValueError, match="plaintext"):
        AsyncBlestaRequest("http://example.com/api", "user", "key")


def test_async_http_base_url_allowed_with_flag():
    """http:// base URL is permitted when allow_http=True."""
    api = AsyncBlestaRequest("http://example.com/api", "user", "key", allow_http=True)
    assert api.base_url == "http://example.com/api/"


def test_async_https_base_url_accepted_by_default():
    """https:// base URL requires no special flag."""
    api = AsyncBlestaRequest("https://example.com/api", "user", "key")
    assert api.base_url.startswith("https://")


@pytest.mark.parametrize(
    "model,method",
    [
        ("%2Fadmin", "getList"),
        ("clients", "%2e%2epasswd"),
        ("%00", "getList"),
        ("clients", "%2F%2F"),
        ("%2f", "getList"),
    ],
)
async def test_async_url_validation_rejects_percent_encoded(model, method):
    """Percent-encoded path traversal is rejected in async client (#16)."""
    api = AsyncBlestaRequest("https://example.com/api", "user", "key")
    with pytest.raises(ValueError, match="percent"):
        await api.submit(model, method)


# --- Lane 7: last_request copy semantics and redaction (#19) ---


async def test_async_last_request_args_are_copied(async_api):
    """Mutating args after submit does not change last_request."""
    args = {"client_id": 1}
    mock_response = Mock(text='{"response": {}}', status_code=200, headers={})
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        await async_api.get("clients", "getList", args)
    args["client_id"] = 999  # mutate original
    last = async_api.get_last_request()
    assert (
        last["args"]["client_id"] == 1
    ), "last_request must not reflect post-call mutation"


@pytest.mark.parametrize(
    "sensitive_key",
    [
        "password",
        "passwd",
        "token",
        "api_key",
        "secret",
        "private_key",
        "card_number",
        "cvv",
        "cvc",
        "account_number",
        "routing_number",
        "ssn",
        "pin",
    ],
)
async def test_async_last_request_redacts_sensitive_keys(async_api, sensitive_key):
    """Sensitive args are redacted in get_last_request() output (#19)."""
    args = {sensitive_key: "super-secret-value", "page": 1}
    mock_response = Mock(text='{"response": {}}', status_code=200, headers={})
    with patch.object(
        async_api.client, "post", new_callable=AsyncMock, return_value=mock_response
    ):
        await async_api.post("clients", "create", args)
    last = async_api.get_last_request()
    assert last["args"][sensitive_key] == "***"
    assert last["args"]["page"] == 1


async def test_async_last_request_non_sensitive_keys_pass_through(async_api):
    """Non-sensitive args are not redacted."""
    args = {"client_id": 42, "status": "active"}
    mock_response = Mock(text='{"response": {}}', status_code=200, headers={})
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        await async_api.get("clients", "getList", args)
    last = async_api.get_last_request()
    assert last["args"]["client_id"] == 42
    assert last["args"]["status"] == "active"


async def test_async_get_last_request_redacts_nested_args():
    """Nested sensitive values are redacted; original args are not mutated."""
    api = AsyncBlestaRequest("https://example.com/api", "u", "k")
    args = {
        "name": "Alice",
        "auth": {"password": "secret"},
        "cards": [{"card_number": "4111111111111111", "cvv": "123"}],
    }
    mock_response = Mock(text='{"response": {"id": 1}}', status_code=200, headers={})
    with patch.object(
        api.client, "post", new_callable=AsyncMock, return_value=mock_response
    ):
        await api.post("clients", "create", args)
    last = api.get_last_request()
    assert last is not None
    assert last["args"] == {
        "name": "Alice",
        "auth": {"password": "***"},
        "cards": [{"card_number": "***", "cvv": "***"}],
    }
    # Original not mutated.
    assert args["auth"]["password"] == "secret"
    assert args["cards"][0]["card_number"] == "4111111111111111"


# --- #28: async header auth — client.auth should be None ---


def test_async_header_auth_sets_auth_none():
    """auth_method='header' means client.auth is None (#28)."""
    api = AsyncBlestaRequest(
        "https://example.com/api", "myuser", "mykey", auth_method="header"
    )
    assert api.client.auth is None
    assert api.client.headers.get("BLESTA-API-USER") == "myuser"
    assert api.client.headers.get("BLESTA-API-KEY") == "mykey"


# --- #31: get_all_fast(verify=True) count-mismatch path logs warning ---


async def test_get_all_fast_verify_count_mismatch_logs_warning(caplog, async_api):
    """get_all_fast(verify=True) logs warning when count changes (#31)."""
    import logging

    count1 = Mock(text=json.dumps({"response": 25}), status_code=200)
    page_data = [{"id": i} for i in range(25)]
    page_resp = Mock(text=json.dumps({"response": page_data}), status_code=200)
    count2 = Mock(text=json.dumps({"response": 30}), status_code=200)

    with (
        patch.object(
            async_api.client,
            "get",
            new_callable=AsyncMock,
            side_effect=[count1, page_resp, count2],
        ),
        caplog.at_level(logging.WARNING),
    ):
        result = await async_api.get_all_fast(
            "clients", "getList", verify=True, page_size=25
        )
    assert len(result) == 25
    assert any("count changed" in r.message for r in caplog.records)


# --- QC gap coverage (#50) ---


def test_async_injected_discovery_is_used():
    """AsyncBlestaRequest accepts a pre-built BlestaDiscovery via discovery=.

    _get_discovery() must return the injected instance, not the singleton.
    """
    from blesta_sdk import BlestaDiscovery

    mock_disco = BlestaDiscovery()
    api = AsyncBlestaRequest("https://example.com/api", "u", "k", discovery=mock_disco)
    assert api._get_discovery() is mock_disco


async def test_async_get_all_fast_non_200_page_excluded(async_api):
    """get_all_fast excludes items from pages that return non-200 status.

    Covers _async_client.py lines 524-529.
    """
    count_resp = Mock(text=json.dumps({"response": 50}), status_code=200)
    page1 = [{"id": i} for i in range(1, 26)]
    page1_resp = Mock(text=json.dumps({"response": page1}), status_code=200)
    # page 2 returns a server error
    page2_err = Mock(text='{"errors": {}}', status_code=500)

    with patch.object(
        async_api.client,
        "get",
        new_callable=AsyncMock,
        side_effect=[count_resp, page1_resp, page2_err],
    ):
        result = await async_api.get_all_fast("transactions", "getList", page_size=25)

    # Only items from the successful page should be present
    assert len(result) == 25
    assert result[0]["id"] == 1


async def test_async_get_all_fast_null_data_page_excluded(async_api):
    """get_all_fast handles a page that returns null data without crashing.

    Covers _async_client.py line 532.
    """
    count_resp = Mock(text=json.dumps({"response": 25}), status_code=200)
    page1 = [{"id": i} for i in range(1, 26)]
    page1_resp = Mock(text=json.dumps({"response": page1}), status_code=200)

    with patch.object(
        async_api.client,
        "get",
        new_callable=AsyncMock,
        side_effect=[count_resp, page1_resp],
    ):
        result = await async_api.get_all_fast("transactions", "getList", page_size=25)

    assert len(result) == 25


async def test_async_get_all_fast_explicit_null_data(async_api):
    """get_all_fast returns empty list for a page with explicit null response.

    Covers _async_client.py line 532 (falsy data branch in _fetch_page).
    """
    count_resp = Mock(text=json.dumps({"response": 25}), status_code=200)
    # Return a response whose .data is None (null JSON)
    null_data_resp = Mock(text='{"response": null}', status_code=200)

    with patch.object(
        async_api.client,
        "get",
        new_callable=AsyncMock,
        side_effect=[count_resp, null_data_resp],
    ):
        result = await async_api.get_all_fast("transactions", "getList", page_size=25)

    assert result == []


async def test_async_iter_pages_warn_stops_on_page1_error(async_api):
    """iter_pages with on_error='warn' (default) stops on first-page non-200.

    Covers _async_client.py line 445.
    """
    responses = [Mock(text="error", status_code=500)]
    with patch.object(
        async_api.client, "get", new_callable=AsyncMock, side_effect=responses
    ):
        pages = [p async for p in async_api.iter_pages("clients", "getList")]
    assert pages == []


async def test_async_get_report_series_concurrent_non_csv_skipped(async_api):
    """get_report_series_concurrent skips months with non-CSV (JSON) responses.

    Covers _async_client.py lines 788-793.
    """
    json_resp = Mock(text='{"response": "not csv data"}', status_code=200)
    csv_resp = Mock(text='"Package","Revenue"\n"Hosting","100"\n', status_code=200)

    with patch.object(
        async_api.client,
        "get",
        new_callable=AsyncMock,
        side_effect=[json_resp, csv_resp],
    ):
        rows = await async_api.get_report_series_concurrent(
            "package_revenue", "2025-01", "2025-02"
        )

    # JSON month is skipped; only CSV month contributes rows
    assert len(rows) == 1
    assert rows[0]["_period"] == "2025-02"


def test_async_import_error_when_httpx_missing():
    """Importing AsyncBlestaRequest raises ImportError with helpful message
    when httpx is not installed.

    Covers __init__.py lines 39-40.
    """
    import sys

    # Simulate httpx being absent by patching the import inside __init__
    with patch.dict(sys.modules, {"blesta_sdk.core.async_client": None}):
        # Force re-evaluation of the lazy __getattr__
        import importlib

        import blesta_sdk

        importlib.reload(blesta_sdk)

        with pytest.raises(ImportError) as exc_info:
            _ = blesta_sdk.AsyncBlestaRequest

    assert "httpx" in str(exc_info.value)
    assert "pip install" in str(exc_info.value)

    # Restore the module to a working state so later tests are unaffected
    importlib.reload(blesta_sdk)


# --- #44: async call_all() schema GET validation ---


async def test_async_call_all_schema_validates_get(async_api):
    """call_all() proceeds when schema confirms the method is GET."""
    responses = [
        Mock(text=json.dumps({"response": [{"id": 1}]}), status_code=200),
        Mock(text=json.dumps({"response": []}), status_code=200),
    ]
    with (
        patch(
            "blesta_sdk._discovery.BlestaDiscovery.resolve_http_method",
            return_value="GET",
        ),
        patch.object(
            async_api.client, "get", new_callable=AsyncMock, side_effect=responses
        ),
    ):
        result = await async_api.call_all("invoices", "getList")
    assert result == [{"id": 1}]


async def test_async_call_all_schema_rejects_non_get(async_api):
    """call_all() raises ValueError when schema says method is not GET."""
    with (
        patch(
            "blesta_sdk._discovery.BlestaDiscovery.resolve_http_method",
            return_value="POST",
        ),
        pytest.raises(ValueError, match="schema says HTTP method is 'POST'"),
    ):
        await async_api.call_all("invoices", "create")


async def test_async_call_all_no_schema_proceeds(async_api):
    """call_all() proceeds when schema cannot resolve the method (unresolved)."""
    responses = [
        Mock(text=json.dumps({"response": [{"id": 2}]}), status_code=200),
        Mock(text=json.dumps({"response": []}), status_code=200),
    ]
    with (
        patch(
            "blesta_sdk._discovery.BlestaDiscovery.resolve_http_method",
            return_value="_UNRESOLVED_",
        ),
        patch.object(
            async_api.client, "get", new_callable=AsyncMock, side_effect=responses
        ),
    ):
        result = await async_api.call_all("invoices", "getList")
    assert result == [{"id": 2}]


# --- #45: max_concurrency=0 deadlock prevention ---


def test_async_max_concurrency_zero_raises():
    """max_concurrency=0 raises ValueError to prevent semaphore deadlock."""
    with pytest.raises(ValueError, match="max_concurrency must be >= 1"):
        AsyncBlestaRequest("https://example.com/api", "u", "k", max_concurrency=0)


def test_async_max_concurrency_negative_raises():
    """max_concurrency=-1 raises ValueError."""
    with pytest.raises(ValueError, match="max_concurrency must be >= 1"):
        AsyncBlestaRequest("https://example.com/api", "u", "k", max_concurrency=-1)


def test_async_max_concurrency_valid():
    """max_concurrency=5 constructs the client successfully."""
    api = AsyncBlestaRequest("https://example.com/api", "u", "k", max_concurrency=5)
    assert api._semaphore._value == 5


# --- #51: async count_for() fallback warning parity ---


async def test_async_count_for_fallback_warning(caplog, async_api):
    """count_for() logs a warning when falling back to 'Count' suffix."""
    import logging

    with (
        patch(
            "blesta_sdk._discovery.BlestaDiscovery.suggest_pagination_pair",
            return_value=None,
        ),
        patch.object(
            async_api, "count", new_callable=AsyncMock, return_value=7
        ) as mock_count,
        caplog.at_level(logging.WARNING),
    ):
        result = await async_api.count_for("clients", "getList")
    assert result == 7
    mock_count.assert_called_once_with("clients", "getListCount", None)
    assert any("falling back" in r.message for r in caplog.records)


async def test_async_count_for_with_schema(caplog, async_api):
    """count_for() uses schema-provided count method without warning."""
    import logging

    with (
        patch(
            "blesta_sdk._discovery.BlestaDiscovery.suggest_pagination_pair",
            return_value="getListCount",
        ),
        patch.object(
            async_api, "count", new_callable=AsyncMock, return_value=99
        ) as mock_count,
        caplog.at_level(logging.WARNING),
    ):
        result = await async_api.count_for("transactions", "getList")
    assert result == 99
    mock_count.assert_called_once_with("transactions", "getListCount", None)
    assert not any("falling back" in r.message for r in caplog.records)


# --- call() consults the schema for core and plugin models (#155) ---


@pytest.mark.parametrize(
    ("model", "method", "expected"),
    [
        # Schema says DELETE; the name heuristic would fall back to POST.
        ("clients", "clearClientCache", "DELETE"),
        # Schema says GET; the name heuristic would fall back to POST.
        ("support_manager.support_manager_tickets", "checkLoopBack", "GET"),
    ],
)
async def test_async_call_uses_schema_for_lowercase_model(
    async_api, model, method, expected
):
    with patch.object(async_api, "submit", new_callable=AsyncMock) as mock_submit:
        await async_api.call(model, method)
    mock_submit.assert_awaited_once_with(model, method, None, expected)
