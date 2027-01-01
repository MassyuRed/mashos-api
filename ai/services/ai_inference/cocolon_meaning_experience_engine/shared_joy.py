"""Keep the experience the writer enjoyed separate from a model's backstory."""
from __future__ import annotations

from datetime import datetime
import json
import re

from emlis_ai_grounded_observation_plan import _top_level_text
from .diary_attention import _source_fields
from .diary_dialogue import _OTHER
from .diary_evidence import _UNSAFE_TEXT
from .diary_follow import _APPRAISAL, _checked, _OTHER_VOICE, _REPORTED
from .diary_listener import _CAUTION, _RESERVED


_REPAIR = re.compile(
    r'仲直り|和解|(?:関係性?|仲)[がをにはも]、?(?:以前のように|元に|もとに|また|再び)?(?:戻|取り戻|修復|回復)|'
    r'(?:元|もと|以前|前)の(?:関係|仲)に(?:戻|もど)')
_PAUSE = re.compile(r'ためら|躊躇|迷った|迷ってい?た')
_ROUTINE = re.compile(r'(?:いつも|普段|ふだん|これまで|今まで)(?:どおり|通り|のように|みたいに|と同じ(?:ように)?|と変わらず)')
_RANK = re.compile(r'(?:何より|なにより|一番|いちばん|最大|最も)(?:も|の)?(?:うれし|嬉し|喜び|思い出)')
_VALUE = re.compile(r'(?:(?:大切な|大事な|かけがえのない)(?:時間|ひととき|瞬間|思い出)|'
                    r'(?:時間|ひととき|瞬間)を(?:とても)?(?:大切|大事)に感じ)')
_EXCESS = re.compile(r'(?:とても|ものすごく|すごく|非常に|とっても|大きな|強い)'
                     r'(?:(?:温か|あたたか|楽し|たのし)くて、?)?(?:うれし|嬉し|喜び)')
_TOGETHER = re.compile(r'一緒に|いっしょに|二人で|ふたりで|二人とも|みんなで|皆で|お互い|一緒の')
_DENIAL = re.compile(r'(?:^|[。\n])(?:でも、|ただ、)?((?:これで|それで)?(?:仲直り|和解)したわけ(?:では|じゃ)ない)。')
_REPORT = re.compile(
    r'(?P<story>[一-龥々ぁ-んァ-ヶー]{3,48}た(?:の|こと)が(?:うれし|嬉し)かった)と、?'
    r'(?P<from>母|父|姉|兄|妹|弟|娘|息子|友人|友達|同僚|先生)から(?P<how>電話で|メールで|直接)?聞いた。?')


def _overreach(draft, words, levels):
    if re.search('わけでは|わけじゃ|ではな|じゃな|していない|しなかった|というより', draft):
        return False
    # An ordinary interaction after a disagreement does not imply a rupture.
    # Hesitation before speaking is not proof of an earlier emotional state.
    if _REPAIR.search(draft) and not _REPAIR.search(words):
        return True
    if _PAUSE.search(words) and any(cue in draft and cue not in words
                                    for cue in ('緊張', '戸惑', '気まず', '心を通わせ')):
        return True
    account = re.split(r'Emlis\s*(?:も|は|が)', draft, maxsplit=1)[0]
    if _VALUE.search(account) and not re.search('大切|大事|かけがえ', words):
        return True
    if _RANK.search(account) and not re.search('何より|なにより|一番|いちばん|最大|最も', words):
        return True
    if levels['喜び'] != 'strong' and _EXCESS.search(account) and not _EXCESS.search(words):
        return True
    # A selected emotion has no past date of its own.
    return ('不安' in levels and '不安' not in words
            and re.search(r'(?:昨日|前日|前回|先週|昨夜|一昨日)[^。！？]{0,42}不安', draft))


def _report_only(memo, draft, current):
    """Keep an attributed report. A second sentence can invent its effect."""
    from .diary_attribution import _kinship, _MIND

    report = re.fullmatch(
        r'(母|父|姉|兄|妹|弟|娘|息子)が(?:電話で|メールで|直接)?、?'
        r'([一-龥々ぁ-んァ-ヶー]{3,50})(?:うれし|嬉し)かったと(?:言った|話した|言っていた)。'
        r'(?:(?:私|僕|わたし)は(?:まだ|今も)?[一-龥々ぁ-んァ-ヶー]{1,20}ていない。?)?', memo)
    first, _, last = draft.partition('。')
    if (not report or not _TOGETHER.search(report[2]) or _CAUTION.search(_ROUTINE.sub('', report[2]))
            or _MIND.search(memo.partition('。')[2]) or _EXCESS.search(first)
            or not first.startswith((_kinship(report[1]) + 'が', _kinship(report[1]).replace('さん', '様') + 'が'))
            or not re.search(r'(?:うれし|嬉し)かったと[^。]{0,12}(?:話|言|おっしゃ)', first)
            or re.search('Emlis|私|かも|だろう|わけ|ではな|じゃな|他の|というより|[？?]', last)
            or not re.fullmatch(r'[^。]{1,24}を聞(?:いて|けて)、?(?:少し|ちょっと|とても)?'
                                r'(?:嬉し|うれし)い気持ちに(?:なった|なられた)[^。]{0,22}。', last.strip())):
        return None
    activity = _TOGETHER.split(report[2])[-1]
    if len(activity) >= 3 and activity in first:
        return _checked(first + '。', current)


def _reported_joy(memo, draft, current):
    # Hearing about someone's joy is not necessarily what delighted the author.
    # Preserve the entire indirect report without deciding whose joy it was.
    from .diary_attribution import _kinship

    report = _REPORT.fullmatch(memo)
    if (not report or not _TOGETHER.search(report['story']) or not _OTHER.search(report['story'])
            or _OTHER_VOICE.search(memo) or _CAUTION.search(_ROUTINE.sub('', memo))
            or not re.search(r'聞(?:いて|けて|けた|いた)[^。！？]{0,14}(?:うれし|嬉し|喜び)', draft)):
        return None
    story = re.sub(r'(?<![一-龥々])[父母姉兄弟妹](?=と|が)', lambda m: _kinship(m[0]), report['story'])
    return _checked(f'{_kinship(report["from"])}から{report["how"] or ""}、{story}と聞いたんですね。', current)


def _point(memo):
    # Take a whole closing appraisal, never a fragment inside dialogue or a
    # qualification. A later correction or a second appraisal stays separate.
    parts = [s.strip() for s in re.split('[。！!\r\n]+', memo) if s.strip()]
    if not parts or len(re.findall('うれし|嬉し', memo)) != 1:
        return None
    last = parts[-1].removesuffix('です')
    named = _APPRAISAL['喜び'].fullmatch(last)
    linked = re.fullmatch(r'(.{6,48}(?:えて|せて|れて|できて|けて|って|んで|いて|して|めて|べて))、?(?:うれし|嬉し)かった', last)
    if (not last.endswith(('うれしかった', '嬉しかった')) or last not in memo
            or not (named and named[1].endswith(('た', 'だ')) or linked)
            or _CAUTION.search(_ROUTINE.sub('', last))
            or any(p.search(last) for p in (_UNSAFE_TEXT, _REPORTED, _OTHER, _OTHER_VOICE, _RESERVED))
            or re.search('でも、|だけど|それが|それを|なのに|作り笑|苦笑|からか|ふざけ|って話|笑われ|と言|という話|というのは|と聞|ような気|振りを|が言|が書|と語', last)):
        return None
    # Preserve a connecting verb as written, rather than guessing its
    # dictionary form, or changing an ability into a completed action.
    return named[1] + 'ことが' if named else linked[1]


def _earlier(request, source, point, prior, record):
    """Compare two independently stated joys only on a shared, concrete topic."""
    current = source['current']
    if (not source.get('current_input_id') or not prior.get('input_id') or not point.endswith('ことが')
            or tuple(request.eius_record_ids or ()) != (prior['input_id'],)
            or prior['input_id'] == source['current_input_id']
            or any(prior.get(k) for k in ('answers', 'interpretation_corrections', 'user_frame_feedback'))
            or record.get('scope') != 'PAST_RECORD' or record.get('active_state') != 'RESOLVED'
            or any(record.get(k) for k in ('annotations', 'conflicts', 'unknowns', 'source_updates'))):
        return None
    old = prior.get('original') or {}
    fields = record.get('active_fields') or []
    memo = old.get('memo') or ''
    if (old.get('emotions') != ['喜び'] or old.get('memo_action') or _UNSAFE_TEXT.search(memo)
            or len(current.get('category') or []) != 1 or current['category'] != old.get('category')
            or any(record.get('metadata', {}).get(k) != old.get(k)
                   for k in ('created_at', 'category', 'emotions', 'emotion_details'))
            or len(fields) != 1 or fields[0].get('source_role') != 'ORIGINAL_INPUT'
            or fields[0].get('field_path') != 'memo' or fields[0].get('text') != memo):
        return None
    try:
        if datetime.fromisoformat(old['created_at']) >= datetime.fromisoformat(current['created_at']):
            return None
    except (KeyError, TypeError, ValueError):
        return None
    earlier = _point(memo)
    if (not earlier or earlier == point or re.search('今日|昨日|今朝|明日|今度|前回|今回|あの日', earlier)):
        return None
    # Category and shared emotion alone do not link two days. The object of
    # both appraisals must also recur in the same more specific phrase.
    for obj in re.findall(r'([一-龥々ァ-ヶー]{2,12})を', point):
        if obj in {'自分', '一緒', '二人', '相手', '気持ち', '昨日', '今日', '今回'} or obj+'を' not in earlier:
            continue
        phrases = re.findall(re.escape(obj) + r'の[一-龥々ァ-ヶー]{1,8}[ぁ-ん]?[一-龥々]{1,4}', current['memo'])
        if any(phrase in memo for phrase in phrases):
            return re.sub('^自分の', 'ご自身の', earlier)
    return None


def _remembered(memo):
    # A concrete detail the writer specifically recalls just before naming
    # their joy. Do not infer whom it belonged to, or use the model's detail.
    lines = [s.strip() for s in re.split('[。！!\r\n]+', memo) if s.strip()]
    if len(lines) < 2:
        return None
    focus = re.fullmatch(
        r'(?:それでも、|でも、)?(?:今も|今でも|書いているうちに|帰り道に)?'
        r'(?:浮かぶ|思い浮かぶ|思い出す|心に残った|覚えている)のは、?'
        r'([一-龥々ァ-ヶーぁ-ん]{3,28})(?:だ|です|だった)', lines[-2])
    if (not focus or re.search('は|が|だけ|って|こと|のに|たとき|さん|誰|自分|なぜ|から|悲し|寂し|つら|悔し', focus[1])
            or any(p.search(focus[1]) for p in (_UNSAFE_TEXT, _CAUTION, _RESERVED, _OTHER_VOICE))):
        return None
    # Do not pick up an unrelated thought just because it is adjacent.
    terms = re.findall('[一-龥々ァ-ヶー]{2,}', focus[1])
    if any(term in s for term in terms for s in lines[:-2]):
        return focus[1]
    return None


def receive(text, source, request):
    current = source.get('current') or {}
    if (not getattr(request, 'writer_material_json', None) or not getattr(request, 'polite_observation', False)
            or request.eius_reread or request.eius_context_json or request.account_scope
            or any(source.get(k) for k in ('current_answers', 'prior_answers', 'interpretation_corrections',
                                           'user_frame_feedback', 'watashi_map_reception', 'response_purpose'))
            or '喜び' not in (current.get('emotions') or ())):
        return None
    levels = {d.get('type'): d.get('strength') for d in current.get('emotion_details') or []}
    if ('喜び' not in levels or set(levels) - {'喜び', '不安'}
            or set(levels) != set(current['emotions'])):
        return None
    memo, action = (current.get(k) or '' for k in ('memo', 'memo_action'))
    words = memo + '\n' + action
    if not (_ROUTINE.search(words) or _PAUSE.search(words)):
        return None
    visible = _top_level_text(text)
    authored = _top_level_text(memo)
    event = _top_level_text(action)
    if (not visible or not authored or event is None
            or not (_ROUTINE.search(authored + '\n' + event) or _PAUSE.search(authored + '\n' + event))):
        return None
    # A self-contained denial immediately before the appraisal is evidence
    # about that relationship only. Leave every other qualification in place.
    denial = _DENIAL.search(authored)
    ungrounded = _overreach(visible, authored + '\n' + event, levels)
    safe = words
    if denial and authored == memo:
        if not (('複雑' in visible and '複雑' not in words) or
                (_REPAIR.search(visible) and not re.search('わけでは|わけじゃ|ではない|じゃない|していない', visible))):
            return None
        safe = words.replace(denial[0], '。', 1)
    elif not ungrounded and 'を聞' not in visible:
        return None
    if (_UNSAFE_TEXT.search(safe.replace('「', '').replace('」', ''))
            or re.search('言い直|作り笑|無理に笑|苦笑|話だそう|本当は違|実は違|というのは|作り話|冗談|嫌がらせ|嘲笑|笑いもの|無理やり|いじめ|ふりを', words)):
        return None
    writer = json.loads(request.writer_material_json)
    records = writer.get('records') or []
    past = source.get('past_user_records') or []
    if (not records or len(records) != len(past) + 1 or source.get('kokoro_comparison')
            or any(r.get('scope') != 'PAST_RECORD' for r in records[1:])):
        return None
    if past and (re.search('以前|この前|前回|過去', visible)
                 or any(date not in authored for date in re.findall('先月|先週', visible))):
        return None
    active = _source_fields(dict(writer, records=records[:1]))
    if (not active or any((current.get(k) or '') != active[0].get(k, '') for k in ('memo', 'memo_action'))
            or any(current.get(k) != records[0]['metadata'].get(k)
                   for k in ('created_at', 'category', 'emotions', 'emotion_details'))):
        return None

    if (not action and not past and len(levels) == 1 and authored == memo and visible == text
            and 'を聞' in visible and not re.search('聞|嬉し|うれし', memo.partition('。')[2])):
        if report := _report_only(memo, visible, current):
            return report
    if not denial and not ungrounded:
        return None
    if not action and not past and levels == {'喜び': 'weak'} and _EXCESS.search(visible) and authored == memo:
        if report := _reported_joy(memo, visible, current):
            return report
    point = _point(memo)
    if (not point or point.removesuffix('ことが') not in authored
            or not (_TOGETHER.search(point) or _ROUTINE.search(point))
            or re.search('悲し|寂し|つらい|つらかった|悔し', point)):
        return None
    if denial:
        if (authored != memo or not authored[denial.end():].strip().startswith(point.removesuffix('ことが'))
                or len(levels) != 1 or past or action or len(_REPAIR.findall(words)) != 1):
            return None
        return _checked(f'{denial[1]}のですね。{point}、うれしかったと伺って、Emlisもうれしいです。', current)
    # Do not use unconfirmed details or fragments of the rejected explanation.
    if (len(past) == 1 and len(levels) == 1 and not request.brief_free_turn
            and writer.get('source_context_version') == 'bound_field_and_answer_context.v1'
            and writer.get('schema_version') == request.meaning_profile):
        before = _earlier(request, source, point, past[0], records[1])
        if before:
            first = f'以前は、{before}うれしかったんですね。'
            result = first + f'今回は、{point[:-1]}を、Emlisも一緒に喜びたいです。'
            if checked := _checked(result, current):
                return checked
    degree = {'weak': '少し', 'medium': '', 'strong': 'とても'}[levels['喜び']]
    feeling = f'{point}、{degree}うれしかったんですね。'
    if '不安' in levels:
        other = {'weak': '少し不安なお気持ちも', 'medium': '不安なお気持ちも', 'strong': '大きな不安も'}[levels['不安']]
        return _checked(f'{other}あったのですね。{point}、{degree}うれしかったと伺って、Emlisもうれしいです。', current)
    detail = _remembered(memo)
    if detail and detail in authored:
        return _checked(f'{feeling}「{detail}」と聞いて、Emlisまで笑顔になりました。', current)
    if shared := _ROUTINE.search(point):
        prior = re.search(
            r'(?:^|[。\n])(?:今日は|今朝は)?([^。！？\n]{2,26}のを(?:少し|ちょっと)?(?:ためらった|迷った))。\s*'
            + re.escape(point.removesuffix('ことが')), authored)
        if (prior and prior[1] in memo and not re.search('私|僕|俺|[がは]|けど|だったら|なら|そうだ|と言|と聞', prior[1])
                and not _UNSAFE_TEXT.search(prior[1])):
            if prior[1].endswith('迷った'):
                return _checked(f'{prior[1]}あと、{feeling}Emlisも一緒に喜んでいます。', current)
            return _checked(f'{feeling}{prior[1]}あとの「{shared[0]}」に、Emlisも笑顔になりました。', current)
        return _checked(f'{feeling}「{shared[0]}」というひと言に、Emlisも笑顔になりました。', current)
    return _checked(f'{point}、{degree}うれしかったと伺って、Emlisもうれしいです。', current)
