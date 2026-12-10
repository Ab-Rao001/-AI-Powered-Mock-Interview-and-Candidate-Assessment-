"""Recent Pakistan news for current-affairs questions, read from the RSS feeds of trusted news organisations.

Free and keyless: the feeds below are published by the news organisations for exactly this kind of reuse (headline,
short summary, link). Each item keeps its publisher, headline, link, publication date and a short excerpt of at most
``EXCERPT_CHARS``, and the app always shows it with that publisher, date and a link back to the original report.

Items are dropped when they are older than ``MAX_AGE_DAYS``, link outside the feed's own site, or are the kind of story
a panel does not ask about (sport, crime and accidents, entertainment, daily market prices). The rest are ranked by how
well they fit an interview topic (economy, foreign policy, governance, energy and climate, social sector, security
policy, development), by meaning when the embedding model is available and by keywords otherwise. Feeds are read at
most once every ``CACHE_SECONDS`` for all users, so a busy server does not hammer the publishers.

This is retrieval only: the facts reach the question writer as labelled context ([S1]..[Sn], see questions.py), and the
model is told to state nothing that is not in it. Nothing here is generated.
"""
from __future__ import annotations

import html
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse
from xml.etree import ElementTree

import httpx

from app.config import settings
from app.services.retrieval import tokens

logger = logging.getLogger("interviewai.news")

# (publisher, feed URL, site the item links must be on, whether every item is about Pakistan)
FEEDS = [
    ("APP", "https://www.app.com.pk/national/feed/", "app.com.pk", True),
    ("APP", "https://www.app.com.pk/business/feed/", "app.com.pk", False),
    ("Dawn", "https://www.dawn.com/feeds/pakistan", "dawn.com", True),
    ("Dawn", "https://www.dawn.com/feeds/business", "dawn.com", False),
    ("Business Recorder", "https://www.brecorder.com/feeds/latest-news", "brecorder.com", False),
    ("The Express Tribune", "https://tribune.com.pk/feed/pakistan", "tribune.com.pk", True),
    ("The Express Tribune", "https://tribune.com.pk/feed/business", "tribune.com.pk", False),
]

MAX_AGE_DAYS = 10
EXCERPT_CHARS = 600
CACHE_SECONDS = 30 * 60
MAX_FEED_BYTES = 4 * 1024 * 1024
TIMEOUT_SECONDS = 8

# Interview-worthy areas. Each item is scored by its closest area; the area name becomes the question's topic.
TOPICS = {
    "Economy and public finance": "Pakistan economy inflation budget taxes revenue IMF programme State Bank interest rate exports imports debt growth investment",
    "Foreign policy": "Pakistan foreign policy diplomacy relations agreement visit talks with China United States Afghanistan India Iran Saudi Arabia Gulf United Nations",
    "Governance and institutions": "parliament National Assembly Senate constitutional amendment Supreme Court courts election commission federal provincial cabinet policy reform governance",
    "Energy, water and climate": "energy electricity power tariff gas circular debt climate change floods water dams irrigation environment pollution",
    "Social sector": "education schools universities health hospitals population poverty social protection Benazir Income Support women rights",
    "Security policy": "national security counter-terrorism strategy National Action Plan border management law and order policy",
    "Development and technology": "development projects CPEC infrastructure motorway railways ports digital technology IT exports agriculture industry",
}
# Words a panel-worthy story tends to use; used for ranking when the embedding model is unavailable.
TOPIC_WORDS = {area: set(tokens(text)) for area, text in TOPICS.items()}

# Stories a panel does not ask about. Matched on the headline only, as whole words.
SKIP = re.compile(
    r"\b(cricket|test match|(?:first|second|third|fourth|fifth) test|odi|t20i?|psl|wickets?|innings|beat|beats|thrash\w*|"
    r"clean sweep|football|hockey|squash|tennis|olympics?|tournament|squad|"
    r"killed|kills|martyred|injured|dies|died|dead|death|bodies|murder\w*|shot|gunmen|robbers?|robbery|kidnapp?\w*|"
    r"abduct\w*|raped?|accident|crash|blaze|fire breaks|drowned|collapse|arrested|arrests|"
    r"actor|actress|singer|film|drama|celebrity|showbiz|wedding|"
    r"gold prices?|per tola|stocks?|kse-100|psx|bullion|copper|rupee (?:gains|loses|registers|closes|inches|edges)|currency rates|"
    r"nikkei|wall street|shares (?:close|end|slip|rise|fall|gain)|markets? (?:mixed|slip|rise|fall)|dollar (?:firms|slips|eases|gains)|"
    r"weather|rain|fog|horoscope)\b",
    re.I,
)
# For general (business, latest-news) feeds: the item must be about Pakistan.
PAKISTAN = re.compile(
    r"\b(pakistan\w*|islamabad|karachi|lahore|peshawar|quetta|punjab|sindh|balochistan|khyber|kp|gilgit|kashmir|"
    r"sbp|state bank of pakistan|fbr|nepra|ogra|secp|psx|cpec|ppp|pml-n|pti|mqm)\b",
    re.I,
)

_cache_lock = threading.Lock()
_cache: dict = {"at": 0.0, "items": []}


def _user_agent() -> str:
    from app.services.research import user_agent  # one User-Agent for every outgoing request
    return user_agent()


def _text(value: str) -> str:
    """Plain text from a feed field: tags removed, entities decoded, quotes straightened, spaces collapsed."""
    value = html.unescape(re.sub(r"<[^>]+>", " ", value or ""))
    value = value.translate({0x2018: "'", 0x2019: "'", 0x201C: '"', 0x201D: '"', 0x00A0: " "})
    return " ".join(value.split())


def _excerpt(description: str, title: str) -> str:
    text = _text(description)
    text = re.sub(r"^Associated Press of Pakistan\s*", "", text, flags=re.I)  # APP repeats its name and the headline
    if title and text.lower().startswith(title.lower()):
        text = text[len(title):].lstrip(" :.-")
    # Bylines and datelines: "Shams Abbasi ISLAMABAD, Dec 09 (APP):", "PESHAWAR:", "LONDON/KARACHI:"
    text = re.sub(r"^.{0,80}?\((?:APP|Reuters|AFP)\):\s*", "", text)
    text = re.sub(r"^[A-Z][A-Z /]{2,40}:\s+", "", text)
    if len(text) <= EXCERPT_CHARS:
        return text
    cut = text[:EXCERPT_CHARS]
    end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
    return cut[: end + 1] if end > EXCERPT_CHARS // 3 else cut.rsplit(" ", 1)[0] + "…"


def _published(value: str) -> datetime | None:
    try:
        when = parsedate_to_datetime(value.strip())
    except (TypeError, ValueError, IndexError):
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def parse_feed(content: bytes, publisher: str, site: str, pakistan_only: bool, now: datetime | None = None) -> list[dict]:
    """The usable items of one RSS document (newest first). Never raises on bad input; returns []."""
    if len(content) > MAX_FEED_BYTES or b"<!ENTITY" in content:
        return []  # a news feed has no reason to declare entities
    try:
        root = ElementTree.fromstring(content)
    except ElementTree.ParseError:
        return []
    now = now or datetime.now(timezone.utc)
    items = []
    for node in root.iter("item"):
        title = _text(node.findtext("title") or "")
        link = (node.findtext("link") or "").strip()
        when = _published(node.findtext("pubDate") or "")
        host = (urlparse(link).hostname or "").lower()
        if not title or not when or urlparse(link).scheme != "https" or not (host == site or host.endswith("." + site)):
            continue
        if not now - timedelta(days=MAX_AGE_DAYS) <= when <= now + timedelta(days=1):
            continue
        excerpt = _excerpt(node.findtext("description") or "", title)
        if len(excerpt) < 60 or SKIP.search(title):
            continue
        if not pakistan_only and not PAKISTAN.search(f"{title} {excerpt}"):
            continue
        items.append({"publisher": publisher, "title": title[:240], "url": link, "published": when, "excerpt": excerpt})
    return sorted(items, key=lambda i: i["published"], reverse=True)


def _fetch(feed: tuple) -> list[dict]:
    publisher, url, site, pakistan_only = feed
    try:
        response = httpx.get(url, headers={"User-Agent": _user_agent()}, timeout=TIMEOUT_SECONDS, follow_redirects=True)
        response.raise_for_status()
        return parse_feed(response.content, publisher, site, pakistan_only)
    except httpx.HTTPError as exc:
        logger.info("News feed %s failed: %s", url, type(exc).__name__)
        return []


def _score(items: list[dict]) -> None:
    """Give each item its closest interview area and a 0-1 fit, by meaning when possible."""
    from app.ml import models as ml

    texts = [f"{i['title']}. {i['excerpt'][:300]}" for i in items]
    sims = ml.similarity(list(TOPICS.values()), texts) if items else None
    areas = list(TOPICS)
    for index, item in enumerate(items):
        if sims is not None:
            column = [float(sims[a][index]) for a in range(len(areas))]
            best = max(range(len(areas)), key=column.__getitem__)
            item["area"], item["fit"] = areas[best], column[best]
        else:
            words = set(tokens(texts[index]))
            overlap = {area: len(words & TOPIC_WORDS[area]) for area in areas}
            best = max(overlap, key=overlap.get)
            item["area"], item["fit"] = best, min(overlap[best] / 6, 1.0)


def _dedupe(items: list[dict]) -> list[dict]:
    """One item per story: the same event is often in several feeds (APP's report and Dawn's)."""
    kept: list[dict] = []
    for item in items:
        words = set(tokens(item["title"]))
        if any(len(words & set(tokens(k["title"]))) / max(len(words | set(tokens(k["title"]))), 1) > 0.5 for k in kept):
            continue
        kept.append(item)
    return kept


def all_items(force: bool = False) -> list[dict]:
    """Every usable item from every feed, scored, newest first. Cached for CACHE_SECONDS."""
    if not settings.news_feeds_enabled:
        return []
    with _cache_lock:
        if not force and _cache["items"] and time.monotonic() - _cache["at"] < CACHE_SECONDS:
            return list(_cache["items"])
    with ThreadPoolExecutor(max_workers=len(FEEDS), thread_name_prefix="news") as pool:
        items = [item for batch in pool.map(_fetch, FEEDS) for item in batch]
    items = _dedupe(sorted(items, key=lambda i: i["published"], reverse=True))
    _score(items)
    with _cache_lock:
        if items:  # a failed round never replaces good items, and is retried on the next request
            _cache.update(at=time.monotonic(), items=items)
        else:
            items = list(_cache["items"])
    return list(items)


MIN_FIT = 0.24  # below this an item fits no interview area (by meaning); set by reading a day of real feeds


def recent_news(focus: str = "", limit: int = 5, avoid_urls: set[str] | frozenset = frozenset()) -> list[dict]:
    """The ``limit`` best recent items for an interview, spread over interview areas and publishers.

    ``focus`` (role requirements, chosen topics) breaks ties towards what the candidate is preparing for;
    ``avoid_urls`` (reports the candidate has already practised) are pushed down so repeat sessions get new ones.
    """
    items = [i for i in all_items() if i.get("fit", 0) >= MIN_FIT]
    focus_words = set(tokens(focus))
    newest = max((i["published"] for i in items), default=None)

    def rank(item: dict) -> float:
        age_days = (newest - item["published"]).total_seconds() / 86400 if newest else 0
        bonus = min(0.03 * len(focus_words & set(tokens(f"{item['title']} {item['excerpt']}"))), 0.1)
        return item["fit"] + bonus - 0.01 * age_days - (0.5 if item["url"] in avoid_urls else 0)

    ranked = sorted(items, key=rank, reverse=True)
    chosen: list[dict] = []
    for per_area in (1, 2):  # first the best story of each area, then second stories
        for item in ranked:
            if len(chosen) >= limit:
                return chosen
            if (item in chosen or sum(c["area"] == item["area"] for c in chosen) >= per_area
                    or sum(c["publisher"] == item["publisher"] for c in chosen) >= 2):
                continue
            chosen.append(item)
    return chosen


def label(item: dict) -> str:
    """How a news item is named everywhere: "Dawn, 10 Dec 2026: headline"."""
    return f"{item['publisher']}, {item['published'].strftime('%d %b %Y').lstrip('0')}: {item['title']}"[:255]
