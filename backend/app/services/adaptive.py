"""Adaptive difficulty: later questions get harder or easier with how the candidate's answers are going.

A real interviewer pushes a candidate who answers well and steadies one who is struggling. Here the answers are
scored in the background while the candidate answers the next question (services/reports.prescore), and the model
writes the remaining questions a few at a time, each block at a target difficulty chosen from the latest scores.

The rule is deliberately simple and explainable: the average of the last ``WINDOW`` scored answers moves the
target one step up from the interview's chosen difficulty at ``STEP_UP`` or more, one step down below
``STEP_DOWN``, and keeps it otherwise. Nothing is decided before ``MIN_SCORED`` answers are scored. The opening,
the closing question, the candidate's own questions and follow-ups say little about difficulty and are left out.
"""
import json

from app.services import levels, panel

LADDER = ["Beginner", "Intermediate", "Advanced"]
WINDOW = 3
MIN_SCORED = 1  # short interviews have only three main questions: one strong or weak answer already moves the next one
STEP_UP = 75.0
STEP_DOWN = 45.0
FRAME_TOPICS = {levels.OPENING_TOPIC, levels.CLOSING_TOPIC, levels.ASK_TOPIC, panel.OPENING_TOPIC, panel.CLOSING_TOPIC}


def counts(question) -> bool:
    """Whether an answered question's score says anything about the right difficulty."""
    return not question.is_followup and (question.topic or "") not in FRAME_TOPICS


def target(base: str, scores: list[float]) -> tuple[str, float | None]:
    """The difficulty for the next questions and the average it came from (None: too few scores to decide)."""
    if base not in LADDER:
        return base, None
    recent = scores[-WINDOW:]
    if len(recent) < MIN_SCORED:
        return base, None
    average = sum(recent) / len(recent)
    step = 1 if average >= STEP_UP else -1 if average < STEP_DOWN else 0
    index = min(max(LADDER.index(base) + step, 0), len(LADDER) - 1)
    return LADDER[index], round(average, 1)


def reason(base: str, chosen: str, average: float | None) -> str:
    """One line for the question writer about why the target differs from the chosen difficulty ('' when it does not)."""
    if average is None or chosen == base:
        return ""
    if LADDER.index(chosen) > LADDER.index(base):
        return (f"Adjusted for this candidate: their recent answers averaged {average:.0f}/100, so ask harder questions than "
                f"the chosen {base} level: deeper reasoning, trade-offs and less familiar cases.")
    return (f"Adjusted for this candidate: their recent answers averaged {average:.0f}/100, so ask easier questions than the "
            f"chosen {base} level: core concepts and familiar situations, one idea per question.")


def trail(interview) -> list[dict]:
    try:
        value = json.loads(getattr(interview, "difficulty_trail", "") or "[]")
    except (TypeError, ValueError):
        return []
    return value if isinstance(value, list) else []


def record(interview, *, answered: int, average: float | None, chosen: str) -> None:
    """Keep each change of target (and the first decision) on the interview, for the report."""
    if average is None:
        return
    entries = trail(interview)
    previous = entries[-1]["target"] if entries else interview.difficulty
    if entries and previous == chosen:
        return
    entries.append({"after": answered, "average": average, "target": chosen})
    interview.difficulty_trail = json.dumps(entries)


def summary(interview) -> dict:
    """What the report says about it: the chosen level, each change and the level the interview ended at."""
    entries = trail(interview)
    base = interview.difficulty
    changes = []
    current = base
    for entry in entries:
        if entry.get("target") != current:
            changes.append({"after": entry.get("after"), "average": entry.get("average"), "from": current, "to": entry.get("target")})
            current = entry.get("target")
    decided = entries[-1] if entries else None
    return {"base": base, "final": current, "changes": changes,
            "average": decided.get("average") if decided else None, "adapted": bool(entries)}


def describe(info: dict) -> list[str]:
    """Plain sentences for the report and the PDF from ``summary``."""
    if not info.get("adapted"):
        return []
    base, final = info["base"], info["final"]
    if not info["changes"]:
        return [f"Your answers averaged {info['average']:.0f}/100, so the questions stayed at your chosen {base} level."]
    lines = [f"After {c['after']} answer{'' if c['after'] == 1 else 's'} averaging {c['average']:.0f}/100, the questions "
             f"moved from {c['from']} to {c['to']}." for c in info["changes"]]
    if final in LADDER and base in LADDER and LADDER.index(final) > LADDER.index(base):
        lines.append(f"You finished on harder questions than you chose: try {final} next time.")
    elif final in LADDER and base in LADDER and LADDER.index(final) < LADDER.index(base):
        lines.append(f"The later questions were made easier. Practise the weaker topics in this report, then try {base} again.")
    return lines
