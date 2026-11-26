"""Optional TMDB client used for smarter 'similar shows' recommendations.

Free API key: https://www.themoviedb.org/settings/api
The Streaming Availability API returns a tmdbId (e.g. "movie/550", "tv/1399")
for every show, which lets us cross-reference TMDB recommendations and then
check Netflix availability for each recommended title.
"""
from __future__ import annotations

from typing import Any

import requests

TMDB_BASE_URL = "https://api.themoviedb.org/3"
TMDB_IMAGE_BASE = "https://image.tmdb.org/t/p/w342"


class TmdbError(Exception):
    pass


class TmdbClient:
    def __init__(self, api_key: str) -> None:
        self.api_key = api_key
        self._session = requests.Session()

    def _get(self, path: str, params: dict[str, Any] | None = None) -> dict:
        params = {"api_key": self.api_key, **(params or {})}
        try:
            resp = self._session.get(f"{TMDB_BASE_URL}{path}", params=params, timeout=30)
        except requests.RequestException as exc:
            raise TmdbError(f"Network error calling TMDB: {exc}") from exc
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
        if pair and pair[idx]:
            mapped.append(pair[idx])
    return mapped


def tmdb_poster_url(poster_path: str | None) -> str | None:
    return f"{TMDB_IMAGE_BASE}{poster_path}" if poster_path else None
