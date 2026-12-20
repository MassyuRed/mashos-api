"""Separate explicitly attributed remarks from the writer's own recorded choice."""
from dataclasses import dataclass
import re

from .consultation_topics import _NAME
from .consultation_turns import _ROLE
from .diary_options import _covers
from .ordinary_choice_evidence import _NAMED_CONTEXT, WrittenChoice, source_context_allows_finite_hints


SPEAKER_EDGE = '会話での発言と自分の判断'
_SELF = r'(?:私|わたし|僕|ぼく|俺|自分)'
_ROLE_NAME = rf'(?:{_ROLE}|{_NAME}|伯母|叔母|叔父|伯父|{_SELF})'
_HEAD = re.compile(rf'(?P<topic>{_NAMED_CONTEXT}|待ち合わせ場所)(?:の相談(?:では?|。)|の話し合いでは?|の話では?|について)、?')
# An omitted label is an unknown speaker. It never inherits either neighbour.
_COLON = re.compile(rf'(?:(?P<person>{_ROLE_NAME})?[：:])? *(?P<speech>[^。！？「」『』：:\r\n]{{1,54}})(?P<end>[。！？\n]|$)')
_QUOTES = re.compile(rf'(?P<person>{_ROLE_NAME})?(?P<open>「|『)(?P<speech>[^。！？「」『』：:\r\n]{{1,54}})(?P<end>[。！？]?)(?P<close>」|』)')
_BRACKETS = {'「': '」', '『': '』'}
_PURPOSE = re.compile(
    rf'(?P<why>(?:{_NAMED_CONTEXT}|気持ち|混み合う時間|待ち時間|広さ|明るさ|近さ|静かさ)を'
    r'(?:避け|減らし|短くし|確保し|節約し|温め|休め|守り|優先し|確かめ|確認し|使い|伝え|楽しみ|試し|食べ)た)'
    r'(?:かった(?:ので|から)|くて)、?')
_DECIDED = re.compile(rf'(?P<item>{_NAMED_CONTEXT})(?P<form>を選んだ|に決めた|を使うと決めた|にすると決めた)')
_OWNER = re.compile(rf'{_SELF}[はが]、?')
_EXCLUDE = re.compile(r'訂正|書き間違|撤回|仮定|作り話|架空|嘘|誰か|誰が|かもしれ|たぶん|おそらく|多分|らしい')


@dataclass(frozen=True)
class _Conversation:
    topic: str
    remarks: tuple
    item: str
    form: str
    why: str
    inline: bool

    @property
    def action(self):
        return self.item + self.form

    @property
    def people(self):
        return tuple(dict.fromkeys(person for person, _ in self.remarks if person and not re.fullmatch(_SELF, person)))

    @property
    def anonymous(self):
        return any(not p for p, _ in self.remarks)

    @property
    def key(self):
        return self.topic or '・'.join(sorted(self.people))


def candidate(text):
    return ('「' in text or '『' in text) and ('選んだ' in text or '決めた' in text)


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
    while match := pattern.match(text):
        if pattern == _QUOTES and _BRACKETS[match['open']] != match['close']:
            return
        speech = match['speech'].strip()
        if not speech:
            return
        # A question mark belongs to the speaker's words, not the separator.
        if match['end'] in ('？', '！'):
            speech += match['end']
        if not match['person'] and re.search(r'(?:言った|話した|伝えた|聞いた|書いた|答えた)$', speech):
            return
        turns.append((match['person'] or '', speech))
        text = text[match.end():].lstrip(' 　')
        if pattern == _QUOTES and text.startswith(('、', '。')) and _QUOTES.match(text[1:]):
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
    if tail.startswith('と二人が話した。'):
        named = {p for p, _ in turns if p}
        if len(named) > 2 or len(named) + sum(not p for p, _ in turns) < 2:
            return
    ending = re.match(r'(?:(?:と(?:二人が話した|話していた|メモした|記録した))?。|、)', tail)
    if tail and not ending:
        return
    return tuple(turns), tail[ending.end():] if ending else ''


def _read(text):
    if not candidate(text) or len(text) > 240 or _EXCLUDE.search(text):
        return
    head = _HEAD.match(text)
    parsed = _dialogue(text[head.end():] if head else text)
    if not parsed:
        return
    turns, tail = parsed
    speakers = {p for p, _ in turns if p and not re.fullmatch(_SELF, p)}
    own = {(p, s) for p, s in turns if re.fullmatch(_SELF, p)}
    if len(own) + bool(tail) != 1 or tail and not tail.endswith('。'):
        return
    if (not speakers and not head) or all(re.fullmatch(_SELF, p) for p, _ in turns):
        return
    decision = next(iter(own))[1] if own else tail[:-1]
    before = _OWNER.match(decision)
    if before:
        decision = decision[before.end():]
    why = ''
    if purpose := _PURPOSE.match(decision):
        why = purpose['why'] + 'かった'
        decision = decision[purpose.end():]
    after = _OWNER.match(decision)
    if (before and after) or (tail and not (before or after)):
        return
    if after:
        decision = decision[after.end():]
    action = _DECIDED.fullmatch(decision)
    topic = head['topic'] if head else ''
    if not action or not source_context_allows_finite_hints(*speakers, topic, why, decision):
        return
    return _Conversation(topic, turns, action['item'], action['form'], why, bool(own))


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
        line = _QUOTES.fullmatch(sentence.removesuffix('。'))
        if not line or re.fullmatch(_SELF, line['person'] or ''):
            return False
        # The first occurrence may have a topic prefix. A longer name
        # containing this speaker's name is not another occurrence.
        speech = line['speech'].strip() + (line['end'] if line['end'] in ('？', '！') else '')
        if scene.remarks.count((line['person'] or '', speech)) < 2:
            return False
        repeated = True
    return repeated and any(scene.action in q for _, q in citations)


def speaker_choice(record, fields, origins):
    if set(fields) != {'memo'}:
        return
    field, text = fields['memo']
    number = field['field']
    readings = origins.get(number, ())
    if (field['source_role'] not in ('ORIGINAL_INPUT', 'USER_DEEP_INSIGHT_ANSWER')
            or not field.get('fragment_is_complete_field', True) or field['text'] != text
            or not readings or any(mode != 'RECORDED' for mode, _ in readings)
            or not (scene := _read(text))):
        return
    citations = [(number, quote) for _, quote in readings]
    if not _complete_coverage(text, number, citations, scene):
        return
    return WrittenChoice(record, (dict(field=number, quote=text),), scene.why or scene.key, scene.action,
                         (scene.action,), 'quoted_speakers', paired_topic=scene.key)


def prefer_explained_choice(cases):
    # A reflection may repeat this exact exchange, adding the writer's
    # reason. Keep the answer's own record and evidence, never splice two
    # sources. A changed speaker, line, order or choice is not a duplicate.
    ordered = []
    for case in cases:
        scene = _read(case.roots[0]['quote'])
        turns = tuple((p, scene.action if re.fullmatch(_SELF, p) else s) for p, s in scene.remarks)
        ordered.append((case, (scene.topic, scene.action, turns), scene.why))
    explained = {key for _, key, reason in ordered if reason}
    return [c for c, key, reason in ordered if reason or key not in explained]


def _transcript(scene, *, detailed=False):
    turns = scene.remarks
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


def comparison(explanations, *, original_wording=False):
    scenes = [_read(text) for text in explanations]
    if len(scenes) != 2 or not all(scenes) or scenes[0].key != scenes[1].key:
        return
    a, b = scenes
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
    labels, contexts = [], []
    brief, details = [criterion], []
    # When the first line is identical but spoken by a different person,
    # name both speakers once in the text. Each node still stands alone.
    first, speech = a.remarks[0]
    second, other = b.remarks[0]
    shared = (not a.inline and not b.inline and len(a.remarks) == len(b.remarks) == 2
              and not a.anonymous and not b.anonymous and first != second and speech == other and all(r.remarks[1][1] != speech for r in scenes))
    if shared:
        details.append(f'「{speech}」と話したのは、一つ目の記録では{first}、二つ目では{second}です。')
    for scene in scenes:
        if original_wording:
            voices = '、'.join(('自分' if re.fullmatch(_SELF, p) else p) + f'は「{s}」' for p, s in scene.remarks)
            transcript = full = voices + 'と話しました。'
        else:
            transcript = _transcript(scene)
            full = _transcript(scene, detailed=True)
        lead = '別の記録では、' if labels else ''
        people = '・'.join(scene.people)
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
                details.append(f'{position}の記録では、{p}は「{s}」と話しました。' + decision)
            else:
                details.append(lead + full + decision)
            context = full + decision[:-1]
        if not scene.why:
            note = f'自分が{action}理由は書かれていません'
            context += '。' + note
            if a.why or b.why:
                details.append(note + '。')
        contexts.append(['発言と自分の判断', context])
    if not a.why and not b.why:
        details.append(f'どちらの記録にも、自分が{action}理由は書かれていません。')
    if labels[0] == labels[1]:
        labels = ['一方の記録／' + labels[0], 'もう一方の記録／' + labels[1]]
    if (max(map(len, labels)) > 52 or max(len(c[1]) for c in contexts) > 160
            or max(len(''.join(brief)), len(''.join(details))) > 360):
        return
    return dict(title=title, criterion=criterion, description=''.join(brief), detail=''.join(details),
                labels=labels, contexts=contexts, summarize_reasons=True)
