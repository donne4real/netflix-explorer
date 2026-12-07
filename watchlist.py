"""Watchlist persistence with multi-user cloud safety and JSON backup/restore.

- Locally: persists to `watchlist.json` next to the app so items survive restarts.
- On Streamlit Community Cloud (or read-only filesystems): runs in per-visitor
  session state so public visitors never overwrite each other's watchlists,
  paired with 1-click JSON export/import.

Each item: {id, title, showType, year, imdbId, tmdbId, genres, addedOn}
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

WATCHLIST_FILE = Path(__file__).parent / "watchlist.json"


def is_cloud_runtime() -> bool:
    """Detect shared multi-user cloud deployments (Streamlit Community Cloud, etc.)."""
    if os.environ.get("NETFLIX_EXPLORER_CLOUD", "").lower() in ("1", "true", "yes"):
        return True
    if os.environ.get("STREAMLIT_SHARING_MODE"):
        return True
    # Streamlit Community Cloud mounts repos under /mount/src/
    if str(Path(__file__).resolve()).startswith("/mount/src/"):
        return True
    return False


def _normalize_item(show: dict) -> dict | None:
    show_id = show.get("id")
    if not show_id:
        return None
    raw_genres = show.get("genres") or []
    genres: list[str] = []
    for g in raw_genres:
        if isinstance(g, dict) and g.get("name"):
            genres.append(str(g["name"]))
        elif isinstance(g, str) and g:
            genres.append(g)
    return {
        "id": str(show_id),
        "title": str(show.get("title") or "Untitled"),
        "showType": show.get("showType") or "movie",
        "year": show.get("year") or show.get("releaseYear") or show.get("firstAirYear"),
        "imdbId": show.get("imdbId"),
        "tmdbId": show.get("tmdbId"),
        "genres": genres,
        "addedOn": show.get("addedOn") or datetime.now(tz=timezone.utc).strftime("%Y-%m-%d"),
    }


def load_watchlist(persist_disk: bool | None = None) -> list[dict]:
    use_disk = (not is_cloud_runtime()) if persist_disk is None else persist_disk
    if not use_disk or not WATCHLIST_FILE.exists():
        return []
    try:
        data = json.loads(WATCHLIST_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            return []
        return [item for raw in data if isinstance(raw, dict) and (item := _normalize_item(raw))]
    except (json.JSONDecodeError, OSError):
        return []


def save_watchlist(items: list[dict], persist_disk: bool | None = None) -> None:
    use_disk = (not is_cloud_runtime()) if persist_disk is None else persist_disk
    if not use_disk:
        return
    try:
        WATCHLIST_FILE.write_text(
            json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def add_to_watchlist(show: dict, current: list[dict] | None = None,
                     persist_disk: bool | None = None) -> list[dict]:
    items = list(load_watchlist(persist_disk) if current is None else current)
    item = _normalize_item(show)
    if item and not any(i.get("id") == item["id"] for i in items):
        items.append(item)
        save_watchlist(items, persist_disk)
    return items


def remove_from_watchlist(show_id: str, current: list[dict] | None = None,
                          persist_disk: bool | None = None) -> list[dict]:
    base = load_watchlist(persist_disk) if current is None else current
    items = [i for i in base if i.get("id") != str(show_id)]
    save_watchlist(items, persist_disk)
    return items


def export_watchlist_json(items: list[dict]) -> bytes:
    """Serialize watchlist items to pretty UTF-8 JSON bytes for download."""
    return json.dumps(items, indent=2, ensure_ascii=False).encode("utf-8")


def import_watchlist_json(raw_bytes: bytes | str, current: list[dict] | None = None,
                          persist_disk: bool | None = None) -> tuple[list[dict], int]:
    """Merge imported JSON watchlist items into `current`, returning (merged, added_count)."""
    text = raw_bytes.decode("utf-8") if isinstance(raw_bytes, (bytes, bytearray)) else raw_bytes
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid watchlist JSON: {exc}") from exc
    if not isinstance(parsed, list):
        raise ValueError("Watchlist JSON must be a list of title objects.")

    merged = list(load_watchlist(persist_disk) if current is None else current)
    existing_ids = {i.get("id") for i in merged}
    added = 0
    for raw in parsed:
        if not isinstance(raw, dict):
            continue
        item = _normalize_item(raw)
        if item and item["id"] not in existing_ids:
            merged.append(item)
            existing_ids.add(item["id"])
            added += 1
    save_watchlist(merged, persist_disk)
    return merged, added
