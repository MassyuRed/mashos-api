"""Shared interpretation of a bare disagreement on an observation or a map."""
import re

_UNRESOLVED = re.compile(
    r"(?:理由は)?(?:今は|今のところ)?(?:まだ)?(?:自分でも)?"
    r"(?:(?:よく|はっきり(?:とは)?|ちゃんと)?(?:わか|分か)(?:らない(?:んです|です)?|りません)"
    r"|(?:うまく|上手く|ちゃんと)?(?:言え|いえ|説明でき|言葉に(?:でき|出来)(?:てい)?)"
    r"(?:ない(?:んです|です)?|ません))"
)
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


# A comma may connect a disagreement to "I can't put it into words".
# Do not discard an explanation or an exception that follows it.
_STILL_UNSURE = re.compile(rf"(?:{_OBJECTION.pattern})[,、，]{_UNRESOLVED.pattern}")


def needs_explanation(text: str, *, objection_only: bool = False) -> bool:
    """An objection or uncertainty alone cannot supply a new motive."""

    # Keep a real explanation after a disagreement, even if it comes last.
    parts = [re.sub(r"[\s~〜ーｗ…]+", "", part)
             for part in re.split(r"[！!？?。．.]+", text)]
    found = False
    for part in parts:
        reduced = re.sub("[,、，]", "", part)
        if not reduced:
            continue
        found = True
        if _UNRESOLVED.fullmatch(reduced) or _STILL_UNSURE.fullmatch(part):
            if objection_only:
                return False
        elif not _OBJECTION.fullmatch(reduced) or (objection_only and re.search(r"(?:わか|分か)[らり]", reduced)):
            return False
    return found
