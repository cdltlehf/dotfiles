# SPDX-License-Identifier: Beerware
"""Tests for unified media serving, local URL reuse, and video generation."""

import asyncio
import io
import itertools
import math
import pathlib
import struct
from typing import Any
import uuid
import wave

import httpx
from mcp import types as mcp_types
from mcp.server import mcpserver
from PIL import Image as PilImage
import pytest
from starlette import testclient

from mcp_server import app
from mcp_server import audio
from mcp_server import media
from mcp_server import settings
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
    return max(itertools.starmap(abs, struct.iter_unpack("<h", frames)))


async def _call_structured(
    server: mcpserver.MCPServer[object],
    name: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    result = await server.call_tool(name, arguments)
    assert isinstance(result, mcp_types.CallToolResult)
    assert result.structured_content is not None
    return result.structured_content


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
) -> None:
    image_dir = tmp_path / "images"
    audio_dir = tmp_path / "audio"
    video_dir = tmp_path / "videos"
    image_dir.mkdir()
    audio_dir.mkdir()
    video_dir.mkdir()
    image_id = uuid.uuid4().hex
    audio_id = uuid.uuid4().hex
    video_id = uuid.uuid4().hex
    (image_dir / f"{image_id}.png").write_bytes(_make_png((255, 0, 0)))
    (audio_dir / f"{audio_id}.wav").write_bytes(_make_wav())
    (video_dir / f"{video_id}.mp4").write_bytes(b"mp4bytes")

    mcp = app.create_mcp(settings.Settings(media_dir=tmp_path))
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
                media.FetchMediaArgs(
                    source=image_id,
                    expected_kind="images",
                    max_bytes=1024 * 1024,
                ),
            )
            assert by_id == png_bytes

            by_local_url, _, _ = await media.fetch_media(
                media_store,
                client,
                media.FetchMediaArgs(
                    source=f"http://localhost:18001/media/images/{image_id}.png",
                    expected_kind="images",
                    max_bytes=1024 * 1024,
                ),
            )
            assert by_local_url == png_bytes

            by_internal_url, _, _ = await media.fetch_media(
                media_store,
                client,
                media.FetchMediaArgs(
                    source=f"http://mcp-server:8000/media/audio/{audio_id}.wav",
                    expected_kind="audio",
                    max_bytes=1024 * 1024,
                ),
            )
            assert by_internal_url == wav_bytes

            by_relative_url, _, _ = await media.fetch_media(
                media_store,
                client,
                media.FetchMediaArgs(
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
                    media.FetchMediaArgs(
                        source="http://127.0.0.1:9999/secret",
                        expected_kind="images",
                        max_bytes=1024 * 1024,
                    ),
                )
        finally:
            await client.aclose()

    asyncio.run(run())


def _build_video_mcp(
    media_store: media.MediaStore,
) -> mcpserver.MCPServer[object]:
    mcp = mcpserver.MCPServer("test-video")
    client = httpx.AsyncClient()
    for tool in (
        *audio.build_concat_tools(media_store, client),
        *video.build_tools(media_store, client),
        *media.build_tools(media_store),
    ):
        mcp.add_tool(tool)
    return mcp


def test_probe_media_formats(media_store: media.MediaStore) -> None:
    img1 = uuid.uuid4().hex
    aud = uuid.uuid4().hex
    (media_store.media_dir / "images" / f"{img1}.png").write_bytes(
        _make_png((255, 0, 0)),
    )
    (media_store.media_dir / "audio" / f"{aud}.wav").write_bytes(_make_wav(0.6))
    mcp = _build_video_mcp(media_store)

    async def run() -> None:
        probed_image = await _call_structured(
            mcp,
            "probe_media",
            {"source": img1},
        )
        assert probed_image["has_video"] is True
        assert probed_image["has_audio"] is False
        assert probed_image["duration"] is None
        assert probed_image["width"] == 64
        assert probed_image["height"] == 64

        probed_audio = await _call_structured(
            mcp,
            "probe_media",
            {"source": f"http://mcp-server:8000/media/audio/{aud}.wav"},
        )
        assert probed_audio["has_audio"] is True
        assert probed_audio["has_video"] is False
        assert probed_audio["duration"] == pytest.approx(0.6, abs=0.05)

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

    mcp = _build_video_mcp(media_store)

    async def _wait_video(cid: str) -> None:
        st = await _call_structured(
            mcp,
            "get_job_result",
            {"job_id": cid},
        )
        assert st["status"] == "completed"
        assert st["url"] == f"/media/videos/{cid}.mp4"

    async def run() -> None:
        clip1 = (
            await _call_structured(
                mcp,
                "start_image_to_video",
                {
                    "image": img1,
                    "duration": 0.4,
                    "width": 320,
                    "height": 240,
                    "fps": 12,
                    "fit": "contain",
                    "background_color": "#112233",
                },
            )
        )["job_id"]
        clip2 = (
            await _call_structured(
                mcp,
                "start_image_to_video",
                {
                    "image": f"http://localhost:18001/media/images/{img2}.png",
                    "duration": 0.4,
                    "fps": 24,
                },
            )
        )["job_id"]

        for cid in (clip1, clip2):
            await _wait_video(cid)

        concat_id = (
            await _call_structured(
                mcp,
                "start_concat_videos",
                {
                    "videos": [clip1, f"/media/videos/{clip2}.mp4"],
                    "transition": "fade",
                    "transition_seconds": 0.1,
                },
            )
        )["job_id"]
        await _wait_video(concat_id)

        bad_fade_id = (
            await _call_structured(
                mcp,
                "start_concat_videos",
                {
                    "videos": [clip1, f"/media/videos/{clip2}.mp4"],
                    "transition": "fade",
                    "transition_seconds": 0.3,
                },
            )
        )["job_id"]
        bad_fade = await _call_structured(
            mcp,
            "get_job_result",
            {"job_id": bad_fade_id},
        )
        assert bad_fade["status"] == "failed"

        aud_concat = await _call_structured(
            mcp,
            "start_concat_audio",
            {
                "audios": [aud, aud2],
                "gap_seconds": 0.2,
                "wait_seconds": 10.0,
            },
        )
        assert aud_concat["status"] == "completed"
        joined_audio_url = aud_concat["url"]
        assert joined_audio_url.startswith("/media/audio/")
        probed_joined = await _call_structured(
            mcp,
            "probe_media",
            {"source": joined_audio_url},
        )
        assert probed_joined["duration"] == pytest.approx(
            1.1,
            abs=0.05,
        )
        joined_path = media_store.media_dir / joined_audio_url.removeprefix(
            "/media/",
        )
        assert _peak(joined_path, 0.65, 0.75) == 0
        assert _peak(joined_path, 0.9, 1.0) > 0

        merged = await _call_structured(
            mcp,
            "start_merge_video_audio",
            {
                "video": concat_id,
                "audio": joined_audio_url,
                "wait_seconds": 10.0,
            },
        )
        assert merged["status"] == "completed"
        video_url = merged["url"]
        assert video_url.startswith("/media/videos/")
        fetched_video = await _call_structured(
            mcp,
            "get_media",
            {"media_id": merged["job_id"]},
        )
        assert fetched_video["url"] == video_url

        probed_final = await _call_structured(
            mcp,
            "probe_media",
            {"source": video_url},
        )
        assert probed_final["has_video"] is True
        assert probed_final["has_audio"] is True

    async def run_with_jobs() -> None:
        async with media_store.jobs.running():
            await run()

    asyncio.run(run_with_jobs())


def test_clip_options_rejects_partial_dimensions() -> None:
    with pytest.raises(ValueError, match="width and height"):
        video.ClipOptions(duration=1.0, width=320)


def test_image_to_video_motion_zoom_and_pan(
    media_store: media.MediaStore,
) -> None:
    img_id = uuid.uuid4().hex
    (media_store.media_dir / "images" / f"{img_id}.png").write_bytes(
        _make_png((200, 100, 50)),
    )
    mcp = _build_video_mcp(media_store)

    async def run() -> None:
        async with media_store.jobs.running():
            for motion, fit in (
                (
                    {"end_scale": 1.2, "end_y": 0.3, "easing": "ease_in_out"},
                    "cover",
                ),
                (
                    {
                        "start_scale": 1.15,
                        "end_scale": 1.15,
                        "start_x": 0.0,
                        "end_x": 1.0,
                        "easing": "ease_out",
                    },
                    "contain",
                ),
            ):
                res = await _call_structured(
                    mcp,
                    "start_image_to_video",
                    {
                        "image": img_id,
                        "duration": 0.5,
                        "width": 320,
                        "height": 240,
                        "fps": 12,
                        "fit": fit,
                        "motion": motion,
                        "background_color": "#112233",
                        "wait_seconds": 10.0,
                    },
                )
                assert res["status"] == "completed"
                probed = await _call_structured(
                    mcp,
                    "probe_media",
                    {"source": res["url"]},
                )
                assert probed["has_video"] is True
                assert probed["width"] == 320
                assert probed["height"] == 240
                assert probed["duration"] == pytest.approx(0.5, abs=0.05)

    asyncio.run(run())


def test_create_mcp_registers_concat_audio_without_transcribe_model(
    tmp_path: pathlib.Path,
) -> None:
    mcp = app.create_mcp(
        settings.Settings(media_dir=tmp_path, transcribe_model=""),
    )

    async def list_names() -> dict[str, object]:
        tools = await mcp.list_tools()
        return {t.name: t.output_schema for t in tools}

    schemas = asyncio.run(list_names())
    assert "start_concat_audio" in schemas
    assert "start_audio_transcription" not in schemas
    assert schemas["get_media"] is not None


def test_unknown_job_and_media_return_not_found(
    media_store: media.MediaStore,
) -> None:
    mcp = app.create_mcp(settings.Settings(media_dir=media_store.media_dir))
    missing_id = "0" * 32

    async def run() -> tuple[dict[str, Any], dict[str, Any]]:
        job_res = await _call_structured(
            mcp,
            "get_job_result",
            {"job_id": missing_id},
        )
        media_res = await _call_structured(
            mcp,
            "get_media",
            {"media_id": missing_id},
        )
        return job_res, media_res

    job_res, media_res = asyncio.run(run())
    assert job_res["status"] == "not_found"
    assert media_res["status"] == "not_found"


def test_job_metadata_persists_across_queue_restart(
    media_store: media.MediaStore,
) -> None:
    text_job_id = uuid.uuid4().hex
    fail_job_id = uuid.uuid4().hex

    async def succeed() -> str:
        await asyncio.sleep(0)
        return "transcribed text"

    async def fail() -> str:
        await asyncio.sleep(0)
        msg = "backend boom"
        raise ValueError(msg)

    async def run() -> None:
        async with media_store.jobs.running():
            await media.submit_job(
                media_store,
                None,
                media.JobSpec(
                    job_id=text_job_id,
                    kind=None,
                    work=succeed(),
                    handled_errors=(ValueError,),
                    wait_seconds=5.0,
                ),
            )
            await media.submit_job(
                media_store,
                None,
                media.JobSpec(
                    job_id=fail_job_id,
                    kind="images",
                    work=fail(),
                    handled_errors=(ValueError,),
                    wait_seconds=5.0,
                ),
            )

        mcp = app.create_mcp(settings.Settings(media_dir=media_store.media_dir))
        ok = await _call_structured(
            mcp,
            "get_job_result",
            {"job_id": text_job_id, "wait_seconds": 0.0},
        )
        err = await _call_structured(
            mcp,
            "get_job_result",
            {"job_id": fail_job_id, "wait_seconds": 0.0},
        )
        assert ok["status"] == "completed"
        assert ok["text"] == "transcribed text"
        assert err["status"] == "failed"
        assert err["error"] == "backend boom"

    asyncio.run(run())


def test_cancel_job_stops_running_work_and_persists(
    media_store: media.MediaStore,
) -> None:
    job_id = uuid.uuid4().hex
    started = asyncio.Event()

    async def slow_work() -> str:
        started.set()
        await asyncio.sleep(30.0)
        return "done"

    async def run() -> None:
        mcp = app.create_mcp(settings.Settings(media_dir=media_store.media_dir))
        async with media_store.jobs.running():
            media_store.jobs.submit(
                job_id,
                None,
                slow_work(),
                handled_errors=(ValueError,),
            )
            await started.wait()
            cancelled = media_store.jobs.cancel(job_id)
            assert cancelled is True
            job = media_store.jobs.get(job_id)
            assert job is not None
            await job.settle(5.0)
            assert job.status == media.JobState.CANCELLED

        missing = await _call_structured(
            mcp,
            "cancel_job",
            {"job_id": "0" * 32},
        )
        assert missing["status"] == "not_found"

    asyncio.run(run())
