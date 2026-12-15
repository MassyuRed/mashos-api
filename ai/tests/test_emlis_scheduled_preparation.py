"""Compare the same scheduled event, without inferring a change of plans or confidence."""
import json
from datetime import datetime

import pytest

from cocolon_meaning_experience_engine.observation_action_context import receive_action_context, _same_occasion
from test_emlis_combined_answer_reception import _replay
from test_emlis_mixed_preparations import _details, _set_context
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import insert_past
from test_emlis_q2_application import run


@pytest.mark.parametrize('now,earlier,same', [
    ('明日の15時からの', '明後日の午後3時の', True),
    ('明日午後３時半の', '明後日の１５時３０分の', True),
    ('明日の午前9時からの', '明後日９時の', True),
    ('明日の午前の', '明後日午前の', True),
    ('明日の夜の', '明後日の夜の', True),
    ('明日朝の', '明後日の午前の', False),
    ('明日午後の', '明後日の午後3時の', False),
    ('明日の午前の', '明後日の午後の', False),
    ('明日の3時の', '明後日の午後3時の', False),
    ('明日の15時半の', '明後日の15時の', False),
    ('明日の１５時の', '明後日午後３時１分の', False),
    ('明日の午前の', '明後日の', False),
    ('明日の夜の', '明日の夜の', False),
    ('明日の午後12時の', '明後日の午後12時の', False),
    ('明日の25時の', '明後日の25時の', False),
    ('明日の9時65分の', '明後日の9時65分の', False),
])
def test_compare_times_across_jst_midnight(now, earlier, same):
    after = datetime.fromisoformat('2026-12-15T15:00:00Z')
    before = datetime.fromisoformat('2026-12-15T14:59:59Z')
    assert _same_occasion(now + '発表', earlier + '発表', after, before) is same
    assert not _same_occasion(now + '発表', earlier + '発表会', after, before)


@pytest.mark.parametrize('tier,when,old,other,event,topic,action,first,unrelated,category', [
    ('plus', '明日午後', '明後日の午後', '明後日の午前', '発表', 'うまく話せるか心配',
     'スライドを見直した', '発表の原稿を読んだ', '台本を確認した', '仕事'),
    ('premium', '明日の15時から', '明後日の午後3時', '明後日の11時', '演奏会', '途中で間違えないか不安',
     '曲順を確認した', '楽譜を見直した', '課題曲を練習した', '趣味'),
])
def test_timed_entry_compares_only_matching_preparation(natural_questions, qdb, monkeypatch,
        tier, when, old, other, event, topic, action, first, unrelated, category):
    def thought(time):
        return f'{time}の{event}が楽しみ。でも、{topic}。'

    user, key, _, _ = natural_questions(tier=tier, memo=thought(when))
    _set_context(qdb, key, action + '。', category, 'medium', 'strong', '2026-12-15T02:00:00Z')
    for time, did, joy, worry, hour in ((old, first, 'strong', 'weak', '02'), (other, unrelated, 'weak', 'strong', '09')):
        past = insert_past(qdb, user, thought(time))
        _set_context(qdb, past, did + '。', category, joy, worry, f'2026-12-14T{hour}:00:00Z')
    calls = []
    owner = _replay(monkeypatch, '時間が変わるたびに準備を重ねて、自信につながったのですね。', calls)
    result = run(owner.start(user, key))
    assert result['state'] == 'COMPLETED' and result == run(owner.get(user, key))
    assert len(calls) == 1 and len(calls[0]['records']) == 3
    text = result['current_observation']['text']
    assert all(t in text for t in (when, event, first, action, '楽しみな気持ちは小さく', '大きく', 'Emlis'))
    assert not any(t in text for t in ('時間が変わ', '自信', other, unrelated, '明後日'))


def test_clock_change_is_not_a_change_in_feelings():
    current = dict(memo='明日の朝の試合が楽しみだけど、ルールを間違えないか心配。', memo_action='試合のルールを確認した。',
                   category=['趣味'], emotions=['不安', '喜び'], emotion_details=_details('weak', 'strong'),
                   created_at='2026-12-15T02:00:00Z')
    old = dict(current, memo=current['memo'].replace('明日の朝', '明後日の夜'), memo_action='試合のルールを調べた。',
               created_at='2026-12-14T06:00:00Z', emotion_details=_details('strong', 'weak'))
    draft = '明日の朝の試合が少し楽しみで、ルールを間違えないか、とても心配なのですね。試合のルールを確認したことで、夜より不安が強まったとEmlisは感じます。'
    text = receive_action_context(current, draft, [dict(original=old)])
    assert '明日の朝の試合が少し楽しみ' in text and 'とても心配' in text
    assert not any(t in text for t in ('夜', '強まった', '調べた', '前より'))
    assert receive_action_context(current, draft, [dict(original=old, answers=[{}])]) is None


@pytest.mark.parametrize('action', ['今日は原稿を読み直せなかった。', '台本を確認できなかった。', '発表の原稿を読めなかった。'])
def test_incomplete_preparation_does_not_explain_the_feeling(natural_questions, qdb, monkeypatch, action):
    user, key, _, _ = natural_questions(tier='free', memo='明日の午後の発表は楽しみだけど、うまく話せるか不安。')
    _set_context(qdb, key, action, '仕事', 'weak', 'strong', '2026-12-15T02:00:00Z')
    owner = _replay(monkeypatch, '準備ができたことはとても前向きです。', [])
    result = run(owner.start(user, key))
    assert result == run(owner.get(user, key)) and result['issued_count'] == 0
    text = result['current_observation']['text']
    assert action[:-1] in text and '少し楽しみ' in text and 'とても不安' in text
    assert '前向き' not in text and '準備ができた' not in text
    original = run(owner.store.read(user, input_id=key))['original']
    for wrong in ('姉が原稿を読み直せなかった。', '原稿を確認できなかったらどうしよう。', '面接の資料を読めなかった。'):
        assert receive_action_context(dict(original, memo_action=wrong), 'とても前向きです。', []) is None


def test_supportive_message_is_not_assumed_to_have_helped(natural_questions, qdb, monkeypatch):
    user, key, _, _ = natural_questions(tier='free', memo='明日の午前の面接でうまく答えられるか不安。')
    message = '先輩から「頑張ってね」とメッセージが届いた。'
    qdb.query("update public.emotions set memo_action=$2, emotions=array['不安'], emotion_details=$3 where id=$1",
              [key, message, json.dumps([dict(type='不安', strength='strong')])])
    owner = _replay(monkeypatch, 'その言葉が心の支えになりましたね。', [])
    result = run(owner.start(user, key))
    assert result == run(owner.get(user, key))
    text = result['current_observation']['text']
    assert '先輩から「頑張ってね」' in text and '午前の面接でうまく答えられるか、とても不安' in text
    assert '心の支え' not in text and 'Emlis' in text
