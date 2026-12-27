"""Natural-language mood & vibe query parser for Netflix Explorer.

Translates plain-English discovery prompts such as:
  - "cozy Nigerian comedy under 2 hours"
  - "dark twisty Korean sci-fi thriller from the 2020s"
  - "hidden gem French crime series rated above 75"
  - "short 90s action movie"

into structured Streaming Availability / TMDB search parameters, with a
human-readable explanation of every extracted filter. Runs 100% deterministically
with zero paid API keys required.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class MoodQuery:
    raw: str
    genres: list[str] = field(default_factory=list)
    excluded_genres: list[str] = field(default_factory=list)  # "not scary" -> ["horror"]
    genres_relation: str = "and"
    show_type: str | None = None          # "movie" | "series" | None
    origin_country: str | None = None     # ISO alpha-2 uppercase, e.g. "NG", "KR"
    original_language: str | None = None  # ISO 639-1, e.g. "ko", "fr"
    rating_min: int = 60
    year_min: int = 1970
    year_max: int = field(default_factory=lambda: datetime.now().year)
    max_runtime: int | None = None        # minutes (client-side movie filter)
    min_runtime: int | None = None
    order_by: str = "popularity_1year"
    hidden_gem: bool = False
    keyword: str | None = None
    chips: list[str] = field(default_factory=list)  # human-readable filter summary


# (regex pattern, origin_country, original_language, display label)
ORIGIN_PATTERNS: list[tuple[str, str, str | None, str]] = [
    (r"\b(nollywood|nigerian|nigeria|naija)\b", "NG", None, "Origin: Nigeria 🇳🇬"),
    (r"\b(k-?dramas?|korean|south\s+korea)\b", "KR", "ko", "Origin: South Korea 🇰🇷"),
    (r"\b(anime|japanese|japan)\b", "JP", "ja", "Origin: Japan 🇯🇵"),
    (r"\b(bollywood|indian|india)\b", "IN", "hi", "Origin: India 🇮🇳"),
    (r"\b(french|france)\b", "FR", "fr", "Origin: France 🇫🇷"),
    (r"\b(spanish|spain)\b", "ES", "es", "Origin: Spain 🇪🇸"),
    (r"\b(german|germany)\b", "DE", "de", "Origin: Germany 🇩🇪"),
    (r"\b(turkish|turkey)\b", "TR", "tr", "Origin: Turkey 🇹🇷"),
    (r"\b(british|uk|united\s+kingdom|english\s+period)\b", "GB", "en", "Origin: UK 🇬🇧"),
    (r"\b(american|the\s+us|usa|hollywood)\b", "US", "en", "Origin: US 🇺🇸"),
    (r"\b(brazilian|brazil)\b", "BR", "pt", "Origin: Brazil 🇧🇷"),
    (r"\b(mexican|mexico)\b", "MX", "es", "Origin: Mexico 🇲🇽"),
    (r"\b(italian|italy)\b", "IT", "it", "Origin: Italy 🇮🇹"),
    (r"\b(thai|thailand)\b", "TH", "th", "Origin: Thailand 🇹🇭"),
    (r"\b(ghanaian|ghana)\b", "GH", None, "Origin: Ghana 🇬🇭"),
    (r"\b(kenyan|kenya)\b", "KE", None, "Origin: Kenya 🇰🇪"),
    (r"\b(south\s+african|south\s+africa)\b", "ZA", None, "Origin: South Africa 🇿🇦"),
    (r"\b(egyptian|egypt)\b", "EG", "ar", "Origin: Egypt 🇪🇬"),
    (r"\b(chinese|china)\b", "CN", "zh", "Origin: China 🇨🇳"),
    (r"\b(polish|poland)\b", "PL", "pl", "Origin: Poland 🇵🇱"),
    (r"\b(swedish|sweden|nordic|scandi)\b", "SE", None, "Origin: Sweden 🇸🇪"),
    (r"\b(danish|denmark)\b", "DK", None, "Origin: Denmark 🇩🇰"),
    (r"\b(colombian|colombia)\b", "CO", "es", "Origin: Colombia 🇨🇴"),
    (r"\b(argentin(?:e|ian)|argentina)\b", "AR", "es", "Origin: Argentina 🇦🇷"),
    (r"\b(filipino|philippines)\b", "PH", None, "Origin: Philippines 🇵🇭"),
    (r"\b(indonesian|indonesia)\b", "ID", None, "Origin: Indonesia 🇮🇩"),
]

# (regex pattern, list of MOTN genre ids)
GENRE_AND_MOOD_PATTERNS: list[tuple[str, list[str]]] = [
    (r"\b(rom-?coms?|romantic\s+comed(?:y|ies))\b", ["romance", "comedy"]),
    (r"\b(k-?dramas?)\b", ["drama"]),
    (r"\b(anime|animated|animation|cartoons?)\b", ["animation"]),
    (r"\b(sci-?fi|science\s+fiction|futuristic|cyberpunk|dystopian|space)\b", ["scifi"]),
    (r"\b(thrillers?|suspense(?:ful)?|tense|twisty|mind-?bending|psychological)\b", ["thriller"]),
    (r"\b(myster(?:y|ies)|whodunit|detective)\b", ["mystery"]),
    (r"\b(crimes?|heists?|gangster|mafia|noir|murder)\b", ["crime"]),
    (r"\b(comed(?:y|ies)|funny|hilarious|sitcoms?|lighthearted)\b", ["comedy"]),
    (r"\b(cozy|feel-?good|heartwarming|wholesome|uplifting)\b", ["comedy", "family"]),
    (r"\b(horrors?|scary|spooky|creepy|haunted|slasher)\b", ["horror"]),
    (r"\b(action|explosive|martial\s+arts|superhero)\b", ["action"]),
    (r"\b(adventures?|quest|expedition)\b", ["adventure"]),
    (r"\b(dramas?|emotional|tearjerker|gritty|intense|dark)\b", ["drama"]),
    (r"\b(romanc(?:e|es)|romantic|love\s+story)\b", ["romance"]),
    (r"\b(fantas(?:y|ies)|magical|medieval)\b", ["fantasy"]),
    (r"\b(documentar(?:y|ies)|docuseries|true\s+story|real\s+life)\b", ["documentary"]),
    (r"\b(famil(?:y|ies)|family-?friendly|kids?|children)\b", ["family"]),
    (r"\b(histor(?:y|ical)|period\s+piece)\b", ["history"]),
    (r"\b(war|military|wartime)\b", ["war"]),
    (r"\b(westerns?|cowboy)\b", ["western"]),
    (r"\b(musicals?|music|concert)\b", ["music"]),
    (r"\b(reality|dating\s+show|competition\s+show)\b", ["reality"]),
]

PRESET_VIBES: list[dict[str, str]] = [
    {"label": "🇳🇬 Nollywood Hits", "prompt": "popular Nigerian movie or series"},
    {"label": "🇰🇷 Top K-Dramas", "prompt": "highly rated Korean drama series from the 2020s"},
    {"label": "🕵️ Hidden Gems", "prompt": "hidden gem thriller or mystery rated above 75"},
    {"label": "🍿 Quick Watch (< 100m)", "prompt": "funny feel-good movie under 100 minutes"},
    {"label": "🌑 Dark Sci-Fi", "prompt": "dark mind-bending sci-fi thriller series"},
    {"label": "🎞️ 90s Action Classics", "prompt": "90s action crime movie rated above 70"},
]

# "not scary", "isn't too dark", "no horror or gore" -> the user does NOT want these terms
_NEGATED_PHRASE = re.compile(
    r"\b(?:not|no|non|nothing|without|never|(?:is|are|was|does|do)n['’]?t)\b"
    r"(?!\s+(?:more|longer|over|only|just)\b)"  # "no more than 2 hours", "not only comedy"
    r"[\s-]+(?:(?:too|very|really|so|that|overly|any|a|an)\s+)*"
    r"[\w-]+(?:\s+(?:or|nor)\s+[\w-]+)*"
)

# Moods too vague to ban a genre over: "not too dark" shouldn't remove every drama
_VAGUE_MOODS = re.compile(
    r"\b(?:dark|gritty|intense|emotional|tense|twisty|psychological|space|futuristic|magical|"
    r"explosive|lighthearted|cozy|feel-?good|heartwarming|wholesome|uplifting)\b"
)

_HOURS = r"(?:hours?|hrs?|h)\b"
_MINUTES = r"(?:minutes?|mins?|m)\b"
_AT_MOST = r"(?:\bunder|\bless\s+than|\bnot?\s+(?:more|longer)\s+than|\bnot\s+over|\bat\s+most|<=?)\s*"
_AT_LEAST = r"(?:(?<!\bno )(?<!\bnot )\b(?:over|(?:more|longer)\s+than)|\bat\s+least|>=?)\s*"

# Words stripped before deciding if a concrete theme keyword remains
_STOPWORDS = {
    "a", "an", "the", "and", "or", "with", "without", "for", "from", "in", "on", "of", "to",
    "me", "my", "something", "some", "good", "great", "watch", "tonight", "netflix",
    "movie", "movies", "film", "films", "flick", "series", "show", "shows", "tv", "binge",
    "miniseries", "short", "quick", "long", "under", "over", "less", "more", "than",
    "hour", "hours", "hr", "hrs", "min", "mins", "minute", "minutes", "rated", "rating",
    "above", "at", "least", "best", "top", "popular", "hidden", "gem", "gems", "underrated",
    "overlooked", "highly", "acclaimed", "recent", "new", "modern", "classic", "classics",
    "vintage", "old", "after", "since", "before", "between", "era", "like", "vibe", "mood",
    "find", "give", "want", "looking", "that", "but",
}


def parse_mood_prompt(prompt: str, current_year: int | None = None) -> MoodQuery:
    """Parse a natural-language streaming prompt into structured filters."""
    cur_year = current_year or datetime.now().year
    raw = (prompt or "").strip()
    # Uppercase "US" is the country; lowercase "us" is usually the pronoun ("for us to watch")
    low = re.sub(r"\bUS\b", "usa", raw).lower()
    negated = _VAGUE_MOODS.sub(" ", " | ".join(m.group() for m in _NEGATED_PHRASE.finditer(low)))
    low = _NEGATED_PHRASE.sub(lambda m: " " * len(m.group()), low)
    q = MoodQuery(raw=raw, year_max=cur_year)
    if not low:
        return q

    matched_spans: list[tuple[int, int]] = []

    def _record(m: re.Match | None) -> re.Match | None:
        if m:
            matched_spans.append(m.span())
        return m

    # 1. Origin country & language
    for pat, cc, lang, label in ORIGIN_PATTERNS:
        if _record(re.search(pat, low)):
            q.origin_country = cc
            if lang:
                q.original_language = lang
            q.chips.append(label)
            break

    # 2. Show type (movie vs series)
    has_movie = bool(_record(re.search(r"\b(movies?|films?|flicks?|cinema)\b", low)))
    has_series = bool(_record(re.search(
        r"\b(series|shows?|tv|binge|miniseries|sitcoms?|k-?dramas?|docuseries)\b", low
    )))
    if has_movie and not has_series:
        q.show_type = "movie"
        q.chips.append("Type: Movies")
    elif has_series and not has_movie:
        q.show_type = "series"
        q.chips.append("Type: Series")

    # 3. Genres & mood adjectives
    genres: list[str] = []
    for pat, g_ids in GENRE_AND_MOOD_PATTERNS:
        m = _record(re.search(pat, low))
        if m:
            for gid in g_ids:
                if gid not in genres:
                    genres.append(gid)
    # Keep at most 3 genres so filters stay productive
    q.genres = genres[:3]
    if q.genres:
        # Use OR when prompt explicitly uses "or" or when >2 mood genres were inferred
        if re.search(r"\bor\b", low) or len(q.genres) >= 3:
            q.genres_relation = "or"
        elif any(w in low for w in ("cozy", "feel-good", "heartwarming", "wholesome")):
            q.genres_relation = "or"
        q.chips.append("Genres: " + ", ".join(g.title() for g in q.genres))
    for pat, g_ids in GENRE_AND_MOOD_PATTERNS:
        if re.search(pat, negated):
            q.excluded_genres += [g for g in g_ids if g not in genres + q.excluded_genres]
    if q.excluded_genres:
        q.chips.append("Not: " + ", ".join(g.title() for g in q.excluded_genres))

    # 4. Runtime constraints (movies)
    m_hr = _record(re.search(_AT_MOST + r"(\d+(?:\.\d+)?)\s*" + _HOURS, low))
    m_min = _record(re.search(_AT_MOST + r"(\d{2,3})\s*" + _MINUTES, low))
    if m_hr:
        q.max_runtime = int(round(float(m_hr.group(1)) * 60))
    elif m_min:
        q.max_runtime = int(m_min.group(1))
    elif _record(re.search(r"\b(short|quick\s+watch)\b", low)):
        q.max_runtime = 100
    if q.max_runtime:
        if q.show_type is None:
            q.show_type = "movie"
            q.chips.append("Type: Movies")
        q.chips.append(f"Runtime ≤ {q.max_runtime}m")

    m_over_hr = _record(re.search(_AT_LEAST + r"(\d+(?:\.\d+)?)\s*" + _HOURS, low))
    m_over_min = _record(re.search(_AT_LEAST + r"(\d{2,3})\s*" + _MINUTES, low))
    if m_over_hr:
        q.min_runtime = int(round(float(m_over_hr.group(1)) * 60))
    elif m_over_min:
        q.min_runtime = int(m_over_min.group(1))
    if q.min_runtime:
        q.chips.append(f"Runtime ≥ {q.min_runtime}m")

    # 5. Hidden gems & ratings
    if _record(re.search(r"\b(hidden\s+gems?|underrated|overlooked|slept\s+on)\b", low)):
        q.hidden_gem = True
        q.rating_min = max(q.rating_min, 72)
        q.order_by = "rating"
        q.chips.append("Mode: Hidden Gems")

    m_rate = _record(re.search(
        r"\b(?:rated\s+(?:above|over)|rating\s*(?:>=|>|above|over)|at\s+least)\s*(\d+(?:\.\d+)?)\b"
        r"(?!\.\d|\s*(?:hours?|hrs?|h|minutes?|mins?|m|seasons?|episodes?)\b)", low
    ))
    if m_rate:
        val = float(m_rate.group(1))
        q.rating_min = min(95, int(round(val * 10)) if val <= 10 else int(round(val)))
    elif _record(re.search(r"\b(highly\s+rated|top\s+rated|acclaimed|critically|best)\b", low)):
        q.rating_min = max(q.rating_min, 75)
        q.order_by = "rating"
    if q.rating_min > 60:
        q.chips.append(f"Rating ≥ {q.rating_min}")

    # 6. Decades & year ranges
    m_range = _record(re.search(r"\b(19\d\d|20\d\d)\s*(?:-|to|and)\s*(19\d\d|20\d\d)\b", low))
    m_decade = _record(re.search(r"\b(19)?([5-9]0|20[0-2]0)s\b", low))
    m_after = _record(re.search(r"\b(?:after|since|from)\s+(19\d\d|20\d\d)\b", low))
    m_before = _record(re.search(r"\b(?:before|until)\s+(19\d\d|20\d\d)\b", low))

    if m_range:
        y1, y2 = int(m_range.group(1)), int(m_range.group(2))
        q.year_min, q.year_max = min(y1, y2), min(cur_year, max(y1, y2))
        q.chips.append(f"Years: {q.year_min}–{q.year_max}")
    elif m_decade:
        dec_str = m_decade.group(2)
        start = int(dec_str) if len(dec_str) == 4 else 1900 + int(dec_str)
        q.year_min, q.year_max = start, min(cur_year, start + 9)
        q.chips.append(f"Era: {start}s")
    elif m_after:
        q.year_min = int(m_after.group(1))
        q.chips.append(f"From {q.year_min}+")
    elif m_before:
        q.year_min, q.year_max = 1920, int(m_before.group(1))
        q.chips.append(f"Before {q.year_max}")
    elif _record(re.search(r"\b(recent|modern|new\s+releases?)\b", low)):
        q.year_min = max(2020, cur_year - 4)
        q.order_by = "release_date"
        q.chips.append(f"Recent ({q.year_min}+)")
    elif _record(re.search(r"\b(classics?|vintage|old\s+school)\b", low)):
        q.year_min, q.year_max = 1950, 1999
        q.chips.append("Era: Classics (≤1999)")

    # 7. Residual theme keyword (e.g., "zombie", "chess", "vampire", "courtroom")
    # Mask already-matched spans and inspect leftover meaningful words
    chars = list(low)
    for a, b in matched_spans:
        for i in range(a, b):
            chars[i] = " "
    leftover = re.findall(r"[a-z]{3,}", "".join(chars))
    residual = [w for w in leftover if w not in _STOPWORDS]
    if residual:
        q.keyword = " ".join(residual[:2])
        q.chips.append(f"Theme: “{q.keyword}”")

    if not q.chips:
        q.keyword = raw
        q.chips.append(f"Keyword: “{raw}”")

    return q


def filter_shows_post(shows: list[dict], mood: MoodQuery) -> list[dict]:
    """Apply client-side filters that the upstream API doesn't expose directly
    (excluded genres, runtime ceiling/floor, optional keyword substring in origin mode)."""
    out: list[dict] = []
    kw = (mood.keyword or "").lower().strip()
    for s in shows:
        if any(g.get("id") in mood.excluded_genres for g in s.get("genres", [])):
            continue
        runtime = s.get("runtime")
        if mood.max_runtime and s.get("showType") == "movie":
            if runtime and runtime > mood.max_runtime:
                continue
        if mood.min_runtime and s.get("showType") == "movie":
            if runtime and runtime < mood.min_runtime:
                continue
        if kw and mood.origin_country:
            hay = f"{s.get('title', '')} {s.get('overview', '')}".lower()
            if kw not in hay:
                continue
        out.append(s)
    if mood.hidden_gem:
        out.sort(key=lambda s: (s.get("rating") or 0), reverse=True)
    return out
