# /// script
# requires-python = ">=3.12"
# dependencies = ['pydantic', 'pydantic-settings']
# ///
"""Settings loaded once at the entry point and passed to consumers."""

import pydantic
import pydantic_settings


class Settings(pydantic_settings.BaseSettings):
    """Runtime settings read from the environment."""

    model_config = pydantic_settings.SettingsConfigDict(frozen=True)

    host: str = "127.0.0.1"
    port: int = 8000
    api_key: pydantic.SecretStr | None = None


def run(settings: Settings) -> None:
    """Use injected settings instead of reading the environment again."""
    print(f"{settings.host}:{settings.port} api_key={settings.api_key}")


def main() -> None:
    """Load settings once and pass them on."""
    run(Settings())


if __name__ == "__main__":
    main()
