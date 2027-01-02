"""Explicit conflicts suppress a comparison. They never supply a new decision."""
import re

from .cores.analysis.semantic_admission import (
    _CHOICE_ACTION, _CHOICE_SELF_ACTOR, _COMPARED_CHOICE_FORMS, _semantic_display_sentences,
)


_ANSWER_PREFACE = re.compile(
    r'^(?:(?:今回|あの時|その時|あのとき|そのとき|当時)(?:は|も)?[、，, ]*)?'
    r'(?:(?:実際に|実際は|本当は|正しくは|訂正(?:します)?)[、，, ]*)?')
_IMPLIED_TARGET = re.compile(r'^(?:[こそ]れ|[こそ]の(?:件|依頼|頼み|仕事|お願い))を[、，, ]*')
_OTHER_PERSON = (r'(?:(?:私|わたし|僕|ぼく|俺)の)?'
                 r'(?:姉|妹|兄|弟|母|父|友人|友達|同僚|先輩|後輩|上司|相手|別の人|他の人|部長|課長|店長|監督|先生|'
                 r'[一-鿿々ァ-ヺ]{1,12}さん)(?:の方|のほう)?')
_REPLACED_SPEAKER = re.compile(
    rf'^(?:私|わたし|自分|僕|ぼく|俺)(?:では|じゃ)なく(?:て)?[、，, ]*{_OTHER_PERSON}が[、，, ]*')
_OTHER_CHOOSER = re.compile(
    r'のは[、，, ]*(?:(?:私|わたし|自分|僕|ぼく|俺)(?:では|じゃ)(?:ない(?:です)?|ありません(?:でした)?|なかった(?:です)?|'
    r'なく(?:て)?[、，, ]*[^。！？!?「」『』]+)|'
    rf'{_OTHER_PERSON}(?:です|でした|だ|だった)?)')


# Keep the decision and the response separate from generic doubts. The
# writer can be unsure of a reason, or someone else's answer, after
# making a perfectly clear choice. A past hold can also have ended.
_NOW = r'(?:今のところは?|今でも|(?:今|現在)[はも]|現時点で[はも]?)[、，, ]*'
_PENDING_TIME = re.compile(rf'^(?:{_NOW})?[、，, ]*(?:まだ)?')
_DATE_TOPIC = r'(?:今回|当日|当時|先日|本日|昨日|今日|明日|先週|今週|来週|以前|先程|先刻|前回)'
_REQUEST_LABEL = r'([一-鿿々ァ-ヺー]{2,16}(?:の[一-鿿々ァ-ヺー]{1,16})?)'
_TOPIC_MARKER = r'(?:の件(?:について)?|について)'
_REQUEST_TOPIC = re.compile(_REQUEST_LABEL + _TOPIC_MARKER + r'です。')
_INLINE_MARKER = re.compile(_TOPIC_MARKER + r'(?:は|ですが|ですけど)[、，, ]*')
_INLINE_TOPIC = re.compile(_REQUEST_LABEL + _INLINE_MARKER.pattern)
_CURRENT_COMPLETION = re.compile(r'^(?:今は|現在は|今では)[、，, ]*(?:もう)?')
_EARLIER = ('あの時', 'その時', 'あのとき', 'そのとき', '当時')
_PENDING_DECISION = re.compile(
    r'(?:引き受けるか(?:断るか|どうか)?|断るか(?:引き受けるか|どうか)?)'
    rf'は?[、，, ]*(?:{_NOW})?(?:まだ)?(?:(?:決めて|決まって)(?:い?ない|い?ません)|(?:迷って|悩んで)(?:い?る|います))')
_RESPONSE = r'(?:お?返事|返答|回答|返信)'
_GENERAL_TOPIC = re.compile(
    rf'(?:(?:{_OTHER_PERSON}|{_DATE_TOPIC}|私|自分|本人|先方)(?:の(?:{_RESPONSE}|依頼|仕事))?|'
    rf'(?:{_RESPONSE}|連絡|依頼)(?:の(?:内容|訂正|変更|修正))?|'
    r'仕事|担当|判断|理由|予定|決定|訂正|変更|修正)')
_DRAFT = r'(?:書(?:いた|きました)|(?:下書き(?:(?:に|として)保存)?|用意|作成)(?:した|しました))'
_NOT_SENT = r'(?:(?:送っ|送信し|出し)て(?:は)?(?:い?ない|い?ません)|未送信(?:です|だ)?)'
_UNSENT_DRAFT = rf'{_DRAFT}(?:だけ(?:です|だ)?|(?:が|けど|けれども?)[、，, ]*(?:まだ)?{_NOT_SENT})'
_PENDING_RESPONSE = re.compile(
    rf'(?:私の|[こそ]の(?:件|依頼|頼み|仕事|お願い)(?:へ)?の)?{_RESPONSE}'
    rf'(?:(?:は|を)?[、，, ]*(?:{_NOW})?(?:まだ)?保留(?:中(?:です|だ)?|です|だ|に?して(?:い?る|います))?|'
    rf'[はをも]?[、，, ]*(?:{_NOW})?(?:まだ)?(?:し|出し|送っ)て(?:い?ない|い?ません)|'
    rf'は[、，, ]*(?:{_NOW})?(?:まだ)?(?:下書き(?:のまま)?|未送信)(?:です|だ)?|'
    rf'[はを]?{_UNSENT_DRAFT}|'
    rf'は[、，, ]*(?:{_NOW})?まだ(?:です|な)?|(?:を?するの)?は[、，, ]*これから(?:です|だ)?)')
_EMPHATIC_NO_REPLY = re.compile(r'(?:返事|返答)(?:すら|さえ)(?:まだ)?して(?:い?ない|い?ません)')
_NO_ANSWER = re.compile(r'まだ何も答えて(?:い?ない(?:です)?|い?ません)')
_RESPOND_STEM = rf'(?:{_RESPONSE}を?し|答え)'
# Emphasizing a different speaker is stronger than simply mentioning
# another person's answer. Never interpret a proxy or a reported question.
_DIFFERENT_RESPONDER = re.compile(
    rf'{_RESPOND_STEM}たのは[、，, ]*(?:(?:私|わたし|自分|僕|ぼく|俺)(?:では|じゃ)'
    rf'(?:ない(?:です)?|ありません(?:でした)?|なかった(?:です)?|なく(?:て)?[、，, ]*'
    rf'{_OTHER_PERSON}(?:です|でした|だ|だった)?)|{_OTHER_PERSON}(?:です|でした|だ|だった)?)')
_FUTURE_RESPONSE = re.compile(
    rf'(?:{_RESPONSE}を?する|答える)(?:予定|つもり)(?:です|だ)?')
_HYPOTHETICAL = re.compile(
    r'(?:(?:のは|というのは|と書いたのは)(?:あくまで)?(?:仮の話|もしもの話|例え話|たとえ話|例文)|'
    r'らという(?:仮の)?話)(?:です|だ|でした|だった)?')
_REPLY_WORDS = {
    '引き受けた': re.compile(r'引き受け(?:る|た|ます|ました)|お引き受けし(?:た|ます|ました)'),
    '断った': re.compile(r'断(?:る|った|ります|りました)|お断りし(?:た|ます|ました)'),
}
_RETRACTION = re.compile(
    r'[、，, ]*(?:(?:あくまで|単なる|ただの)?(?:私の)?'
    r'(?:予想|推測|憶測|思い込み|勘違い|誤り|間違い)(?:です|だ|でした|だった)|訂正します|取り消します)')


def _replacement_disputes(new, action, target):
    # Compare only a completed correction of the same decision. For
    # example, a change in how politely the writer answered is harmless.
    phrase = new.removesuffix('。')
    other = re.match(rf'{_OTHER_PERSON}が[、，, ]*', phrase)
    phrase = phrase[other.end():] if other else _CHOICE_SELF_ACTOR.sub('', phrase)
    if target:
        phrase = phrase.removeprefix(target + 'を')
    if other:
        # The writer explicitly replaces the actor of this very reply.
        return phrase.endswith('た') and bool(_REPLY_WORDS[action].fullmatch(phrase))
    pending = _PENDING_TIME.sub('', phrase)
    if (_PENDING_RESPONSE.fullmatch(pending) or _PENDING_DECISION.fullmatch(pending)
            or pending in _action_denials(action) or phrase in _past_forms(action)[1]):
        return True
    opposite = '断った' if action == '引き受けた' else '引き受けた'
    return phrase.endswith('た') and bool(_REPLY_WORDS[opposite].fullmatch(phrase))


def _disputed_message(text, action, target):
    """Only a correction about this particular reply can disown it."""
    if closing := {'「': '」', '『': '』'}.get(text[:1]):
        from .emlis_answer_update import _REPLACEMENT, _WITHDRAWAL
        statement, stop, tail = text[1:].partition(closing)
        statement = _CHOICE_SELF_ACTOR.sub('', statement.removesuffix('。'))
        if target:
            statement = statement.removeprefix(target + 'を')
        if not stop or not _REPLY_WORDS[action].fullmatch(statement):
            return False
        # Reuse the whole-clause correction grammar for either Japanese
        # quote style. Do not promote a change of plan to a past act.
        quoted = text.replace('『', '「').replace('』', '」')
        if statement.endswith('た') and (swap := _REPLACEMENT.fullmatch(quoted)):
            return _replacement_disputes(swap['new'], action, target)
        if _WITHDRAWAL.fullmatch(text) or (tail.startswith('は') and _RETRACTION.fullmatch(tail[1:])):
            return True
    elif words := _REPLY_WORDS[action].match(text):
        tail = text[words.end():]
    else:
        return False
    # 引き受けたのは間違いでした can be regret about a real decision.
    # Require a correction of the statement, not a view of the choice.
    if not (marker := re.match(r'と|って', tail)):
        return False
    after = tail[marker.end():]
    if report := re.match(r'(?:いう|書いた)のは', after):
        return bool(_RETRACTION.fullmatch(after[report.end():]))
    if _DIFFERENT_RESPONDER.fullmatch(after):
        return True
    # Merely quoting what was written does not prove it was unsent.
    return bool((after.startswith('下書き') or re.search(_NOT_SENT, after))
                and re.fullmatch(_UNSENT_DRAFT, after))


def _unconfirmed_reply(text, target, action):
    text = _PENDING_TIME.sub('', text)
    text = _IMPLIED_TARGET.sub('', _CHOICE_SELF_ACTOR.sub('', text))
    text = re.sub(r'^(?:[こそ]の(?:件|依頼|頼み|仕事|お願い))については[、，, ]*(?:まだ)?', '', text)
    text = re.sub(r'(?:んです|のです|んだ|(?<=ない)です)$', '', text)
    if target:
        for particle in ('を', 'は', 'については', 'への', 'の'):
            if text.startswith(target + particle):
                text = text[len(target + particle):].lstrip('、，, ')
                if particle.endswith('の') and not re.match(_RESPONSE, text):
                    return False
                text = _PENDING_TIME.sub('', _CHOICE_SELF_ACTOR.sub('', text))
                break
    if (_PENDING_DECISION.fullmatch(text) or _PENDING_RESPONSE.fullmatch(text)
            or _EMPHATIC_NO_REPLY.fullmatch(text)):
        return True
    if replaced := _REPLACED_SPEAKER.match(text):
        return bool(re.fullmatch(rf'{_RESPOND_STEM}(?:た|ました)', text[replaced.end():]))

    # A conditional or an example can invalidate that same action only.
    # The opposite decision is neither established nor contradicted.
    possible = re.sub(r'^(?:もし|仮に)[、，, ]*', '', text)
    polite = 'お引き受けした' if action == '引き受けた' else 'お断りした'
    for completed in (action, polite):
        if possible.startswith(completed) and _HYPOTHETICAL.fullmatch(possible[len(completed):]):
            return True
    # Bare plans to do the work say nothing about whether it has already
    # been accepted. Only the reply itself can still be an unsent plan.
    future = '引き受ける' if action == '引き受けた' else '断る'
    message = text.removeprefix('これから')
    if _FUTURE_RESPONSE.fullmatch(message.removeprefix(future + 'と')):
        return True
    return bool(_DIFFERENT_RESPONDER.fullmatch(text)) or _disputed_message(text, action, target)


def _opposite_actions(action):
    return {other for positive, negatives, _ in _COMPARED_CHOICE_FORMS for negative in negatives
            for choice, other in ((positive, negative), (negative, positive)) if choice == action}


def _action_denials(action):
    for base, positive, *_ in _CHOICE_ACTION:
        if action == positive:
            stem = action[:-1] + ('で' if action.endswith('だ') else 'て')
            # The contrastive は in 引き受けてはいない or 断りはしなかった
            # limits the denial to that act. It does not assert an alternative.
            forms = {stem + ending for ending in ('ない', 'なかった', 'ません', 'ませんでした')}
            for ending in ('いない', 'いなかった', 'いません', 'いませんでした'):
                forms.update((stem + ending, stem + 'は' + ending))
            forms.update(base + 'はし' + end for end in ('なかった', 'ませんでした'))
            return forms
    return set()


def _past_forms(action):
    # Keep inflection distinct from a decision contrast. 断らなかった
    # rules out 断った without establishing 引き受けた, or vice versa.
    for _, yes, yes_polite, no, no_polite in _CHOICE_ACTION:
        if action in (yes, yes_polite):
            return (yes, yes_polite), (no, no_polite)
        if action in (no, no_polite):
            return (no, no_polite), (yes, yes_polite)
    return (action,), ()


def _separate_heading(heading, target):
    if _GENERAL_TOPIC.fullmatch(heading) or target in heading or heading in target:
        return False
    # 機材貸出 and 貸出 can both abbreviate 機材の貸し出し. Compare the
    # whole task or its final noun, never just a common object (機材).
    # This ambiguity can only veto a comparison, not establish a match.
    def compact(label):
        return re.sub(r'(?<=[一-鿿々])[ぁ-ん]+', '', label)

    task = compact(target)
    title = compact(heading)
    if min(len(task), len(title)) >= 2 and (
            task == title or title == compact(target.rsplit('の', 1)[-1])
            or task == compact(heading.rsplit('の', 1)[-1])):
        return False
    return True


def _unquote_task(text, target):
    # 「撮影」の件です。 names a task. 「撮影の件です。」 is reported speech.
    closing = {'「': '」', '『': '』'}.get(text[:1])
    if closing:
        label, _, tail = text[1:].partition(closing)
        if (label == target or re.fullmatch(_REQUEST_LABEL, label)) and re.match(_TOPIC_MARKER, tail):
            return label + tail
    return text


def _reply_scope(previous, text, target):
    """Bind a topic only to its own clause or the immediately following sentence."""
    # An explicit task in the reply overrides a different heading. Do not
    # promote a person or a date to a task when removing an inline heading.
    text = _unquote_task(text, target)
    if text.startswith(target) and (marker := _INLINE_MARKER.match(text, len(target))):
        return text[marker.end():]
    if inline := _INLINE_TOPIC.match(text):
        body = text[inline.end():]
        if target in body or (not _GENERAL_TOPIC.fullmatch(inline[1])
                              and target not in inline[1] and not _separate_heading(inline[1], target)):
            return body
        return text
    if target not in text and (topic := _REQUEST_TOPIC.fullmatch(_unquote_task(previous, target))):
        if _separate_heading(topic[1], target):
            return None
    return text


def _reply_occurrences(answer, spans):
    # A literal map quotation needs a unique location. A veto must
    # consider each occurrence, without detaching words in reported
    # speech. Validate all brackets before treating any part as standalone.
    closings = {'「': '」', '『': '』'}
    stack, parts, start = [], [], 0
    for token in re.finditer(r'[「」『』]|[。！？!?]+|[\r\n]+', answer):
        value = token[0]
        if value in closings:
            stack.append(closings[value])
        elif value in closings.values():
            if not stack or stack.pop() != value:
                return
        elif not stack:
            parts.append(answer[start:token.end()])
            start = token.end()
    if stack:
        return
    parts.append(answer[start:])
    previous = ''
    for part in parts:
        sentence = part.strip()
        if not sentence:
            continue
        if sentence in spans or sentence in _semantic_display_sentences(
                {'fields': [dict(field='memo', text=sentence)]}, include_unpunctuated=True).get('memo', ()):
            yield previous, sentence
        previous = sentence


def choice_conflicts(answer, action, *, target=None, question_answer=False):
    """An omitted object can rule out a comparison, never establish one."""
    same, opposite_polarity = _past_forms(action)
    action = same[0]
    contrary = set(opposite_polarity)
    for other in _opposite_actions(action):
        contrary.update(_past_forms(other)[0])
    denials = _action_denials(action)
    sentences = _semantic_display_sentences(
        {'fields': [dict(field='memo', text=answer)]}, include_unpunctuated=True)
    spans = sentences.get('memo', ())
    # Keep only an explicit, adjacent pair from this single field. Neither
    # a quoted sentence nor another field can provide the missing context.
    first, stop, last = answer.strip().partition('。')
    first, last = first + stop, last.strip()
    paired = len(spans) == 2 and first in spans and last in spans
    reply = action in ('引き受けた', '断った')
    occurrences = (_reply_occurrences(answer, spans) if reply and target and 'memo' in sentences
                   else (('', sentence) for sentence in spans))
    for previous, sentence in occurrences:
        text = _ANSWER_PREFACE.sub('', sentence.strip().rstrip('。．.!！'))
        earlier = sentence.lstrip().startswith(_EARLIER)
        if reply and target and not earlier:
            text = _reply_scope(previous, text, target)
            if text is None:
                continue
        # The から of これから is temporal, not a reason ending.
        text = re.sub(r'(?:(?<!これ)から|ため)(?:です|でした)$', '', text)
        actor = _CHOICE_SELF_ACTOR.match(text)
        if actor:
            text = text[actor.end():]
        if reply and not earlier:
            # Without an identified request, silence might refer to an
            # Emlis question. Require an isolated first-person correction.
            if (target and not question_answer and actor and _NO_ANSWER.fullmatch(text) and sentence == answer.strip()
                    and not re.search('問い|質問', target)):
                return True
            if _unconfirmed_reply(text, target, action):
                return True
        if target and text.startswith((target + 'を', target + 'は')):
            text = _CHOICE_SELF_ACTOR.sub('', text[len(target) + 1:].lstrip('、，, '))
        else:
            text = _IMPLIED_TARGET.sub('', text)
        text = re.sub(r'(?:んです|のです|んだ)$', '', text)
        # A third person acting too is not a correction. Require an
        # explicit replacement of the writer and the very same predicate.
        replacement = _REPLACED_SPEAKER.match(text)
        if replacement:
            rest = text[replacement.end():]
            if target:
                rest = rest.removeprefix(target + 'を')
            if rest in same:
                return True
        if text.startswith(action) and re.fullmatch(
                r'(?:わけ|の|ん)(?:では|じゃ)(?:ない(?:です)?|ありません(?:でした)?|なかった(?:です)?)',
                text[len(action):]):
            return True
        if text.endswith(('ないです', 'なかったです')):
            text = text[:-2]
        # 'Not yet then' can coexist with an explicit completion now.
        # A denial without that sequence remains a veto.
        if (reply and earlier and paired and sentence == first and text.startswith('まだ')
                and text.endswith(('いませんでした', 'いなかった')) and text[2:] in denials
                and (now := _CURRENT_COMPLETION.match(last))
                and last[now.end():].rstrip('。．.!！') in same):
            continue
        if text in contrary or text.removeprefix('まだ') in denials:
            return True
        if text.startswith(action) and _OTHER_CHOOSER.fullmatch(text[len(action):]):
            return True
    return False
