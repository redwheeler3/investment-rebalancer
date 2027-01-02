"""Tests for Questrade authentication and request recovery."""

from unittest.mock import MagicMock, call, patch

import pytest
import requests

from src.questrade_client import (
    QUESTRADE_AUTH_URL,
    QuestradeClient,
    QuestradeRefreshError,
    QuestradeRefreshUnavailable,
)


@pytest.mark.parametrize("first_failure", [None, "server", "connect"])
def test_refreshes_with_post_body_and_persists_encrypted_replacement(
    tmp_path, first_failure
):
    token_path = tmp_path / "account.json"
    response = _response(
        200,
        "OK",
        {
            "access_token": "access-token",
            "api_server": "https://api.example/v1/",
            "refresh_token": "replacement-token",
        },
    )
    failures = {
        None: [],
        "server": [_response(500, "Internal Server Error")],
        "connect": [requests.ConnectTimeout()],
    }

    with (
        patch(
            "src.questrade_client.read_encrypted_json",
            return_value={"refresh_token": "current-token"},
        ),
        patch("src.questrade_client.write_encrypted_json") as write_encrypted,
        patch("src.questrade_client.sync_state") as publish,
        patch(
            "src.questrade_client.requests.post",
            side_effect=[*failures[first_failure], response],
        ) as post,
        patch("src.questrade_client.time.sleep") as sleep,
    ):
        client = QuestradeClient(str(token_path), "Alice", {})

    expected_post = call(
        QUESTRADE_AUTH_URL,
        data={
            "grant_type": "refresh_token",
            "refresh_token": "current-token",
        },
        timeout=30,
        allow_redirects=False,
    )
    assert post.call_args_list == [expected_post] * (2 if first_failure else 1)
    assert sleep.call_count == int(first_failure is not None)
    write_encrypted.assert_called_once_with(
        token_path,
        {"refresh_token": "replacement-token"},
    )
    publish.assert_called_once_with(token_path)
    assert client.access_token == "access-token"
    assert client.refresh_token == "replacement-token"


def _client() -> QuestradeClient:
    client = QuestradeClient.__new__(QuestradeClient)
    client.owner_name = "Alice"
    client.api_server = "https://api.example/"
    client.access_token = "first-access-token"
    return client


def _response(status_code: int, reason: str, data: dict | None = None):
    response = requests.Response()
    response.status_code = status_code
    response.reason = reason
    response.url = "https://api.example/v1/test"
    response.json = MagicMock(return_value=data or {})
    return response


@pytest.mark.parametrize(
    "responses, error, message",
    [
        (
            [_response(400, "Bad Request")],
            QuestradeRefreshError,
            "new manual authorization",
        ),
        (
            [_response(500, "Server Error"), _response(400, "Bad Request")],
            QuestradeRefreshUnavailable,
            r"HTTP 500.*HTTP 400.*new manual authorization",
        ),
        (
            [_response(500, "Server Error"), _response(503, "Service Unavailable")],
            QuestradeRefreshUnavailable,
            "retry failed",
        ),
        (
            [requests.ReadTimeout("sensitive fixture")],
            QuestradeRefreshUnavailable,
            "may have consumed",
        ),
        (
            [_response(200, "OK")],
            QuestradeRefreshUnavailable,
            "usable replacement token",
        ),
    ],
)
def test_refresh_failure_never_rewrites_saved_token(
    tmp_path, capsys, responses, error, message
):
    with (
        patch(
            "src.questrade_client.read_encrypted_json",
            return_value={"refresh_token": "sensitive fixture"},
        ),
        patch("src.questrade_client.write_encrypted_json") as write_encrypted,
        patch("src.questrade_client.sync_state") as publish,
        patch("src.questrade_client.requests.post", side_effect=responses) as post,
        patch("src.questrade_client.time.sleep") as sleep,
        pytest.raises(error, match=message) as failure,
    ):
        QuestradeClient(str(tmp_path / "account.json"), "Alice", {})

    assert type(failure.value) is error
    assert "sensitive fixture" not in str(failure.value)
    assert "sensitive fixture" not in capsys.readouterr().out
    assert post.call_count == len(responses)
    assert sleep.call_count == len(responses) - 1
    write_encrypted.assert_not_called()
    publish.assert_not_called()


def test_reads_account_activity_with_explicit_date_bounds():
    client = _client()
    rows = [{"type": "Withdrawals", "currency": "CAD", "netAmount": -50000}]
    with patch(
        "src.questrade_client.requests.get",
        return_value=_response(200, "OK", {"activities": rows}),
    ) as get:
        assert client.get_activities("00012345", "start", "end") == rows
    get.assert_called_once_with(
        "https://api.example/v1/accounts/00012345/activities",
        headers={"Authorization": "Bearer first-access-token"},
        params={"startTime": "start", "endTime": "end"},
        timeout=30,
    )


@pytest.mark.parametrize("recovers", [True, False])
@pytest.mark.parametrize("resource", ["activities", "executions"])
def test_account_history_reads_allow_up_to_five_retries(recovers, resource, capsys):
    client = _client()
    read = getattr(client, f"get_{resource}")
    gateway_timeout = _response(504, "Gateway Timeout")
    final = _response(200, "OK", {resource: []}) if recovers else gateway_timeout
    with (
        patch(
            "src.questrade_client.requests.get",
            side_effect=[gateway_timeout] * 5 + [final],
        ) as get,
        patch("src.questrade_client.time.sleep") as sleep,
        patch("src.questrade_client.random.uniform", return_value=1.1),
    ):
        if recovers:
            assert read("00012345", "start", "end") == []
        else:
            with pytest.raises(requests.HTTPError, match="504"):
                read("00012345", "start", "end")

    assert get.call_count == 6
    assert [call.args[0] for call in sleep.call_args_list] == pytest.approx(
        [1.1, 2.2, 4.4, 8.8, 17.6]
    )
    assert all(
        call.args[0] == f"https://api.example/v1/accounts/00012345/{resource}"
        and call.kwargs["params"] == {"startTime": "start", "endTime": "end"}
        for call in get.call_args_list
    )
    output = capsys.readouterr().out
    assert "00012345" not in output
    if recovers:
        assert "Retries failed" not in output
    else:
        assert output.splitlines()[-1] == (
            f"  ⚠ Questrade (Alice): Retries failed for "
            f"v1/accounts/{{id}}/{resource} (HTTP 504)."
        )


def test_activity_read_uses_remaining_budget_as_final_attempt_timeout(capsys):
    client = _client()
    elapsed = 0.0

    def advance(seconds):
        nonlocal elapsed
        elapsed += seconds

    def timeout(*args, **kwargs):
        advance(kwargs["timeout"])
        raise requests.Timeout(
            "activity read timed out at /accounts/00012345/activities"
        )

    with (
        patch("src.questrade_client.requests.get", side_effect=timeout) as get,
        patch("src.questrade_client.time.sleep", side_effect=advance),
        patch("src.questrade_client.time.monotonic", side_effect=lambda: elapsed),
        patch("src.questrade_client.random.uniform", return_value=1),
        pytest.raises(requests.Timeout, match="activity read timed out"),
    ):
        client.get_activities("00012345", "start", "end")

    assert [call.kwargs["timeout"] for call in get.call_args_list] == [30, 30, 27]
    assert elapsed == 90
    output = capsys.readouterr().out
    assert "00012345" not in output
    assert "Retries failed for v1/accounts/{id}/activities (Timeout)." in output


def test_get_refreshes_auth_once_after_401_and_displays_recovery(capsys):
    client = _client()
    unauthorized = _response(401, "Unauthorized")
    success = _response(200, "OK", {"value": 42})

    def refresh_auth():
        client.access_token = "replacement-access-token"
        client.api_server = "https://api02.example/"

    with (
        patch.object(client, "_authenticate", side_effect=refresh_auth) as authenticate,
        patch(
            "src.questrade_client.requests.get",
            side_effect=[unauthorized, success],
        ) as get,
    ):
        result = client._get("v1/test")

    assert result == {"value": 42}
    authenticate.assert_called_once_with()
    assert get.call_args_list[0].args[0] == "https://api.example/v1/test"
    assert get.call_args_list[1].args[0] == "https://api02.example/v1/test"
    output = capsys.readouterr().out
    assert "Questrade (Alice): HTTP 401 Unauthorized" in output
    assert "refreshing authentication and retrying request (1/1)" in output


@pytest.mark.parametrize("recovers", [True, False])
def test_post_refresh_401_shares_extended_retry_policy(recovers, capsys):
    client = _client()
    unauthorized = _response(401, "Unauthorized", {"code": 1017})
    gateway_timeout = _response(504, "Gateway Timeout")
    final = _response(200, "OK", {"value": 42}) if recovers else unauthorized

    def refresh_auth():
        client.access_token = "replacement-access-token"
        client.api_server = "https://api02.example/"

    with (
        patch.object(client, "_authenticate", side_effect=refresh_auth) as authenticate,
        patch(
            "src.questrade_client.requests.get",
            side_effect=[unauthorized, unauthorized, gateway_timeout]
            + [unauthorized] * 3
            + [final],
        ) as get,
        patch("src.questrade_client.time.sleep") as sleep,
        patch("src.questrade_client.random.uniform", return_value=1.1),
    ):
        if recovers:
            assert client.get_balances("00012345") == {"value": 42}
        else:
            with pytest.raises(requests.HTTPError, match="401") as error:
                client.get_balances("00012345")
            assert error.value.response is unauthorized
            assert "Questrade code 1017" in error.value.__notes__[0]

    authenticate.assert_called_once_with()
    assert get.call_count == 7
    assert [call.args[0] for call in sleep.call_args_list] == pytest.approx(
        [1.1, 2.2, 4.4, 8.8, 17.6]
    )
    assert get.call_args_list[0].kwargs["headers"] == {
        "Authorization": "Bearer first-access-token"
    }
    assert all(
        call.args[0] == "https://api02.example/v1/accounts/00012345/balances"
        and call.kwargs["headers"]
        == {"Authorization": "Bearer replacement-access-token"}
        for call in get.call_args_list[1:]
    )
    output = capsys.readouterr().out
    assert "Questrade code 1017, api02.example/v1/accounts/{id}/balances" in output
    assert "since refresh" in output
    assert "replacement-access-token" not in output
    assert "00012345" not in output


def test_post_refresh_401_uses_budget_from_start_of_read():
    client = _client()
    unauthorized = _response(401, "Unauthorized")
    unauthorized.json.side_effect = ValueError("non-JSON response")
    elapsed = 0

    def slow_refresh():
        nonlocal elapsed
        elapsed = 89

    with (
        patch.object(client, "_authenticate", side_effect=slow_refresh),
        patch("src.questrade_client.requests.get", return_value=unauthorized) as get,
        patch("src.questrade_client.time.monotonic", side_effect=lambda: elapsed),
        patch("src.questrade_client.time.sleep") as sleep,
        patch("src.questrade_client.random.uniform", return_value=1),
        pytest.raises(requests.HTTPError, match="401") as error,
    ):
        client.get_quote([1])

    assert get.call_count == 2
    assert (
        "Questrade code unknown, api.example/v1/markets/quotes"
        in error.value.__notes__[0]
    )
    sleep.assert_not_called()


def test_get_retries_transient_http_errors_with_visible_backoff(capsys):
    client = _client()

    with (
        patch(
            "src.questrade_client.requests.get",
            side_effect=[
                _response(503, "Service Unavailable"),
                _response(429, "Too Many Requests"),
                _response(200, "OK", {"value": 42}),
            ],
        ) as get,
        patch("src.questrade_client.time.sleep") as sleep,
    ):
        result = client._get("v1/test")

    assert result == {"value": 42}
    assert get.call_count == 3
    assert [call.args[0] for call in sleep.call_args_list] == [0.5, 1.0]
    output = capsys.readouterr().out
    assert "HTTP 503 Service Unavailable; retrying request in 0.5s (1/2)" in output
    assert "HTTP 429 Too Many Requests; retrying request in 1s (2/2)" in output


def test_get_retries_connection_errors_then_raises(capsys):
    client = _client()
    error = requests.ConnectionError("connection interrupted")

    with (
        patch("src.questrade_client.requests.get", side_effect=error) as get,
        patch("src.questrade_client.time.sleep") as sleep,
        pytest.raises(requests.ConnectionError, match="connection interrupted"),
    ):
        client._get("v1/test")

    assert get.call_count == 3
    assert sleep.call_count == 2
    output = capsys.readouterr().out
    assert "ConnectionError on v1/test" in output
    assert "retrying request in 1s (2/2)" in output


@pytest.mark.parametrize("already_retried", [False, True])
def test_get_does_not_retry_other_client_errors(already_retried, capsys):
    client = _client()
    responses = [_response(403, "Forbidden")]
    if already_retried:
        responses.insert(0, _response(504, "Gateway Timeout"))

    with (
        patch(
            "src.questrade_client.requests.get",
            side_effect=responses,
        ) as get,
        patch("src.questrade_client.time.sleep") as sleep,
        pytest.raises(requests.HTTPError),
    ):
        client._get("v1/test")

    assert get.call_count == len(responses)
    output = capsys.readouterr().out
    if already_retried:
        sleep.assert_called_once_with(0.5)
        assert "Retries failed for v1/test (HTTP 403)." in output
    else:
        sleep.assert_not_called()
        assert output == ""
