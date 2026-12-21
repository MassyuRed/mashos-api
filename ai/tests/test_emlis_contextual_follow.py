"""A wish can follow an explicit choice, but is not evidence of its outcome."""
import pytest

from cocolon_meaning_experience_engine.emlis_question import completed_reply, open_experience
from cocolon_meaning_experience_engine.natural_reply import _decision_reception, _open_experience_response, _routine_reply
from cocolon_meaning_experience_engine.observation_action_context import receive_action_context
from test_emlis_combined_answer_reception import _replay
from test_emlis_concern_and_decision_follow import _input
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_q2_application import answer, run


WALK = '昼休みに公園を歩くことにした。'
ANSWERS = ('少し体を動かしたかったからです。', '雨の日は家でストレッチをします。', '無理なく続けることを大切にしています。')
WORDS = ('「私は午前がいい」と話したのは姉だった。「午後なら行ける」と話したのは兄だった。'
         '訂正。最初に話したのは姉ではなく兄だった。再訂正。最初の発言者は兄ではなく姉だった。')
MOVE = '姉と兄から引っ越しの日程について相談された。私は姉に意見を伝えた。私は兄に提案をした。'
EDITS = ('私は撮影を引き受けると決めた。私は編集を断ると決めた。'
         '撮影の判断を「引き受ける」から「断る」に訂正した。編集の判断を「断る」から「引き受ける」に訂正した。'
         '撮影の判断を再訂正し、予定が空いたので引き受けることにした。編集の判断を再訂正し、時間がないので保留にすることにした。')
VIDEO = '私は先輩に動画の制作について相談した。'
DRAFT = '歩いたら気分が晴れたのですね。責任感から編集も引き受けましたね。'


def _fields(memo, action='', label='不安', strength='strong'):
    return dict(memo=memo, memo_action=action, emotions=[label], emotion_details=[dict(type=label, strength=strength)])


@pytest.mark.parametrize('tier,limit,focus', [
    ('free', 0, '公園を歩くときも、今のように'), ('plus', 1, '少し体を動かしたかったという思いも'),
    ('premium', 3, '公園を歩く日も、家でストレッチをする日も、無理のないペースで続けられますように'),
])
def test_wish_uses_only_the_available_plan_and_answers(tier, limit, focus, natural_questions, qdb, monkeypatch):
    user, key = _input(natural_questions, qdb, tier, WALK, '', ['生活'], '平穏', 'weak')
    calls = []
    owner = _replay(monkeypatch, DRAFT, calls)
    dto = run(owner.start(user, key))
    for i, words in enumerate(ANSWERS[:limit]):
        _question_only(dto)
        assert ('理由から', 'どんなとき', '何を大切に')[i] in dto['pending_question']['text']
        assert not calls
        dto = run(answer(owner, user, dto, words, f'answer-{i}'))
        if i + 1 < limit:
            assert dto['can_continue'] and not dto['current_observation']
            dto = run(owner.action(user, dto['thread_id'], action='continue', expected_revision=dto['revision'],
                                   idempotency_key=f'continue-{i}'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == limit and not dto['can_continue']
    assert dto == run(owner.get(user, key)) and len(calls) == 1
    text = dto['current_observation']['text']
    assert focus in text and '少し穏やかな気持ち' in text
    assert ('聞かせてくださってありがとうございます' in text) == (tier == 'plus')
    assert ('無理のないペースで' in text) == (tier == 'premium')
    assert not any(w in text for w in ('歩いた', '気分が晴れ', '責任感', '？'))
    for n, word in enumerate(('体を動かしたかった', '雨の日', '無理なく続けること'), 1):
        assert (word in text) == (n <= limit)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_author_and_latest_decisions_survive_reloading(tier, natural_questions, qdb, monkeypatch):
    for memo, action, category, ordered in [
        (WORDS, MOVE, '生活', ['お姉さんは「私は午前がいい」', 'お兄さんは「午後なら行ける」',
                             'お姉さんに意見を伝え、お兄さんに提案', 'ご自身の強い不安', '気にかけています']),
        (EDITS, VIDEO, '仕事', ['撮影は「断る」、編集は「引き受ける」', '撮影は予定が空いたので「引き受ける」',
                              '編集は時間がないので「保留にする」', '今の強い不安', '編集のことは、ご自身のペースで']),
    ]:
        user, key = _input(natural_questions, qdb, tier, memo, action, [category])
        calls = []
        owner = _replay(monkeypatch, DRAFT, calls)
        dto = run(owner.start(user, key))
        assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 0
        assert dto == run(owner.get(user, key)) and len(calls) == 1
        text = dto['current_observation']['text']
        indices = [text.index(fragment) for fragment in ordered]
        assert indices == sorted(indices)
        assert not any(w in text for w in ('責任感', '撮影のことは', '気分が晴れ', '？'))


def test_a_former_hold_is_not_a_pending_decision():
    first = EDITS.replace('「引き受ける」から「断る」', '「引き受ける」から「保留にする」')
    last = first.replace('時間がないので保留にする', '時間がないので断る')
    text = receive_action_context(_fields(last, VIDEO), DRAFT, [])
    assert '撮影は「保留にする」' in text and '編集は時間がないので「断る」' in text
    assert 'ご自身のペースで' not in text


def test_two_people_can_ask_even_when_only_one_spoke():
    memo = WORDS.split('再訂正')[0]
    text = receive_action_context(_fields(memo, MOVE), DRAFT, [])
    assert 'お兄さんは「私は午前がいい」' in text and '強い不安' in text
    assert 'お二人の言葉' not in text and 'お姉さんは「' not in text


@pytest.mark.parametrize('label,degree,word', [
    ('喜び', 'strong', 'ご自身の大きな喜び'), ('悲しみ', 'weak', '少し悲しいというご自身の'),
    ('怒り', 'strong', 'ご自身の強い怒り'), ('平穏', 'medium', '今穏やかな気持ち'),
    ('不安', 'weak', '少し不安だというご自身の'),
])
def test_selected_feeling_never_belongs_to_a_quoted_speaker(label, degree, word):
    text = receive_action_context(_fields(WORDS, MOVE, label, degree), DRAFT, [])
    assert word in text.split('。')[-2]
    assert 'お姉さんは「私は午前がいい」' in text
    assert '強い不安' not in text


@pytest.mark.parametrize('label,degree,word', [
    ('喜び', 'strong', 'とてもうれしい'), ('悲しみ', 'weak', '少し悲しい'), ('怒り', 'strong', 'とても腹立たしい'),
    ('平穏', 'medium', 'に穏やかな'), ('不安', 'weak', '少し不安な'),
])
def test_movement_is_still_a_plan(label, degree, word):
    memo = '今日から毎朝、川沿いを走ることに決めた。'
    text = _decision_reception(_fields(memo, '', label, degree), memo, '')
    assert word in text and '川沿いを走るとき' in text and '走った' not in text


def test_sleep_is_a_wish_only_if_the_writer_said_so():
    memo = '今夜は寝る前にスマホを見ないことにした。'
    fields = _fields(memo, '', '平穏', 'medium')
    event = completed_reply(memo, '')
    assert '眠' not in _decision_reception(fields, memo, '')
    other = _routine_reply(event, ['母がよく眠りたいからです。'], fields)
    assert '「母がよく眠りたいからです」' in other and '眠れますように' not in other
    text = _routine_reply(event, ['ぐっすり眠りたかったからです。'], fields)
    assert 'ぐっすり眠れますように' in text and '眠れた' not in text


def test_repetition_and_desire_are_not_inferred_from_an_inability():
    def receive(memo, words=None):
        return _open_experience_response(open_experience(memo, ''), words, original=_fields(memo))
    text = receive('また断れなかった。', '会議が始まった直後でした。')
    assert '会議が始まった直後のこと' in text and '「また」' in text and 'とても不安な' in text
    assert '引き受けた' not in text and 'から' not in text
    assert '「また」' not in receive('頼まれごとを断れなかった。')
    assert 'ご自身の言葉で' in receive('会議で言いたいことが言えなかった。')
    assert 'ご自身の言葉で' not in receive('会議で発言できなかった。')
    assert 'ご自身の言葉で' not in receive('言いたいことが言えなかった。', '今は答えたくありません。')
