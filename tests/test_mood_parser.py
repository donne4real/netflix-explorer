"""Unit tests for natural-language mood & vibe query parser."""
from __future__ import annotations

from mood_parser import filter_shows_post, parse_mood_prompt


def test_nollywood_cozy_comedy_under_2_hours():
    q = parse_mood_prompt("cozy Nigerian comedy under 2 hours", current_year=2026)
    assert q.origin_country == "NG"
    assert q.show_type == "movie"
    assert "comedy" in q.genres
    assert q.max_runtime == 120
    assert q.genres_relation == "or"


def test_dark_korean_scifi_from_2020s():
    q = parse_mood_prompt("dark twisty Korean sci-fi thriller series from the 2020s", current_year=2026)
    assert q.origin_country == "KR"
    assert q.original_language == "ko"
    assert q.show_type == "series"
    assert "scifi" in q.genres and "thriller" in q.genres
    assert (q.year_min, q.year_max) == (2020, 2026)


def test_hidden_gem_french_crime_rated_above_75():
    q = parse_mood_prompt("hidden gem French crime series rated above 75", current_year=2026)
    assert q.origin_country == "FR"
    assert q.show_type == "series"
    assert "crime" in q.genres
    assert q.hidden_gem is True
    assert q.rating_min == 75
    assert q.order_by == "rating"


def test_90s_action_and_residual_keyword():
    q = parse_mood_prompt("90s action movie zombie", current_year=2026)
    assert (q.year_min, q.year_max) == (1990, 1999)
    assert "action" in q.genres
    assert q.show_type == "movie"
    assert q.keyword == "zombie"


def test_post_filter_runtime_and_hidden_gem_sort():
    q = parse_mood_prompt("hidden gem movie under 100 minutes", current_year=2026)
    shows = [
        {"id": "1", "title": "Long Epic", "showType": "movie", "runtime": 160, "rating": 90},
        {"id": "2", "title": "Tight Gem", "showType": "movie", "runtime": 92, "rating": 84},
        {"id": "3", "title": "Okay Short", "showType": "movie", "runtime": 88, "rating": 75},
    ]
    out = filter_shows_post(shows, q)
    assert [s["id"] for s in out] == ["2", "3"]
