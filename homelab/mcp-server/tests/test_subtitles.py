# SPDX-License-Identifier: Beerware
"""Tests for SRT/VTT subtitle burn-in tool and font validation."""

import asyncio
import pathlib
from typing import Any
import uuid

import httpx
from mcp import types as mcp_types
from mcp.server import mcpserver
import pytest

from mcp_server import app
from mcp_server import media
from mcp_server import settings
from mcp_server import subtitles

_SAMPLE_SRT = """1
00:00:00,000 --> 00:00:00,500
Hello world
"""

_SAMPLE_VTT = """WEBVTT

00:00:00.000 --> 00:00:00.500
Hello VTT
"""


async def _has_subtitles_filter() -> bool:
    try:
        stdout = await media.run_process("ffmpeg", "-filters")
    except FileNotFoundError, RuntimeError:
        return False
    return " subtitles " in stdout.decode(errors="replace")


async def _call_structured(
    server: mcpserver.MCPServer[object],
    name: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    result = await server.call_tool(name, arguments)
    assert isinstance(result, mcp_types.CallToolResult)
    assert result.structured_content is not None
    return result.structured_content


def _build_subtitles_mcp(
    media_store: media.MediaStore,
) -> mcpserver.MCPServer[object]:
    mcp = mcpserver.MCPServer("test-subs")
    client = httpx.AsyncClient()
    for tool in (
        *subtitles.build_tools(media_store, client),
        *media.build_tools(media_store),
    ):
        mcp.add_tool(tool)
    return mcp


@pytest.fixture
def media_store(tmp_path: pathlib.Path) -> media.MediaStore:
    for kind in media.MEDIA_TYPES:
        (tmp_path / kind).mkdir()
    return media.MediaStore(
        allowed_hosts=frozenset({"localhost", "127.0.0.1", "mcp-server"}),
        public_url="",
        media_dir=tmp_path,
    )


def test_create_mcp_registers_start_burn_subtitles(
    tmp_path: pathlib.Path,
) -> None:
    mcp = app.create_mcp(settings.Settings(media_dir=tmp_path))

    async def list_names() -> set[str]:
        return {t.name for t in await mcp.list_tools()}

    names = asyncio.run(list_names())
    assert "start_burn_subtitles" in names


def test_start_burn_subtitles_rejects_empty_text(
    media_store: media.MediaStore,
) -> None:
    video_id = uuid.uuid4().hex
    (media_store.media_dir / "videos" / f"{video_id}.mp4").write_bytes(b"mp4")
    mcp = _build_subtitles_mcp(media_store)

    async def run() -> None:
        async with media_store.jobs.running():
            res = await _call_structured(
                mcp,
                "start_burn_subtitles",
                {
                    "video": video_id,
                    "subtitles": "   \n\t  ",
                    "wait_seconds": 5.0,
                },
            )
            assert res["status"] == "failed"
            assert "must not be empty" in res["error"]

    asyncio.run(run())


def test_start_burn_subtitles_defaults_and_vtt_detection(
    media_store: media.MediaStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    video_id = uuid.uuid4().hex
    (media_store.media_dir / "videos" / f"{video_id}.mp4").write_bytes(b"mp4")
    captured: list[tuple[str, ...]] = []

    async def fake_run_process(*args: str) -> bytes:
        captured.append(args)
        if args[0] == "ffmpeg":
            await asyncio.to_thread(
                pathlib.Path(args[-1]).write_bytes,
                b"burned-mp4",
            )
        return b""

    monkeypatch.setattr(media, "run_process", fake_run_process)
    mcp = _build_subtitles_mcp(media_store)

    async def run() -> None:
        async with media_store.jobs.running():
            res = await _call_structured(
                mcp,
                "start_burn_subtitles",
                {
                    "video": video_id,
                    "subtitles": f"\ufeff\n{_SAMPLE_VTT}",
                    "wait_seconds": 5.0,
                },
            )
            assert res["status"] == "completed"
            assert res["url"].startswith("/media/videos/")

    asyncio.run(run())
    assert len(captured) == 1
    cmd = captured[0]
    assert cmd[0] == "ffmpeg"
    assert "-map" in cmd
    assert "0:v:0" in cmd
    assert "0:a?" in cmd
    assert cmd[cmd.index("-c:a") + 1] == "copy"
    assert cmd[cmd.index("-c:v") + 1] == "libx264"
    assert cmd[cmd.index("-pix_fmt") + 1] == "yuv420p"
    vf = cmd[cmd.index("-vf") + 1]
    assert ".vtt" in vf
    assert "fontsdir=" not in vf
    assert "FontSize=24" in vf
    assert "Bold=-1" in vf
    assert "MarginV=120" in vf
    assert "FontName=" not in vf


def test_start_burn_subtitles_includes_fontsdir_and_escapes_special_chars(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    special_dir = tmp_path / "dir:with'quote,comma"
    for kind in media.MEDIA_TYPES:
        (special_dir / kind).mkdir(parents=True)
    fonts_dir = special_dir / "fonts"
    fonts_dir.mkdir()
    font_file = fonts_dir / "PretendardGOV-Regular.otf"
    font_file.write_bytes(b"fakefont")

    store = media.MediaStore(
        allowed_hosts=frozenset({"localhost", "127.0.0.1", "mcp-server"}),
        public_url="",
        media_dir=special_dir,
    )
    video_id = uuid.uuid4().hex
    (special_dir / "videos" / f"{video_id}.mp4").write_bytes(b"mp4")
    captured: list[tuple[str, ...]] = []

    async def fake_run_process(*args: str) -> bytes:
        captured.append(args)
        if args[0] == "fc-list":
            return b"DejaVu Sans\n"
        if args[0] == "fc-query" and args[-1] == str(font_file):
            return b"Pretendard GOV,Pretendard GOV Regular\n"
        if args[0] == "ffmpeg":
            await asyncio.to_thread(
                pathlib.Path(args[-1]).write_bytes,
                b"burned-mp4",
            )
        return b""

    monkeypatch.setattr(media, "run_process", fake_run_process)
    mcp = _build_subtitles_mcp(store)

    async def run() -> None:
        async with store.jobs.running():
            res = await _call_structured(
                mcp,
                "start_burn_subtitles",
                {
                    "video": video_id,
                    "subtitles": _SAMPLE_SRT,
                    "style": {
                        "font": "Pretendard GOV",
                        "font_size": 32,
                        "margin_v": 160,
                    },
                    "wait_seconds": 5.0,
                },
            )
            assert res["status"] == "completed"

    asyncio.run(run())
    ffmpeg_cmd = next(cmd for cmd in captured if cmd[0] == "ffmpeg")
    vf = ffmpeg_cmd[ffmpeg_cmd.index("-vf") + 1]
    assert r"dir\:with\'quote\,comma/fonts" in vf
    assert "FontName=Pretendard GOV" in vf
    assert "FontSize=32" in vf
    assert "MarginV=160" in vf
    assert ".srt" in vf


def test_start_burn_subtitles_fails_loudly_on_unknown_and_unsafe_font(
    media_store: media.MediaStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    video_id = uuid.uuid4().hex
    (media_store.media_dir / "videos" / f"{video_id}.mp4").write_bytes(b"mp4")

    async def fake_run_process(*args: str) -> bytes:
        await asyncio.sleep(0)
        if args[0] == "fc-list":
            return b"DejaVu Sans\n"
        raise AssertionError(f"Should not invoke {args[0]}")

    monkeypatch.setattr(media, "run_process", fake_run_process)
    mcp = _build_subtitles_mcp(media_store)

    async def run() -> None:
        async with media_store.jobs.running():
            missing = await _call_structured(
                mcp,
                "start_burn_subtitles",
                {
                    "video": video_id,
                    "subtitles": _SAMPLE_SRT,
                    "style": {"font": "Missing Font Name"},
                    "wait_seconds": 5.0,
                },
            )
            assert missing["status"] == "failed"
            assert "Missing Font Name" in missing["error"]

            unsafe = await _call_structured(
                mcp,
                "start_burn_subtitles",
                {
                    "video": video_id,
                    "subtitles": _SAMPLE_SRT,
                    "style": {"font": "Arial,Outline=99"},
                    "wait_seconds": 5.0,
                },
            )
            assert unsafe["status"] == "failed"
            assert "unsupported characters" in unsafe["error"]

    asyncio.run(run())


def test_start_burn_subtitles_accepts_system_font_case_insensitively(
    media_store: media.MediaStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    video_id = uuid.uuid4().hex
    (media_store.media_dir / "videos" / f"{video_id}.mp4").write_bytes(b"mp4")
    captured: list[tuple[str, ...]] = []

    async def fake_run_process(*args: str) -> bytes:
        captured.append(args)
        if args[0] == "fc-list":
            return b"Noto Sans KR,Noto Sans CJK KR\nDejaVu Sans\n"
        if args[0] == "ffmpeg":
            await asyncio.to_thread(
                pathlib.Path(args[-1]).write_bytes,
                b"burned-mp4",
            )
        return b""

    monkeypatch.setattr(media, "run_process", fake_run_process)
    mcp = _build_subtitles_mcp(media_store)

    async def run() -> None:
        async with media_store.jobs.running():
            res = await _call_structured(
                mcp,
                "start_burn_subtitles",
                {
                    "video": video_id,
                    "subtitles": _SAMPLE_SRT,
                    "style": {"font": "noto sans kr"},
                    "wait_seconds": 5.0,
                },
            )
            assert res["status"] == "completed"

    asyncio.run(run())
    ffmpeg_cmd = next(cmd for cmd in captured if cmd[0] == "ffmpeg")
    vf = ffmpeg_cmd[ffmpeg_cmd.index("-vf") + 1]
    assert "FontName=noto sans kr" in vf


def test_start_burn_subtitles_end_to_end_real_ffmpeg(
    media_store: media.MediaStore,
) -> None:
    if not asyncio.run(_has_subtitles_filter()):
        pytest.skip("ffmpeg built without libass subtitles filter")

    video_id = uuid.uuid4().hex
    src = media_store.media_dir / "videos" / f"{video_id}.mp4"
    mcp = _build_subtitles_mcp(media_store)

    async def run() -> None:
        await media.run_process(
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=black:s=360x640:d=0.6",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=0.6",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(src),
        )
        async with media_store.jobs.running():
            res = await _call_structured(
                mcp,
                "start_burn_subtitles",
                {
                    "video": video_id,
                    "subtitles": _SAMPLE_SRT,
                    "wait_seconds": 15.0,
                },
            )
            assert res["status"] == "completed"
            out_path = media_store.media_dir / res["url"].removeprefix(
                "/media/",
            )
            exists = await asyncio.to_thread(out_path.is_file)
            size = await asyncio.to_thread(lambda: out_path.stat().st_size)
            assert exists
            assert size > 0

    asyncio.run(run())
