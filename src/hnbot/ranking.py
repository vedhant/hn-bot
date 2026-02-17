from __future__ import annotations

from datetime import UTC, datetime

from hnbot.models import Story


def global_rank_score(story: Story, *, now_ts: int) -> float:
    age_hours = max(0.0, (now_ts - story.time) / 3600.0)
    return (story.score * 1.0) + (story.descendants * 0.35) - (age_hours * 0.8)


def rank_global_stories(stories: list[Story]) -> list[Story]:
    now_ts = int(datetime.now(tz=UTC).timestamp())
    return sorted(stories, key=lambda story: global_rank_score(story, now_ts=now_ts), reverse=True)


def select_without_duplicates(
    stories: list[Story],
    *,
    limit: int,
    exclude_story_ids: set[int],
) -> list[Story]:
    output: list[Story] = []
    for story in stories:
        if story.id in exclude_story_ids:
            continue
        output.append(story)
        exclude_story_ids.add(story.id)
        if len(output) >= limit:
            break
    return output
