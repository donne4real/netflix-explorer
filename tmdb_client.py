"""Optional TMDB client used for smarter recommendations, origin-country
discovery, and YouTube trailer lookup.

Free API key: https://www.themoviedb.org/settings/api
The Streaming Availability API returns a tmdbId (e.g. "movie/550", "tv/1399")
for every show, which lets us cross-reference TMDB recommendations, trailers,
and country-of-origin discovery, then check Netflix availability.
"""
from __future__ import annotations

import threading
from typing import Any

import requests
import streamlit as st

TMDB_BASE_URL = "https://api.themoviedb.org/3"
TMDB_IMAGE_BASE = "https://image.tmdb.org/t/p/w342"


class TmdbError(Exception):
    pass


class TmdbClient:
    def __init__(self, api_key: str) -> None:
        self.api_key = api_key
        self._session = requests.Session()
        self._local = threading.local()
        self._lock = threading.Lock()
        self.request_count = 0

    def _get_session(self) -> requests.Session:
        if threading.current_thread() is threading.main_thread():
            return self._session
        sess = getattr(self._local, "session", None)
        if sess is None:
            sess = requests.Session()
            self._local.session = sess
        return sess

    def _get(self, path: str, params: dict[str, Any] | None = None) -> dict:
        params = {"api_key": self.api_key, **(params or {})}
        sess = self._get_session()
        try:
            with self._lock:
                self.request_count += 1
            resp = sess.get(f"{TMDB_BASE_URL}{path}", params=params, timeout=30)
        except requests.RequestException as exc:
            # The exception text contains the full URL, including api_key: never show or chain it.
            raise TmdbError(f"Network error calling TMDB ({type(exc).__name__}). Try again shortly.") from None
        if resp.status_code != 200:
            raise TmdbError(f"TMDB error {resp.status_code}: {resp.text[:200]}")
        return resp.json()

    def similar(self, media_type: str, tmdb_id: str | int) -> list[dict]:
        # media_type: "movie" or "tv" (matches the prefix of the tmdbId from the
        # Streaming Availability API, e.g. "movie/550" -> ("movie", "550"))
        return self._get(f"/{media_type}/{tmdb_id}/similar").get("results", [])

    def recommendations(self, media_type: str, tmdb_id: str | int) -> list[dict]:
        return self._get(f"/{media_type}/{tmdb_id}/recommendations").get("results", [])

    def discover(self, media_type: str, **params) -> list[dict]:
        """TMDB discover — supports filters the catalog API lacks, notably
        with_origin_country (e.g. "NG" for Nollywood, "FR" for French productions).

        Common params: with_origin_country, with_genres ("80" or "80|18" for OR),
        sort_by, page, vote_average.gte, vote_count.gte,
        primary_release_date.gte/lte (movies), first_air_date.gte/lte (tv).
        """
        params.setdefault("sort_by", "popularity.desc")
        params.setdefault("page", 1)
        return self._get(f"/discover/{media_type}", params).get("results", [])

    def videos(self, media_type: str, tmdb_id: str | int) -> list[dict]:
        """Return trailers/teasers for a movie or TV series from TMDB."""
        return self._get(f"/{media_type}/{tmdb_id}/videos").get("results", [])

    def trailer_url(self, media_type: str, tmdb_id: str | int) -> str | None:
        """Pick the best official YouTube trailer URL, or None if unavailable."""
        vids = [v for v in self.videos(media_type, tmdb_id)
                if v.get("site") == "YouTube" and v.get("key")]
        if not vids:
            return None
        # Prefer Official Trailer > any Trailer > Official Teaser > first YouTube video
        vids.sort(key=lambda v: (
            v.get("type") != "Trailer",
            not bool(v.get("official")),
            v.get("type") != "Teaser",
        ))
        return f"https://www.youtube.com/watch?v={vids[0]['key']}"


# --------------------------------------------------------------------- #
# Streamlit-cached TMDB helpers
# --------------------------------------------------------------------- #
@st.cache_resource
def get_tmdb_client(api_key: str) -> TmdbClient:
    return TmdbClient(api_key)


@st.cache_data(ttl=1800, show_spinner=False)
def cached_tmdb_similar(_tmdb: TmdbClient, media_type: str, tmdb_id: str) -> list[dict]:
    return _tmdb.similar(media_type, tmdb_id)


@st.cache_data(ttl=1800, show_spinner=False)
def cached_tmdb_recommendations(_tmdb: TmdbClient, media_type: str, tmdb_id: str) -> list[dict]:
    return _tmdb.recommendations(media_type, tmdb_id)


@st.cache_data(ttl=900, show_spinner=False)
def cached_tmdb_discover(_tmdb: TmdbClient, media_type: str, **params) -> list[dict]:
    return _tmdb.discover(media_type, **params)


@st.cache_data(ttl=24 * 3600, show_spinner=False)
def cached_tmdb_trailer(_tmdb: TmdbClient, media_type: str, tmdb_id: str) -> str | None:
    """None means TMDB has no trailer. Errors raise TmdbError, so they aren't cached."""
    return _tmdb.trailer_url(media_type, tmdb_id)


# MOTN genre id -> (TMDB movie genre id, TMDB tv genre id); None = no equivalent.
# TMDB genre refs: https://developer.themoviedb.org/reference/genre-movie-list
TMDB_GENRE_MAP = {
    "action": (28, 10759), "adventure": (12, 10759), "animation": (16, 16),
    "comedy": (35, 35), "crime": (80, 80), "documentary": (99, 99),
    "drama": (18, 18), "family": (10751, 10751), "fantasy": (14, 10765),
    "history": (36, None), "horror": (27, None), "music": (10402, None),
    "mystery": (9648, 9648), "romance": (10749, None), "scifi": (878, 10765),
    "thriller": (53, None), "war": (10752, 10768), "western": (37, 37),
    "reality": (None, 10764), "kids": (None, 10762),
}


def motn_genres_to_tmdb(motn_genre_ids: list[str], media_type: str) -> list[int]:
    """Map Streaming Availability genre ids to TMDB genre ids for a media type."""
    idx = 0 if media_type == "movie" else 1
    mapped = []
    for gid in motn_genre_ids:
        pair = TMDB_GENRE_MAP.get(gid)
        if pair and pair[idx] and pair[idx] not in mapped:
            mapped.append(pair[idx])
    return mapped


# Industries whose titles collect plenty of TMDB votes; elsewhere (e.g. Nollywood) votes are scarce
HIGH_VOTE_ORIGINS = {"US", "GB", "KR", "JP", "IN", "FR", "ES", "DE", "IT"}


def min_vote_count(origin_code: str, sort_field: str) -> int:
    """Votes a title needs to be listed. Rating sorts need more, or a single 10/10 vote ranks first."""
    if sort_field != "vote_average":
        return 1
    return 50 if origin_code in HIGH_VOTE_ORIGINS else 5


def genres_missing_from_tmdb(motn_genre_ids: list[str], media_type: str) -> list[str]:
    """Genre ids TMDB can't filter by for a media type (e.g. thriller, horror and romance for TV)."""
    return [gid for gid in motn_genre_ids if not motn_genres_to_tmdb([gid], media_type)]


def tmdb_poster_url(poster_path: str | None) -> str | None:
    return f"{TMDB_IMAGE_BASE}{poster_path}" if poster_path else None
