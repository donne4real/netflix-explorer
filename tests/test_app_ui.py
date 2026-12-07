"""Headless Streamlit UI smoke tests using streamlit.testing.v1.AppTest (no network)."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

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
