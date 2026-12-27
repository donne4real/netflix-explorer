"""Unit tests for tmdb_client (offline, mocked HTTP)."""
from __future__ import annotations

import traceback
from unittest.mock import MagicMock

import pytest
import requests

from tmdb_client import TmdbClient, TmdbError, cached_tmdb_trailer, min_vote_count, motn_genres_to_tmdb, tmdb_poster_url


def test_similar_recommendations_and_error():
    t = TmdbClient("dummy")
    resp = MagicMock(status_code=200)
    resp.json.return_value = {"results": [{"id": 1}, {"id": 2}]}
    t._session.get = MagicMock(return_value=resp)

    assert len(t.similar("movie", 550)) == 2
    assert t._session.get.call_args.kwargs["params"]["api_key"] == "dummy"
    assert t.request_count == 1

    resp.status_code = 401
    resp.text = "unauthorized"
    with pytest.raises(TmdbError):
        t.recommendations("tv", 1399)


def test_discover_and_genre_mapping():
    assert motn_genres_to_tmdb(["crime"], "movie") == [80]
    assert motn_genres_to_tmdb(["crime", "drama"], "tv") == [80, 18]
    assert motn_genres_to_tmdb(["action", "adventure"], "tv") == [10759]  # deduplicated
    assert motn_genres_to_tmdb(["horror"], "tv") == []
    assert motn_genres_to_tmdb(["unknown"], "movie") == []

    t = TmdbClient("dummy")
    resp = MagicMock(status_code=200)
    resp.json.return_value = {"results": [{"id": 42}]}
    t._session.get = MagicMock(return_value=resp)

    out = t.discover("movie", with_origin_country="NG", with_genres="80")
    assert out == [{"id": 42}]
    assert t._session.get.call_args.args[0].endswith("/discover/movie")
    assert t._session.get.call_args.kwargs["params"]["sort_by"] == "popularity.desc"


def test_trailer_url_prefers_official_youtube_trailer():
    t = TmdbClient("dummy")
    resp = MagicMock(status_code=200)
    resp.json.return_value = {
        "results": [
            {"site": "Vimeo", "type": "Trailer", "official": True, "key": "bad"},
            {"site": "YouTube", "type": "Teaser", "official": True, "key": "teaser1"},
            {"site": "YouTube", "type": "Trailer", "official": False, "key": "fan1"},
            {"site": "YouTube", "type": "Trailer", "official": True, "key": "official1"},
        ]
    }
    t._session.get = MagicMock(return_value=resp)
    assert t.trailer_url("movie", 550) == "https://www.youtube.com/watch?v=official1"

    resp.json.return_value = {"results": []}
    assert t.trailer_url("movie", 550) is None
    assert tmdb_poster_url("/abc.jpg") == "https://image.tmdb.org/t/p/w342/abc.jpg"
    assert tmdb_poster_url(None) is None


def test_network_error_does_not_expose_api_key():
    t = TmdbClient("SECRETKEY")
    t._session.get = MagicMock(side_effect=requests.ConnectionError(
        "Max retries exceeded with url: /3/discover/movie?api_key=SECRETKEY"))
    with pytest.raises(TmdbError) as err:
        t.discover("movie")
    assert "SECRETKEY" not in "".join(traceback.format_exception(err.value))


def test_failed_trailer_lookup_is_retried_not_remembered():
    t = TmdbClient("dummy")
    t.trailer_url = MagicMock(side_effect=[TmdbError("down"), "https://youtu.be/x"])
    with pytest.raises(TmdbError):
        cached_tmdb_trailer(t, "movie", "550")
    assert cached_tmdb_trailer(t, "movie", "550") == "https://youtu.be/x"


def test_min_vote_count_only_applies_to_rating_sort_and_stays_low_for_small_industries():
    assert min_vote_count("KR", "popularity") == 1
    assert min_vote_count("KR", "vote_average") > min_vote_count("NG", "vote_average") > 1
