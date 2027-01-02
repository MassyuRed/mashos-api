"""Keep an initial response within the writer's stated times and choices.

These readings apply to a single record without follow-up, corrections, or
history. They never change a stored source, a question, or the model request.
"""
from __future__ import annotations

import json
import re

from .observation_feeling_time import (
    DEGREE as _DEGREE, FEELING_STEM, adds_feeling_interpretation, contradicts_feeling,
)
from .natural_reply_cognition import read_timed_availability, source_context_allows_finite_hints


# Only use unquoted, single-speaker clauses. A relative's reaction, a
# hypothetical outcome or an explanation already given needs its own reading.
_OTHER_OR_REASON = re.compile(
    r'(?:友人|友達|同僚|先輩|後輩|相手|家族|先生|誰か|彼女?|父|母|姉|妹|兄|弟|息子|娘|さん|くん|ちゃん)[はがも]|'
    r'ので|おかげ|せいで|からこそ|ために|たくて|ように|けれども?、?本当は')
_INFERENCE = re.compile(
    r'証拠|象徴|姿勢|成長|前向き|前を向|本心|本音|本当は|あなたらし|自分のペース|'
    r'乗り越え|からこそ|の裏に|の表れ|弱々し|中程度|かもしれません|準備が整|に違いない')
_TIME_TOPIC = r'[^「」『』。！？、，はが\s]{1,48}'
_THEN_NOW = re.compile(
    rf'(?P<then>{_TIME_TOPIC}(?:た|だ)(?:時|とき)は|(?:当時|前|以前|あの頃)は(?:{_TIME_TOPIC}のが)?)[、，]?'
    rf'(?P<past>{_DEGREE}?{FEELING_STEM}かった)(?:です)?。\s*'
    rf'(?:今|現在|いま)は[、，]?(?P<now>{_TIME_TOPIC}(?:(?:る|く|す|む|う|つ|ぶ|ぐ)と|のが))?[、，]?'
    rf'(?P<degree>{_DEGREE})?(?P<stem>{FEELING_STEM})い(?:です)?')
_NEXT_WISH = re.compile(
    r'(?P<then>(?:あの日|その日|あの時|あのとき|前回|今回|昨日|今日)は?[、，]?'
    r'[^「」『』。！？、，はが\s]{2,48}(?:なくて|て)(?:残念だった|悲しかった|悔しかった))'
    r'(?:けど|けれども?|が|。)[、，]?\s*(?P<next>次(?:は|こそ)|今度は)[、，]?'
    r'(?P<goal>[^「」『』。！？、，はが\s]{1,42}(?:決め|選び|伝え|行き|会い)たい)(?:です)?')
_COMPARISON = re.compile(
    r'(?P<event>(?:今日|今回|今朝)は[、，]?[^「」『』。！？、，はが\s]{1,52}'
    r'(?:でき|け|め|え|れ|せ|げ|べ|て|き))なかった(?:です)?。\s*'
    rf'(?P<comparison>(?:昨日|前回|一昨日|いつも)よりも?{_DEGREE}?(?:悔し|くやし|悲し|つら|辛)かった)(?:です)?')
_PRACTICE = re.compile(
    r'[^。！？「」『』、，はが\s]{0,40}(?:練習|復習|音読|反復|確認)(?:を)?した')
_WISH_AS_DECISION = re.compile(r'ことにし(?:た|ました)|決め(?:た|ました)|決心|決意|決断|すでに|もう選んだ')
_TOGETHER = r'(?:二人で|ふたりで|一緒に|いっしょに)'
_USUAL = r'(?:いつも|普段|ふだん)(?:どおり|通り)(?:に)?'
_SHARED_WISH = re.compile(
    rf'(?P<wish>(?:{_TOGETHER}(?:{_USUAL})?|{_USUAL}{_TOGETHER})'
    r'(?:[一-龥々ァ-ヶー]{2,10}できたら|(?P<place>(?:(?!は|が|を|に|と|で)[一-龥々ぁ-んァ-ヶー]){1,16})に行けたら)[、，]?(?:うれしい|嬉しい))(?:です)?。\s*'
    r'(?:まだ)?(?P<topic>出演|参加|出場|開催|出展|公演|日程|予定|行く日|出かける日)[はが](?:まだ)?'
    r'(?P<state>決まっていない|決まっていません|未定(?:です)?)')
# A shared wish can coexist with a personal choice the writer has not
# made. Neither an invitation nor a feeling of hesitation follows from it.
_POSSIBLE_ACTIVITY = (
    rf'(?P<wish>(?:また)?(?:{_TOGETHER}(?:{_USUAL})?|{_USUAL}{_TOGETHER})'
    r'(?:[一-龥々ァ-ヶー]{2,12}できたら|(?P<place>(?:(?!は|が|を|に|と|で)[一-龥々ぁ-んァ-ヶー]){1,14})に行けたら|'
    # Keep the object, its prefix and its particle in the original wish.
    # A purpose of going (を…に行く) needs an object, never a new が subject.
    r'[おご]?[一-龥々ァ-ヶー]{1,14}[いきぎしちびみりえけげせてべめれ]?'
    r'(?:[をが](?:指せ|観られ|見られ|作れ|読め|弾け|歌え|描け|楽しめ|食べられ)たら|'
    r'を[一-龥々]{1,6}[いきぎしちびみりえけげせてべめれ]?に行けたら))'
    r'[、，]?(?:うれしい|嬉しい))(?:です)?')
_OPEN_INVITATION = re.compile(
    _POSSIBLE_ACTIVITY + r'。\s*'
    r'(?:まだ)?(?P<topic>(?:声を(?:かける|掛ける)|誘う|連絡する)か(?:どうか)?)(?:は|を)?(?:まだ)?'
    r'(?P<state>決めていない|決めていません|未定(?:です)?)')
# The action inside a direct quote is not our proposed activity. Keep
# the speaker's entire wish, including timing and means of travel, intact.
_HEARD_WISH = re.compile(
    r'(?P<who>父|母|兄|姉|弟|妹|娘|息子)が、?「'
    rf'(?P<wish>(?:今度|いつか|次は|また)?、?(?:{_USUAL})?{_TOGETHER}'
    r'[一-龥々ぁ-んァ-ヶー]{2,38}(?:たら|れば)[、，]?(?:うれしい|嬉しい)(?:です)?)」'
    r'と(?:言った|話した|言っていた|話していた)。\s*'
    r'(?:私|わたし|僕)は、?その(?P<word>言葉|一言|ひと言|ひとこと)が、?'
    r'(?P<degree>少し|ちょっと|とても)?(?P<feeling>(?:うれし|嬉し)かった)(?:です)?')
_ASSUMED_OUTCOME = re.compile(
    r'パートナー|相棒|友人|友達|親友|恋人|仲間|夫婦|ご家族|ご夫妻|絆|お二人の関係|'
    r'(?:大切|大事|特別|かけがえのない|仲良し)(?:な|にしている)?(?:お?相手|人|方)|'
    r'心が弾|胸が躍|穏やかな喜び|温か(?:い|な)(?:喜び|願い)|想像する時間|想像できること|待ち遠し|'
    r'(?:会え|行け|出かけ)(?:たんです|たのです|たことが|ました)|お待ちして|'
    r'決まりました|決まった|できた(?:こと|んです|のです)|うれしかった|嬉しかった|楽しみですね')


def _heard_words(memo, action, current, text, request):
    """The listener may quote just the words that mattered, not the whole wish."""
    from .diary_attribution import _kinship
    from .diary_attention import _bound_source
    from .diary_follow import _checked, _RESERVED

    if (not request or not request.polite_observation or request.regenerate_initial
            or request.recipient_display_name_call or current.get('is_secret')
            or _RESERVED.search(memo + action.partition('」')[0]) or not (bound := _bound_source(request))
            or bound[1] != current or bound[0]['records'][0]['metadata'].get('created_at') != current.get('created_at')):
        return
    if request.account_scope:
        from .diary_accounts import project
        if not request.diary_attention or not project(request):
            return
    focus = re.fullmatch(r'「([一-龥々ぁ-んァ-ヶー]{2,26})」(?:って|と)聞けた(?:の|こと)が、?'
                         r'(ちょっと|少し|とても|すごく)(うれしかった|嬉しかった)(?:です)?', memo)
    spoken = re.fullmatch(r'(?:[一-龥々ぁ-んァ-ヶー]{1,16}で、?)?(父|母|姉|兄|弟|妹|娘|息子)が、?'
                          r'「([一-龥々ぁ-んァ-ヶー、]{3,54})」と(?:言った|言っていた|話した)', action)
    if (not focus or not spoken or not spoken[2].startswith(focus[1]) or spoken[2] == focus[1]
            or re.search('わけで|ではな|じゃな|なく|なかった|ない|冗談|ふり|夢で|想像|と聞|と言|と話', action.split('」')[0])):
        return
    degree = 'weak' if focus[2] in ('ちょっと', '少し') else 'strong'
    if current.get('emotion_details') != [{'type': '喜び', 'strength': degree}]:
        return
    who = _kinship(spoken[1])
    if who in text and f'「{focus[1]}」' in text and focus[2] + focus[3] in text and '聞け' in text:
        return
    return _checked(f'{who}の「{focus[1]}」が聞けたこと、{focus[2]}{focus[3]}んですね。', current)


def _receive_heard_wish(pair, current, text, request):
    """The quoted wish belongs to the speaker. The joy is the writer's."""
    from .diary_attribution import _kinship
    from .diary_attention import _source_fields
    from .diary_follow import _checked, _RESERVED

    if (not request or not request.writer_material_json or not request.polite_observation
            or request.eius_reread or request.eius_context_json or request.eius_record_ids
            or _RESERVED.search(pair['wish']) or re.search(r'なかったら|なければ|ないと|ふり|と言|と聞', pair['wish'])):
        return None
    if request.account_scope:
        # A direct quotation can select the speaker-aware diary prompt.
        # Recheck its original single-source admission before responding.
        from .diary_accounts import project
        if not request.diary_attention or not project(request):
            return None
    writer = json.loads(request.writer_material_json)
    if _source_fields(writer) != ({'memo': current['memo']}, ['喜び']):
        return None
    meta = writer['records'][0]['metadata']
    if any(meta.get(k) != current.get(k) for k in ('created_at', 'category', 'emotions', 'emotion_details')):
        return None
    levels = [d.get('strength') for d in current.get('emotion_details') or () if d.get('type') == '喜び']
    if len(levels) != 1 or levels[0] not in ('weak', 'medium', 'strong'):
        return None
    degree = pair['degree'] or {'weak': '少し', 'medium': '', 'strong': 'とても'}[levels[0]]
    who = _kinship(pair['who'])
    if (who in text and pair['wish'] in text and 'その' + pair['word'] in text
            and (degree or not re.search('とても|すごく|少し|ちょっと', text))
            and degree + pair['feeling'] in text and 'くださ' not in text):
        return None
    return _checked(f'{who}の「{pair["wish"]}」という{pair["word"]}が、{degree}{pair["feeling"]}んですね。', current)


def _receive_shared_wish(pair, current, text, request):
    from .diary_attention import _source_fields
    from .diary_follow import _RESERVED

    invitation = pair.re is _OPEN_INVITATION
    if invitation and (not re.search(r'迷|ためら|揺れ|葛藤|悩|緊張|不安|勇気|慎重|楽しんでいた|ください|てみて|ましょう|ほうが', text)
                       and not _ASSUMED_OUTCOME.search(text)
                       and pair['wish'] in text and pair['topic'] in text
                       and re.search(r'未定|決めて(?:い)?(?:ない|いません)', text)):
        return None
    # The selection does not establish either an outcome or who the other
    # person is. Leave a faithful conditional reading intact.
    if (not request or not request.writer_material_json or not request.polite_observation
            or request.eius_reread or request.eius_context_json or request.eius_record_ids or request.account_scope
            or (pair['topic'].endswith('日') and not pair['place'])
            or _RESERVED.search(pair[0])
            or (not invitation and not _ASSUMED_OUTCOME.search(text) and pair['topic'] in text
                and not re.search(r'したい|なりたい|してほしい|しようと|しなくては', text)
                and re.search(r'未定|決まって(?:い)?(?:ない|いません)|決まらず', text)
                and (not pair['place'] or pair['place'] in text)
                and re.search(r'行けたら|行ければ|行けるといい|できたら|できれば|できるといい|願|希望', text))):
        return None
    writer = json.loads(request.writer_material_json)
    records = writer.get('records') or []
    if (len(records) != 1 or writer.get('user_frame_feedback')
            or writer.get('schema_version') != 'source_grounded_active_meaning.v1'
            or writer.get('source_context_version') not in (None, 'bound_field_and_answer_context.v1')):
        return None
    record = records[0]
    if any((record.get('metadata') or {}).get(key) != current.get(key)
           for key in ('created_at', 'category', 'emotions', 'emotion_details')):
        return None
    if record.get('meaning_state') == 'GENERATED':
        # The analysis can establish "not yet" while leaving the speaker,
        # scene and action unknown. Keep the wish verbatim in that case.
        fields = record.get('active_fields') or []
        duties = record.get('source_duties') or {}
        claims = duties.get('claims') or []
        if (record.get('scope') != 'CURRENT_INPUT' or record.get('active_state') != 'RESOLVED'
                or any(record.get(k) for k in ('source_updates', 'annotations', 'conflicts'))
                or len(fields) != 1 or fields[0].get('source_role') != 'ORIGINAL_INPUT'
                or fields[0].get('field_path') != 'memo' or fields[0].get('text') != current['memo']
                or duties.get('schema_version') != 'analysis.semantic-source-duties.v1'
                or duties.get('interpretation_status') != 'UNASSESSED'
                or duties.get('written_relations') or len(claims) != 1
                or claims[0].get('field') != fields[0].get('field')):
            return None
        reading = claims[0].get('reading') or {}
        if invitation:
            if not (reading.get('actor') in ('UNSPECIFIED', 'SELF') and reading.get('time') == 'current_input'
                    and reading.get('predicate') == '決める' and reading.get('result') == 'NOT_YET'
                    and reading.get('polarity') == 'negative' and reading.get('modality') == 'fact'
                    and reading.get('arguments') in ([['は', pair['topic']]], [['を', pair['topic']]])):
                return None
        elif (reading.get('actor') != 'UNSPECIFIED' or reading.get('time') != 'current_input'
                or reading.get('result') != 'NOT_YET' or reading.get('predicate') != '決まる'
                or reading.get('polarity') != 'negative' or reading.get('modality') != 'fact'
                or reading.get('arguments') not in ([['は', pair['topic']]], [['が', pair['topic']]])):
            return None
    elif _source_fields(writer) != ({'memo': current['memo']}, ['喜び']):
        return None
    if invitation:
        state = '未定な' if pair['state'].startswith('未定') else '決めていない'
        return (f'「{pair["wish"]}」というお気持ち、Emlisにも伝わってきました。'
                f'{pair["topic"]}は、まだ{state}んですね。')
    state = '未定な' if pair['state'].startswith('未定') else '決まっていない'
    if pair['place']:
        return (f'{pair["topic"]}はまだ{state}んですね。'
                f'「{pair["wish"]}」という言葉が、Emlisの心に残りました。')
    return (f'{pair["topic"]}はまだ{state}んですね。'
            f'「{pair["wish"]}」という今の願いが、Emlisにも伝わってきました。')


def _notice_reception(memo, visible):
    from .natural_reply import _INITIAL_NOTICE_WITH_FEELING

    clause = _INITIAL_NOTICE_WITH_FEELING.fullmatch(memo)
    if not clause or not (report := read_timed_availability(clause['notice'])):
        return None
    notice, when = report
    feeling = re.search(r'(?:寂し|さびし|さみし|悲し|かなし)かった(?:です)?$', memo)
    if (not notice.endswith('ない') or not feeling or not (
            re.search(r'と聞かれ|と尋ねられ|楽しみにして|失われ|奪われ|待ち望|がっかりして', visible)
            or _INFERENCE.search(visible))):
        return None
    verb = '使え' if notice.endswith('使えない') else '利用でき'
    return (f'{when}、{notice}と知って、{feeling[0].removesuffix("です")}んですね。'
            f'また{verb}る日が来るといいですね。')


def _receive_then_now(pair, current, text, visible, inferred):
    from .natural_reply import _selected_emotion_degree
    from .observation_voice import polite_text

    stem = pair['stem']
    if stem in ('嬉し', 'うれし', '楽し', 'たのし'):
        label = '喜び'
    elif stem in ('寂し', 'さびし', 'さみし', '悲し', 'かなし', 'つら', '辛', '苦し'):
        label = '悲しみ'
    else:
        return None
    if label not in current['emotions'] or set(current['emotions']) - {'悲しみ', '喜び', '不安'}:
        return None
    # An explicit degree belongs to its own clause, not to both moments.
    degree = pair['degree'] or _selected_emotion_degree(current, label)
    present = degree + stem + 'い'
    source = pair[0] + '。' + (current.get('memo_action') or '')
    # If the model left a sentence unfinished the generic fallback would
    # quote the entire memo. Use the two known reactions only in this case.
    if not (inferred or adds_feeling_interpretation(visible, source)
            or contradicts_feeling(visible, pair['past'], now=False, require_degree=True)
            or contradicts_feeling(visible, present, now=True, require_degree=True)
            or not polite_text(text) or pair[0] in text):
        return None
    return _format_then_now(pair, stem, label, present, degree)


def _matches_current_joy(current, draft):
    """Only an exact, grounded rendering of the two separate moments."""
    from .observation_voice import _independent_action

    memo, action = ((current.get(key) or '').strip().removesuffix('。')
                    for key in ('memo', 'memo_action'))
    pair = _THEN_NOW.fullmatch(memo)
    if (not pair or pair['degree'] or pair['stem'] not in ('嬉し', 'うれし')
            or current.get('emotions') != ['喜び']
            or current.get('emotion_details') != [dict(type='喜び', strength='strong')]
            or not _independent_action(current) or not source_context_allows_finite_hints(memo, action)
            or _OTHER_OR_REASON.search(memo + '。' + action) or _INFERENCE.search(memo + '。' + action)):
        return False
    return draft == _format_then_now(pair, pair['stem'], '喜び', 'とても' + pair['stem'] + 'い', 'とても')


def _format_then_now(pair, stem, label, present, degree):
    then, now, past = pair['then'], pair['now'] or '', pair['past']
    if now.endswith('のが') and then.endswith(now):
        then, now = now + '、' + then.removesuffix(now), ''
    if now.endswith('と') and degree.startswith('と'):
        now += '、'
    if stem in ('楽し', 'たのし'):
        return f'{then}{past}のですね。今は{now}{present}と聞けて、Emlisもうれしいです。'
    if label == '喜び' and not past.endswith(('楽しかった', 'たのしかった', '嬉しかった', 'うれしかった')):
        return (f'{then}{past}けれど、今は{now}{present}んですね。'
                'どちらのお気持ちも聞かせてくださって、ありがとうございます。')
    return f'{then}{past}のですね。今は{now}{present}というお気持ちも、Emlisに伝わってきました。'


def receive_initial_scope(current, text, *, request=None):
    from emlis_ai_grounded_observation_plan import _top_level_text
    from .natural_reply import _decision_reception
    from .observation_voice import _independent_action

    memo, action = ((current.get(field) or '').strip().removesuffix('。')
                    for field in ('memo', 'memo_action'))
    visible = _top_level_text(text)
    emotions = current.get('emotions')
    if not memo or not visible or not emotions:
        return None
    if action and emotions == ['喜び'] and memo.startswith('「') and '聞けた' in memo:
        if words := _heard_words(memo, action, current, text, request):
            return words
    if not action and emotions == ['喜び'] and (heard := _HEARD_WISH.fullmatch(memo)):
        return _receive_heard_wish(heard, current, text, request)
    if not action and emotions == ['喜び'] and (pair := _SHARED_WISH.fullmatch(memo) or _OPEN_INVITATION.fullmatch(memo)):
        return _receive_shared_wish(pair, current, text, request)
    if not action and emotions == ['悲しみ']:
        notice = _notice_reception(memo, visible)
        if notice:
            return notice
    if not source_context_allows_finite_hints(memo, action) or _OTHER_OR_REASON.search(memo + '。' + action):
        return None
    # A motive or interpretation explicitly supplied by the writer is not invented.
    if _INFERENCE.search(memo) or _INFERENCE.search(action):
        return None
    inferred = _INFERENCE.search(visible)
    if (pair := _THEN_NOW.fullmatch(memo)) and _independent_action(current):
        timed = _receive_then_now(pair, current, text, visible, inferred)
        if timed:
            return timed
    if action:
        motive = inferred or re.search(r'たかったから|たいから|ために|理由は|優先し|ようとし', visible)
        if motive and _independent_action(current) and re.search(r'頼まれ|依頼され|お願いされ', memo):
            # The unrelated action is not evidence of the reason for the decision.
            from .emlis_question import completed_reply
            if completed_reply(memo, '') and not completed_reply(memo, action):
                return _decision_reception(current, memo, '', before_question=False)
        if not _PRACTICE.fullmatch(action):
            return None
    if emotions == ['悲しみ'] and (pair := _COMPARISON.fullmatch(memo)):
        if inferred or re.search(r'嬉しかった|喜び|達成感|できたんですね|まで[^。]{1,22}けたのですね', visible):
            if action:
                return (f'{pair["event"]}なくて、{pair["comparison"]}んですね。'
                        f'{action}時間も、Emlisは大切に受け止めています。')
            return f'{pair["event"]}なかったんですね。{pair["comparison"]}のですね。'
    if action or '悲しみ' not in emotions or set(emotions) - {'悲しみ', '喜び'}:
        return None
    if wish := _NEXT_WISH.fullmatch(memo):
        if inferred or _WISH_AS_DECISION.search(visible):
            goal = re.sub(r'^自分の', 'ご自分の', wish['goal'])
            return (f'{wish["then"]}んですね。{wish["next"]}{goal}というお気持ちを、'
                    'Emlisも大切にしたいです。')
    return None
