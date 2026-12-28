"""Keep speakers, degrees, hypothetical decisions and real actions apart."""
import json
from uuid import uuid4

import pytest

from cocolon_meaning_experience_engine.observation_voice import separate_concern
from test_emlis_combined_answer_reception import _replay
from test_emlis_natural_question_application import natural_questions as natural_questions, qdb as qdb
from test_emlis_q2_application import answer, run


def _input(natural_questions, qdb, tier, memo, action, categories, label='不安', strength='strong'):
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    details = json.dumps([dict(type=label, strength=strength)])
    assert 'code' not in qdb.query(
        'update public.emotions set memo_action=$2, category=$3, emotions=$4, emotion_details=$5 where id=$1',
        [parent, action, categories, [label], details])
    return user, parent


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_separate_people_and_an_independent_action(natural_questions, qdb, monkeypatch, tier):
    user, parent = _input(natural_questions, qdb, tier,
        '妹は船に乗るのが楽しみ。私は港までの乗り換えが心配。', '朝の時刻表を見た。', ['生活', '人間関係'])
    # A real draft on synthetic input. Looking at a timetable is not a
    # statement about either one's motivation or the relationship.
    draft = ('妹が船に乗ることを楽しみにしているのですね。'
             'その一方で、あなたが港までの乗り換えについて強い不安を抱えていることが伝わってきます。'
             '朝の時刻表を見て、その不安を整理しようとしたその瞬間、Emlis は妹の楽しげな気持ちと、'
             'あなたの慎重な心配りの間に、とても自然な距離感を感じました。')
    calls, reads = [], []
    prior = str(uuid4())
    available = True

    async def chart(user_id, before, *, current_record, source_id=None, **kwargs):
        assert user_id == user and current_record['id'] == parent and source_id in (None, prior)
        reads.append(source_id)
        if available:
            return dict(version='emlis.kokoro.comparison.v1', revision='a' * 64, source_id=prior,
                        same_day=False, previous={'不安': 'weak'}, current={'不安': 'strong'})

    owner = _replay(monkeypatch, draft, calls)
    owner.kokoro_comparison_source = chart
    dto = run(owner.start(user, parent))
    assert run(owner.get(user, parent)) == dto
    text = dto['current_observation']['text']
    assert '妹さんは船に乗るのが楽しみ' in text and 'ご自身は港までの乗り換えがとても心配' in text
    assert 'Emlis' in text and not any(word in text for word in ('整理', '慎重', '心配り', '距離感'))
    assert bool(reads) == ('前日' in text) == (tier != 'free')
    available = False
    current = run(owner.get(user, parent))['current_observation']['text']
    assert '前日' not in current and 'とても心配' in current and '妹さん' in current
    assert len(calls) == 1


def _concern(memo='私は夜の運転が不安です。', action='友人は夜景を見るのが楽しみだと言っていた。'):
    return dict(memo=memo, memo_action=action, emotions=['不安'],
                emotion_details=[dict(type='不安', strength='strong')])


def test_reported_speech_keeps_its_owner_and_does_not_overwrite_a_faithful_reply():
    wrong = '夜景を見るのが楽しみで、運転が少し心配なのですね。'
    current = _concern()
    changed = separate_concern(current, wrong)
    assert 'ご友人は夜景を見るのが楽しみだと話していて' in changed
    assert 'ご自身は夜の運転がとても不安' in changed
    assert separate_concern(current, 'ご友人は夜景が楽しみで、ご自身は夜の運転がとても心配なのですね。') is None
    assert separate_concern(_concern('僕は夜の運転が少し心配。'), '夜の運転がとても心配ですね。').count('少し心配') == 1
    assert separate_concern(_concern('私は夜の運転が不安だと妹が言っていた。'), wrong) is None
    assert separate_concern(_concern('「私は夜の運転が不安です。」'), wrong) is None
    assert separate_concern(_concern('私は夜の運転が不安です。友人は夜景が楽しみ。', '楽しむために車を借りた。'), wrong) is None


@pytest.mark.parametrize('tier', ['plus', 'premium'])
def test_decision_response_after_one_or_three_answers(natural_questions, qdb, monkeypatch, tier):
    if tier == 'plus':
        user, parent = _input(natural_questions, qdb, tier,
            '来月から英会話を始めることにした。', '', ['趣味'], '喜び', 'medium')
        answers = ['旅行先で自分の言葉で話したかったからです。']
        draft = '旅行に行くために、英会話を始めたのですね。'
        include = ['旅行先で自分の言葉で話したかったから', '来月から英会話を始めることにした', '喜び', 'Emlis']
    else:
        user, parent = _input(natural_questions, qdb, tier,
            '先輩に展示会の受付を頼まれた。', 'その場で引き受けた。', ['仕事'])
        answers = ['先輩の力になりたいと思ったからです。', '同僚だったら、予定を見てから返事します。', '先約があれば断ると思います。']
        draft = 'どんなに忙しくても先輩のために予定を調整して引き受けるのですね。'
        include = ['展示会の受付をその場で引き受けた', '先輩の力になりたいと思ったから',
                   '同僚だったら、予定を見てから返事する', 'もし先輩', '先約と重なったら、断ると思', '強い不安', 'Emlis']
    calls = []
    owner = _replay(monkeypatch, draft, calls)
    dto = run(owner.start(user, parent))
    for index, words in enumerate(answers):
        if index:
            dto = run(owner.action(user, dto['thread_id'], action='continue',
                expected_revision=dto['revision'], idempotency_key=f'continue-{index}'))
        assert dto['pending_question'] and not dto['current_observation'] and not calls
        dto = run(answer(owner, user, dto, words, f'answer-{index}'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == len(answers)
    assert run(owner.get(user, parent)) == dto and len(calls) == 1
    text = dto['current_observation']['text']
    assert all(word in text for word in include)
    assert 'どんなに忙しくても' not in text and '旅行に行くために' not in text


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_wish_and_preparation_are_not_a_decision(natural_questions, qdb, monkeypatch, tier):
    user, parent = _input(natural_questions, qdb, tier,
        '転職したいけど、まだ迷ってる。', '求人票を印刷した。', ['仕事'])
    calls = []
    owner = _replay(monkeypatch, '新しい職場に移ると決めたのですね。Emlisも応援しています。', calls)
    dto = run(owner.start(user, parent))
    assert dto['state'] == 'COMPLETED'
    text = dto['current_observation']['text']
    assert '転職したい' in text and 'まだ迷っている' in text and '決めた' not in text
    assert run(owner.get(user, parent)) == dto and len(calls) == 1


def test_direct_concern_uses_written_or_selected_degree_and_keeps_time():
    direct = _concern('今は不安です。', '')
    assert '今はとても不安' in separate_concern(direct, '小さな不安があるのですね。')
    direct['memo'] = '明日うまく説明できるか不安だった。'
    text = separate_concern(direct, '明日の説明のこと、少し不安ですね。実力に自信がないからなのですね。')
    assert '説明できるか、とても不安だった' in text and '自信' not in text
    assert separate_concern(direct, '明日の説明がとても心配だったのですね。') is None
    assert separate_concern(_concern('今は少し不安です。', ''), 'とても不安なのですね。').startswith('今は少し不安')
    assert separate_concern(_concern('妹は今とても不安です。', ''), '少し不安なのですね。') is None


def test_no_rewrite_when_a_decision_was_made_or_there_is_new_material():
    from cocolon_meaning_experience_engine.observation_voice import unresolved_wish

    current = _concern('転職したいけど、まだ迷ってる。', '求人票を印刷した。')
    assert unresolved_wish(dict(current=current))
    assert unresolved_wish(dict(current={**current, 'memo_action': '求人票を読んだ。'}))
    assert not unresolved_wish(dict(current=current, current_answers=[{'text': '応募しました。'}]))
    assert not unresolved_wish(dict(current={**current, 'memo_action': '結局応募することにした。'}))
    assert not unresolved_wish(dict(current={**current, 'memo': '母は転職したいけど、まだ迷ってる。'}))


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_direct_concern_survives_an_initial_skip(natural_questions, qdb, monkeypatch, tier):
    user, parent = _input(natural_questions, qdb, tier, '今は不安です。', '', ['仕事'])
    calls = []
    owner = _replay(monkeypatch, '小さな不安があるのですね。Emlisは大切に受け止めています。', calls)
    dto = run(owner.start(user, parent))
    if tier != 'free':
        assert not calls and dto['current_observation'] is None
        dto = run(owner.action(user, dto['thread_id'], action='skip',
            expected_revision=dto['revision'], question_id=dto['pending_question']['question_id'],
            idempotency_key='skip-initial'))
    assert dto['state'] == 'COMPLETED'
    assert '今はとても不安' in dto['current_observation']['text']
    assert run(owner.get(user, parent)) == dto and len(calls) == 1


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_conditional_duty_never_becomes_an_assignment(natural_questions, qdb, monkeypatch, tier):
    user, parent = _input(natural_questions, qdb, tier,
        '明日、急に休む人がいたら、私が代わることになるのかな。', '来週の当番表を見た。', ['仕事'])
    calls = []
    owner = _replay(monkeypatch, '明日は休んだ人の代わりに働くことになったのですね。少し心配ですね。', calls)
    prior = str(uuid4())
    available = True

    async def chart(user_id, before, *, current_record, source_id=None, **kwargs):
        assert user_id == user and current_record['id'] == parent and source_id in (None, prior)
        if available:
            return dict(version='emlis.kokoro.comparison.v1', revision='b' * 64, source_id=prior,
                        same_day=True, previous={'不安': 'weak'}, current={'不安': 'strong'})

    owner.kokoro_comparison_source = chart
    result = run(owner.start(user, parent))
    assert result['state'] == 'COMPLETED' and run(owner.get(user, parent)) == result
    text = result['current_observation']['text']
    assert '急に休む人がいたら' in text and 'ご自身が代わることになるのか' in text
    assert '強い不安' in text and 'Emlis' in text and 'ことになった' not in text and '少し心配' not in text
    assert ('同じ日の前の記録' in text) == (tier != 'free')
    available = False
    current = run(owner.get(user, parent))['current_observation']['text']
    assert '前の記録' not in current and 'ご自身が代わることになるのか' in current
    assert '強い不安' in current and '和らぐよう' in current and len(calls) == 1


@pytest.mark.parametrize('memo,action', [
    ('週末、雨が降ったら、私が対応することになるのかな。', 'そのあと担当が決まった。'),
    ('週末、雨が降ったら、姉が対応することになるのかな。', ''),
    ('「週末、雨が降ったら、私が対応することになるのかな」と姉が話した。', ''),
    ('週末、雨が降ったら、私が対応することになった。', ''),
    ('週末、雨が降ったら、私が対応することになるのかな。', '心配だったのでシフト表を見た。'),
])
def test_conditional_reception_does_not_erase_decisions_attribution_or_written_causes(memo, action):
    assert separate_concern(_concern(memo, action), 'ご自身が担当することになったのですね。') is None


def test_other_duty_and_decreasing_strength_keep_the_condition():
    current = _concern('来週、担当者が不在なら、僕が受付に入ることになるのかな？', '')
    current['emotion_details'][0]['strength'] = 'weak'
    text = separate_concern(current, '来週は受付を担当することになったのですね。強い不安を感じているのですね。')
    assert '担当者が不在なら' in text and 'ご自身が受付に入ることになるのか' in text and '少し不安' in text
    comparison = dict(previous={'不安': 'strong'}, current={'不安': 'weak'}, same_day=False)
    with_chart = separate_concern(current, text, comparison=comparison)
    assert '前日の記録' in with_chart and '不安が弱め' in with_chart and '回復' not in with_chart
    assert separate_concern(current, text + '別の話もありましたね。', comparison=comparison) is None


def test_decision_follow_uses_the_writers_form_of_address_and_keeps_the_degree():
    from cocolon_meaning_experience_engine.natural_reply import _decision_follow, _receive_daily_reason

    reason = '祖母と手話で話したかった'
    reply = _receive_daily_reason('来月から手話の勉強を始めることにした', reason)
    assert reply.startswith('「祖母と手話で話したかった」') and '来月から' in reply
    joy = dict(emotions=['喜び'], emotion_details=[dict(type='喜び', strength='strong')])
    assert '大きな喜び' in _decision_follow(joy, reason)
    assert not _decision_follow(joy, '母がとてもうれしそうだった')
    current = _concern()
    current['emotion_details'][0]['strength'] = 'weak'
    assert '少し不安' in _decision_follow(current, reason, different_choices=True)


@pytest.mark.parametrize('memo,topic,expected', [
    ('今は不安です', '仕事', 'お仕事のことで、今はとても不安なんですね。'),
    ('いまも不安', '学習', '勉強のことで、今もとても不安なんですね。'),
    ('今、不安', '健康', '健康のことで、今はとても不安なんですね。'),
    ('今は不安', '', '今はとても不安なんですね。'),
])
def test_subject_and_time_are_distinct(memo, topic, expected):
    from cocolon_meaning_experience_engine.observation_focus import _OCCASION, _brief_state
    assert _brief_state(_OCCASION.fullmatch(memo), '不安', 'とても', topic) == expected
