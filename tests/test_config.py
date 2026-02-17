from __future__ import annotations

import pytest

from hnbot.config import Settings


def test_settings_loads_with_required_fields() -> None:
    settings = Settings(
        discord_bot_token="token",
        discord_owner_user_id=1,
        provider="openai",
        model="gpt-4.1-mini",
    )

    assert settings.bulletin_count == 5
    assert settings.style == "standard"
    assert settings.embedding_provider == "same"
    assert settings.embedding_model == "text-embedding-3-small"


def test_invalid_style_raises() -> None:
    with pytest.raises(ValueError):
        Settings(
            discord_bot_token="token",
            discord_owner_user_id=1,
            provider="openai",
            model="gpt-4.1-mini",
            style="invalid",
        )
