from __future__ import annotations

from hnbot.models import Story
from hnbot.ranking import rank_global_stories, select_without_duplicates


def _story(story_id: int, score: int, comments: int, timestamp: int) -> Story:
    return Story(
        id=story_id,
        title=f"Story {story_id}",
        by="user",
        url=None,
        text=None,
        score=score,
        descendants=comments,
        time=timestamp,
        feed_sources=("top",),
        comments=(),
    )


def test_rank_global_stories_orders_by_score() -> None:
    items = [_story(1, 100, 20, 2_000_000_000), _story(2, 20, 3, 2_000_000_000)]
    ranked = rank_global_stories(items)
    assert ranked[0].id == 1


def test_select_without_duplicates_respects_exclusions() -> None:
    items = [_story(1, 10, 1, 2_000_000_000), _story(2, 10, 1, 2_000_000_000)]
    selected = select_without_duplicates(items, limit=2, exclude_story_ids={1})
    assert [item.id for item in selected] == [2]
