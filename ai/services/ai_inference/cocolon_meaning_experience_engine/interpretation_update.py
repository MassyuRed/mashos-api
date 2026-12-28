"""Shared interpretation of a bare disagreement on an observation or a map."""
import re


def needs_explanation(text: str) -> bool:
    """An objection alone cannot supply a new motive or reason."""

    compact = re.sub(r"[！!？?。．.,、\s~〜ーｗ]+", "", text)
    return bool(re.fullmatch(
        r"(?:(?:ここ|そこ|それ)(?:は|が|の|の理解が?|の解釈が?)?)?(?:ちょっと|少し|なんか)?"
        r"(?:違う(?:な|よ)?|違います|違ってます|そうじゃない|そうではありません|わからない|分からない|(?:そう|そんなに)?決めつけ(?:るのを?|を)?"
        r"(?:やめて(?:ほしい)?|ないで)(?:ください)?|わかりません|分かりません)", compact))
