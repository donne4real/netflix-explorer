"""🎬 Netflix Explorer — discover what's on Netflix around the world.

Four tools in one Streamlit app:
  1. New & Leaving   — track recent/upcoming Netflix catalog changes per country
  2. Country Compare — see in which countries a title is on Netflix
  3. Genre Explorer  — browse a country's Netflix catalog by genre, rating, year…
  4. Similar Shows   — find shows similar to one you like, filtered to Netflix

Data: Streaming Availability API (https://docs.movieofthenight.com/)
Optional: TMDB (https://www.themoviedb.org/) for smarter recommendations.
"""
from __future__ import annotations

import csv
import io
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

import streamlit as st

from api_client import (
    ApiError, cached_changes, cached_countries, cached_filter_search, cached_genres,
    cached_show, cached_title_search, cached_top_shows, genre_names, get_client,
    netflix_option_for_country, poster_url, show_year,
)
from tmdb_client import TmdbClient, TmdbError, motn_genres_to_tmdb
from watchlist import add_to_watchlist, load_watchlist, remove_from_watchlist

st.set_page_config(page_title="Netflix Explorer", page_icon="🎬", layout="wide")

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


def get_secret(name: str, default: str = "") -> str:
    try:
        return str(st.secrets.get(name, default))
    except Exception:
        return os.environ.get(name, default)


motn_key = get_secret("MOTN_API_KEY")
use_rapidapi = get_secret("MOTN_USE_RAPIDAPI").lower() in ("1", "true", "yes")
tmdb_key = get_secret("TMDB_API_KEY")

st.session_state.setdefault("watchlist", load_watchlist())

with st.sidebar:
    st.title("⚙️ Settings")
    if not motn_key:
        motn_key = st.text_input("Streaming Availability API key", type="password",
                                 help="Free key at developers.movieofthenight.com")
        use_rapidapi = st.checkbox("My key is from RapidAPI")
    else:
        st.success("Streaming Availability API key ✅")
    if tmdb_key:
        st.success("TMDB key ✅")
    else:
        st.caption("No TMDB key — using genre-match recommendations.")
    st.markdown(f"⭐ Watchlist: **{len(st.session_state['watchlist'])}** titles")
    st.markdown("---")
    st.caption("Data: [Streaming Availability API](https://www.movieofthenight.com/about/api/) · "
               "[TMDB](https://www.themoviedb.org/)")

if not motn_key:
    st.title("🎬 Netflix Explorer")
    st.info("Add your **Streaming Availability API** key in the sidebar to get started. "
            "Get a free key at [developers.movieofthenight.com](https://developers.movieofthenight.com/).")
    st.stop()

client = get_client(motn_key, use_rapidapi)
tmdb = TmdbClient(tmdb_key) if tmdb_key else None

try:
    countries = cached_countries(client)   # {"us": {"countryCode": "us", "name": "United States", ...}}
    genres_list = cached_genres(client)    # [{"id": "action", "name": "Action"}, ...]
except ApiError as exc:
    st.error(str(exc))
    st.stop()

country_codes = sorted(countries.keys())
country_labels = {cc: f"{countries[cc].get('name', cc.upper())} ({cc.upper()})" for cc in country_codes}
genre_name_to_id = {g["name"]: g["id"] for g in genres_list}


# --------------------------------------------------------------------- #
# shared UI helpers
# --------------------------------------------------------------------- #
def pick_country(label: str, key: str, default_cc: str = "us") -> str:
    idx = country_codes.index(default_cc) if default_cc in country_codes else 0
    return st.selectbox(label, country_codes, index=idx,
                        format_func=lambda cc: country_labels[cc], key=key)


def title_picker(tab_key: str, country: str) -> dict | None:
    """Search box + result selectbox shared by the Compare and Similar tabs."""
    query = st.text_input("Search for a title", key=f"{tab_key}_q",
                          placeholder="e.g. Breaking Bad, Parasite, Dark…")
    if st.button("Search", key=f"{tab_key}_btn") and query.strip():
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
        labels[f"{icon} {s.get('title', '?')} ({show_year(s)}) — ⭐{s.get('rating', '?')}"] = s
    pick = st.selectbox("Select the exact title", list(labels.keys()), key=f"{tab_key}_pick")
    return labels[pick]


def render_show_card(show: dict, country: str, key_prefix: str) -> None:
    poster = poster_url(show)
    if poster:
        st.image(poster, use_container_width=True)
    st.markdown(f"**{show.get('title', '?')}** ({show_year(show)})")
    bits = ["🎬 Movie" if show.get("showType") == "movie" else "📺 Series"]
    if show.get("rating"):
        bits.append(f"⭐ {show['rating']}/100")
    g = genre_names(show)
    if g:
        bits.append(", ".join(g[:3]))
    st.caption(" · ".join(bits))
    opt = netflix_option_for_country(show, country)
    if opt and opt.get("expiresSoon"):
        st.warning("⚠️ Leaving Netflix soon")
    if opt and opt.get("link"):
        st.link_button("▶ Watch on Netflix", opt["link"], use_container_width=True)
    if show.get("imdbId"):
        st.markdown(f"[IMDb](https://www.imdb.com/title/{show['imdbId']}/)")
    show_id = show.get("id")
    if show_id:
        in_wl = any(i.get("id") == show_id for i in st.session_state.get("watchlist", []))
        if st.button("✖ Remove" if in_wl else "⭐ Watchlist",
                     key=f"wlbtn_{key_prefix}_{show_id}", use_container_width=True):
            st.session_state["watchlist"] = (
                remove_from_watchlist(show_id) if in_wl else add_to_watchlist(show))
            st.rerun()
    overview = (show.get("overview") or "").strip()
    if overview:
        st.caption(overview[:160] + ("…" if len(overview) > 160 else ""))


def render_show_grid(shows: list[dict], country: str, key_prefix: str, cols: int = 4) -> None:
    for row_start in range(0, len(shows), cols):
        for col, show in zip(st.columns(cols), shows[row_start:row_start + cols]):
            with col:
                render_show_card(show, country, key_prefix)


def ts_to_date(ts) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d") if ts else "TBA"


def to_csv(rows: list[dict]) -> bytes:
    """Serialize table rows to CSV bytes (BOM included so Excel opens it cleanly)."""
    buf = io.StringIO()
    if rows:
        writer = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    return buf.getvalue().encode("utf-8-sig")


def check_netflix_availability(media_type: str, tmdb_ids: list[int], country: str) -> list[dict]:
    """Look up TMDB ids ("movie"/"tv" media type) in the catalog API in parallel;
    keep only titles that are on Netflix in `country`."""
    def _fetch(mid):
        try:
            return client.get_show(mid, country)
        except ApiError:
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        fetched = list(pool.map(_fetch, [f"{media_type}/{i}" for i in tmdb_ids]))
    return [s for s in fetched if s and netflix_option_for_country(s, country)]


def tmdb_origin_search(origin_code: str, media_types: list[str], motn_genre_ids: list[str],
                       genres_relation: str, rating_min: int, years: tuple[int, int],
                       order_by: str, direction: str, country: str, page: int = 1) -> list[dict]:
    """Discover titles by country of origin via TMDB, then keep those on Netflix
    in `country`. E.g. origin_code="NG" finds Nollywood titles."""
    found = []
    for mt in media_types:
        tmdb_genres = motn_genres_to_tmdb(motn_genre_ids, mt)
        sort_field = TMDB_SORT.get(order_by, "popularity")
        if isinstance(sort_field, dict):
            sort_field = sort_field[mt]
        params = {
            "with_origin_country": origin_code,
            "sort_by": f"{sort_field}.{'desc' if direction.startswith('desc') else 'asc'}",
            "page": page,
            "vote_count.gte": 5,
            "vote_average.gte": rating_min / 10,
        }
        if tmdb_genres:
            sep = "," if genres_relation == "and" else "|"
            params["with_genres"] = sep.join(str(g) for g in tmdb_genres)
        date_field = "primary_release_date" if mt == "movie" else "first_air_date"
        params[f"{date_field}.gte"] = f"{years[0]}-01-01"
        params[f"{date_field}.lte"] = f"{years[1]}-12-31"
        results = tmdb.discover(mt, **params)
        found += check_netflix_availability(mt, [r["id"] for r in results][:24], country)
    return found


# --------------------------------------------------------------------- #
# Tabs
# --------------------------------------------------------------------- #
tab_new, tab_top, tab_compare, tab_genre, tab_similar, tab_watch = st.tabs(
    ["🆕 New & Leaving", "🔝 Top 10", "🌍 Country Compare",
     "🎯 Genre Explorer", "💡 Similar Shows", "⭐ Watchlist"])

# ===================================================================== #
# Tab 1: New & Leaving tracker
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

    now = int(datetime.now(tz=timezone.utc).timestamp())
    is_past = change_type in ("new", "removed", "updated")
    from_ts, to_ts = (now - days * 86400, now) if is_past else (now, now + days * 86400)
    change_kwargs = dict(change_type=change_type,
                         show_type=None if show_type == "all" else show_type,
                         from_ts=from_ts, to_ts=to_ts)
    sig = ("changes", country, change_type, show_type, days)

    if st.button("Fetch changes", key="new_fetch"):
        try:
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
        for ch in state["changes"]:
            show = state["shows"].get(ch.get("showId")) or {}
            rows.append({
                "Date": ts_to_date(ch.get("timestamp")),
                "Title": show.get("title", "—"),
                "Type": "🎬 Movie" if ch.get("showType") == "movie" else "📺 Series",
                "Year": show_year(show),
                "Rating": show.get("rating") or "—",
                "Netflix": ch.get("link") or "",
            })
        st.dataframe(rows, hide_index=True, use_container_width=True,
                     column_config={"Netflix": st.column_config.LinkColumn("Netflix", display_text="Open ▶")})
        st.caption(f"{len(rows)} changes loaded.")
        st.download_button("📥 Download CSV", to_csv(rows),
                           file_name=f"netflix_{change_type}_{country}.csv",
                           mime="text/csv", key="new_csv")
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
# Tab 2: Netflix Top 10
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
        cols = st.columns([0.5, 1, 4])
        with cols[0]:
            st.markdown(f"## {rank}")
        with cols[1]:
            p = poster_url(show)
            if p:
                st.image(p, use_container_width=True)
        with cols[2]:
            st.markdown(f"**{show.get('title', '?')}** ({show_year(show)})")
            meta = ([f"⭐ {show['rating']}/100"] if show.get("rating") else []) \
                + genre_names(show)[:3]
            st.caption(" · ".join(meta))
            overview = (show.get("overview") or "").strip()
            if overview:
                st.caption(overview[:220] + ("…" if len(overview) > 220 else ""))
            if show.get("imdbId"):
                st.markdown(f"[IMDb](https://www.imdb.com/title/{show['imdbId']}/)")
            show_id = show.get("id")
            if show_id:
                in_wl = any(i.get("id") == show_id
                            for i in st.session_state.get("watchlist", []))
                if st.button("✖ Remove" if in_wl else "⭐ Watchlist",
                             key=f"wlbtn_top_{rank}_{show_id}"):
                    st.session_state["watchlist"] = (
                        remove_from_watchlist(show_id) if in_wl else add_to_watchlist(show))
                    st.rerun()

# ===================================================================== #
# Tab 3: Country comparison
# ===================================================================== #
with tab_compare:
    st.subheader("In which countries is a title on Netflix?")
    search_country = pick_country("Your country (used for the title search)", "cmp_country")
    picked = title_picker("cmp", search_country)

    if picked and st.button("Compare across all countries", key="cmp_run"):
        try:
            # No country param -> streamingOptions for ALL supported countries
            st.session_state["cmp_full"] = cached_show(client, picked["id"], None)
        except ApiError as exc:
            st.error(str(exc))

    full = st.session_state.get("cmp_full")
    if full:
        head = st.columns([1, 4])
        with head[0]:
            p = poster_url(full)
            if p:
                st.image(p, use_container_width=True)
        with head[1]:
            st.markdown(f"### {full.get('title', '?')} ({show_year(full)})")
            st.caption((full.get("overview") or "")[:500])

        rows = []
        for cc in country_codes:
            opt = netflix_option_for_country(full, cc)
            rows.append({
                "Country": countries[cc].get("name", cc.upper()),
                "On Netflix": "✅" if opt else "—",
                "Since": ts_to_date(opt.get("availableSince")) if opt and opt.get("availableSince") else "",
                "Leaving soon": "⚠️" if opt and opt.get("expiresSoon") else "",
                "Netflix": opt.get("link", "") if opt else "",
            })
        rows.sort(key=lambda r: (r["On Netflix"] != "✅", r["Country"]))
        available = sum(1 for r in rows if r["On Netflix"] == "✅")
        st.metric("Netflix availability", f"{available} / {len(country_codes)} countries")
        st.dataframe(rows, hide_index=True, use_container_width=True,
                     column_config={"Netflix": st.column_config.LinkColumn("Netflix", display_text="Open ▶")})
        st.download_button("📥 Download CSV", to_csv(rows),
                           file_name=f"netflix_availability_{full.get('imdbId') or full.get('id')}.csv",
                           mime="text/csv", key="cmp_csv")

# ===================================================================== #
# Tab 3: Genre explorer
# ===================================================================== #
with tab_genre:
    st.subheader("Browse Netflix by genre, country of origin, rating, year & more")
    c1, c2, c3 = st.columns(3)
    with c1:
        g_country = pick_country("Streaming country (your Netflix)", "gx_country")
        picked_genres = st.multiselect("Genres", list(genre_name_to_id.keys()), key="gx_genres")
        relation = st.radio("Match", ["all selected genres", "any selected genre"],
                            key="gx_rel", horizontal=True)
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

    origin_code = ORIGIN_COUNTRIES[origin_label]
    genre_id_list = [genre_name_to_id[n] for n in picked_genres]
    genres_relation = "and" if relation.startswith("all") else "or"
    filter_kwargs = dict(
        genres=",".join(genre_id_list) or None,
        genres_relation=genres_relation,
        show_type=None if g_type == "all" else g_type,
        rating_min=rating_min,
        year_min=years[0], year_max=years[1],
        original_language=LANGUAGES[lang_label] or None,
        keyword=keyword.strip() or None,
        order_by=order_by, order_direction="desc" if direction.startswith("desc") else "asc",
    )
    sig = ("genre", g_country, origin_code, tuple(sorted(filter_kwargs.items())))

    if st.button("Search Netflix catalog", key="gx_search"):
        if origin_code and not tmdb:
            st.error("Country-of-origin search is powered by TMDB — add a free TMDB_API_KEY "
                     "to your secrets (2 min: [themoviedb.org/settings/api](https://www.themoviedb.org/settings/api)). "
                     "Tip: the Original language filter works without it.")
        elif origin_code:
            media_types = {"all": ["movie", "tv"], "movie": ["movie"], "series": ["tv"]}[g_type]
            try:
                with st.spinner("Discovering via TMDB + checking Netflix availability…"):
                    shows = tmdb_origin_search(origin_code, media_types, genre_id_list,
                                               genres_relation, rating_min, years,
                                               order_by, direction, g_country)
                st.session_state["gx_state"] = {"sig": sig, "shows": shows,
                                                "mode": "tmdb", "page": 1}
            except TmdbError as exc:
                st.error(str(exc))
        else:
            try:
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
        render_show_grid(g_state["shows"], g_country, "gx")
        if g_state.get("mode") == "tmdb":
            if g_state["shows"] and st.button("Load more", key="gx_more"):
                media_types = {"all": ["movie", "tv"], "movie": ["movie"],
                               "series": ["tv"]}[g_type]
                try:
                    with st.spinner("Loading more…"):
                        more = tmdb_origin_search(origin_code, media_types, genre_id_list,
                                                  genres_relation, rating_min, years,
                                                  order_by, direction, g_country,
                                                  page=g_state["page"] + 1)
                    seen = {s["id"] for s in g_state["shows"]}
                    g_state["shows"] += [s for s in more if s["id"] not in seen]
                    g_state["page"] += 1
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
# Tab 4: Similar shows / recommender
# ===================================================================== #
with tab_similar:
    st.subheader("Find shows similar to one you like — that are on Netflix")
    s_country = pick_country("Country", "sim_country")
    seed = title_picker("sim", s_country)

    if seed:
        st.markdown(f"**Seed:** {seed.get('title', '?')} ({show_year(seed)}) — "
                    f"{', '.join(genre_names(seed))}")
        GENRE_MODE = "⚡ Genre match (fast, 1 API call)"
        TMDB_MODE = "🧠 TMDB recommendations (smarter)"
        modes = [GENRE_MODE] + ([TMDB_MODE] if tmdb else [])
        if not tmdb:
            st.caption("Add a free [TMDB API key](https://www.themoviedb.org/settings/api) "
                       "to your secrets for smarter recommendations.")
        mode = st.radio("Recommendation engine", modes, key="sim_mode")

        if st.button("Find similar on Netflix", key="sim_run"):
            if mode == GENRE_MODE:
                seed_genre_ids = ",".join(g["id"] for g in seed.get("genres", [])[:3] if g.get("id"))
                try:
                    data = cached_filter_search(
                        client, country=s_country,
                        genres=seed_genre_ids or None, genres_relation="and",
                        show_type=seed.get("showType"), rating_min=60,
                        order_by="popularity_1year", order_direction="desc")
                    st.session_state["sim_results"] = [
                        s for s in data.get("shows", []) if s.get("id") != seed.get("id")][:24]
                except ApiError as exc:
                    st.error(str(exc))
            else:
                tmdb_ref = seed.get("tmdbId") or ""  # e.g. "movie/550" or "tv/1399"
                if "/" not in tmdb_ref:
                    st.warning("This title has no TMDB id — use genre match instead.")
                else:
                    media_type, tmdb_id = tmdb_ref.split("/", 1)
                    try:
                        recs = tmdb.similar(media_type, tmdb_id) + tmdb.recommendations(media_type, tmdb_id)
                    except TmdbError as exc:
                        st.error(str(exc))
                        recs = []
                    unique = list({r["id"]: r for r in recs}.values())[:20]
                    ids = [f"{media_type}/{r['id']}" for r in unique]

                    def _fetch(mid):
                        try:
                            return client.get_show(mid, s_country)
                        except ApiError:
                            return None  # title not in the database — skip

                    found, prog = [], st.progress(0.0, text="Checking Netflix availability…")
                    with ThreadPoolExecutor(max_workers=8) as pool:
                        futures = [pool.submit(_fetch, mid) for mid in ids]
                        for done, fut in enumerate(as_completed(futures), 1):
                            s = fut.result()
                            if s and netflix_option_for_country(s, s_country):
                                found.append(s)
                            prog.progress(done / len(ids),
                                          text=f"Checking {done}/{len(ids)}…")
                    prog.empty()
                    st.session_state["sim_results"] = found
                    st.caption(f"{len(found)} of the {len(unique)} closest matches are on "
                               f"Netflix in {country_labels[s_country]}.")

    sim_results = st.session_state.get("sim_results")
    if sim_results is not None:
        if sim_results:
            render_show_grid(sim_results, s_country, "sim")
        else:
            st.warning("No similar titles found on Netflix in this country — "
                       "try another seed title or country.")

# ===================================================================== #
# Tab 6: Watchlist with leaving-soon alerts
# ===================================================================== #
with tab_watch:
    st.subheader("Your watchlist")
    wl = st.session_state.get("watchlist", [])
    if not wl:
        st.info("Your watchlist is empty. Add titles with the **⭐ Watchlist** button "
                "on any card in the other tabs.")
    else:
        w_country = pick_country("Check availability in", "wl_country")
        wl_shows, leaving, unavailable = [], [], []
        with st.spinner("Checking Netflix availability…"):
            for item in wl:
                try:
                    s = cached_show(client, item["id"], w_country)
                    wl_shows.append(s)
                    opt = netflix_option_for_country(s, w_country)
                    if opt and opt.get("expiresSoon"):
                        leaving.append(s.get("title", "?"))
                    elif not opt:
                        unavailable.append(s.get("title", "?"))
                except ApiError:
                    unavailable.append(item.get("title", "?"))
        if leaving:
            st.warning("⚠️ Leaving Netflix soon: **" + "**, **".join(leaving) + "**")
        if unavailable:
            st.info(f"Not on Netflix in {country_labels[w_country]}: "
                    + ", ".join(unavailable))
        render_show_grid(wl_shows, w_country, "wl")
        st.download_button("📥 Download watchlist CSV", to_csv([
            {"Title": s.get("title"), "Year": show_year(s), "Type": s.get("showType"),
             "IMDb": s.get("imdbId", ""),
             "On Netflix": "yes" if netflix_option_for_country(s, w_country) else "no",
             "Leaving soon": "yes" if (netflix_option_for_country(s, w_country) or {})
             .get("expiresSoon") else ""}
            for s in wl_shows
        ]), file_name="watchlist.csv", mime="text/csv", key="wl_csv")
