"""Identify subjects and topics in uploaded study material.

Order of methods (returned as ``method``):

1. ``structure``: the document has subject headings (ALL CAPS, or "Unit/Chapter/Module N"),
   so each topic heading belongs to the subject it appears under. Topics that sit before the
   first subject are placed under the subject closest in meaning (embedding model).
2. ``ai``: no subject headings, so Gemma 3 (local, or another configured LLM) groups the
   headings into named subjects. It sees heading candidates and a sample, never the whole
   document, and topics not found in the document are discarded.
3. ``model``: no LLM available, so topic headings are grouped by meaning with the
   sentence-embedding model (agglomerative clustering on each heading plus the text under it);
   each group is named after its most central heading.
4. ``rules``: headings as a single flat list.

Every subject and topic is text from the document.
"""
import re

import numpy as np

from app.ml import models as ml
from app.services.documents import topics_from_text
from app.services.llm import complete_json
from app.services.retrieval import chunk_text, normalise, tokens

TOPICS_SCHEMA = {"type": "object", "properties": {"subjects": {"type": "array", "items": {"type": "object", "properties": {
    "subject": {"type": "string"}, "topics": {"type": "array", "items": {"type": "string"}}}, "required": ["subject", "topics"]}}},
    "required": ["subjects"]}

MAX_SUBJECTS = 8
MAX_TOPICS_PER_SUBJECT = 12
MAX_TOPICS = 40


SUBJECT_LINE = re.compile(r"^(unit|chapter|module|part|section|paper|week)\s*[0-9ivx]+\b", re.I)


def _is_subject(line: str) -> bool:
    letters = [c for c in line if c.isalpha()]
    return bool(SUBJECT_LINE.match(line)) or (len(letters) >= 4 and line.isupper())


def _is_heading(line: str) -> bool:
    """Short, heading-shaped lines: not sentences (no closing punctuation), starting with a capital or number."""
    words = line.split()
    return (
        2 <= len(line) <= 90 and 1 <= len(words) <= 9 and line[0].isalnum() and (line[0].isupper() or line[0].isdigit())
        and not line.endswith((".", ",", ";", "?", "!")) and not re.search(r"https?://|@", line)
    )


def _heading_candidates(text: str, limit: int = 80) -> list[str]:
    out = []
    for line in text.splitlines():
        clean = line.strip(" -\t•*#").rstrip(":").strip()
        if (_is_heading(clean) or _is_subject(clean)) and clean not in out:
            out.append(clean)
        if len(out) >= limit:
            break
    return out


def _sections(text: str) -> list[tuple[str, str]]:
    """(heading, text under it) in document order."""
    out, current, body = [], None, []
    for line in text.splitlines():
        clean = line.strip(" -\t•*#").rstrip(":").strip()
        if clean and (_is_heading(clean) or _is_subject(clean)):
            if current:
                out.append((current, " ".join(body)))
            current, body = clean, []
        elif clean:
            body.append(clean)
    if current:
        out.append((current, " ".join(body)))
    return list({h: (h, b) for h, b in out}.values())[:MAX_TOPICS + MAX_SUBJECTS]


def _grounded(topic: str, text_norm: str) -> bool:
    """A topic is kept if it occurs in the document, or all its content words do."""
    if normalise(topic) in text_norm:
        return True
    words = tokens(topic)
    return bool(words) and all(word in text_norm for word in words)


def _by_structure(sections: list[tuple[str, str]]) -> tuple[list[dict], list[str]] | None:
    subjects = [h for h, _ in sections if _is_subject(h)]
    if len(subjects) < 2:
        return None
    groups: dict[str, list[str]] = {name: [] for name in subjects}
    orphans, current = [], None
    for heading, _ in sections:
        if heading in groups:
            current = heading
        elif current:
            groups[current].append(heading)
        else:
            orphans.append(heading)
    if orphans:  # topics before the first subject heading: nearest subject in meaning
        sims = ml.similarity(orphans, subjects)
        for i, topic in enumerate(orphans):
            target = subjects[int(np.argmax(sims[i]))] if sims is not None else subjects[0]
            groups[target].append(topic)
    return _limit([{"subject": name, "topics": topics} for name, topics in groups.items() if topics])


def _by_meaning(sections: list[tuple[str, str]]) -> tuple[list[dict], list[str]] | None:
    if len(sections) < 4:
        return None
    headings = [h for h, _ in sections]
    vectors = ml.similarity([f"{h}. {b[:300]}" for h, b in sections], [f"{h}. {b[:300]}" for h, b in sections])
    if vectors is None:
        return None
    from sklearn.cluster import AgglomerativeClustering

    groups = min(MAX_SUBJECTS, max(2, round(len(headings) ** 0.5)))
    labels = AgglomerativeClustering(n_clusters=groups, metric="precomputed", linkage="average").fit_predict(1 - vectors)
    subjects = []
    for label in sorted(set(labels), key=lambda lab: int(np.argmax(labels == lab))):  # order of first appearance
        members = [i for i in range(len(headings)) if labels[i] == label]
        centre = max(members, key=lambda i: vectors[i, members].mean())
        subjects.append({"subject": headings[centre], "topics": [headings[i] for i in members]})
    return _limit(subjects)


def _limit(subjects: list[dict]) -> tuple[list[dict], list[str]] | None:
    out, flat = [], []
    for group in subjects[:MAX_SUBJECTS]:
        topics = [t for t in group["topics"] if t not in flat][:MAX_TOPICS_PER_SUBJECT][: MAX_TOPICS - len(flat)]
        if topics:
            out.append({"subject": group["subject"][:150], "topics": [t[:150] for t in topics]})
            flat += topics
    return (out, flat) if flat else None


def _llm_subjects(text: str, title: str = "") -> tuple[list[dict], list[str]] | None:
    """Gemma 3 (or another configured LLM) groups the document's headings; ungrounded topics are discarded."""
    headings = _heading_candidates(text)
    sample = "\n\n".join(chunk_text(text)[:4])[:3500]
    payload = complete_json(
        "You organise a candidate's study material (a syllabus or notes) into subjects and topics for interview practice. "
        "Use only what the material contains. Topic names should be short (2-8 words) and use the document's own wording. "
        f"Return JSON {{\"subjects\": [{{\"subject\": string, \"topics\": [string]}}]}} with at most {MAX_SUBJECTS} subjects "
        f"and {MAX_TOPICS_PER_SUBJECT} topics each.",
        f"Title: {title}\nHeading candidates:\n" + "\n".join(f"- {h}" for h in headings) + f"\n\nText sample:\n{sample}",
        task="topics", schema=TOPICS_SCHEMA,
    )
    if not payload or not isinstance(payload.get("subjects"), list):
        return None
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
    return (subjects, flat) if flat else None


def extract_subjects(text: str, title: str = "") -> tuple[list[dict], list[str], str]:
    """Return (subjects, flat topic list, method): "structure", "ai", "model" or "rules"."""
    rule_topics = topics_from_text(text)
    sections = _sections(text)
    for method, result in (("structure", lambda: _by_structure(sections)), ("ai", lambda: _llm_subjects(text, title)),
                           ("model", lambda: _by_meaning(sections))):
        found = result()
        if found:
            return found[0], found[1], method
    return ([{"subject": (title or "Study material")[:150], "topics": rule_topics}] if rule_topics else [], rule_topics, "rules")
