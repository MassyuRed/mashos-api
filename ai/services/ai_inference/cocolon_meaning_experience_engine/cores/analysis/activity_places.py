"""Compare places for one activity, keeping settings distinct from stated reasons."""
from collections import defaultdict
from itertools import combinations
from dataclasses import dataclass
import re


PLACE_EDGE = '同じ行動をした場所と理由'
SETTING_EDGE = '同じ行動をした場所とそのときの状況'
PLACE_EDGES = (PLACE_EDGE, SETTING_EDGE)
_PLACE = (
    r'(?:家|自宅|部屋|自分の部屋|リビング|居間|台所|書斎|庭|中庭|屋上|ベランダ|テラス|'
    r'公園|広場|河原|校庭|体育館|教室|音楽室|練習室|自習室|図書館|図書室|閲覧室|'
    r'喫茶店|カフェ|食堂|学食|休憩室|会議室|職場|会社|学校|駅|スタジオ|ホール|'
    r'外|屋外|室内|屋内|店内|近所の公園|近所のカフェ|近所の図書館)'
    r'(?:の(?:ベンチ|テラス|中庭|窓際|空き教室|図書室|音楽室|練習室|閲覧室|自習室|休憩室|食堂))?')
_SETTING = re.compile(
    rf'{_PLACE}(?:が|は)(?:混んでいた|混雑していた|満席だった|空いていた|空いていなかった|'
    r'寒かった|暑かった|涼しかった|暖かかった|静かだった|騒がしかった|うるさかった|落ち着かなかった|閉まっていた)'
    rf'|{_PLACE}では?(?:集中できなかった|落ち着けなかった|音を出せなかった|練習できなかった|席が空いていなかった)'
    r'|(?:雨|風|雪)が強かった|(?:雨|雪)が降っていた|天気が(?:よかった|良かった|悪かった)')
_TOGETHER = re.compile(
    r'(?:同僚|上司|先輩|後輩|先生|友達|友人|家族)と(?:相談し|話し合い|確認し)ながら'
    r'(?:進め|書き|作業し|勉強し|練習し)たかった')
# "家だとついスマホを見てしまう" describes a reason the writer
# gave, not evidence that using a different room solved the problem.
_DISTRACTION = re.compile(
    rf'(?:(?P<where>{_PLACE})(?:だと|では?))?'
    r'(?:(?:つい|どうしても)?(?:スマホ|スマートフォン|テレビ|動画|SNS)を見てしま(?:う|った)'
    r'|(?:周りの話し声|周りの声|周りの音|周囲の音|生活音|雑音|人目|仕事のメール|スマホの通知|家事)が'
    r'(?:気になる|気になった|気になってしまう)|なかなか集中できなかった|集中できない)')
_QUIET = re.compile(rf'{_PLACE}では?(?:子ども|子供|家族|赤ちゃん)が(?:寝ていた|眠っていた)')
_STUDY = ('勉強した', '勉強をした', '自習した')
# The aim and the completed activity must describe compatible actions.
# A reason for practising an instrument cannot explain a reading session.
_PURPOSES = (
    (r'(?:声に出して(?:覚え|練習し)|発音を練習し|音読し|(?:友達|友人|同級生)と問題を出し合い)', _STUDY),
    (r'(?:声に出して|集中して|時間を気にせずに?|じっくり|静かなところでゆっくり)読み', ('読んだ',)),
    (r'(?:大きな|大きい|広い)画面で(?:確認し|作業し)', ('作業した', '作業をした', '仕事をした', '資料を読んだ')),
    (r'(?:録音|録画)しながら練習し', ('弾いた', '練習した', '練習をした')),
)
_COMPANY = re.compile(
    r'(?:一人でゆっくり|(?:同僚|家族|友人|友達|後輩|先輩)と(?:話し|おしゃべりし)ながら)食べたかった')
_METHOD = re.compile('(?:' + '|'.join(pattern for pattern, _ in _PURPOSES) + ')たかった')
_REASON = re.compile(
    '|'.join(p.pattern for p in (_SETTING, _TOGETHER, _DISTRACTION, _QUIET, _METHOD, _COMPANY)) +
    r'|(?:(?:静かな|涼しい|暖かい|落ち着ける|人の少ない)(?:場所|ところ)で|一人で|ひとりで|ゆっくり|外で)'
    r'(?:本を読み|読み|書き|食べ|集中し|勉強し|練習し|作業し|仕事をし|休み|過ごし)たかった'
    r'|静かに集中したかった|(?:周り|家族|近所)に迷惑をかけたくなかった|(?:人混み|混雑|暑さ|寒さ)を避けたかった')
# Match the activity and its object as a unit. Two different things a
# person read are not evidence of choosing different places for one task.
_ACTIVITIES = (
    (r'(?:本|小説|新聞|雑誌|漫画|資料|教科書)を', '読んだ', '読みました'),
    (r'(?:お?弁当|朝食|昼食|夕食|お昼|ご飯|おにぎり|サンドイッチ)を', '食べた', '食べました'),
    (r'(?:ピアノ|ギター|バイオリン|ヴァイオリン)を', '弾いた', '弾きました'),
    (r'(?:英語|数学|資格試験|試験)の勉強を|(?:英語|数学|国語)を勉強|(?:勉強|作業|練習|自習)|(?:勉強|作業|練習|仕事|宿題|読書|ピアノの練習)を', 'した', 'しました'),
    (r'(?:日記|レポート|手紙|原稿)を', '書いた', '書きました'),
    (r'', '休んだ', '休みました'),
)
_AT = re.compile(rf'(?P<place>{_PLACE})で(?P<activity>[^。、]{{2,24}})')
_ME = re.compile(r'^(?:私|わたし|僕|ぼく|俺|おれ|自分)(?:は|が)[、 ]?')
_BEFORE = re.compile(r'(?P<reason>[^。、]{2,42})(?:ので|ため|から)、?(?P<action>[^。]+)')
_AFTER = re.compile(r'(?P<action>[^。、]{2,42})(?:のは|理由は)、?(?P<reason>[^。、]{2,42})から(?:だ|です)')
# An explicit "because" can follow a completed action in a sentence of
# its own.  Match the whole account, never two neighbouring records.
_EXPLANATION = re.compile(
    r'(?P<action>[^。、\n]{2,42})。[ 　]?(?:(?:なぜなら|理由は)、?)?'
    r'(?P<reason>[^。、\n]{2,42})(?:から(?:だ|です)?|ため(?:だ|です))')
_CONSEQUENCE = re.compile(
    r'(?P<reason>[^。、\n]{2,42})。[ 　]?(?:だから|そのため|その理由で)、?(?P<action>[^。\n]{2,42})')


@dataclass(frozen=True)
class _Scene:
    place: str
    reason: str
    plain: str
    polite: str
    explained: bool = True

    @property
    def wish(self):
        return self.reason.endswith(('たかった', 'たくなかった'))

    @property
    def activity(self):
        return self.place + 'で' + self.plain

    @property
    def label(self):
        return f'{self.reason}ので、{self.activity}' if self.explained else self.activity

    @property
    def detail(self):
        if not self.explained:
            return f'{self.activity}記録には「{self.reason}」とあります。'
        return f'{self.activity}のは、{self.reason}からです。'


# Keep a written intention separate from an achieved result. Only
# a completed, compatible action can finish this open first clause.
_WANT_LINK = re.compile(r'(?:たく(?:なく)?て|たい(?:ので|から)|(?:たい|たくない)と(?:思って|思い|考えて|考え))、?$')
_WANTED = re.compile(
    r'(?P<stem>[^。、]{2,42}?)た(?P<ending>くなくて|くないと(?:思って|思い|考えて|考え)|'
    r'くて|い(?:ので|から)|いと(?:思って|思い|考えて|考え))、?(?P<action>[^。、]+)')


def _wish_scene(body, actor):
    clause = _WANTED.fullmatch(body)
    if not clause:
        return
    reason = clause['stem'].replace('ひとりで', '一人で') + ('たくなかった' if clause['ending'].startswith('くな') else 'たかった')
    if not _REASON.fullmatch(reason):
        return
    action = clause['action'] if actor else _ME.sub('', clause['action'], count=1)
    scene = _activity(action, reason)
    if not scene:
        return
    return _compatible_purpose(scene)


def _compatible_purpose(scene):
    reason = scene.reason
    # An intention to eat is not, by itself, a reason for writing.
    if _METHOD.fullmatch(reason):
        for pattern, endings in _PURPOSES:
            if re.fullmatch(pattern, reason.removesuffix('たかった')):
                return scene if scene.plain.endswith(endings) else None
        return
    if reason.endswith('本を読みたかった') and not scene.plain.startswith('本を'):
        return
    work = ('書いた', '勉強した', '勉強をした', '自習した', '作業した', '作業をした', '練習した', '練習をした', '仕事をした', '宿題をした')
    for wish, endings in (
        ('食べ', ('食べた',)), ('読み', ('読んだ', '読書をした')), ('書き', ('書いた',)),
        ('勉強し', ('勉強した', '勉強をした', '自習した')), ('練習し', ('弾いた', '練習した', '練習をした')),
        ('作業し', work), ('仕事をし', ('仕事をした', '作業した', '作業をした', '書いた')),
        ('進め', work), ('休み', ('休んだ',)), ('集中し', work + ('読んだ', '弾いた', '読書をした')),
    ):
        if reason.endswith(wish + 'たかった'):
            return scene if scene.plain.endswith(endings) else None
    if reason.endswith(('避けたかった', '迷惑をかけたくなかった', '過ごしたかった')):
        return scene


# The sentence between an action and its explanation cannot supply
# either one. Require a return to that very place or the full action.
_ASIDE = re.compile(
    r'(?P<speaker>友人|友達|同僚|先輩|後輩|先生|兄|姉|妹|弟)(?:は|が)「[^「」。！？\n]{1,28}」と(?:言った|話した|言いました|話しました)'
    r'|(?:別の|次の)?(?:会議|授業|打ち合わせ)は(?:午後|午前|夕方|[0-9０-９一二三四五六七八九十]{1,2}時)から(?:だった|でした)')
_RETURN = re.compile(
    r'(?P<owner>私|わたし|僕|ぼく|俺|おれ|自分)?(?(owner)が)'
    r'(?P<target>[^。、]{2,40})(?:のは|理由は)、?(?P<why>[^。、]{2,42})から(?:です|だ)?')


def _returned_place(body):
    parts = body.split('。')
    if len(parts) not in (2, 3):
        return
    action = _ME.sub('', parts[0], count=1)
    last = _RETURN.fullmatch(parts[-1])
    if not last or not _REASON.fullmatch(last['why']):
        return
    if len(parts) == 3:
        aside = _ASIDE.fullmatch(parts[1])
        if (not aside or aside['speaker'] and last['owner'] in (None, '自分')
                or re.search(r'訂正|間違い|誤り|取り消|違う|ではなく', parts[1])):
            return
    scene = _activity(action, last['why'].replace('ひとりで', '一人で'))
    if scene and last['target'] in (scene.place + 'を選んだ', scene.place + 'にした', scene.activity):
        return scene


def _distraction_clause(body):
    # An obstacle at one place does not establish success at another.
    if match := re.fullmatch(rf'(?P<setting>(?P<where>{_PLACE})(?:では?|だと)(?:なかなか)?集中)'
                             r'できなくて、?(?P<action>[^。、]+)', body):
        scene = _activity(_ME.sub('', match['action'], count=1), match['setting'] + 'できなかった')
        if scene and _place_key(scene.place) != _place_key(match['where']):
            return scene


def _lunch(body):
    if not body.startswith('昼休みは'):
        return
    match = _BEFORE.fullmatch(body.removeprefix('昼休みは'))
    if match and _COMPANY.fullmatch(match['reason']):
        scene = _activity(match['action'], match['reason'])
        if scene and scene.plain.endswith('食べた'):
            return scene


def read(text):
    if not 6 <= len(text) <= 100:
        return
    body, actor = _ME.subn('', text.removesuffix('。'), count=1)
    clause = (_AFTER.fullmatch(body) or _EXPLANATION.fullmatch(body)
              or _CONSEQUENCE.fullmatch(body) or _BEFORE.fullmatch(body))
    if clause and _REASON.fullmatch(clause['reason']):
        action = clause['action']
        if not actor:
            action = _ME.sub('', action, count=1)
        scene = _activity(action, clause['reason'].replace('ひとりで', '一人で'))
    else:
        scene = _returned_place(body) or _distraction_clause(body) or _lunch(body)
        if not scene:
            return _wish_scene(body, actor)
    if scene and (distraction := _DISTRACTION.fullmatch(scene.reason)) and distraction['where']:
        if _place_key(distraction['where']) == _place_key(scene.place):
            return
    if scene and scene.wish:
        return _compatible_purpose(scene)
    return scene


def _activity(action, condition, *, explained=True):
    at = _AT.fullmatch(action)
    if not at:
        return
    for obj, plain, polite in _ACTIVITIES:
        if match := re.fullmatch(rf'({obj})(?:{plain}|{polite})', at['activity']):
            return _Scene(at['place'], condition, match[1] + plain, match[1] + polite, explained)


def _setting(text):
    # Only called for separate, complete fields or to verify a saved pair.
    condition, _, action = text.partition('。')
    if not action or len(text) > 100:
        return
    plain = re.sub(r'いました$', 'いた', re.sub(r'かったです$', 'かった', condition))
    if _SETTING.fullmatch(plain):
        return _activity(_ME.sub('', action.removesuffix('。'), count=1), condition, explained=False)


def _single(scene, *, name_place=False):
    criterion = f'{scene.place}で{scene.polite}。'
    title = f'{scene.activity}理由' if name_place else f'{scene.plain}場所と理由'
    return dict(title=title, criterion=criterion,
                description=criterion + f'{scene.reason}からです。')


def verified_place(axis, node):
    if (node['node_kind'] != 'CHOICE_OUTPUT' or node['perspective'] != 'SELF' or node['context']
            or node['unknowns'] or not node['evidence_badge_count']):
        return
    scene = read(node['explanation'])
    if (scene and scene.label == node['title']
            and any(all(axis[key] == value for key, value in _single(scene, name_place=named).items())
                    for named in (False, True))):
        return scene


def _place_key(place):
    name, separator, part = place.partition('の')
    return {'家': '自宅', '外': '屋外', '室内': '屋内'}.get(name, name) + separator + part


def _reason_key(reason):
    # Compare only the place and its predicate. Leave the author's words
    # untouched in the explanation, including the contrastive は.
    if match := re.fullmatch(rf'({_PLACE})(が|は|では?)(.+)', reason):
        place, particle, predicate = match.groups()
        return (_place_key(place), particle.startswith('で'), predicate)
    return reason


def comparison(explanations):
    if len(explanations) != 2:
        return
    a, b = (read(text) or _setting(text) for text in explanations)
    if not a or not b or a.plain != b.plain:
        return
    if a.place != b.place and _place_key(a.place) == _place_key(b.place):
        return
    if not (a.explained and b.explained):
        return _settings_comparison(a, b)
    shared_reason = _reason_key(a.reason) == _reason_key(b.reason)
    if a.place == b.place:
        if shared_reason:
            return
        criterion = f'どちらの場面でも{a.place}で{a.polite}。'
        brief = criterion + f'一方では「{a.reason}」、もう一方では「{b.reason}」と理由を書いています。'
    else:
        criterion = f'一方では{a.place}で、もう一方では{b.place}で{a.polite}。'
        brief = criterion + (f'どちらも、{a.reason}からです。' if shared_reason else a.detail + b.detail)
    detail = f'{a.reason}ので、{a.place}で{a.polite}。もう一方では、{b.reason}ので、{b.place}で{b.polite}。'
    if shared_reason:
        detail = f'{a.place}で{a.plain}ときも、{b.place}で{b.plain}ときも、{a.reason}ことが理由でした。'
    pair = a, b
    if (a.place != b.place and not shared_reason and a.plain.endswith(('書いた', '勉強した', '作業した', '練習した'))
            and all(s.reason.endswith(('集中したかった', '進めたかった', '書きたかった',
                                       '作業したかった', '勉強したかった', '練習したかった')) for s in pair)
            and any(_TOGETHER.fullmatch(s.reason) for s in pair)):
        # The desired way of working explains the choice, not the eventual result.
        criterion = f'{a.plain}場所は、{a.place}と{b.place}でした。'
        brief = f'{a.place}を選んだのは{a.reason}からで、{b.place}を選んだのは{b.reason}からです。'
        detail = 'この二つの場面では、どう作業を進めたいかによって場所を選んでいました。' + a.detail + b.detail
        summaries = [f'{s.reason}ので、{s.place}で{s.polite}。' for s in pair]
        titles = [s.activity for s in pair]
        return dict(title=f'{a.plain}場所と理由', criterion=criterion, description=criterion + brief,
                    detail=detail, edge=PLACE_EDGE, labels=[s.label for s in pair],
                    choice_titles=titles, choice_summaries=summaries, flow_titles=titles,
                    contexts=[['選んだ理由', s.reason] for s in pair], flow_summaries=[s.detail for s in pair])
    return dict(title=f'{a.plain}場所と理由', criterion=criterion, description=brief, detail=detail,
                edge=PLACE_EDGE, labels=[s.label for s in pair], contexts=[['選んだ理由', s.reason] for s in pair],
                flow_summaries=[s.detail for s in pair])


_TOPICS = ('仕事', '学習', '趣味')


# Preserve a multi-selection as one setting of a whole written account.
# It is not a claim about which of its topics caused the choice.
_PLACE_TOPICS = tuple('と'.join(group) for size in range(1, len(_TOPICS)+1) for group in combinations(_TOPICS, size))


def place_topic(topics):
    if (isinstance(topics, list) and 1 <= len(topics) <= len(_TOPICS)
            and all(t in _TOPICS for t in topics) and len(set(topics)) == len(topics)):
        return 'と'.join(t for t in _TOPICS if t in topics)


def _series_topic(material, record):
    matches = [r.get('selected_categories') for r in material.get('records', ()) if r['record'] == record]
    return place_topic(matches[0]) if len(matches) == 1 else None


def _caption(scene, topic):
    if topic in _PLACE_TOPICS and topic not in _TOPICS:
        return f'{topic}に関わる場面で{scene.activity}'
    if topic not in _TOPICS:
        return scene.activity
    if scene.plain in ('作業した', '作業をした'):
        return f'{topic}の作業に選んだ場所は{scene.place}'
    if scene.plain.startswith(('原稿を', 'レポートを', '資料を')):
        obj, _, verb = scene.plain.partition('を')
        return f'{topic}の{obj}を{scene.place}で{verb}'
    if topic == '学習' and scene.plain.endswith('を勉強した'):
        return scene.plain.removesuffix('を勉強した') + 'の学習に選んだ場所は' + scene.place
    return f'{topic}で{scene.plain}場所は{scene.place}'


def _for_purpose(pair, scenes, topics):
    # Settings do not supply a missing reason or a missing branch.
    # The two original actions and reasons were paired before this step.
    a, b = scenes
    if not (a.explained and b.explained
            and (a.reason != b.reason or (all(topics) and topics[0] != topics[1]))
            and (all(s.wish for s in scenes) or all(topics))
            and any(topics)):
        return pair
    captions = [_caption(s, t) for s, t in zip(scenes, topics, strict=True)]
    labels = [f'{s.reason}ので、{caption}' for s, caption in zip(scenes, captions, strict=True)]
    summaries, details = [], []
    shared = a.place == b.place
    same_topic = topics[0] == topics[1]
    for s, topic, caption in zip(scenes, topics, captions, strict=True):
        if caption == s.activity or (same_topic and caption.endswith(s.place)):
            summaries.append(f'{s.reason}ので、{s.place}で{s.polite}。')
            details.append(s.detail)
        elif s.plain in ('作業した', '作業をした'):
            summaries.append(f'{topic}では、{s.reason}ので、{s.place}で作業をしました。')
            details.append(f'{topic}の作業に{s.place}を選んだのは、{s.reason}からです。')
        elif caption.endswith(s.place):
            summaries.append(f'{topic}では、{s.reason}ので、{s.place}で{s.polite}。')
            details.append(f'{topic}で{s.plain}ときに{s.place}を選んだのは、{s.reason}からです。')
        else:
            obj, _, verb = s.polite.partition('を')
            summaries.append(f'{topic}の{obj}は、{s.reason}ので、{s.place}で{verb}。')
            details.append(f'{caption}のは、{s.reason}からです。')
    title = f'{a.activity}理由' if shared else f'{a.plain}場所と理由'
    criterion = details[0]
    description = criterion + summaries[1]
    together = next((s for s in scenes if _TOGETHER.fullmatch(s.reason)), None)
    solo = next((s for s in scenes if s.reason.startswith('一人で')), None)
    if shared:
        lead = f'どちらも{a.place}を選びましたが、理由は違っていました。'
        if together:
            lead = f'同じ{a.place}でも、どんなふうに進めたいかは違っていました。'
    elif together and solo:
        lead = '一人で進めたいときと、人とやりとりしながら進めたいときで、場所を選び分けていました。'
    else:
        lead = ''
    detail = lead + summaries[0] + details[1]
    if same_topic and captions[0].endswith(a.place):
        title = captions[0].removesuffix(a.place).removesuffix('は') + 'と理由'
    if same_topic and not shared:
        criterion = f'{a.place}を選んだのは、{a.reason}からです。'
        description = criterion + f'{b.place}で{b.plain}のは、{b.reason}からです。'
        detail = f'{a.reason}ときは{a.place}で、{b.reason}ときは{b.place}で{b.polite}。'
    if a.reason == b.reason:
        from .activity_series import _lead
        left, right = (_lead(topic).rstrip('、') for topic in topics)
        criterion = f'{left}{a.place}で、{right}{b.place}で{b.polite}。'
        description = criterion + f'どちらも、{a.reason}からです。'
        detail = f'{a.reason}とき、' + criterion
    if not all(s.wish for s in scenes):
        from .activity_series import _condition_readings
        description, detail = _condition_readings(scenes, topics)
        criterion = description.partition('。')[0] + '。'
    if (len(title) > 40 or max(map(len, labels)) > 80 or len(description) > 160 or len(detail) > 360
            or max(map(len, summaries + details)) > 120):
        return pair
    return dict(pair, title=title, criterion=criterion, description=description, detail=detail, labels=labels,
                choice_titles=captions, flow_titles=captions, choice_summaries=summaries, flow_summaries=details)


def place_guidance(material, phase):
    # Only a complete, repeated activity and an unambiguous reason in
    # each record can justify keeping these sentences together.
    entries = list(source_entries(material, read))
    if (len(entries) != len(material['fields']) or len(entries) != 2
            or entries[0][3].plain != entries[1][3].plain
            or not any(_returned_place(e[2].removesuffix('。')) for e in entries)):
        return ''
    if phase == 'PLAN':
        if any('「' in text and scene.activity + 'のは' in text for _, _, text, scene in entries):
            return (' 途中で他の人の発言が挟まれても、本人が同じ行動を繰り返して理由を明記しています。'
                    '先頭の行動と末尾の説明だけを引用し、他人の発言はこの判断の引用に混ぜません。'
                    '各記録のnode一つ、unit一つに、先頭の一文と末尾の一文をそれぞれ別のevidenceとして選びます。')
        return (' 各記録で本人が何をしたかと、同じ場所を選んだ理由を後から説明した文を一緒に読みます。'
                '途中の他者の発言や別の予定を本人の理由にしません。各fieldの全文をそのまま一つの引用にし、'
                '一つの記録にnode一つ、unit一つ、evidence一つを使います。')
    if any('「' in text and scene.activity + 'のは' in text for _, _, text, scene in entries):
        return (' 行動の後の他者の発言は、その人がそう言ったという記録だけです。'
                '発言の内容を事実とみなしたり、本人の希望にしません。'
                'その次に「私が」と書いた文が説明しているのは、最初に本人がした行動の理由です。'
                '同じ箇所の再引用でも、誰の言葉かを変えません。'
                '本人が行動したこと、相手がそう言ったこと、本人が理由を述べたことはそれぞれRECORDEDです。')
    return (' 本人がその場所で実際にした行動と、自分で明記した理由を一緒に記録した箇所は'
            'SELFのCHOICE_OUTPUTでsource_modeはRECORDEDです。途中の他人の話を本人の理由にせず、'
            '希望が実現したかは補いません。')


def _activity_caption(scene, topic):
    # Name the setting once. 「学習で英語を勉強した」 repeats the same
    # information, while 「仕事の資料」 and 「勉強の資料」 distinguish it.
    if topic == '学習' and scene.plain.endswith(_STUDY):
        return scene.activity
    name = '勉強' if topic == '学習' else topic
    if scene.plain.startswith(('資料を', '原稿を', 'レポートを')):
        obj, _, verb = scene.plain.partition('を')
        return f'{name}の{obj}を{scene.place}で{verb}'
    if scene.plain in ('作業した', '作業をした'):
        return f'{scene.place}で仕事をした' if topic == '仕事' else f'{scene.place}で{name}の作業をした'
    if scene.plain.endswith('弾いた') and topic == '趣味':
        return f'{scene.place}で趣味の{scene.plain}'
    if scene.plain.endswith('食べた') and topic == '仕事':
        return f'仕事の日に{scene.activity}'
    return f'{name}のときに{scene.activity}'


def focused_places(scenes, topics):
    """Read a distraction as a reason for this choice, never as a result."""
    if (not 2 <= len(scenes) <= 4 or not all(t in _TOPICS for t in topics)
            or not all(s.explained for s in scenes)
            or not any(_DISTRACTION.fullmatch(s.reason) or _METHOD.fullmatch(s.reason)
                       or _QUIET.fullmatch(s.reason) or _COMPANY.fullmatch(s.reason) for s in scenes)):
        return
    titles = [_activity_caption(s, t) for s, t in zip(scenes, topics, strict=True)]
    if len(set(titles)) != len(titles):
        return
    summaries = [f'{s.reason}ので、{s.place}で{s.polite}。' for s in scenes]
    details = [f'{title}のは、{s.reason}からです。' for title, s in zip(titles, scenes, strict=True)]

    def pair(i, j):
        a, b = scenes[i], scenes[j]
        if topics[i] != topics[j]:
            topic = '勉強' if topics[j] == '学習' else topics[j]
            if b.plain == '資料を読んだ':
                return details[i] + f'{topic}の資料は、{b.reason}ので、{b.place}で読みました。'
            return details[i] + f'{topic}のときは、' + summaries[j]
        if a.reason == b.reason:
            return f'{a.place}で{a.plain}のも、{b.place}で{b.plain}のも、{a.reason}からです。'
        return summaries[i] + f'一方、{b.place}を選んだのは、{b.reason}からです。'

    a, b = scenes[:2]
    captions = [pair(i, i + 1) for i in range(len(scenes) - 1)]
    if len(scenes) == 2:
        brief = captions[0]
        if all(_COMPANY.fullmatch(s.reason) for s in scenes) and topics == ['仕事','仕事']:
            brief = details[0] + summaries[1]
            detail = (f'仕事の日に{a.plain}場所は、{a.place}と{b.place}でした。'
                      f'{a.reason}ときは{a.place}を、{b.reason}ときは{b.place}を選びました。')
        elif topics[0] != topics[1]:
            left, right = ['勉強' if t == '学習' else t for t in topics]
            if a.place == b.place:
                detail = (f'{left}でも{right}でも、{a.place}で{a.polite}。'
                          f'{left}では{a.reason}からで、{right}では{b.reason}からです。')
            elif a.plain.startswith('資料を'):
                detail = (f'{a.reason}ので、{left}の資料は{a.place}で読みました。'
                          f'一方、{right}の資料を読むのに{b.place}を選んだのは、{b.reason}からです。')
            else:
                detail = f'{left}では、' + summaries[0] + f'一方、{right}で{b.place}を選んだのは、{b.reason}からです。'
        else:
            if topics[0] == '趣味':
                brief = details[0] + summaries[1]
            detail = f'{a.place}で{a.plain}のは、{a.reason}からです。'
            detail += (f'{b.reason}ときにも同じ{a.place}を選びました。'
                       if a.place == b.place else '一方、' + summaries[1])
    elif len(set(topics)) == 1 and len(set(s.place for s in scenes)) == len(scenes):
        brief = captions[0] + ''.join(f'{s.reason}ときは、{s.place}を選びました。' for s in scenes[2:])
        detail = details[0] + captions[1] + (details[-1] if len(scenes) == 4 else '')
    else:
        return

    # If a setting named as a distraction was itself chosen for another
    # task method, the two uses of that setting are the interesting contrast.
    if len(set(topics)) == 1:
        for scene in scenes:
            cause = _DISTRACTION.fullmatch(scene.reason)
            if not cause or not cause['where']:
                continue
            alternate = next((s for s in scenes if s.wish and _place_key(s.place) == _place_key(cause['where'])), None)
            if alternate:
                detail = (f'{scene.place}で{scene.plain}のは、{scene.reason}からです。'
                          f'一方、{alternate.reason}ときには、{alternate.place}を選びました。')
                detail += ''.join(f'{s.reason}ときは、{s.place}で{s.polite}。'
                                  for s in scenes if s not in (scene, alternate))
                break
    if max(map(len, captions + [brief])) <= 160 and len(detail) <= 360 and max(map(len, details)) <= 120:
        return dict(plus_reading=brief, premium_reading=detail, titles=titles,
                    summaries=summaries, details=details, reading_captions=captions)


def saved_comparison(explanations, labels):
    # The renderer verifies the complete saved axis, links, order and
    # captions after we reconstruct the same wording from the quotes.
    pair = comparison(explanations)
    if not pair or pair['labels'] == labels:
        return pair
    scenes = [read(text) for text in explanations]
    if len(labels) != 2 or not all(scenes):
        return pair
    topics = [next((t for t in _TOPICS if label == f'{s.reason}ので、{_caption(s, t)}'), None)
              for s, label in zip(scenes, labels, strict=True)]
    result = _for_purpose(pair, scenes, topics)
    if result['labels'] == labels and (view := focused_places(scenes, topics)):
        name = scenes[0].plain
        heading = (name + '場所と理由' if name.endswith(_STUDY) and topics == ['学習', '学習']
                   else result['title'])
        if name.endswith('食べた') and topics == ['仕事','仕事']:
            heading = '仕事の日に' + name + '場所と理由'
        return dict(result, reading_title=heading, plus_reading=view['plus_reading'], detail=view['premium_reading'],
                    choice_titles=view['titles'], flow_titles=view['titles'],
                    choice_summaries=view['summaries'], flow_summaries=view['details'])
    a, b = scenes
    if (result['labels'] == labels and topics[0] and topics[0] == topics[1]
            and a.wish and b.wish and a.place != b.place):
        # Both saved labels identify the same setting. Carry it into the
        # paragraph as well, so it is visible before opening the diagram.
        from .activity_series import _setting_summary
        topic = topics[0]
        brief = _setting_summary(a, topic) + f'{b.reason}ときには、{b.place}を選びました。'
        if a.plain.startswith(('原稿を', '資料を', 'レポートを')):
            obj, _, verb = a.polite.partition('を')
            detail = (f'{topic}の{obj}は、{a.reason}ときに{a.place}で、'
                      f'{b.reason}ときに{b.place}で{verb}。')
        else:
            detail = f'{topic}では、{a.reason}ときは{a.place}で、{b.reason}ときは{b.place}で{b.polite}。'
        if max(len(brief), len(detail)) <= 160:
            return dict(result, plus_reading=brief, detail=detail)
    return result


def _settings_comparison(a, b):
    if a.place == b.place:
        return
    pair = a, b
    actions = [s.activity for s in pair]
    criterion = f'{a.plain}場所は、{a.place}と{b.place}でした。'
    summaries = [f'{s.reason}ので、{s.place}で{s.polite}。' if s.explained else
                 f'「{s.reason}」と書いたときは、{s.place}で{s.polite}。' for s in pair]
    contexts = [['選んだ理由' if s.explained else '一緒に書いたこと', s.reason] for s in pair]
    brief = ''.join(summaries)
    if not a.explained and not b.explained:
        if a.reason == b.reason:
            brief = f'どちらの記録にも「{a.reason}」とあります。'
        else:
            brief = (f'{a.place}で{a.plain}ときには「{a.reason}」、'
                     f'{b.place}で{b.plain}ときには「{b.reason}」と書いています。')
    detail = a.detail + b.detail
    if all(not s.explained and s.reason.startswith((other.place + 'が', other.place + 'は'))
           for s, other in ((a, b), (b, a))):
        detail = (f'{a.place}と{b.place}のどちらで{a.plain}ときも、'
                  'もう一方の場所の様子にも触れています。' + detail)
    return dict(title=f'{a.plain}場所とそのときの状況', criterion=criterion,
                description=criterion + brief, detail=detail,
                edge=SETTING_EDGE, labels=[s.label for s in pair], contexts=contexts,
                choice_titles=actions, choice_summaries=summaries, flow_titles=actions,
                flow_summaries=[s.detail for s in pair])


def source_entries(material, reader, *, open_plan=None, separate=None):
    """Read a whole original sentence, including a confirmed field break."""
    fields = defaultdict(dict)
    for field in material['fields']:
        row = fields[field['record']]
        path = field['field_path']
        if (path in row or field['source_role'] != 'ORIGINAL_INPUT'
                or not field.get('fragment_is_complete_field', True)):
            row['incomplete'] = True
        row[path] = field
    for record, row in fields.items():
        parse, separator = reader, ''
        if set(row) == {'memo', 'memo_action'}:
            thought = row['memo']['text']
            if row['memo']['field'] == row['memo_action']['field']:
                continue
            # An independent situation must never be read as an explicit reason.
            if not (re.search(r'(?:ので|から|ため)、?$', thought) or open_plan and open_plan.search(thought)):
                if not separate or '。' in thought.removesuffix('。'):
                    continue
                parse = separate
                separator = '' if thought.endswith('。') else '。'
            items = [row['memo'], row['memo_action']]
        elif set(row) in ({'memo'}, {'memo_action'}):
            items = list(row.values())
        else:
            continue
        text = separator.join(f['text'] for f in items)
        if scene := parse(text):
            yield record, items, text, scene


def has_activity(material):
    return any(source_entries(material, read, open_plan=_WANT_LINK, separate=_setting))


def preview_repeated_places(material, nodes):
    """Offer RELATIONS a complete purpose to review. Never amend the final evidence."""
    from .activity_series import compare_places

    groups = defaultdict(list)
    for entry in source_entries(material, read, open_plan=_WANT_LINK, separate=_setting):
        groups[entry[3].plain].append(entry)
    pairs = {}
    for entries in groups.values():
        if (not 3 <= len(entries) <= 8
                or len(entries) <= 4 and len({e[3].place for e in entries}) == len(entries)
                or not compare_places([e[2] for e in entries], [_series_topic(material, e[0]) for e in entries])):
            continue
        for _, items, _, _ in entries:
            if len(items) == 2:
                first, second = items
                pairs[first['field']] = [
                    dict(field=f['field'], quote=f['text']) for f in (first, second)]
    if not pairs:
        return nodes

    def preview(unit):
        if unit['source_mode'] == 'RECORDED' and len(unit['unknowns']) == 1:
            item, = unit['unknowns']
            roots = pairs.get(item['source_field'])
            if (roots and item['source_quote'] == roots[0]['quote']
                    and unit['evidence'] in (roots, roots[::-1])):
                return dict(unit, unknowns=[])
        return unit

    return [dict(n, units=[preview(u) for u in n['units']]) if n['perspective'] == 'SELF' else n
            for n in nodes]


def _witnessed(items, origins, *, paired):
    for field in items:
        citations = origins.get(field['field'])
        if citations == [('RECORDED', field['text'])]:
            continue
        # In a paired reading the same complete fact can be cited twice,
        # once alongside a condition and once on its own, without punctuation.
        body = field['text'].removesuffix('。').removesuffix('、')
        if (not paired or not citations or len(items) != 2 or
                any(mode != 'RECORDED' or quote not in (body, field['text']) for mode, quote in citations)):
            return False
    return True


def _witnessed_place(items, origins, nodes):
    # The same purpose may be both part of the recorded action and a
    # separate wish on that node. The latter never supplies the action.
    if len(items) == 2:
        from .activity_media import _witnessed_use
        return _witnessed_use(items, origins, nodes)
    return _witnessed(items, origins, paired=True)


def _quoted_explanation(items, origins, nodes=()):
    # The model may cite the two sentences separately. Keep one complete
    # source in the diagram and require both quotations from the same field.
    if len(items) != 1:
        return False
    field, = items
    text = field['text']
    first, stop, second = text.partition('。')
    citations = origins.get(field['field'])
    if second and citations == [('RECORDED', first + stop), ('RECORDED', second.strip())]:
        return True
    if not citations or not read(text):
        return False
    if any(mode != 'RECORDED' for mode, _ in citations):
        # A written reason may have been classified as the author's
        # judgment. It can explain only the action recorded on this node.
        # A repeated schedule can never stand in for either sentence.
        parts = re.findall(r'[^。]+。?', text)
        if len(parts) != 3 or not _returned_place(text.removesuffix('。')):
            return False
        first, aside, last = parts
        context = _ASIDE.fullmatch(aside.removesuffix('。'))
        if not context:
            return False
        if context['speaker']:
            # If the model grouped a friend's remark and the writer's
            # explanation, the sole unresolved span must be exactly the
            # intervening remark. The writer's own last sentence must
            # independently confirm the same action and its reason.
            # The qualification review may subsequently mark the remark
            # as stated. Its content is still not the writer's own account.
            mode = citations[0][0]
            if mode not in (None, 'RECORDED') or citations != [
                    (mode, first), (mode, aside + last), ('PERSON_JUDGMENT', aside + last)]:
                return False
            unresolved = [dict(source_field=field['field'], source_quote=aside)] if mode is None else []
            root = dict(field=field['field'], quote=aside + last)
            for n in nodes:
                if (n['perspective'] != 'SELF' or n['node_kind'] != 'CHOICE_OUTPUT'
                        or n['title'] != first or len(n['units']) != 2):
                    continue
                action, reason = n['units']
                if (action['source_mode'] == 'RECORDED' and reason['source_mode'] == 'PERSON_JUDGMENT'
                        and action['evidence'] == [dict(field=field['field'], quote=first), root]
                        and action['unknowns'] == unresolved
                        and reason['evidence'] == [root] and not reason['unknowns']):
                    return True
            return False
        if citations != [('RECORDED', first), ('RECORDED', aside),
                         ('PERSON_JUDGMENT', last), ('PERSON_JUDGMENT', aside)]:
            return False
        return any(n['perspective'] == 'SELF' and n['node_kind'] == 'CHOICE_OUTPUT'
                   and n['title'] == first and len(n['units']) == 2
                   and all(not u['unknowns'] and u['source_mode'] == mode and u['evidence'] == [
                       dict(field=field['field'], quote=q) for q in (statement, aside)]
                       for u, (mode, statement) in zip(n['units'], citations[::2], strict=True))
                   for n in nodes)
    # A node can quote the action on its own as well as alongside the
    # explanation. Count complete sentences once. Never use a partial
    # quotation or an unresolved unit to supply the action or reason.
    sentences = re.findall(r'[^。]+。?', text)
    if len(sentences) > 3 or len(set(sentences)) != len(sentences):
        return False
    if len(citations) > len(sentences):
        # Repeated evidence only supports the comparison when the same
        # person reported it on a single node. Never combine separate nodes.
        references = [n for n in nodes if any(e['field'] == field['field']
                      for u in n['units'] for e in u['evidence'])]
        if (len(references) != 1 or references[0]['perspective'] != 'SELF'
                or len(citations) != len(sentences) + 1):
            return False
        units = references[0]['units']
        if (any(u['unknowns'] or u['source_mode'] != 'RECORDED' for u in units)
                or [e for u in units for e in u['evidence']] != [
                    dict(field=field['field'], quote=q) for _, q in citations]):
            return False
    seen = set()
    for _, quote in citations:
        if not quote or quote not in text:
            return False
        seen.update(re.findall(r'[^。]+。?', quote))
    # The quoted remark or schedule in the middle is not part of the
    # comparison. The first and last sentences must each be complete, and
    # the last must explicitly return to the same place. The evidence panel
    # retains the whole field, so both statements can be read in context.
    if (len(sentences) == 3 and _returned_place(text.removesuffix('。'))
            and citations == [('RECORDED', sentences[0]), ('RECORDED', sentences[2])]):
        return True
    return seen == set(sentences)


def _complete_place(items, origins, nodes, scene):
    if _witnessed_place(items, origins, nodes) or _quoted_explanation(items, origins):
        return True
    if len(items) != 1 or not scene.explained:
        return False
    # A complete explanation of one's own past choice may be classified
    # as a personal appraisal. Only the explicitly completed action in
    # "…したのは、…からです" is a fact. The stated aim remains an aim.
    field, = items
    text = field['text']
    if (origins.get(field['field']) != [('PERSON_JUDGMENT', text)]
            or not _AFTER.fullmatch(_ME.sub('', text.removesuffix('。'), count=1))):
        return False
    return any(n['perspective'] == 'SELF' and n['node_kind'] == 'SELF_POSITION'
               and n['title'] == text and len(n['units']) == 1
               and n['units'][0]['source_mode'] == 'PERSON_JUDGMENT' and not n['units'][0]['unknowns']
               and n['units'][0]['evidence'] == [dict(field=field['field'], quote=text)]
               for n in nodes)


def structures(material, origins, occupied, *, nodes=()):
    grouped = defaultdict(list)
    for record, items, text, scene in source_entries(material, read, open_plan=_WANT_LINK, separate=_setting):
        grouped[scene.plain].append((record, items, text, scene))
    for entries in grouped.values():
        # Count even unselected accounts before forming a pair. The
        # model omitting a third occurrence must not change the contrast.
        pair = comparison([item[2] for item in entries]) if len(entries) == 2 else None
        if pair and all(record not in occupied and (_witnessed_place(items, origins, nodes)
                        or _quoted_explanation(items, origins, nodes)) for record, items, _, _ in entries):
            from .activity_media import _one_topic
            topics = [_one_topic(material, e[0]) for e in entries]
            pair = _for_purpose(pair, [e[3] for e in entries], topics)
            visible = {key: pair[key] for key in ('title', 'criterion', 'description')}
            yield _structure(entries, visible, connection=('CONTEXT_CONTRAST', pair['edge']), labels=pair['labels'])
            continue
        if 3 <= len(entries) <= 8 and all(record not in occupied
                and (len(entries) <= 4 or len(items) == 2 or _series_topic(material, record))
                and _complete_place(items, origins, nodes, scene) for record, items, _, scene in entries):
            from .activity_series import compare_places
            series = compare_places([e[2] for e in entries], [_series_topic(material, e[0]) for e in entries])
            if series:
                visible = {key: series[key] for key in ('title', 'criterion', 'description')}
                groups = series.get('groups')
                item = _structure(entries, visible, ('CONTEXT_CONTRAST', PLACE_EDGE),
                                  None if groups else series['labels'])
                if groups:
                    scenes = item['scenes']
                    item['scenes'] = [
                        ([root for j in group for root in scenes[j][0]], label,
                         '\n'.join(scenes[j][2] for j in group))
                        for group, label in zip(groups, series['labels'], strict=True)]
                    item['place_group_sizes'] = [len(g) for g in groups]
                keys = [_place_key(e[3].place) for e in entries[:4]]
                yield dict(item, place_captions=series['captions'], place_keys=keys)
                continue
        # A separate situation that cannot be paired is not a reason.
        # Keep independently supported explanations already available.
        entries = [item for item in entries if item[3].explained]
        if len(entries) not in (1, 3) or any(record in occupied or not (
                _witnessed(items, origins, paired=False) or _quoted_explanation(items, origins))
                for record, items, _, _ in entries):
            continue
        if len(entries) == 3:
            # Each fully supported place can stand on its own. Never turn a
            # subset into a contrast, or split aliases like 家 and 自宅.
            if len({_place_key(item[3].place) for item in entries}) == 3:
                for entry in entries:
                    yield _structure([entry], _single(entry[3], name_place=True))
        else:
            yield _structure(entries, _single(entries[0][3]))


def _structure(entries, visible, connection=None, labels=None):
    from .semantic_admission import _primary_structure_text_key

    scope = 'across_records' if connection else 'in_this_record'
    same_action = bool(connection) and len({entry[3].place for entry in entries}) == 1
    scenes = [([dict(field=f['field'], quote=f['text']) for f in items], labels[i] if labels else s.label, text)
              for i, (_, items, text, s) in enumerate(entries)]
    return dict(visible=dict(visible, scope=scope, node_refs=[]), scenes=scenes, connection=connection,
                comparison=bool(connection) and not same_action, shared_action=same_action,
                paired_summary=bool(connection), activity_places=True,
                factor=_primary_structure_text_key(visible['title']))
