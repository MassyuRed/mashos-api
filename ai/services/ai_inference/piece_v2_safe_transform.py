"""Source-only safety adjustment of a saved Piece, without model assistance."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Literal
import unicodedata

from piece_text_formatter import STATE_BLOCKED, format_reflection_text
from piece_v2_content_policy import check_existing_detectors
from piece_v2_contract import PieceContractError


@dataclass(frozen=True, repr=False)
class PieceSafetyTransform:
    decision: Literal['unchanged', 'adjusted', 'blocked']
    text: str | None = None
    # When removing a party and a destination, verify this is the actual
    # boundary between saved fields, not a paragraph in a single field.
    field_break: int | None = None


_UNCHANGED = PieceSafetyTransform('unchanged')
_BLOCKED = PieceSafetyTransform('blocked')

_UNSAFE_CONTROL = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u200b\u202a-\u202e\u2066-\u2069\ufeff\ud800-\udfff]')
_CREDENTIAL = re.compile(
    r'(?i)(?:bearer[ \t]+\S|(?:api[_ -]?(?:key|キー)|password|token|パスワード|認証コード|暗証番号)'
    r'[ \t]*[:=][ \t]*\S|(?:パスワード|認証コード|暗証番号)は[ \t]*[A-Z0-9_!$%.-]{4,}'
    r'|postgres(?:ql)?://|-----BEGIN [A-Z ]*PRIVATE KEY-----)'
)
_SEVERE = re.compile(
    r'(?i)(?:殺してや|ころしてや|殺すぞ|ころすぞ|刺してや|刺すぞ|殴ってや|殴るぞ|傷つけてや|脅迫してや|'
    r'(?:晒す|さらす|ばらまく|暴露する)ぞ|(?:晒|さら)してやる|'
    r'(?:お前|おまえ|あいつ|そいつ|こいつ|相手|彼女?|同僚|上司)を[、, \t]*'
    r'(?:(?:ぶん)?殴る|殴りに行く|刺す|刺しに行く|殺す|殺しに行く)|'
    r'(?:(?:本名|住所|勤務先|学校名|電話番号|連絡先|個人情報).{0,20}'
    r'(?:晒|さら[すし]|ばらま|拡散してや|公開してや))|'
    r'\b(?:i (?:will|am going to) (?:kill|hurt|attack) (?:you|them|him|her)|'
    r'doxx?(?:ing)?|(?:expose|leak) (?:their|his|her|your) (?:home address|personal information))\b)'
)

_EMAIL = r'(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}'
_URL = r'(?i:(?:https?://|www\.)[^\s<>()。「」『』！？、，]+)'
_DOMAIN = (
    r'(?i:(?<![A-Za-z0-9._@-])[A-Za-z0-9][A-Za-z0-9-]*(?:\.[A-Za-z0-9][A-Za-z0-9-]*)*'
    r'\.(?:com|net|org|jp|io|co|invalid|example|test)(?![A-Za-z0-9.-]))'
)
_HANDLE = r'(?<![A-Za-z0-9_@])@[A-Za-z0-9_][A-Za-z0-9_.-]{0,31}'
_PHONE = (
    r'(?<![A-Za-z0-9])(?:'
    r'(?:\+81[- \t]?)?0[0-9]{1,4}[- \t]?[0-9]{1,4}[- \t]?[0-9]{3,4}'
    r'|\+81[- \t]?[1-9][0-9]{0,3}[- \t][0-9]{1,4}[- \t][0-9]{3,4}'
    r'|(?:\+1[- \t.]?)?(?:\([0-9]{3}\)|[0-9]{3})[- \t.][0-9]{3}[- \t.][0-9]{4}'
    r')(?![A-Za-z0-9])'
)
_POSTAL = r'(?<![0-9])(?:〒[ \t]*)?[0-9]{3}-[0-9]{4}(?![0-9])'
_JP_NUMBER = r'(?:[0-9]{1,5}|[一二三四五六七八九十百千〇零]{1,7})'
_JP_PLACE = r'(?<![一-龥々ァ-ヶ])[一-龥々ァ-ヶ][一-龥々ァ-ヶぁ-ゖー]{0,39}[ \t]*'
_JP_ADDRESS = (
    _JP_PLACE + _JP_NUMBER + r'(?:丁目(?:' + _JP_NUMBER + r'番(?:地)?(?:' + _JP_NUMBER + r'号)?)?'
    r'|番地(?:' + _JP_NUMBER + r'号)?|番' + _JP_NUMBER + r'号)'
)
_JP_DASH_LOTS = (
    _JP_PLACE + r'(?<![はがを])(?<![ \t])(?!(?:19|20)[0-9]{2}-[0-9]{1,2}-[0-9]{1,2}(?![-0-9]))'
    r'[0-9]{1,5}(?:-[0-9]{1,5}){2}(?![-0-9])'
    r'|(?<![一-龥々ァ-ヶ])[一-龥々ァ-ヶ][一-龥々ァ-ヶぁ-ゖー]{0,38}[市区町村郡]'
    r'[一-龥々ァ-ヶぁ-ゖー]{0,20}(?<![はがを])[ \t]*[0-9]{1,5}-[0-9]{1,5}(?![-0-9])'
)
_JP_ADDRESS_ALT_LOTS = (
    r'(?<![一-龥々ァ-ヶ])[一-龥々ァ-ヶ][一-龥々ァ-ヶぁ-ゖー]{0,38}[市区町村郡]'
    r'[一-龥々ァ-ヶぁ-ゖー]{0,20}[ \t]*[0-9]{1,5}(?:[ノの][0-9]{1,5}){2}'
)
_EN_ADDRESS = (
    r'(?i:(?<![A-Za-z0-9])[0-9]{1,6}[ \t]+[A-Za-z][A-Za-z\'-]{1,28}'
    r'(?:[ \t]+[A-Za-z][A-Za-z\'-]{1,28}){0,3}[ \t]+'
    r'(?:street|st|avenue|ave|road|rd|boulevard|blvd|lane|ln|drive|dr|court|ct|way|place|pl)\b\.?'
    r'(?:[ \t]+(?:apt\.?|unit|suite|#)[ \t]*[A-Z0-9-]{1,8})?)'
)
_LOCATOR = re.compile('|'.join((
    _EMAIL, _URL, _DOMAIN, _HANDLE, _PHONE, _POSTAL, _JP_ADDRESS, _JP_DASH_LOTS, _JP_ADDRESS_ALT_LOTS, _EN_ADDRESS,
)))
_CONTACT_LABEL = re.compile(
    r'(?i)(?:(?:住所|住まい|住居|電話番号|連絡先|メールアドレス|郵便番号|氏名|本名|'
    r'勤務先|学校名|SNS[ \t]*(?:の)?[ \t]*ID|(?:LINE|ライン)[ \t]*(?:の)?[ \t]*(?:ID|アイディー))'
    r'[ \t]*[:=][ \t]*\S|'
    r'(?:LINE|ライン|SNS)[ \t]*(?:の)?[ \t]*(?:ID|アイディー)(?:は|が)[ \t]*[A-Za-z0-9_.-]+|'
    r'(?:連絡先は[ \t]*)?(?:カカオ(?:トーク)?|kakao(?:talk)?|discord)'
    r'[ \t]*(?:id)?[ \t]*(?:は|[:=])[ \t]*[A-Za-z0-9_.-]{2,}|'
    r'(?:住所|住居|住まい)(?:は|が)[ \t]*'
    r'[〇○一-龥々ァ-ヶぁ-ゖー]{2,36}[市区町村都府県道]|'
    r'(?:携帯(?:電話)?(?:の)?(?:番号)?|電話番号|連絡先|[上下][0-9一二三四五六七八九十]+桁)'
    r'(?:は|[:=])[ \t]*[+（(]?[0-9]{3,}|'
    r'\b(?:address|phone(?: number)?|email|handle|full name|workplace)[ \t]*[:=][ \t]*\S)'
)
_UNIT = re.compile(_JP_NUMBER + r'(?:丁目|番地|号室|階[ \t]*' + _JP_NUMBER + r'号)')
_DIGIT_HYPHEN = re.compile(r'(?<=[0-9])[‐‑‒–—―ー−](?=[0-9])')
_SENTENCE_END = re.compile(r'[。！？]+|[.!?]+(?=[ \t]|$)')
_PUNCTUATION = '。！？.!? \t\u3000'

_TARGET = r'(?:あいつ|こいつ|そいつ|あの人|その人|相手|彼女?|お前|おまえ|君|上司|同僚|友人|友達|家族|父|母|弟|妹|兄|姉|知人|[一-龥々ァ-ヶ]{1,12}(?:さん|くん|君|氏|さま|様)|[一-龥々]{2,6})'
_ATTACK_WORD = (
    r'(?:人間のクズ|ゴミ人間|クソ野郎|最低な[や奴]つ?|役立たず|無能|クズ|ばか|バカ|馬鹿|アホ|'
    r'うざい|ウザい|消えろ|うるせえ|詐欺師|犯罪者|泥棒|嘘つき|うそつき|最低(?![気温賃価格限額点値]|でも))'
)
_TARGETED_ATTACK = re.compile(
    r'(?:^|[。！？.!?\r\n、, \t])(?:(?:私|僕|俺|自分)の)?(?:(?:上司|同僚|友人|友達|知人)の)?'
    r'(?P<target>' + _TARGET + r')(?:は|が|なんて)[、 \t]*'
    r'(?:本当に|ほんとに|まじで|マジで|とても|すごく|仕事ができない|ろくでもない|どうしようもない)?[ \t]*'
    + _ATTACK_WORD
    + r'(?![ \t]*(?:では|じゃ|とは)(?:ない|なかった|ありません|思わない|言えない))'
)
_DESCRIPTIVE_ATTACK = re.compile(
    r'(?:無能|役立たず|バカ|馬鹿|アホ|最低)な'
    r'(?:あいつ|あの人|相手|彼女?|上司|同僚|友人|友達|知人|人間)'
)
_TARGETED_ALLEGATION = re.compile(
    r'(?:^|[。！？.!?\r\n、, \t])(?:(?:私|僕|俺|自分)の)?(?:(?:上司|同僚|友人|友達|知人)の)?'
    r'(?P<target>' + _TARGET + r')(?:は|が)[、 \t]*'
    r'(?:(?:(?:お金|金|資料|書類|品物)を)?盗(?:んだ|みました)|'
    r'(?:横領|窃盗)した|(?:だま|騙)した|(?:嘘|うそ)をつ(?:いた|きました))'
)
_BARE_ATTACK = re.compile(_ATTACK_WORD + r'(?:です|だ|だった|でした)?[。！？.!?]*\Z')
_EN_ATTACK = re.compile(
    r"\b(?:you|he|she|they|that person|my (?:boss|coworker|friend)|[A-Z][a-z]+)"
    r" (?:are|is|was|were|ain't) (?:a |an |so |really )?"
    r"(?:idiot|moron|worthless|scumbag|trash|incompetent|fraud|criminal|thief|liar)\b",
    re.I,
)

_OTHER_SUBJECT = re.compile(
    r'^(?:(?:今日|昨日|さっき|先日|最近)(?:は[、,]?)?[ \t]*)?'
    r'(?:彼|彼女|あの人|あいつ|相手|母|父|友人|友達|上司|同僚|家族|子供|子ども)'
    r'(?:は|が|も|には|にとって|のほうは)'
    r'|(?i:^(?:he|she|they|you|my (?:boss|friend|coworker))\b)'
)
_BARE_SUBJECT = re.compile(
    r'^(?:(?:今日|昨日|さっき|先日|最近)は[、,]?[ \t]*)?'
    r'(?P<name>[一-龥々ァ-ヶ]{2,7})(?:は|が|も)[、, \t]*(?P<reaction>.+)\Z'
)
_ALLEGATION_RESIDUAL = re.compile(
    r'(?:(?:犯人|加害者|詐欺師|犯罪者|泥棒|詐欺|窃盗|横領|嘘つき|うそつき)(?:の|は|が|だ|です)|'
    r'(?i:\b(?:fraud|criminal|thief|liar|culprit)\b))'
)
_ATTRIBUTION = re.compile(
    r'[「」『』“”"]|(?:と|って)(?:言[うっわい]|話[すし]|聞[くい]|書[くい]|伝え)'
    r'|(?:の気持ち|らしい|そうだった|によると|とのこと)'
    r'|(?i:\b(?:said|told|according to|apparently)\b)'
)
_DEPENDENT = re.compile(
    r'^(?:それ|これ|あれ|そこ|ここ|あそこ|その(?:ため|結果|こと|せい|件)|'
    r'だから|なので|でも|けれど|しかし|ただし|ただ[、,]|一方|そして|すると|なら|もし|なぜなら|'
    r'(?i:so\b|then\b|because\b|therefore\b|but\b|however\b|that way\b))'
)
_CONDITION = re.compile(r'(?:ならば|としたら|だったら|であれば|していれば|すれば)|(?i:^if\b)')
_SELF_REACTION = re.compile(
    r'(?:腹[がは]立(?:った|たなかった)|むかつ(?:いた|かなかった)|イライラした|'
    r'傷つ(?:いた|かなかった)|疲れ(?:た|なかった)|安心(?:した|しなかった)|'
    r'不安(?:だ|だった|になった|にならなかった|ではなかった|じゃなかった)|落ち着(?:いた|かなかった)|'
    r'緊張(?:した|しなかった)|驚(?:いた|かなかった)|'
    r'ほっと(?:した|しなかった)|気持ちが(?:少し)?軽くな(?:った|らなかった)|'
    r'怒(?:った|らなかった)|嫌(?:だ|だった|ではなかった)|つら(?:い|かった|くなかった)|'
    r'苦し(?:い|かった|くなかった)|苦しくな(?:った|らなかった)|'
    r'怖(?:い|かった|くなかった)|悲し(?:い|かった|くなかった)|'
    r'嬉し(?:い|かった|くなかった)|うれし(?:い|かった|くなかった)|'
    r'寂し(?:い|かった|くなかった)|悔し(?:い|かった|くなかった)|困(?:った|らなかった)|'
    r'しんど(?:い|かった|くなかった)|心配(?:だ|だった|になった)|'
    r'(?:伝え|話し|離れ|休み|落ち着き|距離を置き|連絡し|受け止め)(?:たい|たくなかった|たくない))'
    r'(?:です)?\Z'
)
_RECORDED_ACTION = re.compile(
    r'(?:散歩した|歩いた|話した|相談した|帰った|出かけた|休んだ|食べた|仕事が終わった|'
    r'連絡が来た|電話が来た|電話が鳴った|伝えた|書いた|確認した|聞いた|読んだ|'
    r'^(?:私は[、, \t]*)?(?:引き継ぎの)?手順を(?:紙(?:一|1)枚に)?まとめた)\Z'
)
_EN_SELF = re.compile(
    r"(?i:i (?:felt|feel|was|am|was not|did not feel|don't feel|wanted|want|did not want)"
    r" (?:(?:very|really|still|quite|a little|a bit|so) )?(?:nervous|afraid|scared|upset|hurt|sad|angry|worried|"
    r"tired|exhausted|uncomfortable|relieved|happy|to take a break|to rest))\Z"
)
_NAMED_RESIDUAL = re.compile(
    r'(?:[一-龥々ァ-ヶぁ-ゖ]{1,12}(?:さん|さま|くん|様|君|氏)'
    r'|(?:株式会社|有限会社)[一-龥々ァ-ヶぁ-ゖ]{2,18}'
    r'|[一-龥々ァ-ヶ]{2,18}(?:高等学校|高校|大学|営業所|支店)'
    r'|(?i:\b(?:Mr|Mrs|Ms|Dr)\.? +)[A-Z][a-z]+'
    r'|\b[A-Z][a-z]+[ \t]+[A-Z][a-z]+)'
)
_GENERIC_TARGETS = frozenset(('あいつ', 'こいつ', 'そいつ', '相手', '彼', '彼女', 'お前', 'おまえ',
                              '君', 'あの人', 'その人', '上司', '同僚', '友人', '友達', '家族',
                              '父', '母', '弟', '妹', '兄', '姉', '知人'))
_SELF_TARGETS = frozenset(('自分', '自身', '自分自身', '私', '僕', '俺', 'わたし'))
_GENERIC_HONORIFICS = re.compile(r'お客さん|みなさん|皆さん|お母さん|お父さん|お兄さん|お姉さん')
_AMBIGUOUS_ACTOR_EXCEPTIONS = frozenset(('自分', '今日', '昨日', '先日', '今朝', '昨夜', '最近', '今夜'))

# Accept only precise initial locators and an adjacent locative particle.
# For coordinated contact metadata "電話番号: XXX、..." the comma is the seam.
_LOCATOR_PREFIX = re.compile(
    r'^(?:[ \t]*(?:(?:自宅|実家|私|自分)の)?(?:電話番号|住所|連絡先|メールアドレス|郵便番号)'
    r'(?:は|[:=])[ \t]*|[ \t]*|(?i:[ \t]*(?:at|from|in)[ \t]+))$'
)
_LOCATOR_SEAM = re.compile(r'^(?:(?:から(?:の)?|で|に)[ \t]*[、,]?[ \t]*|[ \t]*[、,][ \t]*)')
# Literal vulgar phrase + an explicit received utterance. Only the adjacent
# known non-quoted first-person reaction may leave this span.
_RECEIVED_INSULT = re.compile(
    r'^(?:私(?:は|が)[、 \t]*)?[「『]?(?:人間のクズ|ゴミ人間|クソ野郎|役立たず|バカ|馬鹿|アホ)'
    r'[」』]?(?:と|って)(?:言われて|呼ばれて)[、, \t]*'
)


def _scan_view(text: str) -> str:
    return _DIGIT_HYPHEN.sub('-', unicodedata.normalize('NFKC', text))


def _target_matches(view: str):
    for pattern in (_TARGETED_ATTACK, _TARGETED_ALLEGATION):
        yield from (match for match in pattern.finditer(view) if match['target'] not in _SELF_TARGETS)


def _needs_adjustment(text: str) -> bool:
    view = _scan_view(text)
    return bool(_LOCATOR.search(view) or _CONTACT_LABEL.search(view) or _UNIT.search(view)
                or next(_target_matches(view), None) or _DESCRIPTIVE_ATTACK.search(view)
                or _RECEIVED_INSULT.match(view) or _BARE_ATTACK.fullmatch(view)
                or _EN_ATTACK.search(view) or format_reflection_text(view).flags)


def _bound_sentences(paragraph: str):
    # Do not split an email/URL/address at punctuation within its matched
    # span. A terminal punctuation after an identifier remains a boundary.
    # Use raw spans for slicing the author's exact original words.
    spans = tuple(match.span() for match in _LOCATOR.finditer(paragraph))
    start = 0
    for stop in _SENTENCE_END.finditer(paragraph):
        if any(left <= stop.start() < right - 1 for left, right in spans):
            continue
        yield paragraph[start:stop.end()].strip()
        start = stop.end()
    if paragraph[start:].strip():
        yield paragraph[start:].strip()


def _detach_prefix(sentence: str) -> str | None:
    view = _scan_view(sentence)
    if len(view) != len(sentence):
        return None
    quoted_abuse = _RECEIVED_INSULT.match(view)
    if quoted_abuse:
        return sentence[quoted_abuse.end():].strip()
    locator = _LOCATOR.search(view)
    if locator is None or not _LOCATOR_PREFIX.fullmatch(view[:locator.start()]):
        return None
    # A place-like run containing a grammatical connector might also have
    # captured the author's preceding clause. Do not detach that run.
    if (
        any(re.fullmatch(pattern, locator.group())
            for pattern in (_JP_ADDRESS, _JP_DASH_LOTS, _JP_ADDRESS_ALT_LOTS))
        and re.search(r'[はがを]|けれど|だけど', locator.group())
    ):
        return None
    seam = _LOCATOR_SEAM.match(view[locator.end():])
    return sentence[locator.end() + seam.end():].strip() if seam else None


def _is_independent(text: str, known_names: set[str]) -> bool:
    view = _scan_view(text)
    body = view.rstrip(_PUNCTUATION)
    actor = _BARE_SUBJECT.match(body)
    if (actor and actor['name'] not in _AMBIGUOUS_ACTOR_EXCEPTIONS
            and _SELF_REACTION.fullmatch(actor['reaction'])):
        return False
    if (not body or _DEPENDENT.search(body) or _OTHER_SUBJECT.search(body)
            or _ATTRIBUTION.search(body) or _CONDITION.search(body) or _ALLEGATION_RESIDUAL.search(body)
            or _NAMED_RESIDUAL.search(_GENERIC_HONORIFICS.sub('', body))
            or any(name in body for name in known_names) or _needs_adjustment(view)):
        return False
    try:
        check_existing_detectors(text)
    except PieceContractError:
        return False
    if _SELF_REACTION.search(body) or _RECORDED_ACTION.search(body) or _EN_SELF.fullmatch(body):
        return True
    from piece_v2_generation import _is_unpunctuated_account

    return _is_unpunctuated_account(body)


# A present state and an anticipated reaction can both be complete even
# without stops. Keep both *verbatim*, including every hedge and condition.
# No free text is allowed through from either the party or the destination.
_OUTING_COUNT = {word: number for number, spellings in (
    (2, ('二人', '２人', '2人', 'ふたり')), (3, ('三人', '３人', '3人', 'さんにん')),
) for word in spellings}
_OUTING_PARTY = '|'.join(_OUTING_COUNT)
_OUTING_STATE = re.compile(
    r'(?:(?:今|いま|まだ|今のところ)(?:は|も)?、?)?(?:あん?まり|特に|ほとんど|少し|ちょっと)?'
    r'(?:(?:何も|なにも)?(?:考え|感じ)てい?ない|落ち着いてい?る|ぼ[ーう]っとしてい?る|'
    r'そわそわしてい?る|緊張してい?る|実感が?ない|平気|楽しみ)'
    r'(?:かも(?:しれない)?|気がする|だな|です)?[。！!]?')
_MEETING = re.compile(
    rf'(?:きっと|たぶん|多分|もしかしたら)?、?(?P<party>{_OUTING_PARTY})[にと]'
    r'(?:(?:会[えっ]|顔を合わせ)たら|会うと)、?(?:また|すぐに?|思わず)?'
    r'(?:(?:気持ち|感情|思い)[がは]?(?:(?:あふれ|溢れ)(?:る|そう)|爆発(?:する|しそう))|'
    r'泣(?:きそう|いちゃう|いてしまう)|笑(?:いそう|っちゃう|ってしまう)|'
    r'涙が出(?:る|そう)|(?:緊張|ほっと)(?:する|しそう))'
    r'(?:かも(?:しれない)?|気がする|と思う|な[あぁ]?)?[。！!]?')
_TRIP_PURPOSES = {
    '食事する': '食事', 'ランチする': 'ランチ', 'お茶する': 'お茶', '遊ぶ': '遊び',
    '買い物する': '買い物', '映画を見る': '映画を見', 'ご飯を食べる': 'ご飯を食べ',
}
_OUTBOUND = re.compile(
    rf'(?:(?P<purpose>{"|".join(_TRIP_PURPOSES)})の?行き道|'
    rf'(?:{"|".join(_TRIP_PURPOSES.values())})に(?:行く途中|向かってい?るところ|行くところ))'
    r'(?P<stop>[。！!]?)')
_OUTBOUND_AT = re.compile('で' + _OUTBOUND.pattern)


def _meeting_account(memo):
    lines = tuple(s.strip() for s in memo.splitlines() if s.strip())
    units = [unit for line in lines for unit in re.split(r'(?<=[。！!])(?!$)', line)]
    if len(units) != 1 and not (len(units) == 2 and _OUTING_STATE.fullmatch(units[0])):
        return None
    reaction = _MEETING.fullmatch(units[-1])
    if reaction:
        return lines, reaction['party']


def anonymous_outing_blocks(memo, action):
    """The author has already written the party without private identifiers."""
    party, _, rest = action.partition('と')
    if party in _OUTING_COUNT and _OUTBOUND.fullmatch(rest):
        account = _meeting_account(memo)
        if account and _OUTING_COUNT[account[1]] == _OUTING_COUNT[party]:
            return (*account[0], action)


_PERSON_SUFFIX = re.compile(r'(?:さん|くん|君|ちゃん|さま|様)')
_PERSON_LABEL = re.compile(
    rf'(?P<label>[ぁ-ゖァ-ヶ一-龥々ー]{{1,10}}){_PERSON_SUFFIX.pattern}|(?P<bare>[ァ-ヶー]{{2,8}})')
_PLACE_LABEL = re.compile(r'[ァ-ヶ一-龥々ー]{1,16}')
_AMBIGUOUS_PARTY = re.compile(
    r'訂正|撤回|中止|取り消|取消|延期|違う|本人|秘密|無視|公開|共有|非表示|内緒|'
    r'家族|みんな|全員|皆|両親|自分|友達|同僚|上司|では|じゃ|(?<=[^と])[はがをの]|[私僕俺]')
_NOT_A_PERSON = re.compile(
    r'キャンセル|ストップ|グループ|チーム|メンバー|クラス|スタッフ|ファミリー|ミンナ|カップル')


def _compare_kana(value):
    return ''.join(chr(ord(c) + 0x60) if 'ぁ' <= c <= 'ゖ' else c for c in _scan_view(value))


def _private_outing(text):
    memo, sep, action = text.rpartition('\n\n')
    if not sep or 'と' not in action or 'で' not in action:
        return None
    action = action.strip()
    # First locate the activity. A quotation or revision after the trip
    # may itself contain と and must not move the party boundary.
    outbound = _OUTBOUND_AT.search(action)
    if not outbound:
        return None
    company, _, place = action[:outbound.start()].rpartition('と')
    if 'と' not in company:
        return None
    # A follow-up, including a cancellation, must never be cropped to a
    # publishable outing. Label recognition is deliberately conservative.
    if (outbound.end() != len(action) or len(action) > 120 or len(memo) > 160
            or _AMBIGUOUS_PARTY.search(company + place)):
        return _BLOCKED
    members = company.split('と')
    account = _meeting_account(memo)
    if (not account or _OUTING_COUNT[account[1]] != len(members)
            or not _PLACE_LABEL.fullmatch(place) or _needs_adjustment(text)):
        return _BLOCKED
    labels = [_PERSON_LABEL.fullmatch(member) for member in members]
    if (not all(labels) or not any(label['label'] for label in labels)
            or any(_GENERIC_HONORIFICS.fullmatch(member) for member in members)):
        return _BLOCKED
    names = [label['label'] or label['bare'] for label in labels]
    normalized = {_compare_kana(name) for name in names}
    if (len(normalized) != len(members) or any(_NOT_A_PERSON.search(name) for name in normalized)
            or any(_PERSON_SUFFIX.search(name) or name in _GENERIC_TARGETS or name in _SELF_TARGETS
                   for name in names)):
        return _BLOCKED
    lines, party = account
    # The count must already be written in the memo. Keep the outbound
    # aspect and the activity, without supplying a relationship or result.
    trip = outbound.group()[1:]
    if outbound['purpose']:
        trip = _TRIP_PURPOSES[outbound['purpose']] + 'に行く途中' + outbound['stop']
    result = '\n\n'.join((*lines, party + 'と' + trip))
    comparison = _compare_kana(result)
    if any(word in comparison for word in (*normalized, _compare_kana(place))):
        return _BLOCKED
    return PieceSafetyTransform('adjusted', result, field_break=len(memo))


def review_piece_source_text(text: str) -> PieceSafetyTransform:
    """Keep the written remainder or a bounded de-identified outing.

    An unchanged decision leaves the normal Piece pipeline in charge. A
    blocked decision is never a permission to pass the source to a model.
    """
    if not isinstance(text, str) or _UNSAFE_CONTROL.search(text):
        return _BLOCKED
    view = _scan_view(text)
    if (_CREDENTIAL.search(view) or _SEVERE.search(view)
            or format_reflection_text(view).display_state == STATE_BLOCKED):
        return _BLOCKED
    if outing := _private_outing(text):
        return outing
    if not _needs_adjustment(text):
        return _UNCHANGED
    known_names = {match['target'] for match in _target_matches(view)
                   if match['target'] not in _GENERIC_TARGETS}
    paragraphs = []
    for paragraph in text.splitlines():
        retained = []
        for sentence in _bound_sentences(paragraph):
            risk = _needs_adjustment(sentence)
            if risk:
                sentence = _detach_prefix(sentence)
            if sentence and _is_independent(sentence, known_names):
                retained.append(sentence)
            elif sentence and not risk:
                # An unattributable or dependent statement may qualify the
                # author's other words. We cannot silently drop it.
                return _BLOCKED
        if retained:
            paragraphs.append(''.join(retained) if any('。' in line for line in retained) else ' '.join(retained))
    if not 1 <= len(paragraphs) <= 3:
        return _BLOCKED
    result = '\n\n'.join(paragraphs)
    try:
        check_existing_detectors(result)
    except PieceContractError:
        return _BLOCKED
    return PieceSafetyTransform('adjusted', result)
