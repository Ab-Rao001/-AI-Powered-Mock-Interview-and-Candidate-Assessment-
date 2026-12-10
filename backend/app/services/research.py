"""Role research: reference material passed to the LLM when generating questions.

Two kinds of source, always labelled so the candidate can tell them apart:

* ``live``: retrieved at request time. For government roles, recent Pakistan news from the RSS
  feeds of trusted news organisations (free, see news.py), which current-affairs questions are
  written from; for technical roles, Wikipedia (free); and for both, when ``TAVILY_API_KEY`` is
  set, a web search restricted to an allowlist of official/authoritative domains. Publication
  dates are stored only when the source states one; they are never guessed.
* ``curated``: short static references shipped with the app. They are not current
  information and are never described as such.

If no live source can be retrieved the result says so, so the UI can tell the
candidate that current information is unavailable.
"""
import logging
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import httpx

from app.config import settings
from app.data.roles import ROLES
from app.models import Interview, JobRole, Question, ResearchSource
from app.services.retrieval import tokens

logger = logging.getLogger("interviewai.research")
def user_agent() -> str:
    """Wikimedia's robot policy requires a contact in automated clients' User-Agent."""
    contact = f"+{settings.http_contact}; " if settings.http_contact else ""
    return f"InterviewAI-FYP/1.0 ({contact}educational interview-practice project)"

# Searches only these domains (and their subdomains). Official or standards bodies first.
TRUSTED_DOMAINS = {
    "government": [
        "pakistan.gov.pk", "na.gov.pk", "senate.gov.pk", "fpsc.gov.pk", "ppsc.gop.pk", "spsc.gos.pk", "kppsc.gov.pk",
        "bpsc.gob.pk", "establishment.gov.pk", "finance.gov.pk", "pbs.gov.pk", "sbp.org.pk", "pid.gov.pk",
        "app.com.pk", "radio.gov.pk", "mofa.gov.pk", "supremecourt.gov.pk", "ecp.gov.pk", "hec.gov.pk",
    ],
    "technical": [
        "developer.mozilla.org", "owasp.org", "web.dev", "react.dev", "python.org", "postgresql.org",
        "learn.microsoft.com", "docs.oracle.com", "w3.org", "ietf.org", "nist.gov", "cloud.google.com",
        "aws.amazon.com", "kubernetes.io", "git-scm.com", "acm.org", "ieee.org",
    ],
}

CURATED = {
    "Frontend Developer": [("MDN Web Docs: Learn web development", "https://developer.mozilla.org/en-US/docs/Learn",
        "Frontend practice emphasises semantic HTML, accessible components, responsive CSS, and measuring performance before optimising.")],
    "Web Developer": [("MDN Web Docs: Learn web development", "https://developer.mozilla.org/en-US/docs/Learn",
        "Web development interviews cover HTTP, HTML/CSS/JavaScript fundamentals, accessibility, and how the browser renders pages.")],
    "Backend Developer": [("OWASP API Security Project", "https://owasp.org/www-project-api-security/",
        "API roles are expected to discuss authentication, authorisation, input validation, and protecting sensitive data.")],
    "Software Engineer": [("Google Engineering Practices", "https://google.github.io/eng-practices/",
        "Code review, small changes, and clear design documents are common expectations in software engineering interviews.")],
    "Database Administrator": [("PostgreSQL Documentation", "https://www.postgresql.org/docs/current/",
        "Database roles cover normalisation, indexing, transactions and isolation, backup and recovery, and query tuning.")],
    "Civil Services (CSS/PMS)": [
        ("National Assembly of Pakistan", "https://na.gov.pk/",
         "Government interviews often probe the Constitution, parliamentary procedure, federalism, and national issues."),
        ("State Bank of Pakistan", "https://www.sbp.org.pk/",
         "Economic questions frequently cover inflation, reserves, the balance of payments, and public finance."),
    ],
    "FPSC / PPSC General Recruitment": [("Federal Public Service Commission", "https://www.fpsc.gov.pk/",
        "Commission interviews typically combine Pakistan Affairs, general knowledge, current affairs, and the post's subject.")],
    "Government Officer": [("Government of Pakistan", "https://www.pakistan.gov.pk/",
        "Departmental interviews look for knowledge of public service rules, citizen service, and ethical decision making.")],
    "Public Administration": [("Government of Pakistan", "https://www.pakistan.gov.pk/",
        "Public administration interviews cover policy implementation, accountability, and service delivery.")],
}


def _domain_allowed(url: str, category: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return any(host == d or host.endswith("." + d) for d in TRUSTED_DOMAINS.get(category, []))


def search_queries(role: JobRole) -> list[str]:
    requirements = [r.strip() for r in re.split(r"[,;/]", role.requirements or "") if r.strip()]
    if role.category == "government":
        return [f"Pakistan {role.role_name} recruitment", "Pakistan current affairs government policy", *[f"Pakistan {r}" for r in requirements[:2]]]
    return [f"{role.role_name} skills", *requirements[:3]]


def fetch_wikipedia(role_name: str) -> dict | None:
    """Summary of the Wikipedia article best matching the role (None on any failure or weak match)."""
    try:
        found = httpx.get(
            "https://en.wikipedia.org/w/api.php",
            params={"action": "query", "list": "search", "srsearch": role_name, "srlimit": 1, "format": "json"},
            headers={"User-Agent": user_agent()}, timeout=8,
        )
        found.raise_for_status()
        hits = found.json().get("query", {}).get("search", [])
        if not hits:
            return None
        title = hits[0]["title"]
        if not set(tokens(role_name)) & set(tokens(title)):
            return None  # the best hit is about something else
        summary = httpx.get(
            "https://en.wikipedia.org/api/rest_v1/page/summary/" + title.replace(" ", "_"),
            headers={"User-Agent": user_agent()}, timeout=8,
        )
        if summary.status_code != 200:
            return None
        data = summary.json()
        extract = (data.get("extract") or "").strip()
        url = (data.get("content_urls") or {}).get("desktop", {}).get("page", "")
        if len(extract) < 80 or not url:
            return None
        # Wikipedia articles have no publication date; the revision timestamp is not one, so it is not stored.
        return {"title": f"Wikipedia: {data.get('title') or title}", "url": url, "content": extract[:1200], "date": ""}
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        logger.info("Wikipedia lookup failed: %s", type(exc).__name__)
        return None


def search_web(role: JobRole) -> list[dict]:
    """Search trusted domains through Tavily. Returns [] when no key is configured or the call fails."""
    if not settings.tavily_api_key:
        return []
    category = "government" if role.category == "government" else "technical"
    results = []
    for query in search_queries(role)[:3]:
        try:
            response = httpx.post(
                "https://api.tavily.com/search",
                headers={"Authorization": f"Bearer {settings.tavily_api_key}"},
                json={
                    "query": query,
                    "max_results": 4,
                    "include_domains": TRUSTED_DOMAINS[category],
                    "topic": "news" if category == "government" else "general",
                },
                timeout=15,
            )
            response.raise_for_status()
            for item in response.json().get("results", []):
                url = str(item.get("url") or "")
                if not _domain_allowed(url, category):
                    continue  # defence in depth: never trust the provider's filtering alone
                results.append({
                    "title": str(item.get("title") or urlparse(url).hostname)[:255],
                    "url": url,
                    "content": str(item.get("content") or "").strip()[:1200],
                    "date": str(item.get("published_date") or "")[:40],
                })
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Web search failed: %s", type(exc).__name__)
    return results


def _dedupe(items: list[dict]) -> list[dict]:
    seen_urls, seen_titles, out = set(), set(), []
    for item in items:
        url = item["url"].split("#")[0].rstrip("/").lower()
        title_key = " ".join(sorted(set(tokens(item["title"]))))
        if len(item["content"]) < 60 or url in seen_urls or (title_key and title_key in seen_titles):
            continue
        seen_urls.add(url)
        seen_titles.add(title_key)
        out.append(item)
    return out


def curated_for(role: JobRole) -> list[dict]:
    items = CURATED.get(role.role_name)
    if items:
        return [{"title": t, "url": u, "content": c, "date": ""} for t, u, c in items]
    match = next((r for r in ROLES if r["role_name"] == role.role_name), None)
    return [{"title": f"{role.role_name} role brief", "url": "", "content": match["description"] if match else role.description, "date": ""}]


def news_sources(role: JobRole, avoid_urls: set[str] | frozenset = frozenset()) -> list[dict]:
    """Recent news for a government role, in the same shape as the other live sources."""
    from app.services import news

    focus = f"{role.role_name} {role.requirements or ''}"
    return [{"title": news.label(i), "url": i["url"], "content": i["excerpt"], "date": i["published"].date().isoformat()}
            for i in news.recent_news(focus, limit=5, avoid_urls=avoid_urls)]


def collect_sources(role: JobRole, user_id: str | None = None, avoid_urls: set[str] | frozenset = frozenset()) -> list[ResearchSource]:
    """``avoid_urls``: news reports the candidate has already practised, so a repeat session gets new ones."""
    live = news_sources(role, avoid_urls) if role.category == "government" else []
    live += search_web(role)
    if role.category == "technical":
        wiki = fetch_wikipedia(role.role_name)
        if wiki:
            live.append(wiki)
    live = _dedupe(live)[:8]
    rows = [
        ResearchSource(job_role_id=role.id, user_id=user_id, source_title=i["title"], source_url=i["url"],
                       relevant_content=i["content"], publication_date=i["date"], source_type="live")
        for i in live
    ]
    rows += [
        ResearchSource(job_role_id=role.id, user_id=user_id, source_title=i["title"], source_url=i["url"],
                       relevant_content=i["content"], publication_date="", source_type="curated")
        for i in curated_for(role)
    ]
    return rows


def practised_urls(db, user_id: str, days: int = 7) -> set[str]:
    """Links of the reports the candidate's interviews of the last ``days`` days were written from."""
    since = datetime.now(timezone.utc) - timedelta(days=days)
    rows = (db.query(Question.source_url).join(Interview, Question.interview_id == Interview.id)
            .filter(Interview.user_id == user_id, Interview.started_at >= since, Question.source_url != "").all())
    return {url for (url,) in rows}


def stale_after(role: JobRole) -> timedelta:
    """How long saved research stays current: news moves faster than a role description."""
    return timedelta(hours=6) if role.category == "government" else timedelta(days=1)


def research_status(rows, government: bool = False) -> dict:
    live = sum(1 for r in rows if r.source_type == "live")
    dated = sum(1 for r in rows if r.source_type == "live" and r.publication_date)
    if live:
        news = (f" {dated} of them {'are news reports' if dated != 1 else 'is a news report'} from the last few days; "
                "current-affairs questions are written from these.") if dated else ""
        return {"live_count": live, "message": f"{live} source{'s' if live != 1 else ''} retrieved just now.{news} Check each link before relying on it."}
    if not settings.tavily_api_key and not (government and settings.news_feeds_enabled):
        detail = "Live web search is not configured on this server"
    else:
        detail = "Current information could not be retrieved right now"
    return {"live_count": 0, "message": f"{detail}, so only curated background references are shown. They are not current news."}
