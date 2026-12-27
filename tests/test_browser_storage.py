"""Unit tests for restoring a visitor's watchlist from browser storage."""
from __future__ import annotations

import pytest

from browser_storage import merge_stored


def test_stored_titles_are_merged_with_titles_added_this_visit():
    current = [{"id": "a", "title": "A"}]
    merged = merge_stored('[{"id": "a", "title": "A"}, {"id": "b", "title": "B"}]', current)
    assert [i["id"] for i in merged] == ["a", "b"]


@pytest.mark.parametrize("stored", ["not json", "{}", "null"])
def test_corrupt_storage_is_ignored(stored):
    assert merge_stored(stored, [{"id": "a"}]) == [{"id": "a"}]
