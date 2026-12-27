"""Headless Streamlit UI smoke tests using streamlit.testing.v1.AppTest (no network)."""
from __future__ import annotations

from contextlib import ExitStack, contextmanager
from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from api_client import ApiError

APP_PATH = str(Path(__file__).resolve().parent.parent / "app.py")

MOCK_COUNTRIES = {
    "us": {"countryCode": "us", "name": "United States"},
    "gb": {"countryCode": "gb", "name": "United Kingdom"},
    "ng": {"countryCode": "ng", "name": "Nigeria"},
}
MOCK_GENRES = [
    {"id": "action", "name": "Action"},
    {"id": "comedy", "name": "Comedy"},
    {"id": "drama", "name": "Drama"},
    {"id": "thriller", "name": "Thriller"},
]
MOCK_SHOW = {
    "id": "show-100",
    "title": "King of Boys",
    "showType": "movie",
    "releaseYear": 2018,
    "runtime": 115,
    "rating": 82,
    "imdbId": "tt9150172",
    "tmdbId": "movie/556574",
    "overview": "A businesswoman and philanthropist with a checkered past is drawn into a power struggle.",
    "directors": ["Kemi Adetiba"],
    "cast": ["Sola Sobowale", "Adesua Etomi"],
    "genres": [{"id": "crime", "name": "Crime"}, {"id": "drama", "name": "Drama"}],
    "imageSet": {"verticalPoster": {"w360": "https://example.com/poster.jpg"}},
    "streamingOptions": {
        "us": [{
            "service": {"id": "netflix"},
            "type": "subscription",
            "quality": "uhd",
            "link": "https://www.netflix.com/title/81172721",
            "expiresSoon": False,
            "availableSince": 1700000000,
            "audios": [{"language": "eng"}, {"language": "yor"}],
            "subtitles": [{"closedCaptions": True, "locale": {"language": "eng"}}],
        }],
        "ng": [{
            "service": {"id": "netflix"},
            "type": "subscription",
            "quality": "hd",
            "link": "https://www.netflix.com/title/81172721",
            "expiresSoon": False,
            "availableSince": 1700000000,
            "audios": [{"language": "eng"}],
            "subtitles": [],
        }],
    },
}


def _boot_app(monkeypatch) -> AppTest:
    monkeypatch.setenv("NETFLIX_EXPLORER_CLOUD", "1")
    at = AppTest.from_file(APP_PATH, default_timeout=15)
    at.secrets["MOTN_API_KEY"] = "test-motn-key"
    at.secrets["TMDB_API_KEY"] = "test-tmdb-key"
    return at


def test_app_boots_and_renders_all_tabs_without_exception(monkeypatch):
    with (
        patch("api_client.StreamingAvailabilityClient.get_countries", return_value=MOCK_COUNTRIES),
        patch("api_client.StreamingAvailabilityClient.get_genres", return_value=MOCK_GENRES),
        patch("api_client.StreamingAvailabilityClient.get_top_shows", return_value=[MOCK_SHOW]),
        patch("api_client.StreamingAvailabilityClient.search_by_filters", return_value={"shows": [MOCK_SHOW], "hasMore": False}),
    ):
        at = _boot_app(monkeypatch)
        at.run()
        assert not at.exception, f"App raised exception: {at.exception}"
        assert len(at.tabs) == 7


def test_mood_discovery_and_watchlist_interaction(monkeypatch):
    with (
        patch("api_client.StreamingAvailabilityClient.get_countries", return_value=MOCK_COUNTRIES),
        patch("api_client.StreamingAvailabilityClient.get_genres", return_value=MOCK_GENRES),
        patch("api_client.StreamingAvailabilityClient.get_top_shows", return_value=[MOCK_SHOW]),
        patch("api_client.StreamingAvailabilityClient.get_show", return_value=MOCK_SHOW),
        patch("tmdb_client.TmdbClient.discover", return_value=[{"id": 556574}]),
    ):
        at = _boot_app(monkeypatch)
        at.run()
        # Enter mood prompt and submit the mood form
        at.text_input(key="mood_prompt_input").input("cozy Nigerian comedy under 2 hours")
        at.button(key="FormSubmitter:mood_form-✨ Discover").click().run()
        assert not at.exception, f"Mood search raised exception: {at.exception}"
        assert "mood_state" in at.session_state
        assert len(at.session_state["mood_state"]["shows"]) == 1

        # Add the discovered show to watchlist
        at.button(key="wlbtn_mood_show-100").click().run()
        assert not at.exception, f"Watchlist toggle raised exception: {at.exception}"
        assert len(at.session_state["watchlist"]) == 1
        assert at.session_state["watchlist"][0]["id"] == "show-100"


def test_global_map_renders_plotly_choropleth(monkeypatch):
    with (
        patch("api_client.StreamingAvailabilityClient.get_countries", return_value=MOCK_COUNTRIES),
        patch("api_client.StreamingAvailabilityClient.get_genres", return_value=MOCK_GENRES),
        patch("api_client.StreamingAvailabilityClient.get_top_shows", return_value=[MOCK_SHOW]),
        patch("api_client.StreamingAvailabilityClient.search_by_title", return_value=[MOCK_SHOW]),
        patch("api_client.StreamingAvailabilityClient.get_show", return_value=MOCK_SHOW),
    ):
        at = _boot_app(monkeypatch)
        at.run()
        at.text_input(key="cmp_q").input("King of Boys")
        at.button(key="FormSubmitter:cmp_search_form-🔍 Search").click().run()
        assert not at.exception
        at.button(key="cmp_run").click().run()
        assert not at.exception, f"Global map raised exception: {at.exception}"
        assert at.session_state["cmp_full"]["id"] == "show-100"


@contextmanager
def _mock_api(**methods):
    """Patch the catalog API; keyword args override or add client methods."""
    defaults = {"get_countries": MOCK_COUNTRIES, "get_genres": MOCK_GENRES, "get_top_shows": []}
    with ExitStack() as stack:
        for name, value in {**defaults, **methods}.items():
            kw = {"side_effect": value} if callable(value) else {"return_value": value}
            stack.enter_context(patch(f"api_client.StreamingAvailabilityClient.{name}", **kw))
        yield


def _fail(*_args, **_kwargs):
    raise ApiError("quota")


def _texts(elements) -> str:
    return " ".join(str(e.value) for e in elements)


def test_watchlist_does_not_call_unchecked_titles_unavailable(monkeypatch):
    with _mock_api(get_show=_fail):
        at = _boot_app(monkeypatch)
        at.session_state["watchlist"] = [{"id": "show-100", "title": "King of Boys"}]
        at.run()
    assert not at.exception
    assert "Not on Netflix" not in _texts(at.info)
    assert "Couldn't check" in _texts(at.warning) and "King of Boys" in _texts(at.warning)


def test_origin_search_warns_when_titles_could_not_be_checked(monkeypatch):
    with _mock_api(get_show=_fail), patch("tmdb_client.TmdbClient.discover", return_value=[{"id": 1}]):
        at = _boot_app(monkeypatch)
        at.run()
        at.text_input(key="mood_prompt_input").input("Nigerian movie")
        at.button(key="FormSubmitter:mood_form-✨ Discover").click().run()
    assert not at.exception
    assert "Couldn't check 1" in _texts(at.warning)


def test_similar_shows_warns_when_titles_could_not_be_checked(monkeypatch):
    with (
        _mock_api(get_show=_fail, search_by_title=[MOCK_SHOW]),
        patch("tmdb_client.TmdbClient.recommendations", return_value=[{"id": 1}]),
        patch("tmdb_client.TmdbClient.similar", return_value=[]),
    ):
        at = _boot_app(monkeypatch)
        at.run()
        at.text_input(key="sim_q").input("King of Boys")
        at.button(key="FormSubmitter:sim_search_form-🔍 Search").click().run()
        at.button(key="sim_run").click().run()
    assert not at.exception
    assert "Couldn't check 1" in _texts(at.warning)


@pytest.mark.parametrize("prompt,expected", [
    ("Korean thriller series", {"tv/1"}),
    ("Korean crime or thriller series", {"tv/1", "tv/2"}),
])
def test_origin_search_keeps_genres_tmdb_lacks_for_tv(monkeypatch, prompt, expected):
    genres = {"tv/1": "thriller", "tv/2": "crime", "tv/3": "comedy"}

    def get_show(show_id, country=None):
        return {**MOCK_SHOW, "id": show_id, "showType": "series", "genres": [{"id": genres[show_id]}]}

    def discover(media_type, **params):
        # Like TMDB: a crime filter (80) returns only the crime title.
        return [{"id": 2}] if params.get("with_genres") == "80" else [{"id": 1}, {"id": 2}, {"id": 3}]

    with _mock_api(get_show=get_show), patch("tmdb_client.TmdbClient.discover", side_effect=discover):
        at = _boot_app(monkeypatch)
        at.run()
        at.text_input(key="mood_prompt_input").input(prompt)
        at.button(key="FormSubmitter:mood_form-✨ Discover").click().run()
    assert not at.exception
    assert {s["id"] for s in at.session_state["mood_state"]["shows"]} == expected


def test_global_map_hides_previous_title_after_new_pick(monkeypatch):
    other = {**MOCK_SHOW, "id": "show-200", "title": "Other Film"}
    with _mock_api(search_by_title=[MOCK_SHOW, other], get_show=MOCK_SHOW):
        at = _boot_app(monkeypatch)
        at.run()
        at.text_input(key="cmp_q").input("film")
        at.button(key="FormSubmitter:cmp_search_form-🔍 Search").click().run()
        at.button(key="cmp_run").click().run()
        assert "Global reach" in [m.label for m in at.metric]
        at.selectbox(key="cmp_pick").select_index(1).run()
    assert not at.exception
    assert "Global reach" not in [m.label for m in at.metric]


def test_country_diff_does_not_claim_exclusivity(monkeypatch):
    def search(country, **_):
        return {"shows": [{**MOCK_SHOW, "id": f"show-{country}"}]}

    with _mock_api(search_by_filters=search):
        at = _boot_app(monkeypatch)
        at.run()
        at.radio(key="cmp_mode").set_value("⚖️ Two-Country Catalog Diff").run()
        at.button(key="diff_run").click().run()
    assert not at.exception
    labels = [t.label for t in at.tabs] + [m.label for m in at.metric]
    assert not any("Exclusive" in x for x in labels)
    assert "Only in United States's top 20" in labels
    assert "may still be on Netflix" in _texts(at.caption)
