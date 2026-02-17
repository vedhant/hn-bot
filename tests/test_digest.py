from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from hnbot.digest import generate_digest
from hnbot.llm import LLMConfigurationError
from hnbot.models import Comment, Story
from hnbot.state import ensure_state_layout
from hnbot.storage import append_jsonl, read_jsonl


def _story(story_id: int, score: int) -> Story:
    return Story(
        id=story_id,
        title=f"Story {story_id}",
        by="author",
        url=f"https://example.com/{story_id}",
        text="Some story text",
        score=score,
        descendants=10,
        time=2_000_000_000,
        feed_sources=("top",),
        comments=(Comment(id=story_id * 10, by="c", text="Interesting point", time=2_000_000_000),),
    )


class _GoodLLM:
    async def summarize_story(self, story: Story, *, style: str) -> tuple[str, ...]:
        return (
            f"{story.title} summary",
            f"Style {style}",
            "Why it matters",
        )

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0] for _ in texts]


class _BadEmbeddingLLM(_GoodLLM):
    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        raise LLMConfigurationError("embedding provider mismatch")


@pytest.mark.asyncio
async def test_generate_digest_with_mocked_sources(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    async def _fake_fetch(*args: object, **kwargs: object) -> list[Story]:
        return [_story(1, 100), _story(2, 90), _story(3, 80), _story(4, 70)]

    monkeypatch.setattr("hnbot.digest.fetch_candidate_stories", _fake_fetch)

    paths = ensure_state_layout(tmp_path / "data")
    digest = await generate_digest(
        hn_client=object(),  # not used due to monkeypatch
        llm=_GoodLLM(),
        state_paths=paths,
        bulletin_count=2,
        vote_activation_threshold=20,
        style="standard",
    )

    assert digest.learning_mode is True
    assert len(digest.global_bulletins) == 2
    assert len(digest.personalized_bulletins) == 2
    assert read_jsonl(paths.digests_jsonl)
    assert read_jsonl(paths.runs_jsonl)


@pytest.mark.asyncio
async def test_generate_digest_falls_back_when_embedding_misconfigured(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    async def _fake_fetch(*args: object, **kwargs: object) -> list[Story]:
        return [_story(11, 100), _story(12, 90), _story(13, 80), _story(14, 70)]

    monkeypatch.setattr("hnbot.digest.fetch_candidate_stories", _fake_fetch)

    paths = ensure_state_layout(tmp_path / "data")
    now = datetime.now(tz=UTC).isoformat()
    append_jsonl(
        paths.digests_jsonl,
        {
            "generated_at": now,
            "global_bulletins": [
                {
                    "bulletin_id": "global-11-1",
                    "story_id": 11,
                    "title": "Story 11",
                    "bullets": ["x", "y"],
                }
            ],
            "personalized_bulletins": [],
        },
    )
    append_jsonl(
        paths.votes_jsonl,
        {
            "timestamp": now,
            "bulletin_id": "global-11-1",
            "section": "global",
            "vote": "up",
        },
    )

    digest = await generate_digest(
        hn_client=object(),
        llm=_BadEmbeddingLLM(),
        state_paths=paths,
        bulletin_count=2,
        vote_activation_threshold=1,
        style="standard",
    )

    assert digest.learning_mode is True
    assert len(digest.global_bulletins) == 2
    assert len(digest.personalized_bulletins) == 2
