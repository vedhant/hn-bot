from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Literal

SectionName = Literal["global", "personalized"]


@dataclass(frozen=True)
class Comment:
    id: int
    by: str | None
    text: str
    time: int


@dataclass(frozen=True)
class Story:
    id: int
    title: str
    by: str | None
    url: str | None
    text: str | None
    score: int
    descendants: int
    time: int
    feed_sources: tuple[str, ...]
    comments: tuple[Comment, ...]

    @property
    def hn_link(self) -> str:
        return f"https://news.ycombinator.com/item?id={self.id}"


@dataclass(frozen=True)
class Bulletin:
    bulletin_id: str
    story_id: int
    section: SectionName
    title: str
    bullets: tuple[str, ...]
    hn_link: str
    source_link: str | None

    def as_record(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class Digest:
    run_id: str
    generated_at: str
    learning_mode: bool
    global_bulletins: tuple[Bulletin, ...]
    personalized_bulletins: tuple[Bulletin, ...]

    @classmethod
    def now(
        cls,
        run_id: str,
        learning_mode: bool,
        global_bulletins: tuple[Bulletin, ...],
        personalized_bulletins: tuple[Bulletin, ...],
    ) -> Digest:
        return cls(
            run_id=run_id,
            generated_at=datetime.now(tz=UTC).isoformat(),
            learning_mode=learning_mode,
            global_bulletins=global_bulletins,
            personalized_bulletins=personalized_bulletins,
        )

    def as_record(self) -> dict[str, object]:
        return {
            "run_id": self.run_id,
            "generated_at": self.generated_at,
            "learning_mode": self.learning_mode,
            "global_bulletins": [item.as_record() for item in self.global_bulletins],
            "personalized_bulletins": [item.as_record() for item in self.personalized_bulletins],
        }
