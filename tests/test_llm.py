from __future__ import annotations

import pytest

from hnbot.llm import LLMConfigurationError, LLMFacade


@pytest.mark.asyncio
async def test_local_embedding_provider_works_without_api_clients() -> None:
    facade = LLMFacade(
        provider="openai",
        model="gpt-4.1-mini",
        embedding_provider="local",
        embedding_model="text-embedding-3-small",
        openai_client=None,
        anthropic_client=None,
    )

    vectors = await facade.embed_texts(["hello world", "another text"])
    assert len(vectors) == 2
    assert len(vectors[0]) == 256


@pytest.mark.asyncio
async def test_same_embedding_provider_uses_local_for_anthropic() -> None:
    facade = LLMFacade(
        provider="anthropic",
        model="claude-3-5-sonnet-latest",
        embedding_provider="same",
        embedding_model="text-embedding-3-small",
        openai_client=None,
        anthropic_client=None,
    )

    vectors = await facade.embed_texts(["anthropic digest"])
    assert len(vectors) == 1
    assert len(vectors[0]) == 256


@pytest.mark.asyncio
async def test_openai_embedding_provider_requires_openai_client() -> None:
    facade = LLMFacade(
        provider="anthropic",
        model="claude-3-5-sonnet-latest",
        embedding_provider="openai",
        embedding_model="text-embedding-3-small",
        openai_client=None,
        anthropic_client=None,
    )

    with pytest.raises(LLMConfigurationError):
        await facade.embed_texts(["x"])
