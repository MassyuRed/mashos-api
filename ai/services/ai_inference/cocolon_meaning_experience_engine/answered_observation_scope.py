"""Bind a response to the event asked about and the speaker of each answer.

The caller admits the model reply. This module only uses its bound material.
The same reading supports a reply arriving now and a saved question being reopened.
"""
from __future__ import annotations

from dataclasses import replace
import json
import re

from .emlis_question_wording import received_question_event
from .observation_feeling_time import adds_feeling_interpretation, contradicts_feeling
from .observation_speakers import DECISION_RELATIVES, NAMED_DECISION_ACTOR, OTHER_JOY_SPEAKER


_TOOL_NOUNS = ('道具', '工具', '器具', '機材', '機器', '装置')
_TOOL_MODIFIER = re.compile(r'^(?:手回し|手動式?|電動式?|足踏み式?|卓上型?|家庭用|業務用|小型|大型)の?')
_WEIGHT_PREDICATE = r'(?:重(?:た?かった|たい|い|た?くて|た?く感じ)|ずっしり)'
_WEIGHT_NOUN = r'(?:重た?さ|重量)'
_WEIGHT_QUALIFIER = r'(?:実際に|物理的に|物理的な|ずいぶん|思ったより(?:も)?|かなり|とても|少し)?'
_WEIGHT_DISCLAIMER = re.compile(
    r'(?:わけ|訳|ということ|という意味|のこと|の話)?(?:ではな|ではありませ|じゃな|とは限ら)'
    r'|については(?:書|触|述|分か|わか)|かどうか|とは(?:断定|言え)|と(?:は)?書かれていま(?:せん|せぬ)')


def _tool_weight_relation(material):
    from emlis_watashi_map_context import _current_choice

    current = material['current']
    choice = _current_choice(current)
    nouns = list(_TOOL_NOUNS)
    # A model or abbreviation with Latin letters can fall outside the
    # map's choice vocabulary. It still cannot explain the feeling.
    if not choice and re.search('ノート(?:PC|ＰＣ)を使', current.get('memo') or '') and re.search(
            r'(?:^|、)私はノート(?:PC|ＰＣ)を買(?:った|いました)[。.]?$', current.get('memo_action') or ''):
        nouns.extend(('パソコン', 'ノートPC', 'ノートＰＣ'))
    if choice and choice[0] + 'を使' in (current.get('memo') or ''):
        nouns.extend((choice[0], '本体'))
        # A writer can substitute the class of a tool or instrument for
        # the name given by the person. Do not infer that person's reason
        # even if the draft puts its new statement inside quotation marks.
        for names, category in (
            (('一眼レフ', 'ミラーレス', 'デジカメ', 'カメラ'), 'カメラ'),
            (('バイオリン', 'ヴァイオリン', 'ギター', 'チェロ', 'フルート', 'サックス'), '楽器'),
            (('ノートPC', 'パソコン', 'ノートパソコン'), 'パソコン'),
        ):
            if choice[0].endswith(names):
                nouns.append(category)
        # The writer can shorten the device name (手回しミシン → ミシン).
        # Restrict this to the same device the person both used and chose.
        # Apply the same reading to the person's own evidence below.
        head = _TOOL_MODIFIER.sub('', choice[0], count=1)
        if 2 <= len(head) < len(choice[0]):
            nouns.append(head)
    tool = '(?:' + '|'.join(re.escape(noun) for noun in nouns) + ')'
    return re.compile(
        rf'{tool}(?:自体|そのもの|本体)?(?:の{_WEIGHT_QUALIFIER}{_WEIGHT_NOUN}'
        rf'|(?:が|は|って)[、， ]?{_WEIGHT_QUALIFIER}{_WEIGHT_PREDICATE}'
        rf'|を(?:持つと|持ったら|持ってみると|持ち上げると|運ぶと)[、， ]?{_WEIGHT_QUALIFIER}{_WEIGHT_PREDICATE}'
        rf'|(?:の練習を(?:され|して)|を(?:手に取り|持って|使い|使って))[、，] ?その{_WEIGHT_NOUN})'
        rf'|(?:重たい|重い|ずっしり(?:と)?した){tool}')


_REPORTED_TOOL_WEIGHT = re.compile(
    rf'(?:持ち上げ|手に持|持つと|持ったら|持ってみると|抱え|運ん)[^。！？\n]{{0,12}}(?:{_WEIGHT_PREDICATE}|{_WEIGHT_NOUN})'
    r'|(?:重量|物理的な重さ)|[0-9０-９]+(?:[.．][0-9０-９]+)?[ 　]*(?:キログラム|キロ|[kｋ][gｇ])')
_INFERRED_WEIGHT_MEANING = re.compile(
    r'(?:重さ|重み|重量)(?:の先に|の奥に|の裏に)[^。！？\n]{0,24}(?:怖|恐|不安|悲し|寂し|苦し)'
    r'|(?:重さ|重み|重量)(?:こそ)?が[^。！？\n]{0,28}特別な証'
    r'|(?:重さ|重み|重量)[^。！？\n]{0,58}(?:内面|価値観|大切にしている何か)[^。！？\n]{0,24}(?:象徴|表し|結びつ|結び付|表れ)')
_CAUSE_OF_WEIGHT = re.compile(
    r'(?:責任感?|重圧|プレッシャー|期待|負担|不安|達成感|緊張|疲労|疲れ|自信|義務感|罪悪感)')


def _new_weight_explanation(wording, originals):
    # 「重かった」 does not license a choice between the physical,
    # emotional and interpersonal meanings of that word. Do not infer
    # a particular burden even when it is hedged as a possibility.
    authored = [row.get(field) or '' for row in originals for field in ('memo', 'memo_action')]
    for clause in re.split(r'[。！？\n]', wording):
        if not re.search(r'重(?:さ|み|かった|く感じ)|重量', clause):
            continue
        for mention in _CAUSE_OF_WEIGHT.finditer(clause):
            if (not any(mention[0] in field for field in authored)
                    and not _WEIGHT_DISCLAIMER.search(clause[mention.end():mention.end() + 14])):
                return True
    return False


_ANSWER_STEM = (
    r'(?P<degree>少し|とても|本当は|まだ|全然|あまり|かなり|ちょっと)?'
    r'(?P<stem>嬉し|うれし|寂し|さびし|さみし|悲し|苦し|つら|辛|怖|こわ|重|楽し|軽)')
_ANSWER_ENDING = r'い|かった|くない|くなかった'
_ANSWER_STATE = _ANSWER_STEM + rf'(?P<ending>{_ANSWER_ENDING})'
_ANSWER_FEELING_TIME = re.compile(
    r'(?P<time>(?:その|あの)(?:時|とき)|当時|今|現在)(?:は|も)[、，, 　]*'
    rf'(?P<actor>(?:私|わたし|僕|ぼく|俺|おれ|自分)(?:には|にも|は|も))?(?P<feeling>{_ANSWER_STATE})(?:です)?[。．.]?')


def _single_received_event(material):
    """Only infer a single speaker when the whole note is the one occasion asked about."""
    from .emlis_question import _FACTUAL_RECEIVED, _RECEIVED_REACTION
    from .emlis_question_wording import _CONVERSATION_FOCUS

    current = material['current']
    if (material.get('response_purpose', {}).get('stage') != 'REFINED' or len(material['current_answers']) != 1
            or current.get('memo_action') or any(material.get(field) for field in (
                'past_user_records', 'prior_answers', 'interpretation_corrections', 'user_frame_feedback'))):
        return None
    prompt = material['current_answers'][0].get('ai_question_context', '')
    event = received_question_event(prompt)
    # A question about a negated feeling can use the conversational wording.
    if not event and (focus := _CONVERSATION_FOCUS.fullmatch(prompt)) and focus['scene'].endswith('とき'):
        event = focus['scene'][:-2]
    memo = (current.get('memo') or '').strip().rstrip('。．.')
    if (event and _FACTUAL_RECEIVED.search(event) and memo.startswith(event)
            and _RECEIVED_REACTION.fullmatch(memo[len(event):])
            and not re.search(r'「|」|。|！|？|(?:私|わたし|僕|ぼく|俺|おれ)(?:は|が|の)', event)):
        return event
    return None


def _answered_reception_scene(answer, claims, memo, *, single_event=None):
    from .emlis_question import _FACTUAL_RECEIVED, _RECEIVED_REACTION

    event = single_event or received_question_event(answer.get('ai_question_context', ''))
    feeling = _ANSWER_FEELING_TIME.fullmatch(answer['text'].strip())
    if (not event or not re.fullmatch(r'[^「」。！？\n]{2,80}', event)
            or not feeling or not _FACTUAL_RECEIVED.search(event)
            or (feeling['actor'] and not single_event)):
        return None
    expressed = feeling['feeling']
    authored = (feeling['actor'] or '') + expressed
    scope = 'present' if feeling['time'] in ('今', '現在') else 'past'
    if not any(c['time_scope'] == scope and c['claim_anchor'].removesuffix('です') == authored and any(
            f['source_role'] == 'SUPPLEMENTAL_ANSWER' and f.get('answer_id') == answer['answer_id']
            and f['text'] == answer['text'].strip().rstrip('。．.') for f in c['source_fragments']) for c in claims):
        return None
    # A long memo can keep a contrast in a single feeling claim. Its exact
    # original source span still identifies the event and its written feeling.
    matches = []
    for claim in claims:
        for f in claim['source_fragments']:
            if (f['source_role'] != 'CURRENT_INPUT' or f['field'] != 'memo' or not f['text'].startswith(event)
                    or memo[f['scalar_start']:f['scalar_end']] != f['text']):
                continue
            rest = f['text'][len(event):]
            parsed = _RECEIVED_REACTION.fullmatch(rest)
            if not parsed or claim['claim_anchor'] not in (f['text'], parsed['stem'] + parsed['ending']):
                continue
            degree = re.search(r'(?:あまり|少し|ちょっと|まだ|全然|とても|かなり|本当に)$', rest[:parsed.start('stem')])
            original = (degree[0] if degree else '') + parsed['stem'] + parsed['ending']
            if original.endswith('かった'):
                matches.append((f['scalar_start'], original))
    if len(set(matches)) != 1:
        return None
    if event.endswith('ました'):
        event = event.removesuffix('ました') + 'た'
    return event, matches[0][1], scope, expressed


def answered_reception_scenes(material, *, single_event=None):
    """Return the distinct received occasions tied to this thread’s resolved answers."""
    answers = material.get('current_answers') or []
    meaning = material.get('answer_meaning') or {}
    if (material.get('response_purpose', {}).get('stage') != 'REFINED' or not 1 <= len(answers) <= 3
            or meaning.get('assessment') != 'RESOLVED' or meaning.get('inactive_claims')
            or meaning.get('unresolved_parts') or material.get('user_frame_feedback')):
        return ()
    claims = [c for c in meaning.get('active_claims', ()) if c['kind'] == 'reaction'
              and c['actor'] == 'current_user' and c['modality'] == 'feeling']
    scenes = [_answered_reception_scene(a, claims, material['current'].get('memo') or '',
                                         single_event=single_event) for a in answers]
    if any(scene is None for scene in scenes) or len({scene[0] for scene in scenes}) != len(answers):
        return ()
    return scenes


def _reverses_written_feeling(visible, scenes):
    for event, original, _, _ in scenes:
        negated = re.search(r'(嬉し|うれし|悲し|寂し|さびし|苦し|怖|こわ|楽し)くなかった$', original)
        if not negated:
            continue
        stem = negated[1]
        names = [stem + 'さ', stem + 'かった']
        if stem in ('嬉し', 'うれし'):
            names.extend(('嬉しさ', 'うれしさ', '喜び', '嬉しかった', 'うれしかった'))
        elif stem == '悲し':
            names.append('悲しみ')
        # Require the same occasion and its positive predicate. A different
        # occasion may legitimately have a different feeling.
        event_link = (re.escape(event) + r'(?:こと(?:自体)?(?:への|は|で)|とき(?:に|は)?|時(?:に|は)?|のは)'
                      + '|' + re.escape(event.removesuffix('た')) + 'て')
        positive = re.compile(rf'(?:{event_link})[、， ]?(?:' + '|'.join(names) + ')')
        for match in positive.finditer(visible):
            if not re.match(r'(?:ではな|はな|はありませ|と(?:は)?言え|(?:わけ|訳)ではな)', visible[match.end():]):
                return True
    return False


def _scene_reception(scene):
    from .emlis_question import _FEELING_ALIASES

    event, original, scope, expressed = scene
    if scope == 'present':
        return f'{event}ときは{original}んですね。今は{expressed}と聞かせてくださって、ありがとうございます。'
    if original == expressed:
        return f'{event}ときは、{expressed}んですね。'
    first, answer = (re.search(_ANSWER_STATE + '$', text) for text in (original, expressed))
    if (first and answer and _FEELING_ALIASES.get(first['stem'], first['stem'])
            == _FEELING_ALIASES.get(answer['stem'], answer['stem'])
            and first['ending'].startswith('くな') != answer['ending'].startswith('くな')):
        # Both sources remain active. Neither a correction nor simultaneous feelings are implied.
        return f'{event}ときのことを、最初の記録では「{original}」、今のお答えでは「{expressed}」と書いてくださったのですね。'
    feeling = expressed.removesuffix('重かった') + '重く感じた' if expressed.endswith('重かった') else expressed
    return f'{event}ときは、{original.removesuffix("かった")}くて、{feeling}んですね。'


def _prior_scene_receptions(scenes):
    previous = []
    for scene in scenes:
        event, original, scope, expressed = scene
        if scope == 'present':
            previous.append(f'{event}ときは{original}ことと、今は{expressed}ことも聞かせてくださいました。')
        else:
            previous.append(_scene_reception(scene))
    return ''.join(previous)


_OTHER_HOLDER = rf'(?:私|僕|ぼく|わたし|俺|おれ|Emlis|{OTHER_JOY_SPEAKER}|姉|兄|妹|弟|母|父)'
_ANSWER_HOLDER = re.compile(
    rf'(?:(?P<other>{_OTHER_HOLDER})|ご自身|ご自分|あなた|自分)(?:には|にも|にとっては?|が|は|も)[、，, 　]*$')
_ANSWER_WHEN = re.compile(
    r'(?P<when>今|いま|現在|当時|(?:その|あの|た)(?:時|とき))(?:には|にも|は|に|も)?[、，, 　]*$')
_REPLIED_STATE = re.compile(
    rf'{_ANSWER_STEM}(?P<ending>{_ANSWER_ENDING}|く感じた|く感じる|く感じていた|く感じている)')
_ANSWER_INTERPRETATION = re.compile(
    r'(?:気持ち|感情|思い|言葉)の裏|きっかけとして|もしかすると|かもしれ(?:ない|ません)|'
    r'として表れ|呼び起こし|を示して|が心に残|どう結びつ|結びついて')


def _adds_answer_interpretation(material, visible):
    """Neither the question nor a simple feeling supplies a reason or hidden motive."""
    source = material['current']['memo'] + material['current_answers'][0]['text']
    return (adds_feeling_interpretation(visible, source)
            or any(hit[0] not in source for hit in _ANSWER_INTERPRETATION.finditer(visible)))


def _misstates_answer(visible, scope, answer, original=None):
    """Check only the answered feeling, excluding quoted and unrelated statements."""
    from .emlis_question import _FEELING_ALIASES

    if contradicts_feeling(visible, answer, now=scope == 'present', original=original):
        return True
    expected = re.fullmatch(_ANSWER_STATE, answer)
    stem = _FEELING_ALIASES.get(expected['stem'], expected['stem'])
    for state in _REPLIED_STATE.finditer(visible):
        if _FEELING_ALIASES.get(state['stem'], state['stem']) != stem:
            continue
        after = visible[state.end():]
        # Both 「そのとき、ご自身は」 and 「ご自身はそのとき」 qualify the same predicate.
        holder = _ANSWER_HOLDER.search(visible, 0, state.start())
        when = _ANSWER_WHEN.search(visible, 0, holder.start() if holder else state.start())
        if when and not holder:
            holder = _ANSWER_HOLDER.search(visible, 0, when.start())
        other = holder and holder['other']
        if other == 'Emlis' and state['ending'] != expected['ending']:
            # An expression of thanks from Emlis need not mirror the writer's past feeling.
            continue
        if other or re.match(rf'のは[、， ]*{_OTHER_HOLDER}(?:だ|で(?!はな)|な)', after):
            return True
        present = when and when['when'] in ('今', 'いま', '現在')
        negated = state['ending'].startswith('くな')
        if re.match(r'(?:わけ|訳|の|こと)(?:では|じゃ)(?:ない|なかった|ありません)', after):
            negated = not negated
        elif not present and state[0] == original:
            continue
        if ((when and present != (scope == 'present')) or state['degree'] != expected['degree']
                or negated != expected['ending'].startswith('くな')):
            return True
    return False


_ANSWER_REPORT = re.compile(
    rf'(?P<speaker>{"|".join(DECISION_RELATIVES)}|{NAMED_DECISION_ACTOR})[はが][、，]?'
    r'(?:「(?P<quote>[^「」『』]+)」|『(?P<inner>[^「」『』]+)』)'
    r'と(?:言った|話した|言いました|話しました|言っていた|話していた)[。．.]?')


def _receive_revised_feeling(material, visible):
    """A superseded reaction cannot be used to supply the earlier half of a contrast."""
    meaning = material['answer_meaning']
    answer, = material['current_answers']
    revised = [f for claim in meaning['active_claims']
               if claim['kind'] == 'reaction' and claim['actor'] == 'current_user'
               and claim['modality'] == 'feeling' and claim['time_scope'] == 'past'
               for f in claim['source_fragments']
               if f['source_role'] == 'SUPPLEMENTAL_ANSWER' and f.get('answer_id') == answer['answer_id']
               and answer['text'][f['scalar_start']:f['scalar_end']] == f['text']]
    if len(revised) != 1:
        return None
    stated = _ANSWER_FEELING_TIME.fullmatch(revised[0]['text'])
    if not stated or stated['time'] in ('今', '現在'):
        return None
    expressed = stated['feeling']
    if (_misstates_answer(visible, 'past', expressed) or _adds_answer_interpretation(material, visible)
            or any(c['kind'] == 'reaction' and c['claim_anchor'] in visible for c in meaning['inactive_claims'])):
        return f'そのときは{expressed}のですね。あらためて聞かせてくださって、ありがとうございます。'
    return None


def _clarify_answer_voice(material, visible):
    """Unresolved text can be acknowledged as such, never used to revise a recorded feeling."""
    from .emlis_answer_update import _CORRECTION_META

    meaning = material.get('answer_meaning') or {}
    if meaning.get('assessment') == 'RESOLVED' and meaning.get('inactive_claims'):
        return _receive_revised_feeling(material, visible)
    if meaning.get('assessment') not in {'PARTIAL', 'UNRESOLVED'} or meaning.get('inactive_claims'):
        return None
    text = material['current_answers'][0]['text'].strip()
    feeling = _ANSWER_FEELING_TIME.fullmatch(text)
    inferred = _adds_answer_interpretation(material, visible)
    if feeling:
        scope = 'present' if feeling['time'] in ('今', '現在') else 'past'
        if inferred or _misstates_answer(visible, scope, feeling['feeling']):
            return f'「{text.rstrip("。．.")}」と、ご自身の気持ちを聞かせてくださってありがとうございます。'
        return None
    if not inferred and not re.search(r'訂正|間違|誤って|書き直', visible):
        return None
    reported = _ANSWER_REPORT.search(text)
    if not reported:
        return None
    other = reported['speaker']
    quote = reported['quote'] or reported['inner']
    markers = [phrase for phrase in re.split('[。．.]', quote) if _CORRECTION_META.fullmatch(phrase)]
    remainder = (text[:reported.start()] + text[reported.end():]).strip()
    speaker = DECISION_RELATIVES.get(other, other)
    if len(markers) != 1:
        return None
    if not inferred and (other in visible or speaker in visible) and not re.search(
            r'(?:あなた|ご自身)(?:が|は)[^。！？]{0,18}(?:訂正|間違|誤って|書き直)', visible):
        return None
    if remainder and not _ANSWER_FEELING_TIME.fullmatch(remainder):
        return None
    statement = f'「{markers[0]}」と話されたのは、{speaker}なのですね。'
    if remainder:
        statement += f'ご自身のお気持ちは「{remainder.rstrip("。．.")}」と聞かせてくださったのですね。'
    return statement


def receive_answered_feelings(reply, request, *, final_answer):
    """Keep the speaker, timing and polarity of the feeling bound to each question."""
    from emlis_ai_grounded_observation_plan import _top_level_text

    material = json.loads(request.material_json)
    if not material.get('current_answers'):
        return reply
    visible = _top_level_text(reply.text)
    if not visible:
        return reply
    single_event = _single_received_event(material)
    scenes = answered_reception_scenes(material, single_event=single_event)
    if not scenes:
        clarified = _clarify_answer_voice(material, visible) if single_event else None
        return replace(reply, text=clarified) if clarified else reply
    event, original, scope, expressed = scenes[-1]
    latest = _scene_reception(scenes[-1])
    thanks = 'そのときの気持ちを聞かせてくださって、ありがとうございます。'
    # A pre-validation recovery may already contain the clean latest answer.
    # A terminal observation must also retain the earlier answered occasions.
    if final_answer and len(scenes) > 1:
        simple_latest = (scope == 'past' and re.fullmatch(
            re.escape(event) + r'(?:とき|時)(?:は|も|に)?[、， ]?' + re.escape(expressed)
            + r'(?:んですね|のですね|のです(?:ね)?)。[ 　]*(?:' + re.escape(thanks) + r')?', reply.text))
        if reply.text in (latest, latest + thanks) or simple_latest:
            return replace(reply, text=_prior_scene_receptions(scenes[:-1]) + reply.text)
    misread = single_event and (_misstates_answer(visible, scope, expressed, original)
                                or _adds_answer_interpretation(material, visible))
    if not misread and not _reverses_written_feeling(visible, scenes):
        if not any(scope == 'past' and feeling.endswith('重かった') for _, _, scope, feeling in scenes):
            return reply
        relation = _tool_weight_relation(material)
        # Quotation marks may conceal an invented quote in a causal
        # explanation. Check what was attributed, retaining its negation.
        wording = re.sub('[「」『』“”]', '', reply.text)
        physical = any(not _WEIGHT_DISCLAIMER.search(clause[match.end():])
                       for clause in re.split(r'[。！？\n]', wording) for match in relation.finditer(clause))
        originals = [material['current'], *(row['original'] for row in material.get('past_user_records', []))]
        if not (physical or _new_weight_explanation(wording, originals) or _INFERRED_WEIGHT_MEANING.search(visible)) and not re.search(
                r'(?:重さ|重かった)[^。！？]{0,32}(?:物理的な|身体への直接的な)感覚', visible):
            return reply
        for row in originals:
            for field in ('memo', 'memo_action'):
                authored = row.get(field) or ''
                if relation.search(authored) or _REPORTED_TOOL_WEIGHT.search(authored) or _INFERRED_WEIGHT_MEANING.search(authored):
                    return reply
        if (final_answer and len(scenes) == 1 and not material.get('interpretation_corrections')
                and not material.get('prior_answers')):
            # A single question may still follow a recurring activity. Keep
            # that history separate from the feeling, with no causal claim.
            remainder = material['current']['memo'].partition('。')[2].rstrip('。')
            if remainder.startswith(event) and '。' not in remainder and (practice := _shared_practice(material)):
                return replace(reply, text=practice + '\n\n' + latest)
    if final_answer and len(scenes) > 1:
        return replace(reply, text=_prior_scene_receptions(scenes[:-1]) + latest)
    if (single_event and scope == 'past' and original != expressed
            and original.endswith('くなかった') and expressed.endswith('くなかった')):
        return replace(reply, text=f'{event}ときは、{original}んですね。'
                                   f'そのときは{expressed}ことも、聞かせてくださってありがとうございます。')
    return replace(reply, text=latest if scope == 'present' else latest + thanks)


def _shared_practice(material):
    """An exact previous practice detail is independent of today's reactions."""
    from .natural_reply import _PREVIOUS_PRACTICE_DETAIL
    from .natural_reply_cognition import source_context_allows_finite_hints

    first, _, _ = material['current']['memo'].partition('。')
    if not re.fullmatch(r'[^。！？、，「」\r\n]{4,80}練習をしました', first):
        return ''
    details = []
    for record in material.get('past_user_records', ()):
        source = record.get('original') or {}
        prior = source.get('memo') or ''
        if (prior.startswith(first + '。') and source.get('category') == material['current'].get('category')
                and not record.get('interpretation_corrections')
                and not record.get('answers')):
            if match := _PREVIOUS_PRACTICE_DETAIL.fullmatch(prior[len(first) + 1:]):
                details.append(match['practice'])
    if len(details) != 1 or not source_context_allows_finite_hints(first, details[0]):
        return ''
    return f'{first.removesuffix("しました")}されたんですね。以前は、{details[0]}試していましたね。'


_PAST_FEELING_NAMES = {
    '悲しかった': '悲しさ', '寂しかった': '寂しさ', '怖かった': '怖さ',
    '苦しかった': '苦しさ', 'つらかった': 'つらさ', '辛かった': 'つらさ',
    '嬉しかった': '嬉しさ', '楽しかった': '楽しさ',
}


def _paired_reactions(scenes):
    """Compare the two occasions only when each has its own simple pair.

    Do not turn a change of time, negation, intensity or a correction into a
    simultaneous feeling. Keep the first occasion separate in a longer reply.
    """
    if any(when != 'past' for _, _, when, _ in scenes):
        return ''
    pairs = []
    for event, original, _, answer in scenes[-2:]:
        first, second = (_PAST_FEELING_NAMES.get(value) for value in (original, answer))
        if not first or not second or first == second:
            return ''
        pairs.append((event, first, second))
    if set(pairs[0][1:]) == set(pairs[1][1:]):
        return ''
    return '、'.join(f'{event}ときには{first}と{second}を' for event, first, second in pairs) + '感じていたんですね。'


def complete_answered_scenes(reply, request):
    """The first visible response needs every resolved occasion, even with a map.

    Only use events with a unique original span, a matching question and
    an active claim from the exact answer. Never infer a common cause.
    """
    from .natural_reply import QWEN_9B_NATURAL_ALIAS
    from .observation_voice import polite_text

    if reply.model != QWEN_9B_NATURAL_ALIAS:
        return reply
    material = json.loads(request.material_json)
    if material.get('interpretation_corrections') or material.get('prior_answers'):
        return reply
    scenes = answered_reception_scenes(material)
    if not scenes:
        return reply
    if len(scenes) == 1:
        # With a single answer the writer may have repaired a confusion
        # about the weight of an object, leaving only an acknowledgement.
        # Restore only the independently verified practice detail. Don't
        # turn it into a reason or answer any of the remaining questions.
        practice = _shared_practice(material)
        latest = _scene_reception(scenes[0])
        thanks = 'そのときの気持ちを聞かせてくださって、ありがとうございます。'
        if practice and reply.text in (latest, latest + thanks):
            return replace(reply, text=practice + '\n\n' + latest)
        return reply
    # Keep a complete model reply. A feeling written for one occasion
    # cannot supply a missing feeling for another one.
    complete = bool(polite_text(reply.text))
    for event, original, when, feeling in scenes:
        at = reply.text.find(event)
        if at < 0 or reply.text.count(event) != 1:
            complete = False
            break
        end = min((reply.text.find(other) for other, *_ in scenes if reply.text.find(other) > at),
                  default=len(reply.text))
        span = reply.text[at:end]
        if (original.removesuffix('かった') not in span or feeling.removesuffix('かった') not in span
                or (when == 'past' and re.search('今は|今も|現在は|現在も', span))
                or (when == 'present' and not re.search('今|現在', span))
                or (feeling.endswith('重かった') and re.search('物理|重量|重さ|重み', span))):
            complete = False
            break
    practice = _shared_practice(material)
    if complete:
        if practice and '練習' not in reply.text and '以前' not in reply.text and '前回' not in reply.text:
            return replace(reply, text=practice + '\n\n' + reply.text)
        return reply

    lines = []
    for scene in scenes:
        event, original, when, feeling = scene
        if when == 'present':
            lines.append(f'{event}ときは{original}のですね。今は{feeling}と聞かせてくださって、ありがとうございます。')
        else:
            lines.append(_scene_reception(scene))
    if paired := _paired_reactions(scenes):
        lines[-2:] = [paired]
    return replace(reply, text=(practice + '\n\n' if practice else '') + ''.join(lines))
