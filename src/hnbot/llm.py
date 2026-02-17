from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass

from anthropic import AsyncAnthropic
from openai import AsyncOpenAI

from hnbot.models import Story


def _clean_text(value: str) -> str:
    return re.sub(r"<[^>]+>", " ", value).strip()


def _story_context(story: Story) -> str:
    comment_text = "\n".join(_clean_text(comment.text) for comment in story.comments[:5])
    pieces = [
        f"Title: {story.title}",
        f"Score: {story.score}",
        f"Comments: {story.descendants}",
    ]
    if story.text:
        pieces.append(f"Story text: {_clean_text(story.text)}")
    if comment_text:
        pieces.append(f"Top comments:\n{comment_text}")
    return "\n".join(pieces)


def _fallback_summary(story: Story, *, style: str) -> tuple[str, ...]:
    top_comment = (
        _clean_text(story.comments[0].text) if story.comments else "No comment signal yet."
    )
    if len(top_comment) > 160:
        top_comment = f"{top_comment[:157]}..."

    base = [
        f"Score {story.score} with {story.descendants} comments.",
        f"Top discussion: {top_comment}",
        "Why it matters: active HN discussion in the last day.",
    ]
    if style == "brief":
        return (base[0], base[2])
    if style == "deep":
        return tuple(base + ["Takeaway: strong community attention and discussion depth."])
    return tuple(base)


class LLMConfigurationError(RuntimeError):
    """Raised when LLM provider configuration is invalid."""


def _hash_embedding(text: str, *, dims: int = 256) -> list[float]:
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    vector = [0.0] * dims
    for token in tokens:
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        index = int.from_bytes(digest[:4], "big") % dims
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        vector[index] += sign

    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0:
        return vector
    return [value / norm for value in vector]


@dataclass
class LLMFacade:
    provider: str
    model: str
    embedding_provider: str
    embedding_model: str
    openai_client: AsyncOpenAI | None
    anthropic_client: AsyncAnthropic | None

    async def summarize_story(self, story: Story, *, style: str) -> tuple[str, ...]:
        if self.provider == "openai":
            if self.openai_client is None:
                msg = "OpenAI provider selected but OPENAI_API_KEY is missing or invalid."
                raise LLMConfigurationError(msg)
            return await self._summarize_openai(story, style=style)
        if self.provider == "anthropic":
            if self.anthropic_client is None:
                msg = "Anthropic provider selected but ANTHROPIC_API_KEY is missing or invalid."
                raise LLMConfigurationError(msg)
            return await self._summarize_anthropic(story, style=style)
        msg = f"Unsupported provider '{self.provider}'. Use 'openai' or 'anthropic'."
        raise LLMConfigurationError(msg)

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []

        backend = self._resolve_embedding_backend()

        if backend == "local":
            return [_hash_embedding(text) for text in texts]

        if backend == "openai":
            if self.openai_client is None:
                msg = "OpenAI provider selected but OPENAI_API_KEY is missing or invalid."
                raise LLMConfigurationError(msg)
            if not self.embedding_model.startswith("text-embedding-"):
                msg = (
                    "OpenAI embedding_model is invalid. "
                    "Expected an OpenAI embedding model like 'text-embedding-3-small'."
                )
                raise LLMConfigurationError(msg)
            response = await self.openai_client.embeddings.create(
                model=self.embedding_model,
                input=texts,
            )
            return [item.embedding for item in response.data]

        msg = f"Unsupported embedding backend '{backend}'."
        raise LLMConfigurationError(msg)

    def _resolve_embedding_backend(self) -> str:
        if self.embedding_provider == "local":
            return "local"
        if self.embedding_provider == "openai":
            return "openai"
        if self.embedding_provider != "same":
            msg = (
                f"Unsupported embedding_provider '{self.embedding_provider}'. "
                "Use same, openai, or local."
            )
            raise LLMConfigurationError(msg)

        if self.provider == "openai":
            return "openai"
        if self.provider == "anthropic":
            return "local"

        msg = f"Unsupported provider '{self.provider}'. Use 'openai' or 'anthropic'."
        raise LLMConfigurationError(msg)

    async def _summarize_openai(self, story: Story, *, style: str) -> tuple[str, ...]:
        if self.openai_client is None:
            return _fallback_summary(story, style=style)
        detail_hint = {
            "brief": "Return exactly 2 bullets.",
            "standard": "Return exactly 3 bullets.",
            "deep": "Return exactly 4 bullets.",
        }[style]
        prompt = (
            "You summarize Hacker News items. "
            f"{detail_hint} Keep each bullet under 140 chars. "
            "No markdown symbols, no numbering, no links."
        )
        response = await self.openai_client.responses.create(
            model=self.model,
            input=[
                {"role": "system", "content": prompt},
                {"role": "user", "content": _story_context(story)},
            ],
            temperature=0.2,
        )
        text = response.output_text.strip()
        bullets = _parse_bullets(text)
        return bullets if bullets else _fallback_summary(story, style=style)

    async def _summarize_anthropic(self, story: Story, *, style: str) -> tuple[str, ...]:
        if self.anthropic_client is None:
            return _fallback_summary(story, style=style)
        detail_hint = {
            "brief": "Return exactly 2 bullets.",
            "standard": "Return exactly 3 bullets.",
            "deep": "Return exactly 4 bullets.",
        }[style]
        response = await self.anthropic_client.messages.create(
            model=self.model,
            max_tokens=350,
            temperature=0.2,
            system=(
                "You summarize Hacker News items in concise bullet points. "
                f"{detail_hint} No links, no markdown symbols."
            ),
            messages=[{"role": "user", "content": _story_context(story)}],
        )

        parts: list[str] = []
        for block in response.content:
            if hasattr(block, "text"):
                parts.append(block.text)
        bullets = _parse_bullets("\n".join(parts).strip())
        return bullets if bullets else _fallback_summary(story, style=style)


def _parse_bullets(text: str) -> tuple[str, ...]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    output: list[str] = []
    for line in lines:
        item = line.lstrip("-*0123456789. ").strip()
        if item:
            output.append(item)
    return tuple(output[:4])


def build_llm_facade(
    provider: str,
    model: str,
    embedding_provider: str,
    embedding_model: str,
) -> LLMFacade:
    normalized = provider.strip().lower()
    openai_client: AsyncOpenAI | None = None
    anthropic_client: AsyncAnthropic | None = None

    if normalized == "openai":
        try:
            openai_client = AsyncOpenAI()
        except Exception:  # noqa: BLE001
            openai_client = None
    elif normalized == "anthropic":
        try:
            anthropic_client = AsyncAnthropic()
        except Exception:  # noqa: BLE001
            anthropic_client = None

    return LLMFacade(
        provider=normalized,
        model=model,
        embedding_provider=embedding_provider.strip().lower(),
        embedding_model=embedding_model,
        openai_client=openai_client,
        anthropic_client=anthropic_client,
    )
