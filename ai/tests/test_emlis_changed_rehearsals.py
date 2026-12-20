"""A change to a rehearsal is not a change to the performance or proof it happened."""
import pytest

from cocolon_meaning_experience_engine.observation_action_context import receive_action_context
from cocolon_meaning_experience_engine.observation_voice import separate_concern
from test_emlis_combined_answer_reception import _replay
from test_emlis_concern_and_decision_follow import _input
from test_emlis_mixed_preparations import _details, _set_context
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import insert_past
from test_emlis_q2_application import run


DRAFT = '本番が延期されて時間に余裕ができ、安心したのですね。練習を終えて、自信もついたのですね。'
CASES = [
    ('free', '明日の講演が楽しみ。でも、人前でうまく話せるか不安。',
     '先輩との原稿の読み合わせは今日から明日に延期になった。', '仕事', 'strong', 'weak',
     [('明後日の講演が楽しみ。でも、人前でうまく話せるか不安。', '資料を読んだ。', 'weak', 'strong')],
     ('明日の講演がとても楽しみ', '人前でうまく話せるか、少し不安', '先輩との原稿の読み合わせは今日から明日に延期になった')),
    ('plus', '明日午後3時の試合が楽しみですが、ルールを間違えないか心配です。',
     'チーム練習は明日の朝から今日の夕方に早まりました。', '趣味', 'medium', 'strong',
     [('明後日の15:00の試合が楽しみ。でも、ルールを間違えないか心配。', '競技規則を見直した。', 'strong', 'weak'),
      ('明後日の夕方の試合が楽しみ。でも、ルールを間違えないか心配。', '試合の流れを調べた。', 'weak', 'strong')],
     ('明日午後3時の試合が楽しみ', 'ルールを間違えないか、とても心配', 'チーム練習は明日の朝から今日の夕方に早まった',
      '競技規則を見直した', '楽しみな気持ちは小さく、心配は大きく')),
    ('premium', '明日の発表会が楽しみだけど、演奏中に間違えないか不安。',
     '今日のリハーサルは中止になった。家でギターを練習したい。', '趣味', 'strong', 'medium',
     [('明後日の発表会が楽しみ。でも、演奏中に間違えないか不安。', '歌詞を確認した。', 'weak', 'strong'),
      ('明日の発表会が楽しみ。でも、演奏中に間違えないか不安。', '楽譜を見直した。', 'strong', 'weak')],
     ('明日の発表会がとても楽しみ', '演奏中に間違えないか、不安', '今日のリハーサルは中止になった',
      '家でギターを練習したい', '歌詞を確認した', '楽しみな気持ちは大きく、不安は小さく')),
]


@pytest.mark.parametrize('tier,memo,action,category,joy,worry,past,expected', CASES)
def test_changed_rehearsal_on_save_and_reread(natural_questions, qdb, monkeypatch, tier, memo, action,
                                              category, joy, worry, past, expected):
    user, key, _, _ = natural_questions(tier=tier, memo=memo)
    _set_context(qdb, key, action, category, joy, worry, '2026-12-19T15:10:00Z')
    for i, (old_memo, old_action, earlier_joy, earlier_worry) in enumerate(past):
        old = insert_past(qdb, user, old_memo)
        _set_context(qdb, old, old_action, category, earlier_joy, earlier_worry, f'2026-12-19T14:5{i}:00Z')
    calls = []
    owner = _replay(monkeypatch, DRAFT, calls)
    dto = run(owner.start(user, key))
    assert dto['state'] == 'COMPLETED' and run(owner.get(user, key)) == dto
    assert len(calls) == 1 and len(calls[0]['records']) == (1 if tier == 'free' else len(past) + 1)
    text = dto['current_observation']['text']
    assert all(s in text for s in (*expected, 'Emlis')), text
    assert not any(s in text for s in ('本番が延期', '資料を読んだ', '試合の流れ', '楽譜', '練習したと',
                                       '練習を終え', '自信', '余裕', '安心した'))
    saved = run(owner.store.read(user, input_id=key))['original']
    assert (saved['memo'], saved['memo_action']) == (memo, action)


@pytest.mark.parametrize('tier,memo,action,level,expected', [
    ('free', '妹は明日の演奏会を楽しみにしている。私は途中で間違えないか心配。', '今日の音合わせは中止になった。',
     'strong', ('妹さんは明日の演奏会を楽しみにしていて', 'ご自身は途中で間違えないか、とても心配', '今日の音合わせは中止')),
    ('plus', '私は人前でうまく話せるか不安。母は明日のスピーチが楽しみ。', '同僚との原稿の読み合わせは延期になりました。',
     'weak', ('お母さんは明日のスピーチが楽しみ', 'ご自身は人前でうまく話せるか、少し不安', '同僚の方との原稿の読み合わせは延期')),
    ('premium', '弟は明日の試合が楽しみだと言っていた。僕はルールを間違えないか心配。',
     '先輩から「チーム練習は中止になった」と連絡が来た。', 'strong',
     ('弟さんは明日の試合が楽しみだと話していて', 'ご自身はルールを間違えないか、とても心配', '先輩から「チーム練習は中止になった」と')),
])
def test_others_anticipation_is_not_the_authors_worry(natural_questions, qdb, monkeypatch, tier,
                                                       memo, action, level, expected):
    user, key = _input(natural_questions, qdb, tier, memo, action, ['人間関係'], '不安', level)
    calls = []
    owner = _replay(monkeypatch, 'ご自身が楽しみで、相手は心配なのですね。延期が原因で不安になったのでしょう。', calls)
    dto = run(owner.start(user, key))
    assert dto['state'] == 'COMPLETED' and run(owner.get(user, key)) == dto
    text = dto['current_observation']['text']
    assert all(s in text for s in (*expected, 'Emlis')), text
    assert not any(s in text for s in ('ご自身が楽しみ', '相手は心配', '原因', 'ご自身も楽しみ'))
    assert len(calls) == 1


def _record(action, memo='明日の講演が楽しみ。でも、人前でうまく話せるか不安。'):
    return dict(memo=memo, memo_action=action, category=['仕事'], emotions=['不安', '喜び'],
                emotion_details=_details('strong', 'weak'), created_at='2026-12-19T15:10:00Z')


@pytest.mark.parametrize('action,expected', [
    ('友達との台本の読み合わせは今日から明日に延期されました。', 'お友達との台本の読み合わせは今日から明日に延期された'),
    ('今日の練習は中止になりました。', '今日の練習は中止になった'),
    ('明日の発表練習は今日に前倒しされた。', '明日の発表練習は今日に前倒しされた'),
    ('後輩から「リハーサルは明日に延期になった」と連絡が来た。', '後輩から「リハーサルは明日に延期になった」という連絡'),
    ('原稿の読み合わせは今日の午後３時から今日の16:30に延びた。', '今日の午後３時から今日の16:30に延びた'),
    ('練習が中止になった。自宅で原稿を確認したいです。', '「自宅で原稿を確認したいです」'),
])
def test_status_partner_and_modality_are_preserved(action, expected):
    entry = _record(action)
    text = receive_action_context(entry, DRAFT, [])
    assert expected in text and '明日の講演がとても楽しみ' in text and '少し不安' in text
    assert not any(w in text for w in ('本番が延期', '練習を終え', '余裕', '自信', '確認したと'))
    assert receive_action_context(entry, text, []) is None


@pytest.mark.parametrize('action', [
    '妹は読み合わせを延期したい。', '読み合わせが延期されるかもしれない。', '原稿の読み合わせが延期になったらいいのに。',
    '読み合わせは延期になったわけではない。', '明日の発表練習は今日に延期になった。', '読み合わせは今日から明日に前倒しされた。',
    'リハーサルは今日から明日に中止になった。', '練習は明日から明日に延期になった。', '今日の練習は今日から明日に変わった。',
    '原稿の読み合わせは今日の15:00から今日の午後3時に変わった。', '練習は今日25時から明日に延期された。',
    '今日の練習が中止になった。でも予定通り行った。', '読み合わせが中止になった。先輩が原稿を確認したい。',
    '練習が中止になった。ギターを練習したい。', 'チーム練習は今日から明日に延期された。', '上司から「原稿の読み合わせを中止にしたい」と連絡が来た。',
    '練習は今日の14時から今日の9時に延期された。', '原稿の読み合わせが明後日の午前12時に早まった。',
])
def test_ambiguous_report_actor_material_or_time_does_not_assert_a_change(action):
    assert receive_action_context(_record(action), DRAFT, []) is None


@pytest.mark.parametrize('topic', ['妹がうまく話せるか', '別の面接でうまく話せるか', '上司の前でうまく話せるか'])
def test_a_rehearsal_alone_does_not_attach_the_concern_to_the_same_person_or_event(topic):
    current = _record('練習は中止になった。', f'明日の講演が楽しみ。でも、{topic}不安。')
    assert receive_action_context(current, DRAFT, []) is None


def test_a_previous_rehearsal_change_stays_in_that_record():
    current = _record('原稿を見直した。')
    prior = dict(_record('今日の練習は中止になった。'), created_at='2026-12-19T15:01:00Z',
                 emotion_details=_details('weak', 'strong'))
    same = dict(original=prior)
    result = receive_action_context(current, DRAFT, [same])
    assert '以前「今日の練習は中止になった」と書かれたとき' in result
    assert '原稿を見直した' in result and '楽しみな気持ちは大きく、不安は小さく' in result
    assert '講演が中止' not in result and '練習した' not in result
    for field in ('answers', 'interpretation_corrections', 'user_frame_feedback'):
        assert receive_action_context(current, DRAFT, [dict(same, **{field: [{}]})]) is None


def test_a_prior_notice_carries_its_sender_when_the_latest_entry_has_a_different_partner():
    current = _record('同僚との原稿の読み合わせは中止になった。')
    earlier = dict(_record('先輩から「今日の練習は延期になった」と連絡が来た。'),
                   created_at='2026-12-19T15:03:00Z', emotion_details=_details('medium', 'strong'))
    text = receive_action_context(current, DRAFT, [dict(original=earlier)])
    assert '以前、先輩から「今日の練習は延期になった」という連絡が届いたと書かれたとき' in text
    assert '同僚の方との原稿の読み合わせは中止になった' in text
    assert text.count('「') == text.count('」') == 1
    assert '楽しみな気持ちは大きく、不安は小さく' in text


@pytest.mark.parametrize('action', [
    '妹がリハーサルを中止にしたいらしい。', '練習が中止になった。ピアノを練習したい。',
    '先輩から「練習が中止かもしれない」と連絡が来た。', 'チーム練習が延期になった。',
    'リハーサルが中止になったと聞いたが、間違いだった。', '演奏会が中止になった。',
])
def test_two_speakers_do_not_establish_an_unnamed_wisher_or_cause(action):
    record = dict(memo='妹は明日の演奏会を楽しみにしています。私は演奏中に間違えないか心配です。',
                  memo_action=action, emotions=['不安'], emotion_details=[dict(type='不安', strength='strong')])
    assert separate_concern(record, DRAFT) is None
