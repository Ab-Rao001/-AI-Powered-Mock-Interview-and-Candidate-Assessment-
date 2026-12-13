"""Panel interviews: several interviewers, each with a focus of their own, taking turns as a real board does.

A government panel follows the shape of a Pakistani public service commission interview board (FPSC / PPSC and the
other provincial commissions): the chairman opens with the candidate's own background, a subject specialist tests the
post's knowledge, a member covers Pakistan and current affairs (with today's news), a psychologist tests judgment under
pressure, and the chairman closes. A company panel has a hiring manager, a technical lead and an HR partner.

Each member asks a block of questions in turn; the model writes every block in that member's voice (questions.py
``_from_llm`` with ``panelist``), and each answer can be cross-questioned up to ``CROSS_DEPTH`` times by the same
member (questions.py ``cross_question``). The opening and closing questions need no model, so an interview starts at
once and always ends the way a board ends.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Member:
    key: str
    title: str
    category: str          # stored on the member's questions; scoring and the report read it
    share: float           # part of the interview's questions
    focus: str             # what they ask about
    style: str             # how they ask
    bank: tuple[str, ...]  # question-bank categories used when no model is available
    news: bool = False     # asks about today's news reports
    avoid: str = ""        # what the member never asks; with it set, technical questions are refused (see technical())


GOVERNMENT = (
    Member("chair", "Chairman", "Government", 0.2,
           "the candidate's background, education and home district, why they chose public service and this post, "
           "what they understand the post's duties to be, and their personality and confidence",
           "Courteous but searching: starts from what the candidate says about themselves, asks why this career over "
           "others, and returns to earlier answers to see whether they hold together.",
           ("Government", "HR / General", "Behavioral")),
    Member("expert", "Subject specialist", "Role knowledge", 0.3,
           "the knowledge the post needs: the laws, rules, procedures and institutions it works with, the candidate's "
           "own degree subject, and how they would actually do the job",
           "Precise: asks for the specific article, section, rule, figure or institution, and follows a definition "
           "with how it applies in practice.",
           ("Role knowledge", "Government", "General Knowledge")),
    Member("affairs", "Pakistan & current affairs member", "Pakistan Affairs", 0.3,
           "Pakistan affairs and current affairs: the Constitution, federal-provincial relations, the economy, "
           "governance, foreign policy and relations with neighbours, and the recent news reports provided",
           "Wide-ranging and quick: mixes rapid factual questions with asking the candidate's view on a national "
           "issue, then challenging that view.",
           ("Pakistan Affairs", "Current Affairs", "General Knowledge"), news=True),
    Member("psychologist", "Psychologist", "Situational judgment", 0.2,
           "judgment, ethics and temperament: realistic dilemmas a public servant meets (political pressure, an "
           "offered bribe, a crisis in the field, a conflict with a senior officer) and the candidate's self-awareness",
           "Calm and probing: puts the candidate in a concrete situation, asks what they would do first and why, and "
           "tests how they hold up under pressure.",
           ("Situational judgment", "Behavioral")),
)
COMPANY = (
    Member("manager", "Hiring manager", "Behavioral", 0.25,
           "the candidate's projects and experience, the part they personally played, ownership, prioritisation, "
           "working with a team, and fit for this role",
           "Practical: asks for one specific project or decision, the candidate's own part in it and the result, and "
           "tests judgment with trade-offs.",
           ("Behavioral", "Case study", "Role knowledge")),
    Member("lead", "Technical lead", "Technical", 0.5,
           "the technical knowledge the role needs: fundamentals, design, debugging, performance, security and "
           "trade-offs",
           "Starts from fundamentals and goes deeper: asks how and why, for complexity and trade-offs, and what "
           "happens in the failure case.",
           ("Technical", "System design", "Coding challenge", "Role knowledge")),
    Member("hr", "HR partner", "HR / General", 0.25,
           "communication, teamwork, conflict, learning from mistakes, career goals and values",
           "Friendly but structured: asks for real examples, with the situation, what the candidate did and the "
           "result.",
           ("HR / General", "Behavioral"),
           avoid="You are not the technical interviewer: never ask how a tool, language, framework, database, API or "
                 "system works, or how the candidate would build or configure something; the technical lead covers "
                 "that. Ask about the candidate's own behaviour, choices, values and goals, and if a project comes up, "
                 "ask about the people, the pressure and what they learned, not the technology."),
)

# Main questions by interview length; cross-questions come on top of these.
QUESTIONS = {15: 10, 25: 16, 40: 25}
CROSS_DEPTH = 2         # an answer can be pressed twice: the main question, then the first cross-question
CHUNK = 6               # questions the model writes per call, so they reach the candidate as each block is ready
OPENING_TOPIC = "Introduction"
CLOSING_TOPIC = "Closing"


def is_panel(interview) -> bool:
    return getattr(interview, "interview_format", "single") == "panel"


def members(role) -> tuple[Member, ...]:
    return GOVERNMENT if getattr(role, "category", "") == "government" else COMPANY


def member(role, key: str | None) -> Member | None:
    return next((m for m in members(role) if m.key == key), None)


def title_of(key: str | None) -> str:
    """A member's title from their key (the keys of both panels are distinct)."""
    return next((m.title for m in GOVERNMENT + COMPANY if m.key == key), "")


def board(role) -> str:
    return ("a Pakistani public service commission interview board" if getattr(role, "category", "") == "government"
            else "a company's hiring panel")


def question_count(duration: int) -> int:
    return QUESTIONS.get(duration) or QUESTIONS[25]


def plan(role, total: int) -> list[tuple[Member, int]]:
    """Each member's number of main questions, in the panel's order. The first member's count includes the opening
    and closing questions and one more between them; every other member asks at least two (one in a very short panel)."""
    panel = members(role)
    floors = [2 if total >= 2 * len(panel) else 1] * len(panel)
    floors[0] = 3 if total >= 2 * len(panel) + 1 else floors[0]
    exact = [m.share * total for m in panel]
    counts = [max(f, int(x)) for f, x in zip(floors, exact)]
    # Largest remainder, then trim the biggest blocks (above their floor) so the counts add up to the total.
    order = sorted(range(len(panel)), key=lambda i: exact[i] - int(exact[i]), reverse=True)
    i = 0
    while sum(counts) < total:
        counts[order[i % len(order)]] += 1
        i += 1
    while sum(counts) > total:
        above = [i for i in range(len(panel)) if counts[i] > floors[i]]
        if not above:
            break
        counts[max(above, key=lambda i: (counts[i], i))] -= 1
    return list(zip(panel, counts))


def news_count(role, question_source: str, count: int) -> int:
    """How many of the current-affairs member's questions come from today's news reports."""
    if getattr(role, "category", "") != "government" or question_source not in {"role", "mixed"}:
        return 0
    return min(max(1, count // 2), 4)


# Words that make a question technical. A member with ``avoid`` set may name one of them in a question about people
# ("a time a teammate pushed back on your Git workflow"), but a question with two of them, or one and nothing about
# people or conduct, is the technical lead's.
TECH_TERMS = frozenset("""
api apis endpoint endpoints http https rest graphql grpc websocket websockets json xml server servers backend frontend
database databases sql nosql postgresql postgres mysql mongodb sqlite redis memcached indexes indexing schema orm
cache caching cached latency throughput scalability scalable microservice microservices docker container containers
containerize kubernetes k8s ci/cd deploy deployment devops linux aws azure gcp serverless python java javascript
typescript kotlin swift golang rust php ruby c++ c# html css react angular vue nodejs django flask fastapi flutter
algorithm algorithms recursion coding debug debugging compiler runtime multithreading concurrency async asynchronous
git oop encryption authentication authorization oauth jwt firewall tcp udp dns merge
""".split()) | {"version control", "pull request", "unit test", "unit tests", "data structures"}
# Requirement words that are not technical, or that an HR question uses in their everyday sense
# ("your performance review", "onboarding into a new team").
NOT_TECHNICAL = frozenset({"communication", "empathy", "problem solving", "writing", "prioritization",
                           "stakeholder management", "teamwork", "leadership", "performance", "security", "metrics",
                           "onboarding", "monitoring", "networking"})
# Technical only as a name ("React", "Swift"): "how do you react to criticism" is an HR question.
AS_NAME_ONLY = frozenset({"react", "swift", "rust", "spring", "go", "rest", "node", "excel"})
# What an HR question is about: people, conduct and the candidate's own growth.
_PEOPLE = re.compile(
    r"\b(team\w*|colleague\w*|manager\w*|senior\w*|client\w*|customer\w*|stakeholder\w*|conflict\w*|disagree\w*|"
    r"argu\w*|mistake\w*|fail\w*|feedback|critici\w*|pressure|deadline\w*|stress\w*|learn\w*|mentor\w*|"
    r"communicat\w*|ethic\w*|values?|career|motivat\w*|goals?)\b", re.I)


def _terms(role) -> set[str]:
    """Technical words: the fixed list, plus the role's own skills (its requirements, soft skills left out)."""
    skills = {s.strip().lower() for part in re.split(r"[,;]", getattr(role, "requirements", "") or "")
              for s in re.split(r"\s+or\s+", part) if s.strip()}
    return set(TECH_TERMS) | {s for s in skills if s not in NOT_TECHNICAL and len(s) > 2}


def technical(member: Member | None, text: str, role) -> bool:
    """True when ``member`` should not ask ``text`` because it is a technical question (members with ``avoid``)."""
    if member is None or not member.avoid:
        return False
    lowered = text.lower()
    hits = 0
    for term in _terms(role):
        if term in AS_NAME_ONLY:  # "React", "REST": capitalised, so a name and not the everyday word
            found = re.search(rf"\b(?:{re.escape(term.capitalize())}|{re.escape(term.upper())})\b", text)
        elif len(term) >= 9 and term.isalpha():  # a long word by its root: "accessibility" also finds "accessible"
            found = re.search(rf"\b{term[:7]}\w*", lowered)
        else:
            found = re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9+#])", lowered)
        hits += bool(found)
    return hits >= 2 or (hits == 1 and not _PEOPLE.search(text))


def opening(role) -> dict:
    """The chair's (or hiring manager's) first question: no model call, so the interview starts at once."""
    if getattr(role, "category", "") == "government":
        text = ("Welcome. Please introduce yourself to the panel: your education, where you are from, and why you want "
                "to join public service through this post.")
        points = "education and how it fits the post; background; a clear reason for choosing public service; the post's duties"
    else:
        text = (f"Welcome to the panel. Walk us through your background and the work that best prepares you for this "
                f"{role.role_name} role.")
        points = "relevant education or experience; one concrete project or result; skills that match the role; why this role"
    first = members(role)[0]
    return {"question": text, "topic": OPENING_TOPIC, "category": first.category, "difficulty": "Beginner",
            "points": points, "method": "panel"}


def closing(role) -> dict:
    """The chair's (or hiring manager's) last question."""
    if getattr(role, "category", "") == "government":
        text = ("Before we finish: why should this panel recommend you for this post, and what would you want to "
                "achieve in your first year in it?")
        points = "strengths matched to the post; integrity and commitment to public service; one concrete goal; a realistic view of the job"
    else:
        text = "To close: why should we hire you for this role, and what would you aim to achieve in your first six months?"
        points = "strengths matched to the role; evidence from past work; concrete goals; a realistic plan"
    first = members(role)[0]
    return {"question": text, "topic": CLOSING_TOPIC, "category": first.category, "difficulty": "Intermediate",
            "points": points, "method": "panel"}


def depth(question, questions) -> int:
    """0 for a main question, 1 for its follow-up, 2 for a cross-question on that follow-up."""
    by_id = {q.id: q for q in questions}
    level, current = 0, question
    while current.parent_question_id and current.parent_question_id in by_id and level < 10:
        current = by_id[current.parent_question_id]
        level += 1
    return level


def describe(role) -> list[dict]:
    """The panel as the candidate sees it."""
    return [{"key": m.key, "title": m.title, "focus": m.focus} for m in members(role)]
