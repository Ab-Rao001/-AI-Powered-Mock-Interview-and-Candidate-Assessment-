"""Training data for current affairs (ml/finetune/build_datasets.py): parsing dated events, keeping only teacher
drafts that pass the app's checks, labels turned into scores, held-out rows, and an update run with replay."""
import json
import random
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ml" / "finetune"))
import build_datasets as bd  # noqa: E402

from app.data.roles import ROLES  # noqa: E402

CSS = next(r for r in ROLES if r["role_name"] == "Civil Services (CSS/PMS)")
ITEMS = [
    {"publisher": "Dawn", "title": "Cabinet approves plan to tax retailers", "url": "https://www.dawn.com/news/1",
     "published": "2026-12-10", "excerpt": "The federal cabinet approved a plan to bring retailers into the tax net, as the IMF "
     "programme asks for a wider tax base.", "split": "train"},
    {"publisher": "APP", "title": "KP drafts Environment Policy 2026-2035", "url": "https://www.app.com.pk/news/2",
     "published": "2026-12-09", "excerpt": "Khyber Pakhtunkhwa began drafting an environment policy for 2026-2035 to protect "
     "forests and cut pollution.", "split": "train"},
    {"publisher": "Reuters", "title": "Pakistan and UK upgrade trade dialogue", "url": "https://www.reuters.com/3",
     "published": "2026-12-08", "excerpt": "Pakistan and the United Kingdom raised their trade dialogue to a joint economic and "
     "trade committee as bilateral trade reached six billion pounds.", "split": "train"},
]


WIKITEXT = """== Incumbents ==
* President: someone
==Events==
===January===
* 4 January – The [[State Bank of Pakistan]] raises the policy rate to 22 percent to curb inflation.<ref>{{Cite web |date=4 January 2025 |title=SBP raises policy rate to 22pc |url=https://www.dawn.com/news/9 |website=Dawn}}</ref>
* 7 January –
** Three soldiers are killed in an attack in [[Khyber Pakhtunkhwa]].<ref>{{Cite web |title=Soldiers killed in attack |url=https://apnews.com/x |website=AP News}}</ref>
** The [[Senate of Pakistan|Senate]] passes the 26th Amendment bill on the appointment of judges.<ref>{{Cite news |title=Senate passes 26th Amendment |url=https://tribune.com.pk/y |work=The Express Tribune}}</ref>
* An event with no date and no citation.
=== February ===
* 30 February – An impossible date.<ref>{{Cite web |title=Nothing at all here |url=https://x.example/z |website=X}}</ref>
==Holidays==
* 5 February – Kashmir Solidarity Day.<ref>{{Cite web |title=Kashmir Day observed |url=https://x.example/k |website=X}}</ref>
"""


def test_wikipedia_events_are_dated_cited_and_panel_worthy(monkeypatch):
    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"parse": {"wikitext": WIKITEXT}}

    import httpx
    monkeypatch.setattr(httpx, "get", lambda *a, **k: Response())
    events = bd.wikipedia_events(2025)
    assert [(e["published"], e["publisher"], e["title"]) for e in events] == [
        ("2025-01-04", "Dawn", "SBP raises policy rate to 22pc"),
        ("2025-01-07", "The Express Tribune", "Senate passes 26th Amendment"),  # the killing is skipped, its date kept
    ]
    assert events[0]["excerpt"] == "The State Bank of Pakistan raises the policy rate to 22 percent to curb inflation."
    assert events[0]["license"] == "CC BY-SA 4.0" and events[0]["origin"].endswith("2025_in_Pakistan")


def question_request(news=1):
    requests = []
    sources = [bd._news_source(i) for i in ITEMS] + bd._curated(bd._role(CSS))
    bd._question_request(requests, CSS, "Government", "Intermediate", 3, sources, news=news)
    return requests[0]


GOOD_QUESTIONS = {"questions": [
    {"question": "On 10 December the federal cabinet approved a plan to bring retailers into the tax net. Why has widening "
                 "the tax base been so hard in Pakistan?", "topic": "Current affairs", "difficulty": "Medium",
     "key_points": "retailers into the tax net; IMF programme; narrow tax base", "cites": ["S1"]},
    {"question": "What is the role of the Council of Common Interests under the Constitution?", "topic": "Federation",
     "difficulty": "Medium", "key_points": "Article 153; provinces", "cites": []},
    {"question": "Explain the importance of the Objectives Resolution in Pakistan's constitutional history.",
     "topic": "Constitution", "difficulty": "Medium", "key_points": "1949; preamble", "cites": []},
]}


def test_question_setup_asks_for_news_and_keeps_only_drafts_that_deliver_it():
    request = question_request(news=1)
    assert "Exactly 1 of the questions" in request["teacher"]["system"] and request["meta"]["news"] == 1
    made, reason = bd.assemble_one(request, GOOD_QUESTIONS)
    assert reason == "" and made[0]["task"] == "government_questions"
    target = json.loads(made[0]["messages"][-1]["content"])
    assert target["questions"][0]["cites"] == ["S1"]
    no_news = {"questions": [dict(q, cites=[]) for q in GOOD_QUESTIONS["questions"]]}
    assert bd.assemble_one(request, no_news) == ([], "not exactly 1 questions from the news reports")


def answer_request(held_out=False):
    source = bd._news_source(ITEMS[0])
    q = bd.questions._news_question(source, "Intermediate")
    question = {"question": q["question"], "points": q["points"], "source_title": q["source_title"], "excerpt": q["excerpt"]}
    return {"id": "na-0", "kind": "news_answers", "teacher": {"user": bd._news_answer_prompt(question)},
            "meta": {"question": question, "held_out": held_out, "category": "Government"}}


ANSWERS = {"answers": [
    {"kind": "correct", "answer": "The federal cabinet approved bringing retailers into the tax net because Pakistan's tax "
     "base is narrow and the IMF programme asks for a wider one. Retailers have long paid little tax. I would register shops "
     "through electricity connections and offer a simple fixed tax.", "comments": "Accurate and specific: you used the "
     "reported decision and explained why it matters.", "rewrite": "Decision; background; why it matters; recommendation."},
    {"kind": "partial", "answer": "Taxes are important for every country and the government needs more money for schools "
     "and hospitals, so everyone should pay their fair share of tax.", "comments": "On topic but general: name what the "
     "cabinet decided and why.", "rewrite": "State the decision, the IMF link and one measure."},
    {"kind": "contradicts", "answer": "The cabinet exempted retailers from the tax net this week, so the IMF programme no "
     "longer asks Pakistan for a wider tax base and retailers will pay nothing.", "comments": "This contradicts the report: "
     "the cabinet approved taxing retailers.", "rewrite": "Correct the decision, then explain it."},
    {"kind": "off_topic", "answer": "Cricket is the most popular sport in the country and our team has won many matches "
     "against strong opponents over the years.", "comments": "This does not address the question about taxing retailers.",
     "rewrite": "Answer the question asked: the retail tax decision."},
]}


def test_answer_sets_become_scored_examples_with_the_reported_facts():
    made, reason = bd.assemble_news_answers(answer_request()["meta"], ANSWERS)
    assert reason == "" and len(made) == 8
    evaluation = [m for m in made if m["task"] == "evaluation"]
    assert all(m["source"] == "teacher-synthetic-label" for m in evaluation)
    assert "Facts reported by the source (Dawn, 10 Dec 2026" in evaluation[0]["messages"][1]["content"]
    assert bd.NEW_EVALUATION_RULE in evaluation[0]["messages"][0]["content"]  # the app's prompt as it is today
    scores = [json.loads(m["messages"][-1]["content"]) for m in evaluation]
    assert scores[0]["accuracy"] > scores[1]["accuracy"] > scores[2]["accuracy"]  # correct > partial > contradicts


def test_held_out_reports_become_measurements_not_training():
    made, _ = bd.assemble_news_answers(answer_request(held_out=True)["meta"], ANSWERS)
    assert {m["task"] for m in made} == {"eval_news"} and len(made) == 4 and "gold" in made[0]


def test_answers_that_miss_their_brief_are_dropped():
    bad = {"answers": [ANSWERS["answers"][1], dict(ANSWERS["answers"][3], answer=ANSWERS["answers"][0]["answer"])]}
    made, reason = bd.assemble_news_answers(answer_request()["meta"], bad)
    assert made == [] and "off-topic answer discusses the report" in reason


def test_update_mixes_new_examples_with_a_refreshed_replay(tmp_path, monkeypatch):
    monkeypatch.setattr(bd, "OUT", tmp_path)
    monkeypatch.setattr(bd, "N_REPLAY", 4)
    requests = [question_request(), answer_request(), dict(answer_request(held_out=True), id="na-1")]
    bd.write_jsonl(tmp_path / "news_requests.jsonl", requests)
    bd.write_jsonl(tmp_path / "news_teacher_outputs.jsonl", [
        {"id": requests[0]["id"], "output": json.dumps(GOOD_QUESTIONS)},
        {"id": "na-0", "output": json.dumps(ANSWERS)}, {"id": "na-1", "output": json.dumps(ANSWERS)}])
    old = {"task": "evaluation", "source": "scientsbank-label+teacher", "messages": [
        {"role": "system", "content": "You assess one answer. " + bd.OLD_EVALUATION_RULE + "employability."},
        {"role": "user", "content": "Question: q"}, {"role": "assistant", "content": "{}"}]}
    bd.write_jsonl(tmp_path / "train.jsonl", [json.loads(json.dumps(old)) for _ in range(8)])
    bd.assemble(tmp_path / "news_teacher_outputs.jsonl", tmp_path / "news_requests.jsonl", update=True)
    rows = bd.read_jsonl(tmp_path / "train_update.jsonl")
    stats = json.loads((tmp_path / "stats_update.json").read_text())
    assert stats["new_examples"] == 9 and stats["replayed"] == 4 and stats["eval_news"] == 4
    replayed = [r for r in rows if r["source"] == "scientsbank-label+teacher"]
    assert replayed and all(bd.NEW_EVALUATION_RULE in r["messages"][0]["content"] for r in replayed)
    assert len(bd.read_jsonl(tmp_path / "eval_news.jsonl")) == 4


def test_update_needs_the_previous_training_data(tmp_path, monkeypatch):
    monkeypatch.setattr(bd, "OUT", tmp_path)
    bd.write_jsonl(tmp_path / "r.jsonl", [])
    bd.write_jsonl(tmp_path / "o.jsonl", [])
    with pytest.raises(SystemExit):
        bd.assemble(tmp_path / "o.jsonl", tmp_path / "r.jsonl", update=True)


def test_setups_spread_news_counts_and_keep_held_out_reports_apart():
    items = ITEMS + [dict(ITEMS[0], url=f"https://www.dawn.com/news/h{i}", split="held_out") for i in range(3)]
    made = bd.news_requests(items, random.Random(1))
    setups = [r for r in made if r["kind"] == "questions"]
    assert len(setups) == bd.N_NEWS_QUESTION_SETUPS and {r["id"][:3] for r in setups} == {"nq-"}
    assert all(1 <= r["meta"]["news"] <= r["meta"]["count"] for r in setups)
    held_urls = {i["url"] for i in items if i["split"] == "held_out"}
    used = {s["source_url"] for r in setups for s in r["meta"]["sources"]}
    assert not used & held_urls  # never in a training prompt
    answers = [r for r in made if r["kind"] == "news_answers"]
    assert sum(r["meta"]["held_out"] for r in answers) == 3
