"""Graph-aware replies reopen only while their original evidence is current."""
import asyncio
from datetime import datetime, timedelta, timezone
import hashlib
import json
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import api_emlis_thread
import emlis_thread_service
import kokoro_weather_service as kokoro
from emlis_thread_service import EmlisThreadService, Q3_PROFILE, NATURAL_REPLY_PROFILE
from test_emlis_natural_reply_application import BODY, _piece_adapter, natural_case as natural_case
from test_emlis_natural_question_application import natural_questions as natural_questions
from test_emlis_q2_application import answer, run
from test_emlis_q3_application import qdb as qdb


_TODAY_JOY_9B = ('今日は、生活の中で「うれしい」という気持ちを抱いた記録ですね。'
                 'その喜びが、中程度の強さで穏やかに感じ取れているように読めます。'
                 'Emlis も、そんな温かい一日を過ごされたことを心から嬉しく思います。')
_TODAY_JOY_CURRENT_ONLY = '「今日はうれしいです」と書いてくれたんですね。その喜びを聞けて、Emlisもうれしいです。'
_REPLY_ARRIVAL_JOY = 'うれしいです。待っていた返事が届いたからです。'
_STRONGLY_AWAITED_REPLY_JOY = 'うれしいです。待ちに待った返事が届いたからです。'
_BOOKING_JOY = 'うれしいです。発表会の会場を予約できたからです。'
_BOOKING_NOTICE_JOY = 'うれしいです。発表会の会場を予約できたという知らせを聞いたからです。'
_ARRIVAL_JOY = '先週、友人から荷物が届いたので、うれしかったです。'
_CANCELLATION_JOY = '展示会が中止にならなかったから嬉しいです。'
_BOOKING_JOY_9B = ('発表会の会場を予約できたという知らせを聞いて、心が軽くなるような喜びを感じていましたね。'
                  'その「うれしい」という気持ち、Emlis も確かに受け取りました。\n')
_WRITTEN_MILD_SADNESS = '少し悲しかったです。'
_UNDATED_PAST_JOY = '少しうれしかったです。'
_TODAY_PAST_JOY = '今日は少しうれしかったです。'
_OTHER_JOY_REPLIES = {
    '同僚は道具が直ったので、うれしかった。': '道具が直ってうれしそうだった同僚の話を残したんですね。Emlisは、今回選んだ喜びも受け止めています。',
    '昨日、彼女は大家と話せたので、うれしかった。': '昨日、大家さんと話せて彼女がうれしかったことを書いてくれたんですね。Emlisは、今回選んだ喜びも受け止めています。',
    '先輩は見本帳が見つかったので、うれしかった。': '見本帳が見つかったので、先輩はうれしかったんですね。'
                                 'そのお話も、今回の喜びも、Emlisは大切に受け取っています。',
    '田中さんは修理した万年筆が戻ってきたので、うれしかった。':
        '直した万年筆が戻ってきて、田中さんがうれしかったことを話してくれたんですね。'
        '今回ここに残した喜びも、Emlisは大事に受け止めています。',
    '先生は版木が届いたので、うれしかった。':
        '版木が届いて、先生が喜んでいたんですね。そのお話と、今回の喜びを聞かせてもらえてうれしいです。',
}
_CAPTURED_OTHER_JOY = '先輩は見本帳が見つかったので、うれしかった。'
_CAPTURED_OTHER_JOY_9B = '先輩が見つけた見本帳で、うれしかったその気持ち、Emlis も確かに受け取りました。'
_HELPED_JOY = '店員さんは修理した万年筆を返してくれたので、うれしかった。'
_HELPED_JOY_PROVIDER_TEXT = '店員さんが修理した万年筆を返してくれたことで、うれしかったその気持ち、Emlisも受け取りました。'
_PREVIOUS_STRONG_SADNESS_REPLY = ('前日の記録にも悲しみがあり、今回はそのときより弱く記録していましたね。\n'
                                 '「少し悲しかったです」と教えてくれた今回の悲しみを、Emlisは大事に受け止めています。')
_DATED_RELIEF_REPLIES = {
    '昨日は雨が止んだので、私は少しほっとしました。': '昨日、雨が止んで少しほっとしたことを話してくれたんですね。',
    '私は昨日雨が止んだので、少しほっとしました。': '昨日、雨が止んで少しほっとしたことを話してくれたんですね。',
    '昨日の朝は雨が止んだので、私は少しほっとしました。': '昨日の朝、雨が止んで少しほっとしたんですね。',
    '昨晩は中止が決まったので、私は少しほっとしました。': '昨晩、中止が決まって少しほっとしたんですね。',
    '昨日の朝には工具が無事に届いたので、私はほっとしました。': '昨日の朝に工具が無事に届いて、ほっとしたんですね。',
    '先月は小包が無事に着いたので、私は気が楽になりました。': '先月、小包が無事に着いて気が楽になったんですね。',
}


def record(user, when, emotions, *, secret=False):
    return {"id": str(uuid4()), "user_id": user, "created_at": when.isoformat(),
            "emotion_details": [dict(type=label, strength=strength) for label, strength in emotions.items()],
            "is_secret": secret}


@pytest.mark.parametrize(('tier', 'memo', 'prior_label', 'use_comparison'), [
    pytest.param('premium', '工具を返せたので、私は少しほっとしました。', '不安', True, id='premium-authored-cause'),
    pytest.param('plus', '今朝は少しほっとしました。', '不安', True, id='plus-authored-relief'),
    pytest.param('free', '今朝は少しほっとしました。', '不安', False, id='free'),
    pytest.param('premium', '同僚は工具を返せたので、少しほっとしました。', '不安', False, id='other-person'),
    pytest.param('premium', '明日はほっとできたらいい。', '不安', False, id='wish'),
    pytest.param('premium', '今朝は少しほっとしました。', '怒り', False, id='unrelated-prior'),
    pytest.param('plus', '職員と話せてほっとしました。', '不安', True, id='firsthand-conversation'),
    pytest.param('plus', '説明できたので、少しほっとしました。', '不安', True, id='firsthand-explanation'),
    pytest.param('plus', '私は手順を確認できて、ほっとしました。', '不安', True, id='explicit-author-conversation'),
    pytest.param('plus', '友人は職員と話せてほっとしました。', '不安', False, id='other-speaker-conversation'),
    pytest.param('plus', '友人も職員と話せてほっとしました。', '不安', False, id='other-speaker-also'),
    pytest.param('plus', '「職員と話せてほっとしました。」と友人が言いました。', '不安', False, id='quoted-conversation'),
    pytest.param('plus', '明日話せてほっとできたらいい。', '不安', False, id='wished-conversation'),
    pytest.param('plus', '昨日職員と話せてほっとしました。', '不安', False, id='previous-occasion-conversation'),
    pytest.param('plus', '昨日は雨が止んだので、私は少しほっとしました。', '不安', False, id='previous-stated-cause'),
    pytest.param('plus', '私は昨日雨が止んだので、少しほっとしました。', '不安', False, id='author-leading-stated-cause'),
    pytest.param('plus', '昨日の朝は雨が止んだので、私は少しほっとしました。', '不安', False, id='previous-morning-stated-cause'),
    pytest.param('plus', '昨晩は中止が決まったので、私は少しほっとしました。', '不安', False, id='previous-evening'),
    pytest.param('premium', '昨日の朝には工具が無事に届いたので、私はほっとしました。', '不安', False,
                 id='previous-morning-dative'),
    pytest.param('premium', '先月は小包が無事に着いたので、私は気が楽になりました。', '不安', False, id='older-stated-cause'),
    pytest.param('plus', '今朝は雨が止んだので、私は少しほっとしました。', '不安', True, id='current-stated-cause'),
    pytest.param('plus', '昨日の連絡を確認できたので、私はほっとしました。', '不安', True, id='dated-topic-stated-cause'),
    pytest.param('plus', '昨日の朝の連絡を確認できたので、私はほっとしました。', '不安', True,
                 id='dated-morning-topic-stated-cause'),
])
@pytest.mark.parametrize('earlier_hours', [2, 24], ids=['same-day', 'previous-day'])
def test_paid_kokoro_reply_receives_written_relief_with_the_prior_anxiety_record(
        natural_case, qdb, monkeypatch, tier, memo, prior_label, use_comparison, earlier_hours):
    from cocolon_meaning_experience_engine.natural_reply import NaturalReply, QWEN_9B_NATURAL_ALIAS

    user, parent, service, model_calls = natural_case
    before = (datetime.now(kokoro.JST) - timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0)
    current = {**record(user, before, {'平穏': 'medium'}), 'id': parent}
    prior = record(user, before - timedelta(hours=earlier_hours), {prior_label: 'strong'})
    newer = record(user, before - timedelta(hours=1), {'悲しみ': 'medium'})
    rows = [prior, newer, current]
    chart_calls = []
    base_reply = _DATED_RELIEF_REPLIES.get(memo, '今回の記録も、Emlisは大切に受け止めています。')

    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    qdb.query("update public.emotions set created_at=$2,memo=$3,memo_action='',"
              "emotions=array['平穏'],emotion_details=$4 where id=$1",
              [parent, before.astimezone(timezone.utc).replace(tzinfo=None).isoformat(),
               memo, json.dumps(current['emotion_details'], ensure_ascii=False)])

    async def fetch(user_id, start, end, now, *, record_id=None, recent_limit=None, current_id=None):
        assert user_id == user and current_id == parent and end == now == before
        chart_calls.append(record_id)
        return [row for row in rows if not row['is_secret']
                and (record_id is None or row['id'] in {record_id, current_id})]

    async def provider(material):
        model_calls.append(material)
        return NaturalReply(base_reply, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    monkeypatch.setattr(kokoro, '_fetch_live_weather_rows', fetch)
    provider.model = QWEN_9B_NATURAL_ALIAS
    service.natural_reply_source = provider
    service.paid_question_policy = True
    service.natural_questions_enabled = False
    service.kokoro_comparison_source = kokoro.build_emlis_kokoro_comparison
    created = run(service.start(user, parent))
    assert created['state'] == 'COMPLETED' and created['issued_count'] == 0
    stored = run(service.store.read(user, input_id=parent))
    observation = next(item['payload'] for item in stored['events'] if item['kind'] == 'OBSERVATION')
    assert observation['text'] == base_reply
    assert len(model_calls) == 1 and 'kokoro' not in model_calls[0].material_json
    assert run(service.get(user, parent)) == created
    if use_comparison:
        period = '同じ日の前の記録' if earlier_hours == 2 else '前日の記録'
        expected = (f'{period}では強い不安、今回は平穏を選んでいましたね。\n'
                    f'「{memo.rstrip("。")}」と聞けて、Emlisもうれしいです。')
        assert observation['kokoro_comparison']['source_id'] == prior['id']
        assert observation['kokoro_reply'] == created['current_observation']['text'] == expected
        prior['is_secret'] = True
        reopened = run(service.get(user, parent))
        assert reopened['current_observation']['text'] == base_reply
        assert reopened['revision'] == created['revision']
        assert chart_calls == [None, prior['id'], prior['id'], prior['id']]
    else:
        assert 'kokoro_reply' not in observation
        assert created['current_observation']['text'].startswith(base_reply)
        if tier == 'free':
            assert chart_calls == [] and created['current_observation']['text'] == base_reply
        if memo in _DATED_RELIEF_REPLIES:
            comparison = observation['kokoro_comparison']
            assert comparison['source_id'] == newer['id']
            assert comparison['text'] == '同じ日の前の記録では悲しみ、今回は平穏を選んでいましたね。'
            assert created['current_observation']['text'] == f"{base_reply}\n\n{comparison['text']}"
    assert len(model_calls) == 1


@pytest.mark.parametrize('paid_opening', [False, True])
@pytest.mark.parametrize(('label', 'earlier', 'tier', 'memo', 'expected'), [
    ('喜び', {'悲しみ': 'strong'}, 'plus', '今日はうれしいです。',
     '前日の記録では強い悲しみ、今回は喜びを選んでいましたね。\n'
     '「今日はうれしいです」と、今日の喜びも聞かせてもらえて、Emlisもうれしいです。'),
    ('喜び', {'不安': 'strong'}, 'plus', _UNDATED_PAST_JOY,
     '前日の記録では強い不安、今回は喜びを選んでいましたね。\n'
     '「少しうれしかったです」と書いてくれたその喜びを聞けて、Emlisもうれしいです。'),
    ('喜び', {'不安': 'strong'}, 'plus', _TODAY_PAST_JOY,
     '前日の記録では強い不安、今回は喜びを選んでいましたね。\n'
     '「今日は少しうれしかったです」と、今日の喜びも聞かせてもらえて、Emlisもうれしいです。'),
    ('喜び', {'悲しみ': 'strong', '不安': 'medium'}, 'plus', '今日はうれしいです。',
     '前日の記録では強い悲しみと不安、今回は喜びを選んでいましたね。\n'
     '「今日はうれしいです」と、今日の喜びも聞かせてもらえて、Emlisもうれしいです。'),
    ('喜び', [{'悲しみ': 'strong', '不安': 'medium'}, {'怒り': 'strong'}], 'plus', '今日はうれしいです。',
     '前日の記録では強い悲しみと不安、今回は喜びを選んでいましたね。\n'
     '「今日はうれしいです」と、今日の喜びも聞かせてもらえて、Emlisもうれしいです。'),
    ('不安', {'平穏': 'weak'}, 'plus', '不安だった。',
     '前日の記録では平穏、今回は不安を選んでいましたね。\n'
     '穏やかさも、今回「不安だった」と書いてくれた気持ちも、Emlisは大事に受け止めています。'),
    ('悲しみ', {'悲しみ': 'weak'}, 'plus', 'すごく悲しかったです。',
     '前日の記録にも悲しみがあり、今回はそのときより強く記録していましたね。\n'
     '「すごく悲しかったです」と教えてくれた今回の悲しみを、Emlisは大事に受け止めています。'),
    ('悲しみ', {'悲しみ': 'strong'}, 'plus', _WRITTEN_MILD_SADNESS, _PREVIOUS_STRONG_SADNESS_REPLY),
    ('悲しみ', [{'悲しみ': 'strong'}, {'怒り': 'strong'}], 'plus', _WRITTEN_MILD_SADNESS, _PREVIOUS_STRONG_SADNESS_REPLY),
    ('悲しみ', {'悲しみ': 'weak'}, 'plus', _WRITTEN_MILD_SADNESS, None),
    ('悲しみ', {'怒り': 'strong'}, 'plus', _WRITTEN_MILD_SADNESS, None),
    ('悲しみ', {}, 'plus', _WRITTEN_MILD_SADNESS, None),
    ('喜び', {}, 'plus', '今日はうれしいです。', None),
    ('喜び', {'平穏': 'medium'}, 'plus', '今日はうれしいです。', None),
    ('喜び', {'怒り': 'strong'}, 'plus', '今日はうれしいです。', None),
    ('喜び', {'喜び': 'strong'}, 'plus', '少しうれしかったです。',
     '前日の記録にも喜びがあり、今回はそのときより弱く記録していましたね。\n'
     '今回の「少しうれしかったです」という気持ちも聞かせてもらえて、Emlisはうれしいです。'),
    ('喜び', {'不安': 'strong'}, 'plus', _REPLY_ARRIVAL_JOY,
     '前日の記録では強い不安、今回は喜びを選んでいましたね。\n'
     '待っていた返事が届いたことがうれしいんですね。Emlisも一緒に喜んでいます。'),
    ('喜び', {'不安': 'strong'}, 'plus', _BOOKING_JOY,
     '前日の記録では強い不安、今回は喜びを選んでいましたね。\n'
     '発表会の会場を予約できたことがうれしいんですね。Emlisも一緒に喜んでいます。'),
    ('喜び', {'不安': 'strong'}, 'plus', _BOOKING_NOTICE_JOY,
     '前日の記録では強い不安、今回は喜びを選んでいましたね。\n'
     '発表会の会場を予約できたという知らせを聞いたことがうれしいんですね。Emlisも一緒に喜んでいます。'),
    ('喜び', {'喜び': 'strong'}, 'plus', _BOOKING_JOY,
     '前日の記録にも喜びがあり、今回はそのときより弱く記録していましたね。\n'
     '発表会の会場を予約できたことがうれしいんですね。Emlisも一緒に喜んでいます。'),
    ('喜び', {'喜び': 'strong'}, 'plus', _BOOKING_NOTICE_JOY,
     '前日の記録にも喜びがあり、今回はそのときより弱く記録していましたね。\n'
     '発表会の会場を予約できたという知らせを聞いたことがうれしいんですね。Emlisも一緒に喜んでいます。'),
    ('喜び', {'喜び': 'medium', '悲しみ': 'strong'}, 'plus', _BOOKING_JOY,
     '前日の記録では喜びと強い悲しみ、今回は喜びを選んでいましたね。\n'
     '発表会の会場を予約できたことがうれしいんですね。Emlisも一緒に喜んでいます。'),
    ('喜び', {'喜び': 'weak', '怒り': 'strong'}, 'plus', _BOOKING_NOTICE_JOY,
     '前日の記録では喜びと強い怒り、今回は喜びを選んでいましたね。そのときより喜びを強く記録しています。\n'
     '発表会の会場を予約できたという知らせを聞いたことがうれしいんですね。Emlisも一緒に喜んでいます。'),
    ('喜び', {'不安': 'strong'}, 'plus', _ARRIVAL_JOY,
     '前日の記録では強い不安、今回は喜びを選んでいましたね。\n'
     '先週、友人から荷物が届いたことがうれしかったんですね。Emlisも一緒に喜んでいます。'),
    pytest.param('喜び', {'不安': 'strong'}, 'plus', '同僚は道具が直ったので、うれしかった。', None,
                 id='other-person-joy'),
    pytest.param('喜び', {'不安': 'strong'}, 'plus', '昨日、彼女は大家と話せたので、うれしかった。', None,
                 id='other-person-joy-with-time'),
    pytest.param('喜び', {'不安': 'strong'}, 'plus', _CAPTURED_OTHER_JOY, None,
                 id='other-person-joy-real-9b'),
    pytest.param('喜び', {'不安': 'strong'}, 'plus', '田中さんは修理した万年筆が戻ってきたので、うれしかった。', None,
                 id='named-person-joy'),
    pytest.param('喜び', {'不安': 'strong'}, 'plus', '先生は版木が届いたので、うれしかった。', None,
                 id='teachers-joy'),
    pytest.param('喜び', {'不安': 'strong'}, 'plus', '店員さんが修理した万年筆を返してくれたので、うれしかった。',
                 '前日の記録では強い不安、今回は喜びを選んでいましたね。\n'
                 '店員さんが修理した万年筆を返してくれたことがうれしかったんですね。Emlisも一緒に喜んでいます。',
                 id='own-joy-from-named-action'),
    pytest.param('喜び', {'不安': 'strong'}, 'plus', _HELPED_JOY,
                 '前日の記録では強い不安、今回は喜びを選んでいましたね。\n'
                 '店員さんが修理した万年筆を返してくれたことがうれしかったんですね。Emlisも一緒に喜んでいます。',
                 id='own-joy-from-named-topic-action'),
    pytest.param('喜び', {'不安': 'strong'}, 'free', _HELPED_JOY, None, id='free-joy-from-help'),
    pytest.param('喜び', {'不安': 'strong'}, 'plus', '先生は本を選んでくれたので、うれしかった。',
                 '前日の記録では強い不安、今回は喜びを選んでいましたね。\n'
                 '先生が本を選んでくれたことがうれしかったんですね。Emlisも一緒に喜んでいます。',
                 id='own-joy-from-teachers-action'),
    pytest.param('喜び', {'不安': 'strong'}, 'plus', '先生は後輩が本を選んでくれたので、うれしかった。', None,
                 id='other-person-got-help'),
    pytest.param('喜び', {'不安': 'strong'}, 'plus', '店員さんは佐藤さんに万年筆を返してくれたので、うれしかった。', None,
                 id='another-person-received-item'),
    pytest.param('喜び', {'不安': 'strong'}, 'plus', '同僚が荷物を運んでくれたので、うれしかった。',
                 '前日の記録では強い不安、今回は喜びを選んでいましたね。\n'
                 '同僚が荷物を運んでくれたことがうれしかったんですね。Emlisも一緒に喜んでいます。',
                 id='own-joy-from-colleagues-action'),
    ('喜び', {'不安': 'strong'}, 'plus', _CANCELLATION_JOY,
     '前日の記録では強い不安、今回は喜びを選んでいましたね。\n'
     '展示会が中止にならなかったことが嬉しいんですね。Emlisも一緒に喜んでいます。'),
    ('喜び', {'不安': 'strong'}, 'plus', 'うれしいです。姉から返事が届いたからです。',
     '前日の記録では強い不安、今回は喜びを選んでいましたね。\n'
     '「うれしいです。姉から返事が届いたからです」と、喜びの理由も聞かせてくれて、Emlisもうれしいです。'),
    ('喜び', {'不安': 'strong'}, 'free', _ARRIVAL_JOY, None),
    ('喜び', [{'不安': 'strong'}, {'怒り': 'strong'}], 'plus', _REPLY_ARRIVAL_JOY,
     '前日の記録では強い不安、今回は喜びを選んでいましたね。\n'
     '待っていた返事が届いたことがうれしいんですね。Emlisも一緒に喜んでいます。'),
    ('喜び', [{'悲しみ': 'medium', '不安': 'strong'}, {'怒り': 'strong'}], 'plus',
     _REPLY_ARRIVAL_JOY,
     '前日の記録では悲しみと強い不安、今回は喜びを選んでいましたね。\n'
     '待っていた返事が届いたことがうれしいんですね。Emlisも一緒に喜んでいます。'),
    ('喜び', {'悲しみ': 'medium', '不安': 'strong', '怒り': 'strong'}, 'plus',
     _REPLY_ARRIVAL_JOY, None),
    ('喜び', {'怒り': 'strong'}, 'plus', _REPLY_ARRIVAL_JOY, None),
    ('喜び', {}, 'plus', _REPLY_ARRIVAL_JOY, None),
    ('喜び', {}, 'plus', _STRONGLY_AWAITED_REPLY_JOY, None),
    ('喜び', {'悲しみ': 'strong'}, 'plus', '姉から写真が届いた。', None),
    ('喜び', {'悲しみ': 'strong'}, 'free', '今日はうれしいです。', None),
])
def test_first_selection_only_reply_uses_eligible_comparison_for_its_voice(
        natural_case, qdb, monkeypatch, label, earlier, tier, memo, expected, paid_opening):
    from cocolon_meaning_experience_engine.natural_reply import (
        NaturalReply, QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource)

    user, parent, service, calls = natural_case
    before = (datetime.now(kokoro.JST) - timedelta(days=1)).replace(hour=11, minute=0, second=0, microsecond=0)
    strength = 'medium'
    if label == '悲しみ':
        strength = 'weak' if memo == _WRITTEN_MILD_SADNESS else 'strong'
    selection = {**record(user, before, {label: strength}), 'id': parent}
    earlier_selections = earlier if isinstance(earlier, list) else [earlier]
    previous = [record(user, before - timedelta(days=1) + timedelta(minutes=index), selected)
                for index, selected in enumerate(earlier_selections) if selected]
    fallback = _OTHER_JOY_REPLIES.get(
        memo, f'今回の記録に{label}を残してくれたんですね。Emlisは、その気持ちを受け止めています。')
    replay_model_opening = paid_opening and tier == 'plus' and memo == '今日はうれしいです。'
    replay_model_final = paid_opening and tier == 'plus' and memo in {_REPLY_ARRIVAL_JOY, _STRONGLY_AWAITED_REPLY_JOY}
    replay_booking = paid_opening and tier == 'plus' and memo in {_BOOKING_JOY, _BOOKING_NOTICE_JOY}
    candidate = fallback
    booking_source = None
    if memo == _CAPTURED_OTHER_JOY:
        candidate = _CAPTURED_OTHER_JOY_9B
    if memo == _HELPED_JOY:
        candidate = fallback = _HELPED_JOY_PROVIDER_TEXT
    if replay_model_opening:
        candidate = _TODAY_JOY_9B
        fallback = _TODAY_JOY_CURRENT_ONLY
    if replay_model_final:
        # Captured on the authorized 9B trial job-dc7ncu15efls73e10sm0.
        candidate = ('待ちに待った返事が届いて、心が軽くなるような喜びを感じていらっしゃいますね。'
                     'その「うれしい」という気持ち、Emlis も同じように受け取らせていただきました。')
        fallback = ('待っていた返事が届いたことがうれしいんですね。Emlisも一緒に喜んでいます。'
                    if memo == _REPLY_ARRIVAL_JOY else candidate.replace('心が軽くなるような', ''))
    if replay_booking:
        booking_source = SelfHostedNaturalReplySource(
            endpoint='https://model.invalid/v1/chat/completions', model=QWEN_9B_NATURAL_ALIAS,
            api_key='synthetic-only', transport=httpx.MockTransport(lambda _: httpx.Response(200, json={
                'model': QWEN_9B_NATURAL_ALIAS,
                'choices': [{'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': _BOOKING_JOY_9B}}],
            })))
        fallback = _BOOKING_JOY_9B.replace('心が軽くなるような', '').rstrip()
        if memo == _BOOKING_JOY:
            fallback = fallback.replace('という知らせを聞いて、喜びを感じていましたね。', 'ことが、うれしいんですね。')

    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    qdb.query('update public.emotions set created_at=$2,memo=$3,memo_action=\'\',emotions=$4,emotion_details=$5 where id=$1',
              [parent, before.astimezone(timezone.utc).replace(tzinfo=None).isoformat(), memo, [label],
               json.dumps(selection['emotion_details'], ensure_ascii=False)])

    async def provider(material):
        calls.append(material)
        if booking_source is not None:
            return await booking_source(material)
        return NaturalReply(candidate, provider.model, material.source_prefix_ref)

    provider.model = (QWEN_9B_NATURAL_ALIAS if replay_model_opening or replay_model_final
                      or memo in {_CAPTURED_OTHER_JOY, _HELPED_JOY}
                      else 'self-hosted-test-9b')

    async def fetch(user_id, start, end, now, *, record_id=None, recent_limit=None, current_id=None):
        assert user_id == user and current_id == parent and now == before
        return [selection, *(row for row in previous if not row['is_secret']
                             and (record_id is None or record_id == row['id']))]

    monkeypatch.setattr(kokoro, '_fetch_live_weather_rows', fetch)
    service.natural_reply_source = provider
    service.natural_questions_enabled = False
    service.paid_question_policy = paid_opening
    service.kokoro_comparison_source = kokoro.build_emlis_kokoro_comparison
    created = run(service.start(user, parent))
    has_question = paid_opening and tier == 'plus' and memo in {
        '今日はうれしいです。', '不安だった。', 'すごく悲しかったです。',
        _WRITTEN_MILD_SADNESS, _UNDATED_PAST_JOY, _TODAY_PAST_JOY,
    }
    assert created['state'] == ('AWAITING_ANSWER' if has_question else 'COMPLETED')
    assert created['issued_count'] == int(has_question)
    if has_question:
        assert not calls and created['current_observation'] is None
        assert run(service.get(user, parent)) == created
        assert not any(item['kind'] == 'OBSERVATION' for item in run(service.store.read(user, input_id=parent))['events'])
        created = run(service.action(user, created['thread_id'], action='skip',
            expected_revision=created['revision'], idempotency_key='skip-selection',
            question_id=created['pending_question']['question_id']))
        assert created['state'] == 'COMPLETED'
        expected = None  # The first skip receives only the current recording.
    observation = created['current_observation']
    stored = run(service.store.read(user, input_id=parent))
    event = next(item['payload'] for item in stored['events'] if item['kind'] == 'OBSERVATION')
    assert event['text'] == fallback
    assert event.get('kokoro_reply') == expected
    if expected:
        assert observation['text'] == expected
    else:
        assert observation['text'].split('\n\n')[0] == fallback
        if memo in _OTHER_JOY_REPLIES:
            assert event['kokoro_comparison']['text'] == '前日の記録では強い不安、今回は喜びを選んでいましたね。'
            if memo == _CAPTURED_OTHER_JOY:
                receipt = next(item['payload'] for item in stored['events']
                               if item['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED')
                assert receipt['provider_reply_text'] == _CAPTURED_OTHER_JOY_9B
        if has_question or memo in {'今日はうれしいです。', _REPLY_ARRIVAL_JOY}:
            assert observation['text'] == fallback and 'kokoro_comparison' not in event
    restarted = EmlisThreadService(runtime_profile=Q3_PROFILE, response_profile=NATURAL_REPLY_PROFILE,
                                  kokoro_comparison_source=kokoro.build_emlis_kokoro_comparison)
    reopened = run(restarted.get(user, parent))
    assert reopened['current_observation'] == observation
    assert reopened['pending_question'] == created['pending_question'] and reopened['revision'] == created['revision']
    if previous:
        previous[0]['is_secret'] = True
    reopened = run(restarted.get(user, parent))
    assert reopened['current_observation']['text'] == fallback
    assert reopened['pending_question'] == created['pending_question'] and reopened['revision'] == created['revision']
    assert len(calls) == 1
    assert all(row['id'] not in calls[0].material_json for row in previous)


_RETURNED_TOOLS = '先生は預けた道具を返してくれたので、うれしかった。'
_RETURNED_TOOLS_9B = (
    '先生が預けていた道具を返してくださったこと、うれしかったんですね。'
    'その気持ち、Emlis もよく分かります。'
    '大切にしていたものが元通りになった安心感と、先生への感謝が混ざった喜び、とても温かい気持ちですね。'
)
_FOUND_PENCIL_CASE = '真鍋さんは探していた筆箱が見つかったので、うれしかった。'
_FOUND_PENCIL_CASE_9B = (
    '筆箱が見つかったこと、真鍋さんはうれしかったんですね。\n'
    '探していたものが手に入ったその瞬間の、中程度の喜びが伝わってきます。\n'
    'Emlis も、そんな「見つけた！」という実感が湧いて、嬉しく思います。'
)
_GROUNDED_RETURN = '先生が預けた道具を返してくれたことがうれしかったんですね。Emlisも一緒に喜んでいます。'
_OTHER_PERSON_FOUND_IT = '筆箱が見つかったこと、真鍋さんはうれしかったんですね。Emlisもうれしいです。'


@pytest.mark.parametrize(('tier', 'memo', 'action', 'provider_text', 'expected'), [
    pytest.param('free', _RETURNED_TOOLS, '', _RETURNED_TOOLS_9B, _GROUNDED_RETURN, id='recorded-free-9b'),
    pytest.param('free', _RETURNED_TOOLS, '', _GROUNDED_RETURN, _GROUNDED_RETURN, id='grounded-free'),
    pytest.param('free', _RETURNED_TOOLS, '元通りの道具を受け取って、安心した。先生に感謝した。',
                 _RETURNED_TOOLS_9B, _RETURNED_TOOLS_9B, id='written-restoration-relief-and-gratitude'),
    pytest.param(
        'plus', _FOUND_PENCIL_CASE, '', _FOUND_PENCIL_CASE_9B,
        '探していた筆箱が見つかったので、真鍋さんはうれしかったんですね。'
        'そのお話も、今回の喜びも、Emlisは大切に受け取っています。', id='recorded-plus-9b'),
    pytest.param('plus', _FOUND_PENCIL_CASE, '', _OTHER_PERSON_FOUND_IT, _OTHER_PERSON_FOUND_IT,
                 id='grounded-third-party-joy'),
    pytest.param('plus', _FOUND_PENCIL_CASE, '',
                 _OTHER_PERSON_FOUND_IT + '今回の記録には強い喜びを残していますね。',
                 _OTHER_PERSON_FOUND_IT + '今回の記録には強い喜びを残していますね。',
                 id='strength-of-the-current-record'),
])
def test_selected_joy_does_not_supply_unwritten_reasons_or_another_persons_strength(
        natural_case, qdb, tier, memo, action, provider_text, expected):
    from cocolon_meaning_experience_engine.natural_reply import NaturalReply, QWEN_9B_NATURAL_ALIAS

    user, parent, service, calls = natural_case
    details = [{'type': '喜び', 'strength': 'strong'}]
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    qdb.query('update public.emotions set memo=$2,memo_action=$3,emotions=$4,emotion_details=$5 where id=$1',
              [parent, memo, action, ['喜び'], json.dumps(details, ensure_ascii=False)])

    async def provider(material):
        calls.append(material)
        return NaturalReply(provider_text, provider.model, material.source_prefix_ref)

    provider.model = QWEN_9B_NATURAL_ALIAS
    service.natural_reply_source = provider
    service.natural_questions_enabled = False
    service.paid_question_policy = True
    created = run(service.start(user, parent))
    assert created['state'] == 'COMPLETED' and created['issued_count'] == 0
    assert created['current_observation']['text'] == expected
    restarted = EmlisThreadService(runtime_profile=Q3_PROFILE, response_profile=NATURAL_REPLY_PROFILE)
    assert run(restarted.get(user, parent))['current_observation'] == created['current_observation']
    assert len(calls) == 1


@pytest.mark.parametrize('written_reason', [False, True])
@pytest.mark.parametrize(('tier', 'period', 'comparison_text'), [
    ('plus', 'both-days', '前日の記録にも喜びがあり、今回はその記録より喜びを弱く記録していましたね。'
                  '今回と同じ日の前の記録にも喜びを残していましたね。'),
    ('plus', 'edited-during-answer', '前日の記録にも喜びがあり、今回はその記録より喜びを弱く記録していましたね。'
                             '今回と同じ日の前の記録にも喜びを残していましたね。'),
    ('premium', 'edited-during-answer', '前日の記録にも喜びがあり、今回はその記録より喜びを弱く記録していましたね。'
                                '今回と同じ日の前の記録にも喜びを残していましたね。'),
    ('plus', 'same-day', '同じ日の前の記録にも喜びを残していましたね。'),
    ('plus', 'unrelated', None),
    ('plus', 'none', None),
])
def test_two_days_of_recorded_joy_keep_the_current_reception_and_question(
        natural_case, qdb, monkeypatch, tier, period, comparison_text, written_reason):
    from cocolon_meaning_experience_engine.natural_reply import NaturalReply, QWEN_9B_NATURAL_ALIAS

    user, parent, service, calls = natural_case
    before = (datetime.now(kokoro.JST) - timedelta(days=1)).replace(hour=13, minute=0, second=0, microsecond=0)
    current = {**record(user, before, {'喜び': 'medium'}), 'id': parent}
    prior = record(user, before - timedelta(days=1), {'喜び': 'strong'})
    earlier = record(user, before - timedelta(hours=1), {'喜び': 'medium'})
    unrelated = record(user, before - timedelta(minutes=5), {'怒り': 'strong'})
    related = {'both-days': [prior, earlier], 'edited-during-answer': [prior, earlier],
               'same-day': [earlier]}.get(period, [])
    rows = [current, *related]
    if period != 'none':
        rows.append(unrelated)

    qdb.query("update public.profiles set subscription_tier=$2 where id=$1", [user, tier])
    memo = _BOOKING_JOY if written_reason else '今日はうれしいです。'
    qdb.query("update public.emotions set created_at=$2,memo=$3,memo_action='',"
              "emotions=array['喜び'],emotion_details=$4 where id=$1",
              [parent, before.astimezone(timezone.utc).replace(tzinfo=None).isoformat(),
               memo, json.dumps(current['emotion_details'], ensure_ascii=False)])

    current_only = ('発表会の会場を予約できて、うれしいですね。Emlisもうれしいです。'
                    if written_reason else _TODAY_JOY_CURRENT_ONLY)
    answer_text = '図書館から、探していた本が見つかったと連絡が来たからです。'
    answer_reply = '探していた本が見つかったと図書館から連絡が来たんですね。Emlisもうれしいです。'

    async def provider(material):
        calls.append(material)
        has_answer = bool(json.loads(material.material_json)['current_answers'])
        if has_answer and period == 'edited-during-answer':
            prior['is_secret'] = True
        text = answer_reply if has_answer else (
            current_only if written_reason or tier == 'premium' else _TODAY_JOY_9B)
        return NaturalReply(text, provider.model, material.source_prefix_ref)

    async def fetch(user_id, start, end, now, *, record_id=None, recent_limit=None,
                    current_id=None, previous_day_id=None):
        assert user_id == user and current_id == parent and now == before
        exact = {current_id, record_id, previous_day_id}
        return [row for row in rows if not row['is_secret'] and (record_id is None or row['id'] in exact)]

    provider.model = QWEN_9B_NATURAL_ALIAS
    monkeypatch.setattr(kokoro, '_fetch_live_weather_rows', fetch)
    service.natural_reply_source = provider
    service.paid_question_policy = True
    service.kokoro_comparison_source = kokoro.build_emlis_kokoro_comparison
    saved = run(service.start(user, parent))
    assert saved['state'] == ('COMPLETED' if written_reason else 'AWAITING_ANSWER')
    assert saved['issued_count'] == int(not written_reason)
    assert run(service.get(user, parent)) == saved
    if written_reason:
        follow = '発表会の会場を予約できたことがうれしいんですね。Emlisも一緒に喜んでいます。'
        expected = f'{comparison_text}\n{follow}' if comparison_text else current_only
        assert saved['current_observation']['text'] == expected
        for witness in related:
            witness['is_secret'] = True
            reopened = run(service.get(user, parent))
            assert reopened['current_observation'] == {**saved['current_observation'], 'text': current_only}
            assert reopened['pending_question'] == saved['pending_question'] and reopened['revision'] == saved['revision']
            witness['is_secret'] = False
        assert len(calls) == 1
        return
    assert saved['current_observation'] is None and not calls
    finished = run(service.answer(user, saved['thread_id'], question_id=saved['pending_question']['question_id'],
                                  expected_revision=saved['revision'], idempotency_key='reply-with-comparison',
                                  answer_text=answer_text))
    if period == 'edited-during-answer':
        # The first chart read now happens after answering. Only the earlier
        # same-day entry is still available.
        comparison_text = '同じ日の前の記録にも喜びを残していましたね。'
    expected_answer = f'{answer_reply}\n\n{comparison_text}' if comparison_text else answer_reply
    assert finished['state'] == 'COMPLETED' and finished['issued_count'] == 1
    assert finished['current_observation']['text'] == expected_answer
    assert run(service.get(user, parent)) == finished
    for witness in (row for row in related if not row['is_secret']):
        witness['is_secret'] = True
        assert run(service.get(user, parent))['current_observation']['text'] == answer_reply
        witness['is_secret'] = False
    assert len(calls) == 1


@pytest.mark.parametrize('action', ['answer', 'skip'])
def test_plus_uses_a_repeated_emotion_after_an_answer_when_the_opening_had_no_comparison(
        natural_questions, qdb, monkeypatch, action):
    user, parent, service, calls = natural_questions(tier='plus', memo='褒められたのに、嬉しくなかった。')
    before = (datetime.now(kokoro.JST) - timedelta(days=1)).replace(hour=13, minute=0, second=0, microsecond=0)
    current = {**record(user, before, {'不安': 'medium'}), 'id': parent}
    related = record(user, before - timedelta(hours=2), {'不安': 'strong'})
    unrelated = record(user, before - timedelta(minutes=10), {'怒り': 'strong'})
    qdb.query("update public.emotions set created_at=$2 where id=$1",
              [parent, before.astimezone(timezone.utc).replace(tzinfo=None).isoformat()])

    async def fetch(user_id, start, end, now, *, record_id=None, recent_limit=None, current_id=None):
        assert user_id == user and current_id == parent and end == before
        return [row for row in (current, related, unrelated)
                if not row['is_secret'] and (record_id is None or row['id'] in {parent, record_id})]

    monkeypatch.setattr(kokoro, '_fetch_live_weather_rows', fetch)
    service.paid_question_policy = True
    service.kokoro_comparison_source = kokoro.build_emlis_kokoro_comparison
    opened = run(service.start(user, parent))
    assert opened['state'] == 'AWAITING_ANSWER'
    assert opened['current_observation'] is None and not calls
    if action == 'skip':
        skipped = run(service.action(user, opened['thread_id'], action='skip',
            expected_revision=opened['revision'], idempotency_key='skip-with-older-selection',
            question_id=opened['pending_question']['question_id']))
        assert skipped['state'] == 'COMPLETED'
        assert '前の記録' not in skipped['current_observation']['text']
        assert run(service.get(user, parent)) == skipped
        return
    final = run(answer(service, user, opened, 'その時は重かった。'))
    body = 'その時は重かったのですね。'
    assert final['state'] == 'COMPLETED' and final['issued_count'] == 1
    assert final['current_observation']['text'] == (
        body + '\n\nこの日、先に書いたときにも不安があって、そのときのほうが今より強く感じていたんですね。')
    assert run(service.get(user, parent)) == final
    related['is_secret'] = True
    reopened = run(service.get(user, parent))
    assert reopened['revision'] == final['revision']
    assert reopened['current_observation'] == {**final['current_observation'], 'text': body}
    assert len(calls) == 1


@pytest.mark.parametrize('opening_question', [False, True])
@pytest.mark.parametrize('history', ['calm', 'calm-then-unrelated', 'unrelated', 'absent'])
def test_anxiety_reception_keeps_a_same_day_calm_selection_separate_from_the_written_reaction(
        natural_case, qdb, monkeypatch, history, opening_question):
    from cocolon_meaning_experience_engine.natural_reply import NaturalReply

    user, parent, service, calls = natural_case
    before = (datetime.now(kokoro.JST) - timedelta(days=1)).replace(hour=15, minute=0, second=0, microsecond=0)
    current = {**record(user, before, {'不安': 'medium'}), 'id': parent}
    calm = record(user, before - timedelta(hours=3), {'平穏': 'weak'})
    unrelated = record(user, before - timedelta(hours=1), {'怒り': 'strong'})
    rows = [current]
    if history in {'calm', 'calm-then-unrelated'}:
        rows.append(calm)
    if history in {'calm-then-unrelated', 'unrelated'}:
        rows.append(unrelated)

    qdb.query("update public.profiles set subscription_tier='plus' where id=$1", [user])
    qdb.query("update public.emotions set created_at=$2,memo='少し不安だった。',memo_action='',"
              "emotions=array['不安'],emotion_details=$3 where id=$1",
              [parent, before.astimezone(timezone.utc).replace(tzinfo=None).isoformat(),
               json.dumps(current['emotion_details'], ensure_ascii=False)])
    base = '少し不安だったんですね。聞かせてくださって、ありがとうございます。'

    async def provider(material):
        calls.append(material)
        return NaturalReply(base, provider.model, material.source_prefix_ref)

    async def fetch(user_id, start, end, now, *, record_id=None, recent_limit=None, current_id=None):
        assert user_id == user and current_id == parent and end == before
        return [row for row in rows if not row['is_secret'] and (record_id is None or row['id'] in {parent, record_id})]

    provider.model = 'self-hosted-test-9b'
    monkeypatch.setattr(kokoro, '_fetch_live_weather_rows', fetch)
    service.natural_reply_source = provider
    service.natural_questions_enabled = False
    service.paid_question_policy = opening_question
    service.kokoro_comparison_source = kokoro.build_emlis_kokoro_comparison
    saved = run(service.start(user, parent))
    assert saved['state'] == ('AWAITING_ANSWER' if opening_question else 'COMPLETED')
    assert saved['issued_count'] == int(opening_question)
    if opening_question:
        assert saved['current_observation'] is None and not calls
        assert run(service.get(user, parent)) == saved
        saved = run(service.action(user, saved['thread_id'], action='skip',
            expected_revision=saved['revision'], idempotency_key='skip-calm',
            question_id=saved['pending_question']['question_id']))
        assert saved['state'] == 'COMPLETED'
    expected = base
    if not opening_question and calm in rows:
        expected = ('同じ日の前の記録では平穏、今回は不安を選んでいましたね。\n'
                    '穏やかさも、今回「少し不安だった」と書いてくれた気持ちも、Emlisは大事に受け止めています。')
    assert saved['current_observation']['text'] == expected
    assert run(service.get(user, parent)) == saved
    calm['is_secret'] = True
    reopened = run(service.get(user, parent))
    assert reopened['current_observation'] == {**saved['current_observation'], 'text': base}
    assert reopened['pending_question'] == saved['pending_question'] and reopened['revision'] == saved['revision']
    assert len(calls) == 1


@pytest.mark.parametrize(('previous', 'current', 'hours', 'paragraph'), [
    ({'不安': 'medium'}, {'喜び': 'weak'}, 2,
     '同じ日の前の記録では不安、今回は喜びを選んでいましたね。'),
    ({'喜び': 'medium'}, {'不安': 'weak'}, 2,
     '同じ日の前の記録では喜び、今回は不安を選んでいましたね。'),
    ({'喜び': 'medium'}, {'喜び': 'medium'}, 2,
     '同じ日の前の記録にも喜びを残していましたね。'),
    ({'悲しみ': 'strong'}, {'喜び': 'medium', '平穏': 'weak'}, 24,
     '前日の記録では強い悲しみ、今回は喜びと平穏を選んでいましたね。'),
])
def test_kokoro_comparison_preserves_time_selection_and_explicit_strength(
        monkeypatch, previous, current, hours, paragraph):
    owner = str(uuid4())
    before = datetime(2026, 11, 27, 14, tzinfo=kokoro.JST)
    earlier = record(owner, before - timedelta(hours=hours), previous)
    source = record(owner, before, current)
    rows = [earlier, source, record(owner, before - timedelta(minutes=1), {'怒り': 'strong'}, secret=True),
            record(owner, before + timedelta(minutes=1), {'不安': 'strong'})]

    async def fetch(user_id, start, end, now, *, record_id=None, recent_limit=None, current_id=None):
        assert user_id == owner and end == now == before
        assert start == datetime(2026, 11, 26, tzinfo=kokoro.JST)
        assert current_id == source['id'] and recent_limit == (33 if record_id is None else None)
        return rows if record_id is None else [row for row in rows if row['id'] in {record_id, current_id}]

    monkeypatch.setattr(kokoro, '_fetch_live_weather_rows', fetch)
    comparison = run(kokoro.build_emlis_kokoro_comparison(owner, before, current_record=source,
                                                           history_start_utc=None))
    assert comparison['source_id'] == earlier['id']
    assert emlis_thread_service._kokoro_paragraph(comparison) == paragraph
    assert '怒り' not in repr(comparison)
    old_revision = comparison['revision']
    earlier['emotion_details'][0]['strength'] = 'weak' if next(iter(previous.values())) != 'weak' else 'strong'
    reread = run(kokoro.build_emlis_kokoro_comparison(owner, before, current_record=source,
                                                       history_start_utc=None, source_id=earlier['id']))
    assert reread['revision'] != old_revision


def test_kokoro_comparison_queries_one_bounded_page_and_one_exact_owner_pair(monkeypatch):
    owner = str(uuid4())
    before = datetime(2026, 11, 27, 14, tzinfo=kokoro.JST)
    current = record(owner, before, {'平穏': 'medium'})
    earlier = record(owner, before - timedelta(hours=1), {'不安': 'medium'})
    calls = []

    async def get(path, *, params, timeout):
        assert path == '/rest/v1/emotions'
        calls.append(params)
        return httpx.Response(200, json=[current, earlier])

    monkeypatch.setattr(kokoro, 'sb_get', get)
    first = run(kokoro.build_emlis_kokoro_comparison(owner, before, current_record=current,
                                                      history_start_utc=None))
    reread = run(kokoro.build_emlis_kokoro_comparison(owner, before, current_record=current,
                                                       history_start_utc=None, source_id=earlier['id']))
    assert reread == first and len(calls) == 2
    assert calls[0]['order'] == 'created_at.desc,id.desc' and calls[0]['limit'] == '33'
    assert calls[1]['id'] == f"in.({earlier['id']},{current['id']})" and calls[1]['limit'] == '2'
    assert all(p['user_id'] == f'eq.{owner}' and 'is_secret.eq.false' in p['and'] for p in calls)


@pytest.mark.parametrize('previous_match', [True, False])
def test_kokoro_first_reply_of_the_day_can_compare_a_repeated_yesterday_selection(
        natural_case, qdb, monkeypatch, previous_match):
    user, parent, service, model_calls = natural_case
    before = (datetime.now(kokoro.JST) - timedelta(days=1)).replace(hour=8, minute=0, second=0, microsecond=0)
    current = {**record(user, before, {'平穏': 'medium'}), 'id': parent}
    latest = record(user, before - timedelta(hours=10), {'不安': 'medium'})
    earlier = record(user, before - timedelta(hours=13), {'平穏' if previous_match else '怒り': 'weak'})
    rows = [earlier, latest, current]

    qdb.query("update public.profiles set subscription_tier='plus' where id=$1", [user])
    qdb.query("update public.emotions set created_at=$2 where id=$1",
              [parent, before.astimezone(timezone.utc).replace(tzinfo=None).isoformat()])

    async def fetch(user_id, start, end, now, *, record_id=None, recent_limit=None, current_id=None):
        assert user_id == user and current_id == parent and end == before
        return rows if record_id is None else [row for row in rows if row['id'] in {record_id, current_id}]

    monkeypatch.setattr(kokoro, '_fetch_live_weather_rows', fetch)
    service.natural_questions_enabled = False
    service.kokoro_comparison_source = kokoro.build_emlis_kokoro_comparison
    saved = run(service.start(user, parent))
    assert saved['state'] == 'COMPLETED' and saved['issued_count'] == 0
    expected = (
        '前日の記録にも平穏があり、今回はそのときより強く記録していましたね。'
        if previous_match else '前日の記録では不安、今回は平穏を選んでいましたね。')
    assert saved['current_observation']['text'] == f'{BODY}\n\n{expected}'
    stored = run(service.store.read(user, input_id=parent))
    observation = next(event['payload'] for event in stored['events'] if event['kind'] == 'OBSERVATION')
    source = earlier if previous_match else latest
    assert observation['kokoro_comparison']['source_id'] == source['id']
    assert observation['text'] == BODY
    assert run(service.get(user, parent)) == saved

    legacy = run(kokoro.build_emlis_kokoro_comparison(
        user, before, current_record=current, history_start_utc=None, source_id=latest['id']))
    assert legacy['source_id'] == latest['id']
    assert emlis_thread_service._kokoro_comparison_paragraph(legacy, 'emlis.kokoro.comparison.v1') == (
        'emlis.kokoro.comparison.v1', '前日の記録では不安、今回は平穏を選んでいましたね。')
    source['is_secret'] = True
    assert run(service.get(user, parent))['current_observation']['text'] == BODY
    assert len(model_calls) == 1


@pytest.mark.parametrize('crowded', [False, True])
@pytest.mark.parametrize('same_day_relation', ['weaker', 'same-strength', 'other-feeling'])
def test_kokoro_saves_repeat_across_jst_days_and_reopens_exact_evidence(
        natural_case, qdb, monkeypatch, crowded, same_day_relation):
    user, parent, service, model_calls = natural_case
    before = (datetime.now(kokoro.JST) - timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
    current = {**record(user, before, {'平穏': 'medium'}), 'id': parent}
    same_day_selections = {'weaker': {'平穏': 'weak'}, 'same-strength': {'平穏': 'medium'},
                           'other-feeling': {'悲しみ': 'weak'}}
    same_day = record(user, before - timedelta(minutes=15), same_day_selections[same_day_relation])
    previous_day = record(user, before - timedelta(hours=10), {'平穏': 'strong', '不安': 'medium'})
    unrelated = record(user, before - timedelta(minutes=1), {'喜び': 'strong'})
    secret = record(user, before - timedelta(hours=9, minutes=1), {'平穏': 'strong'}, secret=True)
    rows = [current, same_day, previous_day, secret]
    if same_day_relation != 'other-feeling':
        rows.append(unrelated)
    if crowded:
        # Both days have ordinary volumes, but their combined recent page is
        # full before the matching selection from the previous day.
        rows.extend(record(user, before - timedelta(minutes=index), {'悲しみ': 'weak'})
                    for index in range(20, 38))
        rows.extend(record(user, before - timedelta(hours=9, minutes=index), {'不安': 'weak'})
                    for index in range(1, 19))
    calls = []

    qdb.query("update public.profiles set subscription_tier='plus' where id=$1", [user])
    qdb.query("update public.emotions set created_at=$2,memo='棚にノートを戻しました。',memo_action='' where id=$1",
              [parent, before.astimezone(timezone.utc).replace(tzinfo=None).isoformat()])

    async def get(path, *, params, timeout):
        assert path == '/rest/v1/emotions' and params['user_id'] == f'eq.{user}'
        assert 'is_secret.eq.false' in params['and']
        calls.append(params)
        if 'id' in params:
            ids = params['id'].removeprefix('in.(').removesuffix(')').split(',')
            return httpx.Response(200, json=[row for row in rows if row['id'] in ids and not row['is_secret']])
        if 'created_at.gt.' in params['and']:
            return httpx.Response(200, json=[])
        visible = [row for row in rows if not row['is_secret']]
        visible.sort(key=lambda row: (row['created_at'], row['id']),
                     reverse=params['order'] == 'created_at.desc,id.desc')
        return httpx.Response(200, json=visible[:int(params['limit'])])

    monkeypatch.setattr(kokoro, 'sb_get', get)
    service.natural_questions_enabled = False
    service.kokoro_comparison_source = kokoro.build_emlis_kokoro_comparison
    created = run(service.start(user, parent))
    assert created['state'] == 'COMPLETED' and created['issued_count'] == 0
    same_day_text = {
        'weaker': '今回と同じ日の前の記録にも平穏があり、今回はそのときより強く記録していましたね。',
        'same-strength': '今回と同じ日の前の記録にも平穏を残していましたね。',
        'other-feeling': '今回と同じ日の前の記録では悲しみ、今回は平穏を選んでいましたね。',
    }[same_day_relation]
    yesterday_text = (
        '前日の記録にも平穏を残していましたね。' if same_day_relation == 'weaker' else
        '前日の記録にも平穏があり、今回はその記録より平穏を弱く記録していましたね。')
    expected = BODY + '\n\n' + yesterday_text + same_day_text
    assert created['current_observation']['text'] == expected
    stored = run(service.store.read(user, input_id=parent))
    event = next(event for event in stored['events'] if event['kind'] == 'OBSERVATION')
    observation = event['payload']
    assert observation['text'] == BODY
    receipt = observation['kokoro_comparison']
    assert receipt['source_id'] == same_day['id'] and receipt['previous_day_id'] == previous_day['id']
    assert [params['limit'] for params in calls if 'id' not in params] == (
        ['33', '1000', '1000'] if crowded else ['33'])

    restarted = EmlisThreadService(runtime_profile=Q3_PROFILE, response_profile=NATURAL_REPLY_PROFILE,
                                  kokoro_comparison_source=kokoro.build_emlis_kokoro_comparison)
    rows.append(record(user, before - timedelta(hours=9, minutes=10), {'平穏': 'weak'}))
    assert run(restarted.get(user, parent))['current_observation'] == created['current_observation']
    assert set(calls[-1]['id'].removeprefix('in.(').removesuffix(')').split(',')) == {
        parent, same_day['id'], previous_day['id']}
    assert calls[-1]['limit'] == '3'
    if same_day_relation == 'same-strength':
        assert receipt['version'] == 'emlis.kokoro.comparison.v9'
        read_history = restarted.store.read_history

        async def read_one_year_later(*args, **kwargs):
            snapshot = await read_history(*args, **kwargs)
            snapshot['now'] = (before + timedelta(days=366)).isoformat()
            return snapshot

        monkeypatch.setattr(restarted.store, 'read_history', read_one_year_later)
        reopened = run(restarted.get(user, parent))
        assert not reopened['can_write'] and reopened['current_observation'] == created['current_observation']
        legacy_receipt = {**receipt, 'version': 'emlis.kokoro.comparison.v4',
                          'text': '前日の記録にも平穏を残していましたね。' + same_day_text}
        qdb.query("update public.emlis_thread_events set payload=jsonb_set(payload,'{kokoro_comparison}',$2::jsonb) "
                  "where id=$1", [event['id'], json.dumps(legacy_receipt, ensure_ascii=False)])
        legacy = run(restarted.get(user, parent))
        assert legacy['current_observation']['text'] == f"{BODY}\n\n{legacy_receipt['text']}"
        assert legacy['revision'] == created['revision']
        qdb.query("update public.emlis_thread_events set payload=jsonb_set(payload,'{kokoro_comparison}',$2::jsonb) "
                  "where id=$1", [event['id'], json.dumps(receipt, ensure_ascii=False)])
    previous_day['is_secret'] = True
    assert run(restarted.get(user, parent))['current_observation']['text'] == BODY
    previous_day['is_secret'] = False
    previous_day['emotion_details'][0]['strength'] = 'weak'
    assert run(restarted.get(user, parent))['current_observation']['text'] == BODY
    assert len(model_calls) == 1 and previous_day['id'] not in model_calls[0].material_json


@pytest.mark.parametrize('yesterday_also_joy', [False, True])
def test_kokoro_keeps_independent_previous_day_selections_and_saved_v4(
        natural_case, qdb, monkeypatch, yesterday_also_joy):
    user, parent, service, model_calls = natural_case
    before = (datetime.now(kokoro.JST) - timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
    current_feelings = {'喜び': 'medium', '平穏': 'medium'}
    same_day_feelings = {'喜び': 'medium', '悲しみ': 'weak'}
    previous_day_feelings = {'平穏': 'strong', '怒り': 'weak'}
    if yesterday_also_joy:
        previous_day_feelings['喜び'] = 'medium'
    current = {**record(user, before, current_feelings), 'id': parent}
    same_day = record(user, before - timedelta(minutes=15), same_day_feelings)
    previous_day = record(user, before - timedelta(hours=10), previous_day_feelings)
    rows = (previous_day, same_day, current)

    qdb.query("update public.profiles set subscription_tier='plus' where id=$1", [user])
    qdb.query("update public.emotions set created_at=$2,memo='棚にノートを戻しました。',memo_action='',"
              "emotions=$3,emotion_details=$4 where id=$1",
              [parent, before.astimezone(timezone.utc).replace(tzinfo=None).isoformat(),
               list(current_feelings), json.dumps(current['emotion_details'], ensure_ascii=False)])

    async def fetch(user_id, start, end, now, *, record_id=None, recent_limit=None, current_id=None,
                    previous_day_id=None):
        assert user_id == user and current_id == parent
        if record_id is not None:
            assert (record_id, previous_day_id) == (same_day['id'], previous_day['id'])
        return [row for row in rows if not row['is_secret']]

    monkeypatch.setattr(kokoro, '_fetch_live_weather_rows', fetch)
    service.natural_questions_enabled = False
    service.kokoro_comparison_source = kokoro.build_emlis_kokoro_comparison
    created = run(service.start(user, parent))
    same_day_text = '今回と同じ日の前の記録では喜びと悲しみ、今回は喜びと平穏を選んでいましたね。'
    yesterday = '喜びと平穏' if yesterday_also_joy else '平穏'
    assert created['current_observation']['text'] == (
        f'{BODY}\n\n前日の記録にも{yesterday}があり、今回はその記録より平穏を弱く記録していましたね。'
        f'{same_day_text}')
    saved = run(service.store.read(user, input_id=parent))
    observation = next(event for event in saved['events'] if event['kind'] == 'OBSERVATION')
    receipt = observation['payload']['kokoro_comparison']
    assert observation['payload']['text'] == BODY
    assert receipt['version'] == 'emlis.kokoro.comparison.v8'

    restarted = EmlisThreadService(runtime_profile=Q3_PROFILE, response_profile=NATURAL_REPLY_PROFILE,
                                  kokoro_comparison_source=kokoro.build_emlis_kokoro_comparison)
    assert run(restarted.get(user, parent))['current_observation'] == created['current_observation']
    same_day['emotion_details'][0]['strength'] = 'weak'
    assert run(restarted.get(user, parent))['current_observation']['text'] == BODY
    same_day['emotion_details'][0]['strength'] = 'medium'
    v5_text = f'前日の記録にも{yesterday}を残していましたね。{same_day_text}'
    v5_receipt = {**receipt, 'version': 'emlis.kokoro.comparison.v5', 'text': v5_text}
    qdb.query("update public.emlis_thread_events set payload=jsonb_set(payload,'{kokoro_comparison}',$2::jsonb) "
              "where id=$1", [observation['id'], json.dumps(v5_receipt, ensure_ascii=False)])
    assert run(restarted.get(user, parent))['current_observation']['text'] == f'{BODY}\n\n{v5_text}'
    if yesterday_also_joy:
        # A receipt saved before the change listed only the three-record overlap.
        version = 'emlis.kokoro.comparison.v4'
        evidence = [version, user, (parent, current['created_at'], current_feelings),
                    (same_day['id'], same_day['created_at'], same_day_feelings),
                    (previous_day['id'], previous_day['created_at'], previous_day_feelings)]
        revision = hashlib.sha256(json.dumps(evidence, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        old_text = '前日の記録にも喜びを残していましたね。' + same_day_text
        old_receipt = {**receipt, 'version': version, 'revision': revision, 'text': old_text}
        qdb.query("update public.emlis_thread_events set payload=jsonb_set(payload,'{kokoro_comparison}',$2::jsonb) "
                  "where id=$1", [observation['id'], json.dumps(old_receipt, ensure_ascii=False)])
        assert run(restarted.get(user, parent))['current_observation']['text'] == f'{BODY}\n\n{old_text}'
    previous_day['is_secret'] = True
    assert run(restarted.get(user, parent))['current_observation']['text'] == BODY
    assert len(model_calls) == 1 and previous_day['id'] not in model_calls[0].material_json


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize(('memo', 'action'), [
    (None, '鍵を棚に戻した。'), ('赤い鉛筆を箱に戻した。', ''), ('黄いろい紙を箱に入れた。', ''),
    ('友人から手紙が届きました。返事をすることにしました。', '返事を書いて投函した。'),
])
def test_kokoro_initial_stores_base_and_read_filters_only_the_optional_paragraph(
        natural_case, qdb, monkeypatch, tier, memo, action):
    user, parent, service, model_calls = natural_case
    other = str(uuid4())
    before = (datetime.now(kokoro.JST) - timedelta(days=1)).replace(hour=13, minute=0, second=0, microsecond=0)
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    qdb.query('update public.emotions set created_at=$2,memo=$3,memo_action=$4 where id=$1',
              [parent, before.astimezone(timezone.utc).replace(tzinfo=None).isoformat(), memo, action])
    qdb.query('insert into auth.users values ($1)', [other])
    qdb.query("insert into public.profiles values ($1,'plus')", [other])
    eligible = record(user, before - timedelta(hours=1), {'不安': 'strong'})
    anchor = {**record(user, before, {'平穏': 'medium'}), 'id': parent}
    rows = [anchor, eligible]
    reads = []

    async def fetch(user_id, start, end, now, *, record_id=None, recent_limit=None, current_id=None):
        assert user_id == user and end == before
        assert current_id == parent
        reads.append(record_id)
        return rows if record_id is None else [row for row in rows if row['id'] in {record_id, current_id}]

    monkeypatch.setattr(kokoro, '_fetch_live_weather_rows', fetch)
    service.natural_questions_enabled = False
    service.kokoro_comparison_source = kokoro.build_emlis_kokoro_comparison
    created = run(service.start(user, parent))
    assert created['state'] == 'COMPLETED' and created['issued_count'] == 0
    assert len(model_calls) == 1 and 'kokoro' not in model_calls[0].material_json
    stored = run(service.store.read(user, input_id=parent))
    obs = next(e['payload'] for e in stored['events'] if e['kind'] == 'OBSERVATION')
    received = next(e['payload']['reply'] for e in stored['events'] if e['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED')
    assert obs['text'] == obs['artifact']['text'] == received['text'] == BODY
    comparison = obs.get('kokoro_comparison')
    assert bool(comparison) == (tier != 'free')
    if comparison:
        assert set(comparison) == {'text', 'version', 'source_id', 'revision'}
        assert comparison['source_id'] == eligible['id']
        assert created['current_observation']['text'] == f"{BODY}\n\n{comparison['text']}"
    else:
        assert not reads and created['current_observation']['text'] == BODY

    adapter = _piece_adapter(user, service, monkeypatch)
    ref = run(adapter.resolve_original_source_ref('Bearer synthetic', parent))
    assert ref['emlis_observation_result_identity'] == created['current_observation']['event_id']
    assert eligible['id'] not in json.dumps(ref)

    async def require_owner(auth):
        if auth == 'Bearer synthetic':
            return user
        if auth == 'Bearer other':
            return other
        raise HTTPException(401, 'unauthenticated')

    monkeypatch.setattr(api_emlis_thread, 'read_enabled', lambda: True)
    monkeypatch.setattr(api_emlis_thread, '_require_user_id', require_owner)
    restarted = EmlisThreadService(runtime_profile=Q3_PROFILE, response_profile=NATURAL_REPLY_PROFILE,
                                  kokoro_comparison_source=kokoro.build_emlis_kokoro_comparison)
    app = FastAPI()
    api_emlis_thread.register_emlis_thread_routes(app, service=restarted)
    path = f'/emlis/threads/by-input/{parent}'
    headers = {'Authorization': 'Bearer synthetic'}
    with TestClient(app) as client:
        assert client.get(path).status_code == 401
        assert client.get(path, headers={'Authorization': 'Bearer other'}).status_code == 404
        response = client.get(path, headers=headers)
        assert response.status_code == 200 and response.headers['Cache-Control'] == 'private, no-store'
        dto = response.json()
        assert dto == {**created, 'can_write': False, 'can_correct': False}
        assert 'kokoro_comparison' not in response.text and eligible['id'] not in response.text
        rows.append(record(user, before - timedelta(minutes=2), {'喜び': 'medium'}))
        assert client.get(path, headers=headers).json() == dto
        eligible['is_secret'] = True
        stale = client.get(path, headers=headers).json()
        assert stale['current_observation']['event_id'] == dto['current_observation']['event_id']
        assert stale['current_observation']['text'] == stale['timeline'][0]['text'] == BODY
        assert stale['body_state'] == dto['body_state'] == 'FINAL'
        eligible['is_secret'] = False
        assert client.get(path, headers=headers).json() == dto
        anchor['is_secret'] = True
        assert client.get(path, headers=headers).json()['current_observation']['text'] == BODY
        anchor['is_secret'] = False
        if tier != 'free':
            qdb.query("update public.profiles set subscription_tier='free' where id=$1", [user])
            free = client.get(path, headers=headers).json()
            assert BODY in free['current_observation']['text']
            assert comparison['text'] not in json.dumps(free, ensure_ascii=False)
    assert len(model_calls) == 1


@pytest.mark.parametrize(('earlier', 'selected', 'hours', 'legacy', 'version', 'paragraph'), [
    ({'平穏': 'weak'}, {'平穏': 'medium'}, 1, False, 'v2',
     '同じ日の前の記録にも平穏があり、今回はそのときより強く記録していましたね。'),
    ({'平穏': 'strong'}, {'平穏': 'medium'}, 24, False, 'v2',
     '前日の記録にも平穏があり、今回はそのときより弱く記録していましたね。'),
    ({'平穏': None}, {'平穏': 'medium'}, 1, False, 'v1',
     '同じ日の前の記録では強い悲しみ、今回は平穏を選んでいましたね。'),
    ({'平穏': 'weak'}, {'平穏': 'medium'}, 1, True, 'v1',
     '同じ日の前の記録にも平穏を残していましたね。'),
    ({'喜び': 'strong', '平穏': 'weak'}, {'喜び': 'weak', '平穏': 'medium'}, 1, False, 'v3',
     '同じ日の前の記録にも喜びと平穏があり、今回はそのときより喜びを弱く、平穏を強く記録していましたね。'),
    ({'不安': 'medium', '平穏': 'strong'}, {'平穏': 'weak'}, 24, False, 'v3',
     '前日の記録では不安と強い平穏、今回は平穏を選んでいましたね。そのときより平穏を弱く記録しています。'),
    ({'平穏': 'weak'}, {'喜び': 'medium', '平穏': 'medium'}, 1, False, 'v3',
     '同じ日の前の記録では平穏、今回は喜びと平穏を選んでいましたね。そのときより平穏を強く記録しています。'),
    ({'喜び': 'medium'}, {'悲しみ': 'strong'}, 24, False, 'v6',
     '前日の記録では喜び、今回は強い悲しみを選んでいましたね。'),
    ({'喜び': 'medium'}, {'悲しみ': 'strong'}, 24, True, 'v1',
     '前日の記録では喜び、今回は悲しみを選んでいましたね。'),
    ({'不安': 'strong'}, {'喜び': 'strong', '平穏': 'weak'}, 1, False, 'v6',
     '同じ日の前の記録では強い不安、今回は強い喜びと平穏を選んでいましたね。'),
    ({'平穏': None, '喜び': 'medium'}, {'喜び': 'medium', '平穏': 'strong'}, 1, False, 'v6',
     '同じ日の前の記録では喜び、今回は喜びと強い平穏を選んでいましたね。'),
    ({'喜び': 'strong', '平穏': 'weak'}, {'喜び': 'weak', '平穏': 'medium'}, 1, True, 'v1',
     '同じ日の前の記録にも喜びと平穏を残していましたね。'),
])
def test_kokoro_distinguishes_two_strengths_without_rewriting_saved_paragraph(
        natural_case, qdb, monkeypatch, earlier, selected, hours, legacy, version, paragraph):
    user, parent, service, model_calls = natural_case
    before = (datetime.now(kokoro.JST) - timedelta(days=1)).replace(hour=15, minute=0, second=0, microsecond=0)
    qdb.query("update public.profiles set subscription_tier='plus' where id=$1", [user])
    previous = record(user, before - timedelta(hours=hours), earlier)
    current = {**record(user, before, selected), 'id': parent}
    qdb.query("update public.emotions set created_at=$2,memo='水槽の台に布を敷きました。',memo_action='',"
              "emotions=$3,emotion_details=$4 where id=$1",
              [parent, before.astimezone(timezone.utc).replace(tzinfo=None).isoformat(),
               list(selected), json.dumps(current['emotion_details'], ensure_ascii=False)])
    rows = [previous, current]
    if hours == 1 and earlier.keys() & selected.keys():
        rows.append(record(user, before - timedelta(minutes=2), {'悲しみ': 'strong'}))
    if earlier == {'平穏': None}:
        previous.update(emotion_details=None, emotions=['平穏'])
        reference = rows[-1]
    else:
        reference = previous

    async def fetch(user_id, start, end, now, *, record_id=None, recent_limit=None, current_id=None):
        assert user_id == user and current_id == parent and end == before
        return rows if record_id is None else [row for row in rows if row['id'] in {record_id, current_id}]

    monkeypatch.setattr(kokoro, '_fetch_live_weather_rows', fetch)
    service.natural_questions_enabled = False
    service.kokoro_comparison_source = kokoro.build_emlis_kokoro_comparison
    with monkeypatch.context() as before_deploy:
        if legacy:
            before_deploy.setattr(emlis_thread_service, '_kokoro_strength_paragraph', lambda comparison: None,
                                raising=False)
            before_deploy.setattr(emlis_thread_service, '_kokoro_mixed_strength_paragraph', lambda *args, **kwargs: None,
                                raising=False)
            previous_paragraph = emlis_thread_service._kokoro_paragraph
            before_deploy.setattr(emlis_thread_service, '_kokoro_paragraph',
                                  lambda comparison, **_: previous_paragraph(comparison))
        created = run(service.start(user, parent))

    assert created['current_observation']['text'] == f'{BODY}\n\n{paragraph}'
    saved = run(service.store.read(user, input_id=parent))
    observation = next(event['payload'] for event in saved['events'] if event['kind'] == 'OBSERVATION')
    assert observation['text'] == BODY
    assert observation['kokoro_comparison']['version'] == f'emlis.kokoro.comparison.{version}'
    assert observation['kokoro_comparison']['source_id'] == reference['id']
    assert run(service.get(user, parent)) == created
    restarted = EmlisThreadService(runtime_profile=Q3_PROFILE, response_profile=NATURAL_REPLY_PROFILE,
                                  kokoro_comparison_source=kokoro.build_emlis_kokoro_comparison)
    assert run(restarted.get(user, parent))['current_observation'] == created['current_observation']
    reference['is_secret'] = True
    assert run(restarted.get(user, parent))['current_observation']['text'] == BODY
    assert len(model_calls) == 1 and 'kokoro' not in model_calls[0].material_json


@pytest.mark.parametrize(('yesterday_feelings', 'earlier_strength', 'legacy_version', 'legacy_prefix'), [
    (None, 'weak', 'v3', ''),
    ({'喜び': 'medium'}, 'weak', 'v4', '前日の記録にも喜びを残していましたね。'),
    ({'悲しみ': 'medium'}, 'strong', 'v5', '前日の記録にも悲しみを残していましたね。'),
    ({'喜び': 'medium', '悲しみ': 'medium'}, 'strong', 'v8',
     '前日の記録にも喜びと悲しみがあり、今回はその記録より悲しみを強く記録していましたね。'),
])
def test_kokoro_keeps_new_strength_with_other_comparisons(
        natural_case, qdb, monkeypatch, yesterday_feelings, earlier_strength, legacy_version, legacy_prefix):
    user, parent, service, model_calls = natural_case
    before = (datetime.now(kokoro.JST) - timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
    selected = {'喜び': 'strong', '悲しみ': 'strong'}
    current = {**record(user, before, selected), 'id': parent}
    earlier = record(user, before - timedelta(minutes=15), {'喜び': earlier_strength})
    yesterday = (record(user, before - timedelta(hours=10), yesterday_feelings)
                 if yesterday_feelings else None)
    rows = [earlier, current]
    if yesterday:
        rows.insert(0, yesterday)

    qdb.query("update public.profiles set subscription_tier='plus' where id=$1", [user])
    qdb.query("update public.emotions set created_at=$2,memo='棚にノートを戻しました。',memo_action='',"
              "emotions=$3,emotion_details=$4 where id=$1",
              [parent, before.astimezone(timezone.utc).replace(tzinfo=None).isoformat(),
               list(selected), json.dumps(current['emotion_details'], ensure_ascii=False)])

    async def fetch(user_id, start, end, now, *, record_id=None, recent_limit=None, current_id=None,
                    previous_day_id=None):
        assert user_id == user and current_id == parent and end == before
        ids = {record_id, current_id, previous_day_id}
        return [row for row in rows if not row['is_secret'] and (record_id is None or row['id'] in ids)]

    monkeypatch.setattr(kokoro, '_fetch_live_weather_rows', fetch)
    service.natural_questions_enabled = False
    service.kokoro_comparison_source = kokoro.build_emlis_kokoro_comparison
    created = run(service.start(user, parent))
    period = '今回と同じ日の前の記録' if yesterday else '同じ日の前の記録'
    earlier_label = '喜び' if earlier_strength == 'weak' else '強い喜び'
    change = 'そのときより喜びを強く記録しています。' if earlier_strength == 'weak' else ''
    legacy_paragraph = f'{legacy_prefix}{period}では{earlier_label}、今回は喜びと悲しみを選んでいましたね。{change}'
    paragraph = legacy_paragraph.replace('今回は喜びと悲しみ', '今回は喜びと強い悲しみ')
    version = 'v7'
    if yesterday_feelings == {'悲しみ': 'medium'}:
        paragraph = paragraph.replace(
            legacy_prefix, '前日の記録にも悲しみがあり、今回はその記録より悲しみを強く記録していましたね。')
        version = 'v8'
    elif legacy_version == 'v8':
        legacy_paragraph = paragraph
        paragraph = paragraph.replace('その記録より悲しみを', 'その記録より喜びを強く、悲しみを')
        version = 'v9'
    assert created['current_observation']['text'] == f'{BODY}\n\n{paragraph}'

    stored = run(service.store.read(user, input_id=parent))
    observation = next(event for event in stored['events'] if event['kind'] == 'OBSERVATION')
    receipt = observation['payload']['kokoro_comparison']
    assert receipt['version'] == f'emlis.kokoro.comparison.{version}'
    assert receipt['source_id'] == earlier['id']
    assert receipt.get('previous_day_id') == (yesterday['id'] if yesterday else None)
    restarted = EmlisThreadService(runtime_profile=Q3_PROFILE, response_profile=NATURAL_REPLY_PROFILE,
                                  kokoro_comparison_source=kokoro.build_emlis_kokoro_comparison)
    assert run(restarted.get(user, parent))['current_observation'] == created['current_observation']
    changed = yesterday or earlier
    changed['is_secret'] = True
    assert run(restarted.get(user, parent))['current_observation']['text'] == BODY
    changed['is_secret'] = False

    legacy_receipt = {**receipt, 'version': f'emlis.kokoro.comparison.{legacy_version}', 'text': legacy_paragraph}
    qdb.query("update public.emlis_thread_events set payload=jsonb_set(payload,'{kokoro_comparison}',$2::jsonb) "
              "where id=$1", [observation['id'], json.dumps(legacy_receipt, ensure_ascii=False)])
    assert run(restarted.get(user, parent))['current_observation']['text'] == f'{BODY}\n\n{legacy_paragraph}'
    assert len(model_calls) == 1


def test_kokoro_timeout_finishes_the_normal_reply(natural_case, qdb, monkeypatch):
    user, parent, service, model_calls = natural_case
    qdb.query("update public.profiles set subscription_tier='plus' where id=$1", [user])
    qdb.query("update public.emotions set memo=null,memo_action='鍵を棚に戻した。' where id=$1", [parent])
    monkeypatch.setattr(emlis_thread_service, '_KOKORO_READ_TIMEOUT', 0.01)

    async def slow_source(*args, **kwargs):
        await asyncio.sleep(10)
        raise AssertionError('the optional read must be cancelled')

    service.natural_questions_enabled = False
    service.kokoro_comparison_source = slow_source
    result = run(service.start(user, parent))
    assert result['state'] == 'COMPLETED' and result['current_observation']['text'] == BODY
    assert run(service.get(user, parent)) == result
    assert len(model_calls) == 1


def test_kokoro_correction_binds_only_base_even_if_chart_changes_between_reads(natural_case, qdb, monkeypatch):
    user, parent, service, model_calls = natural_case
    qdb.query("update public.profiles set subscription_tier='plus' where id=$1", [user])
    qdb.query("update public.emotions set memo=null,memo_action='鍵を棚に戻した。' where id=$1", [parent])
    source_id = str(uuid4())
    compared = {'version': 'emlis.kokoro.comparison.v1', 'revision': 'a' * 64, 'source_id': source_id,
                'same_day': True, 'previous': {'不安': 'medium'}, 'current': {'平穏': 'medium'}}
    available_reads = None

    async def source(*args, **kwargs):
        return compared if available_reads is None else next(available_reads)

    service.natural_questions_enabled = False
    service.kokoro_comparison_source = source
    dto = run(service.start(user, parent))
    assert dto['can_correct'] and dto['current_observation']['text'].startswith(BODY + '\n\n')

    async def require_owner(_auth):
        return user

    monkeypatch.setattr(api_emlis_thread, 'read_enabled', lambda: True)
    monkeypatch.setattr(api_emlis_thread, 'writes_enabled', lambda: True)
    monkeypatch.setattr(api_emlis_thread, '_require_user_id', require_owner)
    app = FastAPI()
    api_emlis_thread.register_emlis_thread_routes(app, service=service)
    path = f"/emlis/threads/{dto['thread_id']}/corrections"
    fields = {'target_event_id': dto['current_observation']['event_id'], 'expected_revision': dto['revision'],
              'explanation': '違います。'}
    with TestClient(app) as client:
        rejected = client.post(path, json={**fields, 'idempotency_key': 'chart-as-source',
                                          'target_text': emlis_thread_service._kokoro_paragraph(compared)})
        assert rejected.status_code == 422
        assert rejected.json()['detail'] == 'correction_target_must_be_unique_excerpt'
        # The optional clause disappears between the first DTO and the
        # correction's saved-base recheck. The base excerpt still binds.
        available_reads = iter((compared, None))
        saved = client.post(path, json={**fields, 'idempotency_key': 'correct-base', 'target_text': BODY})
        assert saved.status_code == 200, saved.text
    correction = next(item for item in saved.json()['timeline'] if item['kind'] == 'CORRECTION')
    assert correction['target_text'] == BODY
    assert saved.json()['correction_target']['text'] == BODY
    assert source_id not in saved.text and len(model_calls) == 1
