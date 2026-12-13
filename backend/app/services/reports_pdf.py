from textwrap import wrap

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

from app.config import STORAGE_DIR

LEFT = 20 * mm
LINE = 5 * mm


def _latin(text) -> str:
    # The built-in Helvetica font only covers Latin-1; replace anything else instead of drawing boxes.
    return str(text or "").replace("—", "-").replace("–", "-").replace("’", "'").replace("“", '"').replace("”", '"').encode("latin-1", "replace").decode("latin-1")


class _Writer:
    def __init__(self, path):
        self.c = canvas.Canvas(str(path), pagesize=A4)
        self.width, self.height = A4
        self.y = self.height - 20 * mm

    def line(self, text="", font="Helvetica", size=10, width=95):
        for piece in wrap(_latin(text), width) or [""]:
            if self.y < 20 * mm:
                self.c.showPage()
                self.y = self.height - 20 * mm
            self.c.setFont(font, size)
            self.c.drawString(LEFT, self.y, piece)
            self.y -= LINE if size <= 10 else LINE + 2

    def heading(self, text):
        self.y -= 2 * mm
        self.line(text, "Helvetica-Bold", 12)

    def save(self):
        self.c.save()


def write_report_pdf(report_id: str, payload: dict) -> str:
    path = STORAGE_DIR / "reports" / f"{report_id}.pdf"
    path.parent.mkdir(parents=True, exist_ok=True)
    w = _Writer(path)
    w.line("InterviewAI practice report", "Helvetica-Bold", 16)
    w.line(payload.get("disclaimer") or "Practice guidance only. This is not a hiring decision or a psychological assessment.", size=8, width=120)
    w.line()
    w.line(f"Role: {payload.get('role', '')}")
    w.line(f"Interview: {payload.get('interview_type', '')} - Difficulty: {payload.get('difficulty', '')}")
    w.line(f"Completed: {str(payload.get('completed_at', ''))[:16].replace('T', ' ')} UTC")
    band = f" ({payload['overall_band']})" if payload.get("overall_band") else ""
    w.line(f"Overall score: {payload.get('overall_score', '')} / 100{band}", "Helvetica-Bold", 11)
    if payload.get("scoring_method"):
        w.line(payload["scoring_method"].get("label", ""), size=9)
    w.heading("Summary")
    summary = payload.get("summary") or {}
    if summary.get("text"):
        w.line(summary["text"])
        w.line(f"Summary written by the local language model ({summary.get('model', '').removeprefix('ollama:')}) from the scores below.", size=8)
    w.line(payload.get("feedback", ""))
    w.heading("Criterion scores")
    for detail in payload.get("details", []):
        w.line(f"- {detail['criterion']}: {detail['score']} - {detail.get('comments', '')}")
    if payload.get("strengths"):
        w.heading("Strengths")
        w.line(", ".join(payload["strengths"]))
    if payload.get("improvements"):
        w.heading("Areas for improvement")
        for item in payload["improvements"]:
            w.line(f"- {item['criterion']}: {item['tip']}")
    if payload.get("recommendations"):
        w.heading("Preparation recommendations")
        for item in payload["recommendations"]:
            w.line(f"- {item['title']}: {item['detail']}")
    asked = payload.get("candidate_questions")
    if asked:
        w.heading("Your questions for the interviewer (coaching, not scored)")
        w.line(f"You asked: {asked['answer'][:600]}")
        for note in asked.get("notes") or []:
            w.line(f"- {note}")
    check = payload.get("level_check")
    if check:
        w.heading(f"What your level calls for ({check['level']})")
        w.line(f"A strong answer at this level shows {check['expect']}. Coaching from the words used: not part of the score.")
        for c in check["checks"]:
            w.line(f"- {c['sign']}: {c['answers']} of {c['of']} answers." + (f" {c['tip']}" if c.get("tip") else ""))
    if payload.get("adaptive"):
        w.heading("How the interview adapted")
        for line in payload["adaptive"]:
            w.line(f"- {line}")
    presence = payload.get("presence")
    if presence:
        w.heading("Delivery & presence (camera coaching, not part of the score)")
        pct = lambda v: "-" if v is None else f"{round(v * 100)}%"  # noqa: E731
        w.line(f"Watched {presence['answers']} answer(s), {round(presence['seconds'])} s. Facing the camera: "
               f"{pct(presence.get('eye_contact'))}. Sitting upright: {pct(presence.get('upright'))}. "
               f"Hands moving: {pct(presence.get('gesturing'))}. Face touches: {presence.get('face_touches', 0)}.", size=9)
        for tip in presence.get("feedback") or []:
            w.line(f"- {tip}")
        w.line("Measured in your browser; no video was recorded. Expressions describe the face, not feelings.", size=8)
    w.heading("Answers")
    for item in payload.get("answers", []):
        w.line(f"Q. {item['question']}", "Helvetica-Bold", 10)
        w.line(f"Your answer: {item['answer'][:700]}")
        if item.get("average") is not None:
            w.line(f"Answer score: {item['average']} ({'AI rubric' if item.get('method') == 'ai' else 'rule-based estimate'})", size=9)
        if item.get("comments"):
            w.line(f"Feedback: {item['comments']}")
        if item.get("level_tip"):
            w.line(f"At your level: {item['level_tip']}")
        if item.get("source_title"):
            w.line(f"Reference: {item['source_title']} {item.get('source_url') or ''}", size=9)
        w.line()
    w.save()
    return str(path)
