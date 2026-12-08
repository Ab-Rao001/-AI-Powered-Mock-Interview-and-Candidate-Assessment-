"""CV-to-role analysis.

The match score is always *requirement coverage*: the share of the role's listed
requirements the CV demonstrates. It is reproducible and explainable. When an LLM is
configured it adds qualitative findings, but every finding must quote the CV verbatim
and quotes that do not occur in the CV are discarded, so the analysis cannot invent
qualifications or experience.
"""
import re

from app.models import JobRole, Resume
from app.services.documents import find_skills, loads
from app.services.llm import complete_json
from app.services.retrieval import quote_in_text, select_context

CATEGORIES = ("qualification", "skill", "experience", "strength")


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
        f"Role: {role.role_name}\nRole description: {role.description}\nRequirement list: {'; '.join(required)}\n\nCV text:\n{cv_context}",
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
        if finding and quote_in_text(evidence, text):
            findings.append({"text": finding, "evidence": evidence.strip()[:300], "category": category})
    required_lookup = {r.lower(): r for r in required}
    ai_matched = set()
    for item in payload.get("matched_requirements") or []:
        if not isinstance(item, dict):
            continue
        requirement = required_lookup.get(str(item.get("requirement") or "").strip().lower())
        if requirement and quote_in_text(str(item.get("evidence") or ""), text):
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
    rules = _rule_analysis(resume, role)
    result = _ai_analysis(resume, role, rules) or rules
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
