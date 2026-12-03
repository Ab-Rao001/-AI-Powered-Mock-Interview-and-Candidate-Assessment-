import json
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

from app.config import settings


def write_report_pdf(report_id: str, payload: dict) -> str:
    folder = settings.STORAGE_DIR if hasattr(settings, "STORAGE_DIR") else None
    from app.config import STORAGE_DIR

    path = STORAGE_DIR / "reports" / f"{report_id}.pdf"
    path.parent.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(path), pagesize=A4)
    width, height = A4
    y = height - 20 * mm
    c.setFont("Helvetica-Bold", 16)
    c.drawString(20 * mm, y, "InterviewAI practice report")
    y -= 8 * mm
    c.setFont("Helvetica", 9)
    c.drawString(20 * mm, y, "Practice guidance only. This is not a hiring decision or a psychological assessment.")
    y -= 10 * mm
    lines = [
        f"Role: {payload.get('role', '')}",
        f"Type: {payload.get('interview_type', '')} · Difficulty: {payload.get('difficulty', '')}",
        f"Overall score: {payload.get('overall_score', '')} / 100",
        f"Completed: {payload.get('completed_at', '')}",
        "",
        "Summary",
        payload.get("feedback", ""),
        "",
        "Criterion scores",
    ]
    for detail in payload.get("details", []):
        lines.append(f"- {detail['criterion']}: {detail['score']} — {detail['comments']}")
    if payload.get("delivery_note"):
        lines.extend(["", "Delivery indicators", payload["delivery_note"]])
        if payload.get("confidence_level") is not None:
            lines.append(
                f"Confidence {payload.get('confidence_level')} · Nervousness {payload.get('nervousness_level')} · Engagement {payload.get('engagement_level')}"
            )
    lines.extend(["", "Answers"])
    for item in payload.get("answers", []):
        lines.append(f"Q. {item['question']}")
        lines.append(f"Answer: {item['answer'][:500]}")
        lines.append(f"Feedback: {item.get('comments', '')}")
        lines.append("")
    for raw in lines:
        for piece in _wrap(raw, 95):
            if y < 20 * mm:
                c.showPage()
                c.setFont("Helvetica", 10)
                y = height - 20 * mm
            c.setFont("Helvetica", 10)
            c.drawString(20 * mm, y, piece)
            y -= 5 * mm
    c.save()
    return str(path)


def _wrap(text: str, width: int) -> list[str]:
    words = (text or "").split()
    if not words:
        return [""]
    lines = []
    current = ""
    for word in words:
        trial = (current + " " + word).strip()
        if len(trial) > width:
            lines.append(current)
            current = word
        else:
            current = trial
    if current:
        lines.append(current)
    return lines
