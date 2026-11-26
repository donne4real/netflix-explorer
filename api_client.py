"""Client for the Streaming Availability API (Movie of the Night) v4.

Docs: https://docs.movieofthenight.com/
Spec: https://github.com/movieofthenight/streaming-availability-api

Two ways to authenticate:
  - API key from https://developers.movieofthenight.com/  -> header X-API-Key
  - API key from RapidAPI                                  -> header X-RapidAPI-Key
"""
from __future__ import annotations

import time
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


class ApiError(Exception):
    """Expected API failure (auth, quota, http error) with a user-friendly message."""


class StreamingAvailabilityClient:
    def __init__(self, api_key: str, use_rapidapi: bool = False) -> None:
        if use_rapidapi:
            self.base_url = RAPIDAPI_BASE_URL
            headers = {"X-RapidAPI-Key": api_key, "X-RapidAPI-Host": RAPIDAPI_HOST}
        else:
            self.base_url = DIRECT_BASE_URL
            headers = {"X-API-Key": api_key}
        self._session = requests.Session()
        self._session.headers.update(headers)

    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        params = {k: v for k, v in (params or {}).items() if v not in (None, "")}
        resp = None
        for attempt in range(MAX_RETRIES + 1):
            try:
                resp = self._session.get(f"{self.base_url}{path}", params=params, timeout=30)
            except requests.RequestException as exc:
                raise ApiError(f"Network error calling the API: {exc}") from exc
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
            raise ApiError(f"Not found ({path}). The title may not exist in the database.")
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
@st.cache_resource
def get_client(api_key: str, use_rapidapi: bool) -> StreamingAvailabilityClient:
    return StreamingAvailabilityClient(api_key, use_rapidapi)


@st.cache_data(ttl=24 * 3600, show_spinner=False)
def cached_countries(_client: StreamingAvailabilityClient) -> dict:
    return _client.get_countries()


@st.cache_data(ttl=24 * 3600, show_spinner=False)
def cached_genres(_client: StreamingAvailabilityClient) -> list[dict]:
    return _client.get_genres()


@st.cache_data(ttl=600, show_spinner=False)
def cached_title_search(_client: StreamingAvailabilityClient, title: str, country: str) -> list[dict]:
    return _client.search_by_title(title, country)


@st.cache_data(ttl=600, show_spinner=False)
def cached_show(_client: StreamingAvailabilityClient, show_id: str, country: str | None = None) -> dict:
    return _client.get_show(show_id, country)


@st.cache_data(ttl=300, show_spinner=False)
def cached_filter_search(_client: StreamingAvailabilityClient, cursor: str | None = None, **kwargs) -> dict:
    return _client.search_by_filters(cursor=cursor, **kwargs)


@st.cache_data(ttl=300, show_spinner=False)
def cached_changes(_client: StreamingAvailabilityClient, cursor: str | None = None, **kwargs) -> dict:
    return _client.get_changes(cursor=cursor, **kwargs)


@st.cache_data(ttl=3600, show_spinner=False)
def cached_top_shows(_client: StreamingAvailabilityClient, country: str,
                     service: str = NETFLIX, show_type: str | None = None) -> list[dict]:
    return _client.get_top_shows(country, service, show_type)


# --------------------------------------------------------------------- #
# plain-data helpers
# --------------------------------------------------------------------- #
def netflix_option_for_country(show: dict, country_code: str) -> dict | None:
    """Return the Netflix streaming option for a country, or None."""
    for opt in (show.get("streamingOptions") or {}).get(country_code, []):
        if (opt.get("service") or {}).get("id") == NETFLIX:
            return opt
    return None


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
