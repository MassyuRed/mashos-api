"""An outing that did not happen and a separate, welcome interaction."""
import json

import pytest

from cocolon_meaning_experience_engine.observation_voice import receive_visit
from test_emlis_combined_answer_reception import _replay
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import insert_past
from test_emlis_q2_application import run


DRAFT = '一緒に出かけられてよかったですね。次の約束も決まって、寂しさが消えたのですね。'
CASES = [
    ('free', '今日、弟と映画館に行けなくて残念だった。でも、弟と電話で話せてうれしかった。',
     '弟から「今度一緒に行こう」とメッセージが届いた。', '生活', 'strong', 'weak',
     [('明日は弟と映画館に行くのが楽しみ。', '', 'strong', None)],
     ('弟さんと映画館に行けなくて', '少し残念だった', '電話で話せて', 'とてもうれしかった',
      '弟さんから「今度一緒に行こう」')),
    ('plus', '今日は母と水族館に行く予定が延期になって悲しかった。母とビデオ通話ができて嬉しかった。',
     '次に行く日はまだ決まっていない。', '生活', 'medium', 'strong',
     [('明日は母と水族館に行くのが楽しみ。', '', 'strong', None),
      ('明日は父と水族館に行くのが楽しみ。', '', 'weak', None)],
     ('お母さんと水族館に', 'とても楽しみ', '延期になって', 'とても悲しかった', 'ビデオ通話ができて',
      'うれしかった', '次に行く日はまだ決まっていない')),
    ('premium', '今日は友人と美術館に行くのを見送って残念だった。でも、友人と駅で会えて嬉しかった。',
     'また一緒に行きたいけれど、次の約束はまだしていない。', '人間関係', 'strong', 'medium',
     [('明日は友人と美術館に行けるのが楽しみ。', '', 'medium', None),
      ('明日は友人と博物館に行くのが楽しみ。', '', 'strong', None)],
     ('ご友人と美術館に', '楽しみに', '見送って', '残念だった', '駅で会えて', 'とてもうれしかった',
      'また一緒に行きたい', '次の約束はまだしていない')),
]


def _set_context(db, key, action, category, joy, sad, day):
    details = [dict(type='喜び', strength=joy)]
    if sad:
        details.insert(0, dict(type='悲しみ', strength=sad))
    assert 'code' not in db.query(
        'update public.emotions set memo_action=$2, category=$3, emotions=$4, emotion_details=$5, created_at=$6 where id=$1',
        [key, action, [category], [d['type'] for d in details], json.dumps(details), day])


@pytest.mark.parametrize('tier,memo,action,category,joy,sad,past,expected', CASES)
def test_missed_outing_saved_and_reread(natural_questions, qdb, monkeypatch, tier, memo, action,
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
    assert not any(s in text for s in ('次の約束も決ま', '消えた', 'お父さん', '博物館', '出かけられて', '行けてよかった'))
    assert ('楽しみ' in text) == (tier != 'free')
    saved = run(owner.store.read(user, input_id=key))['original']
    assert (saved['memo'], saved['memo_action'], saved['category']) == (memo, action, [category])


def _record(memo=CASES[0][1], action=''):
    return dict(memo=memo, memo_action=action, category=['生活'], created_at='2026-12-19T15:30:00Z',
                emotions=['喜び', '悲しみ'], emotion_details=[
                    dict(type='悲しみ', strength='weak'), dict(type='喜び', strength='strong')])


@pytest.mark.parametrize('missed,met,who', [
    ('昨日は妹と遊園地に行く予定が中止になって残念でした', '兄と電話で話せて嬉しかった', 'お兄さんと電話で話せて'),
    ('今日は父と公園に行けなかったのが悲しかった', '母と駅で会えてうれしかった', 'お母さんと駅で会えて'),
    ('今日は姉と図書館に行くのをやめて寂しかった', '姉と家で話せて嬉しかった', 'お姉さんと家で話せて'),
    ('今日は娘と花火大会に行く予定が延期になって悲しかった', '娘と電話ができてうれしかった', '娘さんと電話ができて'),
])
def test_different_people_and_both_clause_orders(missed, met, who):
    for memo in (missed + '。でも、' + met, met + 'けれど、' + missed):
        entry = _record(memo)
        text = receive_visit(entry, DRAFT, [])
        assert who + '、とてもうれしかった' in text and '少し' in text and 'Emlis' in text
        assert '出かけられて' not in text and '約束' not in text
        assert receive_visit(entry, text, []) is None


@pytest.mark.parametrize('action,expected', [
    ('弟に「また行こう」とメールを送った。', '弟さんに「また行こう」とメールを送った'),
    ('弟から「今度一緒に行こうね」と連絡が来た。', '弟さんから「今度一緒に行こうね」という連絡'),
    ('行く日はまだ決まっていません。', '行く日はまだ決まっていない'),
    ('今度は一緒に行きたいですが、次の予定はまだ決まっていません。', '今度は一緒に行きたいけれど、次の予定はまだ決まっていない'),
])
def test_message_direction_or_unresolved_hope_is_not_an_appointment(action, expected):
    text = receive_visit(_record(action=action), DRAFT, [])
    assert expected in text and '次の約束も決ま' not in text and '行けなかったから' not in text


@pytest.mark.parametrize('action', [
    '妹から「今度一緒に行こう」と連絡が来た。', '弟に「今度一緒に行こう」とメッセージが届いた。',
    '弟から「今度一緒に行こう」とメールを送った。', '弟はまた行きたいと言っていた。', '行く日が決まった。',
    '次の約束はまだしていないと思ったが、もうしていた。', '今度は一緒に行きたいとは思わない。',
    '弟を駅まで送った。', '友人と違う映画館に行った。', '予定の延期は取り消された。',
])
def test_no_inferred_sender_correction_or_decision(action):
    assert receive_visit(_record(action=action), DRAFT, []) is None


@pytest.mark.parametrize('change', [
    '今日、弟と映画館に行けた', '今日、弟と映画館に行けないかもしれなくて',
    '父は今日、弟と映画館に行けなくて', '今日、弟と映画館に行かなかったから', '今日、弟を駅で見送って',
])
def test_no_unstated_actor_or_hypothetical_trip(change):
    entry = _record(change + '残念だった。でも、弟と電話で話せてうれしかった。')
    assert receive_visit(entry, DRAFT, []) is None


def test_prior_plan_needs_matching_person_place_category_and_calendar_date():
    entry = _record()
    past = dict(memo='明日は弟と映画館に行くのが楽しみ。', memo_action='', category=['生活'],
                created_at='2026-12-19T14:59:00Z', emotions=['喜び'],
                emotion_details=[dict(type='喜び', strength='weak')])
    valid = dict(input_id='planned', original=past)
    alone = receive_visit(entry, DRAFT, [])
    linked = receive_visit(entry, DRAFT, [valid])
    assert '弟さんと映画館に行くのを少し楽しみに' in linked
    assert '電話で話せて、とてもうれしかった' in linked and '行けなくて、少し残念だった' in linked
    for diff in (dict(category=['仕事']), dict(created_at='2026-12-19T15:01:00Z'),
                 dict(memo='明日は姉と映画館に行くのが楽しみ。'), dict(memo='明日は弟と水族館に行くのが楽しみ。')):
        other = dict(original=dict(past, **diff))
        assert receive_visit(entry, DRAFT, [other]) == alone
        assert receive_visit(entry, DRAFT, [other, valid]) == linked
    for field in ('answers', 'interpretation_corrections', 'user_frame_feedback'):
        assert receive_visit(entry, DRAFT, [dict(valid, **{field: [{}]})]) == alone
    assert receive_visit(entry, DRAFT, [valid, valid]) == alone
    graph = dict(source_id='planned', previous={'喜び': 'weak'}, current={'喜び': 'strong', '悲しみ': 'weak'},
                 same_day=False)
    assert receive_visit(entry, linked, [valid], comparison=graph) == linked.replace('前の記録', '前日の記録')
    assert receive_visit(entry, linked, [valid], comparison=dict(graph, same_day=True)) is None


def test_only_a_grounded_opening_can_replace_a_speculative_question():
    from cocolon_meaning_experience_engine.observation_voice import recover_missed_outing

    record = _record(action=CASES[0][2])
    opening = '弟と映画館に行けなくて残念だったのですね。電話で話せてうれしかったと伺いました。弟から「今度一緒に行こう」とメッセージが届いたのですね。'
    speculation = 'その一言にほっとしたのではないでしょうか。'
    received = recover_missed_outing(record, opening, speculation)
    assert 'とてもうれしかった' in received and '少し残念だった' in received
    assert not any(term in received for term in ('ほっと', 'でしょうか', '？'))
    for other in ('弟から「今度行こう」と連絡が届いたのですね。', opening.replace('映画館', '遊園地'),
                  opening.replace('弟から', '父から'), opening.replace('電話で話せて', '家で会えて')):
        assert recover_missed_outing(record, other, speculation) is None
    for question in ('次はどこに行きたいですか。', '弟さんはいつ会えますか。', 'その言葉が嬉しかったですか？',
                     'その言葉に安心したのではないでしょうか。次はどうしますか。'):
        assert recover_missed_outing(record, opening, question) is None


def test_a_speculative_question_is_not_saved_or_shown_to_the_writer(natural_questions, qdb, monkeypatch):
    memo = '今日、姉と公園に行けなくて悲しかった。でも、姉と電話で話せて嬉しかった。'
    user, key, _, _ = natural_questions(tier='free', memo=memo)
    _set_context(qdb, key, '姉から「また行こうね」とメールが来た。', '生活', 'medium', 'strong',
                 '2026-12-20T04:10:00Z')
    calls = []
    draft = ('姉と公園に行けなくて悲しかったけれど、電話で話せてうれしかったのですね。'
             '姉から「また行こうね」とメールが届いたのですね。その言葉に安心したのではないでしょうか。')
    owner = _replay(monkeypatch, draft, calls)
    dto = run(owner.start(user, key))
    assert dto['state'] == 'COMPLETED' and run(owner.get(user, key)) == dto and len(calls) == 1
    received = dto['current_observation']['text']
    assert 'とても悲しかった' in received and '電話で話せて、うれしかった' in received
    assert 'お姉さんから「また行こうね」' in received
    assert not dto.get('pending_question') and '安心した' not in received and 'でしょうか' not in received
