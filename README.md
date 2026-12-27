# 🎬 Netflix Explorer

A Streamlit web app for exploring global Netflix catalogs across **70 countries**, built on the
[Streaming Availability API v4](https://www.movieofthenight.com/about/api/) and optional
[TMDB](https://www.themoviedb.org/) integration for country-of-origin discovery (Nollywood, K-drama,
anime, European cinema), trailers, and smarter recommendations.

## Features

| Tab | What it does | Data / Engine |
|---|---|---|
| ✨ **Mood Search** | Plain-English vibe discovery (*"cozy Nigerian comedy under 2 hours"*, *"dark Korean sci-fi thriller from 2020s"*) + 1-click presets & transparent parsed filter pills | Deterministic NLP parser + MOTN / TMDB |
| 🆕 **New & Leaving** | Recently added, coming soon, leaving soon, and removed titles per country — table or poster cards + CSV export | `/changes` (15-min cache-bucketed) |
| 🔝 **Top 10** | Official Netflix Top 10 movies & series per country with quality badges, runtime/seasons, Watch links & trailers | `/shows/top` |
| 🌍 **Global Map & Diff** | Interactive **Plotly world availability map** for any title **plus** a **Two-Country Catalog Diff** (each country's top 20 matches: which appear in one list or both, & overlap %) | `/shows/{id}` & `/shows/search/filters` |
| 🎯 **Genre & Origin** | Filter by genre, rating, year, language, keyword, **Hidden Gems mode**, and **country of origin** (Nigeria/Nollywood, South Korea, France, Japan…) | `/shows/search/filters` + TMDB `/discover` |
| 💡 **Similar Shows** | Recommendations filtered to what is actually streaming on Netflix in your region (cached TMDB or 1-call genre match) | TMDB `/recommendations` + `/similar` |
| ⭐ **Watchlist** | Cloud-safe watchlist with parallel availability checks, exact `expiresOn` leaving dates, JSON backup/import & CSV export | `/shows/{id}` (parallel cached) |

Every show card also includes an expandable **Details & trailer** drawer with cast, directors/creators,
4K UHD/HD video quality, available audio & subtitle languages, IMDb links, and lazy-loaded YouTube trailers.

## Architecture & Engineering Highlights

- **Quota-conscious caching:** 24h reference caches, 15-minute bucketed `/changes` timestamps (preventing per-second cache busting), cached TMDB discovery/recommendations/trailers, and cached parallel `ThreadPoolExecutor` lookups with thread-local `requests.Session` isolation.
- **Multi-user cloud safety:** Automatically detects Streamlit Community Cloud (or `NETFLIX_EXPLORER_CLOUD=1`) and switches watchlist storage to per-visitor session state + 1-click JSON export/import so visitors never overwrite each other's data. Locally, it persists to `watchlist.json`.
- **Zero-key NLP discovery:** `mood_parser.py` extracts origin countries, genres/moods, decades/year ranges, runtime limits, rating thresholds, hidden-gem intent, and theme keywords deterministically with zero paid LLM keys.
- **Automated CI:** GitHub Actions runs `pytest` unit + headless Streamlit `AppTest` UI smoke tests across Python 3.11 & 3.12 on every push.

## Setup

1. **Get a free API key** at [developers.movieofthenight.com](https://developers.movieofthenight.com/)
   (or via [RapidAPI](https://rapidapi.com/movie-of-the-night-movie-of-the-night-default/api/streaming-availability)).
2. **Optional (recommended):** a free [TMDB API key](https://www.themoviedb.org/settings/api) for country-of-origin discovery (Nollywood, K-drama, etc.), YouTube trailers, and smarter recommendations.
3. Install & run:

```bash
pip install -r requirements.txt
streamlit run app.py
```

4. Enter your keys in the sidebar, or configure them permanently:

```bash
cp .streamlit/secrets.toml.example .streamlit/secrets.toml
# then edit .streamlit/secrets.toml
```

## Testing

```bash
# Offline unit + headless Streamlit UI tests (no API keys or network needed)
pytest -v tests/

# Live API integration tests (requires .streamlit/secrets.toml)
python test_live.py
python test_tmdb_live.py
```

## Deploy on Streamlit Community Cloud (free)

1. Push this repo to GitHub (`donne4real/netflix-explorer`).
2. Go to [share.streamlit.io](https://share.streamlit.io) → **New app** → pick the repo, branch `master`, main file `app.py`.
3. In **Settings → Secrets**, paste:

```toml
MOTN_API_KEY = "your-key"
MOTN_USE_RAPIDAPI = false
TMDB_API_KEY = "optional-tmdb-key"
```

## Notes

- `watchlist.json` and `.streamlit/secrets.toml` are git-ignored — never commit them.
- The Netflix-style dark theme lives in `.streamlit/config.toml`.
- `reference/openapi.yaml` is the official Streaming Availability v4 OpenAPI spec, kept for reference.
