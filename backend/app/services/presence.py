"""Camera coaching: feedback from what the candidate's browser measured during an answer (frontend/src/lib/presence.js).

The numbers describe what a panel would see: whether the candidate stayed in frame and faced the camera, looked down
(as if reading), sat upright, used their hands, touched their face, smiled or frowned. They are coaching notes, kept out
of the answer's score. Expressions describe the face only: no emotion, confidence or personality is inferred, because a
face does not show those reliably and such inferences are unfair across people.

The thresholds are hand-set guides, not learned from data; the wording says what was seen, not what it means.
"""
from __future__ import annotations

# gesturing: the share of the time the hands were in view that they moved (None when they were rarely in view).
FIELDS = ("face_visible", "other_person", "eye_contact", "looking_down", "head_movement", "upright", "gesturing",
          "face_touches", "smiling", "brow_tension")

IN_FRAME, OTHER_PERSON = 0.8, 0.05
GOOD_EYE_CONTACT, LOW_EYE_CONTACT = 0.6, 0.4
LOOKING_DOWN = 0.25
RESTLESS_HEAD = 30.0       # degrees per second, averaged
UPRIGHT = 0.6
STILL_HANDS, BUSY_HANDS = 0.05, 0.6
FACE_TOUCHES = 2
SMILE, TENSE_BROW = 0.05, 0.4


def _pct(value: float) -> str:
    return f"{round(value * 100)}%"


def notes(m: dict) -> list[str]:
    """Coaching notes, most important first. ``m`` holds the measured fields (missing ones are skipped)."""
    out: list[str] = []
    get = m.get
    if get("other_person") is not None and get("other_person") > OTHER_PERSON:
        out.append(f"Another face was in view for {_pct(get('other_person'))} of the answer. In a real interview, sit alone.")
    if get("face_visible") is not None and get("face_visible") < IN_FRAME:
        out.append(f"Your face was out of the frame for {_pct(1 - get('face_visible'))} of the answer: keep your head and "
                   "shoulders in view.")
    eye = get("eye_contact")
    if eye is not None:
        if eye >= GOOD_EYE_CONTACT:
            out.append(f"You faced the camera {_pct(eye)} of the time: good eye contact.")
        elif eye >= LOW_EYE_CONTACT:
            out.append(f"You faced the camera {_pct(eye)} of the time. Look at the lens more, especially while making "
                       "your main point.")
        else:
            out.append(f"You faced the camera only {_pct(eye)} of the time. Panels read steady eye contact as confidence: "
                       "look at the lens while you speak.")
    if get("looking_down") is not None and get("looking_down") > LOOKING_DOWN:
        out.append(f"You looked down for {_pct(get('looking_down'))} of the answer, which can look like reading notes.")
    if get("head_movement") is not None and get("head_movement") > RESTLESS_HEAD:
        out.append("Your head moved a lot. Keep it steadier; a nod to stress a point is enough.")
    if get("upright") is not None and get("upright") < UPRIGHT:
        out.append(f"You sat upright {_pct(get('upright'))} of the time: sit straight with level shoulders.")
    gest = get("gesturing")
    if gest is not None:
        if gest < STILL_HANDS:
            out.append("Your hands stayed still while they were in view. A few natural gestures help explain a point.")
        elif gest > BUSY_HANDS:
            out.append("Your hands moved almost all the time. Use gestures for emphasis and rest your hands in between.")
    if (get("face_touches") or 0) >= FACE_TOUCHES:
        out.append(f"You touched your face {get('face_touches')} times. Keep your hands away from your face.")
    if get("smiling") is not None and get("smiling") < SMILE:
        out.append("You rarely smiled. A brief smile when greeting the panel and closing an answer comes across well.")
    if get("brow_tension") is not None and get("brow_tension") > TENSE_BROW:
        out.append(f"Your brow was lowered for {_pct(get('brow_tension'))} of the answer. Relax your face between points.")
    return out


def feedback(m: dict) -> str:
    return " ".join(notes(m))


def summary(rows: list) -> dict | None:
    """The interview's presence, weighted by how long each answer was watched; None without camera data."""
    rows = [r for r in rows if r is not None and (r.seconds or 0) > 0]
    if not rows:
        return None
    total = sum(r.seconds for r in rows)
    out: dict = {"answers": len(rows), "seconds": round(total, 1)}
    for field in FIELDS:
        if field == "face_touches":
            out[field] = sum(r.face_touches or 0 for r in rows)
            continue
        measured = [(getattr(r, field), r.seconds) for r in rows if getattr(r, field) is not None]
        weight = sum(s for _, s in measured)
        out[field] = round(sum(v * s for v, s in measured) / weight, 3) if weight else None
    tips = notes({**out, "face_touches": out["face_touches"] if out["face_touches"] >= FACE_TOUCHES * len(rows) else 0})
    out["feedback"] = tips
    return out
