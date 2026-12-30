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


_SAMPLE_ASS = (
    "[Script Info]\n"
    "ScriptType: v4.00+\n"
    "PlayResX: 384\n"
    "PlayResY: 288\n"
    "ScaledBorderAndShadow: yes\n\n"
    "[V4+ Styles]\n"
    "Style: Default,Arial,16,&Hffffff,&Hffffff,&H0,&H0,0,0,0,0,100,100,0,0,1,1,0,2,10,10,10,1\n"
)
_SAMPLE_PROBE = (
    b'{"streams":[{"codec_type":"video","width":720,"height":1280}]}'
)


def test_start_burn_subtitles_defaults_and_vtt_detection(
    media_store: media.MediaStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    video_id = uuid.uuid4().hex
    (media_store.media_dir / "videos" / f"{video_id}.mp4").write_bytes(b"mp4")
    captured: list[tuple[str, ...]] = []
    ass_written: list[str] = []

    async def fake_run_process(*args: str) -> bytes:
        captured.append(args)
        if args[0] == "ffprobe":
            return _SAMPLE_PROBE
        if args[0] == "ffmpeg" and args[-1].endswith(".ass"):
            await asyncio.to_thread(
                pathlib.Path(args[-1]).write_text,
                _SAMPLE_ASS,
                encoding="utf-8",
            )
            return b""
        if args[0] == "ffmpeg":
            ass_path = pathlib.Path(args[-1]).with_name("subtitles.ass")
            if ass_path.is_file():
                ass_written.append(ass_path.read_text(encoding="utf-8"))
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
    assert len(captured) == 3
    convert_cmd = captured[1]
    assert convert_cmd[0] == "ffmpeg"
    assert convert_cmd[convert_cmd.index("-i") + 1].endswith(".vtt")
    assert convert_cmd[-1].endswith(".ass")
    cmd = captured[2]
    assert cmd[0] == "ffmpeg"
    assert "-map" in cmd
    assert "0:v:0" in cmd
    assert "0:a?" in cmd
    assert cmd[cmd.index("-c:a") + 1] == "copy"
    assert cmd[cmd.index("-c:v") + 1] == "libx264"
    assert cmd[cmd.index("-pix_fmt") + 1] == "yuv420p"
    vf = cmd[cmd.index("-vf") + 1]
    assert vf.startswith("ass=")
    assert ".ass" in vf
    assert "fontsdir=" not in vf
    ass_text = ass_written[0]
    assert "PlayResX: 720" in ass_text
    assert "PlayResY: 1280" in ass_text
    assert "WrapStyle: 0" in ass_text
    assert "Style: Default,sans-serif,47," in ass_text
    assert "&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000," in ass_text
    assert ",4,1.5,5,48,48,0,1" in ass_text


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

    ass_written: list[str] = []

    async def fake_run_process(*args: str) -> bytes:
        captured.append(args)
        if args[0] == "fc-list":
            return b"DejaVu Sans\n"
        if args[0] == "fc-query" and args[-1] == str(font_file):
            return b"Pretendard GOV,Pretendard GOV Regular\n"
        if args[0] == "ffprobe":
            return _SAMPLE_PROBE
        if args[0] == "ffmpeg" and args[-1].endswith(".ass"):
            await asyncio.to_thread(
                pathlib.Path(args[-1]).write_text,
                _SAMPLE_ASS,
                encoding="utf-8",
            )
            return b""
        if args[0] == "ffmpeg":
            ass_path = pathlib.Path(args[-1]).with_name("subtitles.ass")
            if ass_path.is_file():
                ass_written.append(ass_path.read_text(encoding="utf-8"))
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
                        "font_size": "5%",
                        "color": "#FFCC00",
                        "outline_color": "#112233",
                        "shadow_color": "#445566",
                        "alignment": 2,
                        "horizontal_margin": "10%",
                        "vertical_margin": "12.5%",
                    },
                    "wait_seconds": 5.0,
                },
            )
            assert res["status"] == "completed"

    asyncio.run(run())
    ffmpeg_cmd = next(
        cmd for cmd in captured if cmd[0] == "ffmpeg" and "-vf" in cmd
    )
    vf = ffmpeg_cmd[ffmpeg_cmd.index("-vf") + 1]
    assert r"dir\:with\'quote\,comma/fonts" in vf
    assert ".ass" in vf
    ass_text = ass_written[0]
    assert "PlayResX: 720" in ass_text
    assert "PlayResY: 1280" in ass_text
    assert "Style: Default,Pretendard GOV,64," in ass_text
    assert "&H0000CCFF,&H0000CCFF,&H00332211,&H80665544," in ass_text
    assert ",4,1.5,2,72,72,160,1" in ass_text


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

    ass_written: list[str] = []

    async def fake_run_process(*args: str) -> bytes:
        captured.append(args)
        if args[0] == "fc-list":
            return b"Noto Sans KR,Noto Sans CJK KR\nDejaVu Sans\n"
        if args[0] == "ffprobe":
            return _SAMPLE_PROBE
        if args[0] == "ffmpeg" and args[-1].endswith(".ass"):
            await asyncio.to_thread(
                pathlib.Path(args[-1]).write_text,
                _SAMPLE_ASS,
                encoding="utf-8",
            )
            return b""
        if args[0] == "ffmpeg":
            ass_path = pathlib.Path(args[-1]).with_name("subtitles.ass")
            if ass_path.is_file():
                ass_written.append(ass_path.read_text(encoding="utf-8"))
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
    assert "Style: Default,noto sans kr," in ass_written[0]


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


def test_list_subtitle_fonts_and_default_font_hint(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fonts_dir = tmp_path / "fonts"
    fonts_dir.mkdir()
    (fonts_dir / "PretendardGOV-Bold.otf").write_bytes(b"fakefont")

    def fake_run_process(*args: str) -> asyncio.Future[bytes]:
        future: asyncio.Future[bytes] = (
            asyncio.get_running_loop().create_future()
        )
        if args[0] == "fc-list":
            future.set_result(b"DejaVu Sans\n")
            return future
        if args[0] == "fc-query":
            future.set_result(b"Pretendard GOV\n")
            return future
        msg = f"Unexpected command: {args}"
        raise AssertionError(msg)

    monkeypatch.setattr(subtitles.media, "run_process", fake_run_process)

    store = media.MediaStore(
        allowed_hosts=frozenset({"localhost"}),
        public_url="http://localhost:18001",
        media_dir=tmp_path,
    )
    server = mcpserver.MCPServer("test-subtitle-fonts")
    for registered in (
        *subtitles.build_tools(
            store,
            httpx.AsyncClient(),
            default_font="Pretendard GOV",
        ),
        *media.build_tools(store),
    ):
        server.add_tool(registered)

    async def run() -> None:
        async with store.jobs.running():
            listed = await _call_structured(server, "list_subtitle_fonts", {})
            assert listed == {"fonts": ["DejaVu Sans", "Pretendard GOV"]}

            failed = await _call_structured(
                server,
                "start_burn_subtitles",
                {
                    "video": "0123456789abcdef0123456789abcdef",
                    "subtitles": "1\n00:00:00,000 --> 00:00:01,000\nHi\n",
                    "style": {"font": "Missing Font"},
                    "wait_seconds": 10.0,
                },
            )
            assert failed["status"] == "failed"
            assert (
                "Call list_subtitle_fonts to inspect available fonts."
                in failed["error"]
            )

    asyncio.run(run())


def test_start_burn_subtitles_supports_css_viewport_units(
    media_store: media.MediaStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    video_id = uuid.uuid4().hex
    (media_store.media_dir / "videos" / f"{video_id}.mp4").write_bytes(b"mp4")
    ass_written: list[str] = []

    async def fake_run_process(*args: str) -> bytes:
        if args[0] == "ffprobe":
            return _SAMPLE_PROBE
        if args[0] == "ffmpeg" and args[-1].endswith(".ass"):
            await asyncio.to_thread(
                pathlib.Path(args[-1]).write_text,
                _SAMPLE_ASS,
                encoding="utf-8",
            )
            return b""
        if args[0] == "ffmpeg":
            ass_path = pathlib.Path(args[-1]).with_name("subtitles.ass")
            if ass_path.is_file():
                ass_written.append(ass_path.read_text(encoding="utf-8"))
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
                    "style": {
                        "font_size": "6.5vmin",
                        "horizontal_margin": "10vw",
                        "vertical_margin": "5vmax",
                    },
                    "wait_seconds": 5.0,
                },
            )
            assert res["status"] == "completed"

    asyncio.run(run())
    ass_text = ass_written[0]
    assert "PlayResX: 720" in ass_text
    assert "PlayResY: 1280" in ass_text
    assert "Style: Default,sans-serif,47," in ass_text
    assert ",4,1.5,5,72,72,64,1" in ass_text
