"""Deterministic, text-only voice context classification."""

import re


MAX_VOICE_TEXT_LENGTH = 5000


class VoiceTextValidationError(ValueError):
    """Raised when submitted transcript text is missing or too long."""


_SIGNAL_PATTERNS = {
    "technical": (
        r"\b(?:python|javascript|typescript|programming|coding|code|debugging|debug|"
        r"software|api|algorithm|machine learning|svm|dataset|data set|mathematics|"
        r"calculus|game engine|game engines)\b",
    ),
    "academic": (
        r"\b(?:study|studying|studied|exam|assignment|coursework|homework|lecture|"
        r"college|class|semester|thesis)\b",
    ),
    "task": (
        r"\b(?:debug|debugging|build|building|implement|implementing|solve|solving|"
        r"research|researching|write documentation|prepare|preparing|working on)\b",
    ),
    "project": (r"\b(?:project|repository|codebase|report|lab work)\b",),
    "learning": (
        r"\b(?:tutorial|documentation|learn|learning|research|researching|practice)\b",
    ),
    "social": (
        r"\b(?:friend|friends|relationship|dating|date|party|parties|dinner|"
        r"weekend plans|vacation|personal errands|chatting|catch up)\b",
    ),
    "entertainment": (
        r"\b(?:movie|film|show|music|concert|game|gaming|video game|watching|"
        r"play a game|playing a game)\b",
    ),
    "social_media": (
        r"\b(?:social media|instagram|tiktok|facebook|reddit|twitter|snapchat)\b",
    ),
    "shopping": (
        r"\b(?:shopping|shop|buying|buy|online store|add to cart)\b",
    ),
    "prolonged_or_repeated": (
        r"\b(?:again and again|kept scrolling|keep scrolling|for hours|all day|"
        r"can't stop|cannot stop|repeatedly)\b",
    ),
}

_COMPILED_PATTERNS = {
    signal: tuple(re.compile(pattern, re.IGNORECASE) for pattern in patterns)
    for signal, patterns in _SIGNAL_PATTERNS.items()
}


def _validate_text(text):
    if not isinstance(text, str) or not text.strip():
        raise VoiceTextValidationError("Transcript text is required.")

    normalized = text.strip()
    if len(normalized) > MAX_VOICE_TEXT_LENGTH:
        raise VoiceTextValidationError(
            f"Transcript text must be {MAX_VOICE_TEXT_LENGTH} characters or fewer."
        )
    return normalized


def analyze_voice_context(text, context=None):
    """Classify text using grouped contextual signals, without storing it.

    `context` is reserved for a future integration. Phase 9 deliberately uses
    transcript text alone and does not connect voice classification to live
    activity, focus scores, or interventions.
    """
    del context
    normalized = _validate_text(text)
    matches = {
        signal: any(pattern.search(normalized) for pattern in patterns)
        for signal, patterns in _COMPILED_PATTERNS.items()
    }

    work_score = (
        2 * matches["technical"]
        + 2 * matches["academic"]
        + 2 * matches["task"]
        + matches["project"]
        + matches["learning"]
    )
    personal_score = (
        2 * matches["social"]
        + matches["entertainment"]
        + matches["social_media"]
        + matches["shopping"]
    )
    work_categories = sum(
        matches[key] for key in ("technical", "academic", "task", "project", "learning")
    )
    personal_categories = sum(
        matches[key] for key in ("social", "entertainment", "social_media", "shopping")
    )

    if work_score >= 3 and work_categories >= 2 and work_score > personal_score:
        state = "work_study"
        confidence = min(92, 62 + work_score * 5 - personal_score * 4)
        label = "Work / Study"
        summary = "The transcript contains multiple work or learning context signals."
        reasons = [
            "Several task, subject, or project signals matched.",
            "This is a text-context estimate, not a judgment about productivity.",
        ]
    elif (
        matches["prolonged_or_repeated"]
        and personal_categories > 0
        and personal_score >= work_score
    ) or (
        matches["social_media"] or matches["shopping"]
    ) and work_score < 3:
        state = "potential_distraction"
        confidence = min(84, 58 + personal_score * 7)
        label = "Potential Distraction"
        summary = "The transcript includes entertainment, social-media, shopping, or repeated-use signals that may be distracting in some contexts."
        reasons = [
            "Potentially distracting topic signals were detected.",
            "The transcript alone does not establish whether this activity interrupts focus.",
        ]
    elif personal_categories > 0:
        state = "personal_social"
        confidence = min(80, 56 + personal_score * 6)
        label = "Personal / Social"
        summary = "The transcript appears to involve personal, social, or entertainment context."
        reasons = [
            "Personal or social topic signals were detected.",
            "This does not by itself mean the conversation is distracting.",
        ]
    else:
        state = "uncertain"
        confidence = 35
        label = "Uncertain"
        summary = "There are not enough clear context signals to classify this transcript."
        reasons = ["The rule-based signals were weak or inconclusive."]

    return {
        "state": state,
        "confidence": int(max(0, min(100, confidence))),
        "label": label,
        "summary": summary,
        "reasons": reasons,
        "signals": {
            "work_score": int(work_score),
            "personal_score": int(personal_score),
            "matched_categories": [key for key, value in matches.items() if value],
            "work_context_detected": bool(work_score >= 3 and work_categories >= 2),
            "conflicting_context": bool(work_score and personal_score),
            "classification_method": "deterministic_text_rules",
        },
    }
