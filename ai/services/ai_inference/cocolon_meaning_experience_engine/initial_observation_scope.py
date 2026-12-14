"""Keep an initial response within the writer's stated times and choices.

These readings apply to a single record without follow-up, corrections, or
history. They never change a stored source, a question, or the model request.
"""
from __future__ import annotations

import re

from .natural_reply_cognition import read_timed_availability, source_context_allows_finite_hints


# Only use unquoted, single-speaker clauses. A relative's reaction, a
# hypothetical outcome or an explanation already given needs its own reading.
_OTHER_OR_REASON = re.compile(
    r'(?:友人|友達|同僚|先輩|後輩|相手|家族|先生|誰か|彼女?|父|母|姉|妹|兄|弟|息子|娘|さん|くん|ちゃん)[はがも]|'
    r'ので|おかげ|せいで|からこそ|ために|たくて|ように|けれども?、?本当は')
_INFERENCE = re.compile(
    r'証拠|象徴|姿勢|成長|前向き|前を向|本心|本音|本当は|あなたらし|自分のペース|'
    r'乗り越え|からこそ|の裏に|の表れ|弱々し|中程度|かもしれません|準備が整|に違いない')
_DEGREE = r'(?:少し|ちょっと|とても|すごく|かなり)'
_THEN_NOW = re.compile(
    r'(?P<then>[^「」『』。！？、，はが\s]{2,48}(?:た|だ))(?:時|とき)は[、，]?'
    rf'(?P<past>{_DEGREE}?(?:嬉し|うれし|楽し|たのし)かった)(?:です)?。\s*'
    r'今は[、，]?(?P<now>[^「」『』。！？、，はが\s]{2,48}(?:る|く|す|む|う))と[、，]?'
    rf'(?P<present>{_DEGREE}?(?:寂し|さびし|さみし|悲し|かなし|つら|辛)い)(?:です)?')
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


def receive_initial_scope(current, text):
    from emlis_ai_grounded_observation_plan import _top_level_text
    from .natural_reply import _decision_reception
    from .observation_voice import _independent_action

    memo, action = ((current.get(field) or '').strip().removesuffix('。')
                    for field in ('memo', 'memo_action'))
    visible = _top_level_text(text)
    emotions = current.get('emotions')
    if not memo or not visible or not emotions:
        return None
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
    if pair := _THEN_NOW.fullmatch(memo):
        if inferred or re.search(r'(?:時|とき)は[^。]{0,16}(?:寂し|悲し|さびし|さみし|つら|辛)|'
                                  r'今(?:は|も|でも)[^。]{0,54}(?:うれし|嬉し|楽し|たのし)', visible):
            return (f'{pair["then"]}ときは{pair["past"].removesuffix("かった")}くて、'
                    f'今は{pair["now"]}と{pair["present"]}んですね。'
                    'どちらのお気持ちも、Emlisに伝わってきました。')
    if wish := _NEXT_WISH.fullmatch(memo):
        if inferred or _WISH_AS_DECISION.search(visible):
            goal = re.sub(r'^自分の', 'ご自分の', wish['goal'])
            return (f'{wish["then"]}んですね。{wish["next"]}{goal}というお気持ちを、'
                    'Emlisも大切にしたいです。')
    return None
