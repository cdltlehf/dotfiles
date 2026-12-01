# SPDX-License-Identifier: MIT
"""Unit tests for web, audio, and image MCP tools."""

import asyncio
import base64
import io
import pathlib
import types

import httpx
from mcp.server import mcpserver
from PIL import Image as PilImage
import pytest

from mcp_server import audio
from mcp_server import image
from mcp_server import media
from mcp_server import web


def _make_png(width: int = 64, height: int = 64) -> bytes:
    buf = io.BytesIO()
    PilImage.new("RGB", (width, height), (12, 34, 56)).save(buf, format="PNG")
    return buf.getvalue()


def test_web_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    server = mcpserver.MCPServer("test-web")

    async def fake_fetch_limited(
        http_client: object,
        url: str,
        *,
        max_bytes: int,
    ) -> tuple[bytes, str, str, str]:
        del http_client, max_bytes
        await asyncio.sleep(0)
        return (
            b"<h1>Hello</h1><script>x</script><p>World</p>",
            url,
            "text/html",
            "utf-8",
        )

    async def fake_get(url: str, *, params: dict[str, str]) -> httpx.Response:
        await asyncio.sleep(0)
        assert url == "http://searxng.invalid/search"
        assert params["q"] == "homelab"
        return httpx.Response(
            200,
            request=httpx.Request("GET", url),
            json={
                "results": [
                    {
                        "title": "Result",
                        "url": "https://example.com",
                        "content": "Snippet",
                        "engine": "duckduckgo",
                    },
                ],
            },
        )

    http_client = types.SimpleNamespace(get=fake_get)
    web.register(server, http_client, searxng_base_url="http://searxng.invalid")
    monkeypatch.setattr(web.net, "fetch_limited", fake_fetch_limited)

    async def run() -> None:
        now_res = await server.call_tool(
            "get_current_time",
            {"timezone": "Asia/Seoul"},
        )
        assert now_res.structured_content["timezone"] == "Asia/Seoul"

        fetched = await server.call_tool(
            "fetch_web",
            {"url": "https://example.com"},
        )
        text = fetched.content[0].text
        assert "Hello" in text
        assert "World" in text
        assert "<script>" not in text

        searched = await server.call_tool("search_web", {"query": "homelab"})
        results = searched.structured_content["result"]
        assert len(results) == 1
        assert results[0]["title"] == "Result"

    asyncio.run(run())


def test_audio_generate_speech(tmp_path: pathlib.Path) -> None:
    server = mcpserver.MCPServer("test-audio")
    audio_dir = tmp_path / "audio"
    audio_dir.mkdir()

    async def fake_speech_create(**kwargs: object) -> types.SimpleNamespace:
        await asyncio.sleep(0)
        assert kwargs["input"] == "hello"
        return types.SimpleNamespace(content=b"RIFFfakewav")

    openai_client = types.SimpleNamespace(
        audio=types.SimpleNamespace(
            speech=types.SimpleNamespace(create=fake_speech_create),
        ),
    )
    store = media.MediaStore(
        allowed_hosts=frozenset({"localhost"}),
        public_url="http://localhost:18001",
        dirs={"images": tmp_path, "audio": audio_dir, "videos": tmp_path},
    )
    audio.register(
        server,
        openai_client,
        store,
        types.SimpleNamespace(),
        speech_model="qwen-tts",
        transcribe_model="whisper",
        enable_transcribe=False,
        enable_speech=True,
    )

    async def run() -> None:
        res = await server.call_tool("generate_speech", {"text": "hello"})
        audio_id = res.structured_content["audio_id"]
        assert (audio_dir / f"{audio_id}.wav").read_bytes() == b"RIFFfakewav"
        assert res.structured_content["audio_url"].endswith(
            f"/media/audio/{audio_id}.wav",
        )

    asyncio.run(run())


def test_image_generation_and_inline_preview(tmp_path: pathlib.Path) -> None:
    server = mcpserver.MCPServer("test-image")
    image_dir = tmp_path / "images"
    image_dir.mkdir()
    png_b64 = base64.b64encode(_make_png()).decode("ascii")

    async def fake_generate(**kwargs: object) -> types.SimpleNamespace:
        await asyncio.sleep(0)
        assert "cat" in str(kwargs["prompt"])
        return types.SimpleNamespace(
            data=[types.SimpleNamespace(b64_json=png_b64)],
        )

    store = media.MediaStore(
        allowed_hosts=frozenset({"localhost"}),
        public_url="",
        dirs={"images": image_dir, "audio": tmp_path, "videos": tmp_path},
    )
    image_client = types.SimpleNamespace(
        images=types.SimpleNamespace(generate=fake_generate),
    )
    image.register(
        server,
        image_client,
        types.SimpleNamespace(),
        store,
        default_positive_prompt="masterpiece",
        default_negative_prompt="blurry",
        enable_generate=True,
        enable_edit=False,
    )
    media.register(server, store)

    async def run() -> None:
        started = await server.call_tool(
            "start_image_generation",
            {"prompt": "cat"},
        )
        job_id = started.structured_content["job_id"]
        preview = await server.call_tool(
            "get_image_result",
            {"job_id": job_id, "wait_seconds": 5.0},
        )
        assert preview.content[0].mime_type == "image/png"
        assert (image_dir / f"{job_id}.png").is_file()

    asyncio.run(run())
