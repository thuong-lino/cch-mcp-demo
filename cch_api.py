"""
Lightweight client for the CCH Axcess API, adapted for MCP tooling.

Handles token refresh, simple rate limiting, and repeated call retries so
tools can focus on supplying query parameters. Only the endpoints required
by the current MCP surface (client search and lookup) are implemented.
"""

from __future__ import annotations

import base64
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

import requests

__all__ = [
    "CCHAPIClient",
    "CCHAPIError",
    "AuthenticationError",
    "ClientFilter",
    "ClientNotFoundError",
    "CCHCredentials",
]

logger = logging.getLogger(__name__)


class CCHAPIError(RuntimeError):
    """Base exception for CCH API related errors."""


class AuthenticationError(CCHAPIError):
    """Raised when CCH authentication fails."""


class ClientNotFoundError(CCHAPIError):
    """Raised when a client search yields no results."""


@dataclass
class CCHCredentials:
    client_id: str
    client_secret: str
    integrator_key: str
    refresh_token: str
    access_token: Optional[str] = None
    expires_at: Optional[datetime] = None

    def is_expired(self, skew_seconds: int = 60) -> bool:
        """Return True when the cached token is missing or close to expiring."""
        if not self.access_token or not self.expires_at:
            return True
        threshold = datetime.now(timezone.utc) + timedelta(seconds=skew_seconds)
        return threshold >= self.expires_at


@dataclass
class ClientFilter:
    field: int
    operator: int
    value: str
    and_or: int = 0

    def to_payload(self) -> Dict[str, Any]:
        return {
            "Field": self.field,
            "Operator": self.operator,
            "Value": self.value,
            "AndOr": self.and_or,
        }


class CCHAPIClient:
    TOKEN_URL = "https://login.cchaxcess.com/ps/auth/v1.0/core/connect/token"
    CLIENT_SEARCH_URL = "https://api.cchaxcess.com/api/ClientService/v1.0/Client"
    DEFAULT_REDIRECT_URL = "https://oauth.pstmn.io/v1/browser-callback"
    RATE_LIMIT_SECONDS = 1.5
    MAX_ATTEMPTS = 3

    def __init__(self, credentials: CCHCredentials, *, timeout: float = 30.0) -> None:
        self.credentials = credentials
        self.session = requests.Session()
        self.timeout = timeout

    # ------------------------------------------------------------------ #
    # Token handling
    # ------------------------------------------------------------------ #
    def _refresh_access_token(self) -> str:
        payload = {
            "refresh_token": self.credentials.refresh_token,
            "redirect_url": self.DEFAULT_REDIRECT_URL,
            "grant_type": "refresh_token",
        }
        encoded = self._encode_basic_credentials(
            self.credentials.client_id, self.credentials.client_secret
        )
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": f"Basic {encoded}",
            "IntegratorKey": self.credentials.integrator_key,
        }
        response = self.session.post(
            self.TOKEN_URL, data=payload, headers=headers, timeout=self.timeout
        )
        if response.status_code != 200:
            logger.warning(
                "CCH token refresh failed: %s %s",
                response.status_code,
                response.text,
            )
            raise AuthenticationError("Unable to refresh CCH access token")
        data = response.json()
        try:
            access_token = data["access_token"]
        except KeyError as exc:
            raise AuthenticationError("CCH token response missing access token") from exc

        expires_in = int(data.get("expires_in", 3600))
        self.credentials.access_token = access_token
        self.credentials.expires_at = datetime.now(timezone.utc) + timedelta(
            seconds=expires_in
        )
        self.credentials.refresh_token = data.get(
            "refresh_token", self.credentials.refresh_token
        )

        return access_token

    @staticmethod
    def _encode_basic_credentials(client_id: str, client_secret: str) -> str:
        token = f"{client_id}:{client_secret}"
        return base64.b64encode(token.encode("ascii")).decode("ascii")

    def _ensure_token(self) -> str:
        if self.credentials.is_expired():
            return self._refresh_access_token()
        assert self.credentials.access_token  # for type checkers
        return self.credentials.access_token

    # ------------------------------------------------------------------ #
    # HTTP helpers
    # ------------------------------------------------------------------ #
    def _request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        last_error: Optional[Exception] = None
        for attempt in range(1, self.MAX_ATTEMPTS + 1):
            if attempt > 1:
                logger.debug("Retrying CCH request (attempt %s)", attempt)
                time.sleep(self.RATE_LIMIT_SECONDS)
            else:
                # Respect basic rate limiting even before first call
                time.sleep(self.RATE_LIMIT_SECONDS)

            try:
                token = self._ensure_token()
            except AuthenticationError as exc:
                last_error = exc
                break

            headers = kwargs.pop("headers", {})
            headers.setdefault("Content-Type", "application/json")
            headers.setdefault("Authorization", f"Bearer {token}")
            headers.setdefault("IntegratorKey", self.credentials.integrator_key)
            try:
                response = self.session.request(
                    method, url, headers=headers, timeout=self.timeout, **kwargs
                )
            except requests.RequestException as exc:
                last_error = exc
                continue

            if response.status_code == 401 and attempt < self.MAX_ATTEMPTS:
                # Force refresh on next iteration
                self.credentials.access_token = None
                continue

            if response.status_code == 429 and attempt < self.MAX_ATTEMPTS:
                # Hit rate limit; back off and retry
                time.sleep(max(self.RATE_LIMIT_SECONDS, 5))
                continue

            return response

        raise CCHAPIError(f"Request to {url} failed") from last_error

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    def search_clients(
        self,
        filters: Iterable[ClientFilter],
        *,
        page_index: int = 1,
        page_size: int = 50,
        include_record_count: bool = True,
    ) -> Dict[str, Any]:
        payload_filters = [flt.to_payload() for flt in filters]
        payload: Dict[str, Any] = {
            "Filters": payload_filters,
            "SortParamAndOrder": {"Order": 0, "SortParamArray": [0]},
            "PageIndex": page_index,
            "PageSize": page_size,
            "RecordCountRequired": include_record_count,
        }
        response = self._request(
            "POST",
            self.CLIENT_SEARCH_URL,
            params={"action": "Search"},
            json=payload,
        )

        if response.status_code != 200:
            logger.warning(
                "CCH client search failed: %s %s",
                response.status_code,
                response.text,
            )
            raise CCHAPIError("CCH client search failed")

        data = response.json() or {}
        total_count = data.get("TotalRecordCount", 0)
        clients = data.get("ClientList", []) or []
        if not clients:
            raise ClientNotFoundError("Client not found")
        return {"total_count": total_count, "clients": clients}

    def get_client_by_id(self, client_id: str) -> Dict[str, Any]:
        filters = [ClientFilter(field=1514, operator=0, value=client_id)]
        results = self.search_clients(filters, page_size=1)
        return results["clients"][0]

    def get_all_clients(
        self,
        *,
        page_size: int = 500,
        max_pages: Optional[int] = None,
        filters: Optional[Iterable[ClientFilter]] = None,
    ) -> List[Dict[str, Any]]:
        collected: List[Dict[str, Any]] = []
        current_page = 1
        applied_filters = list(filters or [])
        while True:
            response = self._request(
                "POST",
                f"{self.CLIENT_SEARCH_URL}?action=Search",
                json={
                    "PageSize": page_size,
                    "PageIndex": current_page,
                    "Filters": [flt.to_payload() for flt in applied_filters],
                },
            )
            if response.status_code != 200:
                logger.warning(
                    "CCH client pagination failed: %s %s",
                    response.status_code,
                    response.text,
                )
                break
            data = response.json() or {}
            page_clients = data.get("ClientList", []) or []
            if not page_clients:
                break
            collected.extend(page_clients)
            current_page += 1
            if max_pages is not None and current_page > max_pages:
                break

        if not collected:
            raise ClientNotFoundError("No clients found")
        return collected
