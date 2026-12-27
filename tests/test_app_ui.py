"""Headless Streamlit UI smoke tests using streamlit.testing.v1.AppTest (no network)."""
from __future__ import annotations

from contextlib import ExitStack, contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from api_client import ApiError
from tmdb_client import TmdbError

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


def _boot_app(monkeypatch, stored: str | None = None) -> AppTest:
    # AppTest has no browser; `stored` is what the visitor's localStorage would send back
    monkeypatch.setattr("browser_storage._component", lambda **_: SimpleNamespace(stored=stored))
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
        at.button(key="wl_check").click().run()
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


def _search_mood(at, prompt):
    at.text_input(key="mood_prompt_input").input(prompt)
    at.button(key="FormSubmitter:mood_form-✨ Discover").click().run()
    assert not at.exception


def test_no_deprecated_width_argument():
    assert "use_container_width" not in Path(APP_PATH).read_text(encoding="utf-8")


def test_public_visitors_get_a_call_limit_and_a_low_quota_warning(monkeypatch):
    with _mock_api():
        at = _boot_app(monkeypatch)
        at.secrets["MAX_CALLS_PER_VISITOR"] = "5"
        at.run()
        assert at.session_state["client"].max_requests == 5
        assert "5 catalog lookups left" in _texts(at.sidebar.warning)

        at.text_input(key="own_motn_key").input("my-key").run()
        assert at.session_state["client"].max_requests is None
        assert not at.sidebar.warning
    assert not at.exception


def test_local_use_has_no_call_limit(monkeypatch, tmp_path):
    monkeypatch.setattr("watchlist.WATCHLIST_FILE", tmp_path / "watchlist.json")
    with _mock_api():
        at = _boot_app(monkeypatch)
        monkeypatch.delenv("NETFLIX_EXPLORER_CLOUD")
        at.run()
    assert at.session_state["client"].max_requests is None


def test_shared_quota_is_not_spent_on_watchlist_until_asked(monkeypatch):
    calls = []

    def get_show(show_id, country=None):
        calls.append(show_id)
        return MOCK_SHOW

    with _mock_api(get_show=get_show):
        at = _boot_app(monkeypatch)
        at.session_state["watchlist"] = [{"id": "show-100", "title": "King of Boys"}]
        at.run()
        assert calls == []
        assert at.button(key="wlplain_show-100")
        at.button(key="wl_check").click().run()
        assert calls == ["show-100"]
        assert at.button(key="wlbtn_wl_show-100")
    assert not at.exception


def test_origin_search_checks_ten_titles_at_a_time_and_loads_more(monkeypatch):
    checked, pages = [], []

    def get_show(show_id, country=None):
        checked.append(show_id)
        return {**MOCK_SHOW, "id": show_id}

    def discover(media_type, **params):
        pages.append(params["page"])
        return [{"id": params["page"] * 100 + i} for i in range(20 if params["page"] == 1 else 3)]

    with _mock_api(get_show=get_show), patch("tmdb_client.TmdbClient.discover", side_effect=discover):
        at = _boot_app(monkeypatch)
        at.run()
        _search_mood(at, "Nigerian movie")
        assert len(checked) == 10
        at.button(key="mood_more").click().run()
        assert len(set(checked)) == 20
        at.button(key="mood_more").click().run()
        assert len(at.session_state["mood_state"]["shows"]) == 23
    assert not at.exception
    assert pages == [1, 2]  # one TMDB page serves two batches
    assert "mood_more" not in [b.key for b in at.button]


def test_catalog_mood_search_loads_more_and_excludes_genres(monkeypatch):
    def show(n, genre):
        return {**MOCK_SHOW, "id": f"s{n}", "genres": [{"id": "comedy"}, {"id": genre}]}

    def search(cursor=None, **_):
        if cursor:
            return {"shows": [show(3, "drama")], "hasMore": False}
        return {"shows": [show(1, "drama"), show(2, "horror")], "hasMore": True, "nextCursor": "c2"}

    with _mock_api(search_by_filters=search):
        at = _boot_app(monkeypatch)
        at.run()
        _search_mood(at, "comedy that is not scary")
        assert [s["id"] for s in at.session_state["mood_state"]["shows"]] == ["s1"]
        at.button(key="mood_more").click().run()
    assert not at.exception
    assert [s["id"] for s in at.session_state["mood_state"]["shows"]] == ["s1", "s3"]


def test_trailer_error_is_shown_and_can_be_retried(monkeypatch):
    with (
        _mock_api(get_top_shows=[MOCK_SHOW]),
        patch("tmdb_client.TmdbClient.trailer_url", side_effect=TmdbError("TMDB is down")),
    ):
        at = _boot_app(monkeypatch)
        at.run()
        at.button(key="trbtn_top_1_show-100").click().run()
    assert not at.exception
    assert "TMDB is down" in _texts(at.error)
    assert at.button(key="trbtn_top_1_show-100")


def test_titles_not_on_netflix_show_where_to_watch(monkeypatch):
    elsewhere = {**MOCK_SHOW, "streamingOptions": {"us": [
        {"service": {"id": "prime", "name": "Prime Video"}, "type": "subscription", "link": "https://prime/x"}]}}
    with _mock_api(get_show=elsewhere, search_by_title=[elsewhere]):
        at = _boot_app(monkeypatch)
        at.session_state["watchlist"] = [{"id": "show-100", "title": "King of Boys"}]
        at.run()
        at.button(key="wl_check").click().run()
        assert _texts(at.markdown).count("[Prime Video](https://prime/x)") == 1
        at.text_input(key="cmp_q").input("King")
        at.button(key="FormSubmitter:cmp_search_form-🔍 Search").click().run()
        at.button(key="cmp_run").click().run()
        assert _texts(at.markdown).count("[Prime Video](https://prime/x)") == 2
    assert not at.exception


def test_diff_check_confirms_which_titles_are_exclusive(monkeypatch):
    def search(country, **_):
        return {"shows": [{**MOCK_SHOW, "id": f"{country}-{n}"} for n in (1, 2)]}

    def get_show(show_id, country=None):
        # Titles ending in 1 are on Netflix in every country, the others only at home.
        options = {country: MOCK_SHOW["streamingOptions"]["us"]} if show_id.endswith("1") else {}
        return {**MOCK_SHOW, "id": show_id, "streamingOptions": options}

    with _mock_api(search_by_filters=search, get_show=get_show):
        at = _boot_app(monkeypatch)
        at.run()
        at.radio(key="cmp_mode").set_value("⚖️ Two-Country Catalog Diff").run()
        at.button(key="diff_run").click().run()
        assert "4 API calls" in at.button(key="diff_verify").label
        at.button(key="diff_verify").click().run()
    assert not at.exception
    d = at.session_state["diff_state"]
    assert [s["id"] for s in d["only_a"]] == ["us-2"]
    assert [s["id"] for s in d["only_b"]] == ["gb-2"]
    assert {s["id"] for s in d["both"]} == {"us-1", "gb-1"}
    assert "Not on Netflix in United Kingdom (1)" in [t.label for t in at.tabs]
    assert "diff_verify" not in [b.key for b in at.button]


def test_watchlist_is_restored_from_the_browser(monkeypatch):
    with _mock_api():
        at = _boot_app(monkeypatch, stored='[{"id": "show-100", "title": "King of Boys"}]')
        at.run()
        assert at.button(key="wlplain_show-100")
        at.button(key="wlplain_show-100").click().run()
    assert not at.exception
    assert at.session_state["watchlist"] == []  # a removed title isn't restored again
