"""Recorded emotion and strength selections used as personal observations."""
from dataclasses import dataclass
from datetime import datetime


EMOTION_KEYS = ("joy", "sadness", "anxiety", "anger", "calm")
KEY_TO_JP = {"joy": "喜び", "sadness": "悲しみ", "anxiety": "不安", "anger": "怒り", "calm": "平穏"}
_JP_TO_KEY = {label: key for key, label in KEY_TO_JP.items()}
STRENGTH_SCORE = {"weak": 1, "medium": 2, "strong": 3}


def normalize_observed_emotions(details: object) -> tuple[tuple[str, str], ...]:
    """Retain the recorded strengths, including supported older field aliases."""
    selected = {}
    if isinstance(details, list):
        for item in details:
            if not isinstance(item, dict):
                continue
            label = str(item.get("type") or item.get("emotion") or item.get("key") or "").strip()
            key = _JP_TO_KEY.get(label, label)
            if key not in EMOTION_KEYS:
                continue
            strength = str(item.get("strength") or item.get("level") or "").strip().lower()
            if STRENGTH_SCORE.get(strength, 0) > STRENGTH_SCORE.get(selected.get(key, ""), 0):
                selected[key] = strength
    return tuple(selected.items())


@dataclass(frozen=True, slots=True, repr=False)
class EmotionObservation:
    owner_scope: str
    record_id: str
    recorded_at: datetime
    selections: tuple[tuple[str, str], ...]


def admit_emotion_observation(
    owner_scope: object, record_id: object, recorded_at: datetime | None, details: object,
) -> EmotionObservation | None:
    """Bind an already authorized saved record to its strength-bearing fields."""
    if recorded_at is None or not (
        isinstance(owner_scope, str) and owner_scope and isinstance(record_id, str) and record_id
    ):
        return None
    selections = normalize_observed_emotions(details)
    return EmotionObservation(owner_scope, record_id, recorded_at, selections) if selections else None
