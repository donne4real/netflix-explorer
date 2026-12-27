"""Client for the Streaming Availability API (Movie of the Night) v4.

Docs: https://docs.movieofthenight.com/
Spec: https://github.com/movieofthenight/streaming-availability-api

Two ways to authenticate:
  - API key from https://developers.movieofthenight.com/  -> header X-API-Key
  - API key from RapidAPI                                  -> header X-RapidAPI-Key
"""
from __future__ import annotations

import threading
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

import requests
import streamlit as st

DIRECT_BASE_URL = "https://api.movieofthenight.com/v4"
RAPIDAPI_BASE_URL = "https://streaming-availability.p.rapidapi.com"
RAPIDAPI_HOST = "streaming-availability.p.rapidapi.com"

NETFLIX = "netflix"
RETRYABLE_STATUSES = (429, 500, 502, 503, 504)
MAX_RETRIES = 2

# ISO 639-2/B/T common language codes -> readable display names
ISO_LANG_NAMES: dict[str, str] = {
    "eng": "English", "spa": "Spanish", "fra": "French", "fre": "French",
    "deu": "German", "ger": "German", "ita": "Italian", "por": "Portuguese",
    "jpn": "Japanese", "kor": "Korean", "zho": "Chinese", "chi": "Chinese",
    "cmn": "Mandarin", "yue": "Cantonese", "hin": "Hindi", "ara": "Arabic",
    "tur": "Turkish", "pol": "Polish", "rus": "Russian", "nld": "Dutch",
    "dut": "Dutch", "swe": "Swedish", "dan": "Danish", "nor": "Norwegian",
    "fin": "Finnish", "tha": "Thai", "ind": "Indonesian", "vie": "Vietnamese",
    "fil": "Filipino", "tgl": "Tagalog", "yor": "Yorùbá", "ibo": "Igbo",
    "hau": "Hausa", "swa": "Swahili", "zul": "Zulu", "xho": "Xhosa",
    "afr": "Afrikaans", "amh": "Amharic", "tam": "Tamil", "tel": "Telugu",
    "mal": "Malayalam", "ben": "Bengali", "mar": "Marathi", "pan": "Punjabi",
    "heb": "Hebrew", "ell": "Greek", "gre": "Greek", "ces": "Czech",
    "cze": "Czech", "hun": "Hungarian", "ron": "Romanian", "rum": "Romanian",
    "ukr": "Ukrainian", "msa": "Malay", "may": "Malay", "fas": "Persian",
    "per": "Persian", "urd": "Urdu",
}

QUALITY_LABELS: dict[str, str] = {
    "uhd": "4K UHD",
    "qhd": "QHD",
    "hd": "HD",
    "sd": "SD",
}

# ISO 3166-1 alpha-2 (lowercase, MOTN) -> ISO 3166-1 alpha-3 (Plotly choropleth)
ALPHA2_TO_ALPHA3: dict[str, str] = {
    "ae": "ARE", "ar": "ARG", "at": "AUT", "au": "AUS", "az": "AZE",
    "be": "BEL", "bg": "BGR", "bo": "BOL", "br": "BRA", "ca": "CAN",
    "ch": "CHE", "cl": "CHL", "co": "COL", "cr": "CRI", "cy": "CYP",
    "cz": "CZE", "de": "DEU", "dk": "DNK", "ec": "ECU", "ee": "EST",
    "eg": "EGY", "es": "ESP", "fi": "FIN", "fr": "FRA", "gb": "GBR",
    "gr": "GRC", "gt": "GTM", "hk": "HKG", "hn": "HND", "hr": "HRV",
    "hu": "HUN", "id": "IDN", "ie": "IRL", "il": "ISR", "in": "IND",
    "is": "ISL", "it": "ITA", "jp": "JPN", "ke": "KEN", "kr": "KOR",
    "lt": "LTU", "lu": "LUX", "lv": "LVA", "ma": "MAR", "md": "MDA",
    "mk": "MKD", "mx": "MEX", "my": "MYS", "ng": "NGA", "nl": "NLD",
    "no": "NOR", "nz": "NZL", "pa": "PAN", "pe": "PER", "ph": "PHL",
    "pl": "POL", "pt": "PRT", "qa": "QAT", "ro": "ROU", "rs": "SRB",
    "ru": "RUS", "sa": "SAU", "se": "SWE", "sg": "SGP", "si": "SVN",
    "sk": "SVK", "sv": "SLV", "th": "THA", "tr": "TUR", "tw": "TWN",
    "ua": "UKR", "us": "USA", "ve": "VEN", "vn": "VNM", "za": "ZAF",
}


class ApiError(Exception):
    """Expected API failure (auth, quota, http error) with a user-friendly message."""


class NotFoundError(ApiError):
    """The title isn't in the database (404): a definite answer, unlike a quota or network error."""


class VisitorLimitError(ApiError):
    """This visitor has used their share of the app's API quota."""


class StreamingAvailabilityClient:
    """One instance per visitor session: `max_requests` caps how much of the shared key's
    quota that session can use. Responses are still cached across all visitors."""

    def __init__(self, api_key: str, use_rapidapi: bool = False, max_requests: int | None = None) -> None:
        if use_rapidapi:
            self.base_url = RAPIDAPI_BASE_URL
            headers = {"X-RapidAPI-Key": api_key, "X-RapidAPI-Host": RAPIDAPI_HOST}
        else:
            self.base_url = DIRECT_BASE_URL
            headers = {"X-API-Key": api_key}
        self._headers = dict(headers)
        self._session = requests.Session()
        self._session.headers.update(self._headers)
        self._local = threading.local()
        self._lock = threading.Lock()
        self.request_count = 0
        self.max_requests = max_requests
        self._quota_remaining: int | None = None  # as reported by the API, when it does

    @property
    def calls_left(self) -> int | None:
        """Requests left before the visitor limit or the API quota is hit; None if unknown."""
        limits = [self._quota_remaining]
        if self.max_requests is not None:
            limits.append(max(self.max_requests - self.request_count, 0))
        return min((n for n in limits if n is not None), default=None)

    def _get_session(self) -> requests.Session:
        """Return the main-thread session (preserving test mockability) or a
        thread-local session when called concurrently from worker threads."""
        if threading.current_thread() is threading.main_thread():
            return self._session
        sess = getattr(self._local, "session", None)
        if sess is None:
            sess = requests.Session()
            sess.headers.update(self._headers)
            self._local.session = sess
        return sess

    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        params = {k: v for k, v in (params or {}).items() if v not in (None, "")}
        sess = self._get_session()
        resp = None
        for attempt in range(MAX_RETRIES + 1):
            try:
                with self._lock:
                    if self.max_requests is not None and self.request_count >= self.max_requests:
                        raise VisitorLimitError(
                            f"You've reached this visit's limit of {self.max_requests} catalog lookups. "
                            "Searches you've already run still work, or use your own free API key.")
                    self.request_count += 1
                resp = sess.get(f"{self.base_url}{path}", params=params, timeout=30)
            except requests.RequestException as exc:
                raise ApiError(f"Network error calling the API: {exc}") from exc
            remaining = str(resp.headers.get("X-RateLimit-Requests-Remaining", ""))
            if remaining.isdigit():
                self._quota_remaining = int(remaining)
            if resp.status_code in RETRYABLE_STATUSES and attempt < MAX_RETRIES:
                time.sleep(2 ** attempt)  # backoff: 1s, 2s
                continue
            break
        if resp.status_code in (401, 403):
            raise ApiError(
                "API key rejected (401/403). Check the key, and whether "
                "'key is from RapidAPI' matches where you got it."
            )
        if resp.status_code == 404:
            raise NotFoundError(f"Not found ({path}). The title may not exist in the database.")
        if resp.status_code == 429:
            raise ApiError("Rate limit / daily quota exceeded. Free tiers are limited — retry later.")
        if resp.status_code >= 400:
            raise ApiError(f"API error {resp.status_code}: {resp.text[:300]}")
        return resp.json()

    def get_countries(self) -> dict[str, Any]:
        return self._get("/countries")

    def get_genres(self) -> list[dict[str, Any]]:
        return self._get("/genres")

    def search_by_title(self, title: str, country: str, show_type: str | None = None) -> list[dict]:
        return self._get(
            "/shows/search/title",
            {"title": title, "country": country, "show_type": show_type, "series_granularity": "show"},
        )

    def get_show(self, show_id: str, country: str | None = None) -> dict:
        # show_id can be the API id, an IMDb id ("tt0068646") or a TMDB id ("movie/550", "tv/1399")
        return self._get(
            f"/shows/{quote(str(show_id), safe='')}",
            {"country": country, "series_granularity": "show"},
        )

    def search_by_filters(self, country: str, catalogs: str = NETFLIX, cursor: str | None = None, **filters) -> dict:
        return self._get(
            "/shows/search/filters",
            {
                "country": country,
                "catalogs": catalogs,
                "genres": filters.get("genres"),
                "genres_relation": filters.get("genres_relation"),
                "show_type": filters.get("show_type"),
                "rating_min": filters.get("rating_min"),
                "rating_max": filters.get("rating_max"),
                "year_min": filters.get("year_min"),
                "year_max": filters.get("year_max"),
                "show_original_language": filters.get("original_language"),
                "keyword": filters.get("keyword"),
                "order_by": filters.get("order_by"),
                "order_direction": filters.get("order_direction"),
                "cursor": cursor,
                "series_granularity": "show",
            },
        )

    def get_top_shows(self, country: str, service: str = NETFLIX, show_type: str | None = None) -> list[dict]:
        return self._get("/shows/top", {"country": country, "service": service, "show_type": show_type})

    def get_changes(self, country: str, change_type: str, cursor: str | None = None, **kwargs) -> dict:
        return self._get(
            "/changes",
            {
                "country": country,
                "catalogs": kwargs.get("catalogs", NETFLIX),
                "change_type": change_type,
                "item_type": kwargs.get("item_type", "show"),
                "show_type": kwargs.get("show_type"),
                "from": kwargs.get("from_ts"),
                "to": kwargs.get("to_ts"),
                "include_unknown_dates": "true",
                "cursor": cursor,
                "order_direction": kwargs.get("order_direction"),
            },
        )


# --------------------------------------------------------------------- #
# Streamlit-cached helpers (protect the free-tier quota)
# --------------------------------------------------------------------- #
@st.cache_data(ttl=24 * 3600, show_spinner=False)
def cached_countries(_client: StreamingAvailabilityClient) -> dict:
    return _client.get_countries()


@st.cache_data(ttl=24 * 3600, show_spinner=False)
def cached_genres(_client: StreamingAvailabilityClient) -> list[dict]:
    return _client.get_genres()


@st.cache_data(ttl=600, show_spinner=False)
def cached_title_search(_client: StreamingAvailabilityClient, title: str, country: str) -> list[dict]:
    return _client.search_by_title(title, country)


@st.cache_data(ttl=1800, show_spinner=False)
def cached_show(_client: StreamingAvailabilityClient, show_id: str, country: str | None = None) -> dict:
    return _client.get_show(show_id, country)


@st.cache_data(ttl=1800, show_spinner=False)
def _cached_show_or_none(_client: StreamingAvailabilityClient, show_id: str, country: str | None = None) -> dict | None:
    """Cached get_show returning None for titles not in MOTN. Other errors raise, so aren't cached."""
    try:
        return _client.get_show(show_id, country)
    except NotFoundError:
        return None


@st.cache_data(ttl=60, show_spinner=False)
def _lookup_show_cached(_client: StreamingAvailabilityClient, show_id: str,
                        country: str | None = None) -> tuple[dict | None, str | None]:
    try:
        return _cached_show_or_none(_client, show_id, country), None
    except VisitorLimitError:
        raise  # never cached: the cache is shared with visitors who still have calls left
    except ApiError as exc:
        return None, str(exc)


def lookup_show(client: StreamingAvailabilityClient, show_id: str,
                country: str | None = None) -> tuple[dict | None, str | None]:
    """Return (show, error). (None, None) means the title doesn't exist; an error means it
    couldn't be checked. Errors are kept for only 60s: long enough that reruns don't hammer
    a failing API, short enough to recover quickly."""
    try:
        return _lookup_show_cached(client, show_id, country)
    except VisitorLimitError as exc:
        return None, str(exc)


@st.cache_data(ttl=600, show_spinner=False)
def cached_filter_search(_client: StreamingAvailabilityClient, cursor: str | None = None, **kwargs) -> dict:
    return _client.search_by_filters(cursor=cursor, **kwargs)


@st.cache_data(ttl=600, show_spinner=False)
def cached_changes(_client: StreamingAvailabilityClient, cursor: str | None = None, **kwargs) -> dict:
    return _client.get_changes(cursor=cursor, **kwargs)


@st.cache_data(ttl=3600, show_spinner=False)
def cached_top_shows(_client: StreamingAvailabilityClient, country: str,
                     service: str = NETFLIX, show_type: str | None = None) -> list[dict]:
    return _client.get_top_shows(country, service, show_type)


# --------------------------------------------------------------------- #
# plain-data helpers
# --------------------------------------------------------------------- #
def bucket_now_ts(step_seconds: int = 900, now_ts: int | None = None) -> int:
    """Round current UTC timestamp down to `step_seconds` (default 15 min)
    so `/changes` queries actually hit Streamlit's cache instead of busting every second."""
    ts = int(datetime.now(tz=timezone.utc).timestamp()) if now_ts is None else int(now_ts)
    if step_seconds <= 1:
        return ts
    return (ts // step_seconds) * step_seconds


def netflix_option_for_country(show: dict, country_code: str) -> dict | None:
    """Return the Netflix streaming option for a country, or None."""
    for opt in (show.get("streamingOptions") or {}).get(country_code, []):
        if (opt.get("service") or {}).get("id") == NETFLIX:
            return opt
    return None


# Best way to watch first: no extra payment, then paying per title
ACCESS_ORDER = ("free", "subscription", "addon", "rent", "buy")


def other_services(show: dict, country_code: str) -> list[dict]:
    """Non-Netflix services carrying a show in a country, each once, cheapest access first."""
    options = [
        opt for opt in (show.get("streamingOptions") or {}).get(country_code, [])
        if opt.get("type") in ACCESS_ORDER and (opt.get("service") or {}).get("id") not in (None, NETFLIX)
    ]
    options.sort(key=lambda opt: ACCESS_ORDER.index(opt["type"]))
    best: dict[str, dict] = {}
    for opt in options:
        service = opt["service"]
        best.setdefault(service["id"], {
            "name": service.get("name") or service["id"], "access": opt["type"], "link": opt.get("link") or "",
        })
    return list(best.values())


def poster_url(show: dict) -> str | None:
    posters = (show.get("imageSet") or {}).get("verticalPoster") or {}
    for size in ("w360", "w480", "w240", "w600", "w720"):
        if posters.get(size):
            return posters[size]
    return None


def show_year(show: dict) -> str:
    year = show.get("releaseYear") or show.get("firstAirYear")
    return str(year) if year else "—"


def genre_names(show: dict) -> list[str]:
    return [g.get("name", "") for g in show.get("genres", []) if g.get("name")]


def format_runtime(show: dict) -> str:
    """Format movie runtime ('1h 58m') or series length ('3 seasons · 26 eps')."""
    if show.get("showType") == "movie":
        mins = show.get("runtime")
        if not mins or mins <= 0:
            return ""
        h, m = divmod(int(mins), 60)
        return f"{h}h {m}m" if h else f"{m}m"
    seasons = show.get("seasonCount")
    episodes = show.get("episodeCount")
    parts = []
    if seasons:
        parts.append(f"{seasons} season" + ("s" if seasons != 1 else ""))
    if episodes:
        parts.append(f"{episodes} eps")
    return " · ".join(parts)


def quality_label(opt: dict | None) -> str:
    if not opt:
        return ""
    q = (opt.get("quality") or "").lower()
    return QUALITY_LABELS.get(q, q.upper() if q else "")


def _locale_name(locale: dict | None) -> str:
    if not locale or not isinstance(locale, dict):
        return ""
    code = (locale.get("language") or "").lower()
    if not code:
        return ""
    return ISO_LANG_NAMES.get(code, code.upper())


def audio_languages(opt: dict | None) -> list[str]:
    """Deduplicated readable audio language names for a streaming option."""
    if not opt:
        return []
    seen: list[str] = []
    for loc in opt.get("audios") or []:
        name = _locale_name(loc)
        if name and name not in seen:
            seen.append(name)
    return seen


def subtitle_languages(opt: dict | None) -> list[str]:
    """Deduplicated readable subtitle language names for a streaming option."""
    if not opt:
        return []
    seen: list[str] = []
    for sub in opt.get("subtitles") or []:
        loc = sub.get("locale") if isinstance(sub, dict) else None
        name = _locale_name(loc)
        if name and name not in seen:
            seen.append(name)
    return seen


def expiry_label(opt: dict | None) -> str:
    """Human-readable leaving-soon string, using exact expiresOn date when available."""
    if not opt or not opt.get("expiresSoon"):
        return ""
    exp = opt.get("expiresOn")
    if exp:
        date_str = datetime.fromtimestamp(int(exp), tz=timezone.utc).strftime("%b %d, %Y")
        return f"Leaving {date_str}"
    return "Leaving soon"


def alpha2_to_alpha3(country_code: str) -> str | None:
    return ALPHA2_TO_ALPHA3.get((country_code or "").lower())
