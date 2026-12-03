import json
import re
from pathlib import Path

import fitz
from fastapi import UploadFile
from docx import Document

from app.config import settings


ALLOWED = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain",
}


def extension_ok(filename: str, allow_txt: bool) -> bool:
    ext = Path(filename).suffix.lower()
    if ext in {".pdf", ".docx"}:
        return True
    return allow_txt and ext == ".txt"


def extract_text(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".pdf":
        doc = fitz.open(path)
        try:
            parts = [page.get_text() or "" for page in doc]
        finally:
            doc.close()
        return "\n".join(parts).strip()
    if ext == ".docx":
        document = Document(str(path))
        return "\n".join(p.text for p in document.paragraphs).strip()
    if ext == ".txt":
        return path.read_text(encoding="utf-8", errors="ignore").strip()
    raise ValueError("Unsupported file format")


SECTION_HINTS = {
    "education": ("education", "academic", "university", "degree"),
    "skills": ("skill", "technical skills", "technologies"),
    "experience": ("experience", "employment", "work history", "internship"),
    "projects": ("project",),
    "qualifications": ("certification", "qualification", "certificate"),
}


def split_sections(text: str) -> dict:
    lines = [ln.strip() for ln in text.splitlines()]
    sections = {k: [] for k in SECTION_HINTS}
    current = "experience"
    for line in lines:
        if not line:
            continue
        low = line.lower()
        matched = None
        if len(line) < 40:
            for key, hints in SECTION_HINTS.items():
                if any(h in low for h in hints):
                    matched = key
                    break
        if matched:
            current = matched
            continue
        sections[current].append(line)
    return {k: "\n".join(v).strip() for k, v in sections.items()}


SKILL_LEXICON = [
    "python", "javascript", "typescript", "react", "node.js", "node", "sql", "postgresql",
    "mysql", "mongodb", "html", "css", "git", "docker", "fastapi", "django", "flask",
    "java", "c++", "excel", "statistics", "figma", "rest", "aws", "testing", "communication",
    "leadership", "pandas", "machine learning", "opencv", "flutter",
]


def find_skills(text: str) -> list[str]:
    low = text.lower()
    found = []
    for skill in SKILL_LEXICON:
        if re.search(rf"\b{re.escape(skill)}\b", low):
            label = "Node.js" if skill == "node" else skill.title() if skill not in {"sql", "html", "css", "aws", "git"} else skill.upper()
            if skill == "node.js":
                label = "Node.js"
            if skill == "postgresql":
                label = "PostgreSQL"
            if skill == "javascript":
                label = "JavaScript"
            if skill == "typescript":
                label = "TypeScript"
            if label not in found:
                found.append(label)
    return found


def topics_from_text(text: str) -> list[str]:
    topics = []
    for line in text.splitlines():
        clean = line.strip(" -\t•*")
        if 4 <= len(clean) <= 80 and (clean.isupper() or clean.endswith(":") or clean.istitle()):
            topic = clean.rstrip(":").strip()
            if topic and topic not in topics:
                topics.append(topic)
        if len(topics) >= 24:
            break
    if not topics:
        words = re.findall(r"[A-Za-z][A-Za-z \-]{3,40}", text)
        for chunk in words[:8]:
            topic = " ".join(chunk.split()[:6])
            if topic not in topics:
                topics.append(topic)
    return topics[:24]


def save_upload(folder: Path, filename: str, data: bytes) -> Path:
    if len(data) > settings.max_upload_bytes:
        raise ValueError("File is larger than 10 MB")
    if len(data) == 0:
        raise ValueError("The file is empty")
    folder.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", Path(filename).name)
    path = folder / f"{__import__('uuid').uuid4().hex}_{safe}"
    path.write_bytes(data)
    return path


class UploadTooLarge(ValueError):
    pass


async def read_upload(file: UploadFile) -> bytes:
    data = await file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise UploadTooLarge("File is larger than 10 MB")
    return data


def dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def loads(value, default):
    if not value:
        return default
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return default
