# SPDX-License-Identifier: Beerware
"""Unit tests for web, audio, and image MCP tools."""

import asyncio
import base64
from collections.abc import Callable
import io
import json
import pathlib
from typing import Any
import wave

import httpx
import httpx2
from mcp import types as mcp_types
from mcp.server import mcpserver
import openai
from PIL import Image as PilImage
import pytest

from mcp_server import audio
from mcp_server import clock
from mcp_server import media
from mcp_server import speech
from mcp_server import web
from mcp_server.image import tools as image_tools


def _make_wav_bytes(duration_seconds: float, sample_rate: int = 8000) -> bytes:
    buf = io.BytesIO()
    frames = int(duration_seconds * sample_rate)
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * frames)
    return buf.getvalue()


def _resolved[T](value: T) -> asyncio.Future[T]:
    future: asyncio.Future[T] = asyncio.get_running_loop().create_future()
    future.set_result(value)
    return future


def _gateway_client(
    handler: Callable[[httpx2.Request], httpx2.Response],
) -> openai.AsyncOpenAI:
    return openai.AsyncOpenAI(
        api_key="test",
        base_url="http://gateway.invalid/v1",
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)),
    )


async def _call_structured(
    server: mcpserver.MCPServer[object],
    name: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    result = await server.call_tool(name, arguments)
    assert isinstance(result, mcp_types.CallToolResult)
    assert result.structured_content is not None
    return result.structured_content


async def _call_first_content(
    server: mcpserver.MCPServer[object],
    name: str,
    arguments: dict[str, Any],
) -> mcp_types.ContentBlock:
    result = await server.call_tool(name, arguments)
    assert isinstance(result, mcp_types.CallToolResult)
    return result.content[0]


async def _call_text(
    server: mcpserver.MCPServer[object],
    name: str,
    arguments: dict[str, Any],
) -> str:
    first = await _call_first_content(server, name, arguments)
    assert isinstance(first, mcp_types.TextContent)
    return first.text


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

    def search(request: httpx.Request) -> httpx.Response:
        url = request.url
        assert url.copy_with(query=None) == "http://searxng.invalid/search"
        assert url.params["q"] == "homelab"
        return httpx.Response(
            200,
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

    http_client = httpx.AsyncClient(transport=httpx.MockTransport(search))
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
        now_res = await _call_structured(
            server,
            "get_current_time",
            {"timezone": "Asia/Seoul"},
        )
        assert now_res["timezone"] == "Asia/Seoul"

        text = await _call_text(
            server,
            "fetch_web",
            {"url": "https://example.com"},
        )
        assert "Hello" in text
        assert "World" in text
        assert "<script>" not in text

        searched = await _call_structured(
            server,
            "search_web",
            {"query": "homelab"},
        )
        results = searched["result"]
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

    def embed(request: httpx2.Request) -> httpx2.Response:
        assert request.url.path == "/v1/embeddings"
        text = str(json.loads(request.content)["input"]).lower()
        vec = [1.0, 0.0] if "auth" in text or "token" in text else [0.0, 1.0]
        return httpx2.Response(
            200,
            json={"data": [{"embedding": vec, "index": 0}]},
        )

    for tool in web.build_tools(
        httpx.AsyncClient(),
        search_base_url="http://searxng.invalid",
        cache_dir=tmp_path / "web_cache",
        openai_client=_gateway_client(embed),
        embedding_model="embed-test",
    ):
        server.add_tool(tool)
    monkeypatch.setattr(web.net, "fetch_limited", fake_fetch_limited)

    async def run() -> None:
        text = await _call_text(
            server,
            "fetch_web",
            {
                "url": "https://example.com/docs",
                "query": "authentication token",
            },
        )
        assert "## Docs > Auth" in text
        assert "Use Bearer token." in text
        assert "Pricing" not in text

    asyncio.run(run())


def test_audio_generate_speech(tmp_path: pathlib.Path) -> None:
    server = mcpserver.MCPServer("test-audio")
    audio_dir = tmp_path / "audio"
    audio_dir.mkdir()
    voices_dir = tmp_path / "voices"
    voices_dir.mkdir()
    (voices_dir / "alice.wav").write_bytes(b"RIFFalice")
    (voices_dir / "alice.txt").write_text(
        "Hello from Alice.\n",
        encoding="utf-8",
    )
    (voices_dir / "bob.mp3").write_bytes(b"ID3bob")
    fake_wav = _make_wav_bytes(duration_seconds=0.5)

    captured: list[dict[str, Any]] = []

    def synthesize(request: httpx2.Request) -> httpx2.Response:
        assert request.url.path == "/v1/audio/speech"
        captured.append(json.loads(request.content))
        return httpx2.Response(200, content=fake_wav)

    store = media.MediaStore(
        allowed_hosts=frozenset({"localhost"}),
        public_url="http://localhost:18001",
        media_dir=tmp_path,
    )
    for tool in (
        *speech.build_tools(
            _gateway_client(synthesize),
            store,
            speech_model="tts-test",
        ),
        *media.build_tools(store),
    ):
        server.add_tool(tool)

    async def run() -> None:
        listed = await _call_structured(server, "list_speech_voices", {})
        assert listed == {"voices": ["alice", "bob"]}

        started = await _call_structured(
            server,
            "start_speech_generation",
            {"text": "hello", "voice": "alice", "language": "ko"},
        )
        job_id = started["job_id"]
        res = await _call_structured(
            server,
            "get_job_result",
            {"job_id": job_id},
        )
        assert res["url"] == f"http://localhost:18001/media/audio/{job_id}.wav"
        assert (audio_dir / f"{job_id}.wav").read_bytes() == fake_wav
        assert captured[0]["input"] == "hello"
        assert captured[0]["lang"] == "ko"
        assert base64.b64decode(captured[0]["speaker_ref_b64"]) == b"RIFFalice"
        assert captured[0]["speaker_ref_text"] == "Hello from Alice."

    async def run_with_jobs() -> None:
        async with store.jobs.running():
            await run()

    asyncio.run(run_with_jobs())


def test_speech_generation_chains_previous_reference(
    tmp_path: pathlib.Path,
) -> None:
    server = mcpserver.MCPServer("test-speech-chunks")
    audio_dir = tmp_path / "audio"
    audio_dir.mkdir()
    chunk_wavs = [
        _make_wav_bytes(duration_seconds=0.5),
        _make_wav_bytes(duration_seconds=0.4),
        _make_wav_bytes(duration_seconds=0.3),
    ]
    captured: list[dict[str, Any]] = []

    def synthesize(request: httpx2.Request) -> httpx2.Response:
        assert request.url.path == "/v1/audio/speech"
        idx = len(captured)
        captured.append(json.loads(request.content))
        return httpx2.Response(200, content=chunk_wavs[idx])

    store = media.MediaStore(
        allowed_hosts=frozenset({"localhost"}),
        public_url="http://localhost:18001",
        media_dir=tmp_path,
    )
    for tool in (
        *speech.build_tools(
            _gateway_client(synthesize),
            store,
            speech_model="tts-test",
        ),
        *media.build_tools(store),
    ):
        server.add_tool(tool)

    first = "First chunk sentence is long enough to stay alone."
    second = "Second chunk sentence stays distinct from the first."
    third = "Third chunk sentence completes the narration test."

    async def run() -> None:
        async with store.jobs.running():
            started = await _call_structured(
                server,
                "start_speech_generation",
                {
                    "text": f"{first} {second}\n\n{third}",
                    "voice": "custom",
                    "options": {
                        "sentence_gap_seconds": 0.2,
                        "paragraph_gap_seconds": 0.6,
                    },
                },
            )
            res = await _call_structured(
                server,
                "get_job_result",
                {"job_id": started["job_id"]},
            )
        assert res["status"] == "completed"
        output_wav = audio_dir / f"{started['job_id']}.wav"
        assert output_wav.is_file()
        with wave.open(str(output_wav), "rb") as wf:
            duration = wf.getnframes() / wf.getframerate()
        assert duration == pytest.approx(0.5 + 0.4 + 0.3 + 0.2 + 0.6, abs=0.02)
        assert "speaker_ref_b64" not in captured[0]
        assert captured[0]["voice"] == "custom"
        assert (
            base64.b64decode(captured[1]["speaker_ref_b64"]) == (chunk_wavs[0])
        )
        assert captured[1]["speaker_ref_text"] == first
        assert captured[1]["voice"] == "default"
        assert (
            base64.b64decode(captured[2]["speaker_ref_b64"]) == (chunk_wavs[1])
        )
        assert captured[2]["speaker_ref_text"] == second
        assert captured[2]["voice"] == "default"

    asyncio.run(run())


def test_image_generation_and_inline_preview(tmp_path: pathlib.Path) -> None:
    server = mcpserver.MCPServer("test-image")
    image_dir = tmp_path / "images"
    image_dir.mkdir()
    png_b64 = base64.b64encode(_make_png()).decode("ascii")

    def generate(request: httpx2.Request) -> httpx2.Response:
        assert request.url.path == "/v1/images/generations"
        payload = json.loads(request.content)
        assert payload["model"] == "sd"
        assert "cat" in payload["prompt"]
        assert "<sd_cpp_extra_args>" not in payload["prompt"]
        return httpx2.Response(200, json={"data": [{"b64_json": png_b64}]})

    store = media.MediaStore(
        allowed_hosts=frozenset({"localhost"}),
        public_url="",
        media_dir=tmp_path,
    )
    for tool in (
        *image_tools.build_tools(
            _gateway_client(generate),
            httpx.AsyncClient(),
            store,
            model="sd",
            default_prompts=("masterpiece", ""),
        ),
        *media.build_tools(store),
    ):
        server.add_tool(tool)

    async def run() -> None:
        started = await _call_structured(
            server,
            "start_image_generation",
            {"prompt": "cat"},
        )
        job_id = started["job_id"]
        preview = await _call_first_content(
            server,
            "get_media",
            {"media_id": job_id},
        )
        assert isinstance(preview, mcp_types.ImageContent)
        assert preview.mime_type == "image/png"
        assert (image_dir / f"{job_id}.png").is_file()

    async def run_with_jobs() -> None:
        async with store.jobs.running():
            await run()

    asyncio.run(run_with_jobs())


def test_image_generation_reports_progress_and_remaining_seconds(
    tmp_path: pathlib.Path,
) -> None:
    server = mcpserver.MCPServer("test-image-progress")
    image_dir = tmp_path / "images"
    image_dir.mkdir()
    png_b64 = base64.b64encode(_make_png()).decode("ascii")
    progress_calls = 0
    release = asyncio.Event()

    async def generate(request: httpx2.Request) -> httpx2.Response:
        assert request.url.path == "/v1/images/generations"
        await release.wait()
        return httpx2.Response(200, json={"data": [{"b64_json": png_b64}]})

    def progress(request: httpx.Request) -> httpx.Response:
        nonlocal progress_calls
        progress_calls += 1
        assert request.url.path == "/sdapi/v1/progress"
        assert request.url.params["skip_current_image"] == "true"
        if progress_calls == 1:
            return httpx.Response(
                200,
                json={"progress": 0.5, "eta_relative": 0},
            )
        if progress_calls == 2:
            return httpx.Response(
                200,
                json={"progress": 0.75, "eta_relative": 12.34},
            )
        return httpx.Response(
            200,
            json={"progress": 1.0, "eta_relative": 0},
        )

    store = media.MediaStore(
        allowed_hosts=frozenset({"localhost"}),
        public_url="",
        media_dir=tmp_path,
    )
    http_client = httpx.AsyncClient(transport=httpx.MockTransport(progress))
    gateway = openai.AsyncClient(
        api_key="test-key",
        base_url="http://localhost/v1",
        http_client=httpx2.AsyncClient(
            transport=httpx2.MockTransport(generate),
        ),
    )
    for tool in (
        *image_tools.build_tools(
            gateway,
            http_client,
            store,
            model="sd",
        ),
        *media.build_tools(store),
    ):
        server.add_tool(tool)

    async def run() -> None:
        async with store.jobs.running():
            started = await _call_structured(
                server,
                "start_image_generation",
                {"prompt": "cat"},
            )
            job_id = started["job_id"]
            await asyncio.sleep(0.05)

            fallback = await _call_structured(
                server,
                "get_job_result",
                {"job_id": job_id, "wait_seconds": 0},
            )
            assert fallback["status"] == "processing"
            assert fallback["progress"] == pytest.approx(0.5)
            assert fallback["estimated_remaining_seconds"] is not None
            assert fallback["estimated_remaining_seconds"] >= 0.0

            backend_eta = await _call_structured(
                server,
                "get_job_result",
                {"job_id": job_id, "wait_seconds": 0},
            )
            assert backend_eta["status"] == "processing"
            assert backend_eta["progress"] == pytest.approx(0.75)
            assert backend_eta["estimated_remaining_seconds"] == pytest.approx(
                12.3,
            )

            finalizing = await _call_structured(
                server,
                "get_job_result",
                {"job_id": job_id, "wait_seconds": 0},
            )
            assert finalizing["status"] == "processing"
            assert finalizing["progress"] < 1.0
            assert finalizing["estimated_remaining_seconds"] is None

            release.set()
            done = await _call_structured(
                server,
                "get_job_result",
                {"job_id": job_id, "wait_seconds": 5},
            )
            assert done["status"] == "completed"
            assert done["progress"] is None
            assert done["estimated_remaining_seconds"] is None

    asyncio.run(run())


def test_audio_async_transcription_and_translation(
    tmp_path: pathlib.Path,
) -> None:
    server = mcpserver.MCPServer("test-whisper")
    audio_dir = tmp_path / "audio"
    audio_dir.mkdir()
    sample_id = "0123456789abcdef0123456789abcdef"
    (audio_dir / f"{sample_id}.wav").write_bytes(b"RIFFfakewav")

    def transcribe(request: httpx2.Request) -> httpx2.Response:
        assert request.url.path == "/v1/audio/transcriptions"
        assert b'name="model"\r\n\r\nwhisper\r\n' in request.content
        translate = b'name="translate"\r\n\r\ntrue\r\n' in request.content
        text = "translated text" if translate else "hello world"
        return httpx2.Response(200, json={"text": text})

    store = media.MediaStore(
        allowed_hosts=frozenset({"localhost"}),
        public_url="http://localhost:18001",
        media_dir=tmp_path,
    )
    for tool in (
        *audio.build_tools(
            _gateway_client(transcribe),
            store,
            httpx.AsyncClient(),
            transcribe_model="whisper",
        ),
        *media.build_tools(store),
    ):
        server.add_tool(tool)

    async def run() -> None:
        async with store.jobs.running():
            t_job = await _call_structured(
                server,
                "start_audio_transcription",
                {"audio": sample_id},
            )
            t_res = await _call_structured(
                server,
                "get_job_result",
                {"job_id": t_job["job_id"]},
            )
            assert t_res["status"] == "completed"
            assert t_res["text"] == "hello world"

            tr_res = await _call_structured(
                server,
                "start_audio_translation",
                {"audio": sample_id, "wait_seconds": 10.0},
            )
            assert tr_res["status"] == "completed"
            assert tr_res["text"] == "translated text"

    asyncio.run(run())


def test_audio_verbose_json_preserves_word_timestamps(
    tmp_path: pathlib.Path,
) -> None:
    server = mcpserver.MCPServer("test-whisper-verbose")
    audio_dir = tmp_path / "audio"
    audio_dir.mkdir()
    sample_id = "0123456789abcdef0123456789abcdef"
    (audio_dir / f"{sample_id}.wav").write_bytes(b"RIFFfakewav")
    payload = {
        "task": "transcribe",
        "language": "korean",
        "duration": 1.0,
        "text": " 안녕하세요\n",
        "segments": [
            {
                "id": 0,
                "text": " 안녕하세요",
                "start": 0.0,
                "end": 1.0,
                "tokens": [2411],
                "words": [
                    {
                        "word": " 안녕하세요",
                        "start": 0.0,
                        "end": 0.99,
                        "t_dtw": -1,
                        "probability": 0.95,
                    },
                ],
                "temperature": 0.0,
                "avg_logprob": -0.2,
                "no_speech_prob": 0.01,
            },
        ],
        "detected_language": "korean",
        "detected_language_probability": 0.98,
        "language_probabilities": {"ko": 0.98, "en": 0.02},
    }

    def transcribe(request: httpx2.Request) -> httpx2.Response:
        assert request.url.path == "/v1/audio/transcriptions"
        assert b'name="response_format"\r\n\r\nverbose_json\r\n' in (
            request.content
        )
        assert b"token_timestamps" not in request.content
        assert b"timestamp_granularities" not in request.content
        return httpx2.Response(200, json=payload)

    store = media.MediaStore(
        allowed_hosts=frozenset({"localhost"}),
        public_url="http://localhost:18001",
        media_dir=tmp_path,
    )
    for tool in (
        *audio.build_tools(
            _gateway_client(transcribe),
            store,
            httpx.AsyncClient(),
            transcribe_model="whisper",
        ),
        *media.build_tools(store),
    ):
        server.add_tool(tool)

    async def run() -> None:
        async with store.jobs.running():
            res = await _call_structured(
                server,
                "start_audio_transcription",
                {
                    "audio": sample_id,
                    "response_format": "verbose_json",
                    "wait_seconds": 10.0,
                },
            )
            assert res["status"] == "completed"
            assert "안녕하세요" in res["text"]
            parsed = json.loads(res["text"])
            assert parsed["duration"] == pytest.approx(1.0)
            assert parsed["detected_language"] == "korean"
            assert parsed["segments"][0]["words"][0] == {
                "word": " 안녕하세요",
                "start": 0.0,
                "end": 0.99,
                "t_dtw": -1,
                "probability": 0.95,
            }

    asyncio.run(run())


def test_image_edit_with_strength(tmp_path: pathlib.Path) -> None:
    server = mcpserver.MCPServer("test-image-edit")
    image_dir = tmp_path / "images"
    image_dir.mkdir()
    src_id = "0123456789abcdef0123456789abcdef"
    source_png = _make_png()
    (image_dir / f"{src_id}.png").write_bytes(source_png)
    png_b64 = base64.b64encode(source_png).decode("ascii")
    captured_sdapi: list[dict[str, Any]] = []
    status_code = 200

    def edit_openai(request: httpx2.Request) -> httpx2.Response:
        assert request.url.path == "/v1/images/edits"
        assert b"<sd_cpp_extra_args>" not in request.content
        return httpx2.Response(200, json={"data": [{"b64_json": png_b64}]})

    def edit_sdapi(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/sdapi/v1/img2img"
        captured_sdapi.append(json.loads(request.content))
        if status_code != 200:
            return httpx.Response(status_code, json={"detail": "Not Found"})
        return httpx.Response(200, json={"images": [png_b64]})

    store = media.MediaStore(
        allowed_hosts=frozenset({"localhost"}),
        public_url="http://localhost:18001",
        media_dir=tmp_path,
    )
    http_client = httpx.AsyncClient(transport=httpx.MockTransport(edit_sdapi))
    for tool in (
        *image_tools.build_tools(
            _gateway_client(edit_openai),
            http_client,
            store,
            model="sd",
        ),
        *media.build_tools(store),
    ):
        server.add_tool(tool)

    async def run() -> None:
        nonlocal status_code
        try:
            async with store.jobs.running():
                plain = await _call_structured(
                    server,
                    "start_image_edit",
                    {
                        "prompt": "brighter lighting",
                        "image": src_id,
                        "wait_seconds": 10.0,
                    },
                )
                assert plain["status"] == "completed"
                assert plain["url"].endswith(f"/{plain['job_id']}.png")
                assert not captured_sdapi

                res = await _call_structured(
                    server,
                    "start_image_edit",
                    {
                        "prompt": "add sunglasses",
                        "image": src_id,
                        "negative_prompt": "blurry",
                        "seed": 12,
                        "strength": 0.6,
                        "wait_seconds": 10.0,
                    },
                )
                assert res["status"] == "completed"
                assert res["url"].endswith(f"/{res['job_id']}.png")
                assert captured_sdapi[0]["init_images"] == [png_b64]
                assert captured_sdapi[0]["denoising_strength"] == pytest.approx(
                    0.6,
                )
                assert captured_sdapi[0]["negative_prompt"] == "blurry"
                assert captured_sdapi[0]["seed"] == 12

                masked = await _call_structured(
                    server,
                    "start_image_edit",
                    {
                        "prompt": "sunny beach background",
                        "image": src_id,
                        "mask": src_id,
                        "invert_mask": True,
                        "wait_seconds": 10.0,
                    },
                )
                assert masked["status"] == "completed"
                assert captured_sdapi[1]["init_images"] == [png_b64]
                assert captured_sdapi[1]["mask"] == png_b64
                assert captured_sdapi[1]["inpainting_mask_invert"] == 1

                status_code = 404
                failed = await _call_structured(
                    server,
                    "start_image_edit",
                    {
                        "prompt": "add hat",
                        "image": src_id,
                        "strength": 0.5,
                        "wait_seconds": 10.0,
                    },
                )
                assert failed["status"] == "failed"
                assert (
                    "Backend does not support sdapi image extensions."
                    in failed["error"]
                )
        finally:
            await http_client.aclose()

    asyncio.run(run())


def test_image_generation_sdapi_extensions_and_fail_loud(
    tmp_path: pathlib.Path,
) -> None:
    image_dir = tmp_path / "images"
    image_dir.mkdir()
    png_b64 = base64.b64encode(_make_png()).decode("ascii")
    captured: list[dict[str, Any]] = []
    status_code = 200

    def sdapi(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/sdapi/v1/txt2img"
        captured.append(json.loads(request.content))
        if status_code != 200:
            return httpx.Response(status_code, json={"detail": "Not Found"})
        return httpx.Response(200, json={"images": [png_b64]})

    def fail_openai(request: httpx2.Request) -> httpx2.Response:
        msg = f"Unexpected OpenAI call: {request.url.path}"
        raise AssertionError(msg)

    store = media.MediaStore(
        allowed_hosts=frozenset({"localhost"}),
        public_url="http://localhost:18001",
        media_dir=tmp_path,
    )
    http_client = httpx.AsyncClient(transport=httpx.MockTransport(sdapi))
    server = mcpserver.MCPServer("test-image-sdapi")
    for tool in (
        *image_tools.build_tools(
            _gateway_client(fail_openai),
            http_client,
            store,
            model="sd",
            default_prompts=("masterpiece", "blurry"),
        ),
        *media.build_tools(store),
    ):
        server.add_tool(tool)

    async def run() -> None:
        nonlocal status_code
        try:
            async with store.jobs.running():
                res = await _call_structured(
                    server,
                    "start_image_generation",
                    {
                        "prompt": "cat",
                        "negative_prompt": "lowres",
                        "seed": 42,
                        "loras": [{"name": "style", "weight": 0.8}],
                        "wait_seconds": 10.0,
                    },
                )
                assert res["status"] == "completed"
                assert (image_dir / f"{res['job_id']}.png").is_file()
                assert captured[0]["enable_hr"] is False
                assert "lowres" in captured[0]["negative_prompt"]
                assert "blurry" in captured[0]["negative_prompt"]
                assert "<lora:style:0.8>" in captured[0]["prompt"]
                assert captured[0]["seed"] == 42

                status_code = 404
                failed = await _call_structured(
                    server,
                    "start_image_generation",
                    {
                        "prompt": "dog",
                        "seed": 7,
                        "wait_seconds": 10.0,
                    },
                )
                assert failed["status"] == "failed"
                assert (
                    "Backend does not support sdapi image extensions."
                    in failed["error"]
                )
        finally:
            await http_client.aclose()

    asyncio.run(run())


def test_start_mix_audio_ducking_and_plain(tmp_path: pathlib.Path) -> None:
    server = mcpserver.MCPServer("test-mix-audio")
    audio_dir = tmp_path / "audio"
    audio_dir.mkdir()
    narr_id = "0123456789abcdef0123456789abcdef"
    background_music_id = "fedcba9876543210fedcba9876543210"
    narr_path = audio_dir / f"{narr_id}.wav"
    background_music_path = audio_dir / f"{background_music_id}.wav"

    store = media.MediaStore(
        allowed_hosts=frozenset({"localhost"}),
        public_url="http://localhost:18001",
        media_dir=tmp_path,
    )
    http_client = httpx.AsyncClient()
    for tool in (
        *audio.build_concat_tools(store, http_client),
        *media.build_tools(store),
    ):
        server.add_tool(tool)

    async def run() -> None:
        try:
            await media.run_process(
                "ffmpeg",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:duration=1.0",
                str(narr_path),
            )
            await media.run_process(
                "ffmpeg",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=220:duration=0.4",
                str(background_music_path),
            )
            async with store.jobs.running():
                ducked = await _call_structured(
                    server,
                    "start_mix_audio",
                    {
                        "narration": narr_id,
                        "background_music": background_music_id,
                        "wait_seconds": 10.0,
                    },
                )
                assert ducked["status"] == "completed"
                out_path = audio_dir / f"{ducked['job_id']}.wav"
                assert out_path.is_file()
                dur_out = await media.run_process(
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "default=noprint_wrappers=1:nokey=1",
                    str(out_path),
                )
                assert float(dur_out.decode().strip()) == pytest.approx(
                    1.0,
                    abs=0.05,
                )

                plain = await _call_structured(
                    server,
                    "start_mix_audio",
                    {
                        "narration": narr_id,
                        "background_music": background_music_id,
                        "options": {
                            "background_music_volume": 0.2,
                            "ducking": False,
                            "fade_out_seconds": 0.0,
                        },
                        "wait_seconds": 10.0,
                    },
                )
                assert plain["status"] == "completed"
                assert (audio_dir / f"{plain['job_id']}.wav").is_file()
        finally:
            await http_client.aclose()

    asyncio.run(run())


def test_list_background_music_tracks_and_mix_preset(
    tmp_path: pathlib.Path,
) -> None:
    store = media.MediaStore(
        media_dir=tmp_path,
        public_url="https://mcp.example.test",
        allowed_hosts=frozenset({"mcp.example.test"}),
    )
    audio_dir = tmp_path / "audio"
    audio_dir.mkdir()
    background_music_dir = tmp_path / "background_music"
    background_music_dir.mkdir()
    narr_id = "0123456789abcdef0123456789abcdef"
    secret_file = tmp_path / "secret.wav"
    server = mcpserver.MCPServer("test-background_music")

    async def run() -> None:
        await media.run_process(
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=0.6",
            str(audio_dir / f"{narr_id}.wav"),
        )
        await media.run_process(
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=220:duration=0.4",
            str(background_music_dir / "upbeat.wav"),
        )
        await media.run_process(
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=330:duration=0.4",
            str(secret_file),
        )
        (background_music_dir / "ATTRIBUTION.md").write_text(
            "notes\n",
            encoding="utf-8",
        )
        (background_music_dir / "bad name.wav").write_bytes(b"ignored")

        http_client = httpx.AsyncClient()
        try:
            for tool_fn in audio.build_concat_tools(
                store,
                http_client,
                background_music_dir=background_music_dir,
            ):
                server.add_tool(tool_fn)
            async with store.jobs.running():
                listed = await _call_structured(
                    server,
                    "list_background_music_tracks",
                    {},
                )
                assert listed == {"tracks": ["upbeat"]}

                mixed = await _call_structured(
                    server,
                    "start_mix_audio",
                    {
                        "narration": narr_id,
                        "background_music": "upbeat",
                        "wait_seconds": 10.0,
                    },
                )
                assert mixed["status"] == "completed"
                assert (audio_dir / f"{mixed['job_id']}.wav").is_file()

                traversal = await _call_structured(
                    server,
                    "start_mix_audio",
                    {
                        "narration": narr_id,
                        "background_music": "../secret",
                        "wait_seconds": 10.0,
                    },
                )
                assert traversal["status"] == "failed"
        finally:
            await http_client.aclose()

    asyncio.run(run())
