from __future__ import annotations

from hnbot.discord_bot import _render_bulletin_message
from hnbot.models import Bulletin


def test_render_bulletin_message_includes_links_and_bullets() -> None:
    bulletin = Bulletin(
        bulletin_id="global-1-1",
        story_id=1,
        section="global",
        title="Example Story",
        bullets=("Point one", "Point two"),
        hn_link="https://news.ycombinator.com/item?id=1",
        source_link="https://example.com/story",
    )

    text = _render_bulletin_message(1, bulletin)

    assert "1. **Example Story**" in text
    assert "- Point one" in text
    assert "- Point two" in text
    assert "[HN](https://news.ycombinator.com/item?id=1)" in text
    assert "[Source](https://example.com/story)" in text
