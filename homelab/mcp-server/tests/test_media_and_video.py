# SPDX-License-Identifier: MIT
"""Tests for unified media serving, local URL reuse, and video generation."""

import asyncio
import io
from itertools import starmap
import math
import pathlib
import struct
import types
import uuid
import wave

import httpx
from mcp.server import mcpserver
from PIL import Image as PilImage
import pytest
from starlette import testclient

from mcp_server import app
from mcp_server import audio
from mcp_server import media
from mcp_server import video


def _make_png(color: tuple[int, int, int]) -> bytes:
    buf = io.BytesIO()
    PilImage.new("RGB", (64, 64), color).save(buf, format="PNG")
    return buf.getvalue()


def _make_wav(seconds: float = 0.4, sample_rate: int = 8000) -> bytes:
    buf = io.BytesIO()
    frames = int(seconds * sample_rate)
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        samples = [
            int(8000 * math.sin(2 * math.pi * 440 * i / sample_rate))
            for i in range(frames)
        ]
        wav.writeframes(struct.pack(f"<{frames}h", *samples))
    return buf.getvalue()


def _peak(path: pathlib.Path, start: float, end: float) -> int:
    with wave.open(str(path), "rb") as wav:
        assert wav.getsampwidth() == 2
        rate = wav.getframerate()
        wav.setpos(int(start * rate))
        frames = wav.readframes(int((end - start) * rate))
    return max(starmap(abs, struct.iter_unpack("<h", frames)))


@pytest.fixture
def media_store(tmp_path: pathlib.Path) -> media.MediaStore:
    for kind in media.MEDIA_TYPES:
        (tmp_path / kind).mkdir()
    return media.MediaStore(
        allowed_hosts=frozenset({"localhost", "127.0.0.1", "mcp-server"}),
        public_url="",
        media_dir=tmp_path,
    )


def test_serves_media_kinds_and_rejects_invalid(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    image_dir = tmp_path / "images"
    audio_dir = tmp_path / "audio"
    video_dir = tmp_path / "videos"
    image_dir.mkdir()
    audio_dir.mkdir()
    video_dir.mkdir()
    monkeypatch.setenv("MCP_GATEWAY_BASE_URL", "http://llm.invalid/v1")
    monkeypatch.setenv("MCP_GATEWAY_API_KEY", "test")
    monkeypatch.setenv("MCP_MEDIA_DIR", str(tmp_path))
    monkeypatch.setenv("MCP_ENABLE_SPEECH", "0")
    monkeypatch.setenv("MCP_ENABLE_MEMORY", "0")

    image_id = uuid.uuid4().hex
    audio_id = uuid.uuid4().hex
    video_id = uuid.uuid4().hex
    (image_dir / f"{image_id}.png").write_bytes(_make_png((255, 0, 0)))
    (audio_dir / f"{audio_id}.wav").write_bytes(_make_wav())
    (video_dir / f"{video_id}.mp4").write_bytes(b"mp4bytes")

    mcp = app.create_mcp()
    with testclient.TestClient(mcp.streamable_http_app()) as client:
        img = client.get(f"/media/images/{image_id}.png")
        aud = client.get(f"/media/audio/{audio_id}.wav")
        vid = client.get(f"/media/videos/{video_id}.mp4")
        bad_kind = client.get(f"/media/other/{image_id}.png")
        bad_ext = client.get(f"/media/images/{image_id}.jpg")
        missing = client.get(f"/media/images/{'0' * 32}.png")

    assert img.status_code == 200
    assert img.headers["content-type"].startswith("image/png")
    assert aud.status_code == 200
    assert aud.headers["content-type"].startswith("audio/wav")
    assert vid.status_code == 200
    assert vid.headers["content-type"].startswith("video/mp4")
    assert bad_kind.status_code == 404
    assert bad_ext.status_code == 404
    assert missing.status_code == 404


def test_fetch_media_reads_local_urls_and_blocks_ssrf(
    media_store: media.MediaStore,
) -> None:
    image_id = uuid.uuid4().hex
    audio_id = uuid.uuid4().hex
    png_bytes = _make_png((0, 255, 0))
    wav_bytes = _make_wav()
    (media_store.media_dir / "images" / f"{image_id}.png").write_bytes(
        png_bytes,
    )
    (media_store.media_dir / "audio" / f"{audio_id}.wav").write_bytes(wav_bytes)
    client = httpx.AsyncClient()

    async def run() -> None:
        try:
            by_id, _, _ = await media.fetch_media(
                media_store,
                client,
                media.MediaRequest(
                    source=image_id,
                    expected_kind="images",
                    max_bytes=1024 * 1024,
                ),
            )
            assert by_id == png_bytes

            by_local_url, _, _ = await media.fetch_media(
                media_store,
                client,
                media.MediaRequest(
                    source=f"http://localhost:18001/media/images/{image_id}.png",
                    expected_kind="images",
                    max_bytes=1024 * 1024,
                ),
            )
            assert by_local_url == png_bytes

            by_internal_url, _, _ = await media.fetch_media(
                media_store,
                client,
                media.MediaRequest(
                    source=f"http://mcp-server:8000/media/audio/{audio_id}.wav",
                    expected_kind="audio",
                    max_bytes=1024 * 1024,
                ),
            )
            assert by_internal_url == wav_bytes

            by_relative_url, _, _ = await media.fetch_media(
                media_store,
                client,
                media.MediaRequest(
                    source=f"/media/images/{image_id}.png",
                    expected_kind="images",
                    max_bytes=1024 * 1024,
                ),
            )
            assert by_relative_url == png_bytes

            with pytest.raises(ValueError, match="non-public IP"):
                await media.fetch_media(
                    media_store,
                    client,
                    media.MediaRequest(
                        source="http://127.0.0.1:9999/secret",
                        expected_kind="images",
                        max_bytes=1024 * 1024,
                    ),
                )
        finally:
            await client.aclose()

    asyncio.run(run())


def test_atomic_video_pipeline_end_to_end(
    media_store: media.MediaStore,
) -> None:
    img1 = uuid.uuid4().hex
    img2 = uuid.uuid4().hex
    aud = uuid.uuid4().hex
    aud2 = uuid.uuid4().hex
    (media_store.media_dir / "images" / f"{img1}.png").write_bytes(
        _make_png((255, 0, 0)),
    )
    (media_store.media_dir / "images" / f"{img2}.png").write_bytes(
        _make_png((0, 0, 255)),
    )
    (media_store.media_dir / "audio" / f"{aud}.wav").write_bytes(_make_wav(0.6))
    (media_store.media_dir / "audio" / f"{aud2}.wav").write_bytes(
        _make_wav(0.3, sample_rate=16000),
    )

    mcp = mcpserver.MCPServer("test-video")
    client = httpx.AsyncClient()
    for tool in (
        *audio.build_tools(types.SimpleNamespace(), media_store, client),
        *video.build_tools(media_store, client),
        *media.build_tools(media_store),
    ):
        mcp.add_tool(tool)

    async def _wait_video(cid: str) -> None:
        st = await mcp.call_tool(
            "get_media_url",
            {"job_id": cid},
        )
        assert st.structured_content["status"] == "completed"
        assert st.structured_content["url"] == f"/media/videos/{cid}.mp4"

    async def run() -> None:
        probed_audio = await mcp.call_tool(
            "probe_media",
            {"source": f"http://mcp-server:8000/media/audio/{aud}.wav"},
        )
        assert probed_audio.structured_content["has_audio"] is True
        assert probed_audio.structured_content["has_video"] is False
        assert probed_audio.structured_content["duration"] == pytest.approx(
            0.6,
            abs=0.05,
        )

        clip1 = (
            await mcp.call_tool(
                "start_image_to_video",
                {
                    "image": img1,
                    "options": {
                        "duration": 0.4,
                        "width": 320,
                        "height": 240,
                        "fps": 12,
                        "fit": "contain",
                        "background_color": "#112233",
                    },
                },
            )
        ).structured_content["job_id"]
        clip2 = (
            await mcp.call_tool(
                "start_image_to_video",
                {
                    "image": f"http://localhost:18001/media/images/{img2}.png",
                    "options": {
                        "duration": 0.4,
                        "fps": 24,
                    },
                },
            )
        ).structured_content["job_id"]

        for cid in (clip1, clip2):
            await _wait_video(cid)

        concat_id = (
            await mcp.call_tool(
                "start_concat_videos",
                {
                    "videos": [clip1, f"/media/videos/{clip2}.mp4"],
                    "transition": "fade",
                    "transition_seconds": 0.1,
                },
            )
        ).structured_content["job_id"]
        await _wait_video(concat_id)

        bad_fade_id = (
            await mcp.call_tool(
                "start_concat_videos",
                {
                    "videos": [clip1, f"/media/videos/{clip2}.mp4"],
                    "transition": "fade",
                    "transition_seconds": 0.3,
                },
            )
        ).structured_content["job_id"]
        bad_fade = await mcp.call_tool(
            "get_media_url",
            {"job_id": bad_fade_id},
        )
        assert bad_fade.structured_content["status"] == "failed"

        aud_concat = await mcp.call_tool(
            "concat_audio",
            {"audio_list": [aud, aud2], "gap_seconds": 0.2},
        )
        joined_audio_url = aud_concat.structured_content["url"]
        assert joined_audio_url.startswith("/media/audio/")
        probed_joined = await mcp.call_tool(
            "probe_media",
            {"source": joined_audio_url},
        )
        assert probed_joined.structured_content["duration"] == pytest.approx(
            1.1,
            abs=0.05,
        )
        joined_path = media_store.media_dir / joined_audio_url.removeprefix(
            "/media/",
        )
        assert _peak(joined_path, 0.65, 0.75) == 0
        assert _peak(joined_path, 0.9, 1.0) > 0

        merged = await mcp.call_tool(
            "merge_video_audio",
            {"video": concat_id, "audio": joined_audio_url},
        )
        video_url = merged.structured_content["url"]
        assert video_url.startswith("/media/videos/")

        probed_final = await mcp.call_tool(
            "probe_media",
            {"source": video_url},
        )
        assert probed_final.structured_content["has_video"] is True
        assert probed_final.structured_content["has_audio"] is True

    async def run_with_jobs() -> None:
        async with media_store.jobs.running():
            await run()

    asyncio.run(run_with_jobs())
