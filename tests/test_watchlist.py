"""Unit tests for cloud-safe watchlist storage & JSON backup/restore."""
from __future__ import annotations

import pytest

import watchlist as wl_mod
from watchlist import (
    add_to_watchlist, export_watchlist_json, import_watchlist_json,
    is_cloud_runtime, load_watchlist, remove_from_watchlist,
)


def test_local_watchlist_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(wl_mod, "WATCHLIST_FILE", tmp_path / "watchlist.json")
    monkeypatch.delenv("NETFLIX_EXPLORER_CLOUD", raising=False)
    monkeypatch.delenv("STREAMLIT_SHARING_MODE", raising=False)

    fake_show = {
        "id": "show-1", "title": "Dark", "showType": "series",
        "firstAirYear": 2017, "imdbId": "tt5753856", "tmdbId": "tv/70523",
        "genres": [{"id": "drama", "name": "Drama"}],
    }
    items = add_to_watchlist(fake_show, persist_disk=True)
    assert len(items) == 1 and items[0]["id"] == "show-1" and items[0]["year"] == 2017

    # Duplicate add is a no-op
    add_to_watchlist(fake_show, persist_disk=True)
    assert len(load_watchlist(persist_disk=True)) == 1

    assert remove_from_watchlist("show-1", persist_disk=True) == []
    assert load_watchlist(persist_disk=True) == []


def test_cloud_mode_never_writes_shared_disk_file(tmp_path, monkeypatch):
    wl_file = tmp_path / "watchlist.json"
    monkeypatch.setattr(wl_mod, "WATCHLIST_FILE", wl_file)
    monkeypatch.setenv("NETFLIX_EXPLORER_CLOUD", "1")
    assert is_cloud_runtime() is True

    items = add_to_watchlist({"id": "m1", "title": "King of Boys", "showType": "movie"}, current=[])
    assert len(items) == 1
    assert not wl_file.exists()


def test_json_export_and_import_merge(tmp_path, monkeypatch):
    monkeypatch.setattr(wl_mod, "WATCHLIST_FILE", tmp_path / "watchlist.json")
    a = {"id": "1", "title": "Parasite", "showType": "movie", "releaseYear": 2019}
    b = {"id": "2", "title": "Squid Game", "showType": "series", "firstAirYear": 2021}

    payload = export_watchlist_json(add_to_watchlist(a, current=[], persist_disk=False))
    existing = add_to_watchlist(b, current=[], persist_disk=False)

    merged, added = import_watchlist_json(payload, current=existing, persist_disk=False)
    assert added == 1
    assert {i["id"] for i in merged} == {"1", "2"}

    # Re-importing adds 0 duplicates
    merged2, added2 = import_watchlist_json(payload, current=merged, persist_disk=False)
    assert added2 == 0 and len(merged2) == 2

    with pytest.raises(ValueError):
        import_watchlist_json(b"not-json", current=[], persist_disk=False)
    with pytest.raises(ValueError):
        import_watchlist_json(b'{"not": "a list"}', current=[], persist_disk=False)
