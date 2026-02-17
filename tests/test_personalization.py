from __future__ import annotations

from hnbot.models import Story
from hnbot.personalization import compose_personalized_mix


def _story(story_id: int) -> Story:
    return Story(
        id=story_id,
        title=f"Story {story_id}",
        by="user",
        url=None,
        text=None,
        score=100 - story_id,
        descendants=10,
        time=2_000_000_000,
        feed_sources=("top",),
        comments=(),
    )


def test_compose_personalized_mix_avoids_blocked_ids() -> None:
    personalized = [_story(1), _story(2), _story(3), _story(4)]
    global_ranked = [_story(5), _story(6), _story(7), _story(8)]

    picked = compose_personalized_mix(
        personalized_ranked=personalized,
        global_ranked=global_ranked,
        count=4,
        personalized_ratio=0.7,
        blocked_story_ids={1},
    )

    ids = [story.id for story in picked]
    assert 1 not in ids
    assert len(ids) == 4
