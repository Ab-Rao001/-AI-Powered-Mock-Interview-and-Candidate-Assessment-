"""Interview question generation.

With an LLM: the model receives labelled, retrieved context. Research sources are
labelled [S1]..[Sn], study-material excerpts [M1]..[Mn], plus the CV sections most
relevant to the role. It must cite those labels. Citations are resolved server-side:
the model never supplies a URL or title itself, so sources cannot be fabricated.

Without an LLM (or if its output fails validation): study-material questions are built
from the retrieved excerpt for each topic, and the rest come from the local question bank.
"""
import re

from app.models import Interview, JobRole, Question, ResearchSource, Resume, Syllabus
from app.services import progress, question_bank
from app.services.documents import loads
from app.ml import models as ml
from app.services.llm import complete_json
from app.services.retrieval import chunk_text, hybrid_rank, select_context, tokens

GOVERNMENT_CATEGORIES = {"Government", "Pakistan Affairs", "General Knowledge", "Current Affairs", "Situational judgment", "Role knowledge"}
DIFFICULTY_FROM_LABEL = {"easy": "Beginner", "medium": "Intermediate", "hard": "Advanced",
                         "beginner": "Beginner", "intermediate": "Intermediate", "advanced": "Advanced"}
DIFFICULTY_RANK = {"Beginner": 1, "Intermediate": 2, "Advanced": 3}


def question_count(duration: int) -> int:
    if duration <= 15:
        return 4
    if duration <= 25:
        return 5
    return 7


def _category_ok(item_category: str, interview_type: str) -> bool:
    if interview_type == "Mixed":
        return True
    if interview_type == "Technical":
        return item_category in {"Technical", "Role knowledge"}
    if interview_type == "Government":
        return item_category in GOVERNMENT_CATEGORIES
    return item_category == interview_type


def _from_bank(role: JobRole, interview: Interview, limit: int) -> list[dict]:
    """Bank questions for the role, preferring the requested category and the closest difficulty."""
    wanted = DIFFICULTY_RANK.get(interview.difficulty, 2)
    for_role = [item for item in question_bank.items() if "*" in item["roles"] or role.role_name in item["roles"]]
    # Semantic relevance to the role and chosen topics (embedding model); 0 when unavailable.
    query = " ".join([role.role_name, role.description or "", role.requirements or "", " ".join(loads(interview.selected_topics, []))])
    sims = ml.similarity([query], [f"{item.get('topic', '')}: {item['question']}" for item in for_role])
    relevance = {id(item): float(sims[0][i]) if sims is not None else 0.0 for i, item in enumerate(for_role)}
    ranked = sorted(
        for_role,
        key=lambda item: (
            not _category_ok(item["category"], interview.interview_type),
            abs(DIFFICULTY_RANK.get(item["difficulty"], 2) - wanted),
            -round(relevance[id(item)], 2),
            "*" in item["roles"],
        ),
    )
    if interview.interview_type == "Coding challenge":
        ranked = [i for i in ranked if i.get("coding") or i["category"] in {"Coding challenge", "Technical", "HR / General", "Behavioral"}]
    return [{**item, "method": "bank"} for item in ranked[:limit]]


def _syllabus_excerpts(syllabus: Syllabus | None, topics: list[str], limit: int) -> list[dict]:
    """For each topic, the most relevant chunk of the uploaded material: retrieval, not the whole document."""
    if not syllabus or not syllabus.extracted_text:
        return []
    selected = topics or loads(syllabus.topics_json, [])[:limit]
    chunks = chunk_text(syllabus.extracted_text, max_chars=700)
    excerpts = []
    for topic in selected[: max(limit, 1) * 2]:
        best = hybrid_rank(topic, chunks, k=1)
        if best:
            excerpts.append({"topic": topic[:150], "text": best[0]})
        if len(excerpts) >= limit:
            break
    return excerpts


def _from_syllabus(syllabus: Syllabus | None, excerpts: list[dict], difficulty: str, limit: int) -> list[dict]:
    out = []
    for excerpt in excerpts[:limit]:
        snippet = re.sub(r"\s+", " ", excerpt["text"]).strip()
        snippet = snippet[:220].rsplit(" ", 1)[0] + "…" if len(snippet) > 220 else snippet
        out.append({
            "question": f"Your study material on {excerpt['topic']} says: \"{snippet}\" Explain this in your own words, and give an example a panel might ask you to expand on.",
            "topic": excerpt["topic"],
            "category": "Syllabus",
            "difficulty": difficulty,
            "points": snippet,
            "source_title": syllabus.title if syllabus else "",
            "source_url": "",
            "method": "template",
        })
    return out


SEMANTIC_DUPLICATE = 0.88  # cosine similarity above which two questions ask the same thing


def _jaccard(a: str, b: str) -> float:
    ta, tb = set(tokens(a)), set(tokens(b))
    return len(ta & tb) / len(ta | tb) if ta and tb else 0.0


FOLLOW_UP_SCHEMA = {"type": "object", "properties": {"follow_up": {"type": ["string", "null"]}}, "required": ["follow_up"]}
QUESTION_SCHEMA = {
    "type": "object",
    "properties": {"questions": {"type": "array", "minItems": 1, "maxItems": 12, "items": {
        "type": "object",
        "properties": {
            "question": {"type": "string"}, "topic": {"type": "string"},
            "difficulty": {"type": "string", "enum": ["Easy", "Medium", "Hard"]},
            "key_points": {"type": "string"}, "cites": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["question", "topic", "difficulty", "key_points", "cites"],
    }}},
    "required": ["questions"],
}


def _from_llm(role: JobRole, interview: Interview, resume: Resume | None, syllabus: Syllabus | None,
              sources: list[ResearchSource], excerpts: list[dict], count: int) -> list[dict] | None:
    source_map = {f"S{i + 1}": s for i, s in enumerate(sources[:6])}
    excerpt_map = {f"M{i + 1}": e for i, e in enumerate(excerpts)}
    research = "\n".join(
        f"[{key}] {s.source_title} ({'retrieved live' if s.source_type == 'live' else 'curated background'}"
        f"{', published ' + s.publication_date if s.publication_date else ''}): {s.relevant_content[:500]}"
        for key, s in source_map.items()
    ) or "(none)"
    material = "\n".join(f"[{key}] Topic: {e['topic']}\n{e['text'][:700]}" for key, e in excerpt_map.items()) or "(none)"
    cv = select_context(resume.extracted_text or "", f"{role.role_name} {role.requirements}", budget=1800) if resume else ""
    syllabus_only = interview.question_source == "syllabus"
    if syllabus_only:
        rules = "Every question must be answerable from, and cite, at least one [M#] excerpt."
    elif not source_map and not excerpt_map:
        rules = ("No research sources or study material are provided, which is expected: write questions that test the "
                 "general knowledge and skills this role requires, and leave \"cites\" empty.")
    else:
        rules = ("Ground questions in the provided context where possible and cite only labels that appear in it; "
                 "a question that tests general role knowledge cites nothing.")
    payload = complete_json(
        "You write English mock-interview questions for candidates in Pakistan preparing for technical and government interviews. "
        "Use only the provided context for any facts; never state a current event, figure, or date that is not in the context. "
        "Curated background is not current news. Questions must be distinct, relevant to the role, and one question each (no multi-part lists). "
        f"{rules} "
        "Return JSON {\"questions\": [{\"question\": string, \"topic\": string, \"difficulty\": \"Easy\"|\"Medium\"|\"Hard\", "
        "\"key_points\": string (what a strong answer covers), \"cites\": [labels such as \"S1\" or \"M2\"]}]}.",
        f"Role: {role.role_name} ({role.category})\nRole requirements: {role.requirements}\n"
        f"Interview category: {interview.interview_type}\nTarget difficulty: {interview.difficulty} (mostly at this level)\n"
        f"Number of questions: {count}\n\nResearch sources:\n{research}\n\nStudy material excerpts:\n{material}\n\n"
        f"Relevant CV sections (ask about the candidate's real experience only):\n{cv or '(none)'}", task="government_questions" if interview.interview_type in GOVERNMENT_CATEGORIES else "questions",
        schema=QUESTION_SCHEMA,
    )
    if not payload or not isinstance(payload.get("questions"), list):
        return None
    cleaned: list[dict] = []
    for item in payload["questions"]:
        if not isinstance(item, dict):
            continue
        text = re.sub(r"\s+", " ", str(item.get("question") or "")).strip()
        if not 15 <= len(text) <= 500 or any(_jaccard(text, q["question"]) > 0.7 for q in cleaned):
            continue
        cites = [c for c in (item.get("cites") or []) if isinstance(c, str)]
        cited_sources = [source_map[c] for c in cites if c in source_map]
        cited_excerpts = [excerpt_map[c] for c in cites if c in excerpt_map]
        if syllabus_only and not cited_excerpts:
            continue  # unsupported by the candidate's material
        if cited_sources:
            source_title, source_url = cited_sources[0].source_title, cited_sources[0].source_url
        elif cited_excerpts and syllabus:
            source_title, source_url = syllabus.title, ""
        else:
            source_title, source_url = "", ""
        cleaned.append({
            "question": text,
            "topic": str(item.get("topic") or (cited_excerpts[0]["topic"] if cited_excerpts else interview.interview_type))[:150],
            "category": "Syllabus" if cited_excerpts and not cited_sources else interview.interview_type,
            "difficulty": DIFFICULTY_FROM_LABEL.get(str(item.get("difficulty") or "").lower(), interview.difficulty),
            "points": str(item.get("key_points") or "")[:1000],
            "source_title": source_title[:255],
            "source_url": source_url,
            "method": "ai",
        })
        if len(cleaned) >= count:
            break
    return cleaned or None


def build_questions(interview: Interview, role: JobRole, resume: Resume | None, syllabus: Syllabus | None, sources: list[ResearchSource]) -> list[Question]:
    count = question_count(interview.duration_minutes)
    source = interview.question_source
    use_material = source in {"syllabus", "mixed"}
    if use_material and syllabus:
        progress.step("Finding the relevant parts of your study material")
    excerpts = _syllabus_excerpts(syllabus, loads(interview.selected_topics, []), count if source == "syllabus" else 3) if use_material else []
    items: list[dict] = []
    if source != "bank":
        progress.step("Writing questions for you")
        items = _from_llm(role, interview, resume, syllabus, sources if source != "syllabus" else [], excerpts, count) or []
    if len(items) < count and excerpts:
        covered = {item["topic"].lower() for item in items}
        uncovered = [e for e in excerpts if e["topic"].lower() not in covered]
        items += _from_syllabus(syllabus, uncovered, interview.difficulty, count if source == "syllabus" else 3)
    if len(items) < count and source != "syllabus":
        progress.step("Adding questions from the curated bank")
        items += _from_bank(role, interview, count)
    progress.step("Removing near-duplicate questions")
    progress.note_model("sentence embeddings" if ml.status().get("embedding_model") else "")

    unique: list[dict] = []
    sims = ml.similarity([i["question"] for i in items], [i["question"] for i in items]) if items else None
    kept_index: list[int] = []
    for index, item in enumerate(items):
        if any(
            _jaccard(item["question"], items[k]["question"]) > 0.7
            or item["question"].strip().lower() == items[k]["question"].strip().lower()
            or (sims is not None and sims[index][k] > SEMANTIC_DUPLICATE)
            for k in kept_index
        ):
            continue
        kept_index.append(index)
        unique.append(item)
        if len(unique) >= count:
            break
    if len(unique) < 3:  # never start an interview with fewer than three questions
        for item in _from_bank(role, interview, count + 3):
            if all(item["question"] != kept["question"] for kept in unique):
                unique.append(item)
            if len(unique) >= 3:
                break
    return [
        Question(
            interview_id=interview.id,
            question_text=item["question"],
            category=item.get("category") or interview.interview_type,
            difficulty=item.get("difficulty") or interview.difficulty,
            topic=item.get("topic") or "",
            reference_points=item.get("points") or "",
            source_title=item.get("source_title") or "",
            source_url=item.get("source_url") or "",
            is_coding=bool(item.get("coding")),
            code_example=item.get("example") or "",
            order_index=index,
        )
        for index, item in enumerate(unique)
    ]


MAX_FOLLOW_UPS_PER_QUESTION = 1


def _model_follow_up(question: Question, answer: str, category: str) -> str | None:
    """The trained follow-up model decides; the wording names a key point the answer has not covered."""
    missing = ml.missing_points(question.reference_points, answer)
    if missing:
        return f"Your answer did not cover this point: \"{missing[0]}\". Can you explain how it fits in?"[:400]
    return _template_follow_up(answer.split(), category, answer) or (
        "Can you go one level deeper on that, with a specific example or detail?"
    )


def follow_up(question: Question, answer: str, category: str) -> str | None:
    """One context-aware follow-up when the answer is thin or vague; None when the answer is already specific.

    With key points available, the trained follow-up model makes the yes/no decision; the LLM
    (if configured) only words the question. Otherwise the LLM or templates decide.
    """
    words = answer.split()
    if question.reference_points:
        decision = ml.needs_follow_up(question.question_text, question.reference_points, answer)
        if decision is not None:
            if not decision:
                return None
            wording = complete_json(
                "You are a mock interviewer. The candidate's answer was judged incomplete. Write ONE short follow-up question "
                "that refers to something the candidate said and asks about a key point they did not cover. "
                "Return JSON {\"follow_up\": string}.",
                f"Question: {question.question_text}\nKey points: {question.reference_points}\nCandidate answer: {answer[:2000]}", task="follow_up", schema=FOLLOW_UP_SCHEMA,
            )
            text = str((wording or {}).get("follow_up") or "").strip()
            return text[:400] if len(text) > 8 else _model_follow_up(question, answer, category)
    if len(words) >= 90 and any(ch.isdigit() for ch in answer):
        return None
    payload = complete_json(
        "You are a mock interviewer deciding whether one short follow-up question is useful. "
        "Ask only if the answer is thin, vague, misses a key point, or lacks an example, and make the follow-up refer to "
        "something the candidate actually said. Do not ask if the answer is already specific. "
        "Return JSON {\"follow_up\": string or null}.",
        f"Category: {category}\nQuestion: {question.question_text}\nKey points: {question.reference_points}\nCandidate answer: {answer[:2000]}", task="follow_up", schema=FOLLOW_UP_SCHEMA,
    )
    if payload is not None:
        text = str(payload.get("follow_up") or "").strip()
        return text[:400] if len(text) > 8 else None  # the model decided; respect a null
    return _template_follow_up(words, category, answer)


def _template_follow_up(words: list[str], category: str, answer: str) -> str | None:
    if len(words) < 35:
        # Knowledge questions need depth; behavioural ones need a personal example.
        if category in GOVERNMENT_CATEGORIES - {"Situational judgment"}:
            return "Can you expand on that with the specific provision, institution, or a Pakistani example that supports your point?"
        if category in {"Technical", "Coding challenge", "System design", "Syllabus"}:
            return "Can you explain that in more depth, with a specific example or the trade-off involved?"
        return "Can you walk through a concrete example, including what you did and what the result was?"
    if category in GOVERNMENT_CATEGORIES and not any(w in answer.lower() for w in ("pakistan", "constitution", "province", "federal")):
        return "How does this point apply in the Pakistani context, with one specific institution or example?"
    if category in {"Technical", "Coding challenge", "System design"} and not any(ch.isdigit() for ch in answer) and len(words) < 80:
        return "What trade-off or measurable result would you mention if the panel asked you to be more specific?"
    return None
