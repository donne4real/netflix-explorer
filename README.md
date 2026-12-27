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
| 🌍 **Global Map & Diff** | Interactive **Plotly world availability map** for any title **plus** a **Two-Country Catalog Diff** (each country's top 20 matches: which appear in one list or both, with an optional check of which are really exclusive) | `/shows/{id}` & `/shows/search/filters` |
| 🎯 **Genre & Origin** | Filter by genre, rating, year, language, keyword, **Hidden Gems mode**, and **country of origin** (Nigeria/Nollywood, South Korea, France, Japan…) | `/shows/search/filters` + TMDB `/discover` |
| 💡 **Similar Shows** | Recommendations filtered to what is actually streaming on Netflix in your region (cached TMDB or 1-call genre match) | TMDB `/recommendations` + `/similar` |
| ⭐ **Watchlist** | Watchlist kept in the visitor's browser (or `watchlist.json` locally) with availability checks, other services carrying titles that aren't on Netflix, exact `expiresOn` leaving dates, JSON backup/import & CSV export | `/shows/{id}` (parallel cached) |

Every show card also includes an expandable **Details & trailer** drawer with cast, directors/creators,
4K UHD/HD video quality, available audio & subtitle languages, IMDb links, and lazy-loaded YouTube trailers.

## Architecture & Engineering Highlights

- **Quota-conscious caching:** 24h reference caches, 15-minute bucketed `/changes` timestamps (preventing per-second cache busting), cached TMDB discovery/recommendations/trailers, and cached parallel `ThreadPoolExecutor` lookups with thread-local `requests.Session` isolation.
- **Multi-user cloud safety:** Automatically detects Streamlit Community Cloud (or `NETFLIX_EXPLORER_CLOUD=1`) and keeps each visitor's watchlist in their own browser (plus JSON export/import), so visitors never overwrite each other's data. Locally, it persists to `watchlist.json`.
- **Per-visitor quota cap:** on a public deployment each visit gets 100 catalog lookups by default (`MAX_CALLS_PER_VISITOR`, 0 = no cap), then visitors can enter their own key. Refreshing starts a new visit, so this limits ordinary use, not deliberate abuse.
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
MAX_CALLS_PER_VISITOR = "100"
```

## Leaving-soon emails (optional)

`.github/workflows/leaving-soon.yml` runs every Friday and emails you the watchlist titles that leave
Netflix in the next 8 days. It does nothing until you add these under the GitHub repo's
**Settings → Secrets and variables → Actions**:

| Secret | Value |
|---|---|
| `MOTN_API_KEY` | Your Streaming Availability key (add `MOTN_USE_RAPIDAPI` = `true` for a RapidAPI key) |
| `WATCHLIST_JSON` | Contents of the file from **Watchlist → Backup → Download watchlist.json** |
| `SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD` | Your email provider's SMTP details (Gmail: `smtp.gmail.com`, your address, an [app password](https://support.google.com/accounts/answer/185833)). `SMTP_PORT` defaults to 587 |
| `ALERT_TO` | Address to notify |

Optional *variables*: `ALERT_COUNTRY` (default `us`) and `ALERT_DAYS` (default `8`). Test it from
**Actions → Leaving-soon email → Run workflow**.

The email uses the watchlist in the secret, so update `WATCHLIST_JSON` when your list changes. Each run
costs one API call per title. GitHub pauses scheduled workflows after 60 days without repo activity.

## Notes

- `watchlist.json` and `.streamlit/secrets.toml` are git-ignored — never commit them.
- The Netflix-style dark theme lives in `.streamlit/config.toml`.
- `reference/openapi.yaml` is the official Streaming Availability v4 OpenAPI spec, kept for reference.
