"""The candidate's experience level, and the shape of a real interview around the questions.

A student and a senior engineer applying for the same role are not asked the same things: a student is asked about
fundamentals, coursework and projects; a senior about architecture, leadership and decisions. The level comes from the
candidate's profile (they can change it for one interview) and shapes:

- the default difficulty (practice page) and the question writer's brief (``brief``);
- the opening question ("tell me about yourself", in the words a panel would use for that level);
- the closing question in interviews long enough for one (25 and 40 minutes);
- the last turn of a job interview: "Do you have any questions for us?". The candidate's questions are not scored;
  they get coaching notes (``coach_questions``), because asking good questions is part of a real interview.

Civil-service interviews (government roles) use the commission's own form: an introduction and a closing question,
and no "questions for us" turn, which public service commission boards do not have.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Level:
    key: str
    difficulty: str        # default difficulty on the practice page
    focus: str             # what a job interviewer asks someone at this level
    gov_focus: str         # the same for a civil-service board
    expect: str            # what a strong answer shows at this level (for the question writer)


LEVELS = {
    "Student": Level(
        "Student", "Beginner",
        "fundamentals of the field, coursework, university or personal projects, teamwork in group work, and how they "
        "learn; never assume professional experience",
        "knowledge of Pakistan, current affairs and their subjects, reasoning, and motivation for public service; "
        "never assume service experience",
        "clear fundamentals and a concrete example from a project or course"),
    "Fresh graduate": Level(
        "Fresh graduate", "Beginner",
        "fundamentals applied in practice, the final-year project, internships, first teamwork, and eagerness to learn; "
        "never assume years of professional experience",
        "knowledge of Pakistan, current affairs and their degree subject, reasoning, and motivation for public service; "
        "never assume service experience",
        "sound fundamentals and examples from the final-year project or an internship"),
    "Entry level": Level(
        "Entry level", "Intermediate",
        "hands-on work from their first job: owning small features or tasks, debugging, working with a team and "
        "a manager, and learning on the job",
        "their first years of work, handling the public or clients, following rules and procedures, and judgement in "
        "everyday cases",
        "practical detail from their own work and what they learned from it"),
    "Experienced": Level(
        "Experienced", "Intermediate",
        "ownership of work end to end, design and trade-off decisions, handling production problems or difficult "
        "stakeholders, mentoring juniors, and measurable results",
        "decisions taken in their service or career, managing people and public complaints, implementing policy, and "
        "integrity under pressure",
        "decisions with reasons, trade-offs weighed, and measurable results"),
    "Senior": Level(
        "Senior", "Advanced",
        "architecture and strategy, technical or team leadership, decisions under ambiguity, hiring and mentoring, "
        "cross-team influence, and business impact",
        "leadership of a department or district, policy and reform, crisis management, inter-department coordination, "
        "and accountability",
        "strategic judgement, leadership of others, and impact beyond their own work"),
}
KEYS = tuple(LEVELS)

OPENING_TOPIC = "Introduction"
CLOSING_TOPIC = "Closing"
ASK_TOPIC = "Your questions for the interviewer"
ASK_CATEGORY = "Your questions"


def get(key: str | None) -> Level | None:
    return LEVELS.get(key or "")


def government(role) -> bool:
    return getattr(role, "category", "") == "government"


def brief(key: str | None, role) -> str:
    """A line for the question writer, or "" when the level is not known."""
    level = get(key)
    if not level:
        return ""
    focus = level.gov_focus if government(role) else level.focus
    return (f"Candidate level: {level.key}. Ask what an interviewer asks someone at this level: {focus}. "
            f"A strong answer at this level shows {level.expect}.")


def opening(role, key: str | None) -> dict:
    """The first question of a one-interviewer interview, in words that fit the candidate's level."""
    name = role.role_name
    senior = key in {"Experienced", "Senior"}
    if government(role):
        text = ("Please introduce yourself: your education, " + ("your service or career so far, " if senior or key == "Entry level" else "")
                + "where you are from, and why you want to join public service through this post.")
        points = "education and how it fits the post; background; a clear reason for choosing public service; the post's duties"
    elif key == "Student":
        text = f"Tell me about yourself: what you are studying, a project you are proud of, and why this {name} role interests you."
        points = "field of study; one concrete project and their own part in it; skills that match the role; a genuine reason for the role"
    elif key == "Fresh graduate":
        text = (f"Tell me about yourself: your degree, your final-year project or internship, and why you are applying for "
                f"this {name} role.")
        points = "degree and relevant courses; the project or internship and their contribution; skills that match the role; motivation"
    elif key == "Entry level":
        text = f"Tell me about yourself and the work in your current or last job that prepares you for this {name} role."
        points = "current role and responsibilities; one concrete piece of work and its result; skills that match the role; why this move"
    elif key == "Senior":
        text = (f"Walk me through your career, the largest responsibility you have held, and why this {name} role is the "
                "right next step for you.")
        points = "career path in brief; scale of responsibility (team, budget, systems); one result they led; fit with the role's level"
    elif key == "Experienced":
        text = f"Walk me through your career so far and the work that best prepares you for this {name} role."
        points = "career path in brief; ownership of one significant piece of work; measurable result; skills that match the role"
    else:
        text = f"Tell me about yourself and what prepares you for this {name} role."
        points = "relevant education or experience; one concrete project or result; skills that match the role; why this role"
    return {"question": text, "topic": OPENING_TOPIC, "category": "HR / General" if not government(role) else "Government",
            "difficulty": "Beginner", "points": points, "method": "structure"}


def closing(role, key: str | None) -> dict:
    """The last scored question of a longer interview."""
    if government(role):
        text = ("Before we finish: why should we recommend you for this post, and what would you want to achieve in your "
                "first year in it?")
        points = "strengths matched to the post; integrity and commitment to public service; one concrete goal; a realistic view of the job"
    elif key in {"Student", "Fresh graduate"}:
        text = ("To close: why should we choose you for this role, and how would you keep learning and contributing in "
                "your first six months?")
        points = "strengths matched to the role; evidence from projects or internships; a concrete learning plan; realistic first goals"
    elif key == "Senior":
        text = ("To close: why should we hire you, and what would you change or build in your first six months, and how "
                "would you bring the team with you?")
        points = "strengths matched to the role; evidence of leadership; a concrete plan; how they would win support for it"
    else:
        text = "To close: why should we hire you for this role, and what would you aim to achieve in your first six months?"
        points = "strengths matched to the role; evidence from past work; concrete goals; a realistic plan"
    return {"question": text, "topic": CLOSING_TOPIC, "category": "HR / General" if not government(role) else "Government",
            "difficulty": "Intermediate", "points": points, "method": "structure"}


def ask_turn(role) -> dict | None:
    """The "Do you have any questions for us?" turn of a job interview; None for civil-service boards."""
    if government(role):
        return None
    return {"question": "That's all from my side. Do you have any questions for us?", "topic": ASK_TOPIC,
            "category": ASK_CATEGORY, "difficulty": "Beginner",
            "points": "one or two thoughtful questions about the work, the team, expectations or growth", "method": "structure"}


def is_ask_turn(question) -> bool:
    return getattr(question, "topic", "") == ASK_TOPIC


# What good questions for the interviewer are about, and how to recognise them (lower case, word starts).
_THEMES = {
    "the day-to-day work": ("day-to-day", "typical day", "day to day", "responsibilit", "work on", "working on", "projects", "tasks"),
    "the team": ("team", "work with", "manager", "colleague", "report to"),
    "what success looks like": ("success", "expect", "first six months", "first 90", "first three months", "measure", "goals", "kpi"),
    "learning and growth": ("learn", "growth", "grow", "training", "mentor", "career", "promotion", "develop"),
    "the challenges of the role": ("challeng", "difficult", "problem", "biggest"),
    "the company and its plans": ("company", "plans", "direction", "culture", "values", "product", "customers"),
    "the next steps": ("next step", "process", "timeline", "hear back", "decision"),
}
_MONEY = ("salary", "pay ", "package", "bonus", "leave", "holiday", "vacation", "perks", "increment")
_NONE = re.compile(r"^\s*(no|nope|nothing|none|not really|no questions?)\b[\s.!,]*(thank|that's all|i think|for now|at the moment|$)", re.I)


def coach_questions(text: str) -> dict:
    """Coaching for the candidate's own questions: how many, about what, and what to add. Rule-based and not scored."""
    clean = re.sub(r"\s+", " ", text or "").strip()
    lowered = clean.lower()
    asked = [s.strip() for s in re.split(r"(?<=\?)", clean) if s.strip().endswith("?")]
    count = len(asked) or (1 if re.match(r"^(what|how|could|can|is|are|do|does|will|would|who|when|where|why)\b", lowered) else 0)
    themes = [name for name, cues in _THEMES.items() if any(cue in lowered for cue in cues)]
    money = any(cue in f"{lowered} " for cue in _MONEY)
    notes: list[str] = []
    if count == 0 and (_NONE.match(clean) or len(clean.split()) < 6):
        notes.append("Saying you have no questions can read as low interest. Always prepare one or two, for example: "
                     "\"What would success look like in the first six months?\"")
        return {"questions": 0, "themes": [], "notes": notes}
    if themes:
        notes.append(f"You asked about {', '.join(themes[:-1]) + ' and ' + themes[-1] if len(themes) > 1 else themes[0]}: "
                     "that shows real interest in the work.")
    if money and not themes:
        notes.append("Your questions were only about pay or leave. Ask about the work first; salary and leave are better "
                     "raised once an offer is close.")
    if count > 4:
        notes.append("Two or three questions are enough; pick the ones that matter most to you.")
    if "what success looks like" not in themes:
        notes.append("A strong question to add: \"What would success look like in this role in the first six months?\"")
    elif "the challenges of the role" not in themes:
        notes.append("Another strong question: \"What is the biggest challenge the team is facing right now?\"")
    return {"questions": count, "themes": themes, "notes": notes}


# --- Level-aware feedback -------------------------------------------------------------------------------------------
# How the feedback writer should pitch comments and the model outline for each level. The score scale is the same for
# every level (reports stay comparable); only the advice changes.
_COACH = {
    "Student": "Suggest examples from coursework, labs or personal projects; never expect work experience.",
    "Fresh graduate": "Suggest examples from the final-year project or an internship; never expect years of experience.",
    "Entry level": "Ask for detail from their own first job: what they did themselves, and what they learned.",
    "Experienced": "Expect decisions with reasons, trade-offs and measurable results; a description of tasks alone is not enough.",
    "Senior": "Expect leadership of others, strategic judgement and wider impact; a purely hands-on answer is not enough.",
}
_GOV_COACH = {
    "Student": "Suggest Pakistan-specific facts and examples from their subjects; never expect service experience.",
    "Fresh graduate": "Suggest Pakistan-specific facts and examples from their degree subject; never expect service experience.",
    "Entry level": "Ask for cases from their first years of work and for the rule or procedure that applied.",
    "Experienced": "Expect decisions taken in their own service, with the reason, and integrity under pressure.",
    "Senior": "Expect leadership of a department or district, policy judgement and how they handled a crisis.",
}


def feedback_brief(key: str | None, role) -> str:
    """A line for the feedback writer, or "" when the level is not known."""
    level = get(key)
    if not level:
        return ""
    coach = (_GOV_COACH if government(role) else _COACH)[level.key]
    return (f"Candidate level: {level.key}. A strong answer at this level shows {level.expect}. {coach} "
            "Use the level only for the comments and the outline; score on the same scale for every level.")


# What a strong answer at each level shows, as signs a reader can see in the text (lower case, regular expressions).
_REASON = r"\b(because|so that|which means|that is why|that's why|in order to|therefore|the reason)\b"
_DECIDE = r"\b(chose|decided|opted|weighed|preferred)\b|\btrade-?offs?\b|\binstead of\b"
_RESULT = (r"\b\d+(\.\d+)?\s?(%|percent|ms|milliseconds?|seconds?|minutes?|hours?|days?|weeks?|users?|customers?|requests?"
           r"|x\b|times\b|crore|lakh|million|thousand)|\bfrom \d[\d,.]* to \d[\d,.]*")
_PROJECT = (r"\b(projects?|fyp|final[- ]year|course(work)?|assignments?|internships?|interned|labs?|semesters?|thesis"
            r"|hackathons?|university|degree|society)\b")
_OWN_WORK = (r"\bi (built|wrote|fixed|implemented|handled|debugged|created|added|tested|resolved|deployed|set up|automated"
             r"|owned|designed|led|took|dealt with|worked on)\b")
_LEARNED = r"\b(i learn(ed|t)|lesson|next time|i would now|since then|i improved|i changed how)\b"
_OWNERSHIP = r"\bi (led|owned|designed|decided|drove|ran|was responsible|took responsibility|took charge)\b"
_LEAD = (r"\b(my team|the team|mentor(ed|ing)?|coach(ed|ing)|hired|hiring|led (a|the|my)|stakeholders?|cross-team"
         r"|managers?|juniors?|engineers? (i|we))\b")
_IMPACT = r"\b(revenue|costs?|customers?|business|strategy|roadmap|organi[sz]ation|company-wide|budget|market)\b"
_RISK = r"\b(risks?|trade-?offs?|priorit(y|ies|ised|ized)|weighed|instead of|ambiguity|uncertain)\b"
_PAKISTAN = (r"\b(pakistan|punjab|sindh|balochistan|khyber|kp|gilgit|islamabad|federal|provinc(e|es|ial)|constitution"
             r"|article \d+|amendment|act\b|ordinance|ministry|nfc|cpec|parliament|senate|supreme court)\b")
_RULES = r"\b(rules?|procedure|law|policy|regulations?|act\b|code of conduct|sop|notification|esta code)\b"
_SERVICE = r"\bi (decided|took|implemented|ordered|managed|resolved|handled|dealt with|ensured|coordinated|served)\b"
_INTEGRITY = r"\b(integrity|merit|transparen\w*|accountab\w*|honest\w*|corruption|rule of law|fair(ly|ness)?)\b"
_GOV_LEAD = r"\b(department|district|officers?|staff|my team|subordinates?|coordinat\w+|led|supervis\w+)\b"
_POLICY = r"\b(polic(y|ies)|reforms?|implement\w*|strateg\w+|budget|governance)\b"
_CRISIS = r"\b(crisis|flood|emergency|disaster|pressure|protest|outbreak|law and order)\b"

# key -> [(sign, pattern, tip when it is rare)]
_SIGNS = {
    "Student": [
        ("A concrete example from a project or course", _PROJECT,
         "Back each answer with one example from a project, lab or course, and say what you did in it."),
        ("Explains why, not only what", _REASON, "After each point, add one sentence on why it works or matters."),
    ],
    "Fresh graduate": [
        ("An example from your final-year project or internship", _PROJECT,
         "Use your final-year project or internship as evidence: what you built, your part, and the result."),
        ("Explains why, not only what", _REASON, "After each point, add one sentence on why it works or matters."),
    ],
    "Entry level": [
        ("Detail from your own work", _OWN_WORK,
         "Say what you did yourself (\"I fixed...\", \"I wrote...\"), not only what the team did."),
        ("What you learned from it", _LEARNED, "End a work example with what you learned or would now do differently."),
    ],
    "Experienced": [
        ("Decisions with reasons", _REASON + "|" + _DECIDE,
         "Name the decision you made, the option you rejected, and why."),
        ("A measurable result", _RESULT, "Close each example with a number: time saved, errors cut, users served."),
        ("Ownership of the work", _OWNERSHIP, "Make your own part clear: what you led, owned or decided."),
    ],
    "Senior": [
        ("Leadership of others", _LEAD, "Show how you led, mentored or aligned people, not only what you built."),
        ("Business or wider impact", _IMPACT, "Tie your examples to their effect on customers, cost or the organisation."),
        ("Judgement under trade-offs", _RISK, "Explain the risks and trade-offs you weighed and how you chose."),
    ],
}
_GOV_SIGNS = {
    "Student": [
        ("A Pakistan-specific fact or example", _PAKISTAN,
         "Name a province, institution, constitutional article or recent development in each answer."),
        ("Reasoning, not only facts", _REASON, "After each fact, add why it matters for Pakistan or for the post."),
    ],
    "Fresh graduate": [
        ("A Pakistan-specific fact or example", _PAKISTAN,
         "Name a province, institution, constitutional article or recent development in each answer."),
        ("Reasoning, not only facts", _REASON, "After each fact, add why it matters for Pakistan or for the post."),
    ],
    "Entry level": [
        ("The rule or procedure that applies", _RULES, "Name the rule, law or procedure you would follow, then how you would apply it."),
        ("An example from your own work", _SERVICE, "Use a case you handled yourself: what happened and what you did."),
    ],
    "Experienced": [
        ("Decisions taken in your service", _SERVICE, "Describe a decision you took in your own service and its result."),
        ("Integrity and accountability", _INTEGRITY, "Show how merit, fairness or accountability guided what you did."),
        ("Reasons for your decisions", _REASON, "Give the reason behind each decision, not only the decision."),
    ],
    "Senior": [
        ("Leadership of a department or team", _GOV_LEAD, "Show how you led officers or coordinated departments."),
        ("Policy and reform", _POLICY, "Connect your examples to a policy you implemented or a reform you led."),
        ("Handling a crisis or pressure", _CRISIS, "Use a crisis or high-pressure case: your decision and its outcome."),
    ],
}


def answer_tip(key: str | None, role, answer: str) -> str | None:
    """For one answer: the first sign of a strong answer at this level that it does not show, as a tip; None when it
    shows them all or the level is not known. Rule-based and not part of the score."""
    level = get(key)
    text = (answer or "").lower()
    if not level or not text.strip():
        return None
    for _, pattern, tip in (_GOV_SIGNS if government(role) else _SIGNS)[level.key]:
        if not re.search(pattern, text):
            return tip
    return None


def level_check(key: str | None, role, answers: list[str]) -> dict | None:
    """How often the answers showed what a strong answer at the candidate's level shows. Rule-based coaching (it reads
    the words, not their quality) and not part of the score; None when the level or the answers are missing."""
    level = get(key)
    texts = [a.lower() for a in answers if a and a.strip()]
    if not level or not texts:
        return None
    checks = []
    for sign, pattern, tip in (_GOV_SIGNS if government(role) else _SIGNS)[level.key]:
        found = sum(1 for text in texts if re.search(pattern, text))
        checks.append({"sign": sign, "answers": found, "of": len(texts), "tip": tip if found * 3 < len(texts) else None})
    return {"level": level.key, "expect": level.expect, "checks": checks}
