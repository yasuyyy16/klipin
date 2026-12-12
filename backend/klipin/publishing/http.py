"""Permintaan HTTP adapter `Publisher`: gagal jaringan → `PublisherTransientError` tanpa membocorkan URL."""

from typing import Any

import httpx

from klipin.publishing.base import PublisherTransientError

API_TIMEOUT_S = 10.0


def send(method: str, url: str, *, timeout: float = API_TIMEOUT_S, **kwargs: Any) -> httpx.Response:
    # Pesan hanya nama jenis error: URL dan parameter bisa memuat token.
    try:
        return httpx.request(method, url, timeout=timeout, **kwargs)
    except httpx.HTTPError as exc:
        raise PublisherTransientError(f"jaringan: {type(exc).__name__}") from None
