"""CV-to-role analysis.

The match score is always *requirement coverage*: the share of the role's listed
requirements the CV demonstrates. Requirements are matched by keywords and, with the
embedding model, by meaning: a requirement counts when a CV line is semantically close
to it, and that line is shown verbatim as evidence.

The trained CV classifier (ResumeAtlas, 43 job categories) reports which job categories
the CV most resembles and, where the target role maps onto those categories, how strongly.

When an LLM is configured it adds qualitative findings, but every finding must quote the
CV verbatim and quotes that do not occur in the CV are discarded, so the analysis cannot
invent qualifications or experience.
"""
import re

from app.ml import models as ml
from app.models import JobRole, Resume
from app.services.documents import find_skills, loads
from app.services.llm import complete_json
from app.services.retrieval import quote_in_text, select_context

_STR_LIST = {"type": "array", "items": {"type": "string"}}
CV_SCHEMA = {
    "type": "object",
    "properties": {
        "findings": {"type": "array", "items": {"type": "object", "properties": {
            "text": {"type": "string"}, "evidence": {"type": "string"},
            "category": {"type": "string", "enum": ["qualification", "skill", "experience", "strength"]}},
            "required": ["text", "evidence", "category"]}},
        "matched_requirements": {"type": "array", "items": {"type": "object", "properties": {
            "requirement": {"type": "string"}, "evidence": {"type": "string"}}, "required": ["requirement", "evidence"]}},
        "improvement_areas": _STR_LIST, "suggestions": _STR_LIST,
    },
    "required": ["findings", "matched_requirements", "improvement_areas", "suggestions"],
}

CATEGORIES = ("qualification", "skill", "experience", "strength")
# Cosine similarity between "experience with <requirement>" and a CV line for the line to count as
# evidence. Calibrated on examples: related pairs scored 0.33+, unrelated ones up to about 0.22.
SEMANTIC_MATCH = 0.3

# App roles -> ResumeAtlas categories the classifier was trained on. Government roles have
# no counterpart in that dataset, so no fit is claimed for them.
ROLE_CATEGORIES = {
    "Software Engineer": ["Java Developer", "Python Developer", "DotNet Developer", "Information Technology", "Testing", "DevOps"],
    "Backend Developer": ["Java Developer", "Python Developer", "DotNet Developer", "SQL Developer", "DevOps"],
    "Frontend Developer": ["React Developer", "Web Designing"],
    "Web Developer": ["React Developer", "Web Designing", "Java Developer", "Python Developer", "DotNet Developer"],
    "Data Analyst": ["Data Science", "Business Analyst", "SQL Developer", "ETL Developer"],
    "Database Administrator": ["Database", "SQL Developer", "ETL Developer"],
    "Programmer": ["Java Developer", "Python Developer", "DotNet Developer", "SAP Developer"],
    "Computer Science Graduate (General)": ["Information Technology", "Java Developer", "Python Developer", "Data Science",
                                            "Testing", "Network Security Engineer", "DevOps"],
    "Product Manager": ["Management", "PMO", "Business Analyst", "Operations Manager"],
    "Customer Success": ["BPO", "Sales", "Consultant"],
}


def cv_lines(text: str) -> list[str]:
    """Candidate evidence lines: real lines/sentences of the CV, long enough to mean something."""
    parts = re.split(r"\n|(?<=[.!?])\s+|\s[•|]\s", text or "")
    return list(dict.fromkeys(p.strip(" -•\t") for p in parts if 3 <= len(p.split()) <= 60))[:400]


def supports(claim: str, evidence: str, term: str = "") -> bool:
    """Whether a quoted CV line actually supports a claim, not merely exists in the CV.

    The language model can pair a true quote with an unrelated claim (e.g. "caching experience"
    backed by a Docker line). A claim is kept if its key term occurs in the line, or the embedding
    model finds the claim and the line close in meaning. Without the embedding model only the term
    check applies, and claims without a term are kept as before.
    """
    low = evidence.lower()
    if term and term.lower() in low:
        return True
    sims = ml.similarity([claim], [evidence])
    if sims is None:
        return not term
    return float(sims[0][0]) >= SEMANTIC_MATCH


def role_fit(text: str, role: JobRole) -> dict:
    predicted = ml.classify_cv(text, top=43)
    if not predicted:
        return {}
    mapped = ROLE_CATEGORIES.get(role.role_name, [])
    fit = round(sum(p["probability"] for p in predicted if p["category"] in mapped), 3) if mapped else None
    return {"categories": predicted[:3], "role_categories": mapped, "fit": fit}


def _model_analysis(resume: Resume, role: JobRole, rules: dict) -> dict | None:
    """Semantic requirement matching with verbatim evidence lines (embedding model)."""
    text = resume.extracted_text or ""
    if not ml.status()["embedding_model"]:
        return None
    lines = cv_lines(text)
    unmatched = [r for r in requirements_of(role) if r not in rules["matched"]]
    found = ml.semantic_matches([f"experience with {r}" for r in unmatched], lines, threshold=SEMANTIC_MATCH) if unmatched else {}
    matches = {r: found[f"experience with {r}"] for r in unmatched if f"experience with {r}" in found}
    matched = rules["matched"] | set(matches)
    evidence = [{"text": f"Shows {req}", "evidence": line[:300], "category": "skill"} for req, (line, _) in matches.items()]
    # Keyword matches get the CV line that contains the keyword as evidence too.
    for finding in rules["strengths"]:
        if finding["category"] == "skill" and not finding["evidence"]:
            keyword = finding["text"].removeprefix("Shows ").lower()
            finding = {**finding, "evidence": next((line[:300] for line in lines if keyword in line.lower()), "")}
        evidence.append(finding)
    missing = [r for r in requirements_of(role) if r not in matched]
    improvements = [i for i in rules["improvement_areas"] if not i.startswith("Missing or underrepresented skills")]
    if missing:
        improvements.insert(0, "Missing or underrepresented skills: " + ", ".join(missing[:8]))
    return {**rules, "matched": matched, "strengths": evidence, "missing_skills": missing,
            "improvement_areas": improvements, "method": "model"}


def requirements_of(role: JobRole) -> list[str]:
    return [s.strip() for s in re.split(r"[,;/]", role.requirements or "") if s.strip()]


def _rule_matches(text: str, skills: list[str], required: list[str]) -> set[str]:
    low = text.lower()
    skill_norm = [s.lower() for s in skills]
    return {
        req for req in required
        if req.lower() in low or any(req.lower() in s or s in req.lower() for s in skill_norm)
    }


def _section_findings(sections: dict) -> list[dict]:
    """Rule-based findings quote the first lines of detected CV sections, so they are evidence-backed too."""
    findings = []
    for key, category in (("education", "qualification"), ("qualifications", "qualification"), ("experience", "experience"), ("projects", "experience")):
        for line in (sections.get(key) or "").splitlines()[:2]:
            line = line.strip()
            if len(line) >= 12:
                findings.append({"text": f"{key.title()} listed", "evidence": line[:200], "category": category})
    return findings


def _rule_analysis(resume: Resume, role: JobRole) -> dict:
    sections = loads(resume.sections_json, {})
    text = resume.extracted_text or ""
    skills = find_skills(text)
    required = requirements_of(role)
    matched = _rule_matches(text, skills, required)
    missing = [r for r in required if r not in matched]
    strengths = [{"text": f"Shows {req}", "evidence": "", "category": "skill"} for req in required if req in matched]
    strengths += _section_findings(sections)
    improvements, suggestions = [], []
    if missing:
        improvements.append("Missing or underrepresented skills: " + ", ".join(missing[:8]))
        suggestions.append(f"Add evidence for {', '.join(missing[:4])} with a project or measurable result.")
    if len(text) < 400:
        improvements.append("The CV text is short, so descriptions may be too thin.")
        suggestions.append("Expand each role with one outcome, using a number where you can.")
    for key, label in (("education", "Education"), ("skills", "Skills"), ("experience", "Experience"), ("projects", "Projects")):
        if not sections.get(key):
            improvements.append(f"The {label.lower()} section was not detected.")
            suggestions.append(f"Add a clear {label} heading so the section is easy to scan.")
    if not suggestions:
        suggestions.append("Keep quantifying outcomes so the CV stays specific to the target role.")
    return {
        "matched": matched,
        "strengths": strengths,
        "improvement_areas": improvements,
        "missing_skills": missing,
        "suggestions": suggestions[:6],
        "skills": skills,
        "method": "rules",
    }


def _ai_analysis(resume: Resume, role: JobRole, rules: dict) -> dict | None:
    text = resume.extracted_text or ""
    required = requirements_of(role)
    cv_context = select_context(text, f"{role.role_name} {role.requirements}", budget=6000, k=8)
    payload = complete_json(
        "You review a candidate's CV against a job role for an interview-practice tool. "
        "Use ONLY the CV text provided. Never invent qualifications, employers, dates, or skills. "
        "Every finding must include an 'evidence' field that is an exact, contiguous quote (5-25 words) copied from the CV. "
        "Return JSON: {"
        "\"findings\": [{\"text\": short finding, \"evidence\": exact CV quote, \"category\": one of qualification|skill|experience|strength}], "
        "\"matched_requirements\": [{\"requirement\": copied from the requirement list, \"evidence\": exact CV quote}], "
        "\"improvement_areas\": [string], \"suggestions\": [string]}. "
        "Improvement areas and suggestions must be about how the CV presents itself, not about the person.",
        f"Role: {role.role_name}\nRole description: {role.description}\nRequirement list: {'; '.join(required)}\n\nCV text:\n{cv_context}", task="cv_analysis", schema=CV_SCHEMA,
    )
    if not payload:
        return None
    findings = []
    for item in payload.get("findings") or []:
        if not isinstance(item, dict):
            continue
        evidence = str(item.get("evidence") or "")
        finding = str(item.get("text") or "").strip()[:240]
        category = item.get("category") if item.get("category") in CATEGORIES else "strength"
        if finding and quote_in_text(evidence, text) and supports(finding, evidence):
            findings.append({"text": finding, "evidence": evidence.strip()[:300], "category": category})
    required_lookup = {r.lower(): r for r in required}
    ai_matched = set()
    for item in payload.get("matched_requirements") or []:
        if not isinstance(item, dict):
            continue
        requirement = required_lookup.get(str(item.get("requirement") or "").strip().lower())
        evidence = str(item.get("evidence") or "")
        if requirement and quote_in_text(evidence, text) and supports(f"experience with {requirement}", evidence, requirement):
            ai_matched.add(requirement)
    if not findings and not ai_matched:
        return None  # nothing survived validation: fall back rather than show unsupported output
    matched = rules["matched"] | ai_matched
    clean_list = lambda key: [str(x).strip()[:300] for x in (payload.get(key) or []) if isinstance(x, str) and x.strip()][:6]
    return {
        **rules,
        "matched": matched,
        "strengths": findings,
        "missing_skills": [r for r in required if r not in matched],
        "improvement_areas": clean_list("improvement_areas") or rules["improvement_areas"],
        "suggestions": clean_list("suggestions") or rules["suggestions"],
        "method": "ai",
    }


def analyze(resume: Resume, role: JobRole, professional_summary: str = "", profile_links: str = "", opted_in: bool = False) -> dict:
    from app.services import progress

    progress.step("Reading your CV and matching requirements")
    rules = _rule_analysis(resume, role)
    progress.step("Recognising skills with the trained models")
    base = _model_analysis(resume, role, rules) or rules
    progress.step("Writing findings and checking each one against your CV")
    result = _ai_analysis(resume, role, base) or base
    progress.step("Estimating fit with the role")
    result["role_fit"] = role_fit(resume.extracted_text or "", role)
    required = requirements_of(role)
    result["match_score"] = round(100 * len(result["matched"]) / len(required), 1) if required else 0
    result["matched_requirements"] = [r for r in required if r in result["matched"]]
    result["profile_findings"] = _profile_findings(result["skills"], role, professional_summary, profile_links) if opted_in else []
    return result


def _profile_findings(skills: list[str], role: JobRole, professional_summary: str, profile_links: str) -> list[str]:
    blob = f"{professional_summary}\n{profile_links}".strip()
    if len(blob) < 40:
        return ["Professional profile text is too short for a reliable consistency check. This result has low confidence."]
    findings = []
    overlap = [s for s in skills if s.lower() in blob.lower()]
    if skills and len(overlap) < max(1, len(skills) // 3):
        findings.append("Skills on the CV are not reflected in the profile text you provided.")
    else:
        findings.append("The profile text is broadly consistent with skills extracted from the CV.")
    if role.role_name.lower() not in blob.lower():
        findings.append(f"The profile does not mention the target role ({role.role_name}). Consider stating the target pathway explicitly.")
    findings.append("This review uses only the text you provided. It is not a judgment of personality or character.")
    return findings
