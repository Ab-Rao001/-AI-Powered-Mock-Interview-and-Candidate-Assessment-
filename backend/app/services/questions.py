"""Interview question generation.

With an LLM: the model receives labelled, retrieved context. Research sources are
labelled [S1]..[Sn], study-material excerpts [M1]..[Mn], plus the CV sections most
relevant to the role. It must cite those labels. Citations are resolved server-side:
the model never supplies a URL or title itself, so sources cannot be fabricated.

Without an LLM (or if its output fails validation): study-material questions are built
from the retrieved excerpt for each topic, and the rest come from the local question bank.

With a local LLM the interview starts at once: the first questions come from the study material or the
question bank (no model call), and the model writes the rest in the background while the candidate
answers them (Interview.questions_status is "writing" until it finishes).

Current affairs: a government interview's research includes recent Pakistan news (research.py, news.py).
One or two of its questions (most of a Current Affairs interview, see ``news_quota``) are written from those
reports: by the model, which must cite the report and use only its facts, or, without a model, from a template
that quotes the report's headline. Each keeps the report's excerpt, so the answer is assessed against it.
"""
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Lock

from app.database import SessionLocal
from app.models import Interview, JobRole, Question, ResearchSource, Resume, Syllabus
from app.services import adaptive, levels, panel, progress, question_bank
from app.services.documents import loads
from app.ml import models as ml
from app.services.llm import complete_json, local_busy
from app.services.retrieval import chunk_text, hybrid_rank, select_context, tokens

GOVERNMENT_CATEGORIES = {"Government", "Pakistan Affairs", "General Knowledge", "Current Affairs", "Situational judgment", "Role knowledge"}
DIFFICULTY_FROM_LABEL = {"easy": "Beginner", "medium": "Intermediate", "hard": "Advanced",
                         "beginner": "Beginner", "intermediate": "Intermediate", "advanced": "Advanced"}
DIFFICULTY_RANK = {"Beginner": 1, "Intermediate": 2, "Advanced": 3}


def difficulty_of(interview: Interview) -> str:
    """The difficulty to write at now: the adaptive target while the remaining questions are written
    (services/adaptive.py, a plain attribute set by ``write_rest``, never saved), else the chosen difficulty."""
    return getattr(interview, "target_difficulty", None) or interview.difficulty


def question_count(duration: int) -> int:
    if duration <= 15:
        return 4
    if duration <= 25:
        return 5
    return 7


def planned_count(interview: Interview) -> int:
    """Main questions planned for an interview: a panel asks many more (panel.QUESTIONS)."""
    if panel.is_panel(interview):
        return panel.question_count(interview.duration_minutes)
    return question_count(interview.duration_minutes)


def _category_ok(item_category: str, interview_type: str) -> bool:
    if interview_type == "Mixed":
        return True
    if interview_type == "Technical":
        return item_category in {"Technical", "Role knowledge"}
    if interview_type == "Government":
        return item_category in GOVERNMENT_CATEGORIES
    return item_category == interview_type


def _from_bank(role: JobRole, interview: Interview, limit: int, categories: tuple[str, ...] | None = None) -> list[dict]:
    """Bank questions for the role, preferring the requested category (``categories``: a panel member's) and the
    closest difficulty."""
    wanted = DIFFICULTY_RANK.get(difficulty_of(interview), 2)
    for_role = [item for item in question_bank.items() if "*" in item["roles"] or role.role_name in item["roles"]]
    # Semantic relevance to the role and chosen topics (embedding model); 0 when unavailable.
    query = " ".join([role.role_name, role.description or "", role.requirements or "", " ".join(loads(interview.selected_topics, []))])
    sims = ml.similarity([query], [f"{item.get('topic', '')}: {item['question']}" for item in for_role])
    relevance = {id(item): float(sims[0][i]) if sims is not None else 0.0 for i, item in enumerate(for_role)}
    ranked = sorted(
        for_role,
        key=lambda item: (
            (item["category"] not in categories) if categories else not _category_ok(item["category"], interview.interview_type),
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


def news_quota(interview: Interview, role: JobRole, count: int) -> int:
    """How many of ``count`` questions come from recent news: one or two in a government interview, most of a
    Current Affairs one, none in a situational-judgement or technical one."""
    if getattr(role, "category", "") != "government" or interview.question_source not in {"role", "mixed"}:
        return 0
    kind = interview.interview_type
    if kind == "Current Affairs":
        return max(count - 1, 1)
    if kind == "Government":
        return 2 if count >= 5 else 1
    return 1 if kind in {"Pakistan Affairs", "General Knowledge", "Role knowledge", "Mixed"} else 0


def is_news(source) -> bool:
    """A dated live source: a news report retrieved for this interview, which current-affairs questions come from."""
    return getattr(source, "source_type", "") == "live" and bool(getattr(source, "publication_date", ""))


def _human_date(iso: str) -> str:
    try:
        from datetime import date
        return date.fromisoformat(iso[:10]).strftime("%d %b %Y").lstrip("0")
    except ValueError:
        return iso


def _facts(text: str, limit: int = 2) -> list[str]:
    """The first sentences of a report, as key points (no semicolons: they separate points)."""
    sentences = [x.strip().replace(";", ",") for x in re.split(r"(?<=[.!?])\s+", text or "") if len(x.strip()) > 25]
    return [x if len(x) <= 200 else x[:200].rsplit(" ", 1)[0] + "…" for x in sentences[:limit]]


NEWS_POINTS = ["the background and causes", "why it matters for Pakistan", "the institutions or people involved", "a practical recommendation"]


def _news_question(source, difficulty: str) -> dict:
    """A current-affairs question from a news report without a model call: the report's own headline, quoted."""
    publisher, sep, headline = source.source_title.partition(": ")
    name, _, date = publisher.partition(", ")
    if not sep:  # not a news.label() title (a web-search result): name the date only
        name, date, headline = "A recent report", _human_date(source.publication_date), source.source_title
    lead = f"{name} reported on {date}" if date else name + " reported"
    return {
        "question": f"{lead}: \"{headline}\". What is the background to this, why does it matter for Pakistan, and what would you recommend?",
        "topic": "Current affairs",
        "category": "Current Affairs",
        "difficulty": difficulty,
        "points": "; ".join(_facts(source.relevant_content) + NEWS_POINTS)[:1000],
        "source_title": source.source_title[:255],
        "source_url": source.source_url,
        "excerpt": source.relevant_content or "",
        "news": True,
        "method": "news",
    }


def _about(text: str, source) -> bool:
    """Whether a question written from a report actually discusses it (shares its distinctive words)."""
    words = set(tokens(text)) - set(tokens("Pakistan Pakistani government recent report reported news what why how would you"))
    return len(words & set(tokens(f"{source.source_title} {source.relevant_content}"))) >= 2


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
              sources: list[ResearchSource], excerpts: list[dict], count: int, news: int = 0,
              panelist: panel.Member | None = None, asked: list[str] | None = None,
              retry: bool = True) -> list[dict] | None:
    """``news``: how many of the questions must each come from a different dated news report among ``sources``.
    ``panelist``: the panel member who asks them, in their voice. ``asked``: questions already in the interview.
    A question outside the member's part (an HR partner asking a technical question) is refused, and the missing
    ones are asked for once more (``retry``); anything still missing comes from the member's question bank."""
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
    news = min(news, count, sum(1 for s in source_map.values() if is_news(s)))
    if news:
        rules += (f" Sources marked \"published\" are recent news reports. Exactly {news} of the questions must each be about a "
                  "different one of them: open with one sentence saying what was reported and when, using only facts from that "
                  "report, then ask about its background, why it matters for Pakistan, or what the candidate would recommend. "
                  "Cite that report, set its topic to \"Current affairs\", and make its key points the reported facts a strong "
                  "answer mentions plus the analysis it should give.")
    if panelist:
        intro = (f"You write the English questions that one member of {panel.board(role)} asks in a mock panel interview for "
                 f"candidates in Pakistan. You are the panel's {panelist.title}, and you ask about {panelist.focus}. "
                 f"Your style: {panelist.style} Mix quick-fire questions that need a one- or two-sentence answer (a fact, a "
                 "definition, a name, a figure) with deeper ones that need analysis, a view defended with reasons, or a "
                 "decision in a realistic case. " + (f"{panelist.avoid} " if panelist.avoid else ""))
    else:
        intro = "You write English mock-interview questions for candidates in Pakistan preparing for technical and government interviews. "
    already = "\n".join(f"- {q}" for q in (asked or [])[-12:])
    level = levels.brief(getattr(interview, "experience_level", ""), role)
    adjusted = getattr(interview, "target_reason", "")
    if cv and count >= 2 and not syllabus_only:
        rules += (" One question must ask about a specific project, job or achievement named in the CV sections, by name, "
                  "so the candidate explains their own part in it.")
    payload = complete_json(
        intro + "Use only the provided context for any facts; never state a current event, figure, or date that is not in the context. "
        "Curated background is not current news. Questions must be distinct, relevant to the role, and one question each (no multi-part lists). "
        f"{rules} "
        "Return JSON {\"questions\": [{\"question\": string, \"topic\": string, \"difficulty\": \"Easy\"|\"Medium\"|\"Hard\", "
        "\"key_points\": string (3-6 short points a strong answer covers, separated by semicolons, e.g. \"indexes; query plan; caching\"), "
        "\"cites\": [labels such as \"S1\" or \"M2\"]}]}.",
        f"Role: {role.role_name} ({role.category})\nRole requirements: {role.requirements}\n"
        f"Interview category: {interview.interview_type}\nTarget difficulty: {difficulty_of(interview)} (mostly at this level)\n"
        + (f"{adjusted}\n" if adjusted else "")
        + (f"{level}\n" if level else "")
        + (f"Panel member: {panelist.title}\n" if panelist else "")
        + f"Number of questions: {count}\n"
        + (f"\nAlready asked in this interview (do not repeat or rephrase these):\n{already}\n" if already else "")
        + f"\nResearch sources:\n{research}\n\nStudy material excerpts:\n{material}\n\n"
        f"Relevant CV sections (ask about the candidate's real experience only):\n{cv or '(none)'}", task="government_questions" if interview.interview_type in GOVERNMENT_CATEGORIES else "questions",
        schema=QUESTION_SCHEMA,
        personal=bool(cv) or bool(excerpts),  # the candidate's CV or uploaded study material is in the prompt
    )
    if not payload or not isinstance(payload.get("questions"), list):
        return None
    cleaned: list[dict] = []
    refused: list[str] = []
    for item in payload["questions"]:
        if not isinstance(item, dict):
            continue
        text = re.sub(r"\s+", " ", str(item.get("question") or "")).strip()
        if not 15 <= len(text) <= 500 or any(_jaccard(text, q["question"]) > 0.7 for q in cleaned):
            continue
        if panel.technical(panelist, text, role):
            refused.append(text)  # another member's question (the technical lead's)
            continue
        cites = [c for c in (item.get("cites") or []) if isinstance(c, str)]
        cited_sources = [source_map[c] for c in cites if c in source_map]
        cited_excerpts = [excerpt_map[c] for c in cites if c in excerpt_map]
        if syllabus_only and not cited_excerpts:
            continue  # unsupported by the candidate's material
        report = next((s for s in cited_sources if is_news(s)), None)
        if report is not None and not _about(text, report):
            continue  # cites a report it does not discuss
        if cited_sources:
            source_title, source_url = (report or cited_sources[0]).source_title, (report or cited_sources[0]).source_url
        elif cited_excerpts and syllabus:
            source_title, source_url = syllabus.title, ""
        else:
            source_title, source_url = "", ""
        cleaned.append({
            "question": text,
            "topic": str(item.get("topic") or (cited_excerpts[0]["topic"] if cited_excerpts else interview.interview_type))[:150],
            "category": "Current Affairs" if report is not None else "Syllabus" if cited_excerpts and not cited_sources
                        else panelist.category if panelist else interview.interview_type,
            "difficulty": DIFFICULTY_FROM_LABEL.get(str(item.get("difficulty") or "").lower(), difficulty_of(interview)),
            "points": "; ".join(ml.key_points(str(item.get("key_points") or "")))[:1000],  # one stored format: "a; b; c"
            "source_title": source_title[:255],
            "source_url": source_url,
            "excerpt": report.relevant_content if report is not None else "",
            "news": report is not None,
            "method": "ai",
        })
        if len(cleaned) >= count:
            break
    if refused and retry and len(cleaned) < count:
        log.info("%s: %d technical question(s) refused, asking again", panelist.title, len(refused))
        again = _from_llm(role, interview, resume, syllabus, sources, excerpts, count - len(cleaned),
                          news - sum(1 for q in cleaned if q["news"]), panelist=panelist,
                          asked=(asked or []) + [q["question"] for q in cleaned] + refused, retry=False) or []
        cleaned += [q for q in again if not any(_jaccard(q["question"], c["question"]) > 0.7 for c in cleaned)]
    return cleaned[:count] or None


def _distinct(items: list[dict], count: int, exclude: list[str]) -> list[dict]:
    """Up to ``count`` items that repeat neither each other nor any text in ``exclude`` (wording or meaning)."""
    texts = [i["question"] for i in items]
    sims = ml.similarity(texts, texts + exclude) if items else None
    taken = [t.strip().lower() for t in exclude]
    kept_index: list[int] = []
    unique: list[dict] = []
    for index, item in enumerate(items):
        text = item["question"].strip().lower()
        if text in taken or any(_jaccard(item["question"], e) > 0.7 for e in exclude):
            continue
        if sims is not None and any(sims[index][len(texts) + j] > SEMANTIC_DUPLICATE for j in range(len(exclude))):
            continue
        if any(
            _jaccard(item["question"], items[k]["question"]) > 0.7
            or text == items[k]["question"].strip().lower()
            or (sims is not None and sims[index][k] > SEMANTIC_DUPLICATE)
            for k in kept_index
        ):
            continue
        kept_index.append(index)
        unique.append(item)
        if len(unique) >= count:
            break
    return unique


def _rows(interview: Interview, items: list[dict], start_index: int, panelist: str = "") -> list[Question]:
    return [
        Question(
            interview_id=interview.id,
            question_text=item["question"],
            category=item.get("category") or interview.interview_type,
            difficulty=item.get("difficulty") or difficulty_of(interview),
            topic=item.get("topic") or "",
            reference_points=item.get("points") or "",
            source_title=item.get("source_title") or "",
            source_url=item.get("source_url") or "",
            source_excerpt=item.get("excerpt") or "",
            is_coding=bool(item.get("coding")),
            code_example=item.get("example") or "",
            order_index=start_index + offset,
            panelist=panelist,
        )
        for offset, item in enumerate(items)
    ]


def _with_news(items: list[dict], news: list[dict], count: int) -> list[dict]:
    """The first ``count`` questions hold every news question, spread through the others (second, fourth, ...);
    the remaining others follow as spares in case a question is dropped as a duplicate."""
    front, spare = items[: max(count - len(news), 0)], items[max(count - len(news), 0):]
    out = front[:1]
    for index, item in enumerate(news):
        out.append(item)
        out += front[1 + index: 2 + index]
    return out + front[1 + len(news):] + spare


def build_questions(interview: Interview, role: JobRole, resume: Resume | None, syllabus: Syllabus | None,
                    sources: list[ResearchSource], *, count: int | None = None, exclude: list[str] | None = None,
                    start_index: int = 0, used_urls: set[str] | frozenset = frozenset(),
                    panelist: panel.Member | None = None, news: int | None = None) -> list[Question]:
    """All of an interview's questions, or (``count``/``exclude``/``start_index``) the rest of them.

    ``used_urls``: sources the interview's existing questions came from; their reports are not asked about again.
    ``panelist``/``news``: one panel member's block, with that many questions from today's news.
    """
    total = planned_count(interview)
    count = count or total
    exclude = exclude or []
    source = interview.question_source
    reports = [s for s in sources if is_news(s)]
    fresh_reports = [s for s in reports if s.source_url not in used_urls]
    if news is None:
        news = news_quota(interview, role, total) - sum(1 for s in reports if s.source_url in used_urls)
    news = max(min(news, len(fresh_reports), count), 0)
    sources = [s for s in sources if not is_news(s) or s.source_url not in used_urls]
    use_material = source in {"syllabus", "mixed"}
    if use_material and syllabus:
        progress.step("Finding the relevant parts of your study material")
    excerpts = _syllabus_excerpts(syllabus, loads(interview.selected_topics, []), count if source == "syllabus" else 3) if use_material else []
    items: list[dict] = []
    if source != "bank":
        progress.step("Writing questions for you")
        items = _from_llm(role, interview, resume, syllabus, sources if source != "syllabus" else [], excerpts, count, news,
                          panelist=panelist, asked=exclude) or []
    written: list[dict] = []
    if news:
        written = [i for i in items if i.get("news")][:news]
        cited = {i["source_url"] for i in written}
        if len(written) < news:
            progress.step("Adding questions from today's news")
        written += [_news_question(r, difficulty_of(interview)) for r in fresh_reports if r.source_url not in cited][: news - len(written)]
        items = [i for i in items if not i.get("news")]  # one or two, as planned: extra news questions are dropped
    if len(items) + len(written) < count and excerpts:
        covered = {item["topic"].lower() for item in items}
        uncovered = [e for e in excerpts if e["topic"].lower() not in covered]
        items += _from_syllabus(syllabus, uncovered, difficulty_of(interview), count if source == "syllabus" else 3)
    if len(items) + len(written) < count and source != "syllabus":
        progress.step("Adding questions from the curated bank")
        items += _from_bank(role, interview, count + len(exclude), panelist.bank if panelist else None)
    progress.step("Removing near-duplicate questions")
    progress.note_model("sentence embeddings" if ml.status().get("embedding_model") else "")
    unique = _distinct(_with_news(items, written, count), count, exclude)
    if len(unique) < count and source != "syllabus":  # the model's question repeated one already asked: use the bank
        unique = _distinct(_with_news(items, written, count) + _from_bank(role, interview, count + len(exclude) + 3,
                                                                          panelist.bank if panelist else None),
                           count, exclude)
    if not exclude and len(unique) < 3:  # never start an interview with fewer than three questions
        for item in _from_bank(role, interview, count + 3):
            if all(item["question"] != kept["question"] for kept in unique):
                unique.append(item)
            if len(unique) >= 3:
                break
    return _rows(interview, unique, start_index, panelist.key if panelist else "")


STARTER_QUESTIONS = 2  # ready at once; the candidate answers them while the model writes the rest


def frame(interview: Interview, role: JobRole) -> tuple[dict | None, dict | None, dict | None]:
    """The parts of a real interview around a one-interviewer interview's questions (services/levels.py): the
    opening ("tell me about yourself" for the candidate's level), a closing question when there are five or more
    questions, and the candidate's own questions at the end of a job interview. Coding challenges, study-material
    interviews and retries keep to their questions."""
    if panel.is_panel(interview) or interview.question_source in {"syllabus", "retry"} or interview.interview_type == "Coding challenge":
        return None, None, None
    level = getattr(interview, "experience_level", "")
    closing = levels.closing(role, level) if planned_count(interview) >= 5 else None
    return levels.opening(role, level), closing, levels.ask_turn(role)


def build_single(interview: Interview, role: JobRole, resume: Resume | None, syllabus: Syllabus | None,
                 sources: list[ResearchSource]) -> list[Question]:
    """All of a one-interviewer interview's questions at once (no background writing), in the interview's frame."""
    opening, closing, ask = frame(interview, role)
    if not opening:
        return build_questions(interview, role, resume, syllabus, sources)
    fixed = [item["question"] for item in (opening, closing) if item]
    core = build_questions(interview, role, resume, syllabus, sources, count=planned_count(interview) - len(fixed),
                           exclude=fixed, start_index=1)
    return _rows(interview, [opening], 0) + core + _rows(interview, [i for i in (closing, ask) if i], 1 + len(core))


def starter_questions(interview: Interview, role: JobRole, syllabus: Syllabus | None,
                      sources: list[ResearchSource] | None = None) -> list[Question]:
    """The first questions, without a model call: from the study material for syllabus interviews, else the bank,
    with today's news as the second question when the interview asks about current affairs. A panel starts with the
    chair's opening question and one more of theirs from the bank."""
    if panel.is_panel(interview):
        chair = panel.members(role)[0]
        items = [panel.opening(role)] + _from_bank(role, interview, 2, chair.bank)
        return _rows(interview, _distinct(items, STARTER_QUESTIONS, []), 0, chair.key)
    if interview.question_source == "syllabus":
        excerpts = _syllabus_excerpts(syllabus, loads(interview.selected_topics, []), STARTER_QUESTIONS)
        items = _from_syllabus(syllabus, excerpts, interview.difficulty, STARTER_QUESTIONS)
    else:
        opening = frame(interview, role)[0]
        items = ([opening] if opening else []) + _from_bank(role, interview, STARTER_QUESTIONS + 1)
        reports = [s for s in sources or [] if is_news(s)]
        if reports and news_quota(interview, role, planned_count(interview)):
            items = items[:1] + [_news_question(reports[0], interview.difficulty)] + items[1:]
    return _rows(interview, _distinct(items, STARTER_QUESTIONS, []), 0)


def panel_chunks(interview: Interview, role: JobRole, resume: Resume | None, syllabus: Syllabus | None,
                 sources: list[ResearchSource], existing: list[Question]):
    """A panel's remaining main questions, member by member in the panel's order, as lists of up to ``panel.CHUNK``
    rows: each list can be saved as soon as it is written, so the candidate never waits for the whole panel.
    The chair's opening question comes first and the closing question last."""
    asked = [q for q in existing if not q.is_followup]
    chair = panel.members(role)[0]

    def next_index() -> int:
        return max((q.order_index for q in asked), default=-1) + 1

    if not any(q.topic == panel.OPENING_TOPIC for q in asked):
        rows = _rows(interview, [panel.opening(role)], next_index(), chair.key)
        yield rows
        asked += rows
    for member, count in panel.plan(role, planned_count(interview)):
        wanted = count - sum(1 for q in asked if q.panelist == member.key) - (1 if member is chair else 0)  # the closing
        news_left = panel.news_count(role, interview.question_source, count) if member.news else 0
        news_left -= sum(1 for q in asked if q.panelist == member.key and q.category == "Current Affairs")
        member_sources = sources if member.news else [s for s in sources if not is_news(s)]
        while wanted > 0:
            n = min(wanted, panel.CHUNK)
            rows = build_questions(interview, role, resume, syllabus, member_sources, count=n,
                                   exclude=[q.question_text for q in asked], start_index=next_index(),
                                   used_urls={q.source_url for q in asked if q.source_url}, panelist=member,
                                   news=min(max(news_left, 0), max(1, n // 2)))[:n]
            if not rows:
                break
            yield rows
            asked += rows
            news_left -= sum(1 for r in rows if r.category == "Current Affairs")
            wanted -= len(rows)
            if len(rows) < n:
                break  # nothing more to add for this member (no model, and the bank has run out)
    if not any(q.topic == panel.CLOSING_TOPIC for q in asked):
        rows = _rows(interview, [panel.closing(role)], next_index(), chair.key)
        yield rows
        asked += rows
    ask = levels.ask_turn(role)  # a hiring panel ends with the candidate's own questions; a commission board does not
    if ask and not any(levels.is_ask_turn(q) for q in asked):
        yield _rows(interview, [ask], next_index(), chair.key)


def build_panel(interview: Interview, role: JobRole, resume: Resume | None, syllabus: Syllabus | None,
                sources: list[ResearchSource]) -> list[Question]:
    """A whole panel at once (no background writing: without a model, or for the question bank)."""
    rows: list[Question] = []
    for chunk in panel_chunks(interview, role, resume, syllabus, sources, []):
        rows += chunk
    return rows


_writer = ThreadPoolExecutor(max_workers=1, thread_name_prefix="questions")
log = logging.getLogger(__name__)
_queued: set[str] = set()
_queued_lock = Lock()

# The model writes the remaining questions a few at a time, keeping this many unanswered main questions ready, so
# each block can be aimed at how the candidate's answers are going (services/adaptive.py) and still be written
# before the candidate needs it. Each submitted answer queues the next block.
# A one-interviewer interview has few main questions (3-5 besides its frame), so it is written one question at a time
# with one waiting: the question being answered and the next. A panel writes a member's block (panel.CHUNK) at a time.
AHEAD = 2
PANEL_AHEAD = 4
CHUNK = 1
SCORE_WAIT = 5    # seconds to wait for the background (LLM) scores before using the fast estimate


def write_rest_later(interview_id: str) -> None:
    """Queue writing more of an interview's questions (after commit). Repeated calls while one is queued merge."""
    with _queued_lock:
        if interview_id in _queued:
            return
        _queued.add(interview_id)
    _writer.submit(_write_queued, interview_id)


def _write_queued(interview_id: str) -> None:
    with _queued_lock:
        _queued.discard(interview_id)  # an answer submitted from now on queues one more run
    write_rest(interview_id)


def _ahead(interview: Interview) -> int:
    """Main questions written but not answered yet."""
    return sum(1 for q in interview.questions if not q.is_followup and q.response is None)


def _aim(interview: Interview) -> None:
    """Choose the difficulty for the next block from the background scores of the answers so far (plain attributes
    read by ``difficulty_of`` and the question writer), and record a change on the interview for the report."""
    from app.services.assessment import quick_score
    from app.services.reports import background_score  # local: reports is the heavier module

    answered = sorted((q for q in interview.questions if q.response is not None and adaptive.counts(q)),
                      key=lambda q: q.order_index)
    deadline = time.monotonic() + SCORE_WAIT
    scores = []
    for q in answered[-adaptive.WINDOW:]:
        # The background (LLM) score when it is ready; on a CPU it often is not yet, so the fast estimate decides.
        score = background_score(q, timeout=max(0.0, deadline - time.monotonic()))
        if score is None and q.response.answer_text.strip():
            score = quick_score(q, q.response.answer_text, interview.interview_type)
        if score is not None:
            scores.append(score)
    chosen, average = adaptive.target(interview.difficulty, scores)
    interview.target_difficulty = chosen
    interview.target_reason = adaptive.reason(interview.difficulty, chosen, average)
    adaptive.record(interview, answered=len(answered), average=average, chosen=chosen)


def _stopped(interview: Interview) -> bool:
    return interview.questions_status != "writing" or interview.status in {"completed", "cancelled"}


def _sources(db, interview: Interview):
    syllabus = db.get(Syllabus, interview.syllabus_id) if interview.syllabus_id else None
    resume = db.get(Resume, interview.resume_id) if interview.resume_id else None
    sources = [] if interview.question_source == "syllabus" else (
        db.query(ResearchSource)
        .filter(ResearchSource.job_role_id == interview.job_role_id, ResearchSource.user_id == interview.user_id)
        .all()
    )
    return syllabus, resume, sources


def write_rest(interview_id: str, pace: bool = True) -> None:
    """Write more of an interview's questions in the background, with its own session: block by block until
    ``AHEAD`` questions are waiting (``pace``; the next answer queues the next block), or all of them. When every
    question is written, the frame's closing question and the candidate's questions follow and it is marked ready.
    Study-material interviews are written at once: their questions come from a fixed set of excerpts."""
    db = SessionLocal()
    try:
        interview = db.get(Interview, interview_id)
        if not interview or interview.questions_status != "writing":
            return
        if panel.is_panel(interview):
            _write_panel(db, interview, pace)
            return
        pace = pace and interview.question_source != "syllabus"
        closing = ask = None
        try:
            # The frame's closing question and the candidate's questions come after the model's (an interview whose
            # starters have the opening question was created with the frame).
            _, closing, ask = frame(interview, interview.role)
            if not any(q.topic == levels.OPENING_TOPIC for q in interview.questions if not q.is_followup):
                closing = ask = None
            syllabus, resume, sources = _sources(db, interview)
            while True:
                db.refresh(interview)  # the candidate may have answered, finished or cancelled meanwhile
                if _stopped(interview):
                    break
                existing = [q for q in interview.questions if not q.is_followup]
                wanted = planned_count(interview) - len(existing) - (1 if closing else 0)
                if wanted <= 0:
                    break
                if pace and _ahead(interview) >= AHEAD:
                    return  # enough is waiting; the next answer queues the next block
                _aim(interview)
                n = min(wanted, CHUNK) if pace else wanted
                rows = build_questions(interview, interview.role, resume, syllabus, sources, count=n,
                                       exclude=[q.question_text for q in existing],
                                       start_index=max((q.order_index for q in interview.questions), default=-1) + 1,
                                       used_urls={q.source_url for q in existing if q.source_url})[:n]
                for row in rows:
                    db.add(row)
                db.commit()
                if len(rows) < n:
                    break  # nothing more to add (no model, and the bank has run out)
        except Exception:
            log.exception("Writing the remaining questions failed for interview %s", interview_id)
            db.rollback()
        db.refresh(interview)
        if not _stopped(interview):
            last = max((q.order_index for q in interview.questions), default=-1)
            for row in _rows(interview, [i for i in (closing, ask) if i], last + 1):
                db.add(row)
        interview.questions_status = "ready"
        db.commit()
    except Exception:
        log.exception("Could not save the remaining questions for interview %s", interview_id)
        db.rollback()
    finally:
        db.close()


def _write_panel(db, interview: Interview, pace: bool = True) -> None:
    """Write a panel's remaining questions block by block, saving each block as it is ready, until ``PANEL_AHEAD``
    questions are waiting (``pace``) or the panel is complete."""
    interview_id = interview.id
    finished = True
    try:
        syllabus, resume, sources = _sources(db, interview)
        blocks = panel_chunks(interview, interview.role, resume, syllabus, sources, list(interview.questions))
        while True:
            db.refresh(interview)  # the candidate may have answered, finished or cancelled meanwhile
            if _stopped(interview):
                break
            if pace and _ahead(interview) >= PANEL_AHEAD:
                finished = False
                break
            _aim(interview)
            rows = next(blocks, None)
            if rows is None:
                break
            for row in rows:
                db.add(row)
            db.commit()
    except Exception:
        log.exception("Writing the panel's questions failed for interview %s", interview_id)
        db.rollback()
        finished = True
    if not finished:
        return
    interview = db.get(Interview, interview_id)
    if interview is not None:
        interview.questions_status = "ready"
        db.commit()


def resume_unfinished() -> None:
    """At startup: finish interviews whose questions were still being written when the server stopped."""
    db = SessionLocal()
    try:
        ids = [row.id for row in db.query(Interview.id).filter(Interview.questions_status == "writing").all()]
    finally:
        db.close()
    for interview_id in ids:
        write_rest_later(interview_id)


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
            if local_busy("follow_up"):  # the candidate is waiting: do not queue behind background work
                return _model_follow_up(question, answer, category)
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
    if local_busy("follow_up"):
        return _template_follow_up(words, category, answer)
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


def cross_question(question: Question, answer: str, chain: list[tuple[str, str]], interview: Interview, role: JobRole,
                   depth: int) -> str | None:
    """A panel member's cross-question on the answer just given, or None when they would move on.

    ``chain``: the earlier (question, answer) pairs on the same main question, oldest first; ``depth``: 0 for an
    answer to a main question, 1 for an answer to the first cross-question. The member presses on a vague or wrong
    claim, a contradiction with something said earlier, a missing fact or example, or challenges the candidate's view.
    Without a model (or while the local model is busy) a main question gets the ordinary follow-up and a
    cross-question gets none.
    """
    category = question.category or interview.interview_type
    member = panel.member(role, question.panelist)
    if member is None or local_busy("follow_up"):
        return follow_up(question, answer, category) if depth == 0 else None
    exchange = "\n".join(f"Panel: {q}\nCandidate: {a[:1200]}" for q, a in chain)
    facts = f"Reported facts (current, from the news report the question came from): {question.source_excerpt[:800]}\n" \
        if question.source_excerpt else ""
    payload = complete_json(
        f"You are the {member.title} on {panel.board(role)}, interviewing a candidate for the post of {role.role_name}. "
        f"You ask about {member.focus}. Read the exchange and ask ONE short cross-question that a sharp panel member would "
        "ask next: press on a vague, weak or wrong claim, point out a contradiction with something the candidate said "
        "earlier, ask for the specific fact, figure, law or example they left out, or challenge their view with the "
        "strongest counter-argument. Refer to what the candidate actually said, in one or two sentences. Do not repeat a "
        "question already asked and do not give the answer. If the latest answer was complete, specific and correct and "
        "a real panel member would move on, return null. Return JSON {\"follow_up\": string or null}.",
        f"Main question: {chain[0][0] if chain else question.question_text}\n"
        f"Key points a strong answer covers: {question.reference_points or '(not given)'}\n{facts}"
        f"Exchange so far:\n{exchange + chr(10) if exchange else ''}Panel: {question.question_text}\n"
        f"Candidate (latest answer): {answer[:2000]}",
        task="follow_up", schema=FOLLOW_UP_SCHEMA,
    )
    if payload is None:  # no model answered
        return follow_up(question, answer, category) if depth == 0 else None
    text = re.sub(r"\s+", " ", str(payload.get("follow_up") or "")).strip()
    asked = [q for q, _ in chain] + [question.question_text]
    if len(text) <= 8 or any(_jaccard(text, q) > 0.7 for q in asked):
        return None
    return text[:400]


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
