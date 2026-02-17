from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from hnbot.discord_bot import _build_stats_report
from hnbot.state import ensure_state_layout
from hnbot.storage import append_jsonl


def test_build_stats_report_includes_overall_and_sections(tmp_path: Path) -> None:
    paths = ensure_state_layout(tmp_path / "data")
    now = datetime.now(tz=UTC).isoformat()
    append_jsonl(
        paths.digests_jsonl,
        {
            "generated_at": now,
            "global_bulletins": [{"story_id": 1}, {"story_id": 2}],
            "personalized_bulletins": [{"story_id": 3}],
        },
    )
    append_jsonl(
        paths.votes_jsonl,
        {"timestamp": now, "section": "global", "vote": "up", "bulletin_id": "a"},
    )
    append_jsonl(
        paths.votes_jsonl,
        {"timestamp": now, "section": "personalized", "vote": "down", "bulletin_id": "b"},
    )

    report = _build_stats_report(paths)

    assert "Overall engagement" in report
    assert "Global section" in report
    assert "Personalized section" in report
