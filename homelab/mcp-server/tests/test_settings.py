# SPDX-License-Identifier: MIT

import pathlib

import pydantic
import pytest

from mcp_server import settings


def test_empty_variables_fall_back_to_defaults(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setenv("MCP_ENABLE_VIDEO", "")
    monkeypatch.setenv("MCP_SPEECH_MODEL", "")
    monkeypatch.setenv("MCP_MEDIA_DIR", "")

    config = settings.Settings()

    assert config.enable_video
    assert not config.needs_gateway
    assert config.media_dir == tmp_path / "mcp-server"


def test_reads_comma_separated_allowed_hosts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MCP_ALLOWED_HOSTS", "Gateway, mcp.example.com,,")

    config = settings.Settings()

    assert config.allowed_hosts == {"gateway", "mcp.example.com"}


def test_model_without_gateway_fails_at_startup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MCP_SPEECH_MODEL", "tts")
    monkeypatch.delenv("MCP_GATEWAY_BASE_URL", raising=False)

    with pytest.raises(pydantic.ValidationError, match="MCP_GATEWAY"):
        settings.Settings()
