# SPDX-License-Identifier: Beerware
"""Tests for role-scoped MCP HTTP endpoint mounting."""

import pathlib

import pydantic
from starlette import testclient

from mcp_server import app as server_app
from mcp_server import settings


def _list_tools(client: testclient.TestClient, path: str) -> set[str]:
    resp = client.post(
        path,
        headers={
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        },
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
    )
    assert resp.status_code == 200, (path, resp.status_code, resp.text)
    payload = resp.json()
    return {tool["name"] for tool in payload["result"]["tools"]}


def test_role_scoped_endpoints_expose_only_expected_tools(
    tmp_path: pathlib.Path,
) -> None:
    config = settings.Settings(
        gateway_base_url="http://gateway.invalid/v1",
        gateway_api_key=pydantic.SecretStr("test-key"),
        image_model="sd-test",
        transcribe_model="whisper-test",
        speech_model="tts-test",
        embedding_model="embed-test",
        web_search_base_url="http://search.invalid",
        youtube_client_id="cid",
        youtube_client_secret=pydantic.SecretStr("test-secret"),
        youtube_refresh_token=pydantic.SecretStr("test-refresh"),
        media_dir=tmp_path / "media",
        web_cache_dir=tmp_path / "web",
        memory_database_path=tmp_path / "memory.db",
    )
    app = server_app.create_app(config)
    with testclient.TestClient(app, base_url="http://127.0.0.1:8000") as client:
        all_tools = _list_tools(client, "/mcp")
        research = _list_tools(client, "/mcp/research")
        media_tools = _list_tools(client, "/mcp/media")
        audio = _list_tools(client, "/mcp/audio")
        image = _list_tools(client, "/mcp/image")
        video = _list_tools(client, "/mcp/video")
        youtube = _list_tools(client, "/mcp/youtube/write")
        youtube_analytics = _list_tools(client, "/mcp/youtube/read")

    assert research == {"get_current_time", "search_web", "fetch_web"}
    assert media_tools == {
        "cancel_job",
        "get_job_result",
        "get_media",
        "probe_media",
    }
    assert "start_speech_generation" in audio
    assert "start_audio_transcription" in audio
    assert media_tools <= audio
    assert "start_image_generation" not in audio
    assert "start_image_to_video" not in audio

    assert "start_image_generation" in image
    assert "start_image_edit" in image
    assert "start_image_composite" in image
    assert media_tools <= image
    assert "start_image_to_video" not in image
    assert "start_speech_generation" not in image
    assert "start_audio_transcription" not in image

    assert "start_image_to_video" in video
    assert "start_concat_videos" in video
    assert "start_merge_video_audio" in video
    assert "start_burn_subtitles" in video
    assert "list_background_music_tracks" in video
    assert media_tools <= video
    assert "start_image_generation" not in video
    assert "start_speech_generation" not in video
    assert "start_audio_transcription" not in video
    assert "start_youtube_upload" not in video

    assert "start_youtube_upload" in youtube
    assert media_tools <= youtube
    assert "start_image_to_video" not in youtube
    assert "list_recent_youtube_videos" not in youtube
    assert "get_youtube_channel_analytics" not in youtube
    assert "start_youtube_upload" not in all_tools

    assert youtube_analytics == {
        "list_recent_youtube_videos",
        "get_youtube_channel_analytics",
    }
    assert "start_youtube_upload" not in youtube_analytics
    assert "list_recent_youtube_videos" not in all_tools
    assert "get_youtube_channel_analytics" not in all_tools

    assert research | media_tools | audio | image | video <= all_tools
