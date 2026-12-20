"""Consultation roles, attributed speech and wishes on the initial observation."""
import json

import pytest

from cocolon_meaning_experience_engine.observation_action_context import receive_action_context
from test_emlis_combined_answer_reception import _replay
from test_emlis_concern_and_decision_follow import _input
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import insert_past
from test_emlis_q2_application import run


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_consultation_sides_survive_reread(natural_questions, qdb, monkeypatch, tier):
    for memo, action, mood, level, draft, expected in [
        ('私は、姉がただ話を聞いてほしいのかなと思った。私自身は自分の考えを伝えたかった。',
         '姉から留学について相談された。私は口を挟まずに話を聞いた。', '不安', 'strong',
         'お姉さんはただ話を聞いてほしかったのですね。あなたの意見を聞けて安心されたようですね。',
         ('お姉さんから留学について相談', '「ただ話を聞いてほしいのかな」と思った', 'ご自身の考えを伝えたい',
          '口を挟まずに話を聞いた', '強い不安')),
        ('私はただ話を聞いてほしかった。弟は「一緒に解決策を考えたい」と言った。',
         '私は弟に転職について相談した。弟は具体的な提案をした。', '悲しみ', 'medium',
         'あなたが解決策を考え、弟さんは話を聞いてほしかったのですね。二人で向き合う時間になりましたね。',
         ('転職について相談', '弟さんは「一緒に解決策を考えたい」と話し、具体的な提案をした',
          'ただ話を聞いてほしかったというご自身の思い', '悲しい気持ち')),
        ('妹は「アドバイスはいらない。ただ話を聞いてほしい」と言った。私は自分の意見を伝えたかった。',
         '妹から引っ越しについて相談された。私は意見を言わずに話を聞いた。', '不安', 'weak',
         '妹さんにアドバイスを求められ、妹さんの希望を優先したのですね。',
         ('妹さんから引っ越しについて相談', '「アドバイスはいらない。ただ話を聞いてほしい」と言われた',
          'ご自身の意見を伝えたい', '意見を言わずに話を聞いた', '少し不安')),
    ]:
        user, key = _input(natural_questions, qdb, tier, memo, action, ['人間関係'], mood, level)
        calls = []
        owner = _replay(monkeypatch, draft, calls)
        result = run(owner.start(user, key))
        assert result['state'] == 'COMPLETED'
        text = result['current_observation']['text']
        assert 'Emlis' in text and all(word in text for word in expected), text
        assert not any(word in text for word in ('安心', '向き合う', '優先', '求められ', '弱々しい'))
        assert run(owner.get(user, key)) == result and len(calls) == 1
        original = run(owner.store.read(user, input_id=key))['original']
        assert original['memo'] == memo and original['memo_action'] == action


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_past_action_and_current_plan_are_separate(natural_questions, qdb, monkeypatch, tier):
    memo = '私は、同僚が解決策を求めていないのかなと思った。'
    scene = '同僚からチームの役割について相談された。'
    action = scene + '私はまず話を聞くことにした。'
    user, key = _input(natural_questions, qdb, tier, memo, action, ['仕事'], '不安', 'medium')
    row = insert_past(qdb, user, '私は、同僚が助言を求めていないのかなと思った。')
    assert 'code' not in qdb.query(
        "update public.emotions set memo_action=$2,emotions=array['不安'],emotion_details=$3 where id=$1",
        [row, scene + '私は意見を言わずに話を聞いた。', json.dumps([dict(type='不安', strength='weak')])])
    calls = []
    owner = _replay(monkeypatch, '前も今も同僚に言われて話を聞いたのですね。気遣いが伝わりました。', calls)
    result = run(owner.start(user, key))
    text = result['current_observation']['text']
    assert '「解決策を求めていないのかな」と思った' in text and 'まず話を聞くことにした' in text
    assert '不安' in text and '言われて' not in text and '気遣い' not in text
    assert ('以前は意見を言わずに話を聞き、今回は' in text) == (tier != 'free')
    assert len(calls[0]['records']) == (1 if tier == 'free' else 2)
    assert run(owner.get(user, key)) == result and len(calls) == 1


def test_only_the_matched_participants_and_complete_statements_are_used():
    action = '友人から復職について相談を受けました。僕は最後まで話を聴くことにしました。'
    memo = '僕は自分の意見を言いたかった。僕は友人が助言を望んでいないのかもと感じました。'
    current = dict(memo=memo, memo_action=action, category=['仕事'], emotions=['不安'],
                   emotion_details=[dict(type='不安', strength='weak')], created_at='2026-12-15T12:00:00Z')
    draft = 'ご友人は助言を望んでいませんね。'
    text = receive_action_context(current, draft, [])
    assert '「助言を望んでいないのかも」と感じた' in text and '最後まで話を聴くことにした' in text
    assert receive_action_context(current, text, []) is None
    for other in [
        dict(current, memo=memo.replace('友人が', '弟が')),
        dict(current, memo=memo + 'というのは誤解です。'),
        dict(current, memo='友人はただ話を聞いてほしいのかなと思った。'),
        dict(current, memo='友人は「ただ話を聞いてほしい」と言わなかった。'),
        dict(current, memo='祖母は「ただ話を聞いてほしい」と言った。'),
        dict(current, memo_action=action.replace('僕は', '妹は')),
        dict(current, memo_action=action.replace('しました。', 'しましたか？')),
        dict(current, emotions=['自己理解']),
        dict(current, emotion_details=[]),
        dict(current, memo='私はただ話を聞いてほしかった。弟は「一緒に解決策を考えたい」と言った。',
             memo_action='私は弟に家計について相談した。姉は具体的な提案をした。'),
    ]:
        assert receive_action_context(other, draft, []) is None
    prior = dict(current, memo_action='友人から復職について相談された。私は助言を控えた。',
                 created_at='2026-12-14T12:00:00Z')
    for record in [dict(original=prior, answers=[{}]), dict(original=prior, interpretation_corrections=[{}]),
                   dict(original=dict(prior, category=['趣味'])),
                   dict(original=dict(prior, memo_action=prior['memo_action'].replace('復職', '転職'))),
                   dict(original=dict(prior, memo_action=prior['memo_action'].replace('友人', '母'))),
                   dict(original=dict(prior, created_at=current['created_at']))]:
        assert receive_action_context(current, draft, [record]) == text


def test_reported_fear_is_not_the_writers_own_emotion():
    record = dict(memo='先輩は「とても不安だ」と話しました。私は自分の意見を伝えたかった。',
                  memo_action='先輩から異動について相談を受けました。私は最後まで話を聞きました。',
                  category=['仕事'], emotions=['悲しみ', '平穏'],
                  emotion_details=[dict(type='悲しみ', strength='weak'), dict(type='平穏', strength='medium')])
    text = receive_action_context(record, 'とても不安で、先輩も悲しくなったのですね。', [])
    assert text.count('不安') == 1 and '「とても不安だ」' in text
    assert 'ご自身の少し悲しい気持ちも、穏やかな気持ちも' in text
    assert '最後まで話を聞いた' in text and '自分の意見を伝えたのですね' not in text
