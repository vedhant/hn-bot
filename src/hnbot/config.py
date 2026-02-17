from __future__ import annotations

from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="HNBOT_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    discord_bot_token: str = Field(min_length=1)
    discord_owner_user_id: int = Field(gt=0)
    discord_guild_id: int | None = Field(default=None, gt=0)

    provider: str = Field(description="LLM provider slug, for example: openai or anthropic")
    model: str = Field(description="Provider model id")
    embedding_provider: str = Field(default="same")
    embedding_model: str = Field(default="text-embedding-3-small")

    bulletin_count: int = Field(default=5, ge=1, le=20)
    style: str = Field(default="standard")
    vote_activation_threshold: int = Field(default=20, ge=1)
    cooldown_minutes: int = Field(default=10, ge=0)
    log_level: str = Field(default="INFO")

    data_dir: Path = Field(default=Path("data"))
    timezone: str = Field(default="Asia/Kolkata")
    hn_database_url: str = Field(default="https://hacker-news.firebaseio.com")

    @field_validator("style")
    @classmethod
    def validate_style(cls, value: str) -> str:
        styles = {"brief", "standard", "deep"}
        if value not in styles:
            msg = f"style must be one of {sorted(styles)}"
            raise ValueError(msg)
        return value

    @field_validator("embedding_provider")
    @classmethod
    def validate_embedding_provider(cls, value: str) -> str:
        providers = {"same", "openai", "local"}
        normalized = value.strip().lower()
        if normalized not in providers:
            msg = f"embedding_provider must be one of {sorted(providers)}"
            raise ValueError(msg)
        return normalized

    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, value: str) -> str:
        allowed = {"DEBUG", "INFO", "WARNING", "ERROR"}
        normalized = value.strip().upper()
        if normalized not in allowed:
            msg = f"log_level must be one of {sorted(allowed)}"
            raise ValueError(msg)
        return normalized


def load_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
