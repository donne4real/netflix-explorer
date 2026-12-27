"""🎬 Netflix Explorer — discover what's on Netflix around the world.

Seven tools in one Streamlit app:
  1. Mood & Vibe     — natural-language Netflix discovery (zero paid LLM keys needed)
  2. New & Leaving   — track recent/upcoming Netflix catalog changes per country
  3. Top 10          — official Netflix Top 10 movies & series per country
  4. Global Map/Diff — interactive world availability map + two-country catalog diff
  5. Genre & Origin  — browse by genre, country of origin (Nollywood, K-drama…), rating, year
  6. Similar Shows   — find similar titles actually streaming on Netflix in your country
  7. Watchlist       — browser-saved watchlist with leaving-soon dates & JSON/CSV export

Data: Streaming Availability API (https://docs.movieofthenight.com/)
Optional: TMDB (https://www.themoviedb.org/) for origin discovery, trailers & smarter recs.
"""
from __future__ import annotations

import csv
import html
import io
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

import plotly.graph_objects as go
import streamlit as st

from api_client import (
    ApiError, StreamingAvailabilityClient, alpha2_to_alpha3, audio_languages, bucket_now_ts, cached_changes,
    cached_countries, cached_filter_search, cached_genres, cached_show,
    cached_title_search, cached_top_shows, expiry_label,
    format_runtime, genre_names, lookup_show, netflix_option_for_country,
    other_services, poster_url, quality_label, show_year, subtitle_languages,
)
from browser_storage import sync_watchlist
from mood_parser import PRESET_VIBES, MoodQuery, filter_shows_post, parse_mood_prompt
from tmdb_client import (
    TmdbError, cached_tmdb_discover, cached_tmdb_recommendations,
    cached_tmdb_similar, cached_tmdb_trailer, genres_missing_from_tmdb, get_tmdb_client,
    min_vote_count, motn_genres_to_tmdb,
)
from watchlist import (
    add_to_watchlist, export_watchlist_json, import_watchlist_json,
    is_cloud_runtime, load_watchlist, remove_from_watchlist, save_watchlist,
)

st.set_page_config(page_title="Netflix Explorer", page_icon="🎬", layout="wide")

# --------------------------------------------------------------------- #
# Custom Netflix-inspired dark styling
# --------------------------------------------------------------------- #
st.markdown(
    """
    <style>
      .nf-hero {
        background: linear-gradient(135deg, rgba(229,9,20,0.20) 0%, rgba(20,20,20,0.92) 60%, rgba(31,31,31,0.95) 100%);
        border: 1px solid rgba(229,9,20,0.35);
        border-radius: 14px;
        padding: 1.15rem 1.4rem;
        margin-bottom: 1rem;
      }
      .nf-hero h1 {
        margin: 0 0 0.25rem 0;
        font-size: 1.85rem;
        letter-spacing: -0.02em;
      }
      .nf-hero p {
        margin: 0;
        color: #cccccc;
        font-size: 0.95rem;
      }
      .nf-chips {
        display: flex;
        flex-wrap: wrap;
        gap: 0.4rem;
        margin: 0.5rem 0 0.9rem 0;
      }
      .nf-chip {
        background: rgba(229,9,20,0.16);
        border: 1px solid rgba(229,9,20,0.45);
        color: #ffdddd;
        padding: 0.22rem 0.65rem;
        border-radius: 999px;
        font-size: 0.80rem;
        font-weight: 500;
      }
      .nf-badge {
        display: inline-block;
        padding: 0.12rem 0.48rem;
        border-radius: 5px;
        font-size: 0.72rem;
        font-weight: 600;
        margin-right: 0.3rem;
        margin-bottom: 0.25rem;
      }
      .nf-badge-uhd { background: #E50914; color: #fff; }
      .nf-badge-hd  { background: #2b2b2b; color: #e5e5e5; border: 1px solid #444; }
      .nf-badge-warn { background: #5a3800; color: #ffd166; border: 1px solid #b37400; }
      .nf-poster-placeholder {
        width: 100%;
        aspect-ratio: 2 / 3;
        background: linear-gradient(160deg, #252525, #171717);
        border: 1px solid #303030;
        border-radius: 8px;
        display: flex;
        align-items: center;
        justify-content: center;
        color: #777;
        font-size: 0.85rem;
        margin-bottom: 0.5rem;
      }
      div[data-testid="stImage"] img {
        border-radius: 8px;
        aspect-ratio: 2 / 3;
        object-fit: cover;
      }
    </style>
    """,
    unsafe_allow_html=True,
)

CHANGE_TYPES = {
    "new": "🆕 Recently added",
    "upcoming": "🔜 Coming soon",
    "expiring": "⚠️ Leaving soon",
    "removed": "❌ Recently removed",
}

LANGUAGES = {
    "Any": "", "English": "en", "Korean": "ko", "Japanese": "ja", "Spanish": "es",
    "French": "fr", "German": "de", "Hindi": "hi", "Chinese": "zh", "Turkish": "tr",
    "Italian": "it", "Portuguese": "pt", "Thai": "th", "Polish": "pl", "Arabic": "ar",
}

ORDER_BY = {
    "popularity_1week": "Popularity (this week)",
    "popularity_1month": "Popularity (this month)",
    "popularity_1year": "Popularity (this year)",
    "popularity_alltime": "Popularity (all time)",
    "rating": "Rating",
    "release_date": "Release date",
    "original_title": "Title A→Z",
}

# Country of ORIGIN (where content is made) — TMDB-powered discovery.
ORIGIN_COUNTRIES = {
    "Any": "", "Nigeria 🇳🇬": "NG", "France 🇫🇷": "FR", "South Korea 🇰🇷": "KR",
    "Japan 🇯🇵": "JP", "India 🇮🇳": "IN", "Spain 🇪🇸": "ES", "Germany 🇩🇪": "DE",
    "Turkey 🇹🇷": "TR", "China 🇨🇳": "CN", "United Kingdom 🇬🇧": "GB",
    "United States 🇺🇸": "US", "Brazil 🇧🇷": "BR", "Mexico 🇲🇽": "MX",
    "Italy 🇮🇹": "IT", "Thailand 🇹🇭": "TH", "Ghana 🇬🇭": "GH", "Kenya 🇰🇪": "KE",
    "South Africa 🇿🇦": "ZA", "Egypt 🇪🇬": "EG", "Philippines 🇵🇭": "PH",
    "Indonesia 🇮🇩": "ID", "Argentina 🇦🇷": "AR", "Colombia 🇨🇴": "CO",
    "Denmark 🇩🇰": "DK", "Sweden 🇸🇪": "SE", "Poland 🇵🇱": "PL",
}

# Our order_by values -> TMDB sort field (str, or per media type)
TMDB_SORT = {
    "popularity_1week": "popularity", "popularity_1month": "popularity",
    "popularity_1year": "popularity", "popularity_alltime": "popularity",
    "rating": "vote_average",
    "release_date": {"movie": "primary_release_date", "tv": "first_air_date"},
    "original_title": {"movie": "original_title", "tv": "name"},
}


CHECK_BATCH = 10  # titles per media type checked against the catalog at a time (1 API call each)
TMDB_PAGE_SIZE = 20
LOW_QUOTA = 20


def get_secret(name: str, default: str = "") -> str:
    try:
        return str(st.secrets.get(name, default))
    except Exception:
        return os.environ.get(name, default)


motn_key = get_secret("MOTN_API_KEY")
use_rapidapi = get_secret("MOTN_USE_RAPIDAPI").lower() in ("1", "true", "yes")
tmdb_key = get_secret("TMDB_API_KEY")

# On a public deployment everyone shares the owner's key, so cap each visit (0 = no cap)
call_limit = None
if motn_key and is_cloud_runtime():
    try:
        call_limit = int(get_secret("MAX_CALLS_PER_VISITOR", "100")) or None
    except ValueError:
        call_limit = 100

st.session_state.setdefault("watchlist", load_watchlist())
if is_cloud_runtime():
    sync_watchlist()

with st.sidebar:
    st.title("⚙️ Settings")
    if not motn_key:
        motn_key = st.text_input("Streaming Availability API key", type="password",
                                 help="Free key at developers.movieofthenight.com")
        use_rapidapi = st.checkbox("My key is from RapidAPI")
    else:
        st.success("Streaming Availability API ✅")
        if call_limit:
            with st.expander("Use your own API key"):
                own_key = st.text_input("Streaming Availability API key", type="password", key="own_motn_key",
                                        help="Free key at developers.movieofthenight.com. Removes the lookup limit.")
                own_rapidapi = st.checkbox("My key is from RapidAPI", key="own_motn_rapidapi")
            if own_key:
                motn_key, use_rapidapi, call_limit = own_key, own_rapidapi, None

    if tmdb_key:
        st.success("TMDB API ✅")
    else:
        tmdb_key = st.text_input("Optional TMDB API key", type="password",
                                 help="Free key at themoviedb.org/settings/api for Nollywood/origin search, trailers & smarter recs")

if not motn_key:
    st.markdown(
        '<div class="nf-hero"><h1>🎬 Netflix Explorer</h1>'
        "<p>Discover global Netflix catalogs across 65+ countries with mood search, world availability maps, "
        "catalog diffs, and Nollywood/international origin discovery.</p></div>",
        unsafe_allow_html=True,
    )
    st.info("Add your **Streaming Availability API** key in the sidebar to get started. "
            "Get a free key at [developers.movieofthenight.com](https://developers.movieofthenight.com/).")
    st.stop()

if st.session_state.get("client_sig") != (motn_key, use_rapidapi, call_limit):
    st.session_state["client_sig"] = (motn_key, use_rapidapi, call_limit)
    st.session_state["client"] = StreamingAvailabilityClient(motn_key, use_rapidapi, call_limit)
client = st.session_state["client"]
tmdb = get_tmdb_client(tmdb_key) if tmdb_key else None

try:
    countries = cached_countries(client)   # {"us": {"countryCode": "us", "name": "United States", ...}}
    genres_list = cached_genres(client)    # [{"id": "action", "name": "Action"}, ...]
except ApiError as exc:
    st.error(str(exc))
    st.stop()

country_codes = sorted(countries.keys())
country_labels = {cc: f"{countries[cc].get('name', cc.upper())} ({cc.upper()})" for cc in country_codes}
genre_name_to_id = {g["name"]: g["id"] for g in genres_list}

with st.sidebar:
    st.markdown("---")
    home_idx = country_codes.index("us") if "us" in country_codes else 0
    home_country = st.selectbox(
        "🏠 Default Netflix country", country_codes, index=home_idx,
        format_func=lambda cc: country_labels[cc], key="home_country",
        help="Used as the default Netflix region across tabs.",
    )
    st.markdown(f"⭐ Watchlist: **{len(st.session_state['watchlist'])}** titles")
    storage_mode = "This browser" if is_cloud_runtime() else "Local JSON (`watchlist.json`)"
    st.caption(f"Watchlist storage: {storage_mode}")
    st.markdown("---")
    quota_box = st.container()  # filled at the end of the script, once this run's calls are counted
    st.caption("Data: [Streaming Availability API](https://www.movieofthenight.com/about/api/) · "
               "[TMDB](https://www.themoviedb.org/)")

# Hero header
st.markdown(
    f'<div class="nf-hero"><h1>🎬 Netflix Explorer</h1>'
    f"<p>Explore Netflix across <strong>{len(country_codes)} countries</strong> — natural-language mood search, "
    f"global availability maps, two-country catalog diffs, Nollywood &amp; international origin discovery, and trailers.</p></div>",
    unsafe_allow_html=True,
)


# --------------------------------------------------------------------- #
# Shared UI & data helpers
# --------------------------------------------------------------------- #
def pick_country(label: str, key: str, default_cc: str | None = None) -> str:
    target = default_cc if default_cc is not None else home_country
    idx = country_codes.index(target) if target in country_codes else 0
    return st.selectbox(label, country_codes, index=idx,
                        format_func=lambda cc: country_labels[cc], key=key)


def title_picker(tab_key: str, country: str) -> dict | None:
    """Enter-to-search form + exact title selectbox shared by Compare and Similar tabs."""
    with st.form(f"{tab_key}_search_form", clear_on_submit=False):
        c_q, c_btn = st.columns([4, 1])
        with c_q:
            query = st.text_input("Search for a title", key=f"{tab_key}_q",
                                  placeholder="e.g. Breaking Bad, Parasite, Dark, King of Boys…",
                                  label_visibility="collapsed")
        with c_btn:
            submitted = st.form_submit_button("🔍 Search", width="stretch")
    if submitted and query.strip():
        try:
            st.session_state[f"{tab_key}_results"] = cached_title_search(client, query.strip(), country)
        except ApiError as exc:
            st.error(str(exc))
            st.session_state[f"{tab_key}_results"] = []
    results = st.session_state.get(f"{tab_key}_results") or []
    if not results:
        return None
    labels = {}
    for s in results:
        icon = "🎬" if s.get("showType") == "movie" else "📺"
        labels[f"{icon} {s.get('title', '?')} ({show_year(s)}) — ⭐ {s.get('rating', '?')}"] = s
    pick = st.selectbox("Select the exact title", list(labels.keys()), key=f"{tab_key}_pick")
    return labels[pick]


def render_details_expander(show: dict, opt: dict | None, key_prefix: str) -> None:
    """Rich details drawer: synopsis, cast, directors, audio/subtitles, and lazy YouTube trailer."""
    show_id = show.get("id") or show.get("title", "x")
    with st.expander("Details & trailer"):
        overview = (show.get("overview") or "").strip()
        if overview:
            st.write(overview)
        meta_lines: list[str] = []
        directors = show.get("directors") or show.get("creators") or []
        if directors:
            role = "Director" if show.get("showType") == "movie" else "Creator"
            meta_lines.append(f"**{role}:** {', '.join(directors[:3])}")
        cast = show.get("cast") or []
        if cast:
            meta_lines.append(f"**Cast:** {', '.join(cast[:5])}")
        audios = audio_languages(opt)
        if audios:
            extra = f" (+{len(audios) - 6})" if len(audios) > 6 else ""
            meta_lines.append(f"**Audio:** {', '.join(audios[:6])}{extra}")
        subs = subtitle_languages(opt)
        if subs:
            extra = f" (+{len(subs) - 6})" if len(subs) > 6 else ""
            meta_lines.append(f"**Subtitles:** {', '.join(subs[:6])}{extra}")
        if meta_lines:
            st.markdown("  \n".join(meta_lines))

        links_row = []
        if show.get("imdbId"):
            links_row.append(f"[IMDb](https://www.imdb.com/title/{show['imdbId']}/)")
        if links_row:
            st.markdown(" · ".join(links_row))

        tmdb_ref = show.get("tmdbId") or ""
        if tmdb and "/" in tmdb_ref:
            trailer_state_key = f"trailer_{key_prefix}_{show_id}"
            if trailer_state_key not in st.session_state:
                if st.button("🎞️ Load trailer", key=f"trbtn_{key_prefix}_{show_id}"):
                    mt, tid = tmdb_ref.split("/", 1)
                    try:
                        st.session_state[trailer_state_key] = cached_tmdb_trailer(tmdb, mt, tid) or ""
                    except TmdbError as exc:
                        st.error(str(exc))
                    else:
                        st.rerun()
            else:
                url = st.session_state[trailer_state_key]
                if url:
                    st.video(url)
                else:
                    st.caption("No official YouTube trailer found on TMDB.")


def render_show_card(show: dict, country: str, key_prefix: str) -> None:
    poster = poster_url(show)
    if poster:
        st.image(poster, width="stretch")
    else:
        st.markdown('<div class="nf-poster-placeholder">No poster</div>', unsafe_allow_html=True)

    st.markdown(f"**{show.get('title', '?')}** ({show_year(show)})")

    opt = netflix_option_for_country(show, country)
    badges: list[str] = []
    q_lbl = quality_label(opt)
    if q_lbl:
        cls = "nf-badge-uhd" if "4K" in q_lbl else "nf-badge-hd"
        badges.append(f'<span class="nf-badge {cls}">{html.escape(q_lbl)}</span>')
    exp_lbl = expiry_label(opt)
    if exp_lbl:
        badges.append(f'<span class="nf-badge nf-badge-warn">⚠️ {html.escape(exp_lbl)}</span>')
    if badges:
        st.markdown("".join(badges), unsafe_allow_html=True)

    bits = ["🎬 Movie" if show.get("showType") == "movie" else "📺 Series"]
    rt = format_runtime(show)
    if rt:
        bits.append(rt)
    if show.get("rating"):
        bits.append(f"⭐ {show['rating']}/100")
    g = genre_names(show)
    if g:
        bits.append(", ".join(g[:2]))
    st.caption(" · ".join(bits))

    if opt and opt.get("link"):
        st.link_button("▶ Watch on Netflix", opt["link"], width="stretch")
    elsewhere = where_to_watch(show, country)
    if elsewhere:
        st.markdown(elsewhere)

    show_id = show.get("id")
    if show_id:
        in_wl = any(i.get("id") == show_id for i in st.session_state.get("watchlist", []))
        if st.button("✖ Remove" if in_wl else "⭐ Watchlist",
                     key=f"wlbtn_{key_prefix}_{show_id}", width="stretch"):
            wl = st.session_state.get("watchlist", [])
            st.session_state["watchlist"] = (
                remove_from_watchlist(show_id, current=wl) if in_wl
                else add_to_watchlist(show, current=wl)
            )
            st.rerun()

    render_details_expander(show, opt, key_prefix)


def render_show_grid(shows: list[dict], country: str, key_prefix: str, cols: int = 4) -> None:
    for row_start in range(0, len(shows), cols):
        for col, show in zip(st.columns(cols), shows[row_start:row_start + cols]):
            with col:
                render_show_card(show, country, key_prefix)


def where_to_watch(show: dict, country: str) -> str:
    """Markdown list of other services carrying a title that isn't on Netflix in `country`."""
    if netflix_option_for_country(show, country):
        return ""
    names = [
        f"[{s['name']}]({s['link']}) ({s['access']})" if s["link"] else f"{s['name']} ({s['access']})"
        for s in other_services(show, country)
    ]
    return "**Not on Netflix here. Watch on:** " + ", ".join(names) if names else ""


def render_plain_watchlist(items: list[dict]) -> None:
    """Titles without catalog details: no API calls needed."""
    for item in items:
        name_col, btn_col = st.columns([5, 1])
        icon = "🎬" if item.get("showType") == "movie" else "📺"
        name_col.markdown(f"{icon} **{item.get('title', '?')}** ({item.get('year') or '—'})")
        if btn_col.button("✖ Remove", key=f"wlplain_{item['id']}", width="stretch"):
            st.session_state["watchlist"] = remove_from_watchlist(
                item["id"], current=st.session_state["watchlist"])
            st.rerun()


def ts_to_date(ts) -> str:
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d") if ts else "TBA"


def to_csv(rows: list[dict]) -> bytes:
    """Serialize table rows to CSV bytes (BOM included so Excel opens it cleanly)."""
    buf = io.StringIO()
    if rows:
        writer = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    return buf.getvalue().encode("utf-8-sig")


def warn_unchecked(count: int) -> None:
    if count:
        st.warning(f"Couldn't check {count} title(s) because of a quota or network error, "
                   "so results may be incomplete. Wait a minute, then search again.")


def check_netflix_availability(media_type: str, tmdb_ids: list[int], country: str) -> tuple[list[dict], int]:
    """Look up TMDB ids in the catalog API in parallel (with caching). Returns the titles that
    are on Netflix in `country`, and how many titles couldn't be checked."""
    if not tmdb_ids:
        return [], 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        fetched = list(pool.map(
            lambda mid: lookup_show(client, mid, country),
            [f"{media_type}/{i}" for i in tmdb_ids],
        ))
    shows = [s for s, _ in fetched if s and netflix_option_for_country(s, country)]
    return shows, sum(1 for _, err in fetched if err)


def tmdb_origin_search(origin_code: str, media_types: list[str], motn_genre_ids: list[str],
                       genres_relation: str, rating_min: int, years: tuple[int, int],
                       order_by: str, direction: str, country: str,
                       keyword: str | None = None, page: int = 1) -> tuple[list[dict], int, bool]:
    """Discover titles by country of origin via TMDB (cached), then keep those on Netflix
    in `country`. E.g. origin_code="NG" finds Nollywood titles.
    Each `page` checks up to CHECK_BATCH titles per media type.
    Returns (shows, number of titles that couldn't be checked, whether there are more pages)."""
    found: list[dict] = []
    unchecked = 0
    has_more = False
    tmdb_page, batch = divmod((page - 1) * CHECK_BATCH, TMDB_PAGE_SIZE)
    kw = (keyword or "").lower().strip()
    for mt in media_types:
        tmdb_genres = motn_genres_to_tmdb(motn_genre_ids, mt)
        # Genres TMDB can't filter by are checked against the catalog's own genres below.
        missing_genres = set(genres_missing_from_tmdb(motn_genre_ids, mt))
        if missing_genres and genres_relation == "or":
            tmdb_genres = []  # filtering on only some of the genres would hide the others
        sort_field = TMDB_SORT.get(order_by, "popularity")
        if isinstance(sort_field, dict):
            sort_field = sort_field[mt]
        params: dict[str, object] = {
            "with_origin_country": origin_code,
            "sort_by": f"{sort_field}.{'desc' if direction.startswith('desc') else 'asc'}",
            "page": tmdb_page + 1,
            "vote_count.gte": min_vote_count(origin_code, sort_field) if direction.startswith("desc") else 1,
        }
        if rating_min and rating_min > 0:
            params["vote_average.gte"] = round(rating_min / 10, 1)
        if tmdb_genres:
            sep = "," if genres_relation == "and" else "|"
            params["with_genres"] = sep.join(str(g) for g in tmdb_genres)
        date_field = "primary_release_date" if mt == "movie" else "first_air_date"
        params[f"{date_field}.gte"] = f"{years[0]}-01-01"
        params[f"{date_field}.lte"] = f"{years[1]}-12-31"
        results = cached_tmdb_discover(tmdb, mt, **params)
        end = batch + CHECK_BATCH
        has_more = has_more or len(results) > end or len(results) == TMDB_PAGE_SIZE
        shows, failed = check_netflix_availability(mt, [r["id"] for r in results[batch:end]], country)
        unchecked += failed
        if missing_genres:
            ids_of = lambda s: {g.get("id") for g in s.get("genres", [])}
            if genres_relation == "or":
                shows = [s for s in shows if ids_of(s) & set(motn_genre_ids)]
            else:
                shows = [s for s in shows if missing_genres <= ids_of(s)]
        if kw:
            shows = [s for s in shows if kw in f"{s.get('title', '')} {s.get('overview', '')}".lower()]
        found.extend(shows)
    return found, unchecked, has_more


def run_mood_search(parsed: MoodQuery, country: str, page: int = 1, cursor: str | None = None) -> dict:
    """Run one page of a mood search through TMDB (origin requests) or the catalog filter."""
    if parsed.origin_country and tmdb:
        m_types = {"movie": ["movie"], "series": ["tv"]}.get(parsed.show_type, ["movie", "tv"])
        shows, unchecked, has_more = tmdb_origin_search(
            origin_code=parsed.origin_country,
            media_types=m_types,
            motn_genre_ids=parsed.genres,
            genres_relation=parsed.genres_relation,
            rating_min=parsed.rating_min if parsed.rating_min > 60 else 0,
            years=(parsed.year_min, parsed.year_max),
            order_by=parsed.order_by,
            direction="desc",
            country=country,
            keyword=parsed.keyword,
            page=page,
        )
        source, next_cursor = "TMDB origin discovery + Netflix catalog verification", None
    else:
        data = cached_filter_search(
            client,
            cursor=cursor,
            country=country,
            genres=",".join(parsed.genres) or None,
            genres_relation=parsed.genres_relation,
            show_type=parsed.show_type,
            rating_min=parsed.rating_min,
            year_min=parsed.year_min,
            year_max=parsed.year_max,
            original_language=parsed.original_language,
            keyword=parsed.keyword,
            order_by=parsed.order_by,
            order_direction="desc",
        )
        shows, unchecked = data.get("shows", []), 0
        has_more, next_cursor = data.get("hasMore", False), data.get("nextCursor")
        source = "Streaming Availability catalog filter"
        if parsed.origin_country:
            source += " (add a free TMDB key for exact country-of-origin filtering)"
    return {"shows": filter_shows_post(shows, parsed), "unchecked": unchecked, "hasMore": has_more,
            "page": page, "cursor": next_cursor, "source": source}


def split_by_availability(shows: list[dict], country: str) -> tuple[list[dict], list[dict], int]:
    """Look each show up in `country`. Returns (not on Netflix there, on Netflix there, unchecked)."""
    with ThreadPoolExecutor(max_workers=8) as pool:
        looked_up = list(pool.map(lambda s: lookup_show(client, s["id"], country), shows))
    absent, present, unchecked = [], [], 0
    for show, (found, _) in zip(shows, looked_up):
        if not found:
            unchecked += 1
        elif netflix_option_for_country(found, country):
            present.append(found)
        else:
            absent.append(show)
    return absent, present, unchecked


def build_world_map(full_show: dict, rows: list[dict]) -> go.Figure:
    """Build a dark Netflix-themed choropleth world map of title availability."""
    iso3_list, z_vals, hover_texts = [], [], []
    for r in rows:
        iso3 = alpha2_to_alpha3(r["_cc"])
        if not iso3:
            continue
        avail = 1 if r["On Netflix"] == "✅" else 0
        iso3_list.append(iso3)
        z_vals.append(avail)
        if avail:
            bits = [f"<b>{r['Country']}</b>", "✅ On Netflix"]
            if r["Quality"]:
                bits.append(f"Quality: {r['Quality']}")
            if r["Since"]:
                bits.append(f"Since: {r['Since']}")
            if r["Leaving soon"]:
                bits.append(f"⚠️ {r['Leaving soon']}")
            hover_texts.append("<br>".join(bits))
        else:
            hover_texts.append(f"<b>{r['Country']}</b><br>Not on Netflix")

    fig = go.Figure(go.Choropleth(
        locations=iso3_list,
        z=z_vals,
        text=hover_texts,
        hoverinfo="text",
        colorscale=[[0.0, "#262626"], [1.0, "#E50914"]],
        zmin=0,
        zmax=1,
        showscale=False,
        marker_line_color="#141414",
        marker_line_width=0.6,
    ))
    fig.update_layout(
        geo=dict(
            showframe=False,
            showcoastlines=True,
            coastlinecolor="#3a3a3a",
            showland=True,
            landcolor="#1b1b1b",
            showocean=True,
            oceancolor="#111111",
            bgcolor="#141414",
            projection_type="natural earth",
        ),
        paper_bgcolor="#141414",
        plot_bgcolor="#141414",
        margin=dict(l=0, r=0, t=8, b=0),
        height=390,
    )
    return fig


# --------------------------------------------------------------------- #
# Tabs
# --------------------------------------------------------------------- #
(
    tab_mood,
    tab_new,
    tab_top,
    tab_compare,
    tab_genre,
    tab_similar,
    tab_watch,
) = st.tabs([
    "✨ Mood Search",
    "🆕 New & Leaving",
    "🔝 Top 10",
    "🌍 Global Map & Diff",
    "🎯 Genre & Origin",
    "💡 Similar Shows",
    "⭐ Watchlist",
])

# ===================================================================== #
# Tab 1: Natural-language Mood & Vibe Discovery
# ===================================================================== #
with tab_mood:
    st.subheader("Describe what you're in the mood for")
    st.caption(
        "Type a plain-English request — our deterministic NLP parser extracts origin country, genres, "
        "era, rating, hidden-gem intent, and runtime ceiling with zero paid LLM keys."
    )

    m_country = pick_country("Streaming country (your Netflix)", "mood_country")

    # Quick one-click preset vibe chips
    st.caption("Quick vibes:")
    preset_cols = st.columns(len(PRESET_VIBES))
    for col, preset in zip(preset_cols, PRESET_VIBES):
        with col:
            if st.button(preset["label"], key=f"preset_{preset['label']}", width="stretch"):
                st.session_state["mood_prompt_input"] = preset["prompt"]
                st.session_state["mood_autorun"] = True
                st.rerun()

    with st.form("mood_form", clear_on_submit=False):
        c_in, c_go = st.columns([4, 1])
        with c_in:
            prompt_text = st.text_input(
                "Mood prompt",
                key="mood_prompt_input",
                placeholder="e.g. cozy Nigerian comedy under 2 hours, dark Korean sci-fi thriller from 2020s…",
                label_visibility="collapsed",
            )
        with c_go:
            mood_submit = st.form_submit_button("✨ Discover", width="stretch")

    should_run = mood_submit or st.session_state.pop("mood_autorun", False)
    if should_run and prompt_text.strip():
        parsed = parse_mood_prompt(prompt_text)
        try:
            with st.spinner("Translating mood & querying Netflix catalog…"):
                st.session_state["mood_state"] = {
                    "parsed": parsed, "country": m_country, **run_mood_search(parsed, m_country)}
        except (ApiError, TmdbError) as exc:
            st.error(str(exc))

    m_state = st.session_state.get("mood_state")
    if m_state and m_state["country"] == m_country:
        chips_html = "".join(f'<span class="nf-chip">{html.escape(c)}</span>' for c in m_state["parsed"].chips)
        st.markdown(f'<div class="nf-chips">{chips_html}</div>', unsafe_allow_html=True)
        st.caption(f"Found **{len(m_state['shows'])}** titles on Netflix ({country_labels[m_country]}) · {m_state['source']}")
        warn_unchecked(m_state["unchecked"])
        if m_state["shows"]:
            render_show_grid(m_state["shows"], m_country, "mood")
        else:
            st.info("No exact matches found for that combination — try relaxing one constraint (e.g. rating or era).")
        if m_state["hasMore"] and st.button("Load more", key="mood_more"):
            try:
                with st.spinner("Loading more…"):
                    more = run_mood_search(m_state["parsed"], m_country, m_state["page"] + 1, m_state["cursor"])
                seen = {s["id"] for s in m_state["shows"]}
                st.session_state["mood_state"] = {
                    **m_state, **more,
                    "shows": m_state["shows"] + [s for s in more["shows"] if s["id"] not in seen],
                    "unchecked": m_state["unchecked"] + more["unchecked"],
                }
                st.rerun()
            except (ApiError, TmdbError) as exc:
                st.error(str(exc))

# ===================================================================== #
# Tab 2: New & Leaving tracker
# ===================================================================== #
with tab_new:
    st.subheader("Track what's coming and going on Netflix")
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        country = pick_country("Country", "new_country")
    with c2:
        change_type = st.selectbox("Change type", list(CHANGE_TYPES),
                                   format_func=CHANGE_TYPES.get, key="new_type")
    with c3:
        show_type = st.selectbox("Show type", ["all", "movie", "series"], key="new_stype")
    with c4:
        days = st.slider("Days window", 1, 31, 7, key="new_days",
                         help="Look-back for past changes, look-ahead for future ones (API max: 31 days).")

    # Bucket timestamp to 15-min intervals so @st.cache_data actually hits across reruns!
    now_bucket = bucket_now_ts(900)
    is_past = change_type in ("new", "removed", "updated")
    from_ts, to_ts = (now_bucket - days * 86400, now_bucket) if is_past else (now_bucket, now_bucket + days * 86400)
    change_kwargs = dict(change_type=change_type,
                         show_type=None if show_type == "all" else show_type,
                         from_ts=from_ts, to_ts=to_ts)
    sig = ("changes", country, change_type, show_type, days)

    b_col, v_col = st.columns([1.2, 2])
    with b_col:
        fetch_clicked = st.button("🔄 Fetch changes", key="new_fetch", width="stretch")
    with v_col:
        new_view = st.radio("View", ["📋 Table", "🎞️ Poster cards"], horizontal=True,
                            key="new_view", label_visibility="collapsed")

    if fetch_clicked:
        try:
            with st.spinner("Fetching catalog changes…"):
                data = cached_changes(client, country=country, **change_kwargs)
            st.session_state["new_state"] = {
                "sig": sig, "changes": data.get("changes", []),
                "shows": data.get("shows", {}),
                "cursor": data.get("nextCursor"), "hasMore": data.get("hasMore", False),
            }
        except ApiError as exc:
            st.error(str(exc))

    state = st.session_state.get("new_state")
    if state and state["sig"] == sig:
        rows = []
        unique_shows: list[dict] = []
        seen_show_ids: set[str] = set()
        for ch in state["changes"]:
            sid = ch.get("showId")
            show = state["shows"].get(sid) or {}
            if sid and show and sid not in seen_show_ids:
                seen_show_ids.add(sid)
                unique_shows.append(show)
            rows.append({
                "Date": ts_to_date(ch.get("timestamp")),
                "Title": show.get("title", "—"),
                "Type": "🎬 Movie" if ch.get("showType") == "movie" else "📺 Series",
                "Year": show_year(show),
                "Rating": show.get("rating") or "—",
                "Netflix": ch.get("link") or "",
            })

        k1, k2, k3 = st.columns(3)
        k1.metric("Changes loaded", len(rows))
        k2.metric("Movies", sum(1 for r in rows if "Movie" in r["Type"]))
        k3.metric("Series", sum(1 for r in rows if "Series" in r["Type"]))

        if new_view.startswith("📋"):
            st.dataframe(rows, hide_index=True, width="stretch",
                         column_config={"Netflix": st.column_config.LinkColumn("Netflix", display_text="Open ▶")})
        else:
            render_show_grid(unique_shows, country, "newcard")

        dl_col, more_col = st.columns([1, 1])
        with dl_col:
            st.download_button("📥 Download CSV", to_csv(rows),
                               file_name=f"netflix_{change_type}_{country}.csv",
                               mime="text/csv", key="new_csv")
        with more_col:
            if state["hasMore"] and st.button("Load more", key="new_more"):
                try:
                    data = cached_changes(client, cursor=state["cursor"], country=country, **change_kwargs)
                    seen = {(c.get("showId"), c.get("changeType"), c.get("timestamp")) for c in state["changes"]}
                    state["changes"] += [c for c in data.get("changes", [])
                                         if (c.get("showId"), c.get("changeType"), c.get("timestamp")) not in seen]
                    state["shows"].update(data.get("shows", {}))
                    state["cursor"], state["hasMore"] = data.get("nextCursor"), data.get("hasMore", False)
                except ApiError as exc:
                    st.error(str(exc))
                st.rerun()

# ===================================================================== #
# Tab 3: Official Netflix Top 10
# ===================================================================== #
with tab_top:
    st.subheader("Official Netflix Top 10")
    c1, c2 = st.columns(2)
    with c1:
        t_country = pick_country("Country", "top_country")
    with c2:
        t_type = st.radio("List", ["series", "movie", "all"], key="top_type", horizontal=True,
                          format_func={"series": "📺 Series", "movie": "🎬 Movies",
                                       "all": "Everything"}.get)
    try:
        top = cached_top_shows(client, t_country, "netflix",
                               None if t_type == "all" else t_type)
    except ApiError as exc:
        st.error(str(exc))
        top = []
    if not top:
        st.info("No Top 10 data available for this combination.")
    for rank, show in enumerate(top, 1):
        opt = netflix_option_for_country(show, t_country)
        cols = st.columns([0.45, 0.9, 4.2])
        with cols[0]:
            st.markdown(f"<h1 style='color:#E50914;margin:0'>#{rank}</h1>", unsafe_allow_html=True)
        with cols[1]:
            p = poster_url(show)
            if p:
                st.image(p, width="stretch")
        with cols[2]:
            st.markdown(f"### {show.get('title', '?')} ({show_year(show)})")
            meta = []
            rt = format_runtime(show)
            if rt:
                meta.append(rt)
            if show.get("rating"):
                meta.append(f"⭐ {show['rating']}/100")
            q_lbl = quality_label(opt)
            if q_lbl:
                meta.append(q_lbl)
            meta += genre_names(show)[:3]
            st.caption(" · ".join(meta))

            exp_lbl = expiry_label(opt)
            if exp_lbl:
                st.warning(f"⚠️ {exp_lbl}")

            act1, act2, _ = st.columns([1.3, 1.1, 2.6])
            with act1:
                if opt and opt.get("link"):
                    st.link_button("▶ Watch on Netflix", opt["link"], width="stretch")
            with act2:
                show_id = show.get("id")
                if show_id:
                    in_wl = any(i.get("id") == show_id
                                for i in st.session_state.get("watchlist", []))
                    if st.button("✖ Remove" if in_wl else "⭐ Watchlist",
                                 key=f"wlbtn_top_{rank}_{show_id}", width="stretch"):
                        wl = st.session_state.get("watchlist", [])
                        st.session_state["watchlist"] = (
                            remove_from_watchlist(show_id, current=wl) if in_wl
                            else add_to_watchlist(show, current=wl)
                        )
                        st.rerun()
            render_details_expander(show, opt, f"top_{rank}")
        st.divider()

# ===================================================================== #
# Tab 4: Global Availability Map & Two-Country Catalog Diff
# ===================================================================== #
with tab_compare:
    cmp_mode = st.radio(
        "Mode",
        ["🗺️ Title Global Availability Map", "⚖️ Two-Country Catalog Diff"],
        horizontal=True,
        key="cmp_mode",
        label_visibility="collapsed",
    )

    if cmp_mode.startswith("🗺️"):
        st.subheader("Where in the world is a title streaming on Netflix?")
        search_country = pick_country("Search catalog region", "cmp_country")
        picked = title_picker("cmp", search_country)

        if picked and st.button("🌍 Map global availability", key="cmp_run"):
            try:
                with st.spinner("Checking all countries…"):
                    # No country param -> streamingOptions for ALL supported countries
                    st.session_state["cmp_full"] = cached_show(client, picked["id"], None)
            except ApiError as exc:
                st.error(str(exc))

        full = st.session_state.get("cmp_full")
        # Only show the map for the title that is currently selected
        if full and picked and full.get("id") == picked.get("id"):
            head = st.columns([1, 4])
            with head[0]:
                p = poster_url(full)
                if p:
                    st.image(p, width="stretch")
            with head[1]:
                st.markdown(f"### {full.get('title', '?')} ({show_year(full)})")
                st.caption((full.get("overview") or "")[:500])
                elsewhere = where_to_watch(full, search_country)
                if elsewhere:
                    st.markdown(f"{country_labels[search_country]}: {elsewhere}")

            rows = []
            for cc in country_codes:
                opt = netflix_option_for_country(full, cc)
                rows.append({
                    "_cc": cc,
                    "Country": countries[cc].get("name", cc.upper()),
                    "On Netflix": "✅" if opt else "—",
                    "Quality": quality_label(opt),
                    "Since": ts_to_date(opt.get("availableSince")) if opt and opt.get("availableSince") else "",
                    "Leaving soon": expiry_label(opt),
                    "Netflix": opt.get("link", "") if opt else "",
                })
            rows.sort(key=lambda r: (r["On Netflix"] != "✅", r["Country"]))
            available = sum(1 for r in rows if r["On Netflix"] == "✅")
            uhd_count = sum(1 for r in rows if "4K" in r["Quality"])
            pct = round(100 * available / len(country_codes)) if country_codes else 0

            m1, m2, m3 = st.columns(3)
            m1.metric("Netflix countries", f"{available} / {len(country_codes)}")
            m2.metric("Global reach", f"{pct}%")
            m3.metric("4K UHD markets", uhd_count)

            st.plotly_chart(build_world_map(full, rows), width="stretch")

            only_avail = st.checkbox("Show only countries where it's on Netflix", value=True, key="cmp_only_avail")
            display_rows = [
                {k: v for k, v in r.items() if not k.startswith("_")}
                for r in rows
                if (not only_avail or r["On Netflix"] == "✅")
            ]
            st.dataframe(display_rows, hide_index=True, width="stretch",
                         column_config={"Netflix": st.column_config.LinkColumn("Netflix", display_text="Open ▶")})
            export_rows = [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows]
            st.download_button("📥 Download CSV", to_csv(export_rows),
                               file_name=f"netflix_availability_{full.get('imdbId') or full.get('id')}.csv",
                               mime="text/csv", key="cmp_csv")
    else:
        st.subheader("Compare top Netflix catalogs between two countries")
        st.caption("Compares each country's 20 most popular matching titles (rated 60+). "
                   "A title in only one list may still be on Netflix in the other country.")
        d1, d2, d3, d4 = st.columns(4)
        with d1:
            cc_a = pick_country("Country A", "diff_cc_a", default_cc=home_country)
        with d2:
            alt_default = "gb" if home_country != "gb" else "jp"
            cc_b = pick_country("Country B", "diff_cc_b", default_cc=alt_default)
        with d3:
            diff_genre = st.selectbox("Genre filter", ["All genres"] + list(genre_name_to_id.keys()), key="diff_genre")
        with d4:
            diff_type = st.selectbox("Show type", ["all", "movie", "series"], key="diff_type")

        if st.button("⚖️ Compare catalogs", key="diff_run"):
            if cc_a == cc_b:
                st.warning("Pick two different countries to compare.")
            else:
                g_id = None if diff_genre == "All genres" else genre_name_to_id[diff_genre]
                s_type = None if diff_type == "all" else diff_type
                try:
                    with st.spinner(f"Comparing {country_labels[cc_a]} vs {country_labels[cc_b]}…"):
                        def _pull(cc: str) -> list[dict]:
                            return cached_filter_search(
                                client, country=cc, genres=g_id, show_type=s_type,
                                rating_min=60, order_by="popularity_1year", order_direction="desc",
                            ).get("shows", [])

                        with ThreadPoolExecutor(max_workers=2) as pool:
                            shows_a, shows_b = list(pool.map(_pull, [cc_a, cc_b]))

                    ids_a = {s["id"]: s for s in shows_a if s.get("id")}
                    ids_b = {s["id"]: s for s in shows_b if s.get("id")}
                    only_a = [s for sid, s in ids_a.items() if sid not in ids_b]
                    only_b = [s for sid, s in ids_b.items() if sid not in ids_a]
                    both = [s for sid, s in ids_a.items() if sid in ids_b]
                    st.session_state["diff_state"] = {
                        "cc_a": cc_a, "cc_b": cc_b,
                        "only_a": only_a, "only_b": only_b, "both": both,
                        "verified": False, "unchecked": 0,
                    }
                except ApiError as exc:
                    st.error(str(exc))

        d_state = st.session_state.get("diff_state")
        if d_state:
            name_a = countries[d_state["cc_a"]].get("name", d_state["cc_a"].upper())
            name_b = countries[d_state["cc_b"]].get("name", d_state["cc_b"].upper())
            total_unique = len(d_state["only_a"]) + len(d_state["only_b"]) + len(d_state["both"])
            overlap = round(100 * len(d_state["both"]) / total_unique) if total_unique else 0

            verified = d_state["verified"]
            label_a = f"Not on Netflix in {name_b}" if verified else f"Only in {name_a}'s top 20"
            label_b = f"Not on Netflix in {name_a}" if verified else f"Only in {name_b}'s top 20"
            label_both = "On Netflix in both" if verified else "In both top 20s"

            to_check = len(d_state["only_a"]) + len(d_state["only_b"])
            if verified:
                st.success("Checked: the first two lists really are missing from the other country's Netflix.")
                warn_unchecked(d_state["unchecked"])
            elif to_check and st.button(f"🔎 Check which are really exclusive (up to {to_check} API calls)",
                                        key="diff_verify"):
                with st.spinner("Checking each title in the other country…"):
                    only_a, also_in_b, failed_a = split_by_availability(d_state["only_a"], d_state["cc_b"])
                    only_b, also_in_a, failed_b = split_by_availability(d_state["only_b"], d_state["cc_a"])
                # Shared titles are shown with country A's details, so keep A's copy of them
                b_ids = {s["id"] for s in also_in_b}
                st.session_state["diff_state"] = {
                    **d_state, "only_a": only_a, "only_b": only_b,
                    "both": d_state["both"] + [s for s in d_state["only_a"] if s["id"] in b_ids] + also_in_a,
                    "verified": True, "unchecked": failed_a + failed_b,
                }
                st.rerun()

            k1, k2, k3, k4 = st.columns(4)
            k1.metric(label_a, len(d_state["only_a"]))
            k2.metric(label_b, len(d_state["only_b"]))
            k3.metric(label_both, len(d_state["both"]))
            k4.metric("Overlap" if verified else "Top 20 overlap", f"{overlap}%")

            sub_a, sub_b, sub_both = st.tabs([
                f"{label_a} ({len(d_state['only_a'])})",
                f"{label_b} ({len(d_state['only_b'])})",
                f"{label_both} ({len(d_state['both'])})",
            ])
            with sub_a:
                render_show_grid(d_state["only_a"], d_state["cc_a"], "diff_a")
            with sub_b:
                render_show_grid(d_state["only_b"], d_state["cc_b"], "diff_b")
            with sub_both:
                render_show_grid(d_state["both"], d_state["cc_a"], "diff_both")

# ===================================================================== #
# Tab 5: Genre & Origin Explorer
# ===================================================================== #
with tab_genre:
    st.subheader("Browse Netflix by genre, country of origin, rating, year & more")
    with st.form("gx_form", clear_on_submit=False):
        c1, c2, c3 = st.columns(3)
        with c1:
            g_country = pick_country("Streaming country (your Netflix)", "gx_country")
            picked_genres = st.multiselect("Genres", list(genre_name_to_id.keys()), key="gx_genres")
            relation = st.radio("Match", ["all selected genres", "any selected genre"],
                                key="gx_rel", horizontal=True)
            hidden_gems = st.checkbox("💎 Hidden Gems mode (rating ≥ 72, sorted by rating)", key="gx_gems")
        with c2:
            g_type = st.selectbox("Show type", ["all", "movie", "series"], key="gx_stype")
            rating_min = st.slider("Minimum rating (0–100)", 0, 100, 60, key="gx_rating")
            current_year = datetime.now().year
            years = st.slider("Release years", 1920, current_year, (2000, current_year), key="gx_years")
        with c3:
            origin_label = st.selectbox("Country of origin 🌍 (e.g. Nigeria = Nollywood)",
                                        list(ORIGIN_COUNTRIES), key="gx_origin",
                                        help="Where content is MADE. Powered by TMDB — needs a free TMDB key.")
            lang_label = st.selectbox("Original language", list(LANGUAGES), key="gx_lang",
                                      help="Ignored when a country of origin is selected.")
            keyword = st.text_input("Keyword (in title/plot)", key="gx_kw", placeholder="e.g. zombie, heist…")
            order_by = st.selectbox("Sort by", list(ORDER_BY), index=2,
                                    format_func=ORDER_BY.get, key="gx_order")
            direction = st.radio("Order", ["descending", "ascending"], key="gx_dir", horizontal=True)

        gx_submitted = st.form_submit_button("🔎 Search Netflix catalog", width="stretch")

    eff_rating = max(rating_min, 72) if hidden_gems else rating_min
    eff_order = "rating" if hidden_gems else order_by
    origin_code = ORIGIN_COUNTRIES[origin_label]
    genre_id_list = [genre_name_to_id[n] for n in picked_genres]
    genres_relation = "and" if relation.startswith("all") else "or"
    filter_kwargs = dict(
        genres=",".join(genre_id_list) or None,
        genres_relation=genres_relation,
        show_type=None if g_type == "all" else g_type,
        rating_min=eff_rating,
        year_min=years[0], year_max=years[1],
        original_language=LANGUAGES[lang_label] or None,
        keyword=keyword.strip() or None,
        order_by=eff_order, order_direction="desc" if direction.startswith("desc") else "asc",
    )
    sig = ("genre", g_country, origin_code, hidden_gems, tuple(sorted(filter_kwargs.items())))

    if gx_submitted:
        if origin_code and not tmdb:
            st.error("Country-of-origin search is powered by TMDB — add a free TMDB_API_KEY "
                     "to your secrets or sidebar ([themoviedb.org/settings/api](https://www.themoviedb.org/settings/api)). "
                     "Tip: the Original language filter works without it.")
        elif origin_code:
            media_types = {"all": ["movie", "tv"], "movie": ["movie"], "series": ["tv"]}[g_type]
            try:
                with st.spinner("Discovering via TMDB + checking Netflix availability…"):
                    shows, unchecked, has_more = tmdb_origin_search(
                        origin_code, media_types, genre_id_list, genres_relation, eff_rating,
                        years, eff_order, direction, g_country, keyword=keyword.strip() or None)
                st.session_state["gx_state"] = {"sig": sig, "shows": shows,
                                                "mode": "tmdb", "page": 1,
                                                "unchecked": unchecked, "hasMore": has_more}
            except TmdbError as exc:
                st.error(str(exc))
        else:
            try:
                with st.spinner("Searching Netflix catalog…"):
                    data = cached_filter_search(client, country=g_country, **filter_kwargs)
                st.session_state["gx_state"] = {
                    "sig": sig, "shows": data.get("shows", []), "mode": "motn",
                    "cursor": data.get("nextCursor"), "hasMore": data.get("hasMore", False),
                }
            except ApiError as exc:
                st.error(str(exc))

    g_state = st.session_state.get("gx_state")
    if g_state and g_state["sig"] == sig:
        suffix = " — via TMDB origin discovery" if g_state.get("mode") == "tmdb" else ""
        st.caption(f"{len(g_state['shows'])} titles on Netflix{suffix}")
        warn_unchecked(g_state.get("unchecked", 0))
        render_show_grid(g_state["shows"], g_country, "gx")
        if g_state.get("mode") == "tmdb":
            # Offered even with no matches: a page can be empty while later pages aren't
            if g_state["hasMore"] and st.button("Load more", key="gx_more"):
                media_types = {"all": ["movie", "tv"], "movie": ["movie"],
                               "series": ["tv"]}[g_type]
                try:
                    with st.spinner("Loading more…"):
                        more, unchecked, has_more = tmdb_origin_search(
                            origin_code, media_types, genre_id_list, genres_relation, eff_rating,
                            years, eff_order, direction, g_country,
                            keyword=keyword.strip() or None, page=g_state["page"] + 1)
                    seen = {s["id"] for s in g_state["shows"]}
                    g_state["shows"] += [s for s in more if s["id"] not in seen]
                    g_state["page"] += 1
                    g_state["unchecked"] += unchecked
                    g_state["hasMore"] = has_more
                except TmdbError as exc:
                    st.error(str(exc))
                st.rerun()
        elif g_state.get("hasMore") and st.button("Load more", key="gx_more"):
            try:
                data = cached_filter_search(client, cursor=g_state["cursor"],
                                            country=g_country, **filter_kwargs)
                seen = {s["id"] for s in g_state["shows"]}
                g_state["shows"] += [s for s in data.get("shows", []) if s["id"] not in seen]
                g_state["cursor"], g_state["hasMore"] = data.get("nextCursor"), data.get("hasMore", False)
            except ApiError as exc:
                st.error(str(exc))
            st.rerun()

# ===================================================================== #
# Tab 6: Similar shows / recommender
# ===================================================================== #
with tab_similar:
    st.subheader("Find shows similar to one you like — that are on Netflix")
    s_country = pick_country("Country", "sim_country")
    seed = title_picker("sim", s_country)

    if seed:
        seed_sig = (s_country, seed.get("id"))
        st.markdown(f"**Seed:** {seed.get('title', '?')} ({show_year(seed)}) — "
                    f"{', '.join(genre_names(seed))}")
        GENRE_MODE = "⚡ Genre match (fast, 1 API call)"
        TMDB_MODE = "🧠 TMDB recommendations (smarter, cached)"
        modes = ([TMDB_MODE, GENRE_MODE] if tmdb else [GENRE_MODE])
        if not tmdb:
            st.caption("Add a free [TMDB API key](https://www.themoviedb.org/settings/api) "
                       "in the sidebar or secrets for smarter recommendations.")
        mode = st.radio("Recommendation engine", modes, key="sim_mode", horizontal=True)

        if st.button("💡 Find similar on Netflix", key="sim_run"):
            if mode == GENRE_MODE:
                seed_genre_ids = ",".join(g["id"] for g in seed.get("genres", [])[:3] if g.get("id"))
                try:
                    data = cached_filter_search(
                        client, country=s_country,
                        genres=seed_genre_ids or None, genres_relation="and",
                        show_type=seed.get("showType"), rating_min=60,
                        order_by="popularity_1year", order_direction="desc")
                    found = [s for s in data.get("shows", []) if s.get("id") != seed.get("id")][:24]
                    st.session_state["sim_state"] = {
                        "sig": seed_sig, "shows": found,
                        "note": f"{len(found)} genre-matched titles on Netflix ({country_labels[s_country]}).",
                    }
                except ApiError as exc:
                    st.error(str(exc))
            else:
                tmdb_ref = seed.get("tmdbId") or ""  # e.g. "movie/550" or "tv/1399"
                if "/" not in tmdb_ref:
                    st.warning("This title has no TMDB id — use genre match instead.")
                else:
                    media_type, tmdb_id = tmdb_ref.split("/", 1)
                    try:
                        recs = (
                            cached_tmdb_recommendations(tmdb, media_type, tmdb_id)
                            + cached_tmdb_similar(tmdb, media_type, tmdb_id)
                        )
                    except TmdbError as exc:
                        st.error(str(exc))
                        recs = []
                    unique = list({r["id"]: r for r in recs}.values())[:20]
                    ids = [f"{media_type}/{r['id']}" for r in unique]

                    unchecked = 0
                    found, prog = [], st.progress(0.0, text="Checking Netflix availability…")
                    with ThreadPoolExecutor(max_workers=8) as pool:
                        futures = [pool.submit(lookup_show, client, mid, s_country) for mid in ids]
                        for done, fut in enumerate(as_completed(futures), 1):
                            s, err = fut.result()
                            unchecked += bool(err)
                            if s and netflix_option_for_country(s, s_country):
                                found.append(s)
                            prog.progress(done / max(len(ids), 1), text=f"Checking {done}/{len(ids)}…")
                    prog.empty()
                    st.session_state["sim_state"] = {
                        "sig": seed_sig, "shows": found,
                        "note": f"{len(found)} of the {len(unique)} closest TMDB matches are on "
                                f"Netflix in {country_labels[s_country]}.",
                        "unchecked": unchecked,
                    }

        sim_state = st.session_state.get("sim_state")
        if sim_state and sim_state["sig"] == seed_sig:
            st.caption(sim_state["note"])
            warn_unchecked(sim_state.get("unchecked", 0))
            if sim_state["shows"]:
                render_show_grid(sim_state["shows"], s_country, "sim")
            else:
                st.warning("No similar titles found on Netflix in this country — "
                           "try genre match or another country.")

# ===================================================================== #
# Tab 7: Watchlist with leaving-soon alerts & JSON backup/restore
# ===================================================================== #
with tab_watch:
    st.subheader("Your watchlist")
    wl = st.session_state.get("watchlist", [])

    # Backup & restore controls (essential for public cloud visitors)
    with st.expander("💾 Backup / Import watchlist JSON"):
        imp_col, exp_col = st.columns(2)
        with imp_col:
            uploaded = st.file_uploader("Import watchlist.json", type=["json"], key="wl_upload")
            if uploaded is not None and st.button("Import & merge", key="wl_import_btn"):
                try:
                    merged, added = import_watchlist_json(uploaded.getvalue(), current=wl)
                    st.session_state["watchlist"] = merged
                    st.success(f"Imported {added} new title(s).")
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
        with exp_col:
            st.download_button(
                "📥 Download watchlist.json",
                export_watchlist_json(wl),
                file_name="netflix_watchlist.json",
                mime="application/json",
                disabled=not wl,
                width="stretch",
                key="wl_json_dl",
            )
            if wl and st.button("🗑️ Clear watchlist", key="wl_clear_btn", width="stretch"):
                st.session_state["watchlist"] = []
                save_watchlist([])
                st.rerun()

    if not wl:
        st.info("Your watchlist is empty. Add titles with the **⭐ Watchlist** button "
                "on any card in the other tabs, or import a `watchlist.json` backup above.")
    else:
        w_country = pick_country("Check availability in", "wl_country")
        # Checking costs a call per title, so on a shared key wait until the visitor asks
        if client.max_requests is not None and not st.session_state.get("wl_checked"):
            if st.button(f"🔎 Check availability (up to {len(wl)} API calls)", key="wl_check"):
                st.session_state["wl_checked"] = True
                st.rerun()
            render_plain_watchlist(wl)
        else:
            wl_shows, leaving, unavailable, unchecked_items = [], [], [], []
            with st.spinner("Checking Netflix availability in parallel…"):
                with ThreadPoolExecutor(max_workers=8) as pool:
                    fetched = list(pool.map(
                        lambda item: (item, *lookup_show(client, item["id"], w_country)),
                        wl,
                    ))
            for item, s, err in fetched:
                if err:
                    unchecked_items.append(item)
                    continue
                if not s:
                    unavailable.append(item.get("title", "?"))
                    continue
                wl_shows.append(s)
                opt = netflix_option_for_country(s, w_country)
                if opt and opt.get("expiresSoon"):
                    leaving.append(f"{s.get('title', '?')} ({expiry_label(opt)})")
                elif not opt:
                    unavailable.append(s.get("title", "?"))

            if leaving:
                st.warning("⚠️ Leaving Netflix soon: **" + "**, **".join(leaving) + "**")
            if unchecked_items:
                st.warning("Couldn't check (quota or network error, try again in a minute): "
                           + ", ".join(i.get("title", "?") for i in unchecked_items))
            if unavailable:
                st.info(f"Not on Netflix in {country_labels[w_country]}: " + ", ".join(unavailable))

            render_show_grid(wl_shows, w_country, "wl")
            render_plain_watchlist(unchecked_items)
            st.download_button("📥 Download watchlist CSV", to_csv([
                {
                    "Title": s.get("title"),
                    "Year": show_year(s),
                    "Type": s.get("showType"),
                    "IMDb": s.get("imdbId", ""),
                    "On Netflix": "yes" if netflix_option_for_country(s, w_country) else "no",
                    "Quality": quality_label(netflix_option_for_country(s, w_country)),
                    "Leaving soon": expiry_label(netflix_option_for_country(s, w_country)),
                }
                for s in wl_shows
            ]), file_name="watchlist.csv", mime="text/csv", key="wl_csv")

# --------------------------------------------------------------------- #
# Sidebar quota status (last, so it includes the calls made in this run)
# --------------------------------------------------------------------- #
with quota_box:
    calls_left = client.calls_left
    if calls_left is not None and calls_left <= LOW_QUOTA:
        st.warning(f"Quota is low: {calls_left} catalog lookups left. "
                   + ("Add your own free API key above to keep going." if call_limit else ""))
    st.caption(f"📊 Live API calls (uncached): **{client.request_count}** MOTN · "
               f"**{tmdb.request_count if tmdb else 0}** TMDB")
