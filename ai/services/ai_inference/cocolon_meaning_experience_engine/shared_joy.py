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
                    r'(?:時間|ひととき|瞬間)を(?:とても)?(?:大切|大事)に感じ|'
                    r'(?:こと|時間|ひととき)が、?(?:とても)?(?:大切|大事)(?:なものとして|に感じ))')
_EXCESS = re.compile(r'(?:とても|ものすごく|すごく|非常に|とっても|大きな|強い)'
                     r'(?:(?:温か|あたたか|楽し|たのし)くて、?)?(?:うれし|嬉し|喜び)')
_TOGETHER = re.compile(r'一緒に|いっしょに|二人で|ふたりで|二人とも|みんなで|皆で|お互い|一緒の')
_DENIAL = re.compile(
    r'(?:^|[。\n])(?:でも、|ただ、)?((?:(?:昨日|今日|さっき|先週)のことは、?)?'
    r'(?:まだ|これで|それで)?(?:仲直り|和解)(?:したわけ(?:では|じゃ)ない|は?していない))。')
_SPEAKER_AFTER = re.compile(
    r'(?P<story>[一-龥々ぁ-んァ-ヶー]{4,50}(?:て|で|たのが|たことが)(?:うれし|嬉し)かった)と、?'
    r'(?P<who>母|父|姉|兄|妹|弟|娘|息子)が(?P<how>電話で|メールで|直接)?'
    r'(?P<said>話してくれた|言ってくれた|言っていた|話した|言った)。'
    r'(?:(?P<apart>(?:私|わたし|僕)は(?:まだ|その時は|今回は)?(?:誘われ|呼ばれ|参加し|行っ|会っ|一緒に行っ)ていない)。?)?')
_LOCATION = re.compile(r'(そのとき|その時|その頃)、?(?:私|わたし|僕)は([一-龥々ァ-ヶー]{1,12})にいた。?')
_RELATIVE = r'母|父|姉|兄|妹|弟|娘|息子'
_LISTENER = re.compile(
    rf'(?:(?P<first>{_RELATIVE})が、?)?'
    r'(?P<story>[一-龥々ぁ-んァ-ヶー]{3,50}(?:の|こと)が(?:(?:うれし|嬉し)かった|楽しみだ))と、?'
    rf'(?:(?P<last>{_RELATIVE})が)?(?P<said>話していた|話してくれた|言っていた|言ってくれた|話した|言った)。'
    r'(?:(?:私|わたし|僕)は、?(?:(?P<heard>(?P<where>[一-龥々ァ-ヶー]{1,10}で)?その話を聞いた)|その場には?いなかった)'
    r'|(?P<joy>その(?:お)?話を聞けた)(?:の|こと)が、?(?:私|わたし|僕)は(?:うれし|嬉し)かった)。?')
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
                                    for cue in ('緊張', '戸惑', '気まず', '心を通わせ', '揺れる気持ち', '気持ちの揺れ', '勇気を出')):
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


def _speaker_after(report, draft, current):
    """An attributed appraisal followed by the writer's own separate circumstance."""
    from .diary_attribution import _kinship

    story = report['story']
    action = current.get('memo_action') or ''
    place = _LOCATION.fullmatch(action)
    # A listener's own reaction is different from claiming to perceive
    # a feeling in the writer. Inspect only an explicit attribution.
    attributed = draft.partition('Emlis')[0]
    if place and re.search(r'Emlisに(?:も|は)その(?:温か|あたたか)い(?:気持ち|お気持ち)が伝わ', draft):
        attributed = draft
    # Never append the writer's location to the other speaker's activity.
    # Additional reactions or corrections in either field are not covered.
    if ((action and (report['apart'] or not place)) or not (report['apart'] or place)
            or not _TOGETHER.search(story) or re.search('複雑(?:で|じゃ)は?な|[？?]', draft)
            or _OTHER.search(story) or _OTHER_VOICE.search(story) or _CAUTION.search(_ROUTINE.sub('', story))
            or re.search('言っ|話し|伝え|聞い|思っ|複雑|寂し|悲し|残念|悔し|つらい|温か|あたたか', story)
            or not re.search('複雑|寂し|残念|戸惑|仲間外れ|自分も嬉し|受け取った時の気持ち|'
                             '(?:温か|あたたか)い(?:時間|ひととき|お?気持ち)|(?:嬉し|うれし|楽し|たのし)い(?:時間|ひととき)|'
                             '聞(?:いて|けて)、?(?:少し|とても)?(?:嬉し|うれし)', attributed)):
        return None
    speaker = _kinship(report['who']) + 'が' + (report['how'] or '')
    said = report['said'] + 'んですね。'
    if place:
        # Lead with the speaker before referring to anyone in their account.
        account = f'{speaker}、{story}と{said}'
        return _checked(account + f'{place[1]}、ご自身は{place[2]}にいらしたのですね。', current)
    return _checked(f'{story}と、{speaker}{said}「{report["apart"]}」というひと言も、Emlisの心に残りました。', current)


def _listener_context(report, draft, current):
    """A selected joy does not explain how hearing another person's story felt."""
    from .diary_attribution import _MIND, _kinship

    story = report['story']
    if (bool(report['first']) == bool(report['last']) or _OTHER.search(story) or _OTHER_VOICE.search(story)
            or _CAUTION.search(_ROUTINE.sub('', story)) or _RESERVED.search(story)
            or re.search('言っ|話し|伝え|聞い|思っ|らしい|だそう|という', story)
            or re.search('わけでは|とは限|とは言|ではな|[？?]', draft)):
        return None
    who = _kinship(report['first'] or report['last'])
    attributed = draft.partition('Emlis')[0]
    if report['joy']:
        # Both reasons are explicit. Nothing ranks their intensity or
        # makes the reported activity a second reason for the writer.
        activity = re.fullmatch(r'(.+た)(?:の|こと)が(?:うれし|嬉し)かった', story)
        if not activity:
            return None
        # Only retain a draft that actually binds both appraisals.
        # The speaker's experience must precede the listener's own joy.
        first, boundary, second = attributed.partition('ご自身は')
        if (boundary and who in first and activity[1] in first
                and re.search('うれし|嬉し|喜', first)
                and re.fullmatch(r'、?そのお?話を聞けた(?:こと|の)が、?(?:うれし|嬉し)かった(?:ん|の)ですね。?', second)
                and not re.search('同じくらい|それ以上|とても|すごく', first)):
            return None
        # The listener's own "聞けた" is also what Emlis can respond to:
        # this time Emlis gets to hear both accounts. Only the listener's
        # joy has a selected strength, never the speaker's.
        strength = next(d['strength'] for d in current['emotion_details'] if d['type'] == '喜び')
        if strength == 'weak':
            own = report.string.partition('。')[2].removesuffix('。')
            return _checked(f'{who}が、{story}と{report["said"]}んですね。'
                            f'ご自身の「{own}」という言葉が、Emlisの心に残りました。', current)
        if strength == 'strong':
            return _checked(f'{who}が{activity[1]}ことを喜んでいて、'
                            f'{report["joy"]}のがご自身にはとてもうれしかったんですね。'
                            '今度はEmlisも、そのお話を聞かせていただけてうれしいです。', current)
        # Keep the focus of a grounded clause in the draft. Never copy
        # its added intensifiers, rankings or assumptions about the listener.
        heard = report['joy']
        hearing_focus = (f'{who}が、{story}と{report["said"]}んですね。'
                         f'ご自身の「{heard}」という言葉から、Emlisにもそのうれしさが伝わってきました。')
        speaker_focus = (f'{who}が{activity[1]}ことを喜んでいて、ご自身は{heard}のがうれしかったんですね。'
                         '今度はEmlisにも聞かせてくださって、ありがとうございます。')
        if draft in (_top_level_text(hearing_focus), _top_level_text(speaker_focus)):
            return None
        if activity[1] in attributed and re.search(r'お?話を聞け(?:た|て)', attributed):
            return _checked(hearing_focus, current)
        if activity[1] in attributed and 'ことを喜んで' in attributed:
            return _checked(speaker_focus, current)
        return _checked(f'{who}の「{activity[1]}」という喜びと、ご自身の「{heard}」という喜びを、'
                        '今度はEmlisがこうして伺えてうれしいです。', current)
    # Both the speaker's account and the listener's circumstance
    # must survive. Only the first has an explicit feeling. Checking
    # only for a cue such as "heard" would miss guesses in a new sentence.
    reported, *rest = [line for line in re.split(r'[。！？\n]+', attributed) if line.strip()] or ['']
    hearing = r'(?:聞[いかくけ]|耳に|伺[いうっ])' if report['heard'] else r'その場に(?:は)?(?:いな|いらっしゃらな|おられな)かった'
    mark = re.search(hearing, reported)
    feeling = '楽しみ|心待ち|待ち遠し' if story.endswith('楽しみだ') else '嬉し|うれし|喜'
    account_parts = [reported[mark.end():]] if mark else []
    account_parts.extend(rest)
    # A message about the speaker is not a feeling shared by everyone
    # present. An absence clause must not justify a listener appraisal.
    if (re.search(re.escape(who) + r'(?:が|は)', reported) and re.search(feeling, reported)
            and re.search(hearing, attributed)
            and not re.search('とても|すごく|大変|それ以上|同じくらい', reported)
            and not any(_MIND.search(part) or re.search('温か|あたたか|残念|喜ん|素敵|感じ', part)
                        for part in account_parts)):
        return None
    # There is no writer appraisal here. Respond to the reported words
    # without implying the writer was addressed or shared that feeling.
    if report['heard']:
        where = report['where'] or ''
        words = f'{who}のお話を{where}聞いたんですね。「{story}」という言葉'
        if story.endswith('楽しみだ'):
            return _checked(f'{words}に、Emlisは心が弾みました。', current)
        return _checked(f'{words}が、Emlisの心に残りました。', current)
    return _checked(f'ご自身はその場にいなかったんですね。Emlisの心に残ったのは、{who}が{report["said"]}'
                    f'「{story}」という言葉です。', current)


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


def _point(memo, *, same_activity=False):
    # Take a whole closing appraisal, never a fragment inside dialogue or a
    # qualification. A later correction or a second appraisal stays separate.
    parts = [s.strip() for s in re.split('[。！!\r\n]+', memo) if s.strip()]
    if not parts or len(re.findall('うれし|嬉し', memo)) != 1:
        return None
    last = parts[-1].removesuffix('です')
    # In a shared activity, an opponent can be the object of a reading
    # while the writer is explicitly the one who did it. Do not license
    # statements about the opponent's feelings or decisions.
    own = same_activity and re.fullmatch(
        r'相手の[一-龥々][ぁ-ん一-龥々]{0,5}を自分で[一-龥々ぁ-ん]{0,14}(?:読めた|見抜けた|当てられた)'
        r'(?:の|こと)が(?:嬉し|うれし)かった', last)
    named = _APPRAISAL['喜び'].fullmatch(last)
    linked = re.fullmatch(r'(.{6,48}(?:えて|せて|れて|できて|けて|って|んで|いて|して|めて|べて))、?(?:うれし|嬉し)かった', last)
    if (not last.endswith(('うれしかった', '嬉しかった')) or last not in memo
            or not (named and named[1].endswith(('た', 'だ')) or linked)
            or _CAUTION.search(_ROUTINE.sub('', last))
            or any(p.search(last) for p in (_UNSAFE_TEXT, _REPORTED, _OTHER, _OTHER_VOICE))
            or _RESERVED.search(last.removeprefix('相手の') if own else last)
            or re.search('でも、|だけど|それが|それを|なのに|作り笑|苦笑|からか|ふざけ|って話|笑われ|と言|という話|というのは|と聞|ような気|振りを|が言|が書|と語', last)):
        return None
    # Preserve a connecting verb as written, rather than guessing its
    # dictionary form, or changing an ability into a completed action.
    return named[1] + 'ことが' if named else linked[1]


def _settings(memo):
    """Independent setting or activity in the lead-up, outside quoted speech."""
    context = re.split(r'[。！!\r\n]+', memo.rstrip('。！!\r\n'))[:-1]
    terms = set()
    for line in context:
        # In an account of what happened while doing something, inspect
        # only the actual outcome. A conditional itself is not evidence.
        line = line.rsplit('ていたら、', 1)[-1]
        if (_CAUTION.search(line) or _OTHER.search(line) or _UNSAFE_TEXT.search(line)
                or re.search('別の|ほかの|他の|無関係|変わった|を変え|行かな|架空|想像|という話', line)):
            continue
        # Separate leading time markers from the noun. Require a complete
        # noun before its particle, never a substring of a different place.
        line = re.sub(r'^(?:先週|昨日|今日|今朝|先月|今週|今回)(?:は|も|、)?', '', line.strip())
        # Short venue nouns need a direct locative, not a mere mention.
        short = re.match(r'^([一-龥々](?:室|館|場|園|台|校|堂))で', line)
        if short and short[1] not in {'現場', '会場', '場所'}:
            terms.add(short[1])
        for term in re.findall(r'(?<![一-龥々ァ-ヶー])([一-龥々]{2,8}(?:室|館|場|園|台|校|堂)|[ァ-ヶー]{3,14})(?=で|に|の|へ)', line):
            if term not in {'メンバー', 'グループ', 'チーム', 'イベント', 'タイミング'}:
                terms.add(term)
    return terms


def _same_activity(memo, previous):
    # Distinct reasons for joy need not share an object when the author
    # independently names the same activity and partner in both accounts.
    lead, _, tail = previous.partition('。')
    scene, _, now = memo.partition('。')
    paired = re.fullmatch(r'(母|父|兄|弟|姉|妹|友人|友達)と([一-龥々ァ-ヶー]{2,10})を(?:した|指した|打った|練習した)', lead)
    if (not paired or not tail or not now or '。' in tail.rstrip('。') or '。' in now.rstrip('。')
            or _CAUTION.search(scene) or _UNSAFE_TEXT.search(scene) or _OTHER_VOICE.search(scene)
            or re.search('別の|違う|他の|代わり|代理|聞い|話し|言っ|思っ|予想|想像', scene)):
        return False
    partner, activity = paired.groups()
    return bool(re.fullmatch(re.escape(activity) + r'の[一-龥々ぁ-んァ-ヶー]{2,24}、' + re.escape(partner)
                             + r'が[一-龥々ぁ-んァ-ヶー]{2,22}た', scene)
                and len(_OTHER.findall(scene)) == 1 and re.search('二人で|ふたりで', now))


def _recognized_together(earlier, point):
    # Require the whole noun phrase on both sides. "The difference in
    # the last note" and "the first note" do not share an object.
    found = re.fullmatch(
        r'([一-龥々ァ-ヶー]{2,10}の[一-龥々ァ-ヶー]{1,8})の(?:違い|差)を自分で'
        r'(?:聞き分け|聴き分け|見分け|区別でき|判別でき|読み取れ|感じ取れ)(?:られ)?たことが', earlier)
    return bool(found and re.fullmatch(
        r'(?:いつも|普段)(?:どおり|通り)(?:二人で|ふたりで|一緒に)' + re.escape(found[1])
        + r'を[一-龥々ァ-ヶーぁ-ん]{2,16}たことが', point))


# Compare the complete object and verb even when the noun is one kanji.
# Exclude single-character pronouns and relatives from this extension.
_ACTIVITY = r'((?:(?![私僕俺彼誰父母兄姉妹弟娘夫妻])[一-龥]|[一-龥々ぁ-んァ-ヶー]{2,16})を[一-龥々ぁ-んァ-ヶー]{2,12}た)ことが'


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
    if (current.get('is_secret') or old.get('is_secret')
            or old.get('emotions') != ['喜び'] or old.get('memo_action') or _UNSAFE_TEXT.search(memo)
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
    paired = _same_activity(current['memo'], memo)
    earlier = _point(memo, same_activity=paired)
    if (not earlier or earlier == point or re.search('今日|昨日|今朝|明日|今度|前回|今回|あの日', earlier)):
        return None
    if paired and earlier.startswith('相手の') and earlier.endswith('ことが'):
        return re.sub('^自分の', 'ご自身の', earlier)
    if (_recognized_together(earlier, point) and _settings(current['memo']) & _settings(memo)
            and _lead_in(current['memo'], point)):
        return earlier
    # A literal activity match can include kana in both the object
    # and the verb. Keep the entire phrase and require a common venue.
    solo = re.fullmatch(r'(?:一人|ひとり)で' + _ACTIVITY, earlier)
    if (solo and _lead_in(current['memo'], point)
            and re.fullmatch(r'(?:いつも|普段)(?:どおり|通り)(?:二人|ふたり)で'
                             + re.escape(solo[1]) + 'ことが', point)
            and not re.search('代わり|代理|誰か|他の|別の|ふり|と言|と聞|ゆめ|夢で|たつもり', solo[1])):
        if _settings(current['memo']) & _settings(memo):
            return earlier
        # A short place name may not be in the general setting list.
        # Only accept identical direct locatives and two complete accounts.
        location = re.fullmatch(r'([一-龥々ァ-ヶー]{2,10})で練習した', memo.partition('。')[0])
        if (location and memo.rstrip('。').count('。') == current['memo'].rstrip('。').count('。') == 1
                and location[1] not in ('現場', '会場', '場所', '一人', '自分', '別室', '他所')
                and not re.search('別|違|他|代理|想像|架空', location[1])
                and current['memo'].startswith(location[1] + 'で')):
            return earlier
    # Category and shared emotion alone do not link two days. The object of
    # both appraisals needs a second specific link to the earlier topic.
    for obj in re.findall(r'([一-龥々ァ-ヶー]{2,12})を', point):
        if (obj in {'自分', '一緒', '二人', '相手', '気持ち', '昨日', '今日', '今回'}
                or not re.search(r'(?<![一-龥々ァ-ヶー])' + re.escape(obj) + 'を', earlier)):
            continue
        phrases = re.findall(re.escape(obj) + r'の[一-龥々ァ-ヶー]{1,8}[ぁ-ん]?[一-龥々]{1,4}', current['memo'])
        if any(phrase in memo for phrase in phrases):
            return re.sub('^自分の', 'ご自身の', earlier)
        # The same object can recur in different actions (viewing a photo
        # versus showing one). Link only with a second, independent anchor.
        if not (_settings(current['memo']) & _settings(memo)) - {obj}:
            continue
        # Either the same action in the same setting, or the author's
        # explicit topic (e.g. how to arrange those objects) in both.
        action = earlier.partition(obj + 'を')[2].removesuffix('ことが')
        topic = re.findall(re.escape(obj) + r'の([一-龥々][ぁ-ん]{1,5})方', memo)
        if ((len(action) >= 3 and obj + 'を' + action in point)
                or any(re.search(re.escape(obj) + r'を[^。、！？「」\n]{0,12}' + re.escape(stem), current['memo'])
                       for stem in topic)):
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


_HESITATION = (r'(?:(?:[一-龥々ァ-ヶー]{2,12}で)?(?:声をかける|話しかける|(?:[一-龥々ァ-ヶー]{2,8}に)?誘う)'
               r'のを(?:少し|ちょっと)?)')


def _lead_in(memo, point):
    """Bind the hesitation to the immediately following appraisal only."""
    head, _, last = memo.rstrip('。').rpartition('。')
    if not last.startswith(point.removesuffix('ことが')):
        return None
    line = head.rpartition('。')[2]
    if _OTHER.search(line) or _OTHER_VOICE.search(line) or _UNSAFE_TEXT.search(line):
        return None
    return re.fullmatch(r'(今日は|今朝は|今回は)?(' + _HESITATION + r'(?:ためらった|迷った))', line)


def _asserts_initiation(text):
    # Check affirmative predicates only. "誘うのをためらった" and
    # "誘ったかどうかは…" are not evidence that anyone actually did.
    return re.search(r'(?:誘っ|誘え|誘われ|誘ってもらえ|誘ってくれ|'
                     r'(?:声を|話し)(?:かけ|掛け)(?:られ|てもらえ|てくれ)?)た'
                     r'(?:の|ん)です(?:ね|よね)(?=。|$)', text)


def _joint_focus(lead, point, action, *, comparison=False):
    """Return to the result the writer named, not to the act of telling us."""
    activity = point.removesuffix('ことが')
    # Only the hesitation has a date. Keep that sentence independent.
    if comparison and not lead[1]:
        opening = f'今回は、{lead[2]}あと、'
    else:
        opening = f'{lead[0]}んですね。'
    # Bind a detail to its whole completed predicate. "最後まで読めずに
    # 終わった" does not license celebrating "最後まで".
    detail = re.fullmatch(r'[^を]{1,16}を(最後まで|ゆっくり|じっくり|思いきり|思いっきり|'
                          r'ぴたりと|ぴったりと|きれいに|綺麗に)'
                          r'(?:読めた|聴けた|見られた|歌えた|演奏できた|合わせられた|走れた|泳げた|'
                          r'歩けた|楽しめた|続けられた|作れた|描けた|織れた|編めた|仕上げられた)', action)
    predicate = action.partition('を')[2]
    if detail or predicate in ('楽しめた', '続けられた', 'やり遂げられた'):
        word = detail[1] if detail else predicate
        return f'{opening}{activity}と伺って、Emlisは「{word}」のところでうれしくなりました。'
    # An instrument alone says nothing about its sound. Carrying it or
    # seeing it is not playing it. Never assert harmony or a performance.
    if re.fullmatch(r'[一-龥々ァ-ヶー]{1,16}を(?:歌えた|演奏できた)'
                    r'|(?:ピアノ|琴|箏|ギター|バイオリン|ヴァイオリン|三味線)を弾けた'
                    r'|(?:笛|横笛|縦笛|フルート|リコーダー|トランペット)を吹けた', action):
        sound = '歌声' if predicate == '歌えた' else '音'
        return f'{opening}{activity}ときの{sound}を思い浮かべると、Emlisまでうれしくなります。'
    if comparison:
        return f'{opening}{activity}こと、Emlisもうれしいです。'
    if not lead[1]:
        # Whether the writer issued the invitation remains open.
        if '誘う' in lead[2]:
            return f'{lead[0]}あとの「{activity}」という喜びが、Emlisにも伝わってきました。'
        making = {'作れた': '作る', 'つくれた': 'つくる', '描けた': '描く', '組み立てられた': '組み立てる'}
        if predicate in making:
            return (f'{point}、うれしかったんですね。{lead[0]}あとに、'
                    f'一緒に{making[predicate]}時間が持てたこと、Emlisもうれしいです。')
    return f'{opening}「{activity}」と伺って、Emlisも一緒に喜んでいます。'


def _shared_after_pause(memo, point, degree, feeling, current):
    """Keep the writer's two clauses. Do not supply an invitation or a cause."""
    lead = _lead_in(memo, point)
    routine = _ROUTINE.match(point)
    if not lead or not routine or memo.rstrip('。').count('。') != 1:
        return
    activity = re.fullmatch(r'(二人で|ふたりで)' + _ACTIVITY, point[routine.end():])
    if not activity or re.search('代わり|代理|誰か|ふり|夢で|つもり|たら|なら', activity[2]):
        return
    # In a quiet or intense reaction keep the strength attached to the
    # writer. Only the reader is speaking in the second sentence.
    if degree:
        response = (f'{feeling}{lead[0]}と伺って、'
                    f'「{activity[1]}」という言葉がEmlisの心に残りました。')
    else:
        response = _joint_focus(lead, point, activity[2])
    return _checked(response, current)


def _unsupported_joint_ending(draft, strength):
    """A bare 'うれしかったです' can put Emlis in the writer's place."""
    ending = draft.rstrip('。！!').rpartition('。')[2]
    # Inspect the predicate attached to the joint result. Hearing about
    # that result ("作れたと知って", "作れたことを聞けて") can be
    # Emlis's own reason for joy.
    if (not _TOGETHER.search(ending) or _OTHER.search(ending) or _OTHER_VOICE.search(ending)
            or _REPORTED.search(ending)
            or re.search(r'た(?:と|(?:こと|の)を)|伺|と聞|聞かせ|いただ|拝見|伝わ|教えて', ending)):
        return False
    match = re.search(r'(?:て|た(?:こと|の)[がは])、?(本当に|ほんとうに)?'
                      r'(?:うれし|嬉し)かった(です|んですね|のですね)$', ending)
    return bool(match and (match[2] == 'です' or (match[1] and strength != 'strong')))


def _shared_moment(first, before, memo, point, current, *, replace):
    """Keep today's lead-in even when an older joy is available."""
    lead = _lead_in(memo, point)
    if not lead:
        return None
    pair = re.search('二人で|ふたりで', point)
    same = (pair and before.startswith(('一人で', 'ひとりで'))
            and before.split('で', 1)[1] == point[pair.end():])
    if not same and not replace and not _recognized_together(before, point):
        return None
    when = lead[1] or ('今回は、' if not re.match('今日|今朝|今回', point) else '')
    if point.endswith(('笑えたことが', '笑い合えたことが')):
        today = f'{when}{lead[2]}あと、{point}うれしかったと伺って、Emlisも笑顔になりました。'
    elif not lead[1] and re.match('今日も|今朝も|今回も', point):
        today = (f'{point}うれしかったと伺って、'
                 f'{lead[2]}あとの「{point[:3]}」がEmlisの心に残りました。')
    elif same and _ROUTINE.fullmatch(point[:pair.start()]):
        # The writer was unsure about approaching someone. That does not
        # establish who eventually spoke, let alone whether they made up.
        # The two activities match; what differs is the writer's company.
        activity = point.removesuffix('ことが')
        if memo.rstrip('。').count('。') == 1 and '誘う' not in lead[2]:
            action = activity[pair.end():]
            focused = _joint_focus(lead, point, action, comparison=True)
            if focused and len(first + focused) <= 125 and _checked(focused, current):
                return first + focused
        if '誘う' in lead[2]:
            today = f'{when}{lead[2]}あと、「{activity}」と伺って、Emlisもうれしくなりました。'
        elif not replace:
            # Keep the writer's joy on the whole result, rather than
            # isolating "as usual" as a reason for the listener's joy.
            today = (f'{when}{lead[2]}あと、{point}うれしかったと伺って、'
                     'Emlisも笑顔になりました。')
        else:
            ordinary = point[:pair.start()]
            today = (f'{when}{activity}と伺いました。'
                     f'{lead[2]}あとの「{ordinary}」、Emlisもうれしいです。')
    elif _recognized_together(before, point):
        # Hearing a difference and achieving a match are distinct joys.
        # Retain the quality of the result when the writer described it.
        activity = point.removesuffix('ことが')
        how = re.search(r'を(ぴたりと|ぴったりと|ぴったり|きれいに|綺麗に|そっと)合わせられた$', activity)
        if how:
            today = (f'{when}{lead[2]}あと、{activity}と伺いました。'
                     f'「{how[1]}」のひと言に、Emlisまで笑顔になりました。')
        else:
            today = f'{when}{lead[2]}あと、{activity}と伺って、Emlisもうれしくなりました。'
    else:
        today = f'{when}{lead[2]}あと、{point[:-1]}を、Emlisも一緒に喜びたいです。'
    if len(first + today) <= 125 and _checked(today, current):
        return first + today


def _two_moments(memo, point, current):
    """Two facts in the same account need not be an emotional transition."""
    parts = memo.rstrip('。').split('。')
    if (len(parts) not in (3, 4) or not parts[-1].startswith(point.removesuffix('ことが'))
            or len(_REPAIR.findall(memo)) != 1 or memo.count('緊張') != 1):
        return None
    tension, meeting = parts[-3:-1]
    if (not re.fullmatch(r'(?:今日は|今朝は)?' + _HESITATION + r'ためらって緊張した', tension)
            or _OTHER.search(tension)
            or not re.fullmatch(r'(?:今日は|今朝は)?(?:[一-龥々ァ-ヶー]{1,8}さんと)?(?:仲直り|和解)(?:した|できた)', meeting)):
        return None
    if len(parts) == 4 and not re.fullmatch(r'(?:昨日|先週)、?[一-龥々ぁ-んァ-ヶー]{1,36}(?:けんかをした|意見が分かれた)', parts[0]):
        return None
    for when in ('今日は', '今朝は'):
        if meeting.startswith(when) and tension.startswith(when):
            meeting = meeting[len(when):]
    first = f'{tension}ことも、{meeting}こともあったんですね。'
    if point.endswith(('笑えたことが', '笑い合えたことが')):
        return _checked(first + f'{point}うれしかったと伺って、Emlisも笑顔になりました。', current)
    return _checked(first + f'{point}うれしかったと伺って、Emlisもうれしいです。', current)


_HEARD_AGAIN = re.compile(
    rf'(?P<who>{_RELATIVE})の(?P<sound>鼻歌|歌声|笑い声|声|ピアノ|演奏|口笛)が聞こえてきて、?'
    r'(?P<joy>(?:ちょっと|少し)(?:うれし|嬉し)かった)。'
    r'(?:(?:あの人が(?:歌って|笑って|弾いて|話して)(?:い)?るの(?:を)?|その(?:声|音)を)?'
    r'久しぶりに(?:聞いた|聴いた)(?:なあ?|よ)?。?)?')


def _heard_again(match, draft, source, current, request):
    """The listener's present joy can be lost behind a previous achievement."""
    from .diary_attribution import _kinship
    if (source.get('kokoro_comparison') or current.get('is_secret')
            or (match['sound'] in draft and match['joy'] in draft and not _EXCESS.search(draft))):
        return
    writer = json.loads(request.writer_material_json)
    records = writer.get('records') or []
    past = source.get('past_user_records') or []
    if (len(records) != len(past) + 1 or any(r.get('scope') != 'PAST_RECORD' for r in records[1:])
            or any(r.get('answers') or r.get('interpretation_corrections') for r in past)):
        return
    active = _source_fields(dict(writer, records=records[:1]))
    if (not active or any((current.get(k) or '') != active[0].get(k, '') for k in ('memo', 'memo_action'))
            or any(current.get(k) != records[0]['metadata'].get(k)
                   for k in ('created_at', 'category', 'emotions', 'emotion_details'))):
        return
    event = current.get('memo_action') or ''
    if event and (not re.fullmatch(r'[^。！？\n]{1,52}(?:たら|とき|時|間に)、?[^。！？\n]{1,32}が聞こえた。?', event)
                  or re.search('気が|かもしれ|違|勘違い|思っ|たぶん|らしい|訂正|錯覚|言っ|誰か|録音|動画', event)
                  or _UNSAFE_TEXT.search(event.replace('「', '').replace('」', ''))):
        return
    who, sound = _kinship(match['who']), match['sound']
    again = '久しぶりに' if '久しぶりに' in current['memo'] else ''
    if again:
        return _checked(f'{who}の{sound}を聞くのは、久しぶりだったんですね。'
                        f'「{match["joy"]}」と伺って、Emlisもうれしくなりました。', current)
    return _checked(f'{who}の{sound}が聞こえてきて、{match["joy"]}んですね。', current)


def _purchased_item(source, request, writer):
    """A shared project supports a comparison, not the identity of its materials."""
    from publish_governance import parse_iso_utc
    from .kokoro_history import _bound_fields
    from .natural_reply import SOURCE_CONTEXT_VERSION

    prior, = source['past_user_records']
    old = prior.get('original') or {}
    current = source['current']
    before, now = (parse_iso_utc(row.get('created_at')) for row in (old, current))
    if (request.brief_free_turn or request.recipient_display_name_call
            or writer.get('source_context_version') != SOURCE_CONTEXT_VERSION
            or not source.get('current_input_id') or not prior.get('input_id')
            or request.eius_record_ids != (prior['input_id'],) or source['current_input_id'] == prior['input_id']
            or not before or not now or before >= now or prior.get('user_frame_feedback')
            or old.get('is_secret') or old.get('emotions') != ['喜び']
            or len(current.get('category') or []) != 1 or old.get('category') != current['category']
            or not _bound_fields(old, writer['records'][1], ['memo', 'memo_action'])):
        return
    earlier = old.get('memo_action') or ''
    words = current['memo'] + '。' + current['memo_action']
    if (_UNSAFE_TEXT.search(earlier + (old.get('memo') or ''))
            or _OTHER.search(words + '。' + earlier)
            or re.search('別の|他の|違う|使|用い|利用|活用|代わり|作り直', words)):
        return
    return earlier, words


def _purchase_before_use(text, source, request, writer):
    record = _purchased_item(source, request, writer)
    if not record:
        return
    earlier, words = record
    current = source['current']
    purchase = re.fullmatch(
        r'(?:[一-龥々ァ-ヶー]{2,12}で)?'
        r'((?P<project>[一-龥々ァ-ヶー]{2,14})用の(?P<item>[一-龥々ァ-ヶー]{1,12})を買った)。?', earlier)
    if (purchase and purchase['item'] not in words
            and re.search(re.escape(purchase['item']) + r'を(?:使って|使い|使った|用いて|活用し)', text)
            and re.match(r'(?:手作りの|自作の)?' + re.escape(purchase['project']) + r'[にはを]', current['memo_action'])):
        return f'以前、{purchase[1]}と書いていましたね。'


def _bound_joy_fields(source, request, current):
    past = source.get('past_user_records') or []
    writer = json.loads(request.writer_material_json)
    records = writer.get('records') or []
    if (len(past) > 1 or len(records) != 1 + len(past)
            or any(r.get('answers') or r.get('interpretation_corrections') for r in past)
            or any(v.get('scope') != 'PAST_RECORD' or v.get('active_state') != 'RESOLVED'
                   or any(v.get(key) for key in ('source_updates', 'annotations', 'conflicts', 'unknowns'))
                   for v in records[1:])):
        return
    active = _source_fields(dict(writer, records=records[:1]))
    if (not active or any(active[0].get(k) != current[k] for k in ('memo', 'memo_action'))
            or any(records[0]['metadata'].get(k) != current.get(k)
                   for k in ('created_at', 'category', 'emotions', 'emotion_details'))):
        return
    return writer


def _unsupported_tool_use(text, source, request, current):
    """The result of an activity does not identify the tool used for it."""
    if not source.get('past_user_records') or source.get('kokoro_comparison') or current.get('is_secret'):
        return
    use = re.search(r'([一-龥々ァ-ヶーぁ-ん]{2,30}(?:器|型|鍋|機|道具))を(?:使って|使い|使った|用いて|活用し)', text)
    if not use or re.search(r'ではな|じゃな|わけで|[「」？?]|とは限|かもしれ', text):
        return
    memo, action = (current.get(k) or '' for k in ('memo', 'memo_action'))
    point = re.fullmatch(r'([一-龥々ァ-ヶーぁ-ん]{4,42}た(?:の|こと)が)(うれしい|嬉しい|うれしかった|嬉しかった)。'
                         r'([一-龥々ァ-ヶーぁ-ん]{4,20})。?', memo)
    if (not point or not action or _UNSAFE_TEXT.search(memo + action)
            or any(p.search(memo + action) for p in (_OTHER_VOICE, _REPORTED, _RESERVED, _CAUTION))
            or re.search(r'私|自分|わたし|僕|俺|君|あなた|思っ|らしい|言っ|たぶん|訂正|なかった|つもり|けれど|でも|ない', memo + action)):
        return
    writer = _bound_joy_fields(source, request, current)
    record = writer and _purchased_item(source, request, writer)
    if not record:
        return
    earlier, words = record
    # Look for the very object in the proposed usage and a previous
    # purchase. The current entry mentions only the product of the work.
    for obj in re.findall(r'(?:^|[、。]|朝に|昼に|夜に)([一-龥々ァ-ヶーぁ-ん]{2,12})を', action):
        tool = re.search(re.escape(obj) + r'(?:器|型|鍋|機|道具)$', use[1])
        if (tool and tool[0] not in words and earlier.rstrip('。').endswith(tool[0] + 'を買った')
                and not re.search('頼まれ|代わり|予定|冗談|聞い|らしい|と言|[「」]', earlier)):
            focus = re.sub('てたのが$', 'ていたのが', point[1])
            return _checked(f'{focus}、{point[2]}んですね。'
                            f'「{point[3]}」のひと言で、{obj}の様子がEmlisにも目に浮かびました。', current)


def _explicit_small_joy(text, source, request, current):
    """Keep the degree and object of a single explicit reaction together."""
    memo = current.get('memo') or ''
    action = current.get('memo_action') or ''
    if (not action or current.get('is_secret') or _UNSAFE_TEXT.search(memo + action)
            or re.search('言っ|話し|聞い|らしい|とのこと|だそう|わけで|ではな|じゃな|と思|多分|たぶん|かもしれ|冗談|訂正|'
                         'まだ分から|本当は|代わり|言われ|夢で|つもり|だったら|だろう|ならば|もしも', memo + action)
            or re.search('ではな|じゃな|わけで|[「」？?]|とは限', text)):
        return
    point = re.fullmatch(r'(?:(?:私|わたし|僕)は、?)?'
                         r'([一-龥々ァ-ヶーぁ-ん]{3,55}(?:してて|していて|できて|たのが|たことが|てくれて|届いて|分かって|わかって))、?'
                         r'(ちょっと|少し)(うれしかった|嬉しかった)。?', memo)
    if not point or _EXCESS.search(memo + action) or point[1].startswith(('あなた', '君', 'お前')):
        return
    # Never drop an explicit speaker when normalizing a first-person
    # topic, or treat a reported arrival or realization as the writer's.
    if ((not memo.startswith(point[1]) or point[1].endswith(('届いて', '分かって', 'わかって')))
            and (_OTHER.search(memo + '。' + action) or re.search('つもり|ふり|との話|と聞|みたい|訂正|別人', memo + action))):
        return
    writer = _bound_joy_fields(source, request, current)
    if not writer:
        return
    past = source.get('past_user_records') or []
    # Do not apply today's degree to a previous feeling, another speaker
    # or the response from Emlis. Rebuild only from the original clause.
    account = text.partition('Emlis')[0].rstrip('。').split('。')[-1]
    exaggerated = re.search(r'(?:とても|すごく|大変|本当に)(?:嬉し|うれし)', account)
    link = past and re.search(r'喜びが[^。]{1,70}(?:につなが|へとつなが|の成果)', text)
    extra = any(term in text and term not in memo + action for term in ('自分で淹れた', '自分で作った', '自分で育てた'))
    # An omitted degree, an invented duration and a change in the
    # predicate are distinct from the presence of the right nouns.
    focus = point[1]
    purchase = None
    if not _OTHER.search(memo) and not source.get('kokoro_comparison'):
        if past and focus.startswith('自分で'):
            purchase = _purchase_before_use(text, source, request, writer)
        if not past and focus.startswith('自分で') and re.search('嬉し|うれし|喜び', account):
            extra |= not re.search('少し|ちょっと|ささやか|ほんのり|わずか|小さな', account)
        if not past and focus.startswith('待ってい') and focus.endswith('届いて'):
            extra |= bool(re.search('ずっと|長い間|待ちわび|心が弾|楽しみに', account)
                          and not re.search('ずっと|長い間|待ちわび|心が弾|楽しみに', memo + action))
        # Finding something and knowing its name are separate facts.
        named = re.fullmatch(r'([一-龥々ァ-ヶー]{1,12}を[一-龥々ぁ-ん]{1,8}なくても)'
                             r'([一-龥々ァ-ヶー]{1,12}の(名前|名称|読み方|意味)が(?:分か|わか)って)', focus)
        if (named and named[3] not in account and re.search('見つけ|見付け|見られ|発見', account)
                and any(t in account for t in re.findall(r'[一-龥々ァ-ヶー]{2,}', action))
                and not _OTHER_VOICE.search(focus)):
            return _checked(f'「{named[1]}」というところが、Emlisの心に残りました。'
                            f'{named[2]}、{point[2]}{point[3]}んですね。', current)
    if not (exaggerated or link or extra or purchase):
        return
    if not any(t in text for t in re.findall(r'[一-龥々ァ-ヶー]{2,}', action)):
        return
    focus = focus.replace('私の', 'ご自身の')
    if re.search(r'私|わたし|僕|俺|自分が|あなた|お前|と言|と聞|と話', focus):
        return
    focus = re.sub(r'してて$', 'していて', focus)
    focus = re.sub(r'^自分で', 'ご自身で', focus)
    if purchase:
        return _checked(purchase + f'{focus}「{point[2]}{point[3]}」と聞いて、Emlisもうれしくなりました。', current)
    return _checked(f'{focus}、{point[2]}{point[3]}んですね。', current)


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
    if len(levels) == 1 and action and memo:
        from .joy_context import receive as contextual
        if grounded := contextual(text, source, request):
            return grounded
        from .personal_detail import receive as receive_detail
        if detail := receive_detail(text, source, request):
            return detail
    if levels == {'喜び': 'weak'} and (heard := _HEARD_AGAIN.fullmatch(memo)):
        return _heard_again(heard, text, source, current, request)
    if levels == {'喜び': 'medium'} and (restored := _unsupported_tool_use(text, source, request, current)):
        return restored
    if levels == {'喜び': 'weak'} and (small := _explicit_small_joy(text, source, request, current)):
        return small
    words = memo + '\n' + action
    report_tail = (not source.get('past_user_records') and len(levels) == 1
                   and _SPEAKER_AFTER.fullmatch(memo))
    listener = (not source.get('past_user_records') and not action and len(levels) == 1
                and _LISTENER.fullmatch(memo))
    if not (report_tail or listener or _ROUTINE.search(words) or _PAUSE.search(words)):
        return None
    visible = _top_level_text(text)
    authored = _top_level_text(memo)
    event = _top_level_text(action)
    if (not visible or not authored or event is None
            or not (report_tail or listener or _ROUTINE.search(authored + '\n' + event) or _PAUSE.search(authored + '\n' + event))):
        return None
    # A self-contained denial immediately before the appraisal is evidence
    # about that relationship only. Leave every other qualification in place.
    denial = _DENIAL.search(authored)
    allow_current_only = False
    prefer_current_only = False
    ungrounded = _overreach(visible, authored + '\n' + event, levels)
    # In a current-only account, keep the writer's own activity and
    # appraisal distinct from Emlis's response to hearing about them.
    if (not action and not source.get('past_user_records') and not denial and authored == memo
            and len(levels) == 1 and memo.rstrip('。').count('。') == 1
            and _ROUTINE.search(visible) and _TOGETHER.search(visible)
            and not re.search('Emlis|[？?]', visible)):
        focus = _point(memo)
        lead = focus and _lead_in(memo, focus)
        if (lead and visible == text and _ROUTINE.match(focus) and _TOGETHER.search(focus)
                and not re.search('とは限|ではな|わけで', visible)
                and _unsupported_joint_ending(visible, levels['喜び'])):
            ungrounded = True
        joint = lead and levels['喜び'] == 'medium' and re.fullmatch(
            r'(?:いつも|普段)(?:どおり|通り)(?:二人|ふたり)で'
            r'([一-龥々ァ-ヶー]{2,12})を[一-龥々ぁ-ん]{2,10}たことが', focus)
        # The draft can name the craft as a general topic yet omit
        # what they actually did together. Check the shared clause.
        if joint and joint[1] not in visible[_TOGETHER.search(visible).end():] and joint[1] not in lead[2]:
            ungrounded = True
    if (not action and not source.get('past_user_records') and not denial and authored == memo
            and len(levels) == 1 and memo.rstrip('。').count('。') == 1
            and visible == text and _asserts_initiation(visible)):
        focus = _point(memo)
        if (focus and _lead_in(memo, focus) and _ROUTINE.match(focus) and _TOGETHER.search(focus)
                and not _asserts_initiation(memo) and not re.search('誘っ|誘え|誘われ|声をかけた|話しかけた', focus)):
            ungrounded = True
    # The order of the two clauses does not turn hesitation into a
    # reason for joy, or establish that the writer actually invited anyone.
    if (not action and not denial and authored == memo and memo.rstrip('。').count('。') == 1
            and len(levels) == 1 and not re.search('とは限|ではな|じゃな|わけで|とは書|とは言|かどうか|[？?]', visible)):
        focus = _point(memo)
        lead = focus and _lead_in(memo, focus)
        if lead and _ROUTINE.match(focus) and _TOGETHER.search(focus):
            account = visible.partition('Emlis')[0]
            # Being able to work together does not establish completion.
            # Check both records before dropping a potentially real milestone.
            if (visible == text and re.fullmatch(r'(?:いつも|普段)(?:どおり|通り)(?:二人|ふたり)で'
                                                 + _ACTIVITY, focus)
                    and re.search('(?:作れ|つくれ|描け|組み立てられ|縫え|編め)たことが$', focus)
                    and re.search('完成(?:させ(?:られ)?|し|でき)た|仕上げ(?:られ)?た', account)
                    and not any(re.search('完成|仕上', (entry.get('original') or {}).get(k) or '')
                                for entry in source.get('past_user_records') or () for k in ('memo', 'memo_action'))
                    and not re.search('完成|仕上', authored)):
                allow_current_only = ungrounded = True
            # The selected category describes the entry, not the venue.
            # Check the complete place with its locative particle.
            place = re.match(r'[一-龥々ァ-ヶー]{2,12}で', lead[2])
            # A prior practice session doesn't date the two occasions
            # or turn today's result into a practice session. Compare only
            # the actual shared activity, with independent source checks.
            if (place and visible == text and len(source.get('past_user_records') or []) == 1
                    and re.search('昨日|前日', account) and '今日' in account
                    and '練習' not in authored[len(place[0]):] and not lead[1]
                    and any(isinstance(label, str) and label and label not in authored
                            and re.search(re.escape(label) + r'の[一-龥々ァ-ヶー]{1,16}の練習で', account)
                            for label in current.get('category') or [])):
                allow_current_only = ungrounded = True
            # The entry category need not be an ongoing pursuit. Remove
            # that embellishment and independently recheck an undated
            # comparison if the two records actually support it.
            if (place and visible == text and any(
                    isinstance(label, str) and label and label not in authored
                    and re.search(re.escape(label) + r'(?:で|として)(?:取り組んで|続けて|楽しんで)い[るた]'
                                  + re.escape(place[0][:-1]) + r'(?:の|で|に|は|を)', account)
                    for label in current.get('category') or [])):
                allow_current_only = ungrounded = True
            if (place and visible == text and any(
                    isinstance(label, str) and label and label + 'の' + place[0] in account
                    and label + 'の' + place[0] not in authored
                    for label in current.get('category') or [])):
                # If the draft also attaches a date to the earlier event,
                # leave that comparison to the separately checked chart.
                # Otherwise still let _earlier verify the undated contrast.
                prefer_current_only = bool(re.search(r'(?:昨日|前日)(?:は|に|、)+(?:一人|ひとり)で', account))
                allow_current_only = ungrounded = True
            # Two daily facts do not by themselves explain one another.
            # Use the prior only if _earlier can independently link it.
            if (len(source.get('past_user_records') or []) == 1 and visible == text
                    and re.search(r'(?:昨日|前日)[^。！？]{0,18}(?:一人|ひとり)で[^。！？]{2,52}'
                                  r'(?:ので|からこそ|おかげで)、?(?:今日|今回)', account)):
                prefer_current_only = allow_current_only = ungrounded = True
            # "A little" can qualify the feeling itself. Neither its
            # degree nor the shared result establishes an invitation or
            # tells us what the writer values.
            if (re.search(r'(?:ためら|迷)[^。！？]{0,18}(?:からこそ|おかげで|からだ|あったから|たから)', account)
                    or re.search(r'(?:誘う|声をかける|話しかける)(?:時|とき)に(?:は)?、?'
                                 r'(?:少し|ちょっと)?(?:感じた|感じていた)?(?:少しの|ちょっとした)?(?:ためら|迷)', account)
                    or (not re.search('大切|大事', authored)
                        and re.search(r'(?:喜び|こと|時間|ひととき)[がをもは]、?(?:とても)?'
                                      r'(?:大切|大事)に(?:され|し)てい', account))):
                ungrounded = True
    # Two entries are observations at two points, not evidence of an
    # uninterrupted stretch or an end date for the earlier experience.
    past = source.get('past_user_records') or []
    shift = (not past and not action and not denial and levels == {'喜び': 'medium'}
             and authored == memo and visible == text and not re.search('変わ|変化|消え|和ら|ほぐれ|薄れ', memo)
             and not re.search('わけでは|わけじゃ|とは限|とは言|とは書|かもしれ|のではな|[？?]', visible)
             and re.search(r'緊張(?:感)?が[^。！？]{0,42}喜び(?:に|へと?)変わ(?:った|って|りました)', visible))
    if (len(past) == 1 and not action and _PAUSE.search(authored)
            and (re.search('(?:昨日|前日)までの(?:一人|ひとり)で', visible.partition('Emlis')[0])
                 or (re.search('(?:昨日|前日)まで(?:は|ずっと|いつも)', visible.partition('Emlis')[0])
                     and re.search('今日|今回|今朝', visible)))
            and not re.search('(?:昨日|前日)まで', authored + ((past[0].get('original') or {}).get('memo') or ''))):
        ungrounded = True
    # A faithful draft can still omit a meaningful contrast or describe
    # the two occasions in the third person without the writer's "as usual".
    # Consider an explicit solo/shared pair, but never replace a good draft
    # unless both activities and the earlier source are independently verified.
    pause = None
    if (len(past) == 1 and not action and not denial and not request.brief_free_turn
            and levels == {'喜び': 'medium'} and authored == memo and visible == text
            and not re.search('前は|先日|[？?]|Emlis', visible)
            and (not re.search('一人|ひとり|昨日', visible)
                 or (not _ROUTINE.search(visible)
                     and re.search('一人で|ひとりで', visible)
                     and re.search('二人で|ふたりで', visible)
                     and re.search(r'(?:綴ら|つづら|書か)れています。$', visible)))):
        # Use the same complete object and verb as _earlier. A second
        # minimum noun length here used to discard one-kanji objects.
        candidate = _point(memo)
        if (candidate and memo.rstrip('。').count('。') == 1 and not re.search('[！!\r\n]', memo)
                and re.match(r'[一-龥々ァ-ヶー]{2,12}で', memo)
                and re.fullmatch(r'(?:いつも|普段)(?:どおり|通り)(?:二人|ふたり)で' + _ACTIVITY, candidate)):
            pause = _lead_in(memo, candidate)
    # A difference between two occasions does not by itself mean that
    # the writer's feelings have evolved or that an old joy has ended.
    if (not pause and len(past) == 1 and not action and not denial and not request.brief_free_turn
            and levels == {'喜び': 'medium'} and authored == memo and visible == text
            and not _PAUSE.search(visible) and not re.search('Emlis|[？?]', visible)
            and re.search('昨日|前日', visible) and re.search('今日|今回', visible)
            and not re.search('変わ|変化|成長|昨日|前日', memo)):
        candidate = _point(memo)
        if candidate and re.search(r'(?:二人で|ふたりで|一緒に)[一-龥々ァ-ヶー]{2,10}の[一-龥々ァ-ヶー]{1,8}を', candidate):
            pause = _lead_in(memo, candidate)
    safe = words
    if denial and authored == memo:
        if not (('複雑' in visible and '複雑' not in words) or
                (re.search('(?:大切な|大事な|大きな|小さな|前向きな)一歩', visible.partition('Emlis')[0])
                 and '一歩' not in words) or
                (levels['喜び'] != 'strong' and _EXCESS.search(visible.split('Emlis')[0]) and not _EXCESS.search(words)) or
                (_REPAIR.search(visible) and not re.search('わけでは|わけじゃ|ではない|じゃない|していない', visible))):
            return None
        safe = words.replace(denial[0], '。', 1)
    elif not ungrounded and 'を聞' not in visible and not report_tail and not listener and not pause and not shift:
        return None
    if (_UNSAFE_TEXT.search(safe.replace('「', '').replace('」', ''))
            or re.search('言い直|作り笑|無理に笑|苦笑|話だそう|本当は違|実は違|というのは|作り話|冗談|嫌がらせ|嘲笑|笑いもの|無理やり|いじめ|ふりを', words)):
        return None
    writer = json.loads(request.writer_material_json)
    records = writer.get('records') or []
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

    if listener and authored == memo:
        return _listener_context(listener, visible, current)
    if report_tail and authored == memo and event == action and (report := _speaker_after(report_tail, visible, current)):
        return report
    if (not action and not past and len(levels) == 1 and authored == memo and visible == text
            and 'を聞' in visible and not re.search('聞|嬉し|うれし', memo.partition('。')[2])):
        if report := _report_only(memo, visible, current):
            return report
    if not denial and not ungrounded and not pause and not shift:
        return None
    if not action and not past and levels == {'喜び': 'weak'} and _EXCESS.search(visible) and authored == memo:
        if report := _reported_joy(memo, visible, current):
            return report
    # A connective immediately after a complete denial belongs to the
    # writer. Keep it when acknowledging the two statements together.
    bridge = 'それでも、' if denial and authored[denial.end():].startswith('それでも、') else ''
    point = _point(memo[:denial.end()] + memo[denial.end() + len(bridge):] if bridge else memo)
    if (not point or point.removesuffix('ことが') not in authored
            or not (_TOGETHER.search(point) or _ROUTINE.search(point))
            or re.search('悲し|寂し|つらい|つらかった|悔し', point)):
        return None
    if shift:
        return _two_moments(memo, point, current)
    if denial:
        if (authored != memo or not authored[denial.end():].strip().startswith(bridge + point.removesuffix('ことが'))
                or len(levels) != 1 or past or action or len(_REPAIR.findall(words)) != 1):
            return None
        return _checked(f'{denial[1]}のですね。{bridge}{point}、うれしかったと伺って、Emlisもうれしいです。', current)
    # Do not use unconfirmed details or fragments of the rejected explanation.
    # For a dated attribution or a causal bridge, keep this repair local
    # to the current account. A separately checked chart comparison can
    # still add the earlier activity while that source remains available.
    if (not prefer_current_only and len(past) == 1 and len(levels) == 1 and not request.brief_free_turn
            and writer.get('source_context_version') == 'bound_field_and_answer_context.v1'
            and writer.get('schema_version') == request.meaning_profile):
        before = _earlier(request, source, point, past[0], records[1])
        if before:
            # Each sentence must be supported by its own record. A number,
            # name or other detail in one cannot license it in the other.
            first = _checked(f'以前は、{before}うれしかったんですね。', past[0]['original'])
            here = point[:-1] if re.match('今日|今朝|今度|今回', point) else '今回は、' + point[:-1]
            if first and not action and authored == memo and levels == {'喜び': 'medium'}:
                if shared := _shared_moment(first, before, memo, point, current, replace=ungrounded):
                    return shared
            if not ungrounded:
                return None
            detail = _remembered(memo)
            if first and detail and detail in authored:
                heard = f'{here}がうれしかったと伺って、「{detail}」にEmlisも笑顔になりました。'
                if len(first + heard) <= 125 and _checked(heard, current):
                    return first + heard
            if point.endswith(('笑えたことが', '笑い合えたことが')):
                result = f'{here}がうれしかったと伺って、Emlisまで笑顔になりました。'
            else:
                result = f'{here}を、Emlisも一緒に喜びたいです。'
            if first and len(first + result) <= 125 and _checked(result, current):
                return first + result
    if not ungrounded:
        return None
    degree = {'weak': '少し', 'medium': '', 'strong': 'とても'}[levels['喜び']]
    feeling = f'{point}、{degree}うれしかったんですね。'
    if '不安' in levels:
        other = {'weak': '少し不安なお気持ちも', 'medium': '不安なお気持ちも', 'strong': '大きな不安も'}[levels['不安']]
        return _checked(f'{other}あったのですね。{point}、{degree}うれしかったと伺って、Emlisもうれしいです。', current)
    detail = _remembered(memo)
    if detail and detail in authored:
        return _checked(f'{feeling}「{detail}」と聞いて、Emlisまで笑顔になりました。', current)
    if action and authored == memo and event == action and not past and len(levels) == 1:
        # Two completed clauses, not a proposed invitation or a promise.
        # No inferred addressee, motive or outcome of the invitation.
        pause = re.fullmatch(r'(?:[一-龥々ぁ-んァ-ヶー]{1,12}に)?(声をかける|誘う)のを(少し|ちょっと)?ためらった',
                             memo.partition('。')[0])
        invite = re.fullmatch(r'([一-龥々]{2,6}の(?:あと|後)|昼休み)、'
                              r'(?:私|わたし|僕)から(もう一(?:回|度)(?:やろう|しよう|行こう|試そう))と誘った。?', action)
        if (pause and invite and memo.partition('。')[2].startswith(point.removesuffix('ことが'))
                and not re.search(r'が|は|言っ|聞い|らしい|そうだ', pause[0])):
            lead = f'{pause[1]}のを{pause[2] or ""}ためらって、{invite[1]}にご自身から{invite[2]}と誘ったんですね。'
            if checked := _checked(lead + f'{point}、{degree}うれしかったと伺って、Emlisもうれしいです。', current):
                return checked
    # When a single prior failed to match the activity, receive the same
    # present experience as in the absence of that comparison.
    if (not action and authored == memo and
            (not past or allow_current_only or (len(past) == 1 and levels == {'喜び': 'medium'}))):
        if response := _shared_after_pause(memo, point, degree, feeling, current):
            return response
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
