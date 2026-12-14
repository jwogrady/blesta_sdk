# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 John W. O'Grady
import json
import os
import sys
from unittest.mock import MagicMock, Mock, patch

import pytest
import requests
from requests.adapters import HTTPAdapter

import blesta_sdk
from blesta_sdk import BlestaDiscovery, BlestaRequest, BlestaResponse
from blesta_sdk._cli import cli
from blesta_sdk._dateutil import _month_boundaries

# _cli and _dateutil are internal modules. Tests below that use cli() and
# _month_boundaries() verify private behavior and may need updating if the
# internal module structure changes.


# --- Public API contract tests ---


def test_all_exports():
    """__all__ exposes exactly the public API surface."""
    assert set(blesta_sdk.__all__) == {
        "AsyncBlestaRequest",
        "BlestaAPIError",
        "BlestaAuthError",
        "BlestaCLIRequest",
        "BlestaConnectionError",
        "BlestaDiscovery",
        "BlestaEnvConfig",
        "BlestaError",
        "BlestaRateLimitError",
        "BlestaReadOnlyError",
        "BlestaRequest",
        "BlestaResponse",
        "BlestaServerError",
        "MethodSpec",
        "PaginationError",
        "__version__",
    }


def test_version():
    assert blesta_sdk.__version__ != "unknown"
    assert isinstance(blesta_sdk.__version__, str)


def test_version_fallback_on_package_not_found():
    """_get_version returns 'unknown' when the package is not installed.

    Covers __init__.py lines 53-54.
    """
    from importlib.metadata import PackageNotFoundError

    with patch(
        "importlib.metadata.version", side_effect=PackageNotFoundError("blesta_sdk")
    ):
        import importlib

        importlib.reload(blesta_sdk)
        assert blesta_sdk.__version__ == "unknown"

    # Restore the real version for subsequent tests
    importlib.reload(blesta_sdk)


# --- BlestaRequest: HTTP method dispatch ---


@pytest.mark.parametrize(
    "method,session_method",
    [("get", "get"), ("post", "post"), ("put", "put"), ("delete", "delete")],
)
def test_http_method_returns_response(blesta_request, method, session_method):
    with patch.object(blesta_request.session, session_method) as mock:
        mock.return_value = Mock(text='{"success": true}', status_code=200)
        response = getattr(blesta_request, method)("clients", "action", {"k": "v"})

    assert isinstance(response, BlestaResponse)
    assert response.status_code == 200
    assert response.raw == '{"success": true}'


@pytest.mark.parametrize(
    "action,kwarg",
    [("GET", "params"), ("POST", "json"), ("PUT", "json"), ("DELETE", "json")],
)
def test_submit_passes_args_correctly(action, kwarg):
    """GET sends params=, POST/PUT/DELETE send json=."""
    api = BlestaRequest("https://example.com/api", "user", "key")
    with patch.object(api.session, action.lower()) as mock:
        mock.return_value = Mock(text='{"response": {}}', status_code=200)
        api.submit("clients", "getList", {"status": "active"}, action)

    _, call_kwargs = mock.call_args
    assert kwarg in call_kwargs
    assert call_kwargs[kwarg] == {"status": "active"}


def test_submit_invalid_action(blesta_request):
    # Intentional type violation: passing a string not in the Literal type
    # to verify the runtime ValueError guard.
    with pytest.raises(ValueError):
        blesta_request.submit("clients", "getList", {}, "INVALID")


def test_request_exception(blesta_request):
    with patch.object(
        blesta_request.session, "get", side_effect=requests.RequestException("Error")
    ):
        response = blesta_request.get("clients", "getList")

    assert isinstance(response, BlestaResponse)
    assert response.status_code == 0
    assert response.raw is not None
    assert "Error" in response.raw


# --- BlestaRequest: get_last_request ---


def test_get_last_request_returns_none_initially():
    api = BlestaRequest("https://example.com/api", "user", "key")
    assert api.get_last_request() is None


def test_get_last_request(blesta_request):
    with patch.object(blesta_request.session, "get") as mock_get:
        mock_get.return_value = Mock(text='{"success": true}', status_code=200)
        blesta_request.get("clients", "getList", {"status": "active"})

    last = blesta_request.get_last_request()
    assert last["url"] == blesta_request.base_url + "clients/getList.json"
    assert last["args"] == {"status": "active"}


# --- BlestaRequest: constructor ---


def test_base_url_normalization():
    a = BlestaRequest("https://x.com/api", "u", "k")
    b = BlestaRequest("https://x.com/api/", "u", "k")
    assert a.base_url == b.base_url == "https://x.com/api/"


def test_default_timeout():
    api = BlestaRequest("https://example.com/api", "user", "key")
    assert api.timeout == 30


def test_custom_timeout():
    api = BlestaRequest("https://example.com/api", "user", "key", timeout=60)
    assert api.timeout == 60


def test_timeout_passed_to_requests():
    api = BlestaRequest("https://example.com/api", "user", "key", timeout=10)
    with patch.object(api.session, "get") as mock_get:
        mock_get.return_value = Mock(text='{"response": {}}', status_code=200)
        api.get("clients", "getList")

    mock_get.assert_called_once_with(
        "https://example.com/api/clients/getList.json",
        params={},
        timeout=10,
    )


# --- BlestaRequest: connection pool tuning ---


def test_default_pool_settings():
    """Default pool_connections and pool_maxsize are 10."""
    api = BlestaRequest("https://example.com/api", "user", "key")
    adapter = api.session.get_adapter("https://example.com")
    assert isinstance(adapter, HTTPAdapter)
    assert vars(adapter)["_pool_connections"] == 10
    assert vars(adapter)["_pool_maxsize"] == 10


def test_custom_pool_settings():
    """Custom pool_connections and pool_maxsize are respected."""
    api = BlestaRequest(
        "https://example.com/api",
        "user",
        "key",
        pool_connections=5,
        pool_maxsize=20,
    )
    adapter = api.session.get_adapter("https://example.com")
    assert isinstance(adapter, HTTPAdapter)
    assert vars(adapter)["_pool_connections"] == 5
    assert vars(adapter)["_pool_maxsize"] == 20


def test_http_adapter_mounted():
    """Both http:// and https:// have the custom adapter."""
    api = BlestaRequest("https://example.com/api", "user", "key")
    https_adapter = api.session.get_adapter("https://example.com")
    http_adapter = api.session.get_adapter("http://example.com")
    assert isinstance(https_adapter, HTTPAdapter)
    assert isinstance(http_adapter, HTTPAdapter)


# --- BlestaRequest: auth_method ---


def test_header_auth_sets_headers():
    """auth_method='header' sets custom headers, no BasicAuth."""
    api = BlestaRequest(
        "https://example.com/api", "myuser", "mykey", auth_method="header"
    )
    assert api.auth_method == "header"
    assert api.session.auth is None
    assert api.session.headers["BLESTA-API-USER"] == "myuser"
    assert api.session.headers["BLESTA-API-KEY"] == "mykey"


def test_header_auth_default_is_basic():
    """Default auth_method is 'basic' (backward-compatible)."""
    api = BlestaRequest("https://example.com/api", "user", "key")
    assert api.auth_method == "basic"
    assert api.session.auth is not None


def test_header_auth_request_succeeds():
    """Header auth sends requests successfully."""
    api = BlestaRequest("https://example.com/api", "user", "key", auth_method="header")
    with patch.object(api.session, "get") as mock_get:
        mock_get.return_value = Mock(text='{"response": {}}', status_code=200)
        response = api.get("clients", "getList")
    assert response.status_code == 200
    mock_get.assert_called_once()


# --- BlestaRequest: context manager / close ---


def test_context_manager():
    api = BlestaRequest("https://example.com/api", "user", "key")
    with patch.object(api.session, "close") as mock_close:
        with api as ctx:
            assert ctx is api
            mock_close.assert_not_called()
        mock_close.assert_called_once()


def test_close():
    api = BlestaRequest("https://example.com/api", "user", "key")
    with patch.object(api.session, "close") as mock_close:
        api.close()
        mock_close.assert_called_once()


# --- BlestaResponse: data parsing ---


def test_data_returns_parsed_response_field():
    response = BlestaResponse('{"response": {"success": true}}', 200)
    assert response.data == {"success": True}


def test_data_returns_none_when_key_missing():
    response = BlestaResponse('{"other": "data"}', 200)
    assert response.data is None


def test_data_returns_none_for_csv():
    csv_text = '"id","name"\n"1","John"\n'
    response = BlestaResponse(csv_text, 200)
    assert response.data is None


# --- BlestaResponse: status_code ---


def test_blesta_response_status_code():
    response = BlestaResponse('{"response": {"id": 1}}', 200)
    assert response.status_code == 200


@pytest.mark.parametrize("code", [401, 404, 500])
def test_status_code_passthrough(blesta_request, code):
    with patch.object(blesta_request.session, "get") as mock_get:
        mock_get.return_value = Mock(
            text=json.dumps({"errors": {"message": "fail"}}),
            status_code=code,
        )
        response = blesta_request.get("clients", "getList")

    assert response.status_code == code
    assert response.errors() == {"message": "fail"}


# --- BlestaResponse: errors ---


def test_errors_returns_errors_dict():
    response = BlestaResponse('{"errors": {"message": "Error occurred"}}', 400)
    assert response.errors() == {"message": "Error occurred"}


def test_errors_returns_none_on_success():
    response = BlestaResponse('{"response": {"id": 1}}', 200)
    assert response.errors() is None


def test_errors_invalid_json():
    response = BlestaResponse("Invalid JSON", 200)
    err = response.errors()
    assert err is not None
    assert "Invalid JSON response:" in err["error"]


def test_errors_fallback_non_200_without_errors_key():
    """Non-200 JSON body without 'errors' key returns fallback dict."""
    response = BlestaResponse('{"other": "data"}', 503)
    assert response.errors() == {"error": "HTTP 503 with no error details"}


# --- BlestaResponse: is_json / is_csv ---


def test_is_json_true():
    response = BlestaResponse('{"response": {"id": 1}}', 200)
    assert response.is_json is True
    assert response.is_csv is False


def test_is_csv_true():
    csv_text = '"id","name","amount"\n"1","John","100.00"\n"2","Jane","200.00"\n'
    response = BlestaResponse(csv_text, 200)
    assert response.is_csv is True
    assert response.is_json is False


def test_is_csv_false_for_empty():
    response = BlestaResponse("", 200)
    assert response.is_csv is False


def test_is_csv_false_for_single_line():
    response = BlestaResponse("just a string", 200)
    assert response.is_csv is False


# --- BlestaResponse: csv_data ---


def test_csv_data_parses_correctly():
    csv_text = '"id","name","amount"\n"1","John","100.00"\n"2","Jane","200.00"\n'
    response = BlestaResponse(csv_text, 200)
    data = response.csv_data
    assert data is not None
    assert len(data) == 2
    assert data[0] == {"id": "1", "name": "John", "amount": "100.00"}
    assert data[1] == {"id": "2", "name": "Jane", "amount": "200.00"}


def test_csv_data_returns_none_for_json():
    response = BlestaResponse('{"response": {"id": 1}}', 200)
    assert response.csv_data is None


def test_csv_data_cached_after_first_access():
    """Second csv_data access returns cached result, not a re-parse."""
    csv_text = '"id","name"\n"1","John"\n"2","Jane"\n'
    response = BlestaResponse(csv_text, 200)
    first = response.csv_data
    second = response.csv_data
    assert first is second  # same object, not re-parsed


def test_csv_data_caches_none_for_non_csv():
    """csv_data caches None result for non-CSV responses."""
    response = BlestaResponse('{"response": {"id": 1}}', 200)
    assert response.csv_data is None
    # Access again — should hit cache, not re-evaluate is_csv
    assert response.csv_data is None


def test_csv_response_no_errors():
    csv_text = '"id","name"\n"1","John"\n'
    response = BlestaResponse(csv_text, 200)
    assert response.errors() is None


def test_csv_response_with_error_status():
    csv_text = '"id","name"\n"1","John"\n'
    response = BlestaResponse(csv_text, 500)
    assert response.is_csv is False  # non-200 never classified as CSV
    errors = response.errors()
    assert errors is not None
    assert "HTTP 500" in errors["error"]


# --- BlestaResponse: edge cases ---


def test_empty_body_response():
    response = BlestaResponse("", 200)
    assert response.is_json is False
    assert response.is_csv is False
    assert response.data is None
    assert response.errors() == {"error": "Empty response body"}


def test_none_body_response():
    """None body should degrade gracefully, not raise TypeError."""
    response = BlestaResponse(None, 200)
    assert response.is_json is False
    assert response.is_csv is False
    assert response.data is None
    assert response.errors() == {"error": "Empty response body"}


# --- Pagination tests ---


def test_iter_all_iterates(blesta_request):
    responses = [
        BlestaResponse(json.dumps({"response": [{"id": 1}, {"id": 2}]}), 200),
        BlestaResponse(json.dumps({"response": [{"id": 3}]}), 200),
        BlestaResponse(json.dumps({"response": []}), 200),
    ]

    with patch.object(blesta_request, "get", side_effect=responses):
        result = list(blesta_request.iter_all("invoices", "getList"))

    assert result == [{"id": 1}, {"id": 2}, {"id": 3}]


def test_get_all_returns_list(blesta_request):
    responses = [
        BlestaResponse(json.dumps({"response": [{"id": 1}]}), 200),
        BlestaResponse(json.dumps({"response": []}), 200),
    ]

    with patch.object(blesta_request, "get", side_effect=responses):
        result = blesta_request.get_all("invoices", "getList")

    assert isinstance(result, list)
    assert result == [{"id": 1}]


def test_iter_all_stops_on_error(blesta_request):
    responses = [
        BlestaResponse(json.dumps({"response": [{"id": 1}]}), 200),
        BlestaResponse('{"errors": {"message": "Forbidden"}}', 403),
    ]

    with patch.object(blesta_request, "get", side_effect=responses):
        result = list(blesta_request.iter_all("invoices", "getList"))

    assert result == [{"id": 1}]


def test_iter_all_stops_on_none_response(blesta_request):
    responses = [
        BlestaResponse('{"other": "data"}', 200),
    ]

    with patch.object(blesta_request, "get", side_effect=responses):
        result = list(blesta_request.iter_all("invoices", "getList"))

    assert result == []


def test_iter_all_yields_falsy_scalar_data(blesta_request):
    """iter_all yields falsy scalars (0, False) rather than treating them as empty.

    Previously this test asserted result == [] which was the buggy behavior:
    falsy scalars were silently dropped instead of being yielded (#10).
    Non-list responses are yielded as a single item and stop pagination.
    """
    responses = [
        BlestaResponse(json.dumps({"response": 0}), 200),
    ]

    with patch.object(blesta_request, "get", side_effect=responses):
        result = list(blesta_request.iter_all("invoices", "getList"))

    assert result == [0]


def test_iter_all_forwards_args(blesta_request):
    responses = [
        BlestaResponse(json.dumps({"response": []}), 200),
    ]

    with patch.object(blesta_request, "get", side_effect=responses) as mock_get:
        list(blesta_request.iter_all("invoices", "getList", {"status": "active"}))

    mock_get.assert_called_once_with(
        "invoices", "getList", {"status": "active", "page": 1}
    )


def test_iter_all_start_page(blesta_request):
    responses = [
        BlestaResponse(json.dumps({"response": []}), 200),
    ]

    with patch.object(blesta_request, "get", side_effect=responses) as mock_get:
        list(blesta_request.iter_all("invoices", "getList", start_page=5))

    mock_get.assert_called_once_with("invoices", "getList", {"page": 5})


def test_iter_all_single_object_response(blesta_request):
    responses = [
        BlestaResponse(json.dumps({"response": {"id": 1, "name": "John"}}), 200),
    ]

    with patch.object(blesta_request, "get", side_effect=responses):
        result = list(blesta_request.iter_all("clients", "get"))

    assert result == [{"id": 1, "name": "John"}]


# --- Report helper tests ---


def test_get_report_builds_correct_args(blesta_request):
    csv_text = '"id","amount"\n"1","100.00"\n'
    mock_response = BlestaResponse(csv_text, 200)

    with patch.object(blesta_request, "get", return_value=mock_response) as mock_get:
        response = blesta_request.get_report(
            "tax_liability", "2025-01-01", "2025-01-31"
        )

    mock_get.assert_called_once_with(
        "report_manager",
        "fetchAll",
        {
            "type": "tax_liability",
            "vars[start_date]": "2025-01-01",
            "vars[end_date]": "2025-01-31",
        },
    )
    assert response.is_csv
    assert len(response.csv_data) == 1


def test_get_report_with_extra_vars(blesta_request):
    csv_text = '"id","amount"\n"1","100.00"\n'
    mock_response = BlestaResponse(csv_text, 200)

    with patch.object(blesta_request, "get", return_value=mock_response) as mock_get:
        blesta_request.get_report(
            "tax_liability",
            "2025-01-01",
            "2025-01-31",
            extra_vars={"company_id": "1"},
        )

    expected_args = {
        "type": "tax_liability",
        "vars[start_date]": "2025-01-01",
        "vars[end_date]": "2025-01-31",
        "vars[company_id]": "1",
    }
    mock_get.assert_called_once_with("report_manager", "fetchAll", expected_args)


def test_get_report_extra_vars_already_wrapped(blesta_request):
    csv_text = '"id","amount"\n"1","100.00"\n'
    mock_response = BlestaResponse(csv_text, 200)

    with patch.object(blesta_request, "get", return_value=mock_response) as mock_get:
        blesta_request.get_report(
            "tax_liability",
            "2025-01-01",
            "2025-01-31",
            extra_vars={"vars[company_id]": "1"},
        )

    call_args = mock_get.call_args[0][2]
    assert "vars[company_id]" in call_args
    assert "vars[vars[company_id]]" not in call_args


# --- _month_boundaries tests (internal) ---


def test_month_boundaries_single_month():
    result = _month_boundaries("2025-01", "2025-01")
    assert result == [("2025-01-01", "2025-01-31", "2025-01")]


def test_month_boundaries_three_months():
    result = _month_boundaries("2025-01", "2025-03")
    assert len(result) == 3
    assert result[0] == ("2025-01-01", "2025-01-31", "2025-01")
    assert result[1] == ("2025-02-01", "2025-02-28", "2025-02")
    assert result[2] == ("2025-03-01", "2025-03-31", "2025-03")


def test_month_boundaries_february_leap_year():
    result = _month_boundaries("2024-02", "2024-02")
    assert result == [("2024-02-01", "2024-02-29", "2024-02")]


def test_month_boundaries_february_non_leap_year():
    result = _month_boundaries("2025-02", "2025-02")
    assert result == [("2025-02-01", "2025-02-28", "2025-02")]


def test_month_boundaries_crosses_year():
    result = _month_boundaries("2024-11", "2025-02")
    assert len(result) == 4
    assert result[0][2] == "2024-11"
    assert result[1][2] == "2024-12"
    assert result[2][2] == "2025-01"
    assert result[3][2] == "2025-02"


def test_month_boundaries_full_year():
    result = _month_boundaries("2025-01", "2025-12")
    assert len(result) == 12
    assert result[0][2] == "2025-01"
    assert result[11][2] == "2025-12"


def test_month_boundaries_reversed_raises():
    with pytest.raises(ValueError, match="after"):
        _month_boundaries("2025-06", "2025-01")


def test_month_boundaries_invalid_format_raises():
    with pytest.raises(ValueError):
        _month_boundaries("2025", "2025-01")


def test_month_boundaries_invalid_month_raises():
    with pytest.raises(ValueError):
        _month_boundaries("2025-13", "2025-14")


def test_month_boundaries_december_last_day():
    result = _month_boundaries("2025-12", "2025-12")
    assert result == [("2025-12-01", "2025-12-31", "2025-12")]


# --- get_report_series_pages tests ---


def _make_csv_response(csv_text, status_code=200):
    return BlestaResponse(csv_text, status_code)


def test_get_report_series_pages_yields_tuples(blesta_request):
    csv_text = '"Package","Revenue"\n"Hosting","100.00"\n'
    responses = [
        _make_csv_response(csv_text),
        _make_csv_response(csv_text),
        _make_csv_response(csv_text),
    ]

    with patch.object(blesta_request, "get_report", side_effect=responses):
        result = list(
            blesta_request.get_report_series_pages(
                "package_revenue", "2025-01", "2025-03"
            )
        )

    assert len(result) == 3
    assert all(isinstance(t, tuple) and len(t) == 2 for t in result)
    assert result[0][0] == "2025-01"
    assert result[1][0] == "2025-02"
    assert result[2][0] == "2025-03"


def test_get_report_series_pages_passes_extra_vars(blesta_request):
    csv_text = '"id","amount"\n"1","100.00"\n'

    with patch.object(
        blesta_request, "get_report", return_value=_make_csv_response(csv_text)
    ) as mock_report:
        list(
            blesta_request.get_report_series_pages(
                "tax_liability",
                "2025-01",
                "2025-01",
                extra_vars={"company_id": "1"},
            )
        )

    mock_report.assert_called_once_with(
        "tax_liability", "2025-01-01", "2025-01-31", {"company_id": "1"}
    )


def test_get_report_series_pages_yields_errors(blesta_request):
    csv_ok = _make_csv_response('"id","amount"\n"1","100"\n')
    csv_err = BlestaResponse('{"errors": {"message": "fail"}}', 500)

    with patch.object(
        blesta_request, "get_report", side_effect=[csv_ok, csv_err, csv_ok]
    ):
        result = list(
            blesta_request.get_report_series_pages(
                "package_revenue", "2025-01", "2025-03"
            )
        )

    assert len(result) == 3
    assert result[1][1].status_code == 500


def test_get_report_series_pages_invalid_range_raises(blesta_request):
    with pytest.raises(ValueError):
        list(
            blesta_request.get_report_series_pages(
                "package_revenue", "2025-06", "2025-01"
            )
        )


def test_get_report_series_pages_single_month(blesta_request):
    csv_text = '"id","amount"\n"1","100"\n'

    with patch.object(
        blesta_request, "get_report", return_value=_make_csv_response(csv_text)
    ):
        result = list(
            blesta_request.get_report_series_pages(
                "package_revenue", "2025-06", "2025-06"
            )
        )

    assert len(result) == 1
    assert result[0][0] == "2025-06"


def test_get_report_series_pages_calls_correct_dates(blesta_request):
    csv_text = '"id","amount"\n"1","100"\n'

    with patch.object(
        blesta_request, "get_report", return_value=_make_csv_response(csv_text)
    ) as mock_report:
        list(
            blesta_request.get_report_series_pages(
                "package_revenue", "2025-01", "2025-03"
            )
        )

    calls = mock_report.call_args_list
    assert calls[0].args[:3] == ("package_revenue", "2025-01-01", "2025-01-31")
    assert calls[1].args[:3] == ("package_revenue", "2025-02-01", "2025-02-28")
    assert calls[2].args[:3] == ("package_revenue", "2025-03-01", "2025-03-31")


# --- get_report_series tests ---


def test_get_report_series_returns_flat_list(blesta_request):
    csv1 = '"Package","Revenue"\n"Hosting","100"\n"SSL","50"\n'
    csv2 = '"Package","Revenue"\n"Hosting","110"\n"SSL","55"\n'

    with patch.object(
        blesta_request,
        "get_report",
        side_effect=[_make_csv_response(csv1), _make_csv_response(csv2)],
    ):
        result = blesta_request.get_report_series(
            "package_revenue", "2025-01", "2025-02"
        )

    assert len(result) == 4
    assert all(isinstance(r, dict) for r in result)


def test_get_report_series_adds_period_key(blesta_request):
    csv1 = '"Package","Revenue"\n"Hosting","100"\n'
    csv2 = '"Package","Revenue"\n"Hosting","110"\n'

    with patch.object(
        blesta_request,
        "get_report",
        side_effect=[_make_csv_response(csv1), _make_csv_response(csv2)],
    ):
        result = blesta_request.get_report_series(
            "package_revenue", "2025-01", "2025-02"
        )

    assert result[0]["_period"] == "2025-01"
    assert result[1]["_period"] == "2025-02"


def test_get_report_series_skips_http_errors(blesta_request):
    csv_ok = _make_csv_response('"Package","Revenue"\n"Hosting","100"\n')
    csv_err = BlestaResponse('{"errors": {"message": "fail"}}', 500)

    with patch.object(blesta_request, "get_report", side_effect=[csv_ok, csv_err]):
        result = blesta_request.get_report_series(
            "package_revenue", "2025-01", "2025-02"
        )

    assert len(result) == 1
    assert result[0]["_period"] == "2025-01"


def test_get_report_series_skips_non_csv(blesta_request):
    json_resp = BlestaResponse('{"response": {"id": 1}}', 200)
    csv_resp = _make_csv_response('"Package","Revenue"\n"Hosting","100"\n')

    with patch.object(blesta_request, "get_report", side_effect=[json_resp, csv_resp]):
        result = blesta_request.get_report_series(
            "package_revenue", "2025-01", "2025-02"
        )

    assert len(result) == 1
    assert result[0]["_period"] == "2025-02"


def test_get_report_series_empty_csv(blesta_request):
    csv_headers_only = _make_csv_response('"Package","Revenue"\n')

    with patch.object(blesta_request, "get_report", return_value=csv_headers_only):
        result = blesta_request.get_report_series(
            "package_revenue", "2025-01", "2025-01"
        )

    assert result == []


def test_get_report_series_all_errors_returns_empty(blesta_request):
    err = BlestaResponse('{"errors": {"message": "fail"}}', 500)

    with patch.object(blesta_request, "get_report", return_value=err):
        result = blesta_request.get_report_series(
            "package_revenue", "2025-01", "2025-03"
        )

    assert result == []


def test_get_report_series_passes_extra_vars(blesta_request):
    csv_text = '"id","amount"\n"1","100"\n'

    with patch.object(
        blesta_request, "get_report", return_value=_make_csv_response(csv_text)
    ) as mock_report:
        blesta_request.get_report_series(
            "tax_liability",
            "2025-01",
            "2025-01",
            extra_vars={"company_id": "1"},
        )

    mock_report.assert_called_once_with(
        "tax_liability", "2025-01-01", "2025-01-31", {"company_id": "1"}
    )


# --- to_dataframe tests ---


def test_to_dataframe_csv_response():
    csv_text = '"id","name","amount"\n"1","John","100.00"\n"2","Jane","200.00"\n'
    response = BlestaResponse(csv_text, 200)
    df = response.to_dataframe()
    assert len(df) == 2
    assert list(df.columns) == ["id", "name", "amount"]
    assert df.iloc[0]["name"] == "John"


def test_to_dataframe_json_list_response():
    json_text = json.dumps(
        {"response": [{"id": 1, "name": "John"}, {"id": 2, "name": "Jane"}]}
    )
    response = BlestaResponse(json_text, 200)
    df = response.to_dataframe()
    assert len(df) == 2
    assert "id" in df.columns


def test_to_dataframe_json_dict_response():
    json_text = json.dumps({"response": {"id": 1, "name": "John"}})
    response = BlestaResponse(json_text, 200)
    df = response.to_dataframe()
    assert len(df) == 1


def test_to_dataframe_no_pandas_raises():
    csv_text = '"id","name"\n"1","John"\n'
    response = BlestaResponse(csv_text, 200)
    with (
        patch.dict(sys.modules, {"pandas": None}),
        pytest.raises(ImportError, match="pip install pandas"),
    ):
        response.to_dataframe()


def test_to_dataframe_headers_only_csv():
    """Headers-only CSV (< 2 lines) is not recognized as CSV by is_csv."""
    response = BlestaResponse('"id","name"\n', 200)
    assert response.is_csv is False
    with pytest.raises(ValueError, match="neither CSV nor JSON"):
        response.to_dataframe()


def test_to_dataframe_non_parseable_raises():
    response = BlestaResponse("just some text", 200)
    with pytest.raises(ValueError, match="neither CSV nor JSON"):
        response.to_dataframe()


def test_to_dataframe_json_no_response_key_raises():
    json_text = json.dumps({"other": "data"})
    response = BlestaResponse(json_text, 200)
    with pytest.raises(ValueError, match="data is None"):
        response.to_dataframe()


def test_to_dataframe_string_data_raises():
    """JSON with non-dict/non-list data raises ValueError."""
    json_text = json.dumps({"response": "hello"})
    response = BlestaResponse(json_text, 200)
    with pytest.raises(ValueError, match="Cannot convert response of type str"):
        response.to_dataframe()


# --- CLI tests (internal) ---


def test_cli_missing_credentials(cli_env, capsys):
    with (
        patch.dict(
            os.environ,
            {"BLESTA_API_URL": "", "BLESTA_API_USER": "", "BLESTA_API_KEY": ""},
            clear=False,
        ),
        patch("sys.argv", ["blesta", "--model", "clients", "--method", "getList"]),
        pytest.raises(SystemExit, match="1"),
    ):
        cli()
    captured = capsys.readouterr()
    output = json.loads(captured.out)
    assert "Missing API credentials" in output["error"]


def test_cli_successful_get(cli_env, capsys):
    mock_response = BlestaResponse('{"response": {"clients": []}}', 200)
    with (
        patch("sys.argv", ["blesta", "--model", "clients", "--method", "getList"]),
        patch("blesta_sdk._cli.BlestaRequest") as MockApi,
    ):
        MockApi.return_value.submit.return_value = mock_response
        cli()
    captured = capsys.readouterr()
    output = json.loads(captured.out)
    assert output == {"clients": []}


def test_cli_error_response(cli_env, capsys):
    mock_response = BlestaResponse('{"errors": {"message": "Not found"}}', 404)
    with (
        patch(
            "sys.argv",
            [
                "blesta",
                "--model",
                "clients",
                "--method",
                "get",
                "--params",
                "client_id=999",
            ],
        ),
        patch("blesta_sdk._cli.BlestaRequest") as MockApi,
        pytest.raises(SystemExit, match="1"),
    ):
        MockApi.return_value.submit.return_value = mock_response
        cli()
    captured = capsys.readouterr()
    output = json.loads(captured.out)
    assert output == {"message": "Not found"}


def test_cli_with_params_and_action(cli_env):
    mock_response = BlestaResponse('{"response": {"created": true}}', 200)
    with (
        patch(
            "sys.argv",
            [
                "blesta",
                "--model",
                "clients",
                "--method",
                "create",
                "--action",
                "POST",
                "--params",
                "name=John",
                "status=active",
            ],
        ),
        patch("blesta_sdk._cli.BlestaRequest") as MockApi,
    ):
        MockApi.return_value.submit.return_value = mock_response
        cli()

    MockApi.return_value.submit.assert_called_once_with(
        "clients", "create", {"name": "John", "status": "active"}, "POST"
    )


def test_cli_params_with_equals_in_value(cli_env):
    mock_response = BlestaResponse('{"response": {"ok": true}}', 200)
    with (
        patch(
            "sys.argv",
            [
                "blesta",
                "--model",
                "clients",
                "--method",
                "get",
                "--params",
                "filter=a=b",
            ],
        ),
        patch("blesta_sdk._cli.BlestaRequest") as MockApi,
    ):
        MockApi.return_value.submit.return_value = mock_response
        cli()

    MockApi.return_value.submit.assert_called_once_with(
        "clients", "get", {"filter": "a=b"}, "GET"
    )


def test_cli_last_request_flag(cli_env, capsys):
    mock_response = BlestaResponse('{"response": {"id": 1}}', 200)
    with (
        patch(
            "sys.argv",
            [
                "blesta",
                "--model",
                "clients",
                "--method",
                "get",
                "--params",
                "client_id=1",
                "--last-request",
            ],
        ),
        patch("blesta_sdk._cli.BlestaRequest") as MockApi,
    ):
        MockApi.return_value.submit.return_value = mock_response
        MockApi.return_value.get_last_request.return_value = {
            "url": "https://example.com/api/clients/get.json",
            "args": {"client_id": "1"},
        }
        cli()
    captured = capsys.readouterr()
    assert "Last Request URL:" in captured.out
    assert "Last Request Parameters:" in captured.out


def test_cli_last_request_flag_no_previous(cli_env, capsys):
    mock_response = BlestaResponse('{"response": {"id": 1}}', 200)
    with (
        patch(
            "sys.argv",
            ["blesta", "--model", "clients", "--method", "get", "--last-request"],
        ),
        patch("blesta_sdk._cli.BlestaRequest") as MockApi,
    ):
        MockApi.return_value.submit.return_value = mock_response
        MockApi.return_value.get_last_request.return_value = None
        cli()
    captured = capsys.readouterr()
    assert "No previous API request made." in captured.out


def test_cli_last_request_on_error(cli_env, capsys):
    """--last-request output is shown even on API errors."""
    mock_response = BlestaResponse('{"errors": {"message": "Not found"}}', 404)
    with (
        patch(
            "sys.argv",
            [
                "blesta",
                "--model",
                "clients",
                "--method",
                "get",
                "--params",
                "client_id=999",
                "--last-request",
            ],
        ),
        patch("blesta_sdk._cli.BlestaRequest") as MockApi,
        pytest.raises(SystemExit, match="1"),
    ):
        MockApi.return_value.submit.return_value = mock_response
        MockApi.return_value.get_last_request.return_value = {
            "url": "https://example.com/api/clients/get.json",
            "args": {"client_id": "999"},
        }
        cli()
    captured = capsys.readouterr()
    assert "Last Request URL:" in captured.out
    assert "Last Request Parameters:" in captured.out


# --- CLI hardening tests ---


def test_cli_param_missing_equals(cli_env, capsys):
    """Param without '=' produces JSON error, not a stack trace."""
    with (
        patch(
            "sys.argv",
            [
                "blesta",
                "--model",
                "clients",
                "--method",
                "getList",
                "--params",
                "id=1",
                "badparam",
                "status=active",
            ],
        ),
        pytest.raises(SystemExit, match="1"),
    ):
        cli()
    captured = capsys.readouterr()
    output = json.loads(captured.out)
    assert "expected key=value" in output["error"]
    assert "badparam" in output["error"]
    assert "Traceback" not in captured.err


def test_cli_param_empty_string(cli_env, capsys):
    """Empty string param produces JSON error, not a stack trace."""
    with (
        patch(
            "sys.argv",
            ["blesta", "--model", "clients", "--method", "getList", "--params", ""],
        ),
        pytest.raises(SystemExit, match="1"),
    ):
        cli()
    captured = capsys.readouterr()
    output = json.loads(captured.out)
    assert "expected key=value" in output["error"]
    assert "Traceback" not in captured.err


def test_cli_param_empty_key(cli_env, capsys):
    """Param '=broken' (empty key) produces JSON error."""
    with (
        patch(
            "sys.argv",
            [
                "blesta",
                "--model",
                "clients",
                "--method",
                "getList",
                "--params",
                "=broken",
            ],
        ),
        pytest.raises(SystemExit, match="1"),
    ):
        cli()
    captured = capsys.readouterr()
    output = json.loads(captured.out)
    assert "key cannot be empty" in output["error"]
    assert "Traceback" not in captured.err


def test_cli_param_duplicate_key(cli_env, capsys, caplog):
    """Duplicate param key logs a warning; last value wins."""
    mock_response = BlestaResponse('{"response": {"ok": true}}', 200)
    with (
        patch(
            "sys.argv",
            [
                "blesta",
                "--model",
                "clients",
                "--method",
                "getList",
                "--params",
                "id=1",
                "id=2",
            ],
        ),
        patch("blesta_sdk._cli.BlestaRequest") as MockApi,
        caplog.at_level("WARNING", logger="blesta_sdk._cli"),
    ):
        MockApi.return_value.submit.return_value = mock_response
        cli()

    # Last value wins — id=2 is sent.
    call_args = MockApi.return_value.submit.call_args
    assert call_args[0][2] == {"id": "2"}
    assert "Duplicate CLI param" in caplog.text


def test_cli_unexpected_exception_produces_json(cli_env, capsys):
    """Unexpected exception is caught and emitted as JSON, no stack trace."""
    with (
        patch(
            "sys.argv",
            ["blesta", "--model", "clients", "--method", "getList"],
        ),
        patch("blesta_sdk._cli.BlestaRequest") as MockApi,
        pytest.raises(SystemExit, match="1"),
    ):
        MockApi.side_effect = RuntimeError("boom")
        cli()
    captured = capsys.readouterr()
    output = json.loads(captured.out)
    assert output["error"] == "boom"
    assert "Traceback" not in captured.err


def test_cli_action_case_insensitive(cli_env):
    """--action accepts lowercase and normalizes to uppercase."""
    mock_response = BlestaResponse('{"response": {"ok": true}}', 200)
    with (
        patch(
            "sys.argv",
            [
                "blesta",
                "--model",
                "clients",
                "--method",
                "create",
                "--action",
                "post",
            ],
        ),
        patch("blesta_sdk._cli.BlestaRequest") as MockApi,
    ):
        MockApi.return_value.submit.return_value = mock_response
        cli()

    MockApi.return_value.submit.assert_called_once_with("clients", "create", {}, "POST")


# --- CLI auth_method tests ---


def test_cli_auth_method_default_is_basic(cli_env):
    """BLESTA_AUTH_METHOD unset → BlestaRequest receives auth_method='basic'."""
    mock_response = BlestaResponse('{"response": {}}', 200)
    with (
        patch.dict(os.environ, {}, clear=False),
        patch("sys.argv", ["blesta", "--model", "clients", "--method", "getList"]),
        patch("blesta_sdk._cli.BlestaRequest") as MockApi,
    ):
        os.environ.pop("BLESTA_AUTH_METHOD", None)
        MockApi.return_value.submit.return_value = mock_response
        cli()

    MockApi.assert_called_once()
    _, kwargs = MockApi.call_args
    assert kwargs.get("auth_method") == "basic"


def test_cli_auth_method_header(cli_env):
    """BLESTA_AUTH_METHOD=header → BlestaRequest receives auth_method='header'."""
    mock_response = BlestaResponse('{"response": {}}', 200)
    with (
        patch.dict(os.environ, {"BLESTA_AUTH_METHOD": "header"}, clear=False),
        patch("sys.argv", ["blesta", "--model", "clients", "--method", "getList"]),
        patch("blesta_sdk._cli.BlestaRequest") as MockApi,
    ):
        MockApi.return_value.submit.return_value = mock_response
        cli()

    MockApi.assert_called_once()
    _, kwargs = MockApi.call_args
    assert kwargs.get("auth_method") == "header"


def test_cli_invalid_auth_method_exits(cli_env, capsys):
    """BLESTA_AUTH_METHOD with invalid value exits with JSON error."""
    with (
        patch.dict(os.environ, {"BLESTA_AUTH_METHOD": "digest"}, clear=False),
        patch("sys.argv", ["blesta", "--model", "clients", "--method", "getList"]),
        pytest.raises(SystemExit, match="1"),
    ):
        cli()
    output = json.loads(capsys.readouterr().out)
    assert "BLESTA_AUTH_METHOD" in output["error"]


def test_cli_allow_http_unset_enforces_https(cli_env, capsys):
    """http:// URL without BLESTA_ALLOW_HTTP exits with a JSON error."""
    with (
        patch.dict(
            os.environ,
            {"BLESTA_API_URL": "http://example.com/api"},
            clear=False,
        ),
        patch.dict(os.environ, {}, clear=False) as env,
        patch("sys.argv", ["blesta", "--model", "clients", "--method", "getList"]),
        pytest.raises(SystemExit, match="1"),
    ):
        env.pop("BLESTA_ALLOW_HTTP", None)
        cli()
    output = json.loads(capsys.readouterr().out)
    assert "HTTP" in output["error"] or "http" in output["error"].lower()


def test_cli_allow_http_permits_http_url(cli_env):
    """BLESTA_ALLOW_HTTP=1 allows http:// URLs."""
    mock_response = BlestaResponse('{"response": {}}', 200)
    with (
        patch.dict(
            os.environ,
            {
                "BLESTA_API_URL": "http://local.example.com/api",
                "BLESTA_ALLOW_HTTP": "1",
            },
            clear=False,
        ),
        patch("sys.argv", ["blesta", "--model", "clients", "--method", "getList"]),
        patch("blesta_sdk._cli.BlestaRequest") as MockApi,
    ):
        MockApi.return_value.submit.return_value = mock_response
        cli()

    MockApi.assert_called_once()
    _, kwargs = MockApi.call_args
    assert kwargs.get("allow_http") is True


def test_cli_allow_http_false_by_default(cli_env):
    """BLESTA_ALLOW_HTTP unset → allow_http=False passed to BlestaRequest."""
    mock_response = BlestaResponse('{"response": {}}', 200)
    with (
        patch("sys.argv", ["blesta", "--model", "clients", "--method", "getList"]),
        patch("blesta_sdk._cli.BlestaRequest") as MockApi,
    ):
        os.environ.pop("BLESTA_ALLOW_HTTP", None)
        MockApi.return_value.submit.return_value = mock_response
        cli()

    _, kwargs = MockApi.call_args
    assert kwargs.get("allow_http") is False


# --- __repr__ tests ---


def test_blesta_request_repr():
    api = BlestaRequest("https://test.example.com/api", "myuser", "mykey")
    r = repr(api)
    assert r == "BlestaRequest(url='https://test.example.com/api/', user='myuser')"


def test_blesta_response_repr_short():
    resp = BlestaResponse('{"ok": true}', 200)
    r = repr(resp)
    assert "BlestaResponse(status_code=200" in r
    assert '{"ok": true}' in r
    assert "..." not in r


def test_blesta_response_repr_long():
    body = "x" * 100
    resp = BlestaResponse(body, 200)
    r = repr(resp)
    assert "..." in r
    assert "x" * 80 in r


def test_blesta_response_repr_none():
    resp = BlestaResponse(None, 0)
    r = repr(resp)
    assert "BlestaResponse(status_code=0" in r
    assert "None" in r


# --- Retry tests ---


def test_submit_no_retry_by_default(blesta_request):
    """Default max_retries=0 means no retry on failure."""
    with patch.object(blesta_request.session, "get") as mock_get:
        mock_get.side_effect = requests.ConnectionError("refused")
        response = blesta_request.get("clients", "getList")

    assert response.status_code == 0
    assert mock_get.call_count == 1


@patch("blesta_sdk._retry.random.random", return_value=1.0)
@patch("blesta_sdk._client.time.sleep")
def test_submit_retry_on_network_error(mock_sleep, _mock_random):
    api = BlestaRequest("https://test.example.com/api", "u", "k", max_retries=2)
    with patch.object(api.session, "get") as mock_get:
        mock_get.side_effect = [
            requests.ConnectionError("refused"),
            Mock(text='{"response": []}', status_code=200),
        ]
        response = api.get("clients", "getList")

    assert response.status_code == 200
    assert mock_get.call_count == 2
    mock_sleep.assert_called_once_with(1)


@patch("blesta_sdk._retry.random.random", return_value=1.0)
@patch("blesta_sdk._client.time.sleep")
def test_submit_retry_on_500(mock_sleep, _mock_random):
    api = BlestaRequest("https://test.example.com/api", "u", "k", max_retries=2)
    with patch.object(api.session, "get") as mock_get:
        mock_get.side_effect = [
            Mock(text="Internal Server Error", status_code=500),
            Mock(text='{"response": []}', status_code=200),
        ]
        response = api.get("clients", "getList")

    assert response.status_code == 200
    assert mock_get.call_count == 2
    mock_sleep.assert_called_once_with(1)


@patch("blesta_sdk._client.time.sleep")
def test_submit_no_retry_on_4xx(mock_sleep):
    api = BlestaRequest("https://test.example.com/api", "u", "k", max_retries=3)
    with patch.object(api.session, "get") as mock_get:
        mock_get.return_value = Mock(text='{"error": "not found"}', status_code=404)
        response = api.get("clients", "get")

    assert response.status_code == 404
    assert mock_get.call_count == 1
    mock_sleep.assert_not_called()


@patch("blesta_sdk._retry.random.random", return_value=1.0)
@patch("blesta_sdk._client.time.sleep")
def test_submit_retry_exhausted(mock_sleep, _mock_random):
    api = BlestaRequest("https://test.example.com/api", "u", "k", max_retries=2)
    with patch.object(api.session, "get") as mock_get:
        mock_get.side_effect = requests.ConnectionError("refused")
        response = api.get("clients", "getList")

    assert response.status_code == 0
    assert mock_get.call_count == 3  # initial + 2 retries
    assert mock_sleep.call_count == 2


@patch("blesta_sdk._retry.random.random", return_value=1.0)
@patch("blesta_sdk._client.time.sleep")
def test_submit_retry_backoff_timing(mock_sleep, _mock_random):
    api = BlestaRequest(
        "https://test.example.com/api",
        "u",
        "k",
        max_retries=3,
        retry_mutations=True,
    )
    with patch.object(api.session, "post") as mock_post:
        mock_post.side_effect = requests.Timeout("timed out")
        api.post("clients", "create")

    # Backoff: 2^0=1, 2^1=2, 2^2=4
    assert mock_sleep.call_args_list == [
        ((1,),),
        ((2,),),
        ((4,),),
    ]


# --- Extract tests ---


def test_extract_multiple_targets(blesta_request):
    with patch.object(blesta_request, "get_all") as mock_get_all:
        mock_get_all.side_effect = [
            [{"id": 1}, {"id": 2}],
            [{"id": 10}],
        ]
        result = blesta_request.extract(
            [
                ("clients", "getList"),
                ("invoices", "getList"),
            ]
        )

    assert list(result.keys()) == ["clients.getList", "invoices.getList"]
    assert len(result["clients.getList"]) == 2
    assert len(result["invoices.getList"]) == 1


def test_extract_with_args(blesta_request):
    with patch.object(blesta_request, "get_all") as mock_get_all:
        mock_get_all.return_value = [{"id": 1}]
        result = blesta_request.extract(
            [
                ("clients", "getList", {"status": "active"}),
            ]
        )

    mock_get_all.assert_called_once_with("clients", "getList", {"status": "active"})
    assert "clients.getList" in result


def test_extract_empty_targets(blesta_request):
    result = blesta_request.extract([])
    assert result == {}


def test_extract_mixed_results(blesta_request):
    with patch.object(blesta_request, "get_all") as mock_get_all:
        mock_get_all.side_effect = [
            [{"id": 1}],
            [],
        ]
        result = blesta_request.extract(
            [
                ("clients", "getList"),
                ("packages", "getAll"),
            ]
        )

    assert len(result["clients.getList"]) == 1
    assert len(result["packages.getAll"]) == 0


# --- count() tests ---


def test_count_returns_int(blesta_request):
    """count() extracts integer from getListCount response."""
    response = BlestaResponse(json.dumps({"response": 22376}), 200)
    with patch.object(blesta_request, "get", return_value=response) as mock_get:
        result = blesta_request.count("transactions")
    assert result == 22376
    assert isinstance(result, int)
    mock_get.assert_called_once_with("transactions", "getListCount", None)


def test_count_custom_method(blesta_request):
    """count() respects custom method name."""
    response = BlestaResponse(json.dumps({"response": 5}), 200)
    with patch.object(blesta_request, "get", return_value=response) as mock_get:
        result = blesta_request.count("clients", "getStatusCount", {"status": "active"})
    mock_get.assert_called_once_with("clients", "getStatusCount", {"status": "active"})
    assert result == 5


def test_count_returns_zero_on_http_error(blesta_request):
    """count() returns 0 on non-200 status."""
    response = BlestaResponse('{"errors": {"message": "fail"}}', 500)
    with patch.object(blesta_request, "get", return_value=response):
        assert blesta_request.count("transactions") == 0


def test_count_returns_zero_on_none_data(blesta_request):
    """count() returns 0 when response has no 'response' key."""
    response = BlestaResponse('{"other": "data"}', 200)
    with patch.object(blesta_request, "get", return_value=response):
        assert blesta_request.count("transactions") == 0


def test_count_handles_string_number(blesta_request):
    """count() converts string '100' to int 100."""
    response = BlestaResponse(json.dumps({"response": "100"}), 200)
    with patch.object(blesta_request, "get", return_value=response):
        assert blesta_request.count("transactions") == 100


def test_count_returns_zero_for_non_numeric(blesta_request):
    """count() returns 0 for non-numeric response data."""
    response = BlestaResponse(json.dumps({"response": {"unexpected": "dict"}}), 200)
    with patch.object(blesta_request, "get", return_value=response):
        assert blesta_request.count("transactions") == 0


def test_count_returns_zero_for_zero(blesta_request):
    """count() returns 0 when API returns 0."""
    response = BlestaResponse(json.dumps({"response": 0}), 200)
    with patch.object(blesta_request, "get", return_value=response):
        assert blesta_request.count("transactions") == 0


# --- Integration test (requires valid .env credentials) ---


# --- call() helpers ---


def test_call_infers_get(blesta_request):
    """call() with no action infers from discovery schema."""
    with (
        patch.object(blesta_request.session, "get") as mock_get,
        patch(
            "blesta_sdk._discovery.BlestaDiscovery.resolve_http_method",
            return_value="GET",
        ),
    ):
        mock_get.return_value = Mock(text='{"response": []}', status_code=200)
        response = blesta_request.call("clients", "getList")
    assert response.status_code == 200
    mock_get.assert_called_once()


def test_call_explicit_action(blesta_request):
    """call() with explicit action skips discovery."""
    with patch.object(blesta_request.session, "post") as mock_post:
        mock_post.return_value = Mock(text='{"response": 1}', status_code=200)
        response = blesta_request.call(
            "clients", "create", {"name": "X"}, action="POST"
        )
    assert response.status_code == 200
    mock_post.assert_called_once()


def test_call_all_delegates_to_get_all(blesta_request):
    """call_all() delegates to get_all()."""
    with patch.object(blesta_request, "get_all", return_value=[{"id": 1}]) as mock:
        result = blesta_request.call_all("clients", "getList")
    assert result == [{"id": 1}]
    mock.assert_called_once_with("clients", "getList", None, 1)


def test_count_for_uses_discovery(blesta_request):
    """count_for() resolves the count method via discovery."""
    with (
        patch(
            "blesta_sdk._discovery.BlestaDiscovery.suggest_pagination_pair",
            return_value="getListCount",
        ),
        patch.object(blesta_request, "count", return_value=42) as mock_count,
    ):
        result = blesta_request.count_for("clients")
    assert result == 42
    mock_count.assert_called_once_with("clients", "getListCount", None)


def test_count_for_fallback(blesta_request):
    """count_for() falls back to method + 'Count' if discovery returns None."""
    with (
        patch(
            "blesta_sdk._discovery.BlestaDiscovery.suggest_pagination_pair",
            return_value=None,
        ),
        patch.object(blesta_request, "count", return_value=10) as mock_count,
    ):
        result = blesta_request.count_for("clients", "getAll")
    assert result == 10
    mock_count.assert_called_once_with("clients", "getAllCount", None)


def test_call_heuristic_fallback(blesta_request):
    """call() uses prefix heuristic when schema cannot resolve the method."""
    with (
        patch.object(blesta_request.session, "delete") as mock_delete,
        patch(
            "blesta_sdk._discovery.BlestaDiscovery.resolve_http_method",
            return_value="_UNRESOLVED_",
        ),
    ):
        mock_delete.return_value = Mock(text='{"response": null}', status_code=200)
        response = blesta_request.call("clients", "deleteService")
    assert response.status_code == 200
    mock_delete.assert_called_once()


def test_call_ambiguous_method_raises_value_error(blesta_request):
    """call() raises ValueError when method prefix is ambiguous (#20)."""
    with (
        patch(
            "blesta_sdk._discovery.BlestaDiscovery.resolve_http_method",
            return_value="_UNRESOLVED_",
        ),
        pytest.raises(ValueError, match="could not be determined"),
    ):
        blesta_request.call("clients", "doSomething")


@pytest.mark.integration
def test_credentials(blesta_request):
    response = blesta_request.get("clients", "getList", {"status": "active"})
    assert isinstance(response, BlestaResponse)
    assert response.status_code == 200
    assert response.data is not None

    print(json.dumps(response.data, indent=4))


# --- PaginationError ---


def test_pagination_error_attributes():
    """PaginationError stores page, status_code, and partial_items."""
    from blesta_sdk import PaginationError

    err = PaginationError(
        "HTTP 500 on page 3",
        page=3,
        status_code=500,
        partial_items=[{"id": 1}, {"id": 2}],
    )
    assert err.page == 3
    assert err.status_code == 500
    assert err.partial_items == [{"id": 1}, {"id": 2}]
    assert str(err) == "HTTP 500 on page 3"


def test_pagination_error_default_partial_items():
    """PaginationError defaults partial_items to empty list."""
    from blesta_sdk import PaginationError

    err = PaginationError("fail", page=1, status_code=500)
    assert err.partial_items == []


def test_iter_all_on_error_raise(blesta_request):
    """iter_all with on_error='raise' raises PaginationError with partial items."""
    from blesta_sdk import PaginationError

    responses = [
        Mock(text=json.dumps({"response": [{"id": 1}, {"id": 2}]}), status_code=200),
        Mock(text="error", status_code=500),
    ]
    with (
        patch.object(blesta_request.session, "get", side_effect=responses),
        pytest.raises(PaginationError) as exc_info,
    ):
        list(blesta_request.iter_all("clients", "getList", on_error="raise"))
    assert exc_info.value.page == 2
    assert exc_info.value.status_code == 500
    assert exc_info.value.partial_items == [{"id": 1}, {"id": 2}]


def test_iter_all_on_error_warn_is_default(blesta_request):
    """iter_all with default on_error='warn' stops without raising."""
    responses = [
        Mock(text=json.dumps({"response": [{"id": 1}]}), status_code=200),
        Mock(text="error", status_code=500),
    ]
    with patch.object(blesta_request.session, "get", side_effect=responses):
        result = list(blesta_request.iter_all("clients", "getList"))
    assert result == [{"id": 1}]


# --- max_pages ---


def test_iter_all_max_pages(blesta_request):
    """iter_all stops after max_pages."""
    responses = [
        Mock(text=json.dumps({"response": [{"id": 1}]}), status_code=200),
        Mock(text=json.dumps({"response": [{"id": 2}]}), status_code=200),
        Mock(text=json.dumps({"response": [{"id": 3}]}), status_code=200),
    ]
    with patch.object(blesta_request.session, "get", side_effect=responses):
        result = list(blesta_request.iter_all("clients", "getList", max_pages=2))
    assert result == [{"id": 1}, {"id": 2}]


def test_get_all_max_pages(blesta_request):
    """get_all passes max_pages through."""
    responses = [
        Mock(text=json.dumps({"response": [{"id": 1}]}), status_code=200),
        Mock(text=json.dumps({"response": [{"id": 2}]}), status_code=200),
    ]
    with patch.object(blesta_request.session, "get", side_effect=responses):
        result = blesta_request.get_all("clients", "getList", max_pages=1)
    assert result == [{"id": 1}]


def test_get_all_on_error_raise(blesta_request):
    """get_all passes on_error='raise' through to iter_all."""
    from blesta_sdk import PaginationError

    responses = [
        Mock(text=json.dumps({"response": [{"id": 1}]}), status_code=200),
        Mock(text="error", status_code=500),
    ]
    with (
        patch.object(blesta_request.session, "get", side_effect=responses),
        pytest.raises(PaginationError) as exc_info,
    ):
        blesta_request.get_all("clients", "getList", on_error="raise")
    assert exc_info.value.page == 2
    assert exc_info.value.status_code == 500
    assert exc_info.value.partial_items == [{"id": 1}]


def test_get_all_on_error_warn_default(blesta_request):
    """get_all default on_error='warn' stops silently on non-200."""
    responses = [
        Mock(text=json.dumps({"response": [{"id": 1}]}), status_code=200),
        Mock(text="error", status_code=500),
    ]
    with patch.object(blesta_request.session, "get", side_effect=responses):
        result = blesta_request.get_all("clients", "getList")
    assert result == [{"id": 1}]


# --- Repeat page detection ---


def test_iter_all_repeat_detection(blesta_request):
    """iter_all stops after 3 identical consecutive pages."""
    same_data = [{"id": 1}]
    responses = [
        Mock(text=json.dumps({"response": same_data}), status_code=200)
        for _ in range(5)
    ]
    with patch.object(blesta_request.session, "get", side_effect=responses):
        result = list(blesta_request.iter_all("clients", "getList"))
    # Page 1: yield, repeat_count=0
    # Page 2: match, repeat_count=1, yield
    # Page 3: match, repeat_count=2, yield
    # Page 4: match, repeat_count=3 >= 3, abort before yield
    assert result == [{"id": 1}, {"id": 1}, {"id": 1}]


def test_iter_all_repeat_resets_on_different_data(blesta_request):
    """Repeat counter resets when a different page appears."""
    responses = [
        Mock(text=json.dumps({"response": [{"id": 1}]}), status_code=200),
        Mock(text=json.dumps({"response": [{"id": 1}]}), status_code=200),
        Mock(text=json.dumps({"response": [{"id": 2}]}), status_code=200),
        Mock(text=json.dumps({"response": []}), status_code=200),
    ]
    with patch.object(blesta_request.session, "get", side_effect=responses):
        result = list(blesta_request.iter_all("clients", "getList"))
    assert result == [{"id": 1}, {"id": 1}, {"id": 2}]


def test_pagination_stuck_list_raises_on_error_raise(blesta_request):
    """Repeated list pages trigger stuck detection and raise with on_error='raise'."""
    from blesta_sdk import PaginationError

    same_data = [{"id": 1}]
    responses = [
        Mock(text=json.dumps({"response": same_data}), status_code=200)
        for _ in range(5)
    ]
    with (
        patch.object(blesta_request.session, "get", side_effect=responses),
        pytest.raises(PaginationError) as exc_info,
    ):
        list(blesta_request.iter_all("clients", "getList", on_error="raise"))
    err = exc_info.value
    assert err.status_code == 0
    # partial_items contains the 3 items yielded before detection fires
    assert err.partial_items == [{"id": 1}, {"id": 1}, {"id": 1}]


def test_pagination_stuck_dict_detected(blesta_request):
    """Repeated dict response triggers stuck-page detection and stops iteration."""
    same_dict = {"id": 42, "name": "test"}
    responses = [
        Mock(text=json.dumps({"response": same_dict}), status_code=200)
        for _ in range(5)
    ]
    with patch.object(blesta_request.session, "get", side_effect=responses):
        # on_error='warn' (default): silently stops
        result = list(blesta_request.iter_all("clients", "get"))
    # Non-list response: caller yields once and returns — no repeat detection
    # fires because the caller never comes back for a second page.
    assert result == [same_dict]


def test_pagination_stuck_dict_raises_on_error_raise(blesta_request):
    """Repeated dict pages raise PaginationError when on_error='raise'."""
    from blesta_sdk import PaginationError

    # To trigger dict repeat detection we need the pagination loop to keep
    # calling get().  iter_all() yields a non-list and returns immediately, so
    # we use PaginationState directly to verify the detection logic.
    from blesta_sdk._pagination import PaginationState

    state = PaginationState(start_page=1, max_pages=None, on_error="raise")
    same_dict = {"id": 1}
    # First call: sets _prev_data, no repeat
    assert state.check_data(same_dict) is False
    # Second through third call: repeat_count 1, 2 — below threshold
    assert state.check_data(same_dict) is False
    assert state.check_data(same_dict) is False
    # Fourth call: repeat_count 3 >= _REPEAT_THRESHOLD → should raise
    with pytest.raises(PaginationError) as exc_info:
        state.check_data(same_dict)
    assert exc_info.value.status_code == 0


def test_pagination_falsy_scalar_yields_once(blesta_request):
    """A falsy scalar (0, False) yields once and stops without stuck detection."""
    for falsy_value in (0, False):
        mock_resp = Mock(text=json.dumps({"response": falsy_value}), status_code=200)
        with patch.object(blesta_request.session, "get", return_value=mock_resp):
            result = list(blesta_request.iter_all("clients", "getCount"))
        assert result == [falsy_value], f"Expected [{falsy_value!r}], got {result}"


# --- iter_pages ---


def test_iter_pages(blesta_request):
    """iter_pages yields each page as a list."""
    responses = [
        Mock(text=json.dumps({"response": [{"id": 1}, {"id": 2}]}), status_code=200),
        Mock(text=json.dumps({"response": [{"id": 3}]}), status_code=200),
        Mock(text=json.dumps({"response": []}), status_code=200),
    ]
    with patch.object(blesta_request.session, "get", side_effect=responses):
        pages = list(blesta_request.iter_pages("clients", "getList"))
    assert pages == [[{"id": 1}, {"id": 2}], [{"id": 3}]]


def test_iter_pages_max_pages(blesta_request):
    """iter_pages stops after max_pages."""
    responses = [
        Mock(text=json.dumps({"response": [{"id": 1}]}), status_code=200),
        Mock(text=json.dumps({"response": [{"id": 2}]}), status_code=200),
    ]
    with patch.object(blesta_request.session, "get", side_effect=responses):
        pages = list(blesta_request.iter_pages("clients", "getList", max_pages=1))
    assert pages == [[{"id": 1}]]


def test_iter_pages_stops_on_error(blesta_request):
    """iter_pages stops on non-200 status."""
    responses = [
        Mock(text=json.dumps({"response": [{"id": 1}]}), status_code=200),
        Mock(text="error", status_code=500),
    ]
    with patch.object(blesta_request.session, "get", side_effect=responses):
        pages = list(blesta_request.iter_pages("clients", "getList"))
    assert pages == [[{"id": 1}]]


def test_iter_pages_single_object(blesta_request):
    """iter_pages wraps single object in a list and stops."""
    mock_resp = Mock(
        text=json.dumps({"response": {"id": 1, "name": "test"}}), status_code=200
    )
    with patch.object(blesta_request.session, "get", return_value=mock_resp):
        pages = list(blesta_request.iter_pages("clients", "get"))
    assert pages == [[{"id": 1, "name": "test"}]]


def test_iter_pages_on_error_raise(blesta_request):
    """iter_pages with on_error='raise' raises PaginationError with partial_items."""
    from blesta_sdk import PaginationError

    responses = [
        Mock(text=json.dumps({"response": [{"id": 1}]}), status_code=200),
        Mock(text="error", status_code=500),
    ]
    with (
        patch.object(blesta_request.session, "get", side_effect=responses),
        pytest.raises(PaginationError) as exc_info,
    ):
        list(blesta_request.iter_pages("clients", "getList", on_error="raise"))
    assert exc_info.value.page == 2
    assert exc_info.value.status_code == 500
    assert exc_info.value.partial_items == [{"id": 1}]


def test_iter_pages_repeat_detection(blesta_request):
    """iter_pages stops after 3 identical consecutive pages."""
    same_data = [{"id": 1}]
    responses = [
        Mock(text=json.dumps({"response": same_data}), status_code=200)
        for _ in range(5)
    ]
    with patch.object(blesta_request.session, "get", side_effect=responses):
        pages = list(blesta_request.iter_pages("clients", "getList"))
    assert pages == [[{"id": 1}], [{"id": 1}], [{"id": 1}]]


def test_iter_pages_on_error_raise_page1(blesta_request):
    """iter_pages on_error='raise' on page 1 returns empty partial_items."""
    from blesta_sdk import PaginationError

    responses = [Mock(text="error", status_code=500)]
    with (
        patch.object(blesta_request.session, "get", side_effect=responses),
        pytest.raises(PaginationError) as exc_info,
    ):
        list(blesta_request.iter_pages("clients", "getList", on_error="raise"))
    assert exc_info.value.page == 1
    assert exc_info.value.partial_items == []


def test_iter_all_warn_does_not_accumulate(blesta_request):
    """iter_all with on_error='warn' does not accumulate a collected list."""
    responses = [
        Mock(text=json.dumps({"response": [{"id": i}]}), status_code=200)
        for i in range(1, 4)
    ] + [Mock(text=json.dumps({"response": []}), status_code=200)]
    with patch.object(blesta_request.session, "get", side_effect=responses):
        items = list(blesta_request.iter_all("clients", "getList"))
    assert items == [{"id": 1}, {"id": 2}, {"id": 3}]


def test_iter_all_raise_accumulates_partial_items(blesta_request):
    """iter_all with on_error='raise' accumulates items for PaginationError."""
    from blesta_sdk import PaginationError

    responses = [
        Mock(text=json.dumps({"response": [{"id": 1}, {"id": 2}]}), status_code=200),
        Mock(text=json.dumps({"response": [{"id": 3}]}), status_code=200),
        Mock(text="error", status_code=500),
    ]
    with (
        patch.object(blesta_request.session, "get", side_effect=responses),
        pytest.raises(PaginationError) as exc_info,
    ):
        list(blesta_request.iter_all("clients", "getList", on_error="raise"))
    assert exc_info.value.partial_items == [{"id": 1}, {"id": 2}, {"id": 3}]


# --- Retry safety (idempotent-only) ---


@patch("blesta_sdk._retry.random.random", return_value=1.0)
@patch("blesta_sdk._client.time.sleep")
def test_post_not_retried_by_default(mock_sleep, _mock_random):
    """POST is not retried when retry_mutations=False (default)."""
    api = BlestaRequest("https://test.example.com/api", "u", "k", max_retries=3)
    with patch.object(api.session, "post") as mock_post:
        mock_post.return_value = Mock(text="error", status_code=500)
        response = api.post("clients", "create")
    assert response.status_code == 500
    assert mock_post.call_count == 1
    mock_sleep.assert_not_called()


@patch("blesta_sdk._retry.random.random", return_value=1.0)
@patch("blesta_sdk._client.time.sleep")
def test_put_not_retried_by_default(mock_sleep, _mock_random):
    """PUT is not retried when retry_mutations=False (default)."""
    api = BlestaRequest("https://test.example.com/api", "u", "k", max_retries=3)
    with patch.object(api.session, "put") as mock_put:
        mock_put.return_value = Mock(text="error", status_code=500)
        response = api.put("clients", "edit")
    assert response.status_code == 500
    assert mock_put.call_count == 1
    mock_sleep.assert_not_called()


@patch("blesta_sdk._retry.random.random", return_value=1.0)
@patch("blesta_sdk._client.time.sleep")
def test_retry_mutations_does_not_retry_post_on_5xx(mock_sleep, _mock_random):
    """POST with retry_mutations=True must NOT retry on 5xx (#12).

    A 5xx does not guarantee the write never reached Blesta; retrying
    can duplicate billing records. 5xx mutations return immediately.
    """
    api = BlestaRequest(
        "https://test.example.com/api",
        "u",
        "k",
        max_retries=3,
        retry_mutations=True,
    )
    with patch.object(api.session, "post") as mock_post:
        mock_post.return_value = Mock(text="error", status_code=500)
        response = api.post("clients", "create")
    assert response.status_code == 500
    assert mock_post.call_count == 1, "POST must not be retried on 5xx"
    mock_sleep.assert_not_called()


@patch("blesta_sdk._retry.random.random", return_value=1.0)
@patch("blesta_sdk._client.time.sleep")
def test_retry_mutations_does_not_retry_put_on_5xx(mock_sleep, _mock_random):
    """PUT with retry_mutations=True must NOT retry on 5xx (#12)."""
    api = BlestaRequest(
        "https://test.example.com/api",
        "u",
        "k",
        max_retries=3,
        retry_mutations=True,
    )
    with patch.object(api.session, "put") as mock_put:
        mock_put.return_value = Mock(text="error", status_code=503)
        response = api.put("clients", "edit")
    assert response.status_code == 503
    assert mock_put.call_count == 1, "PUT must not be retried on 5xx"
    mock_sleep.assert_not_called()


@patch("blesta_sdk._retry.random.random", return_value=1.0)
@patch("blesta_sdk._client.time.sleep")
def test_retry_mutations_retries_post_on_429(mock_sleep, _mock_random):
    """POST with retry_mutations=True DOES retry on 429 (rate-limit)."""
    api = BlestaRequest(
        "https://test.example.com/api",
        "u",
        "k",
        max_retries=1,
        retry_mutations=True,
    )
    with patch.object(api.session, "post") as mock_post:
        mock_post.side_effect = [
            Mock(text='{"error": "rate limited"}', status_code=429, headers={}),
            Mock(text='{"response": "ok"}', status_code=200, headers={}),
        ]
        response = api.post("clients", "create")
    assert response.status_code == 200
    assert mock_post.call_count == 2


@patch("blesta_sdk._retry.random.random", return_value=1.0)
@patch("blesta_sdk._client.time.sleep")
def test_get_retry_on_5xx_unchanged(mock_sleep, _mock_random):
    """GET retry on 5xx behavior is unchanged (#12)."""
    api = BlestaRequest(
        "https://test.example.com/api",
        "u",
        "k",
        max_retries=1,
    )
    with patch.object(api.session, "get") as mock_get:
        mock_get.side_effect = [
            Mock(text="error", status_code=500, headers={}),
            Mock(text='{"response": []}', status_code=200, headers={}),
        ]
        response = api.get("clients", "getList")
    assert response.status_code == 200
    assert mock_get.call_count == 2


@patch("blesta_sdk._retry.random.random", return_value=0.0)
@patch("blesta_sdk._client.time.sleep")
def test_jitter_applies_half_minimum(mock_sleep, _mock_random):
    """With random()=0, sleep is base_delay * 0.5 (minimum jitter)."""
    api = BlestaRequest("https://test.example.com/api", "u", "k", max_retries=1)
    with patch.object(api.session, "get") as mock_get:
        mock_get.side_effect = [
            Mock(text="error", status_code=500),
            Mock(text='{"response": []}', status_code=200),
        ]
        api.get("clients", "getList")
    # base_delay=1, jitter: 1 * (0.5 + 0.0 * 0.5) = 0.5
    mock_sleep.assert_called_once_with(0.5)


# --- free_raw ---


def test_free_raw_releases_text():
    """free_raw() sets raw to empty string."""
    resp = BlestaResponse('{"response": [1, 2, 3]}', 200)
    assert resp.raw == '{"response": [1, 2, 3]}'
    resp.free_raw()
    assert resp.raw == ""


def test_free_raw_preserves_parsed_data():
    """Parsed data still accessible after free_raw()."""
    resp = BlestaResponse('{"response": [1, 2, 3]}', 200)
    resp.free_raw()
    assert resp.data == [1, 2, 3]
    assert resp.is_json is True
    assert resp.status_code == 200


def test_free_raw_preserves_csv_data():
    """CSV data still accessible after free_raw()."""
    resp = BlestaResponse("Name,Age\nAlice,30\nBob,25", 200)
    resp.free_raw()
    assert resp.csv_data == [
        {"Name": "Alice", "Age": "30"},
        {"Name": "Bob", "Age": "25"},
    ]


# --- CSV mutation fix ---


def test_report_series_no_csv_mutation():
    """get_report_series does not mutate cached CSV row dicts."""
    csv_text = "Package,Revenue\nPkg1,100"
    api = BlestaRequest("https://test.example.com/api", "u", "k")
    mock_resp = Mock(text=csv_text, status_code=200)
    with patch.object(api.session, "get", return_value=mock_resp):
        rows = api.get_report_series("pkg_rev", "2025-01", "2025-02")

    # Verify _period was added to returned rows
    assert rows[0]["_period"] == "2025-01"
    assert rows[1]["_period"] == "2025-02"

    # Verify original BlestaResponse csv_data is not mutated
    original = BlestaResponse(csv_text, 200)
    assert original.csv_data is not None
    assert "_period" not in original.csv_data[0]


# --- Discovery caching ---


def test_discovery_cached():
    """_get_discovery() returns the same instance across client instances."""
    from blesta_sdk._discovery import _get_discovery

    _get_discovery.cache_clear()
    api1 = BlestaRequest("https://test.example.com/api", "u", "k")
    api2 = BlestaRequest("https://other.example.com/api", "u", "k")
    d1 = api1._get_discovery()
    d2 = api2._get_discovery()
    assert d1 is d2
    _get_discovery.cache_clear()


def test_discovery_init_called_once():
    """BlestaDiscovery __init__ called once across multiple call()s."""
    from blesta_sdk._discovery import _get_discovery

    _get_discovery.cache_clear()
    init_count = 0
    original_init = BlestaDiscovery.__init__

    def counting_init(self, *args, **kwargs):
        nonlocal init_count
        init_count += 1
        original_init(self, *args, **kwargs)

    with patch.object(BlestaDiscovery, "__init__", counting_init):
        api = BlestaRequest("https://test.example.com/api", "u", "k")
        with patch.object(api, "submit", return_value=Mock()):
            api.call("clients", "getList")
            api.call("invoices", "getList")
            api.call("services", "create")
    assert init_count == 1
    _get_discovery.cache_clear()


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
def test_url_validation_rejects_unsafe_segments(blesta_request, model, method):
    with pytest.raises(ValueError):
        blesta_request.submit(model, method)


def test_url_validation_allows_valid_segments():
    api = BlestaRequest("https://example.com/api", "u", "k")
    api._validate_segment("clients", "model")
    api._validate_segment("plugin.model", "model")
    api._validate_segment("getList", "method")
    api._validate_segment("getListCount", "method")
    api._validate_segment("report_manager", "model")


def test_url_construction_uses_concatenation():
    """Constructed URL uses string concat, not urljoin."""
    api = BlestaRequest("https://example.com/api", "u", "k")
    with patch.object(api.session, "get") as mock:
        mock.return_value = Mock(text='{"response": {}}', status_code=200)
        api.get("clients", "getList")
    called_url = mock.call_args[0][0]
    assert called_url == "https://example.com/api/clients/getList.json"


def test_url_construction_plugin_model():
    """Plugin dot notation produces correct URL."""
    api = BlestaRequest("https://example.com/api", "u", "k")
    with patch.object(api.session, "get") as mock:
        mock.return_value = Mock(text='{"response": {}}', status_code=200)
        api.get("support_manager.tickets", "getList")
    called_url = mock.call_args[0][0]
    assert called_url == (
        "https://example.com/api/support_manager.tickets/getList.json"
    )


# --- Response headers plumbing ---


def test_response_headers_accessible(blesta_request):
    """Headers from the HTTP response are stored on BlestaResponse."""
    with patch.object(blesta_request.session, "get") as mock:
        mock.return_value = Mock(
            text='{"response": {}}',
            status_code=200,
            headers={"Content-Type": "application/json", "X-Custom": "value"},
        )
        response = blesta_request.get("clients", "getList")
    assert response.headers["Content-Type"] == "application/json"
    assert response.headers["X-Custom"] == "value"


def test_response_retry_after_header_readable(blesta_request):
    """Retry-After header is accessible as a string for downstream use."""
    with patch.object(blesta_request.session, "get") as mock:
        mock.return_value = Mock(
            text='{"error": "rate limited"}',
            status_code=429,
            headers={"Retry-After": "120"},
        )
        response = blesta_request.get("clients", "getList")
    assert response.headers["Retry-After"] == "120"
    assert response.status_code == 429


def test_response_network_error_has_empty_headers(blesta_request):
    """Network errors produce a response with empty headers."""
    with patch.object(blesta_request.session, "get") as mock:
        mock.side_effect = requests.ConnectionError("connection refused")
        response = blesta_request.get("clients", "getList")
    assert response.status_code == 0
    assert response.headers == {}


def test_response_headers_default_empty():
    """BlestaResponse without headers arg defaults to empty mapping."""
    response = BlestaResponse('{"response": {}}', 200)
    assert response.headers == {}


# --- 429 rate-limit retry ---


@patch("blesta_sdk._retry.random.random", return_value=1.0)
@patch("blesta_sdk._client.time.sleep")
def test_submit_retry_on_429_with_retry_after(mock_sleep, _mock_random):
    """429 with Retry-After header sleeps for the specified duration."""
    api = BlestaRequest("https://test.example.com/api", "u", "k", max_retries=2)
    with patch.object(api.session, "get") as mock_get:
        mock_get.side_effect = [
            Mock(
                text='{"error": "rate limited"}',
                status_code=429,
                headers={"Retry-After": "5"},
            ),
            Mock(text='{"response": []}', status_code=200, headers={}),
        ]
        response = api.get("clients", "getList")

    assert response.status_code == 200
    assert mock_get.call_count == 2
    mock_sleep.assert_called_once_with(5)


@patch("blesta_sdk._retry.random.random", return_value=1.0)
@patch("blesta_sdk._client.time.sleep")
def test_submit_retry_on_429_without_retry_after(mock_sleep, _mock_random):
    """429 without Retry-After falls back to exponential backoff."""
    api = BlestaRequest("https://test.example.com/api", "u", "k", max_retries=2)
    with patch.object(api.session, "get") as mock_get:
        mock_get.side_effect = [
            Mock(text='{"error": "rate limited"}', status_code=429, headers={}),
            Mock(text='{"response": []}', status_code=200, headers={}),
        ]
        response = api.get("clients", "getList")

    assert response.status_code == 200
    assert mock_get.call_count == 2
    mock_sleep.assert_called_once_with(1)  # 2^0 * (0.5 + 1.0*0.5) = 1


def test_submit_no_retry_on_429_when_max_retries_zero(blesta_request):
    """429 is not retried when max_retries is 0 (default)."""
    with patch.object(blesta_request.session, "get") as mock_get:
        mock_get.return_value = Mock(
            text='{"error": "rate limited"}',
            status_code=429,
            headers={"Retry-After": "5"},
        )
        response = blesta_request.get("clients", "getList")

    assert response.status_code == 429
    assert mock_get.call_count == 1


@patch("blesta_sdk._retry.random.random", return_value=1.0)
@patch("blesta_sdk._client.time.sleep")
def test_submit_429_retry_after_headers_plumbed(mock_sleep, _mock_random):
    """Retry-After header is accessible on the final 429 response."""
    api = BlestaRequest("https://test.example.com/api", "u", "k", max_retries=1)
    with patch.object(api.session, "get") as mock_get:
        mock_get.return_value = Mock(
            text='{"error": "rate limited"}',
            status_code=429,
            headers={"Retry-After": "60"},
        )
        response = api.get("clients", "getList")

    assert response.status_code == 429
    assert response.headers["Retry-After"] == "60"
    assert mock_get.call_count == 2


# --- raise_for_status ---


def test_raise_for_status_connection_error():
    """status_code 0 raises BlestaConnectionError."""
    response = BlestaResponse("connection refused", 0)
    with pytest.raises(blesta_sdk.BlestaConnectionError) as exc_info:
        response.raise_for_status()
    assert exc_info.value.status_code == 0
    assert exc_info.value.headers == {}


def test_raise_for_status_auth_401():
    """status_code 401 raises BlestaAuthError."""
    response = BlestaResponse('{"message": "unauthorized"}', 401, {"X-Req": "1"})
    with pytest.raises(blesta_sdk.BlestaAuthError) as exc_info:
        response.raise_for_status()
    assert exc_info.value.status_code == 401
    assert exc_info.value.headers["X-Req"] == "1"
    assert isinstance(exc_info.value, blesta_sdk.BlestaAPIError)


def test_raise_for_status_auth_403():
    """status_code 403 raises BlestaAuthError."""
    response = BlestaResponse('{"message": "forbidden"}', 403)
    with pytest.raises(blesta_sdk.BlestaAuthError) as exc_info:
        response.raise_for_status()
    assert exc_info.value.status_code == 403


def test_raise_for_status_429_with_retry_after():
    """status_code 429 raises BlestaRateLimitError with retry_after parsed."""
    response = BlestaResponse('{"error": "rate limited"}', 429, {"Retry-After": "120"})
    with pytest.raises(blesta_sdk.BlestaRateLimitError) as exc_info:
        response.raise_for_status()
    assert exc_info.value.status_code == 429
    assert exc_info.value.retry_after == 120
    assert exc_info.value.headers["Retry-After"] == "120"
    assert isinstance(exc_info.value, blesta_sdk.BlestaAPIError)


def test_raise_for_status_429_without_retry_after():
    """status_code 429 without header sets retry_after to None."""
    response = BlestaResponse('{"error": "rate limited"}', 429)
    with pytest.raises(blesta_sdk.BlestaRateLimitError) as exc_info:
        response.raise_for_status()
    assert exc_info.value.retry_after is None


def test_raise_for_status_500():
    """status_code 500 raises BlestaServerError."""
    response = BlestaResponse("Internal Server Error", 500)
    with pytest.raises(blesta_sdk.BlestaServerError) as exc_info:
        response.raise_for_status()
    assert exc_info.value.status_code == 500
    assert isinstance(exc_info.value, blesta_sdk.BlestaError)


def test_raise_for_status_generic_400():
    """Generic 4xx raises BlestaAPIError."""
    response = BlestaResponse('{"errors": {"field": "invalid"}}', 400)
    with pytest.raises(blesta_sdk.BlestaAPIError) as exc_info:
        response.raise_for_status()
    assert exc_info.value.status_code == 400
    assert exc_info.value.errors is not None


def test_raise_for_status_success_noop():
    """Successful responses (< 400) are a no-op."""
    response = BlestaResponse('{"response": {}}', 200)
    response.raise_for_status()  # Should not raise


# --- raise_on_error flag (sync) ---


def test_raise_on_error_raises_on_4xx():
    """raise_on_error=True causes submit() to raise on 4xx."""
    api = BlestaRequest("https://test.example.com/api", "u", "k", raise_on_error=True)
    with patch.object(api.session, "get") as mock_get:
        mock_get.return_value = Mock(
            text='{"errors": {"field": "bad"}}', status_code=400, headers={}
        )
        with pytest.raises(blesta_sdk.BlestaAPIError) as exc_info:
            api.get("clients", "getList")
    assert exc_info.value.status_code == 400


def test_raise_on_error_raises_on_connection_error():
    """raise_on_error=True causes submit() to raise on network errors."""
    api = BlestaRequest("https://test.example.com/api", "u", "k", raise_on_error=True)
    with patch.object(api.session, "get") as mock_get:
        mock_get.side_effect = requests.ConnectionError("refused")
        with pytest.raises(blesta_sdk.BlestaConnectionError):
            api.get("clients", "getList")


def test_raise_on_error_false_returns_response():
    """raise_on_error=False (default) returns BlestaResponse on error."""
    api = BlestaRequest("https://test.example.com/api", "u", "k")
    with patch.object(api.session, "get") as mock_get:
        mock_get.return_value = Mock(
            text='{"errors": {"field": "bad"}}', status_code=400, headers={}
        )
        response = api.get("clients", "getList")
    assert isinstance(response, BlestaResponse)
    assert response.status_code == 400


# --- Pagination integrity: falsy scalar payloads (#10) ---


@pytest.mark.parametrize(
    "scalar",
    [
        0,
        False,
        "",
    ],
)
def test_iter_all_falsy_scalar_not_dropped(blesta_request, scalar):
    """Falsy scalars (0, False, '') must be yielded, not silently dropped.

    Previously `if not data` returned True and the scalar was discarded
    without being yielded.  Non-list responses are yielded and then stop
    pagination (by design); the regression was the silent drop.
    """
    import json

    responses = [
        Mock(text=json.dumps({"response": scalar}), status_code=200),
    ]
    with patch.object(blesta_request.session, "get", side_effect=responses):
        result = list(blesta_request.iter_all("clients", "getList"))
    # The scalar must appear in the result — it was real data, not an empty page.
    assert (
        scalar in result
    ), f"Falsy scalar {scalar!r} was silently dropped instead of being yielded"


def test_iter_all_none_terminates(blesta_request):
    """None data must terminate pagination (real empty signal)."""
    responses = [
        Mock(text=json.dumps({"response": None}), status_code=200),
    ]
    with patch.object(blesta_request.session, "get", side_effect=responses):
        result = list(blesta_request.iter_all("clients", "getList"))
    assert result == []


def test_iter_all_empty_list_terminates(blesta_request):
    """Empty list must terminate pagination."""
    responses = [
        Mock(text=json.dumps({"response": [{"id": 1}]}), status_code=200),
        Mock(text=json.dumps({"response": []}), status_code=200),
    ]
    with patch.object(blesta_request.session, "get", side_effect=responses):
        result = list(blesta_request.iter_all("clients", "getList"))
    assert result == [{"id": 1}]


def test_iter_all_empty_dict_terminates(blesta_request):
    """Empty dict must terminate pagination."""
    responses = [
        Mock(text=json.dumps({"response": {}}), status_code=200),
    ]
    with patch.object(blesta_request.session, "get", side_effect=responses):
        result = list(blesta_request.iter_all("clients", "getList"))
    assert result == []


# --- Pagination integrity: alternating stuck-page detection (#17) ---


def test_iter_all_alternating_page_loop_detected(blesta_request):
    """Alternating pages A→B→A→B… must be detected and aborted.

    The rolling-window detector should catch this after _WINDOW_SIZE pages.
    """
    page_a = [{"id": 1}]
    page_b = [{"id": 2}]
    # 12 alternating responses — well past the 6-page window
    responses = []
    for i in range(12):
        data = page_a if i % 2 == 0 else page_b
        responses.append(Mock(text=json.dumps({"response": data}), status_code=200))

    with patch.object(blesta_request.session, "get", side_effect=responses) as mock_get:
        result = list(blesta_request.iter_all("clients", "getList"))
        calls_made = mock_get.call_count

    # Should abort after the window fills (6 pages) + 1 detection page = 7 at most
    assert calls_made <= 7, f"Expected abort within 7 pages, got {calls_made}"
    # Items from the aborted pages: at most 6 pages × 1 item each
    assert len(result) <= 6


# --- Lane 3: HTTP opt-in and path validation hardening (#11, #16) ---


def test_http_base_url_raises_by_default():
    """http:// base URL must raise ValueError without allow_http=True."""
    with pytest.raises(ValueError, match="plaintext"):
        BlestaRequest("http://example.com/api", "user", "key")


def test_http_base_url_allowed_with_flag():
    """http:// base URL is permitted when allow_http=True."""
    api = BlestaRequest("http://example.com/api", "user", "key", allow_http=True)
    assert api.base_url == "http://example.com/api/"


def test_https_base_url_accepted_by_default():
    """https:// base URL requires no special flag."""
    api = BlestaRequest("https://example.com/api", "user", "key")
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
def test_url_validation_rejects_percent_encoded(blesta_request, model, method):
    """Percent-encoded path traversal is rejected (#16)."""
    with pytest.raises(ValueError, match="percent"):
        blesta_request.submit(model, method)


if __name__ == "__main__":
    pytest.main(["-v"])


# --- #24: HTTP 200 with {"errors":{}} treated as success ---


def test_200_empty_errors_dict_is_success():
    """HTTP 200 with {"errors":{}} is treated as success, not an error (#24)."""
    resp = BlestaResponse('{"errors": {}}', 200)
    errs = resp.errors()
    assert not errs  # empty dict is falsy — treated as success
    # raise_for_status() must not raise for empty errors
    resp.raise_for_status()


def test_200_empty_errors_dict_data_is_none():
    """HTTP 200 with {"errors":{}} has no data (#24)."""
    resp = BlestaResponse('{"errors": {}}', 200)
    assert resp.data is None


# --- #25: Non-integer Retry-After header ---


@patch("blesta_sdk._retry.random.random", return_value=1.0)
@patch("blesta_sdk._client.time.sleep")
def test_retry_after_float_does_not_crash(mock_sleep, _mock_random):
    """Non-integer Retry-After header (e.g. float) does not crash (#25)."""
    api = BlestaRequest("https://test.example.com/api", "u", "k", max_retries=1)
    with patch.object(api.session, "get") as mock_get:
        mock_get.side_effect = [
            Mock(
                text='{"error": "rate limited"}',
                status_code=429,
                headers={"Retry-After": "1.5"},
            ),
            Mock(text='{"response": []}', status_code=200, headers={}),
        ]
        response = api.get("clients", "getList")
    assert response.status_code == 200


@patch("blesta_sdk._retry.random.random", return_value=1.0)
@patch("blesta_sdk._client.time.sleep")
def test_retry_after_http_date_does_not_crash(mock_sleep, _mock_random):
    """HTTP-date Retry-After header does not crash (#25)."""
    api = BlestaRequest("https://test.example.com/api", "u", "k", max_retries=1)
    with patch.object(api.session, "get") as mock_get:
        mock_get.side_effect = [
            Mock(
                text='{"error": "rate limited"}',
                status_code=429,
                headers={"Retry-After": "Wed, 21 Oct 2099 07:28:00 GMT"},
            ),
            Mock(text='{"response": []}', status_code=200, headers={}),
        ]
        response = api.get("clients", "getList")
    assert response.status_code == 200


# --- #26: iter_all with on_error='raise' on page-1 failure ---


def test_iter_all_on_error_raise_page1_failure(blesta_request):
    """iter_all with on_error='raise' raises PaginationError on page-1 failure (#26)."""
    from blesta_sdk import PaginationError

    with patch.object(blesta_request.session, "get") as mock_get:
        mock_get.return_value = Mock(
            text='{"error": "forbidden"}', status_code=403, headers={}
        )
        with pytest.raises(PaginationError) as exc_info:
            list(blesta_request.iter_all("clients", "getList", on_error="raise"))
    assert exc_info.value.page == 1
    assert exc_info.value.status_code == 403
    assert exc_info.value.partial_items == []


# --- #27: SSL error path ---


def test_submit_ssl_error_returns_status_0(blesta_request):
    """SSL errors are caught and returned as status_code=0 (#27)."""
    with patch.object(blesta_request.session, "get") as mock_get:
        mock_get.side_effect = requests.exceptions.SSLError("SSL handshake failed")
        response = blesta_request.get("clients", "getList")
    assert response.status_code == 0
    assert "SSL" in response.raw


# --- #29: to_dataframe() after free_raw() ---


def test_to_dataframe_after_free_raw():
    """to_dataframe() still works after free_raw() (#29)."""
    pytest.importorskip("pandas")
    resp = BlestaResponse('{"response": [{"id": 1, "name": "Alice"}]}', 200)
    resp.free_raw()
    assert resp.raw == ""
    df = resp.to_dataframe()
    assert len(df) == 1
    assert "id" in df.columns


# --- #30: retry_mutations=True with successful first POST must NOT retry ---


@patch("blesta_sdk._retry.random.random", return_value=1.0)
@patch("blesta_sdk._client.time.sleep")
def test_retry_mutations_no_retry_on_success(mock_sleep, _mock_random):
    """POST with retry_mutations=True succeeds on attempt 1, does not retry (#30)."""
    api = BlestaRequest(
        "https://test.example.com/api", "u", "k", max_retries=3, retry_mutations=True
    )
    with patch.object(api.session, "post") as mock_post:
        mock_post.return_value = Mock(
            text='{"response": {"id": 1}}', status_code=200, headers={}
        )
        response = api.post("clients", "create", {"name": "Test"})
    assert response.status_code == 200
    assert mock_post.call_count == 1, "Successful POST must not be retried"
    mock_sleep.assert_not_called()


# --- Lane 8: API semantics cleanup (#18, #20, #21) ---


def test_call_raises_for_unknown_method(blesta_request):
    """call() raises ValueError when method is unrecognized (#20)."""
    mock_disco = MagicMock()
    mock_disco.resolve_http_method.return_value = "_UNRESOLVED_"
    with (
        patch.object(blesta_request, "_get_discovery", return_value=mock_disco),
        pytest.raises(ValueError, match="could not be determined"),
    ):
        blesta_request.call("clients", "xyzUnknownOp")


def test_call_all_raises_for_non_get_method(blesta_request):
    """call_all() raises ValueError when schema says method is POST (#18)."""
    mock_disco = MagicMock()
    mock_disco.resolve_http_method.return_value = "POST"
    with (
        patch.object(blesta_request, "_get_discovery", return_value=mock_disco),
        pytest.raises(ValueError, match="not GET"),
    ):
        blesta_request.call_all("clients", "create")


def test_count_for_fallback_warns(blesta_request, caplog):
    """count_for() logs warning when falling back to list_method+Count (#21)."""
    import logging

    mock_disco = MagicMock()
    mock_disco.suggest_pagination_pair.return_value = None
    with (
        patch.object(blesta_request, "_get_discovery", return_value=mock_disco),
        patch.object(blesta_request, "count", return_value=5) as mock_count,
        caplog.at_level(logging.WARNING),
    ):
        result = blesta_request.count_for("clients", "getList")
    assert result == 5
    mock_count.assert_called_once_with("clients", "getListCount", None)
    assert any("falling back" in r.message for r in caplog.records)


# --- Lane 7: last_request copy semantics and redaction (#19) ---


def test_last_request_args_are_copied(blesta_request):
    """Mutating args after submit does not change last_request."""
    args = {"client_id": 1}
    with patch.object(blesta_request.session, "get") as mock:
        mock.return_value = Mock(text='{"response": {}}', status_code=200, headers={})
        blesta_request.get("clients", "getList", args)
    args["client_id"] = 999  # mutate original
    last = blesta_request.get_last_request()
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
def test_last_request_redacts_sensitive_keys(blesta_request, sensitive_key):
    """Sensitive args are redacted in get_last_request() output (#19)."""
    args = {sensitive_key: "super-secret-value", "page": 1}
    with patch.object(blesta_request.session, "post") as mock:
        mock.return_value = Mock(text='{"response": {}}', status_code=200, headers={})
        blesta_request.post("clients", "create", args)
    last = blesta_request.get_last_request()
    assert last["args"][sensitive_key] == "***"
    assert last["args"]["page"] == 1


def test_last_request_non_sensitive_keys_pass_through(blesta_request):
    """Non-sensitive args are not redacted."""
    args = {"client_id": 42, "status": "active"}
    with patch.object(blesta_request.session, "get") as mock:
        mock.return_value = Mock(text='{"response": {}}', status_code=200, headers={})
        blesta_request.get("clients", "getList", args)
    last = blesta_request.get_last_request()
    assert last["args"]["client_id"] == 42
    assert last["args"]["status"] == "active"


def test_get_last_request_redacts_nested_args(blesta_request):
    """Nested sensitive values are redacted; original args are not mutated."""
    args = {
        "name": "Alice",
        "auth": {"password": "secret"},
        "cards": [{"card_number": "4111111111111111", "cvv": "123"}],
    }
    with patch.object(blesta_request.session, "post") as mock_post:
        mock_post.return_value = Mock(
            text='{"response": {"id": 1}}', status_code=200, headers={}
        )
        blesta_request.post("clients", "create", args)
    last = blesta_request.get_last_request()
    assert last["args"] == {
        "name": "Alice",
        "auth": {"password": "***"},
        "cards": [{"card_number": "***", "cvv": "***"}],
    }
    # Original not mutated.
    assert args["auth"]["password"] == "secret"
    assert args["cards"][0]["card_number"] == "4111111111111111"


# ---------------------------------------------------------------------------
# Coverage gap tests
# ---------------------------------------------------------------------------


def test_validate_segment_rejects_backslash():
    """Line 35 in _validation.py: backslash check."""
    api = BlestaRequest("https://example.com/api", "u", "k")
    with pytest.raises(ValueError, match="backslash"):
        api._validate_segment("clients\\admin", "model")


def test_get_discovery_returns_injected_instance():
    """Line 168 in _client.py: _get_discovery() returns self._discovery when set."""
    mock_disc = MagicMock()
    api = BlestaRequest("https://example.com/api", "u", "k", discovery=mock_disc)
    assert api._get_discovery() is mock_disc


def test_to_dataframe_empty_csv_returns_empty_dataframe():
    """Line 140 in _response.py: to_dataframe() on a CSV response with empty rows."""
    # has comma + 2 lines so is_csv=True, but force cache to empty list
    resp = BlestaResponse("col1,col2\nval1,val2\n", 200)
    resp._csv_cache = []  # override so csv_data returns []
    df = resp.to_dataframe()
    assert len(df) == 0


def test_pagination_state_collect_page_non_list():
    """Line 150 in _pagination.py: collect_page() appends dict data to collected."""
    from blesta_sdk._pagination import PaginationState

    state = PaginationState(start_page=1, max_pages=None, on_error="raise")
    state.collect({"id": 1, "name": "Foo"})
    assert state.collected == [{"id": 1, "name": "Foo"}]


def test_errors_csv_non_200_status():
    """Line 240 in _response.py: errors() on a CSV response with non-200 status."""
    resp = BlestaResponse("col1,col2\nval1,val2\n", 500)
    errs = resp.errors()
    assert errs is not None
    assert "500" in str(errs)


# ---------------------------------------------------------------------------
# New namespace import tests (Issue #71)
# ---------------------------------------------------------------------------


class TestCoreNamespaceImports:
    """Verify that the new blesta_sdk.core namespace imports work."""

    def test_core_client_import(self):
        from blesta_sdk.core.client import BlestaRequest as BR

        assert BR is BlestaRequest

    def test_core_response_import(self):
        from blesta_sdk.core.response import BlestaResponse as BRsp

        assert BRsp is BlestaResponse

    def test_core_errors_import(self):
        from blesta_sdk import BlestaError
        from blesta_sdk.core.errors import BlestaError as BE

        assert BE is BlestaError

    def test_core_config_import(self):
        from blesta_sdk import BlestaEnvConfig
        from blesta_sdk.core.config import BlestaEnvConfig as BEC

        assert BEC is BlestaEnvConfig

    def test_core_pagination_import(self):
        from blesta_sdk.core.pagination import PaginationState

        assert PaginationState is not None

    def test_core_redaction_import(self):
        from blesta_sdk.core.redaction import redact_args

        assert callable(redact_args)

    def test_core_validation_import(self):
        from blesta_sdk.core.validation import validate_segment

        assert callable(validate_segment)

    def test_core_dateutil_import(self):
        from blesta_sdk.core.dateutil import _month_boundaries

        assert callable(_month_boundaries)

    def test_core_retry_import(self):
        from blesta_sdk.core.retry import jitter_delay

        assert callable(jitter_delay)

    def test_discovery_registry_import(self):
        from blesta_sdk.discovery.registry import BlestaDiscovery as BD

        assert BD is BlestaDiscovery

    def test_discovery_methodspec_import(self):
        from blesta_sdk import MethodSpec
        from blesta_sdk.discovery.registry import MethodSpec as MS

        assert MS is MethodSpec

    def test_compat_shim_client(self):
        from blesta_sdk._client import BlestaRequest as BR

        assert BR is BlestaRequest

    def test_compat_shim_discovery(self):
        from blesta_sdk._discovery import BlestaDiscovery as BD

        assert BD is BlestaDiscovery

    def test_compat_shim_exceptions(self):
        from blesta_sdk import BlestaError
        from blesta_sdk._exceptions import BlestaError as BE

        assert BE is BlestaError

    def test_compat_shim_response(self):
        from blesta_sdk._response import BlestaResponse as BRsp

        assert BRsp is BlestaResponse

    def test_compat_shim_env_config(self):
        from blesta_sdk import BlestaEnvConfig
        from blesta_sdk._env_config import BlestaEnvConfig as BEC

        assert BEC is BlestaEnvConfig


# ---------------------------------------------------------------------------
# New CLI namespace tests (Issue #72)
# ---------------------------------------------------------------------------


class TestCliNamespaceImports:
    """Verify the blesta_sdk.cli package and subcommand structure exist."""

    def test_cli_app_main_callable(self):
        from blesta_sdk.cli.app import main

        assert callable(main)

    def test_cli_init_exports_main(self):
        from blesta_sdk.cli import main

        assert callable(main)

    def test_cli_formatters_importable(self):
        from blesta_sdk.cli.formatters import (
            print_csv,
            print_error,
            print_json,
            print_jsonl,
        )

        assert all(
            callable(f) for f in [print_json, print_jsonl, print_csv, print_error]
        )

    def test_cli_command_modules_importable(self):
        from blesta_sdk.cli.commands import call, discover, extract, report

        assert all(hasattr(m, "add_parser") for m in [call, extract, report, discover])
        assert all(hasattr(m, "run") for m in [call, extract, report, discover])


class TestCliSubcommandHelp:
    """Verify argparse structure for each subcommand."""

    def test_main_help_exits_zero(self, capsys):

        from blesta_sdk.cli.app import _build_parser

        parser = _build_parser()
        with pytest.raises(SystemExit) as exc_info:
            parser.parse_args(["--help"])
        assert exc_info.value.code == 0

    def test_call_subcommand_parsed(self):
        from blesta_sdk.cli.app import _build_parser

        parser = _build_parser()
        args = parser.parse_args(
            ["call", "clients", "getList", "--param", "status=active"]
        )
        assert args.subcommand == "call"
        assert args.model == "clients"
        assert args.method == "getList"
        assert args.params == ["status=active"]

    def test_extract_subcommand_parsed(self):
        from blesta_sdk.cli.app import _build_parser

        parser = _build_parser()
        args = parser.parse_args(["extract", "clients", "getList", "--format", "jsonl"])
        assert args.subcommand == "extract"
        assert args.output_format == "jsonl"

    def test_report_subcommand_parsed(self):
        from blesta_sdk.cli.app import _build_parser

        parser = _build_parser()
        args = parser.parse_args(
            [
                "report",
                "package_revenue",
                "--start",
                "2025-01-01",
                "--end",
                "2025-01-31",
            ]
        )
        assert args.subcommand == "report"
        assert args.report_type == "package_revenue"
        assert args.start == "2025-01-01"
        assert args.end == "2025-01-31"

    def test_discover_models_subcommand_parsed(self):
        from blesta_sdk.cli.app import _build_parser

        parser = _build_parser()
        args = parser.parse_args(["discover", "models"])
        assert args.subcommand == "discover"
        assert args.discover_cmd == "models"

    def test_discover_methods_subcommand_parsed(self):
        from blesta_sdk.cli.app import _build_parser

        parser = _build_parser()
        args = parser.parse_args(["discover", "methods", "Clients"])
        assert args.discover_cmd == "methods"
        assert args.model == "Clients"

    def test_discover_spec_subcommand_parsed(self):
        from blesta_sdk.cli.app import _build_parser

        parser = _build_parser()
        args = parser.parse_args(["discover", "spec", "Clients", "getList"])
        assert args.discover_cmd == "spec"
        assert args.model == "Clients"
        assert args.method == "getList"

    def test_legacy_flags_still_parsed(self):
        """The old --model/--method flags still parse correctly."""
        from blesta_sdk.cli.app import _build_parser

        parser = _build_parser()
        args = parser.parse_args(
            ["--model", "clients", "--method", "getList", "--action", "GET"]
        )
        assert args.model == "clients"
        assert args.method == "getList"
        assert args.action == "GET"
        assert args.subcommand is None


# --- call() consults the schema for core and plugin models (#155) ---


@pytest.mark.parametrize(
    ("model", "method", "expected"),
    [
        # Schema says DELETE; the name heuristic cannot classify it.
        ("clients", "clearClientCache", "DELETE"),
        # Schema says GET; the name heuristic cannot classify it.
        ("support_manager.support_manager_tickets", "checkLoopBack", "GET"),
    ],
)
def test_call_uses_schema_for_lowercase_model(blesta_request, model, method, expected):
    with patch.object(blesta_request, "submit") as mock_submit:
        blesta_request.call(model, method)
    mock_submit.assert_called_once_with(model, method, None, expected)
