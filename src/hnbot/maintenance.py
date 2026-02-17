from __future__ import annotations

from datetime import UTC, datetime

from hnbot.state import StatePaths
from hnbot.storage import prune_jsonl_older_than, snapshot_files


def run_maintenance(paths: StatePaths, *, retention_days: int = 14) -> dict[str, int | str]:
    removed_votes = prune_jsonl_older_than(
        paths.votes_jsonl,
        timestamp_key="timestamp",
        days=retention_days,
    )
    removed_digests = prune_jsonl_older_than(
        paths.digests_jsonl,
        timestamp_key="generated_at",
        days=retention_days,
    )
    removed_runs = prune_jsonl_older_than(
        paths.runs_jsonl,
        timestamp_key="timestamp",
        days=retention_days,
    )

    snapshot = snapshot_files(
        [
            paths.config_json,
            paths.profile_json,
            paths.votes_jsonl,
            paths.digests_jsonl,
            paths.runs_jsonl,
        ],
        paths.backups_dir,
        prefix="state",
    )

    return {
        "timestamp": datetime.now(tz=UTC).isoformat(),
        "removed_votes": removed_votes,
        "removed_digests": removed_digests,
        "removed_runs": removed_runs,
        "snapshot_path": str(snapshot),
    }
