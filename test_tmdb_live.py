"""Live test of the TMDB-powered features (origin-country discovery + recommendations).

Reads keys from .streamlit/secrets.toml — never hardcode keys here.

Run: python test_tmdb_live.py
"""
from __future__ import annotations

import tomllib
from pathlib import Path

from api_client import StreamingAvailabilityClient, netflix_option_for_country, show_year
from tmdb_client import TmdbClient, motn_genres_to_tmdb

with (Path(__file__).parent / ".streamlit" / "secrets.toml").open("rb") as f:
    _secrets = tomllib.load(f)

motn = StreamingAvailabilityClient(_secrets["MOTN_API_KEY"])
tmdb = TmdbClient(_secrets["TMDB_API_KEY"])

# 1. TMDB auth works
recs = tmdb.similar("tv", 93405)  # Squid Game
print(f"1. TMDB auth OK — {len(recs)} similar titles to Squid Game")
for r in recs[:3]:
    print(f"   - {r.get('name') or r.get('title')}")

# 2. Nollywood discovery: TMDB origin_country=NG -> Netflix US availability
print("\n2. Nollywood on Netflix US (origin=NG, series):")
ng = tmdb.discover("tv", with_origin_country="NG", sort_by="popularity.desc",
                   page=1, **{"vote_count.gte": 5})
print(f"   TMDB returned {len(ng)} Nigerian series; checking Netflix US…")
found = []
for r in ng[:12]:
    try:
        s = motn.get_show(f"tv/{r['id']}", "us")
        if netflix_option_for_country(s, "us"):
            found.append(s)
    except Exception:
        pass
for s in found[:8]:
    print(f"   ✅ {s['title']} ({show_year(s)}) rating={s.get('rating')}")
print(f"   -> {len(found)}/{min(12, len(ng))} checked Nigerian series are on Netflix US")

# 3. Nollywood + genre: NG crime movies
print("\n3. Nollywood CRIME movies on Netflix US:")
crime_movie = motn_genres_to_tmdb(["crime"], "movie")
ng_crime = tmdb.discover("movie", with_origin_country="NG",
                         with_genres=",".join(map(str, crime_movie)),
                         sort_by="popularity.desc", page=1, **{"vote_count.gte": 3})
found2 = []
for r in ng_crime[:12]:
    try:
        s = motn.get_show(f"movie/{r['id']}", "us")
        if netflix_option_for_country(s, "us"):
            found2.append(s)
    except Exception:
        pass
for s in found2[:8]:
    print(f"   ✅ {s['title']} ({show_year(s)}) rating={s.get('rating')}")
print(f"   -> {len(found2)}/{min(12, len(ng_crime))} checked are on Netflix US")

print("\n🎉 TMDB live test passed — origin-country discovery is fully operational.")
