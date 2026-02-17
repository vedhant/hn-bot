from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class StatePaths:
    root: Path
    config_json: Path
    votes_jsonl: Path
    digests_jsonl: Path
    runs_jsonl: Path
    profile_json: Path
    app_log: Path
    app_events_jsonl: Path
    backups_dir: Path


def build_state_paths(root: Path) -> StatePaths:
    return StatePaths(
        root=root,
        config_json=root / "config.json",
        votes_jsonl=root / "votes.jsonl",
        digests_jsonl=root / "digests.jsonl",
        runs_jsonl=root / "runs.jsonl",
        profile_json=root / "profile.json",
        app_log=root / "app.log",
        app_events_jsonl=root / "app_events.jsonl",
        backups_dir=root / "backups",
    )


def ensure_state_layout(root: Path) -> StatePaths:
    paths = build_state_paths(root)
    paths.root.mkdir(parents=True, exist_ok=True)
    paths.backups_dir.mkdir(parents=True, exist_ok=True)

    bootstrap_files = (
        paths.config_json,
        paths.profile_json,
        paths.votes_jsonl,
        paths.digests_jsonl,
        paths.runs_jsonl,
        paths.app_log,
        paths.app_events_jsonl,
    )
    for file_path in bootstrap_files:
        file_path.touch(exist_ok=True)

    return paths
