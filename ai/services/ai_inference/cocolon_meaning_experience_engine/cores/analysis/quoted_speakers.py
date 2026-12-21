"""Separate explicitly attributed remarks from the writer's own recorded choice."""
from dataclasses import dataclass
import re

from .consultation_topics import _NAME
from .consultation_turns import _ROLE
from .diary_options import _covers
from .ordinary_choice_evidence import _NAMED_CONTEXT, WrittenChoice, source_context_allows_finite_hints


SPEAKER_EDGE = '会話での発言と自分の判断'
_SELF = r'(?:私|わたし|僕|ぼく|俺|自分)'
_RELATION = rf'(?:{_ROLE}|伯母|叔母|叔父|伯父)'
_QUALIFIED = rf'{_RELATION}の{_NAME}'
_COUNTS = {digit: count for count, digits in enumerate(('三3３', '四4４', '五5５'), 3) for digit in digits}
_ROSTER = re.compile(
    rf'(?P<role>{_RELATION})の(?P<names>{_NAME}(?:[、・と]{_NAME}){{2,4}})の'
    r'(?P<count>[三四五345３４５])人(?:が話した|で話した|で相談した)。')
_GROUP_END = re.compile(r'と(?P<count>[三四五345３４５])人が話した。')
_ROLE_NAME = rf'(?:{_QUALIFIED}|{_RELATION}|{_NAME}|{_SELF})'
_HEAD = re.compile(rf'(?P<topic>{_NAMED_CONTEXT}|待ち合わせ場所|飾り(?:付け)?)(?:の相談(?:では?|。)|の話し合いでは?|の話では?|について)、?')
# An omitted label is an unknown speaker. It never inherits either neighbour.
_COLON = re.compile(rf'(?:(?P<person>{_ROLE_NAME})?[：:])? *(?P<speech>[^。！？「」『』：:\r\n]{{1,54}})(?P<end>[。！？\n]|$)')
_QUOTES = re.compile(rf'(?P<person>{_ROLE_NAME})?(?P<open>「|『)(?P<speech>[^。！？「」『』：:\r\n]{{1,54}})(?P<end>[。！？]?)(?P<close>」|』)')
# Only a complete, attributed turn can contain more than one sentence.
# Nested quotes and speaker labels still need a different reading.
_TURN_QUOTE = re.compile(
    rf'(?P<person>{_ROLE_NAME})?(?P<open>「|『)(?P<speech>[^「」『』：:\r\n]{{1,160}})(?P<close>」|』)')
_BRACKETS = {'「': '」', '『': '』'}
_AFTER = re.compile(
    rf'(?:と(?P<actor>{_ROLE_NAME})[がは](?:言った|話した|答えた|言い|話し|答え)'
    rf'|と(?:言った|話した|答えた)のは(?P<subject>{_ROLE_NAME})(?:だった|だ|で)?'
    rf'|は(?P<owner>{_ROLE_NAME})の発言(?:だった|だ)?)(?=[。、])')
_INDEX = r'(?:最初|最後|前者|後者|[一二三四五1-5１-５](?:つ目|番目|番))'
_REMARK_NUMBER = re.compile(
    rf'(?P<indexes>{_INDEX}(?:と{_INDEX})?|次)(?:の(?:発言|言葉|「(?P<literal>[^「」]{{1,54}})」)|に話したの|に言ったの)?は'
    rf'(?P<actor>{_ROLE_NAME})(?:の(?:発言|言葉))?(?:が言った|が話した|だった|だ|で)?(?P<stop>[。、])')
_IN_ORDER = re.compile(
    rf'(?:発言したのは順に|話したのは順に|発言者は順に|順に|それぞれ)、?'
    rf'(?P<people>{_ROLE_NAME}(?:[、と]{_ROLE_NAME}){{1,4}})(?:の発言)?(?:だった|だ)?。')
_SPEAKER_CHANGE = re.compile(
    rf'(?P<marker>再?訂正[。、：])?(?:(?P<position>{_INDEX})(?:の(?:発言者?|言葉)|に(?:話した|言った)の)?'
    rf'|「(?P<words>[^「」。]{{1,54}})」(?:と(?:話した|言った)の)?)は'
    rf'(?:(?P<old>{_ROLE_NAME})(?:では|じゃ)なく、?)?(?P<new>{_ROLE_NAME})(?:の発言)?(?:だった|だ|でした|です)?(?P<stop>[。、])')
_WITHDRAW = re.compile(
    rf'(?P<undo>(?P<which>{_INDEX})の発言者?の|この|その|直前の|先ほどの|さっきの|今の)?訂正を'
    r'(?:取り消(?:す|した|します|しました)|撤回(?:する|した|します|しました))。')
_INTERJECTION = re.compile(rf'(?:そこで|途中で)?(?P<actor>{_ROLE_NAME})[がもは]、?')
_RETURN = re.compile(
    rf'と(?:(?:話した|言った)(?:(?:後|あと)、?|。)|(?:言い|話し)、)(?:最後に)?(?P<actor>{_ROLE_NAME})[がは]、?(?:もう一度|再び|最後に)?')
_ONE_SUBJECT = re.compile(rf'(?P<actor>{_ROLE_NAME})[はが]、?')
_AFTER_FIRST = re.compile(rf'と(?P<actor>{_ROLE_NAME})[がは](?:言い|話し)、?(?:次に|途中で)?')
_REWORD = (re.compile(r'と(?:言い|話し)、?(?:次に|途中で)?'),
           re.compile(r'と(?:言い換え|言い直し)(?:た(?:後|あと|ところ)|て)?、?(?:最後に|もう一度|再び)?'),
           re.compile(r'(?:と(?:言った|話した|言い直した)|に戻った)。'))
_PURPOSE = re.compile(
    rf'(?P<why>(?:{_NAMED_CONTEXT}|気持ち|混み合う時間|待ち時間|広さ|明るさ|近さ|静かさ|香り)を'
    r'(?:避け|減らし|短くし|確保し|節約し|温め|休め|守り|優先し|確かめ|確認し|使い|伝え|楽しみ|試し|食べ)た)'
    r'(?:かった(?:ので|から)|くて)、?')
# Mixed-script nouns stay bound to their stated topic. A free-text slot
# before the choice verb would also absorb clauses and changes of subject.
_DECIDED = re.compile(
    rf'(?P<item>{_NAMED_CONTEXT}|(?P<dish>おにぎり|お弁当|焼き魚|うどん|そば|ご飯|ごはん)'
    r'|(?P<sign>垂れ幕|懸け幕|のぼり旗|のぼり|立て看板|吊り看板|のれん))'
    r'(?P<form>を選んだ|に決めた|を使うと決めた|にすると決めた)')
_OWNER = re.compile(rf'{_SELF}[はが]、?')
_ORDER = re.compile(r'(?P<first>最初(?:は|に)|初めは|はじめは)|(?P<last>最後(?:は|に)|最終的に(?:は)?|結局)'
                    r'|(?P<continued>その後|そのあと|次(?:は|に)|それから|続いて|今度は)|途中で')
_OPTION_QUESTION = re.compile(r'(?:は(?:どう(?:ですか|かな)?)?|でどう(?:ですか)?)[？?]')
_REVISED = re.compile(r'(?:に決め直した|を選び直した)$')
# A separate completed errand between two turns cannot explain either
# decision. Do not skip an arbitrary sentence, especially a correction.
_ERRAND = re.compile(
    rf'(?:{_SELF}[はが]、?)(?:(?:朝|昼|昼休み|夕方|帰り|休憩中|その間)に、?)?'
    r'(?:(?:郵便局|コンビニ)で(?:荷物|手紙|小包)を(?:送った|出した)|'
    r'図書館で(?:本|雑誌|絵本)を(?:返した|借りた)|'
    r'(?:コンビニ|スーパー|売店)で(?:お茶|水|牛乳|パン|お弁当|コーヒー)を買った|'
    r'(?:お茶|水|コーヒー)を飲んだ|(?:昼食|お昼|昼ご飯)を食べた|休憩を取った)。')
_EXCLUDE = re.compile(r'訂正|書き間違|撤回|仮定|作り話|架空|嘘|誰か|誰が|かもしれ|たぶん|おそらく|多分|らしい')


@dataclass(frozen=True)
class _Conversation:
    topic: str
    remarks: tuple
    item: str
    form: str
    why: str
    inline: bool
    reworded: bool
    corrected: tuple[int, ...]
    withdrawn: tuple[int, ...]
    # A labelled remark followed by the writer's decision, for each turn.
    decisions: tuple[tuple[str, str, str], ...] = ()
    breaks: tuple[int, ...] = ()
    continuations: tuple[int, ...] = ()

    @property
    def action(self):
        return self.item + self.form

    @property
    def people(self):
        return tuple(dict.fromkeys(person for person, _ in self.remarks if person and not re.fullmatch(_SELF, person)))

    @property
    def shared_role(self):
        if len(self.people) > 1 and all(re.fullmatch(_QUALIFIED, p) for p in self.people):
            roles, names = zip(*(p.split('の') for p in self.people))
            if len(set(roles)) == 1:
                return roles[0], names

    @property
    def anonymous(self):
        return any(not p for p, _ in self.remarks)

    @property
    def key(self):
        return self.topic or '・'.join(sorted(self.people))


def candidate(text):
    return ('「' in text or '『' in text) and ('選んだ' in text or '決めた' in text)


def candidate_records(fields):
    # A conversation can be written in the thought field and the writer's
    # choice in the action field. Never link fields from different records.
    quoted, decisions = set(), set()
    for field in fields:
        if field['source_role'] not in ('ORIGINAL_INPUT', 'USER_DEEP_INSIGHT_ANSWER'):
            continue
        text = field['text']
        if field['field_path'] == 'memo' and ('「' in text or '『' in text):
            quoted.add(field['record'])
        if field['field_path'] in ('memo', 'memo_action') and ('選んだ' in text or '決めた' in text):
            decisions.add(field['record'])
    return quoted & decisions


def group_plan_guidance(material):
    """Keep the conversation between the list of names and the decision."""
    import json
    from analysis_plan_source_choices import prepare
    from .semantic_admission import _semantic_qualification_spans

    fields = material['fields']
    if len(fields) != 2 or len(material['records']) != 2:
        return ''
    sentences = {}
    alternating, interruptions = [], {}
    unnamed = extended = False
    for f, record in zip(fields, material['records'], strict=True):
        if (f['record'] != record['record'] or f['source_role'] != 'ORIGINAL_INPUT'
                or f['field_path'] != 'memo' or not f.get('fragment_is_complete_field', True)):
            return ''
        text = f['text']
        head = _HEAD.match(text)
        scene = _read(text)
        if not head or not scene or not (scene.decisions or _ROSTER.match(text, head.end())):
            return ''
        alternating.append(bool(scene.decisions))
        extended |= len(scene.decisions) > 4
        spans = _semantic_qualification_spans(text)
        expected = 2 * len(scene.decisions) + len(scene.breaks) if scene.decisions else 3
        if scene.breaks:
            interruptions[f['field']] = scene.breaks
        unnamed |= scene.anonymous
        if len(spans) != expected or ''.join(spans) != text:
            return ''
        sentences[f['field']] = spans
    if len(set(alternating)) != 1:
        return ''
    _, choices, _ = prepare(material)
    cues = {}
    for (field, cue), quote in choices.items():
        cues.setdefault((field, quote), cue)
    nodes = []
    # A short conversation can cite each complete turn verbatim within
    # the fact limit. A longer one keeps separate sentence references.
    compact = all(len(spans) > 4 and len(''.join(spans)) <= 160 for spans in sentences.values())
    for index, (field, spans) in enumerate(sentences.items(), 1):
        if any((field, sentence) not in cues for sentence in spans):
            return ''
        evidence = [dict(quote=cues[field, sentence], field=field) for sentence in spans]
        # PLAN permits two units per node and four references per unit.
        # Keep the remark and its corresponding decision in one unit.
        size = 4 if len(evidence) > 4 else 2 if all(alternating) else 3
        if interruptions or extended:
            # Keep the unrelated event as an independent citation. Never
            # bridge it with a quote made by joining disjoint passages.
            rows = []
            offset = 0
            gaps = interruptions.get(field, ())
            count = (len(spans) - len(gaps)) // 2
            for turn in range(count):
                passage = spans[offset] + spans[offset + 1]
                rows.append(dict(quote=cues.get((field, passage), passage), field=field))
                offset += 2
                if turn in gaps:
                    rows.append(evidence[offset])
                    offset += 1
            # One citation per complete turn, plus one per intervening
            # event. Split only at a citation boundary, never inside a turn.
            if extended:
                offset = (len(rows) + 1) // 2
            else:
                first = min(2, count - 1)
                offset = first + sum(turn < first for turn in gaps)
            nodes.append(dict(node_id=f'n{index}', units=[dict(evidence=rows[:offset]), dict(evidence=rows[offset:])]))
            continue
        if compact:
            turns = [''.join(spans[i:i + 2]) for i in range(0, len(spans), 2)]
            evidence = [dict(quote=cues.get((field, turn), turn), field=field) for turn in turns]
            size = 2
        nodes.append(dict(node_id=f'n{index}', units=[dict(evidence=evidence[i:i + size])
                                                     for i in range(0, len(evidence), size)]))
    lead = (' 各記録で、相手の発言と本人の判断を二文ずつ順に残します。最後の選択とそれまでの判断を区別します。'
            if all(alternating) else ' 各記録の参加者、実際の発言、本人の選択と理由の三文を順に残します。紹介順を発言順に使いません。')
    if unnamed:
        lead = (' 各記録で、かぎ括弧の発言と、その後に本人が決めたことを順に残します。'
                '話し手が書かれていない発言も、話し手を補わず、原文をそのまま選びます。')
    if interruptions:
        lead += (' 途中の別の出来事は独立した引用として残します。前後の選択の理由にはしません。'
                 '発言とその直後の判断を一組ずつ引用し、各記録を二つのunitsに収めます。')
    elif extended:
        lead += (' 一つの発言とその直後の判断を合わせて一つの引用にします。'
                 '各記録を一つのnodeにし、二つのunitsに分けて順番に残します。')
    elif compact:
        lead += (' 記録ごとに一つのnodeにまとめます。発言と本人の判断をつなげた原文を一組ずつ、'
                 '最初の二組は最初のunit、残りは二つ目のunitに置きます。')
    elif any(len(spans) > 4 for spans in sentences.values()):
        lead += (' 記録ごとに一つのnodeとし、二つのunitsに分けます。発言とその直後の判断を一組として、'
                 '最初の二組は最初のunit、残りは二つ目のunitに置きます。引用は短句をそのまま使い、最初の発言も最後の理由も省きません。')
    if extended:
        # Adjacent turns share a topic and often repeat the same nouns.
        # Show the two exact unit lengths so a new unit continues at the
        # next turn rather than starting over at the first quotation.
        for node in nodes:
            for order, unit in enumerate(node['units'], 1):
                refs = unit['evidence']
                starts = [r['quote'][:8] for r in refs]
                lead += (f" {node['node_id']}の{order}番目のunitは{len(refs)}件。"
                         "各引用の書き出しは順に" + json.dumps(starts, ensure_ascii=False) + "です。")
        lead += (' 以下は今回の原文に対応する引用の全件です。次のunitで冒頭へ戻らず、'
                 '最後に本人が選んだ理由と選択まで、記載順にそれぞれ一度だけ引用してください。')
        # Mirror the spacing used by the constrained decoder without
        # changing any characters inside an original quotation.
        rows = json.dumps(nodes, ensure_ascii=False, indent=0).split('\n')
        return lead + 'nodesは次の通りです。' + ' '.join(rows)
    return (lead + '各文に対応する原文の候補を一度ずつ選ぶと、nodesは次の通りです。'
            + json.dumps(nodes, ensure_ascii=False, separators=(',', ':')))


def node_guidance(material):
    """Disambiguate a quoted wish from a recorded choice on a complete plan."""
    fields = material.get('fields', ())
    if (len(fields) != 2 or len({f['record'] for f in fields}) != 2
            or any(f['source_role'] != 'ORIGINAL_INPUT' or f['field_path'] != 'memo'
                   or not f.get('fragment_is_complete_field', True) for f in fields)):
        return ''
    scenes = [_read(f['text']) for f in fields]
    alternating = all(s and s.decisions for s in scenes)
    if not alternating and (not all(s and not s.inline and s.corrected and s.why and s.form == 'を選んだ' for s in scenes)
                            or not any(len(s.corrected) > 1 or s.withdrawn for s in scenes)):
        return ''
    citations = [(e['field'], e['quote']) for node in material['plan']['nodes']
                 for unit in node['units'] for e in unit['evidence']]
    if not all(_complete_coverage(f['text'], f['field'], citations, s) for f, s in zip(fields, scenes)):
        return ''
    if alternating:
        if any(s.anonymous or s.breaks for s in scenes):
            return (' かぎ括弧の外で本人が順に決めたことと、引用された発言を分けます。'
                    '話し手が書かれていない箇所は、発言が記録された事実だけを残します。話し手を補いません。'
                    '発言の記録、途中の用事、本人がその都度決めたことはRECORDEDです。'
                    '本人が明記した理由だけを、その直後の判断に結びます。別の出来事や発言を動機にしません。')
        return (' 括弧内の「私」はその発言をした人です。発言のあと、括弧の外で本人が決めたことが書かれています。'
                '発言と、その時点での本人の選択はRECORDEDです。途中の判断と最後の判断は別々に読みます。'
                '発言を本人の動機とはみなしません。本人が書いた理由だけを、その直後の選択に結びます。')
    if any(s.withdrawn for s in scenes):
        return (' この会話で取り消したのは発言者についての訂正です。訂正を取り消した箇所は、訂正前の人の発言として読みます。'
                '本人の選択を取り消したことにはなりません。発言の記録と訂正の取り消し、本人が選んだことはRECORDEDです。'
                '最終的に誰が何を言ったか確認できるときはunknownsを空にします。本人が選んだ理由は本人の言葉で確かめます。')
    return (' 今回の会話では、かぎ括弧の「私」はその発言をした人です。発言と話者の訂正は記録された出来事です。'
            '引用の外に「〜たかったので、私は〜を選んだ」とあれば、本人が実際に行った選択とその理由が書かれています。'
            'この場合は発言も選択もRECORDEDです。訂正で明らかになった箇所はunknownsに残しません。'
            '話者の訂正を選択の原因にせず、本人が書いた理由をそのまま読みます。')


def _words(match):
    speech = match['speech'].strip()
    if speech and match['end'] in ('？', '！'):
        speech += match['end']
    return speech


def _resumes(first, other, returned):
    # A named return can omit the role only when that name identifies
    # the original speaker uniquely among the two speakers.
    if returned == first:
        return True
    return bool(re.fullmatch(_QUALIFIED, first) and first.split('の')[1] == returned
                and other.split('の')[-1] != returned)


def _reworded(text):
    # The same person must explicitly resume after an interruption.
    # Never identify a speaker by the wording of a repeated line.
    owner = _ONE_SUBJECT.match(text)
    if owner:
        text = text[owner.end():]
    turns = []
    for i, join in enumerate(_REWORD):
        if not i and not owner:
            join = _AFTER_FIRST
        line = _QUOTES.match(text)
        if (not line or line['person'] or _BRACKETS[line['open']] != line['close']
                or not (words := _words(line)) or not (link := join.match(text, line.end()))):
            return
        if not owner:
            owner = link
        if re.fullmatch(_SELF, owner['actor']) and not re.fullmatch(rf'(?:{_SELF}は)?{_NAMED_CONTEXT}がいい', words):
            return
        turns.append((owner['actor'], words))
        text = text[link.end():]
        if i == 1 and text.startswith('た。') and _INTERJECTION.match(text, 2):
            text = text[2:]
        if i < 2 and len(turns) == i + 1 and (other := _INTERJECTION.match(text)):
            line = _QUOTES.match(text, other.end())
            if (other['actor'] == owner['actor'] or re.fullmatch(_SELF, other['actor'])
                    or not line or line['person'] or _BRACKETS[line['open']] != line['close']
                    or not (said := _words(line)) or not (resume := _RETURN.match(text, line.end()))
                    or not _resumes(owner['actor'], other['actor'], resume['actor'])):
                return
            turns.append((other['actor'], said))
            text = text[resume.end():]
    if turns[0] == turns[-1] and any(p == turns[0][0] and s != turns[0][1] for p, s in turns):
        return tuple(turns), text


def _position(position, count, previous=-1):
    if position == '次':
        return previous + 1 if previous >= 0 else None
    if position in ('前者', '後者'):
        return ('前者', '後者').index(position) if count == 2 else None
    if position in ('最初', '最後'):
        return 0 if position == '最初' else count - 1
    return '一二三四五12345１２３４５'.index(position[0]) % 5


def _attributions(turns, text):
    # A named list must explicitly specify its order and cover the entire
    # quotation. With numbered lines, never fill in an unnamed neighbour.
    if ordered := _IN_ORDER.match(text):
        names = re.split('[、と]', ordered['people'])
        if len(names) != len(turns) or any(p and p != n for (p, _), n in zip(turns, names)):
            return
        return tuple((n, s) for n, (_, s) in zip(names, turns)), text[ordered.end():]
    assigned = set()
    previous = -1
    while mark := _REMARK_NUMBER.match(text):
        for position in mark['indexes'].split('と'):
            index = _position(position, len(turns), previous)
            if index is None:
                return
            if index in assigned or index >= len(turns):
                return
            person, words = turns[index]
            if mark['literal'] and mark['literal'] != words:
                return
            if person and person != mark['actor']:
                return
            turns[index] = mark['actor'], words
            previous = index
            assigned.add(index)
        text = text[mark.end():]
        if mark['stop'] == '、' and not _REMARK_NUMBER.match(text):
            return
    return tuple(turns), text


def _dialogue(text):
    # Two forms: 「母：…。父：…」 and 姉「…」兄「…」, optionally
    # enclosed together in another matching pair of quotation marks.
    closing = _BRACKETS.get(text[:1])
    turns = []
    pattern = _QUOTES
    if closing and _QUOTES.match(text[1:]):
        text = text[1:]
    elif closing and not _QUOTES.match(text):
        pattern = _COLON
        text, end, tail = text[1:].partition(closing)
        if not end:
            return
    else:
        closing = None
    separated = True
    while match := pattern.match(text):
        if pattern == _QUOTES and _BRACKETS[match['open']] != match['close']:
            return
        speech = _words(match)
        if not speech:
            return
        person = match['person'] or ''
        text = text[match.end():].lstrip(' 　')
        if pattern == _QUOTES and not closing and (post := _AFTER.match(text)):
            if person or (turns and not turns[-1][0] and not separated):
                return
            person = post['actor'] or post['subject'] or post['owner']
            text = text[post.end():]
        if not person and re.search(r'(?:言った|話した|伝えた|聞いた|書いた|答えた)$', speech):
            return
        turns.append((person, speech))
        separated = text.startswith(('、', '。'))
        if pattern == _QUOTES and separated and _QUOTES.match(text[1:]):
            text = text[1:]
    if pattern == _COLON:
        if text:
            return
    else:
        if closing and not text.startswith(closing):
            return
        tail = text[1:] if closing else text
    if not 2 <= len(turns) <= 5:
        return
    ending = _GROUP_END.match(tail) or re.match(r'(?:(?:と(?:二人が話した|話していた|メモした|記録した))?。|、)', tail)
    if tail and not ending:
        return
    return _attributions(turns, tail[ending.end():] if ending else '')


def _correct_speakers(turns, tail):
    # Resolve each correction against the speaker at that point in
    # time. Keep the writer's own decision as one uninterrupted sentence.
    changed, withdrawn = [], []
    cursor, decision = 0, ''
    for change in _SPEAKER_CHANGE.finditer(tail):
        if change.start() != cursor:
            if decision or tail[change.start() - 1] != '。':
                return
            decision = tail[cursor:change.start()]
        old, new = change['old'], change['new']
        if not (change['marker'] or old):
            return
        if change['position']:
            index = _position(change['position'], len(turns))
            if index is None or index >= len(turns):
                return
        else:
            matches = [i for i, (_, words) in enumerate(turns) if words == change['words']]
            if len(matches) != 1:
                return
            index, = matches
        actor, words = turns[index]
        if (index in withdrawn or not actor or actor == new or (old and actor != old)
                or (index in changed and not old)
                or (index not in changed and (change['marker'] or '').startswith('再'))
                or re.fullmatch(_SELF, actor) or re.fullmatch(_SELF, new)):
            return
        cursor = change.end()
        if change['stop'] == '、' and not _SPEAKER_CHANGE.match(tail, cursor):
            return
        # Undo only the immediately preceding speaker change. An unqualified
        # withdrawal cannot choose between several corrections.
        if undo := _WITHDRAW.match(tail, cursor):
            if undo['which']:
                if index in changed or _position(undo['which'], len(turns)) != index:
                    return
            elif changed and undo['undo'] != '直前の':
                return
            withdrawn.append(index)
            cursor = undo.end()
        else:
            turns = turns[:index] + ((new, words),) + turns[index + 1:]
        changed.append(index)
    if decision and cursor != len(tail):
        return
    return turns, decision or tail[cursor:], tuple(changed), tuple(withdrawn)


def _read(text):
    if not candidate(text) or len(text) > 640:
        return
    head = _HEAD.match(text)
    passage = text[head.end():] if head else text
    if head and passage.count('。') >= 4 and (scene := _alternating_choices(head['topic'], passage)):
        return scene
    if len(text) > 240:
        return
    roster = _ROSTER.match(passage)
    if roster:
        passage = passage[roster.end():]
    reworded = _reworded(passage)
    parsed = reworded or _dialogue(passage)
    if not parsed:
        return
    turns, tail = parsed
    if _EXCLUDE.search(text.removesuffix(tail)) or not (resolved := _correct_speakers(turns, tail)):
        return
    turns, tail, corrected, withdrawn = resolved
    if _EXCLUDE.search(tail) or reworded and corrected:
        return
    if roster:
        # A list identifies the group. Only the labels attached to each
        # remark, or an explicit attribution, identify its speaker.
        names = re.split('[、・と]', roster['names'])
        count = _COUNTS[roster['count']]
        prefix = roster['role'] + 'の'
        if (len(names) != count or len(set(names)) != count
                or {p.removeprefix(prefix) for p, _ in turns} != set(names)):
            return
        turns = tuple((prefix + p.removeprefix(prefix), words) for p, words in turns)
    # Never count a bare role or a bare name as a separate person from
    # someone introduced with that role and name in this conversation.
    people = {person for person, _ in turns if person}
    named = set()
    for person in people:
        if re.fullmatch(_QUALIFIED, person):
            role, name = person.split('の')
            if role in people or name in people or name in named:
                return
            named.add(name)
    # The head count must hold *after* assigning and correcting labels.
    if ending := _GROUP_END.search(passage):
        count = _COUNTS[ending['count']]
        if len(people) != count or any(not p for p, _ in turns):
            return
    if 'と二人が話した。' in passage:
        named = {p for p, _ in turns if p}
        if len(named) > 2 or len(named) + sum(not p for p, _ in turns) < 2:
            return
    speakers = {p for p, _ in turns if p and not re.fullmatch(_SELF, p)}
    # When the writer rephrased a preference, the completed choice must
    # be stated separately in their own voice, after the conversation.
    own = {(p, s) for p, s in turns if not reworded and re.fullmatch(_SELF, p)}
    if len(own) + bool(tail) != 1 or tail and not tail.endswith('。'):
        return
    if (not speakers and not head) or (not reworded and all(re.fullmatch(_SELF, p) for p, _ in turns)):
        return
    topic = head['topic'] if head else ''
    decision = next(iter(own))[1] if own else tail[:-1]
    if choice := _choice(topic, decision, speakers, bool(tail)):
        item, form, why = choice
        return _Conversation(topic, turns, item, form, why, bool(own), bool(reworded), corrected, withdrawn)


def _choice(topic, decision, speakers, require_owner):
    before = _OWNER.match(decision)
    if before:
        decision = decision[before.end():]
    why = ''
    if purpose := _PURPOSE.match(decision):
        why = purpose['why'] + 'かった'
        decision = decision[purpose.end():]
    after = _OWNER.match(decision)
    if (before and after) or (require_owner and not (before or after)):
        return
    if after:
        decision = decision[after.end():]
    action = _DECIDED.fullmatch(decision)
    if not action or not source_context_allows_finite_hints(*speakers, topic, why, decision):
        return
    if action['dish'] and (topic not in ('食事', '朝食', '昼食', '夕食', '昼飯', '夕飯', 'ランチ', 'ディナー', '献立')
                           or action['form'] == 'を使うと決めた'):
        return
    if action['sign'] and topic not in ('入口', '会場', '会場の入口', '店頭', '受付', '展示', '装飾', '幕', '看板', '掲示', '案内板'):
        return
    return action['item'], action['form'], why


def _attributed_line(line):
    owner = _ONE_SUBJECT.match(line)
    speech = _TURN_QUOTE.match(line, owner.end() if owner else 0)
    if not speech or _BRACKETS[speech['open']] != speech['close']:
        return
    words = speech['speech'].strip().removesuffix('。')
    if not words.strip('。！？'):
        return
    tail = line[speech.end():]
    if owner and not speech['person'] and tail in ('と言った。', 'と話した。', 'と答えた。'):
        person = owner['actor']
    elif not owner and tail == '。':
        person = speech['person'] or ''
    elif (not owner and not speech['person'] and (post := _AFTER.match(tail))
          and tail[post.end():] == '。' and not post[0].endswith(('言い', '話し', '答え', 'で'))):
        person = post['actor'] or post['subject'] or post['owner']
    else:
        return
    if not re.fullmatch(_SELF, person):
        return person, words


def _alternating_choices(topic, passage):
    """Track only complete alternating turns. Never inherit a missing speaker or motive."""
    from analysis_plan_source_choices import _outer_sentences

    if _EXCLUDE.search(topic + passage) or not passage.endswith('。'):
        return
    source = _outer_sentences(passage)
    if ''.join(source) != passage or not all(line.endswith('。') for line in source):
        return
    lines, gaps = [], []
    for index, line in enumerate(source):
        if _ERRAND.fullmatch(line):
            if not lines or len(lines) % 2 or index == len(source) - 1 or len(lines) // 2 - 1 in gaps:
                return
            gaps.append(len(lines) // 2 - 1)
        else:
            lines.append(line)
    # The two PLAN units can hold at most eight complete quoted passages.
    if len(lines) < 4 or len(lines) % 2 or len(lines) // 2 + len(gaps) > 8:
        return
    remarks, choices, continuations = [], [], []
    for i in range(0, len(lines), 2):
        if not (remark := _attributed_line(lines[i])):
            return
        remarks.append(remark)
        decision = lines[i + 1][:-1]
        last = i + 2 == len(lines)
        owner = _OWNER.match(decision)
        offset = owner.end() if owner else 0
        order = _ORDER.match(decision, offset)
        if order:
            if (order['first'] and i) or (order['last'] and not last):
                return
            decision = decision[:offset] + decision[order.end():].removeprefix('、')
        revision = _REVISED.search(decision)
        if revision:
            if not choices:
                return
            form = 'に決めた' if revision[0].startswith('に') else 'を選んだ'
            decision = decision[:revision.start()] + form
        if last and not (revision or order and order['last']):
            return
        choice = _choice(topic, decision, (remark[0],), True)
        # Only a revision between two explicit decisions can omit its
        # subject. The anonymous question must name just that option.
        # A speaker, an intervening errand or a motive breaks this link.
        if (not choice and choices and not last and not remark[0] and revision
                and order and order['continued'] and len(choices) - 1 not in gaps):
            choice = _choice(topic, decision, (), False)
            if (not choice or choice[2] or not remark[1].startswith(choice[0])
                    or not _OPTION_QUESTION.fullmatch(remark[1], len(choice[0]))):
                return
            continuations.append(len(choices))
        if not choice or choices and choices[-1][0] == choice[0]:
            return
        item, form, why = choice
        # Keep the literal reason available to the flow diagram.
        if why and why not in decision:
            why = why.removesuffix('かった') + 'くて'
            if why not in decision:
                return
        choices.append((item, revision[0] if revision else form, why))
    people = {p for p, _ in remarks if p}
    # The conversation can open with an uncredited remark. Only named
    # participants establish distinct people; each choice still needs its
    # own writer outside the quotation or a bounded continuation.
    unnamed_tail = remarks[0][0] and len(remarks) >= 3 and not any(p for p, _ in remarks[1:])
    if ((len(people) < 2 and not unnamed_tail)
            or any(re.fullmatch(_QUALIFIED, p) for p in people)):
        return
    item, form, why = choices[-1]
    return _Conversation(topic, tuple(remarks), item, form, why, False, False, (), (),
                         tuple(choices), tuple(gaps), tuple(continuations))


def preview(fields, nodes):
    """Ask RELATIONS about a fully quoted candidate. OPEN still blocks admission."""
    whole = {(f['field'], f['text']) for f in fields if f['field_path'] == 'memo'
             and f.get('fragment_is_complete_field', True) and _read(f['text'])}

    def pending(unit):
        if (unit['source_mode'] == 'RECORDED' and unit['unknowns']
                and all((u['source_field'], u['source_quote']) in whole for u in unit['unknowns'])):
            return dict(unit, unknowns=[])
        return unit

    return [dict(n, units=[pending(u) for u in n['units']]) if n['perspective'] == 'SELF' else n for n in nodes]


def repeated_choice_wish(node, unit, field):
    # A second unit can cite exactly the same completed choice as a wish.
    # Rely only on an independent recorded citation in the same self node.
    if (unit['source_mode'] != 'PERSON_WISH' or field['field_path'] != 'memo' or field['source_role'] != 'ORIGINAL_INPUT'
            or node['perspective'] != 'SELF' or unit['unknowns'] or len(unit['evidence']) != 1
            or not field.get('fragment_is_complete_field', True)):
        return False
    root, = unit['evidence']
    text = field['text']
    scene = _read(text)
    return bool(scene and scene.why and not scene.inline and scene.action in root['quote']
                and text.endswith(root['quote']) and text.count(root['quote']) == 1
                and any(u['source_mode'] == 'RECORDED' and not u['unknowns'] and root in u['evidence']
                        for u in node['units']))


def _complete_coverage(text, number, citations, scene):
    from .semantic_admission import _semantic_qualification_spans

    unique = _semantic_qualification_spans(text)
    if ''.join(unique) == text:
        return all(_covers(text, number, sentence, citations) for sentence in unique)
    if scene.decisions and (scene.anonymous or scene.breaks):
        return False  # A duplicate cannot settle the position of an unnamed remark or a break.
    # The PLAN menu omits identical standalone sentences. Verify every
    # occurrence against the uninterrupted original. Only complete quoted
    # remarks without a self label may repeat outside the menu. A decision, a reason
    # or a different line must still have its own literal citation.
    from analysis_plan_source_choices import _outer_sentences
    sentences = _outer_sentences(text)
    if ''.join(sentences) != text:
        return False
    repeated = False
    for sentence in sentences:
        if sentence in unique:
            if scene.topic and sentence == scene.topic + 'の相談。':
                continue
            if not _covers(text, number, sentence, citations):
                return False
            continue
        line = _QUOTES.match(sentence)
        if not line:
            return False
        person = line['person'] or ''
        rest = sentence[line.end():]
        if post := _AFTER.match(rest):
            if person:
                return False
            person = post['actor'] or post['subject'] or post['owner']
            rest = rest[post.end():]
        if rest not in ('', '。') or re.fullmatch(_SELF, person):
            return False
        # The first occurrence may have a topic prefix. A longer name
        # containing this speaker's name is not another occurrence.
        if scene.remarks.count((person, _words(line))) < 2:
            return False
        repeated = True
    return repeated and any(scene.action in q for _, q in citations)


def speaker_choice(record, fields, origins):
    if set(fields) not in ({'memo'}, {'memo', 'memo_action'}):
        return
    parts = [fields['memo']]
    if 'memo_action' in fields:
        # The complete choice must stand on its own, in the writer's
        # voice. Never finish a sentence or open quotation across fields.
        action, decision = fields['memo_action']
        undo = _WITHDRAW.match(decision)
        choice = decision[undo.end():] if undo else decision
        if (not parts[0][1].endswith('。') or choice.count('。') != 1 or not choice.endswith('。')
                or '「' in decision or '『' in decision
                or any(field['source_role'] != 'ORIGINAL_INPUT' or field.get('record') != record
                       for field in (parts[0][0], action))):
            return
        parts.append((action, decision))
    scene = _read(''.join(text for _, text in parts))
    if not scene or len(parts) == 2 and not decision.endswith(scene.action + '。'):
        return
    roots = []
    for field, text in parts:
        number = field['field']
        readings = origins.get(number, ())
        if (field['source_role'] not in ('ORIGINAL_INPUT', 'USER_DEEP_INSIGHT_ANSWER')
                or not field.get('fragment_is_complete_field', True) or field['text'] != text
                or not readings or any(mode != 'RECORDED' for mode, _ in readings)):
            return
        citations = [(number, quote) for _, quote in readings]
        if not _complete_coverage(text, number, citations, scene):
            return
        roots.append(dict(field=number, quote=text))
    return WrittenChoice(record, tuple(roots), scene.why or scene.key, scene.action,
                         (scene.action,), 'quoted_speakers', paired_topic=scene.key)


def prefer_explained_choice(cases):
    # A reflection may repeat this exact exchange, adding the writer's
    # reason. Keep the answer's own record and evidence, never splice two
    # sources. A changed speaker, line, order or choice is not a duplicate.
    ordered = []
    for case in cases:
        scene = _read(''.join(root['quote'] for root in case.roots))
        turns = tuple((p, scene.action if scene.inline and re.fullmatch(_SELF, p) else s) for p, s in scene.remarks)
        ordered.append((case, (scene.topic, scene.action, turns, scene.corrected, scene.withdrawn), scene.why))
    explained = {key for _, key, reason in ordered if reason}
    return [c for c, key, reason in ordered if reason or key not in explained]


def _interrupted(scene, detailed):
    turns = scene.remarks
    if len(turns) != 4 or turns[0] != turns[-1] or scene.anonymous or scene.inline:
        return
    person, first = turns[0]
    if sum(p == person for p, _ in turns) != 3 or not any(p == person and s != first for p, s in turns):
        return
    consecutive = turns[1][0] == person
    if re.fullmatch(_SELF, person):
        person = '自分'
    lines = []
    for i, (speaker, words) in enumerate(turns[1:3], 1):
        who = '自分' if re.fullmatch(_SELF, speaker) else speaker
        particle = 'も' if any(s == words for _, s in turns[:i]) else 'が'
        verb = '言い換えました' if scene.reworded and who == person else '話しました'
        lines.append(f'{who}{particle}「{words}」と{verb}。')
    if detailed:
        return f'{person}が最初と最後に言ったのは「{first}」です。その間に' + '続いて、'.join(lines)
    if consecutive:
        verb = '言い換えました' if scene.reworded else '話しました'
        lines[0] = f'{person}は「{first}」と言い、次に「{turns[1][1]}」と{verb}。'
    else:
        lines.insert(0, f'{person}が「{first}」と話しました。')
    return ''.join(lines) + f'最後に{person}がもう一度「{first}」と言いました。'


def _transcript(scene, *, detailed=False, previous=False):
    turns = scene.remarks
    if scene.corrected:
        # Render only the final speakers and keep the original entry as evidence.
        if len(turns) == 2 and len(set(scene.corrected)) == 2 and not scene.withdrawn:
            (first, a), (last, b) = turns
            if a == b:
                return f'訂正後の記録では、「{a}」と話したのは一度目が{first}、二度目が{last}です。'
            return f'訂正後の記録では、「{a}」と話したのは{first}、「{b}」と話したのは{last}です。'
        lines = []
        for i, (person, words) in enumerate(turns):
            who = '自分' if re.fullmatch(_SELF, person) else person
            if i in scene.corrected:
                position = '一二三四五'[i] + 'つ目'
                if i in scene.withdrawn:
                    lines.append(f'{position}の発言「{words}」は、訂正が取り消され、{who}の言葉として残っています。')
                elif scene.corrected.count(i) > 1:
                    count = scene.corrected.count(i)
                    times = '二度' if count == 2 else f'{count}回'
                    lines.append(f'{position}の発言「{words}」は、{times}の訂正を経て、{who}のものと記されています。')
                else:
                    lines.append(f'{position}の発言「{words}」は、{who}のものと訂正されています。')
            elif who:
                lines.append(f'{who}は「{words}」と話しました。')
            else:
                lines.append(f'誰が「{words}」と話したかは書かれていません。')
        return ''.join(lines)
    if len(turns) == 2 and turns[0][1] == turns[1][1] and (shared := scene.shared_role):
        role, (first, second) = shared
        return f'{role}の{first}も{second}も「{turns[0][1]}」と話しました。'
    if not previous and (sequence := _interrupted(scene, detailed)):
        return sequence
    if (not previous and len(turns) == 3 and turns[0] == turns[2]
            and turns[0] != turns[1] and turns[0][0] == turns[1][0]):
        person, first = turns[0]
        middle = turns[1][1]
        if scene.reworded:
            if re.fullmatch(_SELF, person):
                person = '自分'
            if detailed:
                return (f'{person}が最初と最後に言ったのは「{first}」です。'
                        f'その間に「{middle}」と言い換えました。')
            return f'{person}は「{first}」と言い、途中で「{middle}」と言い換え、最後にもう一度「{first}」と言いました。'
        if person:
            if detailed:
                return f'{person}は最初と最後に「{first}」と話し、その間に「{middle}」と話しました。'
            return f'{person}は「{first}」、次に「{middle}」、最後にもう一度「{first}」と話しました。'
    if all(not person for person, _ in turns):
        words = '、'.join(f'「{speech}」' for _, speech in turns)
        return f'{words}という発言がありました。誰の発言かは書かれていません。'
    if len(set(turns)) == 1:
        person, speech = turns[0]
        times = '一二三四五'[len(turns) - 1]
        return f'{person}は「{speech}」と{times}度続けて話しました。'
    if detailed and len(turns) == 3 and turns[0] == turns[2] and not scene.anonymous:
        person, speech = turns[0]
        other, phrase = turns[1]
        if person != other and not scene.inline:
            return (f'{person}は「{speech}」と二度話しました。'
                    f'その間に{other}が「{phrase}」と話しました。')
    lines = []
    for i, (p, speech) in enumerate(turns):
        if not p:
            positions = [j for j, (_, words) in enumerate(turns) if words == speech]
            if len(positions) > 1:
                order = '一二三四五'[positions.index(i)]
                lines.append(f'{order}度目の「{speech}」は、誰の発言か書かれていません。')
            else:
                lines.append(f'誰が「{speech}」と話したかは書かれていません。')
        else:
            who = '自分' if re.fullmatch(_SELF, p) else p
            again = 'もう一度' if (p, speech) in turns[:i] else ''
            line = f'{who}は{again}「{speech}」'
            lines.append(line + ('と話しました。' if scene.anonymous else ''))
    return ''.join(lines) if scene.anonymous else '、'.join(lines) + 'と話しました。'


def _group_remarks(scene, *, together=False):
    # In the short comparison keep the order of the remarks. When
    # explaining the choice, collect identical remarks by speaker.
    role, names = scene.shared_role
    by_words = {}
    lines = []
    for name, (_, words) in zip(names, scene.remarks, strict=True):
        particle = 'も' if lines and words == scene.remarks[len(lines) - 1][1] else 'は'
        lines.append(f'{name}{particle}「{words}」')
        by_words.setdefault(words, []).append(name)
    if len(by_words) == 1:
        count = '一二三四五'[len(names) - 1]
        return role + 'の' + '、'.join(names) + f'は、{count}人とも「{scene.remarks[0][1]}」と話しました。'
    if together:
        lines = ['、'.join(people[:-1]) + ('と' if len(people) > 1 else '') + people[-1] + f'が「{words}」'
                 for words, people in by_words.items()]
    return role + 'の' + '、'.join(lines) + 'と話しました。'


def _group_comparison(scenes, title, criterion):
    if not all(s.shared_role and len(s.remarks) == len(s.people) >= 3 and s.why
               and not s.corrected and not s.inline and not s.reworded for s in scenes):
        return
    brief, details, labels, captions, contexts, headings = [criterion], [], [], [], [], []
    for index, scene in enumerate(scenes):
        role, names = scene.shared_role
        short = _group_remarks(scene)
        together = _group_remarks(scene, together=True)
        polite = scene.action[:-2] + ('びました' if scene.form == 'を選んだ' else 'めました')
        choice = f'自分が{scene.action}のは、{scene.why}からです。'
        label = role + 'の' + '・'.join(names) + 'との会話／自分は' + scene.action
        labels.append(label)
        headings.append(f'{scene.why}ので、{scene.action}')
        captions.append(short + f'{scene.why}ので、自分は{polite}。')
        brief.append(('別の記録では、' if index else '') + captions[-1])
        contexts.append(['自分の選択と周りの発言', choice + together[:-1]])
        if index and scene.action == scenes[0].action:
            details.append(f'もう一方でも自分は{polite}が、理由は{scene.why}からです。' + together)
        else:
            lead = 'もう一方で' if index else ''
            details.append(lead + choice + together)
    if headings[0] == headings[1]:
        headings = ['一方の記録／' + headings[0], 'もう一方の記録／' + headings[1]]
    if labels[0] == labels[1]:
        labels = ['一方の記録／' + labels[0], 'もう一方の記録／' + labels[1]]
    if (max(map(len, labels + headings)) > 52 or max(len(c[1]) for c in contexts) > 160
            or max(len(''.join(brief)), len(''.join(details))) > 360):
        return
    return dict(title=title, criterion=criterion, description=''.join(brief), detail=''.join(details),
                labels=labels, contexts=contexts, choice_titles=headings, choice_summaries=captions,
                flow_titles=headings, summarize_reasons=True)


_POLITE = {'に決めた': 'に決めました', 'に決め直した': 'に決め直しました',
           'を選んだ': 'を選びました', 'を選び直した': 'を選び直しました',
           'を使うと決めた': 'を使うと決めました', 'にすると決めた': 'にすると決めました'}


def _continued_steps(scene):
    """Keep consecutive revisions together until the writer starts a new turn."""
    groups = []
    for i in range(1, len(scene.decisions) - 1):
        if not groups or i not in scene.continuations:
            groups.append((scene.remarks[i][0], []))
        groups[-1][1].append(scene.decisions[i])
    parts = []
    for speaker, decisions in groups:
        lead = f'{speaker}が話したあと、自分は' if speaker else 'その後、'
        if len(decisions) == 1:
            item, form, _ = decisions[0]
            parts.append(lead + item + _POLITE[form] + '。')
        else:
            items = '、'.join(item for item, _, _ in decisions)
            parts.append(lead + items + 'の順に選び直しました。')
    return ''.join(parts)


def _long_sequence(scene, brief, full, shared_start):
    """Keep every change, with names marking the order, never the motive."""
    middle = scene.decisions[1:-1]
    if any(why or form not in ('に決め直した', 'を選び直した') for _, form, why in middle):
        return
    items = '、'.join(item for item, _, _ in middle)
    ending = '選び直し、' if scene.continuations and not scene.why else '選び直しました。'
    changes = f'{items}の順に' + ending + brief[-1]
    summary = brief[0] + changes
    opening = scene.remarks[0][0]
    start = f'{opening}が話したあと、' if opening else '冒頭の発言者は書かれていません。'
    if scene.continuations:
        steps = _continued_steps(scene)
    else:
        parts = []
        for (speaker, _), (item, _, _) in zip(scene.remarks[1:-1], middle, strict=True):
            when = f'{speaker}が話したあとに' if speaker else '次に'
            parts.append(when + item)
        steps = '、'.join(parts) + 'と順に選び直しました。'
    speaker = scene.remarks[-1][0]
    end = f'続いて{speaker}が話しました。' if speaker else 'その次の発言は、誰のものか書かれていません。'
    path = '自分は' + brief[0] + steps
    # Contrast the closing remark with the writer's own final decision.
    detail = start + path + full[-2] + full[-1]
    sequence = start + path + end + full[-1]
    # The compact graph card can carry the intermediate choices and
    # their order too. Keep the exact final reason beside the action.
    flow = path + brief[-1]
    if scene.continuations and not any(p for p, _ in scene.remarks[1:]):
        questions = '、'.join(f'「{words}」' for _, words in scene.remarks[1:])
        detail = (full[0] + full[1] + f'続く{questions}は、誰の発言か書かれていません。'
                  + f'自分は{items}と選び直し、' + brief[-1])
        flow = start + flow
    return summary, changes if shared_start else summary, detail, sequence, flow if len(flow) <= 160 else summary


def _alternating_comparison(scenes):
    a, b = scenes
    if not all(s.decisions for s in scenes) or a.topic != b.topic or a.item == b.item:
        return
    shared_start = a.decisions[0] == b.decisions[0] and not a.decisions[0][2]
    criterion = (f'どちらも最初に自分が選んだのは{a.decisions[0][0]}です。' if shared_start else
                 f'最後に自分が選んだのは、一方では{a.item}、もう一方では{b.item}でした。')
    labels, summaries, details, comparisons, sequences, flows = [], [], [], [], [], []
    for scene in scenes:
        brief, full, changes, sequence = [], [], [], []
        for i, ((speaker, words), (item, form, reason)) in enumerate(zip(scene.remarks, scene.decisions, strict=True)):
            last = i + 1 == len(scene.decisions)
            when = '最初に' if not i else '最後に' if last else 'その後、'
            ground = reason.removesuffix('くて') + 'かった' if reason.endswith('たくて') else reason
            because = reason + ('、' if reason.endswith('たくて') else 'ので、') if reason else ''
            brief.append(f'{because}{when}{item}{_POLITE[form]}。')
            if i or not shared_start:
                if not reason and i + 2 == len(scene.decisions):
                    changes.append(f'{item}{form}あと、')
                else:
                    changes.append(brief[-1])
            # A remark and a choice have an order, but the former does
            # not establish the writer's reason for the latter.
            if speaker:
                full.append(f'{speaker}が「{words}」と話しました。')
            else:
                full.append(f'「{words}」とありますが、誰の発言かは書かれていません。')
            if reason:
                full.append(f'{when}自分が{item}{form}のは、{ground}からです。')
            else:
                full.append(f'自分は{when}{item}{_POLITE[form]}。')
            # When literal dialogue does not fit the body, keep the
            # speaker and the decision in order. The complete remarks
            # stay in each node's explanation and its original evidence.
            if not speaker:
                position = '最初の' if not i else '最後の' if last else '次の'
                sequence.append(f'{position}発言は、誰のものか書かれていません。' + full[-1])
            elif last:
                again = 'もう一度' if any(p == speaker for p, _ in scene.remarks[:i]) else ''
                sequence.append(f'続いて{speaker}が{again}話しました。' + full[-1])
            else:
                lead = f'次に{speaker}が話し、' if i == 1 else f'{speaker}が話したあと、'
                decision = (f'自分が{item}{form}のは、{ground}からです。' if reason else
                            f'自分は{item}{_POLITE[form]}。')
                sequence.append(lead + decision)
        compact_path = len(scene.decisions) > 4 or (scene.continuations and len(scene.decisions) == 4)
        if compact_path and (compact := _long_sequence(scene, brief, full, shared_start)):
            summary, change, story, shorter, flow = compact
            summaries.append(summary)
            comparisons.append(change)
            details.append(story)
            sequences.append(shorter)
            flows.append(flow)
        else:
            summaries.append(''.join(brief))
            details.append(''.join(full))
            sequences.append(''.join(sequence))
            comparisons.append(''.join(changes).removeprefix('その後、'))
            flows.append(summaries[-1])
        labels.append(scene.action)
    brief = criterion + '一方では、' + comparisons[0] + 'もう一方では、' + comparisons[1]
    detail = '一方の記録では、' + details[0] + 'もう一方では、' + details[1]
    if len(detail) > 360:
        detail = '一方の記録では、' + sequences[0] + 'もう一方では、' + sequences[1]
    if max(map(len, summaries)) > 160 or max(len(brief), len(detail)) > 360:
        return
    contexts = ([['選んだ理由', scene.why] for scene in scenes] if a.why and b.why else
                [['自分の判断', text] for text in summaries])
    for index, scene in enumerate(scenes):
        if scene.continuations and not scene.why:
            item, form, _ = scene.decisions[-2]
            contexts[index] = ['直前の選択', item + form]
    return dict(title=f'{a.topic}を決めるまで', criterion=criterion, description=brief, detail=detail,
                labels=labels, contexts=contexts, choice_titles=labels, choice_summaries=summaries,
                flow_summaries=flows)


def comparison(explanations, *, original_wording=False, previous=False):
    scenes = [_read(text) for text in explanations]
    if len(scenes) != 2 or not all(scenes) or scenes[0].key != scenes[1].key:
        return
    a, b = scenes
    if a.decisions or b.decisions:
        return _alternating_comparison(scenes)
    if (previous or original_wording) and any(s.corrected or s.reworded and len(s.remarks) > 3 for s in scenes):
        return
    if original_wording and any(s.anonymous or len(s.people) + s.inline < 2 for s in scenes):
        return
    if a.topic != b.topic or a.form != b.form or a.action == b.action and a.why == b.why:
        return
    if not a.topic and not any(p and (p, s) in b.remarks for p, s in a.remarks):
        return
    title = ((a.topic + 'についての発言') if a.topic else 'と'.join(a.people) + 'との会話') + 'と自分の判断'
    action = '選んだ' if a.form == 'を選んだ' else '決めた'
    if a.item == b.item:
        criterion = f'どちらの記録でも、自分が{action}のは{a.item}です。'
    else:
        criterion = f'自分が{action}のは、一方では{a.item}、もう一方では{b.item}でした。'
    if not previous and not original_wording and (group := _group_comparison(scenes, title, criterion)):
        return group
    labels, contexts = [], []
    brief, details = [criterion], []
    # When the first line is identical but spoken by a different person,
    # name both speakers once in the text. Each node still stands alone.
    first, speech = a.remarks[0]
    second, other = b.remarks[0]
    shared = (not a.corrected and not b.corrected and not a.inline and not b.inline and len(a.remarks) == len(b.remarks) == 2
              and not a.anonymous and not b.anonymous and first != second and speech == other and all(r.remarks[1][1] != speech for r in scenes))
    if shared:
        details.append(f'「{speech}」と話したのは、一つ目の記録では{first}、二つ目では{second}です。')
    for scene in scenes:
        if original_wording:
            voices = '、'.join(('自分' if re.fullmatch(_SELF, p) else p) + f'は「{s}」' for p, s in scene.remarks)
            transcript = full = voices + 'と話しました。'
        else:
            transcript = _transcript(scene, previous=previous)
            full = _transcript(scene, detailed=True, previous=previous)
        lead = '別の記録では、' if labels else ''
        if lead and transcript.startswith('訂正後の記録では、'):
            lead = '一方、'
        people = '・'.join(scene.people)
        if same_role := scene.shared_role:
            role, names = same_role
            people = role + 'の' + '・'.join(names)
        name = people + 'との会話' if people else '会話の記録'
        labels.append(name + '／自分は' + scene.action)
        if scene.inline:
            brief.append(lead + transcript)
            details.append(lead + transcript)
            context = transcript[:-1]
        else:
            polite = scene.action[:-2] + ('びました' if scene.form == 'を選んだ' else 'めました')
            why = scene.why + 'ので、' if scene.why else ''
            brief.append(lead + transcript + f'{why}自分は{polite}。')
            decision = f'自分が{scene.action}のは、{scene.why}からです。' if scene.why else f'自分は{polite}。'
            if shared:
                p, s = scene.remarks[1]
                position = '一つ目' if len(labels) == 1 else '二つ目'
                particle = 'が' if re.fullmatch(_QUALIFIED, p) else 'は'
                details.append(f'{position}の記録では、{p}{particle}「{s}」と話しました。' + decision)
            else:
                details.append(lead + full + decision)
            context = full + decision[:-1]
        if not scene.why:
            note = f'自分が{action}理由は書かれていません'
            context += '。' + note
            if a.why or b.why:
                details.append(note + '。')
        contexts.append(['発言と自分の判断', context])
    if (a.why and b.why and a.topic and not a.inline and not b.inline
            and (len(a.corrected) > 1 or len(b.corrected) > 1
                 or a.reworded and b.reworded and len(a.remarks) + len(b.remarks) > 6)):
        # Contrast only what the writer names. A shared phrase by itself
        # does not show that the writer adopted another person's preference.
        summary = ''
        if a.why == b.why and a.item != b.item:
            summary = f'どちらも{a.why}という理由で、違う選択をしています。'
        elif a.item == b.item and a.why != b.why:
            summary = f'どちらも{a.action}記録ですが、理由はそれぞれ違います。'
        elif (a.why != b.why and a.item != b.item and len(a.remarks) == len(b.remarks) == 2
              and not a.anonymous and not b.anonymous
              and {s for _, s in a.remarks} == {s for _, s in b.remarks}
              and all(re.fullmatch(rf'(?:{_SELF}は)?{_NAMED_CONTEXT}がいい', s) for _, s in a.remarks)):
            summary = '相談で出た希望は同じでも、自分が選んだものとその理由は違いました。'
        if summary and len(summary) + sum(map(len, details)) <= 360:
            details.insert(0, summary)
    if not a.why and not b.why:
        details.append(f'どちらの記録にも、自分が{action}理由は書かれていません。')
    if labels[0] == labels[1]:
        labels = ['一方の記録／' + labels[0], 'もう一方の記録／' + labels[1]]
    if (max(map(len, labels)) > 52 or max(len(c[1]) for c in contexts) > 160
            or max(len(''.join(brief)), len(''.join(details))) > 360):
        return
    return dict(title=title, criterion=criterion, description=''.join(brief), detail=''.join(details),
                labels=labels, contexts=contexts, summarize_reasons=True)
