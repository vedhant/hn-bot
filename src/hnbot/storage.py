from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any


def read_json(path: Path, default: dict[str, Any] | None = None) -> dict[str, Any]:
    if not path.exists() or path.stat().st_size == 0:
        return default.copy() if default is not None else {}

    with path.open("r", encoding="utf-8") as file:
        data = json.load(file)
    if not isinstance(data, dict):
        msg = f"Expected JSON object in {path}"
        raise ValueError(msg)
    return data


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as file:
        json.dump(payload, file, indent=2, sort_keys=True)
        file.write("\n")


def append_jsonl(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(payload, sort_keys=True))
        file.write("\n")


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists() or path.stat().st_size == 0:
        return []

    output: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as file:
        for line in file:
            stripped = line.strip()
            if not stripped:
                continue
            item = json.loads(stripped)
            if isinstance(item, dict):
                output.append(item)
    return output


def prune_jsonl_older_than(path: Path, *, timestamp_key: str, days: int) -> int:
    now = datetime.now(tz=UTC)
    cutoff = now - timedelta(days=days)
    records = read_jsonl(path)
    kept: list[dict[str, Any]] = []
    removed = 0

    for record in records:
        raw_ts = record.get(timestamp_key)
        if not isinstance(raw_ts, str):
            kept.append(record)
            continue

        try:
            record_ts = datetime.fromisoformat(raw_ts)
        except ValueError:
            kept.append(record)
            continue

        if record_ts.tzinfo is None:
            record_ts = record_ts.replace(tzinfo=UTC)

        if record_ts < cutoff:
            removed += 1
            continue
        kept.append(record)

    with path.open("w", encoding="utf-8") as file:
        for record in kept:
            file.write(json.dumps(record, sort_keys=True))
            file.write("\n")

    return removed


def snapshot_files(file_paths: list[Path], backup_dir: Path, *, prefix: str) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(tz=UTC).strftime("%Y%m%d")
    snapshot_path = backup_dir / f"{prefix}-{stamp}"
    snapshot_path.mkdir(parents=True, exist_ok=True)

    for file_path in file_paths:
        if not file_path.exists():
            continue
        destination = snapshot_path / file_path.name
        shutil.copy2(file_path, destination)

    return snapshot_path
