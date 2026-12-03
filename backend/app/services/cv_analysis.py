import re

from app.models import JobRole, Resume
from app.services.documents import find_skills, loads


def analyze(resume: Resume, role: JobRole, professional_summary: str = "", profile_links: str = "", opted_in: bool = False) -> dict:
    sections = loads(resume.sections_json, {})
    text = resume.extracted_text or ""
    skills = find_skills(text)
    required = [s.strip() for s in re.split(r"[,;/]", role.requirements or "") if s.strip()]
    required_norm = [s.lower() for s in required]
    skill_norm = [s.lower() for s in skills]
    matched = []
    missing = []
    for req, raw in zip(required_norm, required):
        if any(req in s or s in req for s in skill_norm) or req in text.lower():
            matched.append(raw)
        else:
            missing.append(raw)
    score = round(100 * len(matched) / len(required), 1) if required else 0
    strengths = matched[:8] or skills[:6]
    if sections.get("experience"):
        strengths = strengths or ["Relevant experience section is present"]
    improvements = []
    suggestions = []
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
    profile_findings = []
    if opted_in:
        blob = f"{professional_summary}\n{profile_links}".strip()
        if len(blob) < 40:
            profile_findings.append("Professional profile text is too short for a reliable consistency check. This result has low confidence.")
        else:
            overlap = [s for s in skills if s.lower() in blob.lower()]
            if skills and len(overlap) < max(1, len(skills) // 3):
                profile_findings.append("Skills on the CV are not reflected in the profile text you provided.")
            else:
                profile_findings.append("The profile text is broadly consistent with skills extracted from the CV.")
            if role.role_name.lower() not in blob.lower():
                profile_findings.append(f"The profile does not mention the target role ({role.role_name}). Consider stating the target pathway explicitly.")
            profile_findings.append("This review uses only the text you provided. It is not a judgment of personality or character.")
    return {
        "match_score": score,
        "strengths": strengths,
        "improvement_areas": improvements,
        "missing_skills": missing,
        "suggestions": suggestions[:6],
        "skills": skills,
        "profile_findings": profile_findings,
    }
