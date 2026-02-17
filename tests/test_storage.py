from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from hnbot.storage import append_jsonl, prune_jsonl_older_than, read_jsonl


def test_prune_jsonl_older_than(tmp_path: Path) -> None:
    target = tmp_path / "runs.jsonl"
    append_jsonl(
        target,
        {
            "timestamp": (datetime.now(tz=UTC) - timedelta(days=30)).isoformat(),
            "status": "old",
        },
    )
    append_jsonl(
        target,
        {
            "timestamp": datetime.now(tz=UTC).isoformat(),
            "status": "new",
        },
    )

    removed = prune_jsonl_older_than(target, timestamp_key="timestamp", days=14)
    records = read_jsonl(target)

    assert removed == 1
    assert len(records) == 1
    assert records[0]["status"] == "new"
