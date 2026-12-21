# /// script
# requires-python = ">=3.12"
# dependencies = ['pydantic', 'pydantic-settings']
# ///
"""Settings with a secret field kept out of repr and default serialization."""

import pydantic
import pydantic_settings


class Settings(pydantic_settings.BaseSettings):
    """Runtime settings read from the environment."""

    model_config = pydantic_settings.SettingsConfigDict(frozen=True)

    api_key: pydantic.SecretStr | None = None


if __name__ == "__main__":
    print(Settings())
