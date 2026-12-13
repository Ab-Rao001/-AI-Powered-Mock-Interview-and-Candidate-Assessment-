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
