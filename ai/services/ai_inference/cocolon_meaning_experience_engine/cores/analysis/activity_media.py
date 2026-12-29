"""Compare means used for the same activity without inferring reasons from context."""
from collections import defaultdict
from dataclasses import dataclass, replace
import re

from .activity_places import _AFTER, _BEFORE, _CONSEQUENCE, _EXPLANATION, _ME, _witnessed, source_entries

MEDIA_EDGE = '使ったものの違い'
MEDIA_SERIES_EDGE = '何を使ったかと、その理由'
PURPOSES_EDGE = '同じ道具を使った目的の違い'
MEDIA_EDGES = (MEDIA_EDGE, PURPOSES_EDGE)
_DEVICE = r'スマホ|スマートフォン|パソコン|PC|ＰＣ|タブレット'
_NOTES = rf'{_DEVICE}|ノート|手帳|メモ帳|メモ用紙|紙|付箋|ふせん|(?:冷蔵庫の)?ホワイトボード|(?:スマホの)?(?:メモ|日記|カレンダー|家計簿)アプリ'
_READ = rf'{_DEVICE}|電子書籍(?:リーダー)?|紙の本|文庫本|単行本'
_STUDY = rf'{_DEVICE}|(?:スマホの)?(?:学習|単語)?アプリ|参考書|問題集|教科書|単語帳|ノート'
# Match the object and verb together. Reading and writing in the same
# notebook need not be the same activity, nor are two unrelated notes.
_TASKS = (
    (rf'{_DEVICE}|ICレコーダー|ＩＣレコーダー|ボイスレコーダー', 'で',
     r'練習|発表の練習|スピーチの練習|音読|演奏|歌声', '録音した', '録音しました', '録音する'),
    (rf'{_DEVICE}|ビデオカメラ|カメラ', 'で',
     r'練習|発表の練習|スピーチの練習|ダンスの練習|演奏', '録画した', '録画しました', '録画する'),
    (_NOTES, 'でに', r'日記|レポート|原稿|買い物リスト|予定|献立|メモ', '書いた', '書きました', '書く'),
    (_NOTES, 'でに', r'買い物リスト|買い物のリスト|予定|献立|買うもの|買う物|持ち物|持ち物リスト|要点|用件|連絡事項',
     'メモした', 'メモしました', 'メモする'),
    (_NOTES, 'でに', r'予定|支出|出費|家計|食事|献立|読書の感想|練習時間|勉強時間', '記録した', '記録しました', '記録する'),
    (_READ, 'で', r'本|小説|漫画|雑誌|新聞|資料|教科書', '読んだ', '読みました', '読む'),
    (_STUDY, 'で', r'英単語|漢字|単語|英語|数学|国語|試験範囲|授業の内容', '復習した', '復習しました', '復習する'),
    (_STUDY, 'で', r'英単語|漢字|単語|英語|数学|国語', '勉強した', '勉強しました', '勉強する'),
    (r'ほうき|箒|掃除機|ロボット掃除機|モップ|雑巾|ぞうきん|フロアワイパー', 'で',
     r'床|フローリング|廊下|玄関|階段|部屋|リビング|キッチンの床', '掃除した', '掃除しました', '掃除する'),
    (r'電子レンジ|レンジ|蒸し器|せいろ|蒸籠|フライパン|鍋|電気圧力鍋|圧力鍋', 'で',
     r'野菜|温野菜|じゃがいも|さつまいも|かぼちゃ|ブロッコリー|鶏肉|肉まん|シュウマイ|焼売', '蒸した', '蒸しました', '蒸す'),
    (r'炊飯器|鍋|土鍋|圧力鍋|電気圧力鍋|フライパン|メスティン', 'で',
     r'ご飯|ごはん|お米|米|白米|玄米|炊き込みご飯', '炊いた', '炊きました', '炊く'),
)


def _patterns():
    for media, particles, nouns, past, polite, base in _TASKS:
        instrument = rf'(?P<medium>{media})(?P<particle>[{particles}])'
        item = rf'(?P<object>{nouns})を'
        for pattern in (instrument + item, item + instrument):
            yield re.compile(pattern + rf'(?:{past}|{polite})'), past, polite, base


_ACTIONS = tuple(_patterns())
_ALIAS = {'スマートフォン': 'スマホ', 'PC': 'パソコン', 'ＰＣ': 'パソコン', 'ふせん': '付箋',
          '箒': 'ほうき', 'ぞうきん': '雑巾', 'レンジ': '電子レンジ', '蒸籠': 'せいろ'}
_WISH = re.compile(
    r'(?:あとで|後で|外出先で|帰ってから|いつでも|すぐに?|ゆっくり|じっくり|手軽に|何度も|まとめて|落ち着いて|'
    r'忘れないうちに|移動中に|電車の中で|出先で)?'
    r'(?:検索し|見返し|読み返し|振り返り|確認し|整理し|読み|書き|記録し|復習し|勉強し)たかった|'
    r'(?:家族|子ども|子供|みんな|同僚|友達|友人)に(?:も)?(?:見て|読んで)(?:ほし|欲し)かった|'
    r'(?:一日|一週間|一か月|一ヶ月|今週|今月)の(?:予定|支出|出費)を(?:見渡し|確認し|把握し)たかった|'
    r'荷物を(?:減らし|軽くし)たかった|(?:荷物を増やし|画面を見)たくなかった')
_STATE = re.compile(
    r'(?:(?:スマホ|パソコン|タブレット)の)?画面を見るのに疲れていた|目が疲れていた|急いでいた|'
    r'(?:電車|バス)(?:の中)?[はが](?:混んでいた|空いていた)|'
    r'(?:(?:家|自宅|学校|会社|職場|図書館)(?:で|では))?(?:机|パソコン|スマホ|タブレット|ペン|ノート)が'
    r'(?:使えた|使えなかった|あった|なかった)|(?:時間|余裕)が(?:あった|なかった)|荷物が多かった')
# Keep household contexts tied to compatible activities. A recorded
# intention never establishes that the intended result was achieved.
_HOME_STATE = re.compile(
    r'(?:(?:時間|余裕)が(?:あった|なかった)|急いでいた|忙しかった|疲れていた|'
    r'(?:家族|子ども|子供|赤ちゃん|夫|妻|弟|妹)が(?:寝ていた|眠っていた)|朝早かった|夜遅かった|'
    r'(?:早く|手早く|短時間で|すぐに?|静かに|まとめて|一度に)(?:済ませ|終わらせ)たかった)')
_COOKING = (r'洗い物を(?:減らしたかった|増やしたくなかった)|後片付けを楽にしたかった|'
            r'火を使いたくなかった|一度に(?:たくさん|まとめて)作りたかった|少量だけ作りたかった')
_HOME_REASONS = {
    '掃除する': re.compile(
        r'(?:大きな)?音を(?:立て|出し)たくなかった|静かに掃除したかった|'
        r'(?:家族|子ども|子供|赤ちゃん)を起こしたくなかった|'
        r'(?:細かい|小さな)?(?:ごみ|ゴミ|ほこり|ホコリ|髪の毛)(?:も|を)(?:しっかり)?(?:取り|吸い取り|集め)たかった|'
        r'(?:ほこり|ホコリ)を立てたくなかった|(?:床|部屋)をきれいにしたかった'),
    '蒸す': re.compile(_COOKING + r'|(?:一度にたくさん|まとめて|少しだけ|少量だけ|手早く|じっくり|短時間で)蒸したかった'),
    '炊く': re.compile(_COOKING + r'|(?:炊き上がり|炊飯)の時間を(?:予約|指定)したかった|'
                     r'(?:おこげ|お焦げ)を作りたかった|(?:ふっくら|少量だけ|まとめて|早く|短時間で)炊きたかった'),
}
# Keep an explicitly stated wish linked to the completed act in the
# next field. The full reason still has to match the activity below.
_THINK = (r'(?P<wish>[^。、]{1,42}(?:たい|たくない|ほしい|欲しい))'
          r'(?:(?:ので|から)|と(?:思って|思い|考えて|考え|(?:思った|考えた)(?:ので|から)))')
_WANT_LINK = re.compile(rf'(?:たく(?:なく)?て|(?:ほし|欲し)くて|ために|ように|{_THINK})、?$')
_WISH_FOR_OTHERS = re.compile(r'(?P<wish>[^。、]{1,42}(?:ほし|欲し))くて、?(?P<action>[^。]+)')
_THOUGHT = re.compile(_THINK + r'、?(?P<action>[^。]+)')
# An infinitive of purpose is not a result. In the reverse direction,
# require an explicit reason ending, never just two adjacent sentences.
_GOAL_FIRST = re.compile(r'(?P<goal>[^。、]{2,42}(?:ために|ように))、?(?P<action>[^。、]+)')
_GOAL_LAST = re.compile(r'(?P<action>[^。、]{2,42})(?:。|のは、?)(?P<goal>[^。、]{2,42})ため(?:だ|です)')
_NOTE_GOAL = re.compile(
    r'(?:(?:外出先|出先|自宅|職場|移動中|電車の中)でも?|あとで|後で|いつでも|すぐに?|帰ってから|まとめて)?'
    r'(?:(?:見返す|読み返す|確認する|検索する|振り返る|整理する)ために|'
    r'(?:見返せる|読み返せる|確認できる|検索できる|振り返れる|忘れない)ように)|'
    r'(?:家族|子ども|子供|みんな|同僚|友達|友人)に(?:も)?(?:見て|読んで)もらうために|'
    r'(?:一日|一週間|一か月|一ヶ月|今週|今月)の(?P<target>予定|支出|出費)を(?:見渡す|確認する|把握する)ために')
_STUDY_GOAL = re.compile(
    r'(?:電車の中で|移動中に|通勤中に|帰ってから|出先で|あとで|繰り返し|何度も|まとめて)?'
    r'(?:(?:勉強|復習|練習)するために|(?:勉強|復習|練習)できるように)|'
    r'(?:苦手な|新しい)?(?P<topic>単語|英単語|漢字|公式)を(?:覚えるために|忘れないように)')
_COOK_GOAL = re.compile(r'(?:洗い物を減らす|後片付けを楽にする|調理時間を短くする)ために|(?:火を使わない|洗い物を増やさない)ように')
# Checking an aspect of one's practice and wanting someone to hear or
# see it are distinct purposes. Neither says that the check took place.
_RECORDING = {
    '録音する': (r'話す速さ|話すスピード|発音|声の大きさ|声の調子|音程|リズム|テンポ|音のバランス',
             r'聞いて|聴いて'),
    '録画する': (r'姿勢|動き|手の動き|表情|フォーム|振り付け|立ち方|目線', r'見て'),
}
_LISTENER = r'(?:同僚|先輩|後輩|上司|先生|友人|友達|友だち|仲間|家族|みんな)にも?'
_RECORDING_WISH = {
    task: re.compile(rf'(?:(?:自分で|あとで|後で)?(?:{feature})を(?:確かめ|確認し|チェックし)たかった'
                     rf'|{_LISTENER}(?:{review})(?:(?:ほし|欲し)かった|もらいたかった))')
    for task, (feature, review) in _RECORDING.items()
}
_GOALS = {
    **{task: re.compile(rf'(?:(?:自分で|あとで|後で)?(?:{feature})を(?:確かめる|確認する|チェックする)'
                        rf'|{_LISTENER}(?:{review})もらう)ために')
       for task, (feature, review) in _RECORDING.items()},
    '書く': _NOTE_GOAL, 'メモする': _NOTE_GOAL, '記録する': _NOTE_GOAL,
    '復習する': _STUDY_GOAL, '勉強する': _STUDY_GOAL, '蒸す': _COOK_GOAL, '炊く': _COOK_GOAL,
    '掃除する': re.compile(
        r'(?:(?:家族|子ども|子供|赤ちゃん)を起こさない|(?:大きな)?音を立てない|(?:ほこり|ホコリ)を立てない)ように|'
        r'(?:細かい|小さな)?(?:ほこり|ホコリ|ごみ|ゴミ|髪の毛)(?:も|を)(?:吸い取る|取る|集める)ために'),
    '読む': re.compile(r'(?:荷物を減らす|荷物を軽くする)ために|(?:画面を見ない|荷物を増やさない)ように'),
}


def _fits_goal(note, task, item):
    match = _GOALS[task].fullmatch(note)
    if not match:
        return False
    if task in _RECORDING:
        return _compatible_recording(item, note)
    if target := match.groupdict().get('target'):
        return target == item or target in ('支出', '出費') and item in ('家計', '支出', '出費')
    topic = match.groupdict().get('topic')
    return not topic or topic == item or item in {
        '単語': ('英単語', '英語'), '英単語': ('英語',), '漢字': ('国語',), '公式': ('数学',),
    }[topic]


_BECAUSE = re.compile(r'(?P<wish>[^。、]{2,42})たく(?P<negative>なく)?て、?(?P<action>[^。]+)')


@dataclass(frozen=True)
class _Use:
    medium: str
    particle: str
    item: str
    past: str
    polite: str
    base: str
    note: str
    explained: bool
    goal: bool = False
    linked_sentences: bool = False
    subject_topic: str = ''
    when: str = ''
    implicit_reminder: bool = False

    @property
    def purpose(self):
        return self.note + 'するため' if self.note.endswith('ように') else self.note.removesuffix('に')

    @property
    def action(self):
        return self.medium + self.particle + self.item + 'を' + self.past

    @property
    def summary(self):
        if self.goal:
            return f'{self.note}、{self.medium}{self.particle}{self.item}を{self.polite}。'
        if self.explained:
            return f'{self.note}ので、{self.medium}{self.particle}{self.item}を{self.polite}。'
        if self.base in _HOME_REASONS:
            return f'{self.action}ときの記録には「{self.note}」とあります。'
        return f'{self.action}ことと一緒に「{self.note}」と書いています。'

    @property
    def detail(self):
        if self.goal:
            return f'{self.action}のは、{self.purpose}です。'
        if self.explained:
            return f'{self.action}のは、{self.note}からです。'
        return f'「{self.note}」とある記録では、{self.medium}{self.particle}{self.item}を{self.polite}。'


# In 「出先で予定を確認したくて、スマホにメモした」 the
# object belongs to the purpose clause and is omitted from the action.
# Reuse it only inside this one linked account. The original evidence
# stays untouched, and both the full action and the aim must still match.
_NOTE_OBJECT = re.compile(
    r'(?P<prefix>外出先で|出先で|あとで|後で|いつでも|帰ってから|すぐに?|'
    r'(?:家族|子ども|子供|みんな|同僚|友達|友人)にも?)?'
    rf'(?P<item>{"|".join(nouns for media, _, nouns, *_ in _TASKS if media == _NOTES)})を'
    r'(?P<tail>[^。、を]+)')


def _note_object(note, action):
    if 'を' in action or not (match := _NOTE_OBJECT.fullmatch(note)):
        return note, action
    aim = (match['prefix'] or '') + match['tail']
    if not (_WISH.fullmatch(aim) or _NOTE_GOAL.fullmatch(aim)):
        return note, action
    if aim != '忘れないように' and _focus(aim) not in ('share', 'check') and not aim.endswith(
            ('検索したかった', '検索できるように', '検索するために', '読み返したかった',
             '読み返せるように', '読み返すために')):
        return note, action
    return aim, match['item'] + 'を' + action


def _compatible_recording(item, note):
    if item in ('発表の練習', 'スピーチの練習', '音読'):
        return not re.search(r'音程|音のバランス|振り付け', note)
    if item in ('演奏', '歌声'):
        return not re.search(r'話す|発音|立ち方|振り付け', note)
    return True


# In 「仕事帰りに趣味の予定を…」 the first category dates the
# action. Only a noun actually bound to the object identifies its subject.
_TOPICS = ('仕事', '趣味', '学習')
_WRITTEN = ('予定', 'メモ', 'レポート', '原稿', '練習時間', '連絡事項', '持ち物', '持ち物リスト')
_SUBJECT = re.compile(rf'(?P<topic>{"|".join(_TOPICS)})の(?P<object>{"|".join(_WRITTEN)}|資料|教科書|練習)を')
_WHEN = re.compile(r'(?:仕事帰りに|仕事の帰りに|仕事が終わってから|仕事が終わったあとに?|(?:仕事|趣味の集まり|勉強|授業)の(?:あと|後)に?)、?')


def _read(text, *, same_field=True):
    if not 6 <= len(text) <= 100:
        return
    actor = _ME.match(text)
    when = _WHEN.match(text, actor.end() if actor else 0)
    if when:
        text = text[:when.start()] + text[when.end():]
    subject = _SUBJECT.search(text)
    if not (when or subject):
        return _read_body(text, same_field=same_field)
    # Restore the topic only if the complete purpose and act still
    # agree on that very object. Never use the time as the subject.
    if subject:
        text = text[:subject.start()] + text[subject.start('object'):]
    use = _read_body(text, same_field=same_field)
    if not use or not use.explained or use.item not in (*_WRITTEN, '資料', '教科書', '練習'):
        return
    if not subject or use.item == subject['object']:
        return replace(use, subject_topic=subject['topic'] if subject else '',
                       when=when[0].rstrip('、') + '、' if when else '')


def _read_body(text, *, same_field):
    body, first_person = _ME.subn('', text.removesuffix('。'), count=1)
    # 「メモしておいた」is also a completed act. Limit this equivalence
    # to the action, retaining the original evidence and any stated aim.
    body = re.sub(r'(メモ|記録|録音|録画)して(?:おいた|おきました)$',
                  r'\1した', body)
    # A second sentence must explicitly explain the first (or point
    # back to it). A synthetic separator between fields is not evidence.
    linked = (_EXPLANATION.fullmatch(body) or _CONSEQUENCE.fullmatch(body)) if same_field else None
    goal = _GOAL_LAST.fullmatch(body) or _GOAL_FIRST.fullmatch(body)
    if linked and goal and linked['reason'].endswith('た'):
        goal = None
    if goal:
        action, note = goal['action'], goal['goal']
        if goal.re is _GOAL_LAST:
            note = note.removesuffix('する') if note.endswith('ようにする') else note + 'ために'
        if not first_person:
            action = _ME.sub('', action, count=1)
        original = note
        note, action = _note_object(note, action)
        for pattern, past, polite, base in _ACTIONS:
            if (m := pattern.fullmatch(action)) and _fits_goal(note, base, m['object']):
                return _Use(m['medium'], m['particle'], m['object'], past, polite, base, note, True, True,
                            implicit_reminder=note == '忘れないように' and original != note)
        return
    clause = (linked or _THOUGHT.fullmatch(body) or _AFTER.fullmatch(body)
              or _BEFORE.fullmatch(body) or _BECAUSE.fullmatch(body) or _WISH_FOR_OTHERS.fullmatch(body))
    if clause:
        if clause.re is _THOUGHT:
            # したい → したかった, したくない → したくなかった,
            # 見てほしい → 見てほしかった. Do not turn a wish into a result.
            note = clause['wish'][:-1] + 'かった'
        elif clause.re is _WISH_FOR_OTHERS:
            note = clause['wish'] + 'かった'
        elif clause.re is _BECAUSE:
            note = clause['wish'] + ('たくなかった' if clause['negative'] else 'たかった')
        else:
            note = clause['reason']
        action = clause['action']
        if not first_person:
            action = _ME.sub('', action, count=1)
        note, action = _note_object(note, action)
    else:
        note, _, action = body.partition('。')
    # Polite forms can stand alone in the thought field. Normalize only
    # for matching: a separate statement is quoted verbatim, never causal.
    plain = note
    if not clause:
        plain = re.sub(r'いました$', 'いた', re.sub(r'ありました$', 'あった', plain))
        plain = re.sub(r'ありませんでした$', 'なかった', re.sub(r'かったです$', 'かった', plain))
        plain = re.sub(r'使えました$', '使えた', plain)
    familiar = _WISH.fullmatch(plain) or _STATE.fullmatch(plain)
    household = _HOME_STATE.fullmatch(plain)
    recording = clause and next((task for task, rule in _RECORDING_WISH.items() if rule.fullmatch(plain)), None)
    if not (recording or familiar or household or any(rule.fullmatch(plain) for rule in _HOME_REASONS.values())):
        return
    if not clause and not first_person:
        action = _ME.sub('', action, count=1)
    for pattern, past, polite, base in _ACTIONS:
        if m := pattern.fullmatch(action):
            if base in _RECORDING:
                if base != recording or not _compatible_recording(m['object'], note):
                    return
            elif base in _HOME_REASONS:
                if not (household or _HOME_REASONS[base].fullmatch(plain)):
                    return
            elif not familiar:
                return
            elif clause and (clause.re in (_THOUGHT, _WISH_FOR_OTHERS) or linked and _WISH.fullmatch(plain)):
                # Do not promote a separate state to a purpose, or reuse
                # the wish about one object as the reason for another.
                if not _WISH.fullmatch(plain):
                    return
                target = re.search(r'の(予定|支出|出費)を', plain)
                if target and target[1] != m['object']:
                    return
                if base == '読む' and not (plain.startswith(('荷物', '画面')) or plain.endswith('読みたかった')):
                    return
                if base in ('復習する', '勉強する') and not plain.endswith(('復習したかった', '勉強したかった')):
                    return
                if base in ('書く', '記録する', 'メモする') and (
                        plain.startswith(('荷物', '画面')) or plain.endswith(('復習したかった', '勉強したかった'))):
                    return
            medium = _ALIAS.get(m['medium'], m['medium'])
            if linked and plain.endswith((f'{medium}が使えなかった', f'{medium}がなかった')):
                return
            return _Use(m['medium'], m['particle'], m['object'], past, polite, base, note,
                        bool(clause), linked_sentences=bool(linked))


def _analysis(a, b):
    if not (a.explained or b.explained):
        if a.note == b.note:
            return (f'どちらにも「{a.note}」とあります。{a.item}を{a.base}のに、'
                    f'一方では{a.medium}を、もう一方では{b.medium}を使いました。')
        return (a.detail + f'もう一方には「{b.note}」とあり、'
                f'{b.item}を{b.base}のに使ったのは{b.medium}でした。')
    if not (a.explained and b.explained):
        return a.detail + b.detail
    if a.base in _HOME_REASONS:
        if a.note == b.note:
            return (f'{a.medium}で{a.item}を{a.past}ときも、{b.medium}を使ったときも、'
                    f'理由は「{a.note}」と書いています。')
        if a.base == '掃除する':
            return (f'{a.item}の掃除では、{a.note}ときに{a.medium}を、'
                    f'{b.note}ときに{b.medium}を使っています。')
        if a.base == '蒸す':
            return (f'{a.note}ときは{a.medium}で、{b.note}ときは{b.medium}で'
                    f'{a.item}を{a.polite}。')
        return (f'{a.note}ときには{a.medium}を、{b.note}ときには{b.medium}を使って'
                f'{a.item}を{a.polite}。')
    # Reconstruct purpose from the verb the author used. Do not assert
    # that anyone did see the note or the intended use was successful.
    if a.base in ('書く', 'メモする', '記録する'):
        if all(s.note.endswith(('見てほしかった', '見て欲しかった', '見返したかった')) for s in (a, b)) and (
                a.note.endswith('見返したかった') != b.note.endswith('見返したかった')):
            own, other = (a, b) if a.note.endswith('見返したかった') else (b, a)
            return (f'{a.item}を誰が見るかによって、残し方が変わっています。'
                    f'{own.note}ときは{own.medium}を、{other.note}ときは{other.medium}を使いました。')
        if a.base == '書く' and any(s.note.endswith('検索したかった') for s in (a, b)) and any(
                s.note.endswith('振り返りたかった') for s in (a, b)):
            find, reflect = (a, b) if a.note.endswith('検索したかった') else (b, a)
            return (f'{find.medium}{find.particle}{find.item}を書いたのは、{find.note}からです。'
                    f'{reflect.note}ときには{reflect.medium}を選びました。'
                    '書いた内容の探しやすさと、振り返る時間の過ごし方が、道具の選び方に表れています。')
        if all(_WISH.fullmatch(s.note) for s in (a, b)) and a.note != b.note:
            return (f'{a.item}を{a.base}のに、{a.note}ときは{a.medium}を、'
                    f'{b.note}ときは{b.medium}を選んでいます。')
    if a.base == '読む' and any(s.note.startswith('荷物') for s in (a, b)) and any(
            '疲れ' in s.note or '画面' in s.note for s in (a, b)):
        return (f'{a.note}ときには{a.medium}で、{b.note}ときには{b.medium}で{a.item}を読みました。'
                '持ち運ぶときと読むときの、どちらの負担を軽くしたいかが、本の選び方に表れています。')
    return a.detail + b.detail


def _distinct(a, b):
    # The same tool may have been described at different levels of
    # specificity, e.g. a phone and the diary app on that phone.
    left, right = (_ALIAS.get(s, s).removeprefix('冷蔵庫の').removeprefix('スマホの') for s in (a, b))
    if left == right:
        return False
    items = {left, right}
    if all(s.endswith('アプリ') for s in items) and 'アプリ' in items:
        return False
    if any(s.endswith('アプリ') for s in items) and items & {'スマホ', 'タブレット', 'パソコン'}:
        return False
    if ('鍋' in items and all(s.endswith('鍋') for s in items)) or items == {'圧力鍋', '電気圧力鍋'}:
        return False
    if items <= {'ICレコーダー', 'ＩＣレコーダー', 'ボイスレコーダー'} or items == {'ビデオカメラ', 'カメラ'}:
        return False
    if items == {'掃除機', 'ロボット掃除機'} or items == {'蒸し器', 'せいろ'}:
        return False
    if '紙の本' in items and items & {'文庫本', '単行本'}:
        return False
    if '電子書籍' in items and items & {'電子書籍リーダー', 'スマホ', 'タブレット', 'パソコン'}:
        return False
    return True


def _aim(use):
    # A setting or a change of wording alone is not a different purpose.
    if use.goal and _NOTE_GOAL.fullmatch(use.note):
        if use.note == '忘れないように':
            return 'remember'
        if use.note.endswith(('見てもらうために', '読んでもらうために')):
            return 'share'
        if use.note.endswith(('確認できるように', '見返せるように', '読み返せるように',
                              '確認するために', '見返すために', '読み返すために')):
            return 'reread'
    if use.explained and _WISH.fullmatch(use.note):
        for category, ends in (
                ('share', ('見てほしかった', '見て欲しかった', '読んでほしかった', '読んで欲しかった')),
                ('reread', ('見返したかった', '確認したかった', '読み返したかった')),
                ('search', ('検索したかった',)), ('reflect', ('振り返りたかった',))):
            if use.note.endswith(ends):
                return category


def _for_reader(use):
    # A hope that someone else would read it is not confirmation they did.
    who = 'ご自身が' if _aim(use) == 'reread' else ''
    return who + (use.note if use.goal else use.note + 'ので')


def _same_tool(a, b):
    left, right = _aim(a), _aim(b)
    if not left or not right or left == right or a.base not in ('書く', '記録する', 'メモする'):
        return
    pair = (a, b)
    if a.goal or b.goal:
        if {left, right} == {'share', 'remember'}:
            return _reminder_and_reader(pair, [None, None])
        if {left, right} != {'share', 'reread'}:
            return
        titles = [s.purpose if s.goal else s.note for s in pair]
        comparison = _goal_comparison(a, b)
        detail = (f'{_for_reader(a)}、{a.medium}{a.particle}{a.item}を{a.polite}。'
                  f'もう一方では、{_for_reader(b)}、{b.medium}{b.particle}{b.polite}。'
                  '残し方は同じでも、誰に向けて残したかが違っていました。')
        return dict(comparison, title=f'{a.item}を{a.base}目的', criterion=a.summary,
                    description=a.summary + b.detail, detail=detail, edge=PURPOSES_EDGE,
                    choice_titles=titles, flow_titles=titles)
    common = f'どちらのときも、{a.medium}{a.particle}{a.item}を{a.polite}。'
    description = common + f'一方では「{a.note}」、もう一方では「{b.note}」と書いています。'
    detail = (f'{a.medium}{a.particle}{a.item}を{a.base}目的は、二つの場面で違っていました。'
              f'{a.note}ときと、{b.note}ときです。')
    if {left, right} == {'share', 'reread'}:
        detail = (f'{a.note}ときも、{b.note}ときも、{a.medium}{a.particle}{a.item}を{a.polite}。'
                  '同じ方法で残した記録でも、誰に向けて残したかに違いがありました。')
    return dict(title=f'{a.item}を{a.base}目的', criterion=common, description=description,
                detail=detail, edge=PURPOSES_EDGE, labels=[f'{s.note}ので、{s.action}' for s in pair],
                choice_titles=[s.note for s in pair], choice_summaries=[s.summary for s in pair],
                flow_titles=[s.note for s in pair], flow_summaries=[s.detail for s in pair],
                contexts=[['行動の理由', s.note] for s in pair])


def _reminder_and_reader(uses, topics):
    """Two reasons for the same note. Neither implies that someone read it."""
    a, b = uses
    named = all(topics) and a.item in _WRITTEN
    subjects = [_subject(s, t) if named else s.item for s, t in zip(uses, topics, strict=True)]
    captions = [_caption(s, t if named else None) for s, t in zip(uses, topics, strict=True)]
    labels = [s.note + ('、' if s.goal else 'ので、') + caption
              for s, caption in zip(uses, captions, strict=True)]
    titles = captions if captions[0] != captions[1] else [s.note for s in uses]
    lines = []
    for item, s in zip(subjects, uses, strict=True):
        cause = s.note if s.goal else s.note + 'ので、'
        lines.append(f'{item}は、{cause}{s.medium}{s.particle}{s.polite}。')
    reminder = next(i for i, s in enumerate(uses) if _aim(s) == 'remember')
    other = uses[1 - reminder]
    reason = other.purpose if other.goal else other.note + 'から'
    detail = (f'{subjects[reminder]}を忘れないように、{a.medium}{a.particle}{a.polite}。'
              f'{subjects[1 - reminder]}を同じ{a.medium}{a.particle}{a.past}のは、{reason}です。')
    if subjects[0] == subjects[1]:
        detail = (f'{subjects[0]}を忘れないように{a.medium}{a.particle}{a.past}ことがあります。'
                  f'別のときに同じ方法で残したのは、{reason}です。')
    return dict(_goal_comparison(a, b), title=f'{a.item}を{a.medium}{a.particle}{a.past}理由',
                edge=PURPOSES_EDGE, criterion=lines[0], description=''.join(lines), detail=detail,
                labels=labels, choice_titles=titles, flow_titles=titles,
                choice_summaries=lines, flow_summaries=lines, contextual=named)


def _goal_comparison(a, b):
    pair = a, b
    actions = [s.action for s in pair]
    title = f'{a.item}を{a.base}目的と方法'
    criterion = a.summary
    description = criterion + b.detail
    detail = a.detail + b.summary
    if a.goal and b.goal:
        if a.note == b.note:
            detail = (f'{a.item}を{a.base}のに、{a.medium}を使ったときも、{b.medium}を使ったときも、'
                      f'目的は「{a.note}」と書いています。')
        else:
            description = criterion + f'{b.medium}を使ったのは、{b.purpose}です。'
            if a.base in ('勉強する', '復習する'):
                detail = (f'{a.item}を{a.base}のに{a.medium}を使ったのは、{a.purpose}です。'
                          f'{b.medium}を使った目的は「{b.note}」と書いています。')
            elif a.base == '掃除する':
                detail = f'{a.item}の掃除では、{a.note}{a.medium}を、{b.note}{b.medium}を使いました。'
            elif a.particle == b.particle == 'に':
                detail = (f'{a.item}を{a.base}とき、{a.medium}は{a.note}、'
                          f'{b.medium}は{b.note}使いました。')
            else:
                detail = (f'{a.item}を{a.base}とき、{a.note}{a.medium}を使い、'
                          f'{b.note}{b.medium}を使いました。')
    elif not (a.explained and b.explained):
        title = f'{a.item}を{a.base}ときに使ったもの'
    labels = [f'{s.note}、{s.action}' if s.goal else f'{s.note}ので、{s.action}' if s.explained else s.action
              for s in pair]
    return dict(title=title, criterion=criterion, description=description, detail=detail,
                edge=MEDIA_EDGE, labels=labels, choice_titles=actions, flow_titles=actions,
                choice_summaries=[s.summary for s in pair],
                flow_summaries=[s.summary if s.note.endswith('ように') else s.detail for s in pair],
                contexts=[['行動の目的' if s.goal else '行動の理由' if s.explained else '一緒に書いたこと',
                           s.note] for s in pair])


def comparison(explanations):
    if len(explanations) != 2:
        return
    a, b = pair = tuple(_read(text) for text in explanations)
    if not a or not b or (a.item, a.base) != (b.item, b.base):
        return
    if a.base in _RECORDING:
        if a.action == b.action and _audience(a) != _audience(b):
            return dict(_goal_comparison(a, b), edge=PURPOSES_EDGE,
                        choice_titles=[a.note, b.note], flow_titles=[a.note, b.note])
        if _distinct(a.medium, b.medium):
            return _goal_comparison(a, b)
        return
    if a.action == b.action:
        return _same_tool(a, b)
    if not _distinct(a.medium, b.medium):
        return
    if a.goal or b.goal:
        return _goal_comparison(a, b)
    title = f'{a.item}を{a.base}ときに使ったもの'
    if a.base == '読む':
        title = f'{a.item}をどんな形で読んだか'
    elif a.base in ('書く', 'メモする', '記録する'):
        title = f'{a.item}の残し方'
    elif a.base == '掃除する':
        title = f'{a.item}の掃除に使った道具'
    criterion = a.summary
    description = criterion + b.summary
    if a.explained and b.explained:
        criterion = f'{a.item}を{a.base}のに{a.medium}を使ったのは、{a.note}からです。'
        description = criterion + f'{b.note}ときは、{b.medium}{b.particle}{b.polite}。'
        if a.base in _HOME_REASONS:
            criterion = a.summary
            description = criterion + f'{b.medium}を使ったのは、{b.note}からです。'
        elif a.base == '読む':
            criterion = f'{a.note}ので、{a.medium}で{a.item}を読みました。'
            description = criterion + f'{b.note}ときには、{b.medium}を選びました。'
        elif a.base == 'メモする':
            criterion = f'{a.item}は、{a.note}ので{a.medium}{a.particle}メモしました。'
            description = criterion + f'{b.medium}{b.particle}メモしたのは、{b.note}からです。'
        if a.note == b.note:
            criterion = f'{a.item}を{a.base}のに、{a.medium}を使ったときと、{b.medium}を使ったときがあります。'
            description = criterion + f'どちらも、{a.note}からです。'
    if not (a.explained or b.explained):
        criterion = f'{a.item}を{a.base}のに使ったのは、{a.medium}と{b.medium}です。'
        description = criterion + (f'{a.medium}を使った記録には「{a.note}」、'
                                   f'{b.medium}を使った記録には「{b.note}」とあります。')
        if a.note == b.note:
            description = criterion + f'どちらにも「{a.note}」とあります。'
    actions = [s.action for s in pair]
    return dict(title=title, criterion=criterion, description=description, detail=_analysis(a, b), edge=MEDIA_EDGE,
                labels=[f'{s.note}ので、{s.action}' if s.explained else s.action for s in pair],
                choice_titles=actions, choice_summaries=[s.summary for s in pair],
                flow_titles=actions, flow_summaries=[s.detail for s in pair],
                contexts=[['行動の理由' if s.explained else '一緒に書いたこと', s.note] for s in pair])


def _focus(note):
    # Each label below requires the person's own expressed aim. The
    # medium alone cannot tell us who was to see a note, for example.
    if re.search(r'(?:見て|読んで)(?:ほしかった|欲しかった|もらうために)$', note):
        return 'share'
    if note.endswith(('見返したかった', '見返せるように', '見返すために',
                      '確認したかった', '確認できるように', '確認するために')):
        return 'check'
    if '見渡' in note:
        return 'overview'
    if note.startswith('荷物'):
        return 'carry'
    if note.startswith('画面を見'):
        return 'screen'
    if note.startswith(('洗い物', '後片付け')):
        return 'cleanup'
    if note.startswith(('一度にたくさん', '少量だけ', '少しだけ')):
        return 'amount'
    if '起こさな' in note or '起こしたくな' in note:
        return 'sleep'
    if re.search(r'(?:吸い取|集め|を取|も取)', note):
        return 'remove'
    if note.startswith(('電車の中で', '移動中に', '通勤中に')) and '復習' in note:
        return 'travel'
    if note.startswith(('ゆっくり', 'じっくり')) and '復習' in note:
        return 'pace'
    if note.startswith('苦手な') and '覚え' in note:
        return 'practice'


def compare_for_reader(explanations):
    """Describe verified choices without changing the saved comparison used to authenticate them."""
    a, b = (_read(text) for text in explanations)
    if not a or not b or not a.explained or not b.explained or not _distinct(a.medium, b.medium):
        return
    contrast = _contrast(a, b)
    if not contrast:
        return
    heading, why = contrast
    return _reading(a, b, heading, why)


def _contrast(a, b):
    focus = {_focus(a.note), _focus(b.note)}
    if a.base in ('メモする', '書く', '記録する'):
        subject = f'{a.item}のメモ' if a.base == 'メモする' else a.item
        heading = f'{subject}をどこに残したか'
        if focus == {'share', 'check'}:
            why = f'{subject}を誰が見るかによって、残す場所が変わっていました。'
        elif focus == {'overview', 'check'} and any(u.note.startswith(('外出先で', '出先で')) for u in (a, b)):
            why = f'{a.item}をまとめて見渡したいときと、出先で確かめたいときで、書き留める場所が違いました。'
        else:
            return
    elif a.base == '読む' and focus == {'carry', 'screen'}:
        heading = f'{a.item}をどんな形で読んだか'
        why = '持ち運ぶときと読むときで、軽くしたい負担が違っていました。'
    elif a.base in ('蒸す', '炊く') and focus == {'cleanup', 'amount'}:
        heading = f'{a.item}を{a.base}ときに大切にしたこと'
        why = '後片付けのことを考えたときと、一度に作る量を考えたときで、使う道具が変わっていました。'
    elif a.base == '掃除する' and focus == {'sleep', 'remove'}:
        heading = f'{a.item}の掃除で道具を選んだ理由'
        sleeper = next(u.note.split('を起こ')[0] for u in (a, b) if 'を起こ' in u.note)
        why = f'{sleeper}の眠りを気にかけたときと、取り除きたいものに合わせたときで、使った道具が違いました。'
    elif a.base in ('勉強する', '復習する') and focus == {'travel', 'pace'}:
        heading = f'{a.item}の復習の仕方'
        why = '復習する場所を考えたときと、復習のペースを大事にしたときで、使うものが変わっていました。'
    elif a.base in ('勉強する', '復習する') and focus == {'travel', 'practice'}:
        heading = f'{a.item}の勉強の仕方'
        why = '移動中に復習したいときと、苦手なところに取り組みたいときで、使うものが変わっていました。'
    else:
        return
    return heading, why


def _reading(a, b, heading, why):
    # Preserve the order of the two scenes and the distinction between
    # an explicit purpose and a reason. Do not imply either goal was met.
    def scene(use):
        return use.note if use.goal else use.note + 'ときは'

    first = a.summary if a.goal or a.base == '読む' else a.detail
    if a.base in ('書く', 'メモする', '記録する'):
        if a.goal and f'の{a.item}を' in a.note:
            first = f'{a.medium}{a.particle}{a.past}のは、{a.purpose}です。'
        second = f'{scene(b)}、{b.medium}{b.particle}{b.polite}。'
        detail = f'{scene(a)}、{a.medium}{a.particle}{a.polite}。'
    else:
        second = f'{scene(b)}、{b.medium}を選びました。'
        detail = f'{scene(a)}、{a.medium}を選びました。'
    if b.note.endswith('ように'):
        detail += f'{scene(b)}、{b.medium}を使いました。'
    else:
        reason = b.purpose if b.goal else b.note + 'から'
        detail += f'{b.medium}を選んだのは、{reason}です。'
    return heading, first + second, why + detail


# The saved projection does not expose raw category fields. Carry an
# unambiguous topic in each caption and in the checked axis text, never
# in the author's original explanation. These are topics, not locations.
def _subject(use, topic):
    if topic == '学習' and use.item == '資料':
        return '学習用の資料'
    return f'{topic}の{use.item}'


def _caption(use, topic):
    if topic in _TOPICS and use.explained:
        if use.base in _RECORDING or use.item in _WRITTEN or use.item in ('資料', '教科書'):
            return f'{_subject(use, topic)}を{use.medium}{use.particle}{use.past}'
        if use.base in ('勉強する', '復習する'):
            if topic == '学習':
                return f'{use.item}の学習に{use.medium}を使った'
            return f'{topic}で{use.item}を{use.base}のに{use.medium}を使った'
    return use.action


def _topic_sentences(use, topic, *, concise=False):
    caption = _caption(use, topic)
    if caption == use.action:
        if use.base in ('復習する', '勉強する') and '復習したかった' in use.note:
            return (caption, f'{use.note}ので、{use.medium}を選びました。',
                    f'{use.medium}を選んだのは、{use.note}からです。')
        return caption, use.summary, use.detail
    if use.base in ('復習する', '勉強する'):
        introduction = f'{use.item}の学習では' if topic == '学習' else f'{topic}で{use.item}を{use.base}ときは'
        link = use.note if use.goal else use.note + 'ので'
        summary = f'{introduction}、{link}、{use.medium}を使いました。'
        reason = use.purpose if use.goal else use.note + 'から'
        detail = f'{caption}のは、{reason}です。'
        return caption, summary, detail
    subject = _subject(use, topic)
    link = use.note if use.goal else use.note + 'ので'
    summary = f'{subject}は、{link}、{use.medium}{use.particle}{use.polite}。'
    reason = use.purpose if use.goal else use.note + 'から'
    if use.goal and use.note.endswith('ように') and (concise or use.subject_topic):
        summary = f'{subject}は、{use.note}{use.medium}{use.particle}{use.polite}。'
        detail = f'{use.when}{subject}を{use.note}、{use.medium}{use.particle}{use.polite}。'
        return caption, summary, detail
    return caption, summary, f'{use.when}{caption}のは、{reason}です。'


def _both_uses(a, b, left, right):
    if a.goal or b.goal:
        if left == right and a.medium != b.medium:
            first = _topic_sentences(a, left, concise=True)[1]
            link = b.note if b.goal else b.note + 'ので'
            return first + f'{link}、{b.medium}{b.particle}{b.past}こともあります。'
        return _topic_sentences(a, left, concise=True)[2] + _topic_sentences(b, right, concise=True)[1]
    if a.subject_topic or b.subject_topic:
        if (a.medium == b.medium and a.particle == b.particle and left != right and
                all('を' not in u.note and _WISH.fullmatch(u.note) for u in (a, b))):
            return (f'{a.medium}{a.particle}{a.past}のは、{_subject(a, left)}を{a.note}ときと、'
                    f'{_subject(b, right)}を{b.note}ときでした。')
        if left == right and a.note != b.note and all(_WISH.fullmatch(u.note) for u in (a, b)):
            return (f'{_subject(a, left)}は、{a.note.removesuffix("かった")}くて{a.medium}{a.particle}、'
                    f'{b.note.removesuffix("かった")}くて{b.medium}{b.particle}{b.polite}。')
    # One line describes just its two endpoints, even if the paragraph
    # brings together two entries that were not next to one another.
    if a.note == b.note:
        if left == right:
            return (f'{_subject(a, left)}を{a.base}のに、{a.medium}と{b.medium}のどちらも'
                    f'使ったことがあります。どちらを選んだのも、{a.note}からです。')
        return (f'{a.note}とき、{_subject(a, left)}は{a.medium}{a.particle}、'
                f'{_subject(b, right)}は{b.medium}{b.particle}{b.polite}。')
    if a.medium == b.medium:
        return (f'{a.item}を{a.medium}{a.particle}{a.past}のは、'
                f'{left}では{a.note}から、{right}では{b.note}からです。')
    if left == right:
        return (f'{_caption(a, left)}のは、{a.note}からです。'
                f'{b.note}ときには、{b.medium}{b.particle}{b.polite}。')
    return _topic_sentences(a, left)[2] + _topic_sentences(b, right)[1]


def _reading_together(a, b, topic):
    subject = _subject(a, topic)
    if {_aim(a), _aim(b)} == {'reread', 'share'}:
        mine, theirs = (a, b) if _aim(a) == 'reread' else (b, a)
        return (f'{subject}は、誰が見るかによって残し方が変わっていました。'
                f'{mine.note}ときは{mine.medium}{mine.particle}、'
                f'{theirs.note}ときは{theirs.medium}{theirs.particle}{theirs.polite}。')
    if a.base == '読む':
        light, desk = (a, b) if _focus(a.note) == 'carry' else (b, a)
        if (_focus(light.note) == 'carry' and _WISH.fullmatch(light.note)
                and desk.note.endswith('机が使えた')):
            return (f'{subject}を読むときには、持ち運びやすさと、読む場所で使えるものが'
                    f'選び方に表れています。{light.note}ときは{light.medium}で、'
                    f'{desk.note}ときは{desk.medium}で読みました。')


def _audience(use):
    return 'other' if re.match(_LISTENER, use.note) else 'self'


def _recording_text(uses, topics):
    # Keep an explicit wish as a wish, even when the recording itself
    # happened. A category describes the activity, never its cause.
    first = uses[0]
    verb = first.base.removesuffix('する')
    rows = [_topic_sentences(s, t) for s, t in zip(uses, topics, strict=True)]
    titles, summaries, details = map(list, zip(*rows, strict=True))
    labels = [s.note + ('、' if s.goal else 'ので、') + title for s, title in zip(uses, titles, strict=True)]
    tools = [use.medium for use in uses]
    # When the setting and device coincide, the purpose distinguishes the
    # two nodes. Keep one original and one evidence link for each use.
    titles = [label if titles.count(title) > 1 else title for title, label in zip(titles, labels, strict=True)]

    def wish(use):
        return use.note.removesuffix('かった')

    def contrast(i, j):
        a, b = uses[i], uses[j]
        left, right = topics[i], topics[j]
        if left == right:
            if a.goal or b.goal:
                return details[i] + summaries[j]
            if a.medium == b.medium:
                return (f'{left}では、{wish(a)}いときも{wish(b)}いときも、'
                        f'{a.medium}で{a.item}を{a.polite}。')
            # Explicit wishes have already been checked against the
            # recording medium. Keep 聞いてほしい distinct from 聞いた.
            if _audience(a) == 'other':
                return (f'{left}では、{wish(a)}くて{a.medium}で{a.item}を{a.polite}。'
                        f'{wish(b)}いと思ったときには、{b.medium}を使いました。')
            return (f'{left}では、{wish(a)}いときは{a.medium}で、'
                    f'{wish(b)}いときは{b.medium}で{a.item}を{a.polite}。')
        if a.medium == b.medium:
            reasons = [s.purpose if s.goal else s.note + 'から' for s in (a, b)]
            return (f'{a.medium}で{a.item}を{verb}したのは、{left}では{reasons[0]}、'
                    f'{right}では{reasons[1]}です。')
        return details[i] + summaries[j]

    def group(keys):
        pending = list(range(len(keys)))
        sentences = []
        while pending:
            i = pending.pop(0)
            j = next((idx for idx in pending if keys[idx] == keys[i]), None)
            if j is None:
                sentences.append(summaries[i])
            else:
                sentences.append(contrast(i, j))
                pending.remove(j)
        return sentences

    by_setting = group(topics)
    # The crossed comparison requires both purposes in each setting.
    # Never extrapolate a missing case from the other three.
    audiences = [{_audience(use) for use, t in zip(uses, topics, strict=True) if t == topic}
                 for topic in dict.fromkeys(topics)]
    lead = ''
    if len(audiences) == 2 and all(len(aims) == 2 for aims in audiences):
        review = '聞いて' if verb == '録音' else '見て'
        left, right = dict.fromkeys(topics)
        lead = (f'{left}でも{right}でも、自分で確かめたいときと、'
                f'誰かに{review}ほしいときに{verb}していました。')
    detail = lead + ''.join(group(tools))
    if (lead and len(set(tools)) == 2 and len(set(zip(topics, tools))) == 4
            and all(not use.goal for use in uses)):
        i, j = [i for i, tool in enumerate(tools) if tool != tools[0]]
        a, b = uses[i], uses[j]
        detail = (lead + contrast(0, tools.index(tools[0], 1))
                  + f'{a.medium}を使ったときは、{topics[i]}では{wish(a)}い、'
                  f'{topics[j]}では{wish(b)}いという思いがありました。')
    if detail == ''.join(by_setting):
        detail = ''.join(details)
    return dict(title=series_title(first), criterion=by_setting[0], description=''.join(by_setting), detail=detail,
                titles=titles, labels=labels, summaries=summaries, details=details,
                contexts=[['行動の目的', s.note] for s in uses],
                captions=[contrast(i, i+1) for i in range(len(uses)-1)], keys=tools)


def _one_medium(uses, topics):
    """A single medium can serve both a private aim and an intended reader.

    Keep one record per setting and audience. A third record does not
    establish that the same contrast occurred in both settings.
    """
    first = uses[0]
    if (first.item not in _WRITTEN or first.base not in ('メモする', '書く', '記録する')
            or len({s.action for s in uses}) != 1 or len(set(topics)) != 2):
        return
    aims = [_aim(s) for s in uses]
    if not set(aims) <= {'reread', 'remember', 'share'}:
        return
    readers = [aim == 'share' for aim in aims]
    if len(set(zip(topics, readers, strict=True))) != len(uses):
        return
    rows = [_topic_sentences(s, t, concise=True) for s, t in zip(uses, topics, strict=True)]
    titles, summaries, details = (list(col) for col in zip(*rows, strict=True))
    labels = [s.note + ('、' if s.goal else 'ので、') + title for s, title in zip(uses, titles, strict=True)]
    titles = [label if titles.count(title) > 1 else title for title, label in zip(titles, labels, strict=True)]

    def why(s):
        return s.note if s.goal else s.note.removesuffix('かった') + 'くて'

    def aim(s):
        if not s.goal:
            return s.note.removesuffix('かった') + 'い'
        if s.note.endswith('もらうために'):
            return s.note.removesuffix('うために') + 'いたい'
        if s.note.endswith('ように'):
            return s.note + 'したい'
        return re.sub(r'(する|す)ために$', 'したい', s.note)

    def within(indices, *, also=False):
        i, *rest = indices
        if not rest:
            return summaries[i]
        j, = rest
        if also:
            return (f'{_subject(uses[i], topics[i])}も同じ{first.medium}{first.particle}{first.polite}。'
                    f'{aim(uses[i])[:-1]}かったときと、{aim(uses[j])[:-1]}かったときです。')
        return summaries[i] + f'{why(uses[j])}残したこともあります。'

    def across(indices):
        if len(indices) == 1:
            i, = indices
            if readers[i]:
                return f'{_subject(uses[i], topics[i])}は、{why(uses[i])}同じ方法で残したこともあります。'
            return summaries[i]
        i, j = indices
        if readers[i]:
            return (f'人に向けて残すときも、使ったのは同じ{first.medium}です。'
                    f'{topics[i]}では{aim(uses[i])}、{topics[j]}では{aim(uses[j])}という思いがありました。')
        return (f'{_subject(uses[i], topics[i])}は{why(uses[i])}、'
                f'{_subject(uses[j], topics[j])}は{why(uses[j])}、'
                f'どちらも{first.medium}{first.particle}{first.polite}。')

    parts = [within([i for i, t in enumerate(topics) if t == topic], also=bool(index))
             for index, topic in enumerate(dict.fromkeys(topics))]
    detail = ''.join(across([i for i, reader in enumerate(readers) if reader == kind]) for kind in (False, True))
    captions = [within([i, i + 1]) if topics[i] == topics[i + 1] else details[i] + summaries[i + 1]
                for i in range(len(uses) - 1)]
    if (max(map(len, labels)) > 80 or max(map(len, captions)) > 160
            or len(parts[0]) > 160 or max(len(''.join(parts)), len(detail)) > 360
            or max(map(len, summaries + details)) > 120):
        return
    return {
        'title': f'{first.item}を{first.medium}{first.particle}{first.past}理由',
        'criterion': parts[0], 'description': ''.join(parts), 'detail': detail, 'edge': MEDIA_SERIES_EDGE,
        'titles': titles, 'labels': labels, 'summaries': summaries, 'details': details,
        'contexts': [['行動の目的' if s.goal else '選んだ理由', s.note] for s in uses],
        'captions': captions, 'keys': [s.medium for s in uses],
    }


def _purpose_key(use):
    """A different way of naming a check or a listener is not a new reason."""
    if use.base in _RECORDING:
        if _audience(use) == 'self':
            feature = re.search(_RECORDING[use.base][0], use.note)
            if not feature:
                return
            return 'self', feature[0].replace('話すスピード', '話す速さ')
    elif use.item in _WRITTEN and use.base in ('メモする', '書く', '記録する'):
        aim = _aim(use)
        if aim in ('remember', 'reread'):
            return 'self', aim
        if aim != 'share':
            return
    else:
        return
    who = use.note.partition('に')[0]
    return 'other', {'友人': '友達', '友だち': '友達', '子供': '子ども'}.get(who, who)


def _as_wish(use):
    if not use.goal:
        return use.note.removesuffix('かった') + 'い'
    if use.note.endswith('ように'):
        return use.note + 'したい'
    if use.note.endswith('もらうために'):
        return use.note.removesuffix('うために') + 'いたい'
    if use.note.endswith('確かめるために'):
        return use.note.removesuffix('るために') + 'たい'
    return re.sub(r'(する|す)ために$', 'したい', use.note)


def _distinct_purposes(uses, topics):
    """Compare a shared action when more than one aim serves the same audience.

    Keep the individual scenes, even when the prose groups them by reader.
    A second wording for the same aim cannot make a second branch.
    """
    first = uses[0]
    keys = [_purpose_key(s) for s in uses]
    if (len({s.action for s in uses}) != 1 or not all(keys) or len(set(keys)) != len(uses)
            or {key[0] for key in keys} != {'self', 'other'}):
        return
    # A broad audience may include a named one. Do not count them twice.
    others = [who for target, who in keys if target == 'other']
    if len(others) > 1 and 'みんな' in others:
        return
    rows = [_topic_sentences(s, t, concise=True) for s, t in zip(uses, topics, strict=True)]
    actions, summaries, details = (list(col) for col in zip(*rows, strict=True))
    labels = [s.note + ('、' if s.goal else 'ので、') + title for s, title in zip(uses, actions, strict=True)]
    titles = [s.note if s.goal else _as_wish(s) for s in uses]
    method = first.medium + first.particle
    recording = first.base in _RECORDING

    def subject(i):
        if recording:
            return f'{topics[i]}での{first.item}'
        return _subject(uses[i], topics[i])

    def intent(i):
        s = uses[i]
        return s.note if s.goal else s.note.removesuffix('かった') + 'くて'

    def occasions(indices):
        return 'や、'.join(_as_wish(uses[i]) + 'とき' for i in indices)

    def pair(i, j):
        if topics[i] != topics[j]:
            return (f'{subject(i)}は{intent(i)}、{subject(j)}は{intent(j)}、'
                    f'どちらも{method}{first.polite}。')
        if not recording:
            return (f'{subject(i)}は、{intent(i)}{method}{first.polite}。'
                    f'{intent(j)}、書き留めたこともあります。')
        return f'{topics[i]}では、{occasions([i, j])}に、{method}{first.item}を{first.polite}。'

    def paragraph(indices):
        i, *rest = indices
        if not rest:
            return summaries[i]
        j, *tail = rest
        text = pair(i, j)
        if len(tail) == 2:
            text += f'{occasions(tail)}には、{first.past}こともあります。'
        elif tail:
            k, = tail
            if topics[k] != topics[j]:
                text += summaries[k]
            else:
                text += f'{intent(k)}{first.past}こともあります。' if recording else (
                    f'また、{_as_wish(uses[k])}という思いから、{method}{first.polite}。')
        return text

    groups = [[i for i, t in enumerate(topics) if t == topic] for topic in dict.fromkeys(topics)]
    # Compare the concrete aims within each setting first. Then show why
    # the same choice could serve both the writer and an intended audience.
    brief = ''.join(paragraph(group) for group in groups)
    if len(uses) == len(groups) == 3:
        brief = pair(0, 1) + details[2]
    personal = [i for i, key in enumerate(keys) if key[0] == 'self']
    sharing = [i for i, key in enumerate(keys) if key[0] == 'other']
    if recording:
        review = '聞いて' if first.base == '録音する' else '見て'
        purpose = f'自分で確かめたいときにも、人に{review}もらいたいときにも'
    else:
        purpose = '自分のために残すときにも、人に向けて残すときにも'
    if len(groups) == 1:
        if recording:
            detail = (f'{topics[0]}での{first.item}を{method}{first.past}のは、'
                      f'{occasions(personal)}でした。')
        elif len(personal) == 2:
            i, j = personal
            detail = (f'{subject(i)}を{method}{first.past}のは、'
                      f'{uses[i].purpose if uses[i].goal else uses[i].note + "から"}です。'
                      f'{intent(j)}書き残したこともあります。')
        else:
            detail = summaries[personal[0]]
        # The audience changes, the method does not. Name the concrete
        # action without treating an intended audience as an actual one.
        if len(sharing) == 1:
            wish = _as_wish(uses[sharing[0]])
            detail += f'{wish}と思ったときは、同じ{method}{first.polite}。'
        else:
            detail += f'{occasions(sharing)}には、同じ{method}{first.polite}。'
    elif len(uses) == len(groups) == 3 and not recording:
        # Name the shared method only once. Keep each purpose next to
        # its own topic, even if the two personal uses were far apart.
        settings = '、'.join(topics[i] + 'でも' for i in personal + sharing)
        detail = f'{settings}、{first.item}を残すのに使っていたのは同じ{first.medium}でした。'
        own = '、'.join(f'{topics[i]}では{intent(i)}' for i in personal)
        detail += f'{own}、ご自身のために{first.polite}。'
        audience = '、'.join(f'{topics[i]}では{_as_wish(uses[i])}' for i in sharing)
        detail += f'{audience}という思いがありました。'
    else:
        detail = f'{purpose}、同じ{first.medium}を使っていました。'
        detail += paragraph(personal) + paragraph(sharing)
    captions = [pair(i, i + 1) for i in range(len(uses) - 1)]
    criterion = brief.partition('。')[0] + '。'
    if (max(map(len, labels + titles)) > 80 or max(map(len, captions)) > 160
            or len(criterion) > 160 or max(len(brief), len(detail)) > 360
            or max(map(len, summaries + details)) > 120):
        return
    return dict(title=f'{first.item}を{method}{first.past}目的', criterion=criterion,
                description=brief, detail=detail, edge=MEDIA_SERIES_EDGE, titles=titles, labels=labels,
                summaries=summaries, details=details, contexts=[['行動の目的', s.note] for s in uses],
                captions=captions, keys=[s.medium for s in uses])


_STUDY_CONDITIONS = (
    ('机が使えた', '机が使えなかった', '机を使えるかどうか'),
    ('時間があった', '時間がなかった', '時間があるかどうか'),
    ('余裕があった', '余裕がなかった', '余裕があるかどうか'),
    ('電車が空いていた', '電車が混んでいた', '電車の混み具合'),
    ('バスが空いていた', 'バスが混んでいた', 'バスの混み具合'),
)


def _study_aim(use):
    if not (use.goal or use.note.endswith(('復習したかった', '勉強したかった'))):
        return
    if use.note.startswith(('移動中に', '電車の中で', '通勤中に', '出先で')):
        return 'travel'
    if use.note.startswith(('ゆっくり', 'じっくり', '落ち着いて')):
        return 'pace'
    if use.note.startswith(('繰り返し', '何度も')):
        return 'repeat'
    if use.note.startswith(('苦手な', '新しい')) and '覚え' in use.note:
        return 'learn'


def _study_series(uses, topics):
    """Compare the same two conditions in two settings, without filling a missing cell."""
    from itertools import combinations

    first = uses[0]
    task = first.item + 'の' + first.base.removesuffix('する')
    tools = [s.medium for s in uses]
    notes = [s.note for s in uses]
    places = list(dict.fromkeys(topics))
    conditions = list(dict.fromkeys(notes))
    positions = {(topic, note): i for i, (topic, note) in enumerate(zip(topics, notes, strict=True))}
    if (len(places) != 2 or len(conditions) != 2 or len(positions) != len(uses)
            or any(not _distinct(a, b) for a, b in combinations(set(tools), 2))):
        return
    contrast = next((row for row in _STUDY_CONDITIONS if set(row[:2]) == set(notes)), None)
    if contrast:
        conditions = list(contrast[:2])
    else:
        aims = {_study_aim(s) for s in uses}
        if None in aims or len(aims) != 2:
            return

    rows = [_topic_sentences(s, t) for s, t in zip(uses, topics, strict=True)]
    titles, summaries, details = (list(col) for col in zip(*rows, strict=True))
    labels = [s.note + ('、' if s.goal else 'ので、') + title for s, title in zip(uses, titles, strict=True)]
    titles = [label if titles.count(title) > 1 else title for title, label in zip(titles, labels, strict=True)]

    for i, s in enumerate(uses):
        if s.goal:
            details[i] = f'{topics[i]}では、{s.note}{s.medium}で{s.item}を{s.polite}。'

    def when(i):
        return notes[i] if uses[i].goal else notes[i] + 'ときに'

    def condition(i):
        return notes[i] if uses[i].goal else notes[i] + 'とき'

    def compare(i, j):
        a, b = tools[i], tools[j]
        left, right = topics[i], topics[j]
        if left == right:
            if a == b:
                return (f'{left}では、{when(i)}{a}を使いました。'
                        f'{when(j)}、同じ{b}を選びました。')
            return f'{left}では、{when(i)}{a}を、{when(j)}{b}を使いました。'
        if notes[i] == notes[j]:
            if a == b:
                return f'{condition(i)}、{left}でも{right}でも{a}を使いました。'
            return f'{condition(i)}、{left}では{a}を、{right}では{b}を選びました。'
        # Non-adjacent comparisons in the text do not belong on an edge
        # between two other choices. Keep the original pair of reasons.
        return summaries[i] + details[j]

    by_topic = [[positions[t, n] for n in conditions if (t, n) in positions] for t in places]
    by_reason = [[positions[t, n] for t in places if (t, n) in positions] for n in conditions]

    def read_group(indices):
        return compare(*indices) if len(indices) == 2 else summaries[indices[0]]

    brief = ''.join(read_group(pair) for pair in by_topic)
    shared = [pair for pair in by_reason if len(pair) == 2 and tools[pair[0]] == tools[pair[1]]]
    if len(uses) == 3:
        # Only one condition appears in both contexts.
        pair, = [pair for pair in by_reason if len(pair) == 2]
        single, = [pair[0] for pair in by_reason if len(pair) == 1]
        detail = compare(*pair) + details[single]
    elif len(shared) == 2:
        i, j = by_topic[0]
        common = f'{places[0]}でも{places[1]}でも、'
        if tools[i] == tools[j]:
            if contrast:
                brief = (common + f'{task}に使ったのは{tools[i]}でした。'
                         f'{notes[i]}ときも、{notes[j]}ときも選んでいます。')
                detail = (f'{task}に選んだのは、{notes[i]}ときも{notes[j]}ときも{tools[i]}でした。'
                          f'{places[0]}でも{places[1]}でも、この点は変わりませんでした。')
            else:
                brief = read_group(by_reason[0]) + read_group(by_reason[1])
                detail = common + f'{task}には{tools[i]}を使いました。' + compare(i, j)
        else:
            choices = f'{when(i)}{tools[i]}を、{when(j)}{tools[j]}を使いました。'
            brief = choices + common + 'この使い分けは同じでした。'
            basis = contrast[2] if contrast else '何をしたいか'
            detail = (common + f'{task}に何を使うかは、{basis}で分かれていました。'
                      + choices)
    elif len(shared) == 1:
        same, = shared
        other, = [pair for pair in by_reason if pair != same]
        detail = compare(*same) + compare(*other)
        if contrast:
            i = same[0]
            detail = (f'{places[0]}でも{places[1]}でも、{notes[i]}ときの{task}には'
                      f'{tools[i]}を使いました。' + compare(*other))
    else:
        a, b = by_topic
        reverse = tools[a[0]] == tools[b[1]] and tools[a[1]] == tools[b[0]]
        lead = (f'{task}では、{places[0]}と{places[1]}で使い分けが逆になっていました。'
                if reverse else '')
        detail = lead + ''.join(read_group(pair) for pair in by_reason)

    captions = [compare(i, i + 1) for i in range(len(uses) - 1)]
    criterion = brief.partition('。')[0] + '。'
    if (max(map(len, labels + titles)) > 80 or max(map(len, captions)) > 160
            or len(criterion) > 160 or max(len(brief), len(detail)) > 360
            or max(map(len, summaries + details)) > 120):
        return
    return dict(title=series_title(first), criterion=criterion, description=brief, detail=detail,
                edge=MEDIA_SERIES_EDGE, labels=labels, titles=titles, summaries=summaries,
                details=details, contexts=[['行動の目的' if s.goal else '選んだ理由', s.note] for s in uses],
                captions=captions, keys=tools)


def media_series(texts, topics):
    """Keep every evidenced use of one activity within the four-anchor limit."""
    from itertools import combinations

    n = len(texts)
    if not 3 <= n <= 4 or len(topics) != n or any(t not in _TOPICS for t in topics):
        return
    uses = [_read(text) for text in texts]
    if not all(s and s.explained for s in uses) or len({(s.item, s.base) for s in uses}) != 1:
        return
    first = uses[0]
    if any(use.subject_topic and use.subject_topic != topic for use, topic in zip(uses, topics, strict=True)):
        return
    if first.base in ('復習する', '勉強する'):
        return _study_series(uses, topics)
    if first.base not in _RECORDING and (
            (any(s.goal for s in uses) and first.item not in _WRITTEN)
            or first.item not in (*_WRITTEN, '資料', '教科書')
            or first.base not in ('書く', '記録する', 'メモする', '読む')):
        return
    tools = [s.medium for s in uses]
    if len(set(tools)) < 2 and uses[0].base not in _RECORDING:
        return _one_medium(uses, topics) or _distinct_purposes(uses, topics)
    for i, j in combinations(range(n), 2):
        if tools[i] == tools[j]:
            if uses[i].base in _RECORDING and _audience(uses[i]) != _audience(uses[j]):
                continue
            if topics[i] == topics[j] or uses[i].note == uses[j].note:
                return _distinct_purposes(uses, topics)
        elif not _distinct(tools[i], tools[j]):
            return
    if uses[0].base in _RECORDING:
        return dict(_recording_text(uses, topics), edge=MEDIA_SERIES_EDGE)
    rows = [_topic_sentences(s, t, concise=True) for s, t in zip(uses, topics, strict=True)]
    titles, summaries, details = (list(col) for col in zip(*rows, strict=True))
    labels = [s.note + ('、' if s.goal else 'ので、') + title for s, title in zip(uses, titles, strict=True)]

    def contrast(i, j):
        return _both_uses(uses[i], uses[j], topics[i], topics[j])

    def paragraphs(keys):
        remaining = list(range(n))
        sentences = []
        for values in keys:
            for i in remaining[:]:
                if i not in remaining:
                    continue
                j = next((j for j in remaining if i != j and values[i] == values[j]), None)
                if j is not None:
                    sentences.append(contrast(i, j))
                    remaining.remove(i)
                    remaining.remove(j)
        return sentences + [summaries[i] for i in remaining]

    # First show what the person did within each setting. Premium can
    # also connect the same stated aim across settings or the same tool
    # used for different reasons. Never generalise to a permanent trait.
    reasons = [s.note for s in uses]
    parts = paragraphs([topics])
    brief = ''.join(parts)
    detail = ''.join(paragraphs([reasons, tools, topics]))
    if detail == brief:
        detail = ''.join(paragraphs([tools, reasons])) or brief
    captions = [contrast(i, i + 1) for i in range(n - 1)]
    title = series_title(uses[0])
    if (max(map(len, labels + titles)) > 80 or max(map(len, captions)) > 160
            or len(parts[0]) > 160 or max(len(brief), len(detail)) > 360
            or max(map(len, summaries + details)) > 120):
        return
    return dict(title=title, criterion=parts[0], description=brief, detail=detail, edge=MEDIA_SERIES_EDGE,
                titles=titles, labels=labels, summaries=summaries, details=details, keys=tools,
                contexts=[['行動の目的' if s.goal else '選んだ理由', s.note] for s in uses], captions=captions)


def series_title(use):
    if use.base in _RECORDING:
        return f'{use.item}を{use.base.removesuffix("する")}した目的'
    return f'{use.item}を{use.base}ときに選んだものとその理由'


def saved_series(texts, labels):
    topics = []
    for text, label in zip(texts, labels, strict=True):
        use = _read(text)
        if not use:
            return
        start = use.note + ('、' if use.goal else 'ので、')
        topics.append(next((t for t in _TOPICS if start + _caption(use, t) == label), None))
    return media_series(texts, topics)


def _with_topics(pair, uses, topics):
    # Only a pair that already stood on its own qualifies. Equal actions
    # still need different explicit purposes to support their comparison.
    if any(use.subject_topic and use.subject_topic != topic for use, topic in zip(uses, topics, strict=True)):
        return
    if not all(use.explained for use in uses):
        return pair
    if uses[0].base in _RECORDING:
        if not all(topics) or uses[0].action == uses[1].action and topics[0] == topics[1]:
            return pair
        view = _recording_text(uses, topics)
        brief = view['summaries'][0] + view['details'][1]
        return dict(pair, title=view['title'], criterion=view['summaries'][0], description=brief,
                    detail=view['captions'][0], labels=view['labels'], contexts=view['contexts'],
                    choice_titles=view['titles'], flow_titles=view['titles'], choice_summaries=view['summaries'],
                    flow_summaries=view['details'], contextual=True)
    shared = pair['edge'] == PURPOSES_EDGE
    if shared and {_aim(u) for u in uses} == {'remember', 'share'}:
        return _reminder_and_reader(uses, topics)
    if shared and (uses[0].item not in _WRITTEN or not all(topics) or topics[0] == topics[1]
                   or {_aim(u) for u in uses} != {'reread', 'share'}):
        return pair
    reminder = any(use.implicit_reminder for use in uses)
    rows = [_topic_sentences(use, topic, concise=reminder) for use, topic in zip(uses, topics, strict=True)]
    captions, summaries, details = (list(items) for items in zip(*rows, strict=True))
    if captions == pair['choice_titles']:
        return pair
    labels = [f'{use.note}、{caption}' if use.goal else f'{use.note}ので、{caption}'
              for use, caption in zip(uses, captions, strict=True)]
    # Keep the first sentence independently readable, and carry each
    # reason with the matching choice if chronology is reversed.
    contrast = _contrast(*uses)
    title, lead = contrast or (pair['title'], '')
    criterion = details[0]
    description = criterion + summaries[1]
    detail = lead + summaries[0] + details[1]
    if (not shared and any(s.linked_sentences for s in uses) and not any(s.goal for s in uses)
            and all(topics) and topics[0] == topics[1] and all(c != s.action for c, s in zip(captions, uses, strict=True))
            and uses[0].base in ('書く', '記録する', 'メモする', '読む')):
        description = _both_uses(*uses, *topics)
        detail = _reading_together(*uses, topics[0]) or detail
    if (reminder and all(topics) and uses[0].particle == uses[1].particle == 'に'
            and all(use.item in _WRITTEN and use.goal and use.note.endswith('ように') for use in uses)):
        # With two complete purposes the tools and their aims can be
        # compared directly. No claim that anything was in fact remembered.
        a, b = uses
        title = f'{a.item}の残し方'
        criterion = summaries[0]
        description = ''.join(summaries)
        detail = (f'{a.medium}には{_subject(a, topics[0])}を{a.note}、'
                  f'{b.medium}には{_subject(b, topics[1])}を{b.note}、それぞれ{b.polite}。')
    if shared:
        a, b = uses
        title = f'{a.item}を{a.medium}{a.particle}{a.past}理由'
        reason = b.purpose if b.goal else b.note + 'から'
        description = (criterion + f'{_subject(b, topics[1])}も{b.medium}{b.particle}{b.polite}。'
                       f'こちらは、{reason}です。')
        detail = (f'{_subject(a, topics[0])}は、{_for_reader(a)}、{a.medium}{a.particle}{a.polite}。'
                  f'{_subject(b, topics[1])}は、{_for_reader(b)}、{b.medium}{b.particle}{b.polite}。'
                  '残し方は同じでも、誰に向けて残したかが違っていました。')
    if (max(map(len, labels)) > 80 or len(criterion) > 120 or len(description) > 160
            or len(detail) > 360 or max(map(len, details + summaries)) > 120):
        return pair
    return dict(pair, title=title, criterion=criterion, description=description, detail=detail, labels=labels,
                choice_titles=captions, flow_titles=captions, choice_summaries=summaries, flow_summaries=details,
                contextual=True)


def saved_comparison(explanations, labels):
    """Reconstruct only known captions. The caller checks both entire axes and labels."""
    pair = comparison(explanations)
    if not pair or pair['labels'] == labels:
        return pair
    uses = [_read(text) for text in explanations]
    topics = []
    for use, label in zip(uses, labels, strict=True):
        start = use.note + ('、' if use.goal else 'ので、')
        topics.append(next((topic for topic in _TOPICS
                            if start + _caption(use, topic) == label), None))
    return _with_topics(pair, uses, topics)


def _one_topic(material, record, *, subject_topic='', allowed=_TOPICS):
    """Time and place accounts rely on the category alone; a tool use can name a setting."""
    matches = [r.get('selected_categories') for r in material.get('records', ()) if r['record'] == record]
    if len(matches) != 1 or not isinstance(matches[0], list):
        return
    categories = matches[0]
    if subject_topic:
        return subject_topic if subject_topic in categories or not categories else None
    if len(categories) == 1 and categories[0] in allowed:
        return categories[0]


def _pairs(material):
    groups = defaultdict(list)
    def separate(text):
        return _read(text, same_field=False)

    for record, items, text, use in source_entries(material, _read, open_plan=_WANT_LINK, separate=separate):
        topic = _one_topic(material, record, subject_topic=use.subject_topic)
        groups[use.item, use.base].append(((record, items, text), use, topic))
    for group in groups.values():
        entries, uses, topics = (list(column) for column in zip(*group, strict=True))
        if any((use.subject_topic or use.when) and not topic for use, topic in zip(uses, topics, strict=True)):
            continue
        if 3 <= len(entries) <= 4:
            if series := media_series([e[2] for e in entries], topics):
                yield entries, series
        elif len(entries) == 2 and (pair := comparison([e[2] for e in entries])):
            if any(topics):
                pair = _with_topics(pair, uses, topics)
            if pair:
                yield entries, pair


def has_pair(material):
    return any(_pairs(material))


def preview(material, nodes):
    """Preview the RELATIONS question only. Final admission uses reviewed units."""
    # _pairs requires complete original fields and a matching recorded action.
    # Only the entire thought may be pending, never the action or a fragment.
    entries = [row for rows, _ in _pairs(material) for row in rows]
    thoughts = {(f['field'], f['text'])
                for _, items, _ in entries if len(items) == 2 for f in items if f['field_path'] == 'memo'}
    accounts = {items[0]['field']: text for _, items, text in entries
                if len(items) == 1 and _read(text).linked_sentences}

    def pending(unit, peers):
        if unit['source_mode'] == 'RECORDED' and len(unit['unknowns']) == 1:
            item, = unit['unknowns']
            key = item['source_field'], item['source_quote']
            if key in thoughts and dict(field=key[0], quote=key[1]) in unit['evidence']:
                return dict(unit, unknowns=[])
            # The model sometimes selects the same two complete sentences
            # twice and marks one copy as pending. Invite a resolution only
            # for the exact duplicate. The final check still rejects any
            # unresolved citation, including this duplicate.
            evidence = unit['evidence']
            if (key[0] in accounts and len(evidence) == 2
                    and all(e['field'] == key[0] for e in evidence)
                    and key[1] in [e['quote'] for e in evidence]
                    and ''.join(e['quote'] for e in evidence) == accounts[key[0]]
                    and any(other == dict(unit, unknowns=[]) for other in peers)):
                return dict(unit, unknowns=[])
        return unit

    return [dict(n, units=[pending(u, n['units']) for u in n['units']])
            if n['perspective'] == 'SELF' else n for n in nodes]


def _witnessed_use(items, origins, nodes):
    if _witnessed(items, origins, paired=True):
        return True
    if len(items) == 1:
        field, = items
        # A complete two-sentence explanation can have one citation per
        # sentence. Both must come from the same original field.
        body = field['text']
        first, sep, second = body.partition('。')
        use = _read(body)
        if not sep or not (_GOAL_LAST.fullmatch(body.removesuffix('。')) or use and use.linked_sentences):
            return False
        citations = origins.get(field['field'], ())
        return (bool(citations) and all(mode == 'RECORDED' for mode, _ in citations)
                and {q.removesuffix('。') for _, q in citations} == {first, second.strip().removesuffix('。')})
    thought, action = items
    if not (_WANT_LINK.search(thought['text']) or
            re.search(r'(?:たかった|たくなかった)(?:ので|から|ため)、?$', thought['text'])):
        return False
    # One wish-only citation may duplicate the complete reason already
    # recorded with this action. It cannot supply either missing field.
    citations = origins.get(thought['field'], ())
    if (len(citations) != 2 or ('PERSON_WISH', thought['text']) not in citations
            or ('RECORDED', thought['text']) not in citations
            or origins.get(action['field']) != [('RECORDED', action['text'])]):
        return False
    roots = [dict(field=f['field'], quote=f['text']) for f in items]
    return any(n['perspective'] == 'SELF'
               and any(u['source_mode'] == 'RECORDED' and not u['unknowns'] and u['evidence'] in (roots, roots[::-1])
                       for u in n['units'])
               and any(u['source_mode'] == 'PERSON_WISH' and not u['unknowns'] and u['evidence'] == roots[:1]
                       for u in n['units'])
               for n in nodes)


def structures(material, origins, occupied, *, nodes=()):
    from .semantic_admission import _primary_structure_text_key
    for entries, pair in _pairs(material):
        if not all(record not in occupied and _witnessed_use(items, origins, nodes)
                   for record, items, _ in entries):
            continue
        visible = {key: pair[key] for key in ('title', 'criterion', 'description')}
        scenes = [([dict(field=f['field'], quote=f['text']) for f in items], label, text)
                  for (_, items, text), label in zip(entries, pair['labels'], strict=True)]
        yield dict(visible=dict(visible, scope='across_records', node_refs=[]), scenes=scenes,
                   connection=('CONTEXT_CONTRAST', pair['edge']), comparison=pair['edge'] == MEDIA_EDGE,
                   paired_summary=True, **({'shared_action': True} if pair['edge'] == PURPOSES_EDGE else {}),
                   activity_media=True, media_captions=pair.get('captions'), media_keys=pair.get('keys'),
                   factor=_primary_structure_text_key(pair['title']))
