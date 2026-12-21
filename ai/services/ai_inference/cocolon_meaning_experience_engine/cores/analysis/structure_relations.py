"""Bind relations between admitted structures to complete original action statements."""
from dataclasses import dataclass, field
from itertools import combinations
import json
import re


MAX_RELATIONS = 12


@dataclass(frozen=True)
class OriginalSpan:
    """Exact Unicode scalar offsets in a numbered snapshot field."""

    field_number: int
    start: int
    end: int
    quote: str = field(repr=False)


@dataclass(frozen=True)
class AdmittedStructure:
    ref: int
    literal_factor: str = field(repr=False)
    roots: tuple[OriginalSpan, ...] = field(repr=False)


@dataclass(frozen=True)
class WitnessedStructureRelation:
    kind: str
    first_ref: int
    second_ref: int
    settlement: OriginalSpan = field(repr=False)
    first_grounding: OriginalSpan = field(repr=False)
    second_grounding: OriginalSpan = field(repr=False)
    first_factor: OriginalSpan = field(repr=False)
    second_factor: OriginalSpan = field(repr=False)
    selected_option: OriginalSpan = field(repr=False)
    confirmed_outcome: OriginalSpan | None = field(repr=False)
    recorded_appraisal: OriginalSpan | None = field(repr=False)


_FACTOR_PATTERN = r'[\w・ ]{2,32}'
_FACTOR = re.compile(_FACTOR_PATTERN)
_OPTION = r'(?P<option>[\w・ ]{2,40})'
_OBSERVED_OUTCOME_LINK = r'(?:を選び、実際に|(?:を選びました|を選んだ)。(?:実際に)?)'
WITNESSED_REPLY_EDGE = '引き受けたときと断ったときの違い'
# Keep a change in the person's appraisal distinct from the recorded result.
_POST_CHOICE_APPRAISAL = re.compile(
    r'(?<=。)(?:(?:私は(?:当時|当初)|(?:当時|当初|そのとき)は)(?:この|その)選択に'
    r'納得していましたが、(?:今の私には|今は)|(?:今の|振り返った今の)?私には)'
    r'(?:(?![はがにもをと])[一-鿿々ァ-ヺーぁ-ゖ]){1,32}が(?:負担|気がかり)(?:です|でした)。$')
_FOLLOWUP_WISH = re.compile(
    r'(?<=。)(?:次は|次回は|今後は)[、，]?(?P<wish>[^。、，．！？「」『』\r\n]{2,80}?)'
    r'(?:たい|たくない)(?:です|と思います|と思っています)。$')
_SELF = ('私', 'わたし', '僕', 'ぼく', '俺', 'おれ', '自分')
_OPTION_TIME_TOPIC = re.compile(
    r'^(?:(?:今回|当時|当日|今日|昨日|翌日|翌朝|[こそ]の(?:日|時))[はも]|'
    r'先に|最後に|結局|代わりに|その場で|[一-鿿々]+(?:後|前|中|時|日|休み)に)')
_OPTION_PERSON = r'(?:友だち|ともだち|子ども|こども|きょうだい|いとこ|[一-鿿々ァ-ヺー]+)'
_OPTION_SUBJECT = re.compile(
    rf'(?P<actor>(?:(?:{"|".join(_SELF)})の)?(?:{"|".join(_SELF)}|みんな|誰か|あなた|'
    r'[\w・]+?(?:さん|ちゃん|くん|さま)|'
    rf'(?:あの|この|その)?{_OPTION_PERSON}(?:の{_OPTION_PERSON})*))'
    r'(?P<particle>は|が(?!けの)|も)(?P<rest>.+)')
_OPTION_RELATIVE_CLAUSE = re.compile(
    r'[\w・ ]*?(?:[ぁ-ゖ]た|[いん]だ|ある|いる|する|くる|[えけげせぜてでねへべぺめれ]る)'
    r'[一-鿿々ァ-ヺー][\w・ ]*')


_CITED_REFLECTION = re.compile(r'「(?P<citation>[^「」\r\n]{6,70})」と書いていましたが、(?P<body>[^「」]+)')
_EXPLICIT_HYPOTHETICAL_QUESTION = re.compile(
    r'(?:^|[、，。])\s*(?:仮に|もし(?!よければ|よろしければ|よかったら|差し支えなければ|可能なら)'
    r'(?=[^。！？?]{1,80}(?:[ただ]ら|なら|とすれば|場合))'
    r'|(?:次(?:回)?も|今度も|また)?同じ(?:場面|状況|立場|条件)(?:だったら|なら|だとしたら))'
    r'|(?:架空|仮想|仮定)の(?:場面|状況)'
    # 行こうとしたら can describe an actual attempt. 選ぶとしたら proposes an alternative.
    r'|(?:(?<![よおこごそとのぼもろ])う|[くぐすつぬぶむるただ]|ない)と(?:したら|すれば)'
    r'(?=[、，,]|[ \t　]*(?:何|なに|ど[うんれのこち]|いつ|誰|だれ))'
    r'|を想像したとき[、，]')


def _imagined_question(question):
    # Do not let the display opening bracket hide an initial もし. Resolve
    # each part separately so a clause never spans the quote and the ask.
    cited = _CITED_REFLECTION.fullmatch(question.strip())
    if cited and re.fullmatch(
            r'同じような場面で、[^。！？?]{1,80}を先にするのはどんなときですか[？?]?', cited['body']):
        # The writer explicitly asks about an unfinished alternative, not the cited act.
        return True
    parts = cited.groups() if cited else (question,)
    return any(_EXPLICIT_HYPOTHETICAL_QUESTION.search(part) for part in parts)


def choice_evidence_fields(material):
    """Keep explicitly imagined answers available as text, outside completed-choice evidence."""
    imagined_records = {record['record'] for record in material.get('records', ())
                        if _imagined_question(record.get('deep_insight_question') or '')}
    return [field for field in material['fields'] if field['source_role'] != 'USER_DEEP_INSIGHT_ANSWER'
            or field['record'] not in imagined_records]


_PAST_OCCASION = r"(?:初回|前回|先週|先月|去年|昨年|昨日|先日|一昨日|昨夜|先々週|先々月)"
_ACTUAL_EVENT_INTRO = re.compile(
    # Match the full introduction before the shorter 実際に. It describes
    # the example, and must not become part of the reason in the diagram.
    r"^(?:(?:実際にあったこと|実際の(?:話|経験)|(?:私の)?実体験)(?:ですが|だけど|を挙げると|では)[、，,]"
    rf"|(?:実際に(?:は|{_PAST_OCCASION}は)?|実際は|実際の経験では|私の実体験では)[、，,]?"
    rf"|{_PAST_OCCASION}は?[、，,]実際に[、，,]?)")
_EXPERIENCE_SUBJECT = r"(?:私|わたし|僕|ぼく|自分|俺)は"
_DATED_EVENT = re.compile(
    # 「先週のことですが、」 names the occasion, not the reason for
    # the decision. Still require a completed act by the author below.
    rf"^(?:{_PAST_OCCASION}|この前|このあいだ)(?:(?:の(?:こと|話)(?:ですが|だけど)|は?)[、，,]\s*"
    rf"|は(?![ず])|(?={_EXPERIENCE_SUBJECT}))")
_INVENTED_SCENE = re.compile(r"架空|仮想|想像|仮定の(?:場面|状況)")
_EXPERIENCE_CAUSE = r"[^。、，,]{2,90}(?:ので|から|ため)[、，,]"
_EXPERIENCE_ACT = re.compile(
    rf"(?:(?P<opening>{_EXPERIENCE_SUBJECT}[、，,]))?{_EXPERIENCE_CAUSE}"
    rf"(?(opening)|{_EXPERIENCE_SUBJECT}[、，,]?)(?P<action>[^。、，,]{{2,80}}。?)")
_EXPERIENCE_WISH = re.compile(
    r'(?:次|次回|今度|今後|これから|来週|来月|来年)[はも][、，,]?[^。！？!?「」『』\r\n]{1,80}'
    r'(?:[てで]み|し|[一-鿿々][いきぎしちにびみりえけげせてでねべめれ])'
    r'(?P<ending>たい|たくない)(?:です|と思います|と思っています)?。?')


def explicit_experience_passage(field, *, ordinary=False, question=''):
    """Read a first-person choice separately from a subsequent wish.

    Return the event and the complete passages that can witness that event.
    Only the event may explain a choice. Keep a separate future wish in the
    original answer, and never discard a qualification, retraction or quote.
    """
    from ...natural_reply_cognition import source_context_allows_finite_hints
    from .ordinary_choice_evidence import _CORRECTION, _NONACTUAL_TIME, _UNCERTAIN_CONTEXT, _OTHER_ACTOR
    from .semantic_admission import _CHOICE_WITH_TRAILING_REASON

    if ((field['source_role'], field['field_path']) != ('USER_DEEP_INSIGHT_ANSWER', 'memo')
            or not field.get('fragment_is_complete_field', True)):
        return None
    text = field['text']
    if len(text) > 240 or _CORRECTION.search(text) or _UNCERTAIN_CONTEXT.search(text):
        return None
    parts = re.findall(r'[^。！？!?\r\n]+。?', text)
    if len(parts) not in (1, 2, 3) or ''.join(parts) != text:
        return None
    passage = text
    if len(parts) >= 2:
        wishes = [match for p in parts if (match := _EXPERIENCE_WISH.fullmatch(p))]
        if len(parts) == 3:
            # PLAN can cite two adjacent sentences. Only a fully checked
            # future wish may follow the paired action and reason.
            if len(wishes) != 1 or wishes[0].string != parts[-1]:
                return None
            passage = ''.join(parts[:2])
        if wishes:
            if len(wishes) != 1:
                return None
            wish, = wishes
            if not source_context_allows_finite_hints(wish.string[:wish.start('ending')]):
                return None
            parts.remove(wish.string)
    statement = ''.join(parts)
    intro = _ACTUAL_EVENT_INTRO.match(statement)
    if not intro and (ordinary or (question and not _INVENTED_SCENE.search(question))):
        intro = _DATED_EVENT.match(statement)
    # Ordinary questions already accept an unmarked completed choice. The
    # same choice must survive a separate wish. An imagined question still
    # needs a reference to an actual experience or a specific past occasion.
    if not intro and (not ordinary or statement == text):
        return None
    event = statement[intro.end():] if intro else statement
    # 「先週の話ですが、」 is a time marker. Check the entire remaining
    # statement for hearsay, corrections or conditional language.
    if not source_context_allows_finite_hints(event):
        return None
    if len(parts) == 2:
        # A complete first-person choice may be explained in the next
        # sentence. Let the existing choice reader verify the action and
        # reason together, without moving them or taking the question as proof.
        trailing = _CHOICE_WITH_TRAILING_REASON.fullmatch(event)
        actor = re.match(_EXPERIENCE_SUBJECT + r'[、，, ]*', event)
        if (not trailing or not actor or _OTHER_ACTOR.search(event)
                or _OTHER_ACTOR.search(trailing['condition'])
                or _NONACTUAL_TIME.search(trailing['action'][actor.end():])
                or _NONACTUAL_TIME.search(trailing['condition'])):
            return None
        return event, (passage,)
    # 私は、<reason>ので、<action> and <reason>ので、私は<action>
    # both identify the author. Preserve the full clause for the choice parser.
    match = _EXPERIENCE_ACT.fullmatch(event)
    if (not match or _OTHER_ACTOR.search(event)
            or _NONACTUAL_TIME.search(event[len(match['opening'] or ''):])
            or _NONACTUAL_TIME.search(match['action'])):
        return None
    # When choice and reason are together, either the full answer or
    # that first sentence can be selected. The wish alone cannot.
    return event, ((text, statement) if statement != text and text.startswith(statement) else (text,))


_PAST_RETROSPECTIVE_QUESTION = re.compile(
    r'(?:ましたか|でしたか|(?:[一-鿿々いきぎしちぢにびみりえけげせぜてでねへべぺめれっ]た|[いん]だ)ので(?:す|しょう)か)$')
_CITED_DECISION = re.compile(
    r'(?:にし(?:た|ました)|[にと]決め(?:た|ました)|[をはも]選(?:んだ|びました)|'
    r'[をはも](?:買(?:った|いました|わなかった|いませんでした)|購入し(?:た|ました|なかった|ませんでした))|'
    r'(?:断っ|引き受け|保留し|辞退し)た|(?:断り|引き受け|保留し|辞退し)ました|'
    r'[をはも](?:引き受け(?:なかった|ませんでした)|(?:選ば|断ら)なかった|(?:選び|断り)ませんでした)|'
    r'[にをはも]申し込(?:んだ|みました|まなかった|みませんでした)|'
    r'(?:参加|応募|出席|予約|受講|受験|申請|提出|共有)し(?:た|ました)|'
    r'(?:参加|応募|出席|申請|予約|受講|受験|提出|共有|登壇)し(?:なかった|ませんでした)|'
    r'(?:連絡|返信|電話|相談|質問|報告|返事)を?し(?:た|ました|なかった|ませんでした)|'
    r'(?:参加|応募|申請|購入|出席|出場|契約|受講|注文|登壇|予約)[をはも]見送(?:った|りました))\Z')
_CITED_REASON = re.compile(
    r'(?:(?:そう決めた|そうした|申し込んだ|参加した|応募した|出席した|予約した|受講した|受験した|申請した|提出した|共有した|'
    r'(?:連絡|返信|電話|相談|質問|報告|返事)を?した)のは、?)?(?:(?:どんな|どういう|どのような)理由から|なぜ|どうして)(?:です|でしょう)か'
    r'|(?:そうした|その)理由は(?:何|なん)(?:です|でした|でしょう)か')


def retrospective_answer_fields(material):
    from ...natural_reply_cognition import source_context_allows_finite_hints

    records = set()
    for record in material.get('records', ()):
        question = (record.get('deep_insight_question') or '').strip().rstrip('？?')
        # The question controls past vs hypothetical framing. Only the answer
        # can supply the actual choice, its factors, or its outcome.
        # The records writer displays a citation before the question. Its
        # delimiters are UI punctuation, not a quotation inside the answer.
        # Keep both the cited text and the body subject to the same exclusions.
        if _imagined_question(question):
            continue
        if cited := _CITED_REFLECTION.fullmatch(question):
            citation, body = cited.groups()
            if (source_context_allows_finite_hints(citation, body)
                    and _CITED_DECISION.search(citation)
                    and (_PAST_RETROSPECTIVE_QUESTION.search(body) or _CITED_REASON.fullmatch(body))):
                records.add(record['record'])
        elif _PAST_RETROSPECTIVE_QUESTION.search(question) and source_context_allows_finite_hints(question):
            records.add(record['record'])
    return {entry['field'] for entry in material['fields']
            if entry['record'] in records and entry['source_role'] == 'USER_DEEP_INSIGHT_ANSWER'
            and entry['field_path'] == 'memo' and entry.get('fragment_is_complete_field', True)}


def _span_field(fields, span, answer_fields=()):
    source = fields.get(span.field_number)
    if (source and (source['source_role'] == 'ORIGINAL_INPUT' or span.field_number in answer_fields)
            and source['field_path'] in ('memo', 'memo_action')
            and source.get('fragment_is_complete_field', True)
            and 0 <= span.start < span.end <= len(source['text'])
            and source['text'][span.start:span.end] == span.quote):
        return source
    return None


def _independent_grounding(fields, axis, excluded_records):
    return next((root for root in axis.roots if axis.literal_factor in root.quote
                 and (source := _span_field(fields, root))
                 and source['record'] not in excluded_records), None)


def _keeps_author_as_chooser(option):
    # A made-up or retracted choice can still end with にした.
    if re.search(r'(?:選んだ|にした)(?:という)?こと$|(?:選んだ|選ぶ)(?:つもり|ふり)$', option):
        return False
    # Two modifiers can precede a change of actor (翌日は先に姉が…).
    tail = _OPTION_TIME_TOPIC.sub('', option, count=1)
    subject = _OPTION_SUBJECT.fullmatch(_OPTION_TIME_TOPIC.sub('', tail, count=1))
    if subject is None or subject['actor'] in _SELF:
        return True
    # 「相手が提示した案」 names who proposed the option within its noun
    # phrase. 「相手は短い案を選んだ」 changes the chooser of the sentence.
    return subject['particle'] == 'が' and _OPTION_RELATIVE_CLAUSE.fullmatch(subject['rest']) is not None


def _match_choice(text, first=None, second=None, *, literal_split=False):
    appraisal = _POST_CHOICE_APPRAISAL.search(text)
    if appraisal:
        text = text[:appraisal.start()]
    first_factor = rf'(?P<first>{re.escape(first) if first is not None else _FACTOR_PATTERN})'
    second_factor = rf'(?P<second>{re.escape(second) if second is not None else _FACTOR_PATTERN})'
    # In an unbound pair like 練習時間と家族との時間, との belongs
    # to the second factor. Known factor names already disambiguate it.
    join = r'と(?!の)' if second is None and not literal_split else 'と'
    coexistence = re.fullmatch(
        rf'私は、?{first_factor}{join}{second_factor}を両立できると(?:判断して|考えて)、'
        rf'{_OPTION}{_OBSERVED_OUTCOME_LINK}(?P<outcome>(?P=first)と(?P=second)を両立でき(?:ました|た))。', text)
    if coexistence and _keeps_author_as_chooser(coexistence['option']):
        return 'COEXISTENCE', coexistence

    both_kept = re.fullmatch(
        rf'私は、?{first_factor}も{second_factor}も守れると考えて、'
        rf'{_OPTION}{_OBSERVED_OUTCOME_LINK}(?P<outcome>どちらも守れ(?:ました|た))。', text)
    if both_kept and _keeps_author_as_chooser(both_kept['option']):
        return 'COEXISTENCE', both_kept

    # よりも is a single comparison marker. Do not put its final も into
    # the name (and therefore the evidence span) of the preferred factor.
    marker = 'より' if literal_split else 'よりも?'
    compared = (rf'{second_factor}{marker}、?{first_factor}を',
                rf'{first_factor}を、?{second_factor}よりも?')
    outcome = r'(?P<outcome>(?P=second)を確保でき(?:ませんでした|なかった))'
    choices = (
        rf'{_OPTION}(?:を選びました|を選んだ|にしました|にした)(?:。(?:実際に)?{outcome})?',
        rf'{_OPTION}(?:を選び|にして)、実際に{outcome}',
    )
    for factors in compared:
        for choice in choices:
            priority = re.fullmatch(rf'私は、?{factors}優先し(?:て)?、{choice}。', text)
            if priority and _keeps_author_as_chooser(priority['option']):
                return 'PRIORITY', priority
    return None, None


def _before_followup_wish(text):
    from ...natural_reply_cognition import source_context_allows_finite_hints

    possible_wish = _FOLLOWUP_WISH.search(text)
    if possible_wish and source_context_allows_finite_hints(possible_wish['wish']):
        return text[:possible_wish.start()]
    return text


def written_structure_factors(text, *, retrospective_answer=False, original_texts=()):
    """Read factor names from the complete, first-person choice form."""
    text = _before_followup_wish(text) if retrospective_answer else text
    _, match = _match_choice(text)
    if original_texts and ('よりも' in text or 'との' in text):
        # よりものづくり can also be より + ものづくり. Prefer neither
        # reading if separate records can support both word boundaries.
        _, literal = _match_choice(text, literal_split=True)
        candidates = {(m['first'], m['second']) for m in (match, literal) if m}
        if len(candidates) > 1:
            supported = [pair for pair in candidates if all(
                any(note.startswith(factor) for note in original_texts) for factor in pair)]
            return supported[0] if len(supported) == 1 else ()
        match = match or literal
    if match is not None and match['first'] != match['second']:
        return match['first'], match['second']
    return ()


def admit_witnessed_structure_relation(fields, first, second, settlement, answer_fields=()):
    """Return private proof only where both criteria occur in one actual choice."""
    if (first.ref == second.ref or first.literal_factor == second.literal_factor
            or not all(_FACTOR.fullmatch(axis.literal_factor) for axis in (first, second))):
        return None

    source = _span_field(fields, settlement, answer_fields)
    if not source or settlement.quote != source['text']:
        return None

    # The other input field or a later correction can qualify the recorded choice.
    # This reader only interprets a standalone complete source field.
    if any(entry['record'] == source['record'] and entry['field'] != source['field']
           for entry in fields.values()):
        return None
    supplemented = {entry['record'] for entry in fields.values() if entry['source_role'] != 'ORIGINAL_INPUT'}

    # Each axis needs grounding of its own beyond the shared choice record and
    # beyond the records used by the other structure. Only exact originals count.
    def origin_records(axis):
        return {root_source['record'] for root in axis.roots
                if (root_source := _span_field(fields, root))}

    unavailable = supplemented | {source['record']}
    first_grounding = _independent_grounding(fields, first, origin_records(second) | unavailable)
    second_grounding = _independent_grounding(fields, second, origin_records(first) | unavailable)
    if first_grounding is None or second_grounding is None:
        return None

    if settlement.field_number in answer_fields:
        actual_choice = _before_followup_wish(settlement.quote)
        if actual_choice != settlement.quote:
            # This exact prefix is supported by the complete answer checked above.
            # The future wish remains in the original answer, outside the choice proof.
            settlement = OriginalSpan(settlement.field_number, settlement.start,
                                      settlement.start + len(actual_choice), actual_choice)
    kind, match = _match_choice(settlement.quote, first.literal_factor, second.literal_factor)
    if match is None:
        first, second = second, first
        first_grounding, second_grounding = second_grounding, first_grounding
        kind, match = _match_choice(settlement.quote, first.literal_factor, second.literal_factor)
    if match is None:
        return None

    def located_span(name):
        start, end = match.span(name)
        return OriginalSpan(settlement.field_number, start, end, match[name])

    appraisal = _POST_CHOICE_APPRAISAL.search(settlement.quote)
    return WitnessedStructureRelation(kind, first.ref, second.ref, settlement,
        first_grounding, second_grounding, located_span('first'), located_span('second'),
        located_span('option'), located_span('outcome') if match['outcome'] is not None else None,
        OriginalSpan(settlement.field_number, *appraisal.span(), appraisal[0]) if appraisal else None)


def settlement_sentences(text):
    sentences = re.findall(r'[^。]+。', text)
    return sentences if 2 <= len(sentences) <= 3 and ''.join(sentences) == text else []


def _complete_sentence_settlements(fields, choice_fields, roots):
    """Combine independently cited sentences from a single complete field."""
    for number in choice_fields:
        text = fields[number]['text']
        received = settlement_sentences(text)
        start = 0
        for sentence in received:
            end = start + len(sentence)
            if OriginalSpan(number, start, end, sentence) not in roots:
                break
            start = end
        if start == len(text) and received:
            yield OriginalSpan(number, 0, start, text)


def structure_relation_review(prepared, parent, nodes, retained_axes, shown_axes):
    """Review only finally accepted axes, in their corrected public index order."""
    if len(shown_axes) < 2 or json.loads(prepared.map_correction_sources_json or '[]'):
        return None
    material = json.loads(parent.material_json)
    fields = {entry['field']: entry for entry in material['fields']}
    original_fields = {number: (ref, base) for number, _, ref, base in parent.fields}

    stage = json.loads(prepared.material_json)
    answer_fields = retrospective_answer_fields(stage)

    def source_span(root, allowed_answers=()):
        number, quote = root['field'], root['quote']
        entry = fields[number]
        if ((entry['source_role'] != 'ORIGINAL_INPUT' and number not in allowed_answers)
                or entry['field_path'] not in ('memo', 'memo_action')):
            return None
        source = entry['text']
        start = source.find(quote)
        if start >= 0 and source.find(quote, start + 1) < 0:
            return OriginalSpan(number, start, start + len(quote), quote)
        return None

    origins = {f"{node['node_id']}.u{i}.e{j}": source_span(root)
               for node in nodes if node['perspective'] == 'SELF'
               for i, unit in enumerate(node['units'], 1) if unit['source_mode'] in ('RECORDED', 'PERSON_JUDGMENT')
               for j, root in enumerate(unit['evidence'], 1)}
    structures = [AdmittedStructure(shown_axes.index(visible), raw['decision_factor'],
                       tuple(origins[a] for a in raw['anchors']))
                  for visible, raw in retained_axes
                  if visible in shown_axes and all(origins.get(a) is not None for a in raw['anchors'])]
    if len(structures) < 2:
        return None

    def private_span(span):
        if span is None:
            return None
        record_ref, base = original_fields[span.field_number]
        return dict(field=base.field_path, record_ref=record_ref, source_envelope_id=base.source_envelope_id,
                    start=base.scalar_start + span.start, end=base.scalar_start + span.end, quote=span.quote)

    complete_fields = {entry['field'] for entry in stage['fields']
                       if entry['source_role'] == 'ORIGINAL_INPUT' and entry['field_path'] in ('memo', 'memo_action')
                       and entry.get('fragment_is_complete_field', True)}
    candidates = set(span for span in origins.values() if span and span.field_number in complete_fields)
    confirmed = {source_span(root, answer_fields) for node in nodes if node['perspective'] == 'SELF'
                 for unit in node['units'] if unit['source_mode'] == 'RECORDED' and not unit['unknowns']
                 for root in unit['evidence']}
    choice_fields = complete_fields | answer_fields
    confirmed.update(_complete_sentence_settlements(fields, choice_fields, confirmed))
    candidates.update(span for span in confirmed if span and span.field_number in choice_fields)
    pairs = tuple(combinations(structures, 2))
    views, witnesses = [], []
    for settlement in sorted(candidates, key=lambda span: (span.field_number, span.start), reverse=True):
        if _POST_CHOICE_APPRAISAL.search(settlement.quote) and settlement not in confirmed:
            continue
        for first, second in pairs:
            proof = admit_witnessed_structure_relation(fields, first, second, settlement, answer_fields)
            if proof is None:
                continue
            view = dict(kind=proof.kind, first_index=proof.first_ref, second_index=proof.second_ref,
                        description=proof.settlement.quote)
            if view in views or not safe_structure_relations([view], len(shown_axes)):
                continue
            views.append(view)
            witnesses.append(dict(settlement=private_span(proof.settlement),
                first_grounding=private_span(proof.first_grounding), second_grounding=private_span(proof.second_grounding),
                first_factor=private_span(proof.first_factor), second_factor=private_span(proof.second_factor),
                selected_option=private_span(proof.selected_option), confirmed_outcome=private_span(proof.confirmed_outcome)))
            if proof.recorded_appraisal is not None:
                witnesses[-1]['recorded_appraisal'] = private_span(proof.recorded_appraisal)
            if len(views) == MAX_RELATIONS:
                break
        if len(views) == MAX_RELATIONS:
            break
    return dict(views=views, witnesses=witnesses) if views else None


def safe_structure_relations(value, axis_count):
    """Accept only the finite public fields, even when the value comes from storage."""
    if type(value) is not list or not 0 < len(value) <= MAX_RELATIONS:
        return []
    for relation in value:
        if (type(relation) is not dict or set(relation) != {'kind', 'first_index', 'second_index', 'description'}
                or relation['kind'] not in ('COEXISTENCE', 'PRIORITY')
                or relation['first_index'] == relation['second_index']
                or not all(type(relation[k]) is int and 0 <= relation[k] < axis_count
                           for k in ('first_index', 'second_index'))
                or type(relation['description']) is not str or not 1 <= len(relation['description']) <= 240
                or not re.fullmatch(r'私は、?[\w・ 、。]+。', relation['description'])):
            return []
    # Older reports could treat a different chooser as the author. Filter
    # that statement on read without losing another independent decision.
    return [row for row in value if any(
        _match_choice(row['description'], literal_split=literal)[0] == row['kind']
        for literal in (False, True))]


def _paired_choice_reading(axes, relations):
    """Compare exactly two supported decisions, never their inferred motives or dates."""
    if len(relations) != 2:
        return None
    choices = []
    for row in relations:
        i, j = row['first_index'], row['second_index']
        if i >= len(axes) or j >= len(axes):
            return None
        first, second = axes[i]['title'], axes[j]['title']
        kind, match = _match_choice(row['description'], first, second)
        if not match or kind != row['kind'] or _POST_CHOICE_APPRAISAL.search(row['description']):
            return None
        option = match['option']
        if (not _FACTOR.fullmatch(first) or not _FACTOR.fullmatch(second)
                or re.search(r'^(?:これ|それ|あれ|[こそあ]の|同じ|別の|今回|前回|こちら|そちら|あちら|どちら|私)', option)
                or re.search(r'[がは]|つもり|ふり|こと$|仮に|例えば|想像|訂正|撤回', option)):
            return None
        choices.append((kind, first, second, option))
    (kind, first, second, left), (other, preferred, remaining, right) = choices
    if {first, second} != {preferred, remaining}:
        return None
    if left == right:
        if kind == other == 'PRIORITY' and first != preferred:
            return (f'どちらも「{left}」を選んでいますが、優先したものは違います。'
                    f'一方では「{first}」、もう一方では「{preferred}」を優先しています。')
        if kind != other:
            priority = first if kind == 'PRIORITY' else preferred
            return (f'どちらも「{left}」を選んでいます。一方では「{priority}」を優先し、'
                    f'もう一方では「{first}」と「{second}」を両立できたと書いています。')
    elif kind == other:
        lead = f'「{left}」を選んだときも「{right}」を選んだときも、'
        if kind == 'PRIORITY' and first == preferred:
            return lead + f'「{second}」より「{first}」を優先しています。'
        if kind == 'COEXISTENCE':
            return lead + f'「{first}」と「{second}」を両立できたと書いています。'
    return None


def structure_relation_text(axes, relations):
    """Keep each saved statement intact underneath a grounded comparison."""
    if comparison := _paired_choice_reading(axes, relations):
        return comparison + '\n' + '\n'.join('「' + row['description'] + '」' for row in relations)
    return '\n'.join(row['description'] for row in relations)


def shared_condition_conclusion(condition):
    return f'「{condition}」という理由は共通していますが、返事は分かれています。'


def shared_condition_reply_cases(axis, origins, choices):
    """Verify two complete, independent written replies without claiming a change of circumstances."""
    if not all(choices) or choices[0][0] != choices[1][0]:
        return False
    condition = choices[0][0]
    if (not condition.startswith(axis['decision_factor']) or len(condition) > 80
            or axis['criterion'] != shared_condition_conclusion(condition)):
        return False
    cases, verbs = [], set()
    for (node, unit, field, quote), (_, action, _, _) in zip(origins, choices, strict=True):
        if (field['source_role'] != 'ORIGINAL_INPUT' or field['field_path'] != 'memo'
                or unit['source_mode'] != 'RECORDED' or unit['unknowns'] or node['node_kind'] != 'CHOICE_OUTPUT'
                or quote != field['text'] or not field.get('fragment_is_complete_field', True)):
            return False
        reply = re.fullmatch(r'私は([^。、はが]+を)(引き受けた|引き受けました|断った|断りました)', action)
        link = re.fullmatch(re.escape(condition) + r'(ので|から|ため)、' + re.escape(action) + '。', quote)
        if not reply or not link:
            return False
        polite = '断りました' if reply[2].startswith('断') else '引き受けました'
        verbs.add(polite)
        cases.append(f'{condition}{link[1]}、{reply[1]}{polite}。')
    return len(verbs) == 2 and axis['case_reading'] == '一方、'.join(cases)


def present_witnessed_reply_flows(graph, relations):
    """Separate the two recorded reasons from their replies on a Premium copy."""
    axes = graph['overview']['primary_structures']
    nodes = {node['node_ref']: node for node in graph['nodes']}
    linked = {row[key] for row in relations for key in ('first_index', 'second_index')}
    for index in linked:
        axis = axes[index]
        refs = axis['node_refs']
        if (axis['scope'] != 'across_records' or len(refs) != 2
                or any(ref not in nodes or sum(ref in a['node_refs'] for a in axes) != 1 for ref in refs)):
            continue
        links = [edge for edge in graph['edges'] if edge['from_ref'] in refs or edge['to_ref'] in refs]
        if (len(links) != 1 or links[0]['relation_kind'] != 'CONTEXT_CONTRAST'
                or [links[0]['from_ref'], links[0]['to_ref']] != refs):
            continue
        pair = [nodes[ref] for ref in refs]
        if any(node['perspective'] != 'SELF' or node['node_kind'] != 'CHOICE_OUTPUT'
               or node['unknowns'] or not node['evidence_badge_count']
               or not node['title'] == node['summary'] == node['explanation'] for node in pair):
            continue
        replies, cases, labels = [], [], []
        for node in pair:
            match = re.fullmatch(r'([^。、]+?)(ので|から|ため)、私は([^。、]+を)(引き受けた|引き受けました|断った|断りました)。',
                                 node['explanation'])
            if not match or not match[1].startswith(axis['title']):
                break
            reason, link, target, act = match.groups()
            polite = '断りました' if act.startswith('断') else '引き受けました'
            cases.append(f'{reason}{link}、{target}{polite}。')
            labels.append(f'{reason} → 私は{target}{act}')
            replies.append((reason, target + act))
        if len(replies) != 2:
            continue
        # The saved case text and contrast must support exactly the same
        # pairing. Keep all original node refs, explanations and categories.
        lead = f"引き受けた理由と断った理由の両方に、{axis['title']}が関わっています。"
        if replies[0][0] == replies[1][0]:
            lead = shared_condition_conclusion(replies[0][0])
        body = '一方、'.join(cases)
        if (axis['description'] != lead + body or links[0]['explanation'] != body
                or links[0]['label'] not in ('／'.join(labels), WITNESSED_REPLY_EDGE)):
            continue
        links[0]['label'] = WITNESSED_REPLY_EDGE
        for node, (reason, reply), case in zip(pair, replies, cases, strict=True):
            node['summary'] = case
            if node['context']:
                node['title'] = f'{reason} → {reply}'
            else:
                node['title'] = reply
                node['context'] = ['選んだ理由', reason]
