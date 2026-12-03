from app.data.question_bank import BANK
from app.models import Interview, JobRole, Question, ResearchSource, Resume, Syllabus
from app.services.documents import loads
from app.services.llm import complete_json


def question_count(duration: int) -> int:
    if duration <= 15:
        return 4
    if duration <= 25:
        return 5
    return 7


def _from_bank(role: JobRole, interview: Interview, limit: int) -> list[dict]:
    picked = []
    for item in BANK:
        roles = item["roles"]
        if "*" not in roles and role.role_name not in roles:
            continue
        cat = interview.interview_type
        if cat == "Mixed":
            ok = True
        elif cat == "Technical" and item["category"] in {"Technical", "Role knowledge"}:
            ok = True
        else:
            ok = item["category"] == cat
        if not ok:
            continue
        picked.append(item)
        if len(picked) >= limit:
            break
    if len(picked) < limit:
        for item in BANK:
            if item in picked:
                continue
            if "*" in item["roles"] or role.role_name in item["roles"]:
                if interview.interview_type != "Coding challenge" or item.get("coding") or item["category"] in {"Technical", "HR / General", "Behavioral"}:
                    picked.append(item)
            if len(picked) >= limit:
                break
    return picked[:limit]


def _from_syllabus(syllabus: Syllabus | None, topics: list[str], difficulty: str, limit: int) -> list[dict]:
    if not syllabus or not syllabus.extracted_text:
        return []
    selected = topics or loads(syllabus.topics_json, [])[:6]
    if not selected:
        return []
    text = syllabus.extracted_text
    out = []
    for topic in selected:
        if topic.lower() not in text.lower() and len(topic) > 40:
            continue
        snippet = ""
        for para in text.splitlines():
            if topic.lower() in para.lower() and len(para) > 40:
                snippet = para.strip()[:240]
                break
        out.append(
            {
                "question": f"Using your study material on {topic}, explain the main idea and give one example a panel could ask you to expand.",
                "topic": topic[:150],
                "category": "Syllabus",
                "difficulty": difficulty,
                "points": snippet or f"Cover the definition, one example, and why {topic} matters.",
                "source_title": syllabus.title,
                "source_url": "",
            }
        )
        if len(out) >= limit:
            break
    return out


def _from_llm(role: JobRole, interview: Interview, resume: Resume | None, syllabus: Syllabus | None, sources: list[ResearchSource], count: int) -> list[dict] | None:
    research = "\n".join(f"- {s.source_title}: {s.relevant_content[:400]} ({s.source_url})" for s in sources[:4])
    cv = (resume.extracted_text or "")[:1500] if resume else ""
    study = (syllabus.extracted_text or "")[:1500] if syllabus else ""
    payload = complete_json(
        "You write English interview questions for a practice product in Pakistan. "
        "Return JSON {\"questions\":[{\"question\",\"topic\",\"points\",\"source_title\",\"source_url\"}]}. "
        "Questions must be relevant, not repeated, and not hiring decisions. Include source fields only when the research text supports them.",
        f"Role: {role.role_name}\nCategory: {interview.interview_type}\nDifficulty: {interview.difficulty}\n"
        f"Count: {count}\nResearch:\n{research}\nCV excerpt:\n{cv}\nSyllabus excerpt:\n{study}",
    )
    if not payload or not isinstance(payload.get("questions"), list):
        return None
    cleaned = []
    for item in payload["questions"]:
        q = (item.get("question") or "").strip()
        if len(q) < 12:
            continue
        cleaned.append(
            {
                "question": q,
                "topic": (item.get("topic") or interview.interview_type)[:150],
                "category": interview.interview_type,
                "difficulty": interview.difficulty,
                "points": item.get("points") or "",
                "source_title": item.get("source_title") or "",
                "source_url": item.get("source_url") or "",
            }
        )
    return cleaned[:count] or None


def build_questions(interview: Interview, role: JobRole, resume: Resume | None, syllabus: Syllabus | None, sources: list[ResearchSource]) -> list[Question]:
    count = question_count(interview.duration_minutes)
    topics = loads(interview.selected_topics, [])
    items: list[dict] = []
    source = interview.question_source
    if source in {"syllabus", "mixed"}:
        items.extend(_from_syllabus(syllabus, topics, interview.difficulty, 3 if source == "mixed" else count))
    if source in {"role", "mixed", "bank"} or len(items) < count:
        llm_items = _from_llm(role, interview, resume, syllabus, sources, count) if source in {"role", "mixed"} else None
        if llm_items:
            items.extend(llm_items)
        else:
            items.extend(_from_bank(role, interview, count))
    # de-duplicate
    seen = set()
    unique = []
    for item in items:
        key = item["question"].strip().lower()
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
        if len(unique) >= count:
            break
    if len(unique) < 3:
        for item in _from_bank(role, interview, count):
            key = item["question"].strip().lower()
            if key not in seen:
                unique.append(item)
                seen.add(key)
            if len(unique) >= max(3, min(count, 4)):
                break
    questions = []
    for index, item in enumerate(unique):
        questions.append(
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
        )
    return questions


def follow_up(question: Question, answer: str, category: str) -> str | None:
    words = answer.split()
    if len(words) >= 90 and any(ch.isdigit() for ch in answer):
        return None
    payload = complete_json(
        "Decide if a mock interviewer should ask one short follow-up. "
        "Return JSON {\"follow_up\": string or null}. Ask only if the answer is thin, vague, or missing an example. "
        "Do not ask if the answer is already specific.",
        f"Category: {category}\nQuestion: {question.question_text}\nAnswer: {answer[:2000]}\nKey points: {question.reference_points}",
    )
    if payload and payload.get("follow_up"):
        text = str(payload["follow_up"]).strip()
        if len(text) > 8:
            return text
    if len(words) < 35:
        return "Can you walk through a concrete example, including what you did and what the result was?"
    if category == "Government" and not any(w in answer.lower() for w in ("pakistan", "constitution", "province", "federal")):
        return "How does this point apply in the Pakistani context, with one specific institution or example?"
    if category in {"Technical", "Coding challenge", "System design"} and not any(ch.isdigit() for ch in answer) and len(words) < 80:
        return "What trade-off or measurable result would you mention if the panel asked you to be more specific?"
    return None
