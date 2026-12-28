"""New synthetic accounts. Exercise selection, real thread writes and evidence boundaries."""
import pytest

from cocolon_meaning_experience_engine import everyday_moment as model
from test_emlis_receiving_news import _continue, _input, _replay, answer, run
from test_emlis_receiving_news import natural_questions as natural_questions, qdb as qdb


def fields(memo, event, mood='喜び', degree='medium'):
    return dict(memo=memo, memo_action=event, emotions=[mood], emotion_details=[dict(type=mood, strength=degree)])


@pytest.mark.parametrize('record', [
    fields('今日は初めて一人でできた。', '娘がパンを焼いた。'),
    fields('今日は初めて一人でできた。', '母と二人でパンを焼いた。'),
    fields('一人でできた。', '友達に手伝ってもらってパンを焼いた。'),
    fields('一人でできた。', '友人と一緒にパンを焼いた。'),
    fields('自分から誘えたのが嬉しい。', '友達から映画に誘われた。'),
    fields('言えた。', '後輩が自分から意見を伝えた。'),
    fields('うれしい。', '「うれしい」と言った。'),
    fields('うれしい。', '書店が閉店した。','悲しみ'),
    fields('少しほっとした。','書店が閉店した。','平穏','strong'),
    fields('ほっとした。','予定が決まったからほっとした。','平穏'),
    fields('ただ話を聞いてほしかった。','友達が先生に相談した。','悲しみ'),
    fields('ただ話を聞いてほしかった。','家族に相談した。','喜び'),
])
def test_other_speakers_causes_and_disagreement_need_the_full_reader(record):
    assert model.read(record) is None
    assert model.messages(dict(current=record)) is None


@pytest.mark.parametrize('key', ['past_user_records','prior_answers','user_frame_feedback',
                                 'interpretation_corrections','kokoro_comparison','watashi_map_reception'])
def test_never_erase_other_authorized_material(key):
    source = dict(current=fields('言えた。','意見を伝えた。'))
    assert model.messages(source)
    source[key] = [{'unchanged': True}]
    assert not model.messages(source) and not model.receive(source, '決めたんですね。')


@pytest.mark.parametrize('reply', [
    '言いたくない', '今はパスします', '答えるのは控えます', '私は安心していない',
    '母がほっとしたんです', '違います', 'それは友人の話です', '今日はここまでにします',
    'わかりません', '聞かないでください', 'それは母のことです', '話したくない',
])
def test_no_follow_up_on_refusal_or_changed_premise(natural_questions, qdb, monkeypatch, reply):
    user, key = _input(natural_questions, qdb, 'premium', 'ほっとした。', '一人で発表できた。', ['学習'], '平穏', 'medium')
    owner = _replay(monkeypatch, '一人で発表できたんですね。', [])
    dto = run(owner.start(user, key))
    assert dto['pending_question']
    dto = run(answer(owner, user, dto, reply, 'new-0'))
    assert not dto['can_continue'] and not dto['pending_question']
    assert dto == run(owner.get(user, key)) and dto['state'] == 'COMPLETED'


@pytest.mark.parametrize('tier,limit', [('free', 0), ('plus', 1), ('premium', 3)])
@pytest.mark.parametrize('memo,action,category,mood,degree,replies,anchors', [
    ('少しほっとした。', 'ずっと通っていた喫茶店が閉店した。', '生活', '平穏', 'weak',
     ['最後の日にお礼を言えたからです。','お世話になったことを伝えたかったです。','またどこかで会いたいです。'],
     ['喫茶店','お礼','お世話','会いたい']),
    ('少し寂しい。', 'ずっと通っていた喫茶店が閉店した。', '生活', '悲しみ', 'weak',
     ['店主と会えなくなることです。','いつも声をかけてくれたからです。','いつかまた話したいです。'],
     ['閉店','店主','声をかけて','また話したい']),
    ('言えた。','今まで黙っていたけど、今日は自分から意見を伝えた。','仕事','喜び','strong',
     ['会議で自分の案を話せたことです。','違う意見でも聞いてほしかったからです。','次も自分から話してみたいです。'],
     ['自分から','会議','違う意見','次も']),
    ('発表が終わった。','','学習','喜び','strong',
     ['先輩が面白がってくれたことです。','自分で調べた内容だったからです。','次の研究にも挑戦したいです。'],
     ['勉強','先輩','調べた','次の研究']),
    ('ただ話を聞いてほしかった。','母に相談したらすぐにアドバイスをされた。','人間関係','悲しみ','medium',
     ['仕事のことです。','まず気持ちを聞いてほしかったです。','次は先にそう伝えたいです。'],
     ['お母さんに','仕事のこと','まず気持ち','次は先に']),
])
def test_all_paid_turns_observe_the_actual_answer(natural_questions, qdb, monkeypatch, tier, limit, memo,
                                                  action, category, mood, degree, replies, anchors):
    user, key = _input(natural_questions, qdb, tier, memo, action, [category], mood, degree)
    calls, prompts = [], []
    owner = _replay(monkeypatch, 'きっと自信がついたんですね。', calls)
    dto = run(owner.start(user, key))
    for i, response in enumerate(replies[:limit]):
        if i:
            assert dto['can_continue']
            dto = _continue(owner, user, dto)
        assert dto == run(owner.get(user, key)) and not calls and not dto['current_observation']
        prompt = dto['pending_question']['text']
        assert prompt not in prompts and prompt.count('？') == 1
        prompts.append(prompt)
        dto = run(answer(owner, user, dto, response, f'new-{i}'))
    assert dto['state'] == 'COMPLETED' and not dto['can_continue'] and dto['issued_count'] == limit
    assert dto == run(owner.get(user, key)) and len(calls) == 1
    body = dto['current_observation']['text']
    assert '自信' not in body and '先輩が自分で' not in body
    assert all((term in body) == (i <= limit) for i,term in enumerate(anchors))
    assert tier != 'free' or body.count('。') <= 2
    if mood == '平穏':
        assert '少しほっと' in body and '寂し' not in body and '閉店したから' not in body
