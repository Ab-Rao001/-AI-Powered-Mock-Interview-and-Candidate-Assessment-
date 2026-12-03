import re

import httpx

from app.data.roles import ROLES
from app.models import JobRole, ResearchSource


CURATED = {
    "Frontend Developer": [
        {
            "title": "MDN Web Docs — Learn web development",
            "url": "https://developer.mozilla.org/en-US/docs/Learn",
            "content": "Current frontend practice emphasizes semantic HTML, accessible components, responsive CSS, and measuring performance before optimizing.",
        }
    ],
    "Backend Developer": [
        {
            "title": "OWASP API Security",
            "url": "https://owasp.org/www-project-api-security/",
            "content": "API roles are expected to discuss authentication, authorization, input validation, and protecting sensitive data.",
        }
    ],
    "Software Engineer": [
        {
            "title": "Google Engineering Practices",
            "url": "https://google.github.io/eng-practices/",
            "content": "Code review, small changes, and clear design documents remain common expectations in software engineering interviews.",
        }
    ],
    "Civil Services (CSS/PMS)": [
        {
            "title": "National Assembly of Pakistan",
            "url": "https://na.gov.pk/",
            "content": "Government interviews often probe the Constitution, parliamentary procedure, federalism, and current national issues.",
        },
        {
            "title": "State Bank of Pakistan",
            "url": "https://www.sbp.org.pk/",
            "content": "Economic questions frequently cover inflation, reserves, the balance of payments, and public finance.",
        },
    ],
    "Government Officer": [
        {
            "title": "Government of Pakistan",
            "url": "https://www.pakistan.gov.pk/",
            "content": "Departmental interviews look for knowledge of public service rules, citizen service, and ethical decision making.",
        }
    ],
    "Public Administration": [
        {
            "title": "Government of Pakistan",
            "url": "https://www.pakistan.gov.pk/",
            "content": "Public administration interviews cover policy implementation, accountability, and service delivery.",
        }
    ],
}


def curated_for(role: JobRole) -> list[dict]:
    items = CURATED.get(role.role_name)
    if items:
        return items
    match = next((r for r in ROLES if r["role_name"] == role.role_name), None)
    summary = match["description"] if match else role.description
    return [
        {
            "title": f"{role.role_name} role brief",
            "url": "",
            "content": summary,
        }
    ]


def fetch_wikipedia(role_name: str) -> dict | None:
    try:
        response = httpx.get(
            "https://en.wikipedia.org/api/rest_v1/page/summary/" + role_name.replace(" ", "_"),
            timeout=8,
            headers={"User-Agent": "InterviewAI-FYP/1.0 (educational)"},
        )
        if response.status_code != 200:
            return None
        data = response.json()
        extract = (data.get("extract") or "").strip()
        if len(extract) < 80:
            return None
        return {
            "title": data.get("title") or role_name,
            "url": (data.get("content_urls") or {}).get("desktop", {}).get("page") or data.get("content_urls", {}).get("desktop", {}).get("page", ""),
            "content": extract[:1200],
            "date": (data.get("timestamp") or "")[:10],
        }
    except Exception:
        return None


def collect_sources(role: JobRole, user_id: str | None = None) -> list[ResearchSource]:
    rows = []
    wiki = fetch_wikipedia(role.role_name) if role.category == "technical" else None
    if wiki and wiki.get("url"):
        rows.append(
            ResearchSource(
                job_role_id=role.id,
                user_id=user_id,
                source_title=wiki["title"],
                source_url=wiki["url"],
                relevant_content=wiki["content"],
                publication_date=wiki.get("date") or "",
            )
        )
    for item in curated_for(role):
        rows.append(
            ResearchSource(
                job_role_id=role.id,
                user_id=user_id,
                source_title=item["title"],
                source_url=item["url"],
                relevant_content=item["content"],
                publication_date="",
            )
        )
    return rows


def keywords(text: str) -> set[str]:
    return {w.lower() for w in re.findall(r"[A-Za-z][A-Za-z+]{2,}", text)}
