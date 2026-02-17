from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from threading import Lock
from typing import Any, Literal

import httpx
from firebase_admin import App, db, get_app, initialize_app  # type: ignore[import-untyped]
from google.auth.exceptions import DefaultCredentialsError

from hnbot.models import Comment, Story

FeedName = Literal["top", "best", "new"]

logger = logging.getLogger("hnbot.hn")

_APP_NAME = "hnbot-hn"
_APP_LOCK = Lock()


def _get_firebase_app(database_url: str) -> App:
    with _APP_LOCK:
        try:
            return get_app(_APP_NAME)
        except ValueError:
            logger.info("Initializing Firebase app for HN API")
            return initialize_app(options={"databaseURL": database_url}, name=_APP_NAME)


class HNClient:
    def __init__(self, database_url: str) -> None:
        self._database_url = database_url.rstrip("/")
        self._app = _get_firebase_app(database_url)
        self._use_rest_fallback = False

    def _read_path(self, path: str) -> Any:
        ref = db.reference(path, app=self._app)
        return ref.get()

    async def _read_path_async(self, path: str) -> Any:
        if not self._use_rest_fallback:
            try:
                return await asyncio.to_thread(self._read_path, path)
            except DefaultCredentialsError:
                logger.warning(
                    "Firebase SDK requires ADC credentials; falling back to REST for public HN data"
                )
                self._use_rest_fallback = True

        url = f"{self._database_url}{path}.json"
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.get(url)
            response.raise_for_status()
            return response.json()

    async def fetch_feed_ids(self, feed: FeedName, limit: int) -> list[int]:
        if limit <= 0:
            return []
        payload = await self._read_path_async(f"/v0/{feed}stories")

        if not isinstance(payload, list):
            return []

        ids: list[int] = []
        for item in payload[:limit]:
            if isinstance(item, int):
                ids.append(item)
        return ids

    async def fetch_item(self, item_id: int) -> dict[str, Any] | None:
        payload = await self._read_path_async(f"/v0/item/{item_id}")

        if isinstance(payload, dict):
            return payload
        return None

    async def fetch_story(self, story_id: int, *, max_comments: int = 10) -> Story | None:
        payload = await self.fetch_item(story_id)
        if payload is None:
            return None
        if payload.get("deleted") is True or payload.get("dead") is True:
            return None
        if not isinstance(payload.get("title"), str):
            return None

        kids_raw = payload.get("kids")
        kids = kids_raw if isinstance(kids_raw, list) else []
        comment_ids: list[int] = []
        for raw_kid in kids[:max_comments]:
            if isinstance(raw_kid, int):
                comment_ids.append(raw_kid)

        comments: list[Comment] = []
        for comment_id in comment_ids:
            comment_payload = await self.fetch_item(comment_id)
            if comment_payload is None:
                continue
            if comment_payload.get("deleted") is True or comment_payload.get("dead") is True:
                continue
            text = comment_payload.get("text")
            if not isinstance(text, str) or not text.strip():
                continue
            by_value = comment_payload.get("by")
            by = by_value if isinstance(by_value, str) else None
            time_value = comment_payload.get("time")
            comment_time = time_value if isinstance(time_value, int) else 0
            comments.append(
                Comment(
                    id=comment_id,
                    by=by,
                    text=text.strip(),
                    time=comment_time,
                )
            )

        title_value = payload.get("title")
        if not isinstance(title_value, str):
            return None
        by_value = payload.get("by")
        by = by_value if isinstance(by_value, str) else None
        url_value = payload.get("url")
        url = url_value if isinstance(url_value, str) else None
        text_value = payload.get("text")
        text = text_value if isinstance(text_value, str) else None
        score_value = payload.get("score")
        score = score_value if isinstance(score_value, int) else 0
        descendants_value = payload.get("descendants")
        descendants = descendants_value if isinstance(descendants_value, int) else 0
        story_time_value = payload.get("time")
        story_time = story_time_value if isinstance(story_time_value, int) else 0

        return Story(
            id=story_id,
            title=title_value,
            by=by,
            url=url,
            text=text,
            score=score,
            descendants=descendants,
            time=story_time,
            feed_sources=(),
            comments=tuple(comments),
        )


async def fetch_candidate_stories(
    client: HNClient,
    *,
    per_feed_limit: int,
    comment_limit: int,
    lookback_hours: int,
) -> list[Story]:
    story_by_id: dict[int, Story] = {}

    for feed_name in ("top", "best", "new"):
        feed_ids = await client.fetch_feed_ids(feed_name, per_feed_limit)
        for story_id in feed_ids:
            story = story_by_id.get(story_id)
            if story is None:
                fetched_story = await client.fetch_story(story_id, max_comments=comment_limit)
                if fetched_story is None:
                    continue
                story_by_id[story_id] = replace(fetched_story, feed_sources=(feed_name,))
                continue

            if feed_name not in story.feed_sources:
                story_by_id[story_id] = replace(
                    story,
                    feed_sources=(*story.feed_sources, feed_name),
                )

    now = datetime.now(tz=UTC)
    cutoff = now - timedelta(hours=lookback_hours)
    output: list[Story] = []
    for story in story_by_id.values():
        if story.time <= 0:
            continue
        story_time = datetime.fromtimestamp(story.time, tz=UTC)
        if story_time < cutoff:
            continue
        output.append(story)
    return output
