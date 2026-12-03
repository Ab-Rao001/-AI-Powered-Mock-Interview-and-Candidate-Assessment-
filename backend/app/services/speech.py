import re

FILLERS = ("um", "uh", "erm", "like", "you know", "sort of", "kind of", "basically", "actually")


def analyze_speech(answer: str, duration_seconds: int) -> dict:
    words = re.findall(r"[A-Za-z']+", answer)
    count = len(words)
    low = answer.lower()
    found = []
    for filler in FILLERS:
        n = len(re.findall(rf"\b{re.escape(filler)}\b", low))
        if n:
            found.extend([filler] * n)
    wpm = 0.0
    if duration_seconds and duration_seconds > 0 and count:
        wpm = round(count / (duration_seconds / 60), 1)
    elif count:
        wpm = 0.0
    if wpm == 0:
        pace = "Pace was not measured because no speaking duration was provided. The transcript was still reviewed."
    elif wpm < 110:
        pace = f"Speaking pace is slow at about {wpm} words per minute. A slightly quicker pace can sound more confident."
    elif wpm > 170:
        pace = f"Speaking pace is fast at about {wpm} words per minute. Short pauses between points would help."
    else:
        pace = f"Speaking pace is comfortable at about {wpm} words per minute."
    filler_note = (
        f"Filler words noticed: {', '.join(sorted(set(found)))} ({len(found)} total)."
        if found
        else "Few or no common filler words were found in the transcript."
    )
    long_sentences = [s for s in re.split(r"[.!?]", answer) if len(s.split()) > 35]
    clarity = (
        "Some sentences are very long, which makes the answer harder to follow."
        if long_sentences
        else "Sentences are short enough to follow."
    )
    pauses = "Pause timing needs an audio recording. This check uses the transcript and the duration you submitted."
    return {
        "words_per_minute": wpm,
        "filler_count": len(found),
        "filler_words": ", ".join(found),
        "clarity_feedback": clarity,
        "pace_feedback": pace,
        "pause_observations": pauses,
        "filler_word_observations": filler_note,
    }
