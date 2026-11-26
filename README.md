# 🎬 Netflix Explorer

A Streamlit app for exploring Netflix catalogs around the world, built on the
[Streaming Availability API](https://www.movieofthenight.com/about/api/) (Netflix has no
public API — this is the best available catalog data source, covering 65+ countries).

## Features

| Tab | What it does | API used |
|---|---|---|
| 🆕 **New & Leaving** | Recently added, coming soon, leaving soon, and removed titles per country, with CSV export | `/changes` |
| 🔝 **Top 10** | Official Netflix Top 10 movies & series per country | `/shows/top` |
| 🌍 **Country Compare** | Pick a title → see every country where it's on Netflix, with deep links + CSV export | `/shows/{id}` |
| 🎯 **Genre Explorer** | Browse a country's Netflix catalog by genre, rating, year, original language, keyword — **plus country-of-origin discovery** (Nollywood, K-drama, French crime…) via TMDB | `/shows/search/filters` + TMDB discover |
| 💡 **Similar Shows** | Recommendations filtered to "actually on Netflix in your country" — genre-match or TMDB-powered (parallel availability checks) | `/shows/search/filters` + TMDB |
| ⭐ **Watchlist** | Save titles (persisted to `watchlist.json`), get "leaving soon" alerts per country, export to CSV | `/shows/{id}` |

## Setup

1. **Get a free API key** at [developers.movieofthenight.com](https://developers.movieofthenight.com/)
   (or via [RapidAPI](https://rapidapi.com/movie-of-the-night-movie-of-the-night-default/api/streaming-availability)).
2. **Optional:** a free [TMDB API key](https://www.themoviedb.org/settings/api) for smarter recommendations.
3. Install & run:

```bash
pip install -r requirements.txt
streamlit run app.py
```

4. Enter your key in the sidebar, or configure it permanently:

```bash
cp .streamlit/secrets.toml.example .streamlit/secrets.toml
# then edit .streamlit/secrets.toml
```

## Deploy on Streamlit Community Cloud (free)

1. Push this folder to a GitHub repo.
2. Go to [share.streamlit.io](https://share.streamlit.io) → **New app** → pick the repo, main file `app.py`.
3. In the app's **Settings → Secrets**, paste:

```toml
MOTN_API_KEY = "your-key"
TMDB_API_KEY = "optional-tmdb-key"
```

## Notes & limits

- The free tier of the Streaming Availability API has a daily request quota. The app caches
  aggressively (countries/genres: 24 h, searches: 5–10 min) and retries with backoff on
  rate-limit responses to stay within it.
- Catalog changes (`/changes`) are limited to ±31 days around today by the API.
- The recommender has two engines:
  - **Genre match** — fast, one API call, matches the seed's genres + type on Netflix.
  - **TMDB recommendations** — richer matches from TMDB, each one checked for Netflix
    availability in your country in parallel (up to 20 lookups).
- `watchlist.json` and `.streamlit/secrets.toml` are git-ignored — never commit them.
- The Netflix-style dark theme lives in `.streamlit/config.toml`.
- `reference/openapi.yaml` is the official API spec, kept for convenience.
