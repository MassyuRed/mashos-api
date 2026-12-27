"""A question should fill a gap, without deciding for the person who wrote the record."""
import pytest

from cocolon_meaning_experience_engine.message_deliberation import pending_message
from cocolon_meaning_experience_engine.observation_focus import _explicit_pair
from test_emlis_combined_answer_reception import _replay, answer, run
from test_emlis_preparation_voice import _continue, _input
from test_emlis_preparation_voice import natural_questions as natural_questions  # noqa: PLC0414
from test_emlis_preparation_voice import qdb as qdb  # noqa: PLC0414


@pytest.mark.parametrize('tier,count', [('free', 0), ('plus', 1), ('premium', 3)])
@pytest.mark.parametrize('memo,action,setting,strength,signal,first,answers,markers', [
    ('もう一度連絡するか迷っている。', '前のメッセージを読み返した。', '人間関係', 'medium', '前のメッセージ', 'もう一度連絡',
     ('相手の都合が気になります。', 'お礼を伝えたいです。', '相手の気持ちです。'), ('相手の都合', 'お礼を伝えたい', '相手の気持ち')),
    ('返信したいけど、何を書いたらいいかわからない。', '届いたメールを何度も読み返した。', '仕事', 'strong', '何度も', '返事の言葉',
     ('相手の反応が気になります。', '事情を説明したいです。', '正確さです。'), ('相手の反応', '事情を説明したい', '正確さ')),
    ('自分から連絡するか迷っています。', '昨日のやりとりを読み返しました。', '恋愛', 'weak', '昨日のやりとり', '自分から連絡',
     ('返事が来るか気になります。', 'また会いたいです。', '自分の気持ちです。'), ('返事が来るか', 'また会いたい', 'ご自身の気持ち')),
])
def test_question_depends_on_open_decision(natural_questions, qdb, monkeypatch, tier, count,
                                            memo, action, setting, strength, signal, first, answers, markers):
    user, key = _input(natural_questions, qdb, tier, memo, action, [setting], '不安', strength)
    calls = []
    owner = _replay(monkeypatch, 'すべて終わり、安堵が伝わってきます。', calls)
    dto = run(owner.start(user, key))
    for index in range(count):
        if index:
            assert dto['can_continue']
            dto = _continue(owner, user, dto)
        assert not calls and not dto['current_observation']
        prompt = dto['pending_question']['text']
        assert prompt.count('？') == 1 and (first if not index else markers[index - 1]) in prompt
        assert dto == run(owner.get(user, key))
        dto = run(answer(owner, user, dto, answers[index], f'answer-{index}'))
    assert dto == run(owner.get(user, key)) and len(calls) == 1
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == count and not dto['can_continue']
    visible = dto['current_observation']['text']
    assert signal in visible and '不安' in visible
    assert not any(word in visible for word in ('すべて終わり', '送信した', '返事が来た', '安堵'))
    if setting in ('仕事', '恋愛'):
        assert setting in visible
    for i, marker in enumerate(markers):
        assert (marker in visible) == (i < count)
    if not count:
        assert visible.count('。') <= 2


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo,setting,mood,detail,prompt,focus', [
    ('今日はがっかりした。', '趣味', '悲しみ', '楽しみにしていた演奏会が中止になりました。', '趣味で', '演奏会が中止'),
    ('今日はもやもやした。', '仕事', '怒り', '会議で話を途中で遮られました。', 'お仕事で', '途中で遮られ'),
    ('なんだか落ち着かない。', '健康', '不安', '明日の検査の結果が気になっています。', '健康のことで', '明日の検査'),
    ('今日はほっとした。', '仕事', '平穏', '延期になっていた打ち合わせの日程が決まりました。', 'お仕事で', '日程が決ま'),
])
def test_stop_once_occasion_is_known(natural_questions, qdb, monkeypatch, tier, memo, setting, mood,
                                     detail, prompt, focus):
    user, key = _input(natural_questions, qdb, tier, memo, '', [setting], mood, 'medium')
    calls = []
    owner = _replay(monkeypatch, 'すべて終わり、安堵が伝わってきます。', calls)
    dto = run(owner.start(user, key))
    if tier != 'free':
        assert not calls and not dto['current_observation']
        assert prompt in dto['pending_question']['text']
        dto = run(answer(owner, user, dto, detail, 'occasion'))
        if '演奏会' in detail:
            assert dto['answer_assessment'] == 'RESOLVED'
    assert dto == run(owner.get(user, key)) and dto['state'] == 'COMPLETED'
    assert len(calls) == 1 and not dto['can_continue']
    visible = dto['current_observation']['text']
    assert (focus in visible) == (tier != 'free')
    assert 'すべて終わり' not in visible and '結果が出た' not in visible


@pytest.mark.parametrize('memo,action', [
    ('弟がもう一度連絡するか迷っている', 'メールを読み返した'),
    ('もう一度連絡するか迷っている', 'メールを送った'),
    ('「返信したいけど何を書いたらいいかわからない」', 'メールを読み返した'),
    ('自分から連絡するか迷っている', 'メールを読み返したら'),
])
def test_no_transfer_of_pending_state(memo, action):
    assert pending_message(memo, action) is None


def test_unrelated_question_is_not_a_link():
    memo = '今日はがっかりした。'
    source = {'schema_version': 'source_grounded_active_meaning.v1',
              'response_purpose': {'stage': 'REFINED'},
              'records': [{'active_state': 'PENDING', 'scope': 'CURRENT_INPUT', 'unresolved_sources': [
                  {'source_role': 'ORIGINAL_INPUT', 'fields': {'memo': memo, 'memo_action': ''}},
                  {'source_role': 'SUPPLEMENTAL_ANSWER', 'ai_question_context': '次の予定はありますか？',
                   'fields': {'memo': '楽しみにしていた演奏会が中止になりました。'}},
              ]}]}
    assert not _explicit_pair(source, {'category': ['趣味']}, memo, '悲しみ')


def test_current_short_loneliness_keeps_the_setting_and_the_degree(natural_questions, qdb, monkeypatch):
    user, key = _input(natural_questions, qdb, 'free', '今日は少し寂しかった。', '', ['人間関係'], '悲しみ', 'weak')
    owner = _replay(monkeypatch, 'すべて終わり、安堵が伝わってきます。', [])
    dto = run(owner.start(user, key))
    assert dto['state'] == 'COMPLETED' and dto == run(owner.get(user, key))
    body = dto['current_observation']['text']
    assert '少し寂し' in body and '人との関わり' in body and '安堵' not in body
    assert body.count('。') <= 2
