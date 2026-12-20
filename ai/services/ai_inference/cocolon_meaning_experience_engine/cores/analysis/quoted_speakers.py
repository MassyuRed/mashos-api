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
_HEAD = re.compile(rf'(?P<topic>{_NAMED_CONTEXT})(?:の相談(?:では?|。)|の話し合いでは?|の話では?|について)、?')
# Each switch requires a label. No alternating-by-position or implicit turn.
_COLON = re.compile(rf'(?P<person>{_ROLE_NAME})[：:] *(?P<speech>[^。！？「」『』：:\r\n]{{1,54}})(?P<end>[。！？\n]|$)')
_QUOTES = re.compile(rf'(?P<person>{_ROLE_NAME})(?P<open>「|『)(?P<speech>[^。！？「」『』：:\r\n]{{1,54}})(?P<end>[。！？]?)(?P<close>」|』)')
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
        return tuple(dict.fromkeys(person for person, _ in self.remarks if not re.fullmatch(_SELF, person)))

    @property
    def key(self):
        return self.topic or '・'.join(sorted(self.people))


def candidate(text):
    return ('「' in text or '『' in text) and ('選んだ' in text or '決めた' in text)


def _dialogue(text):
    # Two forms: 「母：…。父：…」 and 姉「…」兄「…」, optionally
    # enclosed together in another matching pair of quotation marks.
    closing = _BRACKETS.get(text[:1])
    if closing:
        text = text[1:]
    turns = []
    pattern = _COLON if _COLON.match(text) else _QUOTES
    if pattern == _COLON:
        if not closing or closing not in text:
            return
        text, _, tail = text.partition(closing)
    while match := pattern.match(text):
        if pattern == _QUOTES and _BRACKETS[match['open']] != match['close']:
            return
        speech = match['speech'].strip()
        if not speech:
            return
        # A question mark belongs to the speaker's words, not the separator.
        if match['end'] in ('？', '！'):
            speech += match['end']
        turns.append((match['person'], speech))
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
    if tail.startswith('と二人が話した。') and len({p for p, _ in turns}) != 2:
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
    speakers = {p for p, _ in turns if not re.fullmatch(_SELF, p)}
    own = [s for p, s in turns if re.fullmatch(_SELF, p)]
    if len(speakers) + bool(own) < 2 or len(own) + bool(tail) != 1 or tail and not tail.endswith('。'):
        return
    decision = own[0] if own else tail[:-1]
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


def speaker_choice(record, fields, origins):
    from .semantic_admission import _semantic_qualification_spans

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
    sentences = _semantic_qualification_spans(text)
    citations = [(number, quote) for _, quote in readings]
    if ''.join(sentences) != text or not all(_covers(text, number, s, citations) for s in sentences):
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


def comparison(explanations):
    scenes = [_read(text) for text in explanations]
    if len(scenes) != 2 or not all(scenes) or scenes[0].key != scenes[1].key:
        return
    a, b = scenes
    if a.topic != b.topic or a.form != b.form or a.action == b.action and a.why == b.why:
        return
    if not a.topic and not set(a.remarks) & set(b.remarks):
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
              and first != second and speech == other and all(r.remarks[1][1] != speech for r in scenes))
    if shared:
        details.append(f'「{speech}」と話したのは、一つ目の記録では{first}、二つ目では{second}です。')
    for scene in scenes:
        voices = '、'.join(('自分' if re.fullmatch(_SELF, p) else p) + f'は「{s}」' for p, s in scene.remarks)
        transcript = voices + 'と話しました。'
        lead = '別の記録では、' if labels else ''
        labels.append('・'.join(dict.fromkeys(scene.people)) + 'との会話／自分は' + scene.action)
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
                details.append(lead + transcript + decision)
            context = transcript + decision[:-1]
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
