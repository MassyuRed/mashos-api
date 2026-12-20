"""The visit has ended. The writer's present feeling and the next plan are separate."""
import json

import pytest

from cocolon_meaning_experience_engine.observation_voice import receive_visit
from test_emlis_combined_answer_reception import _replay
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import insert_past
from test_emlis_q2_application import run


DRAFT = '会えるのが楽しみで、次の約束も決まったのですね。寂しさはすっかり消えたのですね。'
CASES = [
    ('free', '今日、久しぶりに妹に会えて嬉しかった。駅で別れた今は寂しい。', '妹を駅まで送った。', '生活',
     'strong', 'weak', [('明日は妹に会えるのが楽しみ。', '', 'strong', None)],
     ('久しぶりに妹さんに会えて', 'とてもうれしかった', '駅で別れた今は、少し寂しい', '妹さんを駅まで送った')),
    ('plus', '今日、父と一緒に昼食を食べられてうれしかった。父が帰った今は寂しいです。',
     '父から「また一緒に食べよう」と連絡が来た。', '生活', 'medium', 'strong',
     [('明日は父と一緒に昼食を食べるのが楽しみ。', '', 'strong', None),
      ('明日は母と一緒に昼食を食べるのが楽しみ。', '', 'weak', None)],
     ('お父さんと一緒に昼食を', 'とても楽しみ', '食べられて', 'うれしかった', 'お父さんが帰った今は、とても寂しい',
      'お父さんから「また一緒に食べよう」')),
    ('premium', '今日は友人と喫茶店で話せて嬉しかった。でも、家に帰った今は寂しい。',
     'また会いたいけれど、次の約束はまだしていない。', '人間関係', 'strong', 'medium',
     [('明日は友人と喫茶店で話せるのが楽しみ。', '', 'medium', None),
      ('明日は友人と図書館で話せるのが楽しみ。', '', 'strong', None)],
     ('ご友人と喫茶店で', '楽しみに', '話せて', 'とてもうれしかった', '家に帰った今は、寂しい',
      'また会いたい', '次の約束はまだしていない')),
]


def _set_context(db, key, action, category, joy, sad, day):
    details = [dict(type='喜び', strength=joy)]
    if sad:
        details.insert(0, dict(type='悲しみ', strength=sad))
    assert 'code' not in db.query(
        'update public.emotions set memo_action=$2, category=$3, emotions=$4, emotion_details=$5, created_at=$6 where id=$1',
        [key, action, [category], [d['type'] for d in details], json.dumps(details), day])


@pytest.mark.parametrize('tier,memo,action,category,joy,sad,past,expected', CASES)
def test_visit_saved_and_reread(natural_questions, qdb, monkeypatch, tier, memo, action,
                                category, joy, sad, past, expected):
    user, key, _, _ = natural_questions(tier=tier, memo=memo)
    _set_context(qdb, key, action, category, joy, sad, '2026-12-20T04:10:00Z')
    for i, (old_memo, old_action, before, other) in enumerate(past):
        old = insert_past(qdb, user, old_memo)
        _set_context(qdb, old, old_action, category, before, other, f'2026-12-19T14:5{i}:00Z')
    calls = []
    owner = _replay(monkeypatch, DRAFT, calls)
    dto = run(owner.start(user, key))
    assert dto['state'] == 'COMPLETED' and run(owner.get(user, key)) == dto
    assert len(calls) == 1 and len(calls[0]['records']) == (1 if tier == 'free' else len(past) + 1)
    text = dto['current_observation']['text']
    assert all(s in text for s in (*expected, 'Emlis')), text
    assert not any(s in text for s in ('次の約束も決ま', '消えた', 'お母さん', '図書館', '寂しかった'))
    assert ('楽しみ' in text) == (tier != 'free')
    saved = run(owner.store.read(user, input_id=key))['original']
    assert (saved['memo'], saved['memo_action'], saved['category']) == (memo, action, [category])


def _today(action='', memo='今日は友人と喫茶店で話せてうれしかった。家に帰った今もさみしい。'):
    return dict(created_at='2026-12-20T04:10:00Z', category=['人間関係'], memo=memo, memo_action=action,
                emotions=['喜び', '悲しみ'],
                emotion_details=[dict(type='悲しみ', strength='strong'), dict(type='喜び', strength='weak')])


def _expectation():
    return dict(input_id='planned', original=dict(
        created_at='2026-12-19T14:59:00Z', category=['人間関係'], memo='明日は友人と喫茶店で話すのが楽しみ。',
        memo_action='', emotions=['喜び'], emotion_details=[dict(type='喜び', strength='strong')]))


def test_earlier_visit_is_bound_to_the_person_activity_location_category_and_jst_day():
    current, earlier = _today(), _expectation()
    plain = receive_visit(current, DRAFT, [])
    assert '今日はご友人と喫茶店で話せて、少しうれしかった' in plain and '家に帰った今も、とてもさみしい' in plain
    assert '前の記録' not in plain and '楽しみ' not in plain
    linked = receive_visit(current, DRAFT, [earlier])
    assert '前の記録では、ご友人と喫茶店で話すのをとても楽しみに' in linked
    assert '少しうれしかった' in linked and '家に帰った今も、とてもさみしい' in linked
    assert receive_visit(current, linked, [earlier]) is None
    assert receive_visit(current, DRAFT, [earlier, earlier]) == plain
    for changed in [
        dict(memo='明日は父と喫茶店で話すのが楽しみ。'), dict(memo='明日は友人と喫茶店で会うのが楽しみ。'),
        dict(memo='明日は友人と公園で話すのが楽しみ。'), dict(memo='明後日は友人と喫茶店で話すのが楽しみ。'),
        dict(category=['仕事']), dict(created_at='2026-12-19T15:01:00Z'), dict(emotions=['平穏']),
    ]:
        other = dict(original=dict(earlier['original'], **changed))
        assert receive_visit(current, DRAFT, [other]) == plain
        assert receive_visit(current, DRAFT, [other, earlier]) == linked
    for field in ('answers', 'interpretation_corrections', 'user_frame_feedback'):
        assert receive_visit(current, DRAFT, [dict(earlier, **{field: [{}]})]) == plain


def test_comparison_date_requires_two_matching_sources_and_calendar_days():
    current, earlier = _today(), _expectation()
    text = receive_visit(current, DRAFT, [earlier])
    comparison = dict(source_id='planned', previous={'喜び': 'strong'}, current={'悲しみ': 'strong', '喜び': 'weak'},
                      same_day=False)
    dated = receive_visit(current, text, [earlier], comparison=comparison)
    assert dated == text.replace('前の記録', '前日の記録')
    for change in [dict(same_day=True), dict(source_id='another'), dict(previous={'喜び': 'weak'}),
                   dict(current={'悲しみ': 'weak', '喜び': 'strong'})]:
        assert receive_visit(current, text, [earlier], comparison=dict(comparison, **change)) is None


@pytest.mark.parametrize('thought', [
    '昨日、友人と公園で散歩できてうれしかったです。今はさびしいです。',
    '今はさびしいけれど、昨日は友人と公園で散歩できて嬉しかった。',
    '昨日は友人と公園で散歩できてうれしかったけど、今はさびしい。',
])
def test_past_joy_and_present_loneliness_in_either_order(thought):
    text = receive_visit(_today(memo=thought), DRAFT, [])
    assert '昨日はご友人と公園で散歩できて、少しうれしかった' in text
    assert '今は、とてもさびしい' in text and 'さびしかった' not in text and 'Emlis' in text


@pytest.mark.parametrize('action,expected,excluded', [
    ('友人から「また会いたい」とメールが届いた。', 'ご友人から「また会いたい」というメール', 'また会える日'),
    ('友人に「また会いたい」とメールを送りました。', 'ご友人に「また会いたい」とメールを送った', '届いた'),
    ('友人をバス停まで送りました。', 'ご友人をバス停まで送った', '駅まで'),
    ('また話したいですが、次に会う日はまだ決まっていません。', 'ご友人とまた話せる日', '次に会う日が決まった'),
    ('また一緒に過ごしたいけど、次の約束はまだしていない。', 'ご友人とまた一緒に過ごせる日', '約束をした'),
    ('また一緒に食べたいけど、次の予定はまだ決まっていない。', 'ご友人とまた一緒に食べられる日', '約束をした'),
])
def test_invitation_direction_and_tentative_plans(action, expected, excluded):
    text = receive_visit(_today(action), DRAFT, [])
    assert expected in text and excluded not in text
    assert 'とてもさみしい' in text and '消え' not in text and '約束も決ま' not in text
    if 'まだ' in action:
        assert 'まだ' in text


@pytest.mark.parametrize('action', [
    '友人から「また会おう」とメールを送った。', '友人に「また会おう」と連絡が来た。', '妹に「また会おう」と連絡を送った。',
    '友人を駅まで送る予定。', '妹を家まで送った。', '友人はまた会いたいと言っていた。',
    'また会いたいけど、次の約束はまだしていないと思ったらもう約束していた。', '友人を駅まで送ったと母が言っていた。',
    '友人に「もう会わない」と伝えた。', '友人と次の約束をした。', '会っていない。', '弟が友人を駅まで送った。',
])
def test_ambiguous_or_different_deeds_are_never_given_to_the_visitor(action):
    assert receive_visit(_today(action), DRAFT, []) is None


@pytest.mark.parametrize('changed', [
    dict(memo='母は友人と喫茶店で話せてうれしかった。今は寂しい。'),
    dict(memo='今日は友人と喫茶店で話せて嬉しかった。母が帰った今は寂しい。'),
    dict(memo='友人と話せてうれしかった。でも今は寂しくない。'),
    dict(memo='今は寂しいけど、友人と話せて嬉しかったと兄が言っていた。'),
    dict(memo='「友人と話せてうれしかった。今は寂しい」と言われた。'),
    dict(memo='友人と話せてうれしかった。別れた今は寂しいかもしれない。'),
    dict(emotions=['喜び']), dict(emotion_details=[None, {}]), dict(emotion_details=[]),
])
def test_only_explicit_complete_first_person_feelings(changed):
    assert receive_visit(dict(_today(), **changed), DRAFT, []) is None
