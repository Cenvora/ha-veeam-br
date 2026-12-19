"""SdkClient hands the guard opt-outs to veeam_br.VeeamClient."""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import patch

from custom_components.veeam_br import sdk


class _RecordingClient:
    kwargs: dict[str, Any] = {}

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        _RecordingClient.kwargs = kwargs

    async def connect(self) -> None:
        return None


def _connect(**guards: bool) -> dict[str, Any]:
    client = sdk.SdkClient(
        base_url="https://vbr.example.com:443",
        username="admin",
        password="secret",
        api_version="1.3-rev2",
        verify_tls=True,
        timeout=30.0,
        **guards,
    )
    with patch.object(sdk, "VeeamClient", _RecordingClient):
        asyncio.run(client.connect())
    return _RecordingClient.kwargs


def test_guards_stay_at_the_sdk_defaults() -> None:
    kwargs = _connect()

    assert kwargs["follow_redirects"] is False
    assert kwargs["max_response_bytes"] == 16 * 1024 * 1024


def test_follow_redirects_is_passed_through() -> None:
    assert _connect(follow_redirects=True)["follow_redirects"] is True


def test_unlimited_response_lifts_the_cap() -> None:
    assert _connect(unlimited_response=True)["max_response_bytes"] == 0
