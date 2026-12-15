"""Ask about the writer's hindsight without turning a wish into an action or a motive."""
import pytest

from cocolon_meaning_experience_engine.emlis_question import open_experience
from cocolon_meaning_experience_engine.natural_reply import _open_experience_response
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_q2_application import answer, run
from test_emlis_question_wording import bind, choose
from test_emlis_unsaid_questions import start


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium', 'skip'])
@pytest.mark.parametrize('memo,focus,prompt,reason,exclude', [
    ('もっと早く相談すればよかった。', 'もっと早く相談すればよかった', 'きっかけになったのは',
     '一人で抱え込んでしまった', '相談したのですね'),
    ('先輩に言えなかったことを少し後悔している。', '先輩に言えなかったこと', '少し後悔しているのは',
     '後で誤解が広がった', '言わなかった'),
])
def test_preserve_hindsight_across_read(natural_questions, qdb, monkeypatch, tier, memo, focus, prompt, reason, exclude):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch,
                                     'premium' if tier == 'skip' else tier, memo, '')
    if tier != 'free':
        _question_only(dto)
        question = dto['pending_question']['text']
        assert focus in question and prompt in question
        assert dto == run(owner.get(user, parent))
        if tier == 'skip':
            dto = run(owner.action(user, dto['thread_id'], action='skip', question_id=dto['pending_question']['question_id'],
                                   expected_revision=dto['revision'], idempotency_key='skip'))
        else:
            dto = run(answer(owner, user, dto, reason + 'からです。', 'first'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == int(tier != 'free')
    assert dto == run(owner.get(user, parent))
    text = dto['current_observation']['text']
    assert focus in text and exclude not in text and '責任感' not in text
    assert (reason + 'からなのですね' in text) == (tier in ('premium', 'plus'))


@pytest.mark.parametrize('memo,action,focus', [
    ('職場の会議で意見を求められた。', 'すぐには答えられなかった。', 'すぐには答えられなかった'),
    ('父にどう思うか聞かれた。', 'うまく答えられなかった。', 'うまく答えられなかった'),
    ('同僚に考えを聞かれた。', '答えをためらいました。', '答えをためらった'),
    ('家族に相談したかった。', '迷って言えなかった。', '迷って言えなかった'),
    ('上司に相談したかった。', '結局ためらってしまった。', 'ためらってしまった'),
    ('会議で発言しなかったことを後悔しています。', '', '発言しなかったこと'),
    ('母の話を聞かなかったことを今も後悔している。', '', '話を聞かなかったこと'),
    ('職場の先輩に相談すればよかった。', '', '相談すればよかった'),
    ('もっと早く帰ればよかったと思う。', '', '早く帰ればよかった'),
    ('あのとき、気持ちを伝えておけばよかった。', '', '伝えておけばよかった'),
])
@pytest.mark.parametrize('tier', ['Q3_PLUS', 'Q3_PREMIUM'])
def test_hindsight_and_hesitation_have_different_questions(memo, action, focus, tier):
    th, plan, q = choose(memo, action, tier=tier)
    assert focus in q.prompt_private
    bind(th, plan, q)


@pytest.mark.parametrize('memo,act', [
    ('母が仕事を断ればよかった。', ''), ('友達は仕事を断ればよかったと言った。', ''),
    ('話せばよかった？', ''), ('何も言わなくてよかった。', ''),
    ('もっと早く相談すればよかった。仕事が遅れたから。', ''),
    ('母に相談しなかったことを後悔していない。', ''),
    ('もし仕事を頼まれたら断ればよかった。', ''),
    ('妻に何も言わなかったことを後悔している。', '迷惑をかけたから。'),
    ('上司に意見を求められた。', '同僚が答えをためらった。'),
    ('母に相談したかった。', '忙しそうだったので、ためらってしまった。'),
])
def test_do_not_add_regret_or_ask_for_an_existing_reason(memo, act):
    assert not open_experience(memo, act)
    assert choose(memo, act, tier='Q3_PREMIUM')[2] is None


def test_a_feared_reaction_is_not_an_actual_response():
    scene = open_experience('会議で上司に意見を求められた。', 'その場では何も言えなかった。')
    assert _open_experience_response(scene, '反対されたらどうしようと思ったからです。') == (
        '会議で上司に意見を求められたとき、何も言えなかったのは「反対されたらどうしよう」と思ったからなのですね。')
