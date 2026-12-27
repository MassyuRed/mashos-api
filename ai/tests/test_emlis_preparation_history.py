"""Compare the event the writer meant and preserve who asked a quoted question."""
from itertools import permutations

import pytest

from cocolon_meaning_experience_engine.natural_reply import _has_unbound_question_marker
from cocolon_meaning_experience_engine.observation_action_context import (
    receive_action_context, recover_quoted_invitation,
)
from test_emlis_combined_answer_reception import _replay
from test_emlis_mixed_preparations import _details, _set_context
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import insert_past
from test_emlis_q2_application import answer, run
from test_emlis_two_preparations import consent  # noqa: F401


def _presentation(time, action, joy, worry, day='明後日'):
    return dict(memo=f'{day}の発表が楽しみだけど、うまく話せるか不安。', memo_action=action,
                created_at=time, category=['仕事'], emotions=['不安', '喜び'], emotion_details=_details(joy, worry))


NOW = _presentation('2026-12-14T15:10:00Z', 'スライドを確認しました。', 'strong', 'medium', '明日')
OLDER = _presentation('2026-12-14T09:30:00Z', '台本を読んだ。', 'weak', 'strong')
LAST = _presentation('2026-12-14T14:59:59Z', '発表の原稿を読み直しました。', 'medium', 'weak')
OTHER = _presentation('2026-12-14T15:00:01Z', '資料をまとめた。', 'strong', 'strong')
DRAFT = '練習のおかげで、不安が少し弱まったのですね。'


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_same_calendar_event_with_several_related_records(tier, natural_questions, qdb, monkeypatch, consent):
    user, key, _, _ = natural_questions(tier=tier, memo=NOW['memo'])
    consent(user)
    for current in (NOW, LAST, OTHER, OLDER):
        row = key if current is NOW else insert_past(qdb, user, current['memo'])
        _set_context(qdb, row, current['memo_action'], '仕事',
                     current['emotion_details'][1]['strength'], current['emotion_details'][0]['strength'],
                     current['created_at'])
    calls = []
    owner = _replay(monkeypatch, DRAFT, calls)
    dto = run(owner.start(user, key))
    assert dto == run(owner.get(user, key)) and dto['state'] == 'COMPLETED'
    assert len(calls) == 1
    text = dto['current_observation']['text']
    assert all(word in text for word in ('明日の発表がとても楽しみ', 'うまく話せるか、不安', 'スライドを確認した', 'Emlis'))
    assert not any(word in text for word in ('弱まった', '台本', '資料を', 'おかげ', '明後日'))
    if tier == 'free':
        assert len(calls[0]['records']) == 1 and '原稿' not in text
    else:
        assert len(calls[0]['records']) >= 3
        assert '原稿を読み直したときと比べると、どちらの気持ちも大きく' in text


def test_previous_entry_is_not_chosen_by_rank_or_when_ambiguous():
    for rows in permutations((OTHER, OLDER, LAST)):
        result = receive_action_context(NOW, DRAFT, [dict(original=row) for row in rows])
        assert '発表の原稿を読み直したとき' in result and '台本' not in result
    for another in (dict(original=dict(OLDER, created_at=LAST['created_at'])),
                    dict(original=OLDER, answers=[{}]), dict(original=LAST, interpretation_corrections=[{}]),
                    dict(original=OLDER, user_frame_feedback=[{}]), dict(original=NOW),
                    dict(original=dict(OTHER, memo='明日の発表は中止になった。'))):
        assert receive_action_context(NOW, DRAFT, [dict(original=LAST), another]) is None


@pytest.mark.parametrize('action', ['先輩が原稿を読みました。', '発表の原稿を読みませんでした。',
                                    '原稿を確認しようと思いました。', '練習したと聞きました。'])
def test_other_speakers_and_intentions_are_not_my_preparation(action):
    assert receive_action_context(dict(NOW, memo_action=action), DRAFT, []) is None


def test_only_a_verbatim_attributed_invitation_recovers(natural_questions, qdb, monkeypatch, consent):
    memo = '来週の仕事も任せてもらえるのか不安。'
    message = '先輩から「明日話せる？」とメッセージが来た。'
    user, key, _, _ = natural_questions(tier='free', memo=memo)
    consent(user)
    qdb.query("""update public.emotions set memo_action=$2, emotions=array['不安'],
              emotion_details='[{"type":"不安","strength":"strong"}]' where id=$1""", [key, message])
    calls = []
    owner = _replay(monkeypatch, '明日、先輩から「話せる？」とメッセージが来たのは期待の表れですね。', calls)
    dto = run(owner.start(user, key))
    assert dto == run(owner.get(user, key)) and dto['state'] == 'COMPLETED' and dto['issued_count'] == 0
    text = dto['current_observation']['text']
    assert '先輩から「明日話せる？」というメッセージが届いた' in text
    assert '来週の仕事も任せてもらえるのか、とても不安' in text and '期待' not in text
    assert not _has_unbound_question_marker(text, calls[0])
    assert _has_unbound_question_marker(text + 'どんな話ですか？', calls[0])
    assert _has_unbound_question_marker(text.replace('明日話せる', '今話せる'), calls[0])
    source = run(owner.store.read(user, input_id=key))['original']
    for action in ('先輩に「明日話せる？」と送った。', '先輩から「いつまで？」と返信が来た。', message + '本当は違った。'):
        assert recover_quoted_invitation(dict(source, memo_action=action)) is None


def test_answered_listening_is_the_writers_interpretation(natural_questions, qdb, monkeypatch, consent):
    user, key, _, _ = natural_questions(tier='plus', memo='同僚から仕事の相談をされたけど、アドバイスはせずに話を聞いた。')
    consent(user)
    qdb.query("""update public.emotions set category=array['人間関係'], emotions=array['不安'],
              emotion_details='[{"type":"不安","strength":"medium"}]' where id=$1""", [key])
    owner = _replay(monkeypatch, '相手は共感を求めていたのですね。', [])
    dto = run(owner.start(user, key))
    dto = run(answer(owner, user, dto, '話を聞いてほしいのかなと思いました。', 'answer-1'))
    assert dto == run(owner.get(user, key)) and dto['issued_count'] == 1 and dto['state'] == 'COMPLETED'
    text = dto['current_observation']['text']
    assert '相手が話を聞いてほしいのかなと思った' in text and '今回の不安' in text and '共感' not in text
