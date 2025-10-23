"""
FastMCP server exposing tools for working with the CCH Axcess API.

Tools require firm-specific credentials. You can either configure the environment
variables `CCH_CLIENT_ID`, `CCH_CLIENT_SECRET`, `CCH_INTEGRATOR_KEY`, and
`CCH_REFRESH_TOKEN`, or call `set_cch_credentials` at runtime. Tokens are kept
in memory and never persisted to disk.
"""

from __future__ import annotations

import os
from typing import List, Optional

from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, Field

from cch_api import (
    CCHAPIClient,
    CCHAPIError,
    CCHCredentials,
    AuthenticationError,
    ClientFilter,
    ClientNotFoundError,
)


class FilterModel(BaseModel):
    """Typed helper for power users who know the CCH search field codes."""

    field: int = Field(..., description="Numeric CCH search field code (e.g., 1514 for Client ID).")
    operator: int = Field(..., description="Operator code as defined by the CCH API (0 equals, 2 greater-or-equal, etc.).")
    value: str = Field(..., description="Value to compare against.")
    and_or: int = Field(0, description="Join operator (0 = AND, 1 = OR).")


class CredentialStore:
    ENV_MAP = {
        "client_id": "CCH_CLIENT_ID",
        "client_secret": "CCH_CLIENT_SECRET",
        "integrator_key": "CCH_INTEGRATOR_KEY",
        "refresh_token": "CCH_REFRESH_TOKEN",
    }

    def __init__(self) -> None:
        self._credentials: Optional[CCHCredentials] = None
        self._client: Optional[CCHAPIClient] = None

    def set(
        self,
        *,
        client_id: str,
        client_secret: str,
        integrator_key: str,
        refresh_token: str,
    ) -> None:
        self._credentials = CCHCredentials(
            client_id=client_id,
            client_secret=client_secret,
            integrator_key=integrator_key,
            refresh_token=refresh_token,
        )
        self._client = CCHAPIClient(self._credentials)

    def clear(self) -> None:
        self._credentials = None
        self._client = None

    def _load_from_env(self) -> Optional[CCHCredentials]:
        values = {key: os.getenv(env_key) for key, env_key in self.ENV_MAP.items()}
        if all(values.values()):
            return CCHCredentials(**values)  # type: ignore[arg-type]
        return None

    def get_credentials(self) -> CCHCredentials:
        if self._credentials:
            return self._credentials
        env_credentials = self._load_from_env()
        if env_credentials:
            self._credentials = env_credentials
            self._client = CCHAPIClient(self._credentials)
            return self._credentials
        raise AuthenticationError(
            "CCH credentials are not configured. Use set_cch_credentials or environment variables."
        )

    def get_client(self) -> CCHAPIClient:
        credentials = self.get_credentials()
        if self._client is None:
            self._client = CCHAPIClient(credentials)
        return self._client


store = CredentialStore()

mcp = FastMCP("CCH Axcess")


@mcp.tool()
def set_cch_credentials(
    client_id: str,
    client_secret: str,
    integrator_key: str,
    refresh_token: str,
) -> str:
    """
    Store firm-specific credentials for the current MCP session.

    Credentials are cached in-memory only; they are cleared when the process exits.
    """

    store.set(
        client_id=client_id,
        client_secret=client_secret,
        integrator_key=integrator_key,
        refresh_token=refresh_token,
    )
    return "CCH credentials stored for this session."


@mcp.tool()
def clear_cch_credentials() -> str:
    """Forget any in-memory CCH credentials."""

    store.clear()
    return "Cleared cached CCH credentials."


@mcp.tool()
def search_cch_clients(
    client_id: Optional[str] = None,
    filters: Optional[List[FilterModel]] = None,
    page_size: int = Field(10, ge=1, le=500, description="Number of records to request."),
) -> dict:
    """
    Search for clients. Provide a `client_id` for a quick lookup or pass raw filters.

    Returns the total number of matches reported by CCH and the first page of client data.
    """

    applied_filters: List[ClientFilter] = []
    if client_id:
        applied_filters.append(ClientFilter(field=1514, operator=0, value=client_id))
    if filters:
        applied_filters.extend(
            ClientFilter(
                field=flt.field,
                operator=flt.operator,
                value=flt.value,
                and_or=flt.and_or,
            )
            for flt in filters
        )
    if not applied_filters:
        raise ValueError("Provide at least a client_id or one custom filter.")

    client = store.get_client()
    try:
        result = client.search_clients(applied_filters, page_size=page_size)
    except ClientNotFoundError:
        return {"total": 0, "clients": []}
    return result


@mcp.tool()
def get_cch_client(client_id: str) -> dict:
    """Fetch a single CCH client record by client ID."""

    client = store.get_client()
    try:
        return client.get_client_by_id(client_id)
    except ClientNotFoundError as exc:
        raise ValueError(f"Client '{client_id}' not found.") from exc
    except CCHAPIError as exc:
        raise RuntimeError(f"CCH lookup failed: {exc}") from exc
