"""Identify subjects and topics in uploaded study material.

The heading heuristic always runs. With an LLM configured, the model groups the
document's headings into subjects/topics; it sees the heading candidates plus a sample
of the text (never the whole document), and any topic not found in the document is
discarded.
"""
from app.services.documents import topics_from_text
from app.services.llm import complete_json
from app.services.retrieval import chunk_text, normalise, tokens

MAX_SUBJECTS = 8
MAX_TOPICS_PER_SUBJECT = 12
MAX_TOPICS = 40


def _heading_candidates(text: str, limit: int = 80) -> list[str]:
    out = []
    for line in text.splitlines():
        clean = line.strip(" -\t•*#")
        if 3 <= len(clean) <= 90 and (clean.isupper() or clean.endswith(":") or clean.istitle() or clean[:2].rstrip(".").isdigit()):
            if clean not in out:
                out.append(clean.rstrip(":"))
        if len(out) >= limit:
            break
    return out


def _grounded(topic: str, text_norm: str) -> bool:
    """A topic is kept if it occurs in the document, or all its content words do."""
    if normalise(topic) in text_norm:
        return True
    words = tokens(topic)
    return bool(words) and all(word in text_norm for word in words)


def extract_subjects(text: str, title: str = "") -> tuple[list[dict], list[str], str]:
    """Return (subjects, flat topic list, method) where method is "ai" or "rules"."""
    rule_topics = topics_from_text(text)
    fallback = ([{"subject": (title or "Study material")[:150], "topics": rule_topics}] if rule_topics else [], rule_topics, "rules")
    headings = _heading_candidates(text)
    sample = "\n\n".join(chunk_text(text)[:4])[:3500]
    payload = complete_json(
        "You organise a candidate's study material (a syllabus or notes) into subjects and topics for interview practice. "
        "Use only what the material contains. Topic names should be short (2-8 words) and use the document's own wording. "
        f"Return JSON {{\"subjects\": [{{\"subject\": string, \"topics\": [string]}}]}} with at most {MAX_SUBJECTS} subjects "
        f"and {MAX_TOPICS_PER_SUBJECT} topics each.",
        f"Title: {title}\nHeading candidates:\n" + "\n".join(f"- {h}" for h in headings) + f"\n\nText sample:\n{sample}",
    )
    if not payload or not isinstance(payload.get("subjects"), list):
        return fallback
    text_norm = normalise(text)
    subjects, flat = [], []
    for item in payload["subjects"][:MAX_SUBJECTS]:
        if not isinstance(item, dict):
            continue
        subject = str(item.get("subject") or "").strip()[:150]
        kept = []
        for topic in item.get("topics") or []:
            topic = str(topic).strip().rstrip(":")[:150]
            if topic and topic not in flat and _grounded(topic, text_norm) and len(flat) < MAX_TOPICS:
                kept.append(topic)
                flat.append(topic)
            if len(kept) >= MAX_TOPICS_PER_SUBJECT:
                break
        if subject and kept:
            subjects.append({"subject": subject, "topics": kept})
    if not flat:
        return fallback
    return subjects, flat, "ai"
