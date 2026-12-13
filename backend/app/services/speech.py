import re

FILLERS = ("um", "uh", "erm", "like", "you know", "sort of", "kind of", "basically", "actually")


# Voice measurements come from the browser (frontend/src/lib/liveRecorder.js) with the microphone's automatic gain
# control off. Hand-set guides, not learned: microphones differ, so the wording speaks of how the answer sounded on
# this microphone. Speech at an ordinary distance from a laptop microphone sits around -35 to -15 dBFS; a pitch that
# moves less than about 1.5 semitones (standard deviation) is heard as flat.
QUIET_DB, LOUD_DB = -40.0, -10.0
FLAT_SEMITONES, LIVELY_SEMITONES = 1.5, 3.0


def voice_note(volume_db: float | None, pitch_variation: float | None) -> str:
    notes = []
    if volume_db is not None:
        if volume_db < QUIET_DB:
            notes.append("Your voice was quiet on this microphone: sit a little closer or speak up so every word carries.")
        elif volume_db > LOUD_DB:
            notes.append("Your voice was very loud on this microphone and may have distorted: sit a little further back.")
        else:
            notes.append("Your voice was at a clear, steady volume.")
    if pitch_variation is not None:
        if pitch_variation < FLAT_SEMITONES:
            notes.append("Your tone stayed fairly flat. Lift your voice on the key point of each answer so it stands out.")
        elif pitch_variation < LIVELY_SEMITONES:
            notes.append("Your tone varied naturally, which keeps the panel listening.")
        else:
            notes.append("Your tone was lively and expressive.")
    return " ".join(notes)


def analyze_speech(answer: str, duration_seconds: int, pauses: list[float] | None = None, speaking_seconds: float = 0,
                   volume_db: float | None = None, pitch_variation: float | None = None) -> dict:
    words = re.findall(r"[A-Za-z']+", answer)
    count = len(words)
    low = answer.lower()
    found = []
    for filler in FILLERS:
        n = len(re.findall(rf"\b{re.escape(filler)}\b", low))
        if n:
            found.extend([filler] * n)
    wpm = 0.0
    if speaking_seconds and count:  # measured from the recording (Whisper word timestamps)
        wpm = round(count / (speaking_seconds / 60), 1)
    elif duration_seconds and duration_seconds > 0 and count:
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
    if pauses is None:
        pause_note = "Pause timing needs an audio recording. This check uses the transcript and the duration you submitted."
    else:
        long_pauses = [p for p in pauses if p >= 2.0]
        if long_pauses:
            pause_note = (f"{len(long_pauses)} long pause(s) of 2 seconds or more (longest {max(long_pauses):.1f} s). "
                          "A short pause to think is fine; plan the next point before you start it.")
        elif pauses:
            pause_note = f"{len(pauses)} short pause(s) between phrases and no long silences: a steady delivery."
        else:
            pause_note = "No noticeable pauses were measured in the recording."
    return {
        "words_per_minute": wpm,
        "filler_count": len(found),
        "filler_words": ", ".join(found),
        "clarity_feedback": clarity,
        "pace_feedback": pace,
        "pause_observations": pause_note,
        "filler_word_observations": filler_note,
        "volume_db": volume_db,
        "pitch_variation": pitch_variation,
        "voice_feedback": voice_note(volume_db, pitch_variation),
    }
