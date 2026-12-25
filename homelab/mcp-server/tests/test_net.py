# SPDX-License-Identifier: Beerware
"""Unit tests for SSRF validation and DNS-rebinding IP pinning."""

import asyncio
import socket

import httpx
import pytest

from mcp_server import net


def _addrinfo(
    ip: str,
    family: int = socket.AF_INET,
) -> tuple[int, int, int, str, tuple[str, int]]:
    return (family, socket.SOCK_STREAM, 0, "", (ip, 0))


def test_fetch_limited_pins_validated_ip_with_sni_and_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0
    seen: list[httpx.Request] = []

    def fake_getaddrinfo(
        host: str,
        port: object,
        **kwargs: object,
    ) -> list[tuple[int, int, int, str, tuple[str, int]]]:
        nonlocal calls
        del port, kwargs
        calls += 1
        assert host == "example.com"
        return [_addrinfo("93.184.216.34")]

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/start":
            return httpx.Response(302, headers={"location": "/final"})
        return httpx.Response(
            200,
            headers={"content-type": "text/plain; charset=utf-8"},
            content=b"ok",
        )

    monkeypatch.setattr(net.socket, "getaddrinfo", fake_getaddrinfo)

    async def run() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
        ) as client:
            body, final_url, content_type, encoding = await net.fetch_limited(
                client,
                "https://example.com:8443/start",
                max_bytes=1024,
            )
            assert body == b"ok"
            assert final_url == "https://example.com:8443/final"
            assert content_type == "text/plain"
            assert encoding == "utf-8"

    asyncio.run(run())
    assert calls == 2
    assert len(seen) == 2
    assert seen[0].url.host == "93.184.216.34"
    assert seen[0].url.port == 8443
    assert seen[0].headers["host"] == "example.com:8443"
    assert seen[0].extensions["sni_hostname"] == "example.com"
    assert seen[1].url.host == "93.184.216.34"
    assert seen[1].url.path == "/final"


def test_fetch_limited_rejects_non_public_ip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_getaddrinfo(
        host: str,
        port: object,
        **kwargs: object,
    ) -> list[tuple[int, int, int, str, tuple[str, int]]]:
        del host, port, kwargs
        return [_addrinfo("93.184.216.34"), _addrinfo("127.0.0.1")]

    monkeypatch.setattr(net.socket, "getaddrinfo", fake_getaddrinfo)

    async def run() -> None:
        async with httpx.AsyncClient() as client:
            with pytest.raises(ValueError, match="Refusing non-public IP"):
                await net.fetch_limited(
                    client,
                    "https://example.com/",
                    max_bytes=1024,
                )

    asyncio.run(run())


def test_fetch_limited_pins_ipv6_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[httpx.Request] = []

    def fake_getaddrinfo(
        host: str,
        port: object,
        **kwargs: object,
    ) -> list[tuple[int, int, int, str, tuple[str, int]]]:
        del host, port, kwargs
        return [
            _addrinfo("2606:2800:220:1:248:1893:25c8:1946", socket.AF_INET6),
        ]

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"v6")

    monkeypatch.setattr(net.socket, "getaddrinfo", fake_getaddrinfo)

    async def run() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
        ) as client:
            body, _, _, _ = await net.fetch_limited(
                client,
                "https://example.com/",
                max_bytes=1024,
            )
            assert body == b"v6"

    asyncio.run(run())
    assert seen[0].url.host == "2606:2800:220:1:248:1893:25c8:1946"
    assert seen[0].headers["host"] == "example.com"
    assert seen[0].extensions["sni_hostname"] == "example.com"
