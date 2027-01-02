"""
Questrade API client for authentication and data retrieval.

Handles OAuth token refresh, account listing, positions, balances, and market quotes.
"""

import random
import re
import time
from pathlib import Path
from urllib.parse import urlsplit

import requests

from src.encrypted_state import (
    EncryptedStateError,
    read_encrypted_json,
    write_encrypted_json,
)
from src.state_sync import StateSyncError, preserve_failed_rotation, sync_state

QUESTRADE_AUTH_URL = "https://login.questrade.com/oauth2/token"
AUTH_RETRYABLE_HTTP_STATUSES = {500, 502, 503, 504}
GET_RETRY_DELAYS_SECONDS = (0.5, 1.0)
EXTENDED_GET_RETRY_DELAYS_SECONDS = (1.0, 2.0, 4.0, 8.0, 16.0)
EXTENDED_GET_RETRY_BUDGET_SECONDS = 90
RETRYABLE_HTTP_STATUSES = {429, 500, 502, 503, 504}


class QuestradeRefreshError(requests.RequestException):
    """The broker did not provide usable authentication for this login."""


class QuestradeRefreshUnavailable(RuntimeError):
    """Pause other exchanges when the token service is unhealthy or uncertain."""


class QuestradeClient:
    """Client for interacting with the Questrade API."""

    def __init__(
        self,
        token_path: str,
        owner_name: str,
        account_type_display_overrides: dict,
    ):
        """
        Initialize the Questrade client.

        Args:
            token_path: Path to the JSON file containing the refresh token.
            owner_name: Friendly name for this account holder.
            account_type_display_overrides: Mapping of Questrade
                clientAccountType -> display owner label.
        """
        self.token_path = Path(token_path)
        self.owner_name = owner_name
        self.account_type_display_overrides = account_type_display_overrides
        self.access_token = None
        self.api_server = None
        self.refresh_token = None
        self._load_and_authenticate()

    def _load_and_authenticate(self):
        """Load refresh token from file and authenticate with Questrade."""
        data = read_encrypted_json(self.token_path)
        self.refresh_token = data["refresh_token"]
        self._authenticate()

    def _authenticate(self):
        """Exchange refresh token for access token and new refresh token."""
        response = self._exchange_refresh_token()
        try:
            token_data = response.json()
        except ValueError:
            token_data = None
        replacement = (
            token_data.get("refresh_token") if isinstance(token_data, dict) else None
        )
        if not isinstance(replacement, str) or not replacement.strip():
            raise QuestradeRefreshUnavailable(
                "Questrade did not return a usable replacement token. "
                "Check private state and reauthorize in the Questrade API Centre if needed."
            )
        self.refresh_token = replacement
        try:
            write_encrypted_json(self.token_path, {"refresh_token": replacement})
        except (EncryptedStateError, OSError) as exc:
            raise StateSyncError(
                "Token rotated but saving its replacement failed."
            ) from exc

        try:
            sync_state(self.token_path)
        except (EncryptedStateError, OSError) as exc:
            try:
                preserve_failed_rotation(self.token_path, replacement)
            except (EncryptedStateError, OSError) as recovery_error:
                raise StateSyncError(
                    "Token publication and recovery staging both failed."
                ) from recovery_error
            raise StateSyncError(
                "Token publication failed. Verify private state before any further refresh."
            ) from exc
        # Save any usable replacement even if the response cannot authorize reads.
        access_token = token_data.get("access_token")
        api_server = token_data.get("api_server")
        if not all(
            isinstance(value, str) and value.strip()
            for value in (access_token, api_server)
        ):
            raise QuestradeRefreshUnavailable(
                "The replacement token was saved, but Questrade did not return usable access details."
            )
        self.access_token = access_token
        self.api_server = api_server

    def _exchange_refresh_token(self) -> requests.Response:
        """Try one delayed replay when the broker may have left the token usable."""
        first_failure = None
        while True:
            try:
                response = requests.post(
                    QUESTRADE_AUTH_URL,
                    data={
                        "grant_type": "refresh_token",
                        "refresh_token": self.refresh_token,
                    },
                    timeout=30,
                    allow_redirects=False,
                )
            except requests.ConnectTimeout:
                # Requests classifies a connection timeout as safe to retry.
                failure = "connection timed out"
            except requests.RequestException:
                raise QuestradeRefreshUnavailable(
                    "The token exchange did not complete. Questrade may have consumed "
                    "the refresh token. Check private state before trying again."
                ) from None
            else:
                status = response.status_code
                if 200 <= status < 300:
                    return response

                failure = f"HTTP {status}"
                if status == 400:
                    message = (
                        f"Questrade rejected the refresh request ({failure}). "
                        "Check for a newer encrypted token in private state. If none exists, "
                        "create a new manual authorization in the Questrade API Centre."
                    )
                    if first_failure:
                        raise QuestradeRefreshUnavailable(
                            f"After {first_failure}, {message}"
                        )
                    raise QuestradeRefreshError(message)
                if status == 429 or response.headers.get("Retry-After"):
                    raise QuestradeRefreshUnavailable(
                        f"Questrade deferred the token exchange ({failure}). Try again later."
                    )
                if status not in AUTH_RETRYABLE_HTTP_STATUSES:
                    if first_failure:
                        raise QuestradeRefreshUnavailable(
                            f"Questrade token exchange failed ({failure}, after {first_failure})."
                        )
                    raise QuestradeRefreshError(
                        f"Questrade token exchange failed ({failure})."
                    )

            if first_failure:
                raise QuestradeRefreshUnavailable(
                    f"Questrade token exchange retry failed ({failure}, after {first_failure}). "
                    "Check private state before trying again."
                )
            # A server error can follow a rotation. One replay can recover an
            # exchange the broker did not process, and a rejection ends the attempt.
            first_failure = failure
            delay = random.uniform(2, 3)
            self._show_request_status(
                f"Token exchange failed ({failure}). Retrying once in {delay:.1f}s."
            )
            time.sleep(delay)

    def _headers(self) -> dict:
        """Return authorization headers for API requests."""
        return {"Authorization": f"Bearer {self.access_token}"}

    def _get(
        self,
        endpoint: str,
        params: dict | None = None,
        *,
        extended_retry: bool = False,
    ) -> dict:
        """
        Make a GET request to the Questrade API.

        Args:
            endpoint: API endpoint path (e.g., "/v1/accounts").
            params: Optional query parameters.
            extended_retry: Use the five-retry policy for transient failures.

        Returns:
            JSON response as a dictionary.
        """
        refresh_attempted = False
        refreshed_at = None
        transient_retries = 0
        extended_deadline = time.monotonic() + EXTENDED_GET_RETRY_BUDGET_SECONDS
        deadline = extended_deadline if extended_retry else None
        retry_delays = (
            EXTENDED_GET_RETRY_DELAYS_SECONDS
            if extended_retry
            else GET_RETRY_DELAYS_SECONDS
        )

        try:
            while True:
                timeout = 30
                if deadline is not None:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise requests.Timeout("Questrade read retry budget exhausted.")
                    timeout = min(timeout, remaining)
                url = f"{self.api_server}{endpoint}"
                try:
                    resp = requests.get(
                        url,
                        headers=self._headers(),
                        params=params,
                        timeout=timeout,
                    )
                    if resp.status_code != 401 or refreshed_at is not None:
                        resp.raise_for_status()
                        return resp.json()
                except (
                    requests.ConnectionError,
                    requests.Timeout,
                    requests.HTTPError,
                ) as error:
                    if isinstance(error, requests.HTTPError):
                        response = error.response
                        if response is None:
                            raise
                        reason = f"HTTP {response.status_code} {response.reason}"
                        if response.status_code == 401 and refreshed_at is not None:
                            # Reuse the published token and retry budget for this read.
                            retry_delays = EXTENDED_GET_RETRY_DELAYS_SECONDS
                            deadline = extended_deadline
                            detail = self._post_refresh_401_detail(
                                endpoint, response, refreshed_at
                            )
                            reason = f"{reason} ({detail})"
                            error.add_note(detail)
                        elif response.status_code not in RETRYABLE_HTTP_STATUSES:
                            raise
                    else:
                        # Transport errors can embed the full URL and account number.
                        reason = (
                            f"{type(error).__name__} on {self._request_route(endpoint)}"
                        )
                    if transient_retries >= len(retry_delays):
                        raise
                    delay = retry_delays[transient_retries]
                    if deadline is not None:
                        delay *= random.uniform(0.8, 1.2)
                        if time.monotonic() + delay >= deadline:
                            raise
                    transient_retries += 1
                    self._show_request_status(
                        f"{reason}; retrying request in {delay:.3g}s "
                        f"({transient_retries}/{len(retry_delays)})"
                    )
                    time.sleep(delay)
                    continue

                self._show_request_status(
                    "HTTP 401 Unauthorized; "
                    "refreshing authentication and retrying request (1/1)"
                )
                refresh_attempted = True
                self._authenticate()
                refreshed_at = time.monotonic()
        except (
            requests.RequestException,
            QuestradeRefreshUnavailable,
            StateSyncError,
        ) as error:
            if transient_retries or refresh_attempted:
                reason = type(error).__name__
                if isinstance(
                    error, (QuestradeRefreshError, QuestradeRefreshUnavailable)
                ):
                    reason = str(error)
                elif (
                    isinstance(error, requests.HTTPError) and error.response is not None
                ):
                    reason = f"HTTP {error.response.status_code}"
                self._show_request_status(
                    f"Retries failed for {self._request_route(endpoint)} ({reason})."
                )
            raise

    def _post_refresh_401_detail(
        self, endpoint: str, response: requests.Response, refreshed_at: float
    ) -> str:
        """Describe a rejected read without logging account IDs or credentials."""
        try:
            payload = response.json()
        except ValueError:
            payload = None
        code = str(payload.get("code")) if isinstance(payload, dict) else ""
        code = code if re.fullmatch(r"[0-9]{4}", code) else "unknown"
        route = self._request_route(endpoint)
        host = urlsplit(self.api_server).hostname
        elapsed = time.monotonic() - refreshed_at
        return f"Questrade code {code}, {host}/{route}, {elapsed:.1f}s since refresh"

    @staticmethod
    def _request_route(endpoint: str) -> str:
        """Return the request path with account numbers hidden."""
        return re.sub(r"^v1/accounts/[^/]+", "v1/accounts/{id}", endpoint)

    def _show_request_status(self, message: str) -> None:
        """Display retry progress and failures."""
        print(f"  ⚠ Questrade ({self.owner_name}): {message}")

    def get_accounts(self) -> list:
        """
        Get all accounts under this login.

        Returns:
            List of account dictionaries with keys like 'number', 'type', 'status'.
        """
        data = self._get("v1/accounts")
        rows = data["accounts"]
        if not isinstance(rows, list) or not rows:
            raise ValueError("Invalid accounts response from Questrade.")
        return rows

    def get_positions(self, account_id: str) -> list:
        """
        Get positions for a specific account.

        Args:
            account_id: The Questrade account number.

        Returns:
            List of position dictionaries.
        """
        data = self._get(f"v1/accounts/{account_id}/positions")
        rows = data["positions"]
        if not isinstance(rows, list):
            raise ValueError("Invalid positions response from Questrade.")
        return rows

    def get_balances(self, account_id: str) -> dict:
        """
        Get balances for a specific account.

        Args:
            account_id: The Questrade account number.

        Returns:
            Dictionary with balance information including cash.
        """
        data = self._get(f"v1/accounts/{account_id}/balances")
        return data

    def get_quote(self, symbol_ids: list) -> list:
        """
        Get market quotes for a list of symbol IDs.

        Args:
            symbol_ids: List of Questrade internal symbol IDs.

        Returns:
            List of quote dictionaries.
        """
        if not symbol_ids:
            return []
        ids_str = ",".join(str(sid) for sid in symbol_ids)
        data = self._get("v1/markets/quotes", params={"ids": ids_str})
        return data.get("quotes", [])

    def get_activities(self, account_id: str, start_time: str, end_time: str) -> list:
        """Read at most 31 days of posted account activities."""
        rows = self._get(
            f"v1/accounts/{account_id}/activities",
            params={"startTime": start_time, "endTime": end_time},
            extended_retry=True,
        )["activities"]
        if not isinstance(rows, list):
            raise ValueError("Invalid account activities response")
        return rows

    def get_executions(self, account_id: str, start_time: str, end_time: str) -> list:
        """Read fills including their executed amounts, fees and timestamps."""
        rows = self._get(
            f"v1/accounts/{account_id}/executions",
            params={"startTime": start_time, "endTime": end_time},
            extended_retry=True,
        )["executions"]
        if not isinstance(rows, list):
            raise ValueError("Invalid account executions response")
        return rows

    def get_symbols(self, symbol_ids: list) -> list:
        """
        Get symbol metadata for a list of Questrade symbol IDs.

        Args:
            symbol_ids: List of Questrade internal symbol IDs.

        Returns:
            List of symbol dictionaries including metadata such as currency.
        """
        if not symbol_ids:
            return []
        ids_str = ",".join(str(sid) for sid in symbol_ids)
        data = self._get("v1/symbols", params={"ids": ids_str})
        return data.get("symbols", [])

    def get_candles(
        self, symbol_id: int, start_time: str, end_time: str, interval: str = "OneDay"
    ) -> list:
        """
        Get historical OHLC candlestick data for a symbol.

        Args:
            symbol_id: Questrade internal symbol ID.
            start_time: ISO 8601 start datetime string.
            end_time: ISO 8601 end datetime string.
            interval: Candle interval (default "OneDay").

        Returns:
            List of candle dictionaries with open, high, low, close, volume.
        """
        data = self._get(
            f"v1/markets/candles/{symbol_id}",
            params={
                "startTime": start_time,
                "endTime": end_time,
                "interval": interval,
            },
        )
        return data.get("candles", [])

    def search_symbol(self, symbol: str) -> list:
        """
        Search for a symbol to get its Questrade symbol ID.

        Args:
            symbol: Ticker symbol (e.g., "ETF.TO").

        Returns:
            List of matching symbol dictionaries.
        """
        data = self._get("v1/symbols/search", params={"prefix": symbol})
        return data.get("symbols", [])
