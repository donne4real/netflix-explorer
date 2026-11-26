"""Offline smoke tests for api_client / tmdb_client (no network, no API key).

Run: python test_client.py
"""
from __future__ import annotations

from unittest.mock import MagicMock

from api_client import (
    ApiError, StreamingAvailabilityClient, genre_names,
    netflix_option_for_country, poster_url, show_year,
)
from tmdb_client import TmdbClient, TmdbError


def make_client(status=200, payload=None, use_rapidapi=False):
    client = StreamingAvailabilityClient("dummy-key", use_rapidapi=use_rapidapi)
    resp = MagicMock()
    resp.status_code = status
    resp.json.return_value = payload if payload is not None else {}
    resp.text = str(payload)
    client._session.get = MagicMock(return_value=resp)
    return client


# 1. Auth headers: direct vs RapidAPI
c = make_client()
assert "X-API-Key" in c._session.headers and c.base_url.endswith("/v4")
c_rapid = make_client(use_rapidapi=True)
assert "X-RapidAPI-Key" in c_rapid._session.headers and "rapidapi" in c_rapid.base_url
print("✅ auth headers & base URLs")

# 2. search_by_filters builds correct query params
client = make_client(payload={"shows": [], "hasMore": False})
client.search_by_filters(
    country="us", genres="drama,comedy", genres_relation="and", show_type="series",
    rating_min=70, year_min=2015, year_max=2024, original_language="ko",
    order_by="rating", order_direction="desc",
)
url = client._session.get.call_args.args[0]
params = client._session.get.call_args.kwargs["params"]
assert url.endswith("/shows/search/filters")
assert params["country"] == "us"
assert params["catalogs"] == "netflix"
assert params["genres"] == "drama,comedy"
assert params["show_original_language"] == "ko"
assert "rating_max" not in params  # empty params dropped
assert params["series_granularity"] == "show"
print("✅ search_by_filters params:", params)

# 3. get_changes builds correct window params
client = make_client(payload={"changes": [], "shows": {}})
client.get_changes(country="de", change_type="expiring", from_ts=100, to_ts=200, show_type="movie")
params = client._session.get.call_args.kwargs["params"]
assert params["change_type"] == "expiring"
assert params["item_type"] == "show"
assert params["from"] == 100 and params["to"] == 200
assert params["include_unknown_dates"] == "true"
print("✅ get_changes params:", params)

# 4. TMDB-style id gets URL-encoded in the path
client = make_client(payload={"id": "movie/550"})
client.get_show("movie/550", "us")
url = client._session.get.call_args.args[0]
assert url.endswith("/shows/movie%2F550"), url
print("✅ tmdb id URL-encoded:", url)

# 5. Error mapping
for status in (401, 403, 404, 429, 500):
    try:
        make_client(status=status).get_genres()
        raise AssertionError(f"status {status} should raise ApiError")
    except ApiError:
        pass
print("✅ error mapping for 401/403/404/429/500")

# 6. Data helpers
show = {
    "title": "Dark", "showType": "series", "firstAirYear": 2017, "rating": 85,
    "genres": [{"id": "drama", "name": "Drama"}, {"id": "scifi", "name": "Sci-Fi"}],
    "imageSet": {"verticalPoster": {"w240": "http://img/240.jpg", "w480": "http://img/480.jpg"}},
    "streamingOptions": {
        "de": [{"service": {"id": "netflix"}, "type": "subscription", "link": "http://nf/de"}],
        "us": [{"service": {"id": "prime"}, "type": "subscription", "link": "http://amzn"}],
    },
}
assert netflix_option_for_country(show, "de")["link"] == "http://nf/de"
assert netflix_option_for_country(show, "us") is None  # prime only
assert netflix_option_for_country(show, "jp") is None
assert poster_url(show) == "http://img/480.jpg"  # prefers w480 over w240
assert show_year(show) == "2017"
assert genre_names(show) == ["Drama", "Sci-Fi"]
print("✅ data helpers")

# 7. TMDB client param handling + error mapping
t = TmdbClient("dummy")
resp = MagicMock(status_code=200)
resp.json.return_value = {"results": [{"id": 1}, {"id": 2}]}
t._session.get = MagicMock(return_value=resp)
assert len(t.similar("movie", 550)) == 2
assert t._session.get.call_args.kwargs["params"]["api_key"] == "dummy"
resp.status_code = 401
try:
    t.recommendations("tv", 1399)
    raise AssertionError("should raise TmdbError")
except TmdbError:
    pass
print("✅ tmdb client")

# 8. Retry logic: 429 -> backoff -> success
import api_client
api_client.time.sleep = lambda s: None  # don't slow the test
client = make_client()
resp429 = MagicMock(status_code=429)
resp429.text = "rate limited"
resp200 = MagicMock(status_code=200)
resp200.json.return_value = {"ok": True}
client._session.get = MagicMock(side_effect=[resp429, resp200])
assert client.get_genres() == {"ok": True}
assert client._session.get.call_count == 2
print("✅ retry on 429 (backoff then success)")

# 9. Top 10 params
client = make_client(payload=[])
client.get_top_shows("us", "netflix", "series")
url = client._session.get.call_args.args[0]
params = client._session.get.call_args.kwargs["params"]
assert url.endswith("/shows/top")
assert params == {"country": "us", "service": "netflix", "show_type": "series"}
print("✅ get_top_shows params:", params)

# 10. Watchlist roundtrip with a temp file
from pathlib import Path
import watchlist as wl_mod
from watchlist import add_to_watchlist, load_watchlist, remove_from_watchlist

wl_mod.WATCHLIST_FILE = Path("test_watchlist_tmp.json")
wl_mod.WATCHLIST_FILE.unlink(missing_ok=True)
try:
    fake_show = {"id": "show-1", "title": "Dark", "showType": "series",
                 "firstAirYear": 2017, "imdbId": "tt5753856", "tmdbId": "tv/70523",
                 "genres": [{"id": "drama", "name": "Drama"}]}
    items = add_to_watchlist(fake_show)
    assert len(items) == 1 and items[0]["id"] == "show-1" and items[0]["year"] == 2017
    add_to_watchlist(fake_show)  # duplicate add is a no-op
    assert len(load_watchlist()) == 1
    assert remove_from_watchlist("show-1") == []
    assert load_watchlist() == []
finally:
    wl_mod.WATCHLIST_FILE.unlink(missing_ok=True)
print("✅ watchlist add/dedupe/remove roundtrip")

# 11. TMDB discover + genre mapping
from tmdb_client import motn_genres_to_tmdb
assert motn_genres_to_tmdb(["crime"], "movie") == [80]
assert motn_genres_to_tmdb(["crime", "drama"], "tv") == [80, 18]
assert motn_genres_to_tmdb(["action"], "tv") == [10759]
assert motn_genres_to_tmdb(["horror"], "tv") == []          # no TV equivalent
assert motn_genres_to_tmdb(["not_a_genre"], "movie") == []  # unknown ids skipped

t2 = TmdbClient("dummy")
resp2 = MagicMock(status_code=200)
resp2.json.return_value = {"results": [{"id": 42}]}
t2._session.get = MagicMock(return_value=resp2)
out = t2.discover("movie", with_origin_country="NG", with_genres="80", vote_count_gte=5)
assert out == [{"id": 42}]
url = t2._session.get.call_args.args[0]
params = t2._session.get.call_args.kwargs["params"]
assert url.endswith("/discover/movie")
assert params["with_origin_country"] == "NG"
assert params["with_genres"] == "80"
assert params["sort_by"] == "popularity.desc"  # default
print("✅ tmdb discover + genre mapping")

print("\n🎉 All offline tests passed.")
