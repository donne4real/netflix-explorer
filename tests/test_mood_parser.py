"""Unit tests for natural-language mood & vibe query parser."""
from __future__ import annotations

import pytest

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


@pytest.mark.parametrize("prompt,origin", [
    ("something funny for us to watch", None),
    ("show us movies", None),
    ("US crime series", "US"),
    ("comedy from the us", "US"),
    ("american comedy", "US"),
])
def test_us_pronoun_is_not_a_country(prompt, origin):
    assert parse_mood_prompt(prompt).origin_country == origin


@pytest.mark.parametrize("prompt", [
    "comedy that is not scary",
    "comedy that isn't too scary",
    "comedy, nothing scary",
    "comedy without horror",
    "comedy with no horror or murder",
])
def test_negated_terms_are_not_requested(prompt):
    q = parse_mood_prompt(prompt)
    assert q.genres == ["comedy"]
    assert q.keyword is None


@pytest.mark.parametrize("prompt,shortest,longest", [
    ("movie at least 2 hours long", 120, None),
    ("movie at least 2.5 hours long", 150, None),
    ("movie over 90 minutes", 90, None),
    ("action movie < 100 minutes", None, 100),
    ("action movie no more than 2 hours", None, 120),
    ("movie over 1 hour but under 2 hours", 60, 120),
])
def test_runtime_phrases(prompt, shortest, longest):
    q = parse_mood_prompt(prompt)
    assert (q.min_runtime, q.max_runtime) == (shortest, longest)
    assert q.rating_min == 60


def test_at_least_still_sets_rating():
    assert parse_mood_prompt("drama rated at least 80").rating_min == 80
    assert parse_mood_prompt("drama at least 7.5").rating_min == 75


@pytest.mark.parametrize("prompt,excluded", [
    ("comedy that is not scary", ["horror"]),
    ("series with no horror or murder", ["horror", "crime"]),
    ("crime series, not too dark", []),      # vague moods must not ban a whole genre
    ("horror that is not scary", []),        # an explicit request wins
])
def test_negated_genres_are_excluded(prompt, excluded):
    assert set(parse_mood_prompt(prompt).excluded_genres) == set(excluded)


def test_excluded_genres_are_removed_from_results():
    q = parse_mood_prompt("comedy that is not scary")
    assert "Not: Horror" in q.chips
    shows = [
        {"id": "1", "genres": [{"id": "comedy"}]},
        {"id": "2", "genres": [{"id": "comedy"}, {"id": "horror"}]},
    ]
    assert [s["id"] for s in filter_shows_post(shows, q)] == ["1"]
