"""Shared interpretation of a bare disagreement on an observation or a map."""
import re

_OBJECTION = re.compile(
    r"(?:いや|いえ|いいえ)?"
    r"(?:(?:ここ|そこ|それ)(?:は|が|の)?|(?:こ|そ)の)?"
    r"(?:(?:理解|解釈|受け取り方|捉え方|読み方|見方)(?:は|が|も)?)?"
    r"(?:ちょっと|少し|なんか|やっぱり|全然)?"
    r"(?:違う(?:な|よ|ってば|んです|んだけど|んですが|んじゃない(?:かな|ですか)?|かな|かも(?:しれません)?|と思います|と思う)?|違います(?:よ|ね)?|違って(?:い)?ます"
    r"|(?:そういう|そういった|そんな)(?:意味|つもり|こと|話)(?:じゃ|では)(?:ない(?:です|んです|よ|んだけど|んですが)?|ありません|なかった(?:です)?|ありませんでした)"
    r"|(?:そう|そんなふうに|そういうふうに)(?:は)?(?:思って|感じて|言って|書いて)(?:い)?(?:ない(?:です|んです|よ)?|ません)"
    r"|そう(?:いう(?:意味|こと))?(?:じゃ|では)(?:ない(?:です|んです|よ|んだけど|んですが)?|ありません)"
    r"|(?:そんな|そういう)(?:ふうに|こと(?:を|は)?)?(?:言って|書いて)(?:い)?(?:ない(?:です|よ|んです)?|ません)"
    r"|わからない|分からない|わかりません|分かりません"
    r"|(?:そう|そういう|そんなに)?決めつけ(?:るの[をは]?|を)?"
    r"(?:やめて(?:ほしい(?:です)?|ください)?|ないで(?:ください|ほしい(?:です)?)?|てほしくない(?:です)?))"
)


def needs_explanation(text: str) -> bool:
    """An objection alone cannot supply a new motive or reason."""

    # Keep a real explanation after a disagreement, even if it comes last.
    parts = [re.sub(r"[,、，\s~〜ーｗ…]+", "", part)
             for part in re.split(r"[！!？?。．.]+", text)]
    return any(parts) and all(_OBJECTION.fullmatch(part) for part in parts if part)
