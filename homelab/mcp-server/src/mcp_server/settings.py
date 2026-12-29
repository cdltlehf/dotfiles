# SPDX-License-Identifier: Beerware
"""Declares the environment variables that configure the MCP server."""

import pathlib
from typing import Annotated, Self

import pydantic
import pydantic_settings


def _home_path(*parts: str) -> pathlib.Path:
    return pathlib.Path.home().joinpath(*parts)


def _split_hosts(value: object) -> object:
    if isinstance(value, str):
        return frozenset(
            stripped
            for host in value.split(",")
            if (stripped := host.strip().lower())
        )
    return value


class Settings(pydantic_settings.BaseSettings):
    """Reads ``MCP_*`` variables; empty values fall back to the defaults.

    A capability backed by a model is enabled when its model is set.
    """

    model_config = pydantic_settings.SettingsConfigDict(
        env_prefix="MCP_",
        env_ignore_empty=True,
        frozen=True,
    )

    xdg_data_home: pathlib.Path = pydantic.Field(
        default_factory=lambda: _home_path(".local", "share"),
        validation_alias="XDG_DATA_HOME",
    )
    xdg_cache_home: pathlib.Path = pydantic.Field(
        default_factory=lambda: _home_path(".cache"),
        validation_alias="XDG_CACHE_HOME",
    )

    public_url: str = pydantic.Field(
        default="",
        description="Origin at which clients reach the server.",
    )
    allowed_hosts: Annotated[
        frozenset[str],
        pydantic_settings.NoDecode,
        pydantic.BeforeValidator(_split_hosts),
    ] = pydantic.Field(
        default=frozenset(),
        description=(
            "Comma-separated hosts accepted in media URLs, besides localhost "
            "and the public URL's host."
        ),
    )
    media_dir: pathlib.Path = pydantic.Field(
        default_factory=lambda data: data["xdg_data_home"] / "mcp-server",
        description="Directory that stores generated media.",
    )
    fonts_dir: pathlib.Path = pydantic.Field(
        default_factory=lambda data: (
            data["xdg_data_home"] / "mcp-server" / "fonts"
        ),
        description="Read-only directory containing custom subtitle fonts.",
    )
    voices_dir: pathlib.Path = pydantic.Field(
        default_factory=lambda data: (
            data["xdg_data_home"] / "mcp-server" / "voices"
        ),
        description="Read-only directory containing preset speech voices.",
    )
    background_music_dir: pathlib.Path = pydantic.Field(
        default_factory=lambda data: (
            data["xdg_data_home"] / "mcp-server" / "background-music"
        ),
        description="Read-only directory containing preset background music.",
    )
    memory_database_path: pathlib.Path = pydantic.Field(
        default_factory=lambda data: (
            data["xdg_data_home"] / "mcp-server" / "memory" / "memory.db"
        ),
        description="SQLite database of the memory tools.",
    )
    web_cache_dir: pathlib.Path = pydantic.Field(
        default_factory=lambda data: (
            data["xdg_cache_home"] / "mcp-server" / "web"
        ),
        description="Directory that caches fetched web pages.",
    )
    web_search_base_url: str = pydantic.Field(
        default="",
        description="Base URL of a SearXNG instance; empty disables search.",
    )

    gateway_base_url: str = pydantic.Field(
        default="",
        description="OpenAI-compatible base URL of the model gateway.",
    )
    gateway_api_key: pydantic.SecretStr | None = pydantic.Field(
        default=None,
        description="API key of the model gateway.",
    )

    image_model: str = pydantic.Field(
        default="",
        description="Image model; enables the image tools.",
    )
    image_default_positive_prompt: str = pydantic.Field(
        default="",
        description="Text appended to every image prompt.",
    )
    image_default_negative_prompt: str = pydantic.Field(
        default="",
        description="Text appended to every negative image prompt.",
    )
    background_remove_model_path: pathlib.Path | None = pydantic.Field(
        default=None,
        description="Path to an ONNX background-removal model file.",
    )
    subtitle_default_font: str = pydantic.Field(
        default="",
        description=(
            "Default font family for burned-in subtitles when style.font is "
            "omitted."
        ),
    )
    transcribe_model: str = pydantic.Field(
        default="",
        description="Transcription model; enables the audio tools.",
    )
    speech_model: str = pydantic.Field(
        default="",
        description="Speech model; enables the speech tools.",
    )
    embedding_model: str = pydantic.Field(
        default="",
        description="Embedding model; enables memory and web page ranking.",
    )
    youtube_client_id: str = pydantic.Field(
        default="",
        description="OAuth 2.0 client ID for YouTube uploads.",
    )
    youtube_client_secret: pydantic.SecretStr | None = pydantic.Field(
        default=None,
        description="OAuth 2.0 client secret for YouTube uploads.",
    )
    youtube_refresh_token: pydantic.SecretStr | None = pydantic.Field(
        default=None,
        description="OAuth 2.0 refresh token for YouTube uploads.",
    )

    @property
    def youtube_enabled(self) -> bool:
        """Whether all YouTube OAuth credentials are configured."""
        return bool(
            self.youtube_client_id
            and self.youtube_client_secret
            and self.youtube_refresh_token,
        )

    @property
    def needs_gateway(self) -> bool:
        """Whether an enabled capability calls the model gateway."""
        return any((
            self.image_model,
            self.transcribe_model,
            self.speech_model,
            self.embedding_model,
        ))

    @pydantic.model_validator(mode="after")
    def _require_gateway(self) -> Self:
        if self.needs_gateway and not (
            self.gateway_base_url and self.gateway_api_key
        ):
            raise ValueError(
                "MCP_GATEWAY_BASE_URL and MCP_GATEWAY_API_KEY are required "
                "when a model is set.",
            )
        return self
