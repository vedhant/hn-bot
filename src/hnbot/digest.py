from __future__ import annotations

import logging
import time
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from hnbot.hn import HNClient, fetch_candidate_stories
from hnbot.llm import LLMConfigurationError, LLMFacade
from hnbot.models import Bulletin, Digest, SectionName, Story
from hnbot.personalization import compose_personalized_mix, rank_personalized_stories
from hnbot.ranking import rank_global_stories, select_without_duplicates
from hnbot.state import StatePaths
from hnbot.storage import append_jsonl, read_jsonl

logger = logging.getLogger("hnbot.digest")


def _fallback_story_bullets(story: Story) -> tuple[str, ...]:
    top_comment = story.comments[0].text if story.comments else "No strong comment signal yet."
    truncated_comment = _trim(top_comment, 160)
    return (
        f"Score {story.score} with {story.descendants} comments.",
        f"Top discussion: {truncated_comment}",
        "Why it matters: high-signal HN discussion trend from the last 24 hours.",
    )


def _trim(text: str, max_chars: int) -> str:
    compact = " ".join(text.split())
    if len(compact) <= max_chars:
        return compact
    return f"{compact[: max_chars - 3]}..."


def _build_bulletin_with_bullets(
    story: Story,
    section: SectionName,
    index: int,
    bullets: tuple[str, ...],
) -> Bulletin:
    return Bulletin(
        bulletin_id=f"{section}-{story.id}-{index}",
        story_id=story.id,
        section=section,
        title=story.title,
        bullets=bullets,
        hn_link=story.hn_link,
        source_link=story.url,
    )


def _recent_story_ids(paths: StatePaths, *, days: int) -> set[int]:
    records = read_jsonl(paths.digests_jsonl)
    cutoff = datetime.now(tz=UTC) - timedelta(days=days)
    output: set[int] = set()

    for record in records:
        generated_at = record.get("generated_at")
        if not isinstance(generated_at, str):
            continue
        try:
            stamp = datetime.fromisoformat(generated_at)
        except ValueError:
            continue
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=UTC)
        if stamp < cutoff:
            continue

        for section_name in ("global_bulletins", "personalized_bulletins"):
            section = record.get(section_name)
            if not isinstance(section, list):
                continue
            for raw_item in section:
                if not isinstance(raw_item, dict):
                    continue
                story_id = raw_item.get("story_id")
                if isinstance(story_id, int):
                    output.add(story_id)

    return output


async def generate_digest(
    *,
    hn_client: HNClient,
    llm: LLMFacade,
    state_paths: StatePaths,
    bulletin_count: int,
    vote_activation_threshold: int,
    style: str,
) -> Digest:
    started = time.perf_counter()
    logger.info("Digest generation started")
    stories = await fetch_candidate_stories(
        hn_client,
        per_feed_limit=75,
        comment_limit=10,
        lookback_hours=24,
    )
    logger.info("Fetched candidate stories: %d", len(stories))
    ranked = rank_global_stories(stories)
    logger.info("Ranked stories for global selection")
    votes = read_jsonl(state_paths.votes_jsonl)
    past_digests = read_jsonl(state_paths.digests_jsonl)
    logger.info("Loaded vote history=%d digest history=%d", len(votes), len(past_digests))

    seen_story_ids = _recent_story_ids(state_paths, days=3)
    used_story_ids = set(seen_story_ids)
    global_stories = select_without_duplicates(
        ranked,
        limit=bulletin_count,
        exclude_story_ids=used_story_ids,
    )
    logger.info("Selected global stories: %d", len(global_stories))

    try:
        personalized_ranked, learning_mode = await rank_personalized_stories(
            stories=ranked,
            votes=votes,
            digests=past_digests,
            embed_texts=llm.embed_texts,
            vote_threshold=vote_activation_threshold,
            decay_days=30,
        )
    except LLMConfigurationError:
        personalized_ranked = ranked
        learning_mode = True
        logger.warning("Personalization embedding unavailable, staying in learning mode")

    personalized_stories = compose_personalized_mix(
        personalized_ranked=personalized_ranked,
        global_ranked=ranked,
        count=bulletin_count,
        personalized_ratio=0.7,
        blocked_story_ids=used_story_ids,
    )
    if len(personalized_stories) < bulletin_count:
        fill = select_without_duplicates(
            personalized_ranked,
            limit=bulletin_count - len(personalized_stories),
            exclude_story_ids=used_story_ids,
        )
        personalized_stories.extend(fill)
    logger.info("Selected personalized stories: %d", len(personalized_stories))

    global_bulletins = await _build_section_bulletins(
        llm=llm,
        stories=global_stories,
        section="global",
        style=style,
    )
    personalized_bulletins = await _build_section_bulletins(
        llm=llm,
        stories=personalized_stories,
        section="personalized",
        style=style,
    )

    digest = Digest.now(
        run_id=uuid4().hex,
        learning_mode=learning_mode,
        global_bulletins=global_bulletins,
        personalized_bulletins=personalized_bulletins,
    )
    append_jsonl(state_paths.digests_jsonl, digest.as_record())
    append_jsonl(
        state_paths.runs_jsonl,
        {
            "timestamp": digest.generated_at,
            "run_id": digest.run_id,
            "status": "success",
            "global_count": len(digest.global_bulletins),
            "personalized_count": len(digest.personalized_bulletins),
            "learning_mode": digest.learning_mode,
        },
    )
    elapsed_ms = int((time.perf_counter() - started) * 1000)
    logger.info(
        "Digest generation completed run_id=%s in %dms",
        digest.run_id[:8],
        elapsed_ms,
        extra={"run_id": digest.run_id},
    )
    return digest


async def _build_section_bulletins(
    *,
    llm: LLMFacade,
    stories: list[Story],
    section: SectionName,
    style: str,
) -> tuple[Bulletin, ...]:
    output: list[Bulletin] = []
    for idx, story in enumerate(stories, start=1):
        try:
            bullets = await llm.summarize_story(story, style=style)
        except Exception:  # noqa: BLE001
            bullets = _fallback_story_bullets(story)
            logger.warning(
                "Summary fallback used for story_id=%d section=%s",
                story.id,
                section,
                extra={"section": section},
            )
        output.append(
            _build_bulletin_with_bullets(
                story,
                section,
                idx,
                bullets if bullets else _fallback_story_bullets(story),
            )
        )
    return tuple(output)


def render_digest(digest: Digest, *, style: str) -> str:
    lines: list[str] = []
    lines.append("## HN Digest")
    lines.append(f"Run `{digest.run_id[:8]}`")
    if digest.learning_mode:
        lines.append("Personalization status: learning (fallback recommendations)")
    lines.append("")

    lines.append("### Global")
    lines.extend(_render_section(digest.global_bulletins, style=style))
    lines.append("")

    lines.append("### Personalized")
    lines.extend(_render_section(digest.personalized_bulletins, style=style))

    return "\n".join(lines).strip()


def _render_section(bulletins: tuple[Bulletin, ...], *, style: str) -> list[str]:
    lines: list[str] = []
    for index, bulletin in enumerate(bulletins, start=1):
        lines.append(f"{index}. **{bulletin.title}**")
        if style == "brief":
            lines.append(f"   - {bulletin.bullets[0]}")
        elif style == "deep":
            for item in bulletin.bullets:
                lines.append(f"   - {item}")
            lines.append("   - Notes: extracted from HN story metadata and top comments.")
        else:
            for item in bulletin.bullets:
                lines.append(f"   - {item}")

        links = [f"[HN]({bulletin.hn_link})"]
        if bulletin.source_link:
            links.append(f"[Source]({bulletin.source_link})")
        lines.append(f"   - Links: {' | '.join(links)}")
    return lines
