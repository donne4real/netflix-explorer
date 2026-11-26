"""Persistent watchlist, stored as JSON next to the app.

Each item: {id, title, showType, year, imdbId, tmdbId, genres, addedOn}
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

WATCHLIST_FILE = Path(__file__).parent / "watchlist.json"


def load_watchlist() -> list[dict]:
    if not WATCHLIST_FILE.exists():
        return []
    try:
        data = json.loads(WATCHLIST_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (json.JSONDecodeError, OSError):
        return []


def save_watchlist(items: list[dict]) -> None:
    WATCHLIST_FILE.write_text(
        json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")


def add_to_watchlist(show: dict) -> list[dict]:
    items = load_watchlist()
    if not any(i.get("id") == show.get("id") for i in items):
        items.append({
            "id": show.get("id"),
            "title": show.get("title"),
            "showType": show.get("showType"),
            "year": show.get("releaseYear") or show.get("firstAirYear"),
            "imdbId": show.get("imdbId"),
            "tmdbId": show.get("tmdbId"),
            "genres": [g.get("name") for g in show.get("genres", []) if g.get("name")],
            "addedOn": datetime.now(tz=timezone.utc).strftime("%Y-%m-%d"),
        })
        save_watchlist(items)
    return items


def remove_from_watchlist(show_id: str) -> list[dict]:
    items = [i for i in load_watchlist() if i.get("id") != show_id]
    save_watchlist(items)
    return items
