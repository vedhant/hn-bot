from __future__ import annotations

import math
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from hnbot.models import Story


def story_embedding_text(story: Story) -> str:
    comments = "\n".join(comment.text for comment in story.comments[:5])
    body = story.text or ""
    return "\n".join([story.title, body, comments])


def vote_weight(vote: str) -> float:
    if vote == "up":
        return 1.0
    if vote == "down":
        return -1.5
    return 0.0


def _decay_multiplier(timestamp: datetime, now: datetime, *, decay_days: int) -> float:
    age_days = max(0.0, (now - timestamp).total_seconds() / 86_400.0)
    return math.exp(-age_days / max(1, decay_days))


def _dot(a: list[float], b: list[float]) -> float:
    size = min(len(a), len(b))
    if size == 0:
        return 0.0
    return sum(a[i] * b[i] for i in range(size))


def _norm(values: list[float]) -> float:
    return math.sqrt(sum(value * value for value in values))


def _cosine(a: list[float], b: list[float]) -> float:
    denominator = _norm(a) * _norm(b)
    if denominator == 0:
        return 0.0
    return _dot(a, b) / denominator


def _parse_iso(value: str) -> datetime | None:
    try:
        stamp = datetime.fromisoformat(value)
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=UTC)
    return stamp


def build_vote_text_index(digests: list[dict[str, Any]]) -> dict[str, tuple[int, str]]:
    index: dict[str, tuple[int, str]] = {}
    for digest in digests:
        for section_name in ("global_bulletins", "personalized_bulletins"):
            items = digest.get(section_name)
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, dict):
                    continue
                bulletin_id = item.get("bulletin_id")
                story_id = item.get("story_id")
                title = item.get("title")
                bullets = item.get("bullets")
                if not isinstance(bulletin_id, str) or not isinstance(story_id, int):
                    continue
                if not isinstance(title, str):
                    continue
                bullet_text = ""
                if isinstance(bullets, list):
                    bullet_text = " ".join(str(value) for value in bullets)
                index[bulletin_id] = (story_id, f"{title}\n{bullet_text}")
    return index


async def rank_personalized_stories(
    *,
    stories: list[Story],
    votes: list[dict[str, Any]],
    digests: list[dict[str, Any]],
    embed_texts: Callable[[list[str]], Awaitable[list[list[float]]]],
    vote_threshold: int,
    decay_days: int = 30,
) -> tuple[list[Story], bool]:
    now = datetime.now(tz=UTC)
    vote_records = [record for record in votes if isinstance(record.get("vote"), str)]

    if len(vote_records) < vote_threshold:
        return stories, True

    vote_index = build_vote_text_index(digests)
    vote_items: list[tuple[str, float]] = []
    cutoff = now - timedelta(days=decay_days)
    for vote in vote_records:
        vote_type = vote.get("vote")
        if not isinstance(vote_type, str):
            continue
        bulletin_id = vote.get("bulletin_id")
        if not isinstance(bulletin_id, str):
            continue
        vote_data = vote_index.get(bulletin_id)
        if vote_data is None:
            continue
        stamp_raw = vote.get("timestamp")
        if not isinstance(stamp_raw, str):
            continue
        stamp = _parse_iso(stamp_raw)
        if stamp is None or stamp < cutoff:
            continue
        _, text = vote_data
        weight = vote_weight(vote_type)
        if weight == 0.0:
            continue
        multiplier = _decay_multiplier(stamp, now, decay_days=decay_days)
        vote_items.append((text, weight * multiplier))

    if not vote_items:
        return stories, True

    vote_texts = [item[0] for item in vote_items]
    vote_vectors = await embed_texts(vote_texts)
    if not vote_vectors:
        return stories, True

    dims = len(vote_vectors[0])
    profile = [0.0] * dims
    for (__, weight), vector in zip(vote_items, vote_vectors, strict=False):
        span = min(dims, len(vector))
        for idx in range(span):
            profile[idx] += vector[idx] * weight

    candidate_texts = [story_embedding_text(story) for story in stories]
    candidate_vectors = await embed_texts(candidate_texts)
    scored: list[tuple[float, Story]] = []
    for story, vector in zip(stories, candidate_vectors, strict=False):
        score = _cosine(profile, vector)
        scored.append((score, story))

    ranked = [item[1] for item in sorted(scored, key=lambda entry: entry[0], reverse=True)]
    return ranked, False


def compose_personalized_mix(
    *,
    personalized_ranked: list[Story],
    global_ranked: list[Story],
    count: int,
    personalized_ratio: float,
    blocked_story_ids: set[int],
) -> list[Story]:
    personal_target = max(1, int(round(count * personalized_ratio)))
    personal_target = min(count, personal_target)
    broad_target = max(0, count - personal_target)

    output: list[Story] = []
    used = set(blocked_story_ids)

    for story in personalized_ranked:
        if story.id in used:
            continue
        output.append(story)
        used.add(story.id)
        if len(output) >= personal_target:
            break

    if broad_target > 0:
        for story in global_ranked:
            if story.id in used:
                continue
            output.append(story)
            used.add(story.id)
            if len(output) >= personal_target + broad_target:
                break

    if len(output) < count:
        for story in personalized_ranked:
            if story.id in used:
                continue
            output.append(story)
            used.add(story.id)
            if len(output) >= count:
                break

    return output
