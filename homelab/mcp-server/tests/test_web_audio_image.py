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
from mcp_server import clock
from mcp_server import image
from mcp_server import media
from mcp_server import speech
from mcp_server import web


def _resolved[T](value: T) -> asyncio.Future[T]:
    future: asyncio.Future[T] = asyncio.get_running_loop().create_future()
    future.set_result(value)
    return future


def _make_png(width: int = 64, height: int = 64) -> bytes:
    buf = io.BytesIO()
    PilImage.new("RGB", (width, height), (12, 34, 56)).save(buf, format="PNG")
    return buf.getvalue()


def test_web_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    server = mcpserver.MCPServer("test-web")

    def fake_fetch_limited(
        http_client: object,
        url: str,
        *,
        max_bytes: int,
    ) -> asyncio.Future[tuple[bytes, str, str, str]]:
        del http_client, max_bytes
        return _resolved((
            b"<h1>Hello</h1><script>x</script><p>World</p>",
            url,
            "text/html",
            "utf-8",
        ))

    def fake_get(
        url: str,
        *,
        params: dict[str, str],
    ) -> asyncio.Future[httpx.Response]:
        assert url == "http://searxng.invalid/search"
        assert params["q"] == "homelab"
        return _resolved(
            httpx.Response(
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
            ),
        )

    http_client = types.SimpleNamespace(get=fake_get)
    for tool in (
        *clock.build_tools(),
        *web.build_tools(
            http_client,
            search_base_url="http://searxng.invalid",
        ),
    ):
        server.add_tool(tool)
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


def test_fetch_web_semantic_query(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = mcpserver.MCPServer("test-web-rag")

    def fake_fetch_limited(
        http_client: object,
        url: str,
        *,
        max_bytes: int,
    ) -> asyncio.Future[tuple[bytes, str, str, str]]:
        del http_client, max_bytes
        html = (
            b"<h1>Docs</h1>"
            b"<h2>Auth</h2><p>Use Bearer token.</p>"
            b"<h2>Pricing</h2><p>Free tier available.</p>"
        )
        return _resolved((html, url, "text/html", "utf-8"))

    def fake_embed_create(
        *,
        model: str,
        **kwargs: object,
    ) -> asyncio.Future[types.SimpleNamespace]:
        del model
        text = str(kwargs["input"]).lower()
        vec = [1.0, 0.0] if "auth" in text or "token" in text else [0.0, 1.0]
        return _resolved(
            types.SimpleNamespace(data=[types.SimpleNamespace(embedding=vec)]),
        )

    fake_openai = types.SimpleNamespace(
        embeddings=types.SimpleNamespace(create=fake_embed_create),
    )
    http_client = types.SimpleNamespace()
    for tool in web.build_tools(
        http_client,
        search_base_url="http://searxng.invalid",
        cache_dir=tmp_path / "web_cache",
        openai_client=fake_openai,
        embedding_model="embed-test",
    ):
        server.add_tool(tool)
    monkeypatch.setattr(web.net, "fetch_limited", fake_fetch_limited)

    async def run() -> None:
        res = await server.call_tool(
            "fetch_web",
            {
                "url": "https://example.com/docs",
                "query": "authentication token",
            },
        )
        text = res.content[0].text
        assert "## Docs > Auth" in text
        assert "Use Bearer token." in text
        assert "Pricing" not in text

    asyncio.run(run())


def test_audio_generate_speech(tmp_path: pathlib.Path) -> None:
    server = mcpserver.MCPServer("test-audio")
    audio_dir = tmp_path / "audio"
    audio_dir.mkdir()

    def fake_speech_create(
        **kwargs: object,
    ) -> asyncio.Future[types.SimpleNamespace]:
        assert kwargs["input"] == "hello"
        return _resolved(types.SimpleNamespace(content=b"RIFFfakewav"))

    gateway_client = types.SimpleNamespace(
        audio=types.SimpleNamespace(
            speech=types.SimpleNamespace(create=fake_speech_create),
        ),
    )
    store = media.MediaStore(
        allowed_hosts=frozenset({"localhost"}),
        public_url="http://localhost:18001",
        media_dir=tmp_path,
    )
    for tool in (
        *speech.build_tools(
            gateway_client,
            store,
            speech_model="qwen-tts",
        ),
        *media.build_tools(store),
    ):
        server.add_tool(tool)

    async def run() -> None:
        started = await server.call_tool(
            "start_speech_generation",
            {"text": "hello"},
        )
        job_id = started.structured_content["job_id"]
        res = await server.call_tool(
            "get_media_url",
            {"job_id": job_id, "wait_seconds": 5.0},
        )
        audio_url = res.structured_content["url"]
        assert audio_url == f"http://localhost:18001/media/audio/{job_id}.wav"
        assert (audio_dir / f"{job_id}.wav").read_bytes() == b"RIFFfakewav"

    async def run_with_jobs() -> None:
        async with store.jobs.running():
            await run()

    asyncio.run(run_with_jobs())


def test_image_generation_and_inline_preview(tmp_path: pathlib.Path) -> None:
    server = mcpserver.MCPServer("test-image")
    image_dir = tmp_path / "images"
    image_dir.mkdir()
    png_b64 = base64.b64encode(_make_png()).decode("ascii")

    def fake_generate(
        **kwargs: object,
    ) -> asyncio.Future[types.SimpleNamespace]:
        assert "cat" in str(kwargs["prompt"])
        return _resolved(
            types.SimpleNamespace(
                data=[types.SimpleNamespace(b64_json=png_b64)],
            ),
        )

    store = media.MediaStore(
        allowed_hosts=frozenset({"localhost"}),
        public_url="",
        media_dir=tmp_path,
    )
    image_client = types.SimpleNamespace(
        images=types.SimpleNamespace(generate=fake_generate),
    )
    for tool in (
        *image.build_tools(
            image_client,
            types.SimpleNamespace(),
            store,
            default_prompts=("masterpiece", "blurry"),
        ),
        *media.build_tools(store),
    ):
        server.add_tool(tool)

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

    async def run_with_jobs() -> None:
        async with store.jobs.running():
            await run()

    asyncio.run(run_with_jobs())


def test_audio_async_transcription_and_translation(
    tmp_path: pathlib.Path,
) -> None:
    server = mcpserver.MCPServer("test-whisper")
    audio_dir = tmp_path / "audio"
    audio_dir.mkdir()
    sample_id = "0123456789abcdef0123456789abcdef"
    (audio_dir / f"{sample_id}.wav").write_bytes(b"RIFFfakewav")

    def fake_transcribe(
        **kwargs: object,
    ) -> asyncio.Future[types.SimpleNamespace]:
        assert kwargs["model"] == "whisper"
        return _resolved(types.SimpleNamespace(text="hello world"))

    def fake_translate(
        **kwargs: object,
    ) -> asyncio.Future[types.SimpleNamespace]:
        assert kwargs["model"] == "whisper"
        return _resolved(types.SimpleNamespace(text="translated text"))

    gateway_client = types.SimpleNamespace(
        audio=types.SimpleNamespace(
            transcriptions=types.SimpleNamespace(create=fake_transcribe),
            translations=types.SimpleNamespace(create=fake_translate),
        ),
    )
    store = media.MediaStore(
        allowed_hosts=frozenset({"localhost"}),
        public_url="http://localhost:18001",
        media_dir=tmp_path,
    )
    for tool in audio.build_tools(
        gateway_client,
        store,
        types.SimpleNamespace(),
        transcribe_model="whisper",
    ):
        server.add_tool(tool)

    async def run() -> None:
        async with store.jobs.running():
            t_job = await server.call_tool(
                "start_audio_transcription",
                {"audio_url": sample_id},
            )
            t_res = await server.call_tool(
                "get_transcription_result",
                {
                    "job_id": t_job.structured_content["job_id"],
                    "wait_seconds": 5.0,
                },
            )
            assert t_res.structured_content["status"] == "completed"
            assert t_res.structured_content["text"] == "hello world"

            tr_job = await server.call_tool(
                "start_audio_translation",
                {"audio_url": sample_id},
            )
            tr_res = await server.call_tool(
                "get_transcription_result",
                {
                    "job_id": tr_job.structured_content["job_id"],
                    "wait_seconds": 5.0,
                },
            )
            assert tr_res.structured_content["status"] == "completed"
            assert tr_res.structured_content["text"] == "translated text"

    asyncio.run(run())
