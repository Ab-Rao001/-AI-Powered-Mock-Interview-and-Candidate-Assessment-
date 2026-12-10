"""Current affairs: recent Pakistan news from RSS feeds becomes one or two questions in a government interview,
and the report's facts reach the scorer. No network: feeds are given as text, and the API test stubs the news."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from fastapi.testclient import TestClient

import app.main as main
from app.database import Base, SessionLocal, engine
from app.routers import interviews as interviews_router
from app.services import assessment, news, question_bank, questions, research
from app.services.seed import seed_roles

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


def rss(*items: str, extra: str = "") -> bytes:
    return f'<?xml version="1.0" encoding="UTF-8"?>{extra}<rss version="2.0"><channel><title>Feed</title>{"".join(items)}</channel></rss>'.encode()


def item(title, link="https://www.dawn.com/news/1", days_old=0, description=None):
    when = (NOW - timedelta(days=days_old)).strftime("%a, %d %b %Y %H:%M:%S +0000")
    description = description if description is not None else (
        "ISLAMABAD: The federal cabinet on Wednesday approved a plan to widen the tax base by bringing retailers into the "
        "net, a step the IMF programme asks for. Officials said the plan would be put before parliament next month.")
    return f"<item><title>{title}</title><link>{link}</link><pubDate>{when}</pubDate><description><![CDATA[{description}]]></description></item>"


# ----------------------------------------------------------------------------------------------- reading feeds
def test_feed_keeps_recent_on_site_reports_and_drops_what_a_panel_does_not_ask_about():
    feed = rss(
        item("Cabinet approves plan to tax retailers"),
        item("Old budget debate", days_old=news.MAX_AGE_DAYS + 2),
        item("Copied story", link="https://evil.example/news/1"),
        item("Plain link story", link="http://www.dawn.com/news/2"),
        item("Pakistan beat England in second Test"),
        item("Two killed in Karachi road accident"),
        item("Too short", description="A line."),
    )
    kept = news.parse_feed(feed, "Dawn", "dawn.com", True, now=NOW)
    assert [k["title"] for k in kept] == ["Cabinet approves plan to tax retailers"]
    report = kept[0]
    assert report["excerpt"].startswith("The federal cabinet")  # dateline removed
    assert report["published"].date().isoformat() == "2026-12-10"
    assert news.label(report) == "Dawn, 10 Dec 2026: Cabinet approves plan to tax retailers"


def test_general_feeds_keep_only_items_about_pakistan():
    world = "European markets fell on Thursday as investors weighed the outlook for interest rates in the euro area and beyond."
    feed = rss(item("Euro shares slip", link="https://www.brecorder.com/a", description=world),
               item("SBP keeps policy rate unchanged", link="https://www.brecorder.com/b"))
    kept = news.parse_feed(feed, "Business Recorder", "brecorder.com", False, now=NOW)
    assert [k["title"] for k in kept] == ["SBP keeps policy rate unchanged"]


def test_excerpt_is_short_and_plain_text():
    long = "<p>Senator Ali said the &ldquo;reform&rdquo; was overdue.</p> " + "The Senate committee met again. " * 40
    kept = news.parse_feed(rss(item("Senate committee reviews reform bill", description=long)), "Dawn", "dawn.com", True, now=NOW)
    excerpt = kept[0]["excerpt"]
    assert len(excerpt) <= news.EXCERPT_CHARS + 1 and "<p>" not in excerpt and '"reform"' in excerpt


def test_hostile_or_broken_feeds_are_ignored():
    bomb = '<!DOCTYPE r [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;">]>'
    assert news.parse_feed(rss(item("Cabinet approves plan"), extra=bomb), "Dawn", "dawn.com", True, now=NOW) == []
    assert news.parse_feed(b"<rss><channel><item>", "Dawn", "dawn.com", True, now=NOW) == []
    assert news.parse_feed(b"x" * (news.MAX_FEED_BYTES + 1), "Dawn", "dawn.com", True, now=NOW) == []


def scored(title, area, fit, publisher="Dawn", days_old=0, url=None):
    return {"publisher": publisher, "title": title, "url": url or f"https://www.dawn.com/{title}", "excerpt": title,
            "published": NOW - timedelta(days=days_old), "area": area, "fit": fit}


def test_choice_spreads_over_areas_and_publishers_and_skips_practised_reports(monkeypatch):
    pool = [
        scored("Remittances rise", "Economy", 0.60, "Dawn"),
        scored("IMF review begins", "Economy", 0.58, "APP"),
        scored("Budget deficit narrows", "Economy", 0.57, "Business Recorder"),
        scored("Pakistan UK trade dialogue", "Foreign policy", 0.50, "Dawn"),
        scored("Senate passes bill", "Governance", 0.40, "The Express Tribune"),
        scored("Celebrity news", "Social sector", 0.10, "APP"),  # fits no interview area
    ]
    monkeypatch.setattr(news, "all_items", lambda force=False: list(pool))
    chosen = [c["title"] for c in news.recent_news(limit=4)]
    assert chosen[:3] == ["Remittances rise", "Pakistan UK trade dialogue", "Senate passes bill"]  # one per area first
    assert "Celebrity news" not in chosen
    assert sum(c["publisher"] == "Dawn" for c in news.recent_news(limit=5)) <= 2
    again = news.recent_news(limit=1, avoid_urls={pool[0]["url"]})
    assert again[0]["title"] != "Remittances rise"


def test_feeds_can_be_turned_off(monkeypatch):
    monkeypatch.setattr(news.settings, "news_feeds_enabled", False)
    assert news.all_items(force=True) == []


# ----------------------------------------------------------------------------------------------- questions
GOV_ROLE = SimpleNamespace(id="r", role_name="Civil Services (CSS/PMS)", category="government", description="",
                           requirements="Pakistan affairs, current affairs, constitution")


def report(n, headline, content):
    return SimpleNamespace(source_type="live", publication_date="2026-12-10", source_url=f"https://www.dawn.com/news/{n}",
                           source_title=f"Dawn, 10 Dec 2026: {headline}", relevant_content=content)


REPORTS = [
    report(1, "Cabinet approves plan to tax retailers", "The federal cabinet approved a plan to bring retailers into the tax net. "
           "The IMF programme asks Pakistan to widen its tax base."),
    report(2, "KP begins drafting Environment Policy 2026-2035", "Khyber Pakhtunkhwa has started drafting an environment policy "
           "for 2026-2035 to protect forests and reduce pollution."),
    report(3, "Pakistan and UK upgrade trade dialogue", "Pakistan and the United Kingdom agreed to raise their trade dialogue to a "
           "joint economic and trade committee as bilateral trade reached six billion pounds."),
]
CURATED = SimpleNamespace(source_type="curated", publication_date="", source_url="https://na.gov.pk/",
                          source_title="National Assembly of Pakistan", relevant_content="Background on parliament.")


def interview(kind="Government", source="role", minutes=25):
    return SimpleNamespace(id="i", interview_type=kind, difficulty="Intermediate", duration_minutes=minutes,
                           question_source=source, selected_topics="[]", coding_language="")


def test_news_quota_is_one_or_two_and_most_of_a_current_affairs_interview():
    assert questions.news_quota(interview("Government"), GOV_ROLE, 5) == 2
    assert questions.news_quota(interview("Government"), GOV_ROLE, 4) == 1
    assert questions.news_quota(interview("Pakistan Affairs"), GOV_ROLE, 7) == 1
    assert questions.news_quota(interview("Current Affairs"), GOV_ROLE, 5) == 4
    assert questions.news_quota(interview("Situational judgment"), GOV_ROLE, 5) == 0
    assert questions.news_quota(interview("Government", source="bank"), GOV_ROLE, 5) == 0
    tech = SimpleNamespace(**{**vars(GOV_ROLE), "category": "technical"})
    assert questions.news_quota(interview("Mixed"), tech, 5) == 0


def test_without_a_model_news_questions_quote_the_report(monkeypatch):
    monkeypatch.setattr(questions, "complete_json", lambda *a, **k: None)  # no language model
    rows = questions.build_questions(interview("Government"), GOV_ROLE, None, None, [CURATED, *REPORTS])
    from_news = [r for r in rows if r.source_excerpt]
    assert len(from_news) == 2 and len(rows) == questions.question_count(25)
    first = from_news[0]
    assert first.category == "Current Affairs" and first.source_url == REPORTS[0].source_url
    assert first.question_text.startswith('Dawn reported on 10 Dec 2026: "Cabinet approves plan to tax retailers"')
    assert "retailers into the tax net" in first.reference_points and "why it matters for Pakistan" in first.reference_points
    assert rows[0].source_excerpt == ""  # news is spread through the interview, not bunched at the start


def test_reports_already_asked_about_are_not_used_again(monkeypatch):
    monkeypatch.setattr(questions, "complete_json", lambda *a, **k: None)
    used = {REPORTS[0].source_url}
    rows = questions.build_questions(interview("Government"), GOV_ROLE, None, None, REPORTS, count=3, used_urls=used)
    assert [r.source_url for r in rows if r.source_excerpt] == [REPORTS[1].source_url]  # one of two still to come


def test_starter_questions_include_todays_news():
    rows = questions.starter_questions(interview("Current Affairs"), GOV_ROLE, None, REPORTS)
    assert len(rows) == questions.STARTER_QUESTIONS and rows[1].source_url == REPORTS[0].source_url


def test_model_must_cite_and_discuss_the_report(monkeypatch):
    prompts = []

    def model(system, user, task="questions", schema=None, personal=None):
        prompts.append(system)
        return {"questions": [
            {"question": "The federal cabinet approved a plan on 10 December to bring retailers into the tax net. Why has "
                         "widening the tax base been so hard in Pakistan?", "topic": "Current affairs", "difficulty": "Medium",
             "key_points": "retailers into the tax net; IMF programme; narrow tax base", "cites": ["S1"]},
            {"question": "What is the role of the Council of Common Interests under the Constitution of Pakistan?",
             "topic": "Federation", "difficulty": "Medium", "key_points": "Article 153; provinces", "cites": ["S2"]},
            {"question": "Explain the importance of the Objectives Resolution in Pakistan's constitutional history.",
             "topic": "Constitution", "difficulty": "Medium", "key_points": "1949; preamble", "cites": []},
        ]}

    monkeypatch.setattr(questions, "complete_json", model)
    items = questions._from_llm(GOV_ROLE, interview("Government"), None, None, REPORTS[:2], [], 3, news=1)
    assert "Exactly 1 of the questions" in prompts[0]
    texts = [i["question"] for i in items]
    assert len(items) == 2 and "Council of Common Interests" not in " ".join(texts)  # cites KP's policy, discusses something else
    news_item = items[0]
    assert news_item["news"] and news_item["category"] == "Current Affairs"
    assert news_item["excerpt"] == REPORTS[0].relevant_content and news_item["source_url"] == REPORTS[0].source_url


def test_scorer_is_given_the_reported_facts(monkeypatch):
    seen = []
    monkeypatch.setattr(assessment, "llm_available", lambda task: True)
    monkeypatch.setattr(assessment.settings, "answer_scorer", "llm")
    monkeypatch.setattr(assessment, "complete_json", lambda system, user, **k: seen.append(user) or None)
    question = SimpleNamespace(question_text="Why does taxing retailers matter for Pakistan?", reference_points="tax base; IMF",
                               category="Current Affairs", source_title=REPORTS[0].source_title,
                               source_excerpt=REPORTS[0].relevant_content)
    answer = SimpleNamespace(id="r", answer_text="Retailers pay little tax, so the burden falls on salaried people and the IMF "
                             "programme asks for a wider base. I would register shops through electricity meters.",
                             transcript_confidence=1.0)
    assessment.score_answer(question, answer, "Government")
    assert seen and "Facts reported by the source (Dawn, 10 Dec 2026" in seen[0]
    plain = SimpleNamespace(question_text="What is federalism?", reference_points="provinces", category="Government")
    assessment.score_answer(plain, answer, "Government")
    assert "Facts reported" not in seen[-1]


# ----------------------------------------------------------------------------------------------- through the API
client = TestClient(main.app)


def setup_module():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    seed_roles(db)
    question_bank.seed(db)
    db.close()
    question_bank.invalidate()


def test_government_interview_asks_about_todays_news(monkeypatch):
    reg = client.post("/api/auth/register", json={"full_name": "News Tester", "email": "news@example.com",
                                                   "password": "password123", "accept_terms": True})
    token = client.post("/api/auth/verify-email", json={"token": reg.json()["verification_token"]}).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    monkeypatch.setattr(research, "news_sources", lambda role, avoid=frozenset(): [
        {"title": r.source_title, "url": r.source_url, "content": r.relevant_content, "date": r.publication_date} for r in REPORTS])
    monkeypatch.setattr(interviews_router, "llm_available", lambda task: False)
    css = next(r for r in client.get("/api/roles", headers=headers).json() if r["role_name"] == "Civil Services (CSS/PMS)")
    created = client.post("/api/interviews", headers=headers, json={
        "job_role_id": css["id"], "interview_type": "Current Affairs", "difficulty": "Intermediate", "duration_minutes": 15,
        "answer_mode": "text", "question_source": "role", "start_now": True,
    })
    assert created.status_code == 200, created.text
    asked = created.json()["questions"]
    from_news = [q for q in asked if q["category"] == "Current Affairs" and q["source_url"].startswith("https://www.dawn.com/")]
    assert len(from_news) == len(REPORTS)  # 4 questions: up to 3 from news, all three reports used
    research_view = client.get(f"/api/roles/{css['id']}/research", headers=headers).json()
    assert "news report" in research_view["status"]["message"]


def test_model_news_questions_beyond_the_quota_are_dropped(monkeypatch):
    def model(system, user, task="questions", schema=None, personal=None):
        return {"questions": [
            {"question": f"The report on {r.source_title.split(': ')[1]} raises questions. {r.relevant_content[:60]} What follows?",
             "topic": "Current affairs", "difficulty": "Medium", "key_points": "a; b", "cites": [f"S{i + 1}"]}
            for i, r in enumerate(REPORTS)]}

    monkeypatch.setattr(questions, "complete_json", model)
    rows = questions.build_questions(interview("Government", minutes=15), GOV_ROLE, None, None, REPORTS)
    assert sum(1 for r in rows if r.source_excerpt) == 1  # 4 questions: one from the news, the rest from the bank
