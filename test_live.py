"""Live end-to-end test against the real Streaming Availability API.

Reads the key from .streamlit/secrets.toml — never hardcode keys here.

Run: python test_live.py
"""
from __future__ import annotations

import time
import tomllib
from pathlib import Path

from api_client import (
    StreamingAvailabilityClient, genre_names, netflix_option_for_country, show_year,
)

with (Path(__file__).parent / ".streamlit" / "secrets.toml").open("rb") as f:
    KEY = tomllib.load(f)["MOTN_API_KEY"]

client = StreamingAvailabilityClient(KEY)

# 1. Reference data
genres = client.get_genres()
countries = client.get_countries()
print(f"1. genres: {len(genres)} | countries: {len(countries)}")

# 2. Title search
results = client.search_by_title("Squid Game", "us")
print(f"2. title search 'Squid Game' (us): {len(results)} results")
assert results, "no results"
pick = results[0]
print(f"   first: {pick['title']} ({show_year(pick)}) genres={genre_names(pick)} tmdbId={pick.get('tmdbId')}")

# 3. Full show details -> cross-country Netflix availability
full = client.get_show(pick["id"])
cc_with_netflix = [cc for cc in sorted(countries) if netflix_option_for_country(full, cc)]
print(f"3. '{full['title']}' on Netflix in {len(cc_with_netflix)}/{len(countries)} countries: "
      f"{', '.join(cc_with_netflix[:10])}...")

# 4. Recent changes (new on Netflix US, last 3 days)
now = int(time.time())
changes = client.get_changes(country="us", change_type="new", from_ts=now - 3 * 86400, to_ts=now)
shows_map = changes.get("shows", {})
print(f"4. new on Netflix US (3d): {len(changes.get('changes', []))} changes, "
      f"hasMore={changes.get('hasMore')}")
for ch in changes.get("changes", [])[:5]:
    print(f"   - {shows_map.get(ch['showId'], {}).get('title', '?')} ({ch['changeType']})")

# 5. Filtered search (genre explorer core query)
data = client.search_by_filters(
    country="kr", genres="drama", genres_relation="and", show_type="series",
    rating_min=70, order_by="popularity_1year", order_direction="desc",
)
print(f"5. top drama series on Netflix KR: {len(data.get('shows', []))} shown, "
      f"hasMore={data.get('hasMore')}")
for s in data.get("shows", [])[:5]:
    print(f"   - {s['title']} ({show_year(s)}) rating={s.get('rating')}")

# 6. Official Netflix Top 10
top = client.get_top_shows("us", "netflix", "series")
print(f"6. Netflix Top 10 series US: {len(top)} titles")
for i, s in enumerate(top[:5], 1):
    print(f"   {i}. {s.get('title')} rating={s.get('rating')}")

print("\n🎉 Live test passed — real Netflix catalog data is flowing.")
