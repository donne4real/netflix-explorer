"""Unit tests for api_client (offline, mocked HTTP)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from unittest.mock import MagicMock

import pytest

import api_client
from api_client import (
    ApiError, StreamingAvailabilityClient, alpha2_to_alpha3, audio_languages,
    bucket_now_ts, expiry_label, format_runtime, genre_names,
    netflix_option_for_country, poster_url, quality_label, show_year,
    subtitle_languages,
)


def make_client(status: int = 200, payload=None, use_rapidapi: bool = False) -> StreamingAvailabilityClient:
    client = StreamingAvailabilityClient("dummy-key", use_rapidapi=use_rapidapi)
    resp = MagicMock()
    resp.status_code = status
    resp.json.return_value = payload if payload is not None else {}
    resp.text = str(payload)
    client._session.get = MagicMock(return_value=resp)
    return client


def test_auth_headers_and_base_urls():
    direct = make_client()
    assert direct._session.headers["X-API-Key"] == "dummy-key"
    assert direct.base_url.endswith("/v4")

    rapid = make_client(use_rapidapi=True)
    assert rapid._session.headers["X-RapidAPI-Key"] == "dummy-key"
    assert "rapidapi" in rapid.base_url


def test_search_by_filters_params():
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
    assert "rating_max" not in params
    assert params["series_granularity"] == "show"
    assert client.request_count == 1


def test_get_changes_and_top_shows_params():
    client = make_client(payload={"changes": [], "shows": {}})
    client.get_changes(country="de", change_type="expiring", from_ts=100, to_ts=200, show_type="movie")
    params = client._session.get.call_args.kwargs["params"]
    assert params["change_type"] == "expiring"
    assert params["from"] == 100 and params["to"] == 200
    assert params["include_unknown_dates"] == "true"

    client2 = make_client(payload=[])
    client2.get_top_shows("us", "netflix", "series")
    assert client2._session.get.call_args.args[0].endswith("/shows/top")
    assert client2._session.get.call_args.kwargs["params"] == {
        "country": "us", "service": "netflix", "show_type": "series",
    }


def test_tmdb_id_url_encoded():
    client = make_client(payload={"id": "movie/550"})
    client.get_show("movie/550", "us")
    assert client._session.get.call_args.args[0].endswith("/shows/movie%2F550")


@pytest.mark.parametrize("status", [401, 403, 404, 429, 500])
def test_error_mapping(status: int, monkeypatch):
    monkeypatch.setattr(api_client.time, "sleep", lambda _: None)
    with pytest.raises(ApiError):
        make_client(status=status).get_genres()


def test_retry_on_429_then_success(monkeypatch):
    monkeypatch.setattr(api_client.time, "sleep", lambda _: None)
    client = make_client()
    r429 = MagicMock(status_code=429, text="rate limited")
    r200 = MagicMock(status_code=200)
    r200.json.return_value = {"ok": True}
    client._session.get = MagicMock(side_effect=[r429, r200])
    assert client.get_genres() == {"ok": True}
    assert client.request_count == 2


def test_thread_local_sessions_are_isolated():
    client = StreamingAvailabilityClient("dummy-key")
    with ThreadPoolExecutor(max_workers=4) as pool:
        sessions = list(pool.map(lambda _: client._get_session(), range(4)))
    for sess in sessions:
        assert sess is not client._session
        assert sess.headers["X-API-Key"] == "dummy-key"


def test_bucket_now_ts():
    assert bucket_now_ts(900, now_ts=1_700_000_555) == (1_700_000_555 // 900) * 900
    assert bucket_now_ts(900, now_ts=1_700_000_555) == bucket_now_ts(900, now_ts=1_700_000_556)


def test_data_and_media_helpers():
    show = {
        "title": "Dark", "showType": "series", "firstAirYear": 2017, "rating": 85,
        "seasonCount": 3, "episodeCount": 26,
        "genres": [{"id": "drama", "name": "Drama"}, {"id": "scifi", "name": "Sci-Fi"}],
        "imageSet": {"verticalPoster": {"w240": "http://img/240.jpg", "w480": "http://img/480.jpg"}},
        "streamingOptions": {
            "de": [{
                "service": {"id": "netflix"},
                "type": "subscription",
                "quality": "uhd",
                "link": "http://nf/de",
                "expiresSoon": True,
                "expiresOn": 1797724800,  # 2026-12-20 UTC
                "audios": [{"language": "deu"}, {"language": "eng"}, {"language": "deu"}],
                "subtitles": [
                    {"closedCaptions": True, "locale": {"language": "eng"}},
                    {"closedCaptions": False, "locale": {"language": "yor"}},
                ],
            }],
            "us": [{"service": {"id": "prime"}, "type": "subscription", "link": "http://amzn"}],
        },
    }
    opt = netflix_option_for_country(show, "de")
    assert opt is not None and opt["link"] == "http://nf/de"
    assert netflix_option_for_country(show, "us") is None
    assert poster_url(show) == "http://img/480.jpg"
    assert show_year(show) == "2017"
    assert genre_names(show) == ["Drama", "Sci-Fi"]
    assert format_runtime(show) == "3 seasons · 26 eps"
    assert format_runtime({"showType": "movie", "runtime": 125}) == "2h 5m"
    assert format_runtime({"showType": "movie", "runtime": 48}) == "48m"
    assert quality_label(opt) == "4K UHD"
    assert audio_languages(opt) == ["German", "English"]
    assert subtitle_languages(opt) == ["English", "Yorùbá"]
    assert expiry_label(opt) == "Leaving Dec 20, 2026"
    assert alpha2_to_alpha3("ng") == "NGA"
    assert alpha2_to_alpha3("us") == "USA"


def test_lookup_show_reports_transient_failure_separately_from_missing():
    client = make_client()
    client.get_show = MagicMock(side_effect=ApiError("quota"))
    assert api_client.lookup_show(client, "show-1", "us") == (None, "quota")

    missing = make_client(status=404)
    assert api_client.lookup_show(missing, "show-2", "us") == (None, None)


def test_lookup_show_recovers_once_short_failure_cache_expires():
    client = make_client()
    client.get_show = MagicMock(side_effect=[ApiError("quota"), {"id": "show-1"}])
    api_client.lookup_show(client, "show-1", "us")
    api_client.lookup_show(client, "show-1", "us")
    assert client.get_show.call_count == 1  # brief cooldown: reruns don't hammer the API

    api_client._lookup_show_cached.clear()  # stands in for the 60-second expiry
    assert api_client.lookup_show(client, "show-1", "us") == ({"id": "show-1"}, None)


def test_visitor_limit_stops_requests_before_they_are_sent():
    client = make_client(payload=[])
    client.max_requests = 1
    client.get_genres()
    assert client.calls_left == 0
    with pytest.raises(api_client.VisitorLimitError):
        client.get_genres()
    assert client._session.get.call_count == 1


def test_one_visitors_limit_is_not_cached_for_other_visitors():
    limited, fresh = make_client(), make_client(payload={"id": "show-1"})
    limited.max_requests = 0
    show, error = api_client.lookup_show(limited, "show-1", "us")
    assert show is None and "limit" in error
    assert api_client.lookup_show(fresh, "show-1", "us") == ({"id": "show-1"}, None)


def test_calls_left_uses_the_quota_reported_by_the_api():
    client = make_client(payload=[])
    assert client.calls_left is None
    client._session.get.return_value.headers = {"X-RateLimit-Requests-Remaining": "7"}
    client.get_genres()
    assert client.calls_left == 7


def test_other_services_lists_each_service_once_with_cheapest_access_first():
    def opt(sid, kind):
        return {"service": {"id": sid, "name": sid.title()}, "type": kind, "link": f"https://{sid}/{kind}"}

    show = {"streamingOptions": {"us": [
        opt("apple", "buy"), opt("prime", "rent"), opt("prime", "subscription"), opt("netflix", "subscription"),
    ]}}
    assert api_client.other_services(show, "us") == [
        {"name": "Prime", "access": "subscription", "link": "https://prime/subscription"},
        {"name": "Apple", "access": "buy", "link": "https://apple/buy"},
    ]
    assert api_client.other_services(show, "gb") == []
