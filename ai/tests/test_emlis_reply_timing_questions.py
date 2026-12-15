"""The timing of a request and when a reply was sent are separate facts."""
import pytest

from cocolon_meaning_experience_engine.emlis_question import completed_reply
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_premium_question_completion import _decision_owner
from test_emlis_q2_application import answer, run
from test_emlis_question_wording import bind, choose
from test_emlis_unsaid_questions import start


@pytest.mark.parametrize('tier', ['Q3_PLUS', 'Q3_PREMIUM'])
@pytest.mark.parametrize('memo,action,expected', [
    ('急に仕事を頼まれた。', '引き受けた。', '急に仕事を頼まれたとき、引き受けた'),
    ('上司に急に残業を頼まれた。', '断った。', '上司から急に残業を頼まれたとき、断った'),
    ('昨日、同僚から突然、仕事を頼まれた。', '引き受けることにした。',
     '昨日、同僚から突然仕事を頼まれたとき、引き受けることにした'),
    ('急きょ先輩から仕事を頼まれた。', '断ることにした。', '先輩から急きょ仕事を頼まれたとき、断ることにした'),
    ('突然、同僚から仕事を頼まれた。', '返事を保留した。', '同僚から突然仕事を頼まれたとき、返事を保留した'),
    ('友達から久しぶりに連絡が来た。', '返信を後回しにした。', 'お友達から久しぶりに連絡が来たとき、返信を後回しにした'),
    ('母から電話があった。', '折り返しは後にした。', 'お母さんから電話があったとき、折り返すのを後にした'),
    ('先日、先輩からメールが届きました。', '返信を後回しにしました。', '先日、先輩からメールが届いたとき、返信を後回しにした'),
    ('昨日、友人からメッセージが来て、返事を後回しにした。', '', '昨日、ご友人からメッセージが来たとき、返事を後回しにした'),
])
def test_timing_is_bound_to_the_correct_event(memo, action, expected, tier):
    thread, plan, question = choose(memo, action, tier=tier)
    assert question.prompt_private == expected + 'のはどうしてですか？'
    bind(thread, plan, question)


@pytest.mark.parametrize('memo,action', [
    ('急に仕事を頼まれた。', ''),
    ('急に仕事を頼まれた。', '先輩が引き受けた。'),
    ('同僚が急に仕事を頼まれた。', '断った。'),
    ('急に仕事を頼まれたら断るつもりだ。', ''),
    ('急に仕事を頼まれた。', '予定があったので断った。'),
    ('上司に急に仕事を頼まれた。', '残業を引き受けた。'),
    ('友達から連絡が来た。', '返事ができなかった。'),
    ('友達から連絡が来た。', '姉が返信を後回しにした。'),
    ('友達から連絡が来た。', '忙しかったから返信を後回しにした。'),
    ('友達から連絡が来た。', '返信を後回しにしなかった。'),
    ('母から電話があった。', '出なかった。'),
    ('先輩から電話があった。', '返信を後回しにした。'),
    ('友人から連絡が来たら、返事を後にしよう。', ''),
])
def test_no_choice_or_already_explained(memo, action):
    assert completed_reply(memo, action) is None
    assert choose(memo, action, tier='Q3_PREMIUM')[2] is None


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo,action,why', [
    ('上司に急に残業を頼まれた。', '断った。', '先約があった'),
    ('友達から久しぶりに連絡が来た。', '返信を後回しにした。', '落ち着いて返事をしたかった'),
])
def test_timed_choice_reopens_without_inventing_an_outcome(natural_questions, qdb, monkeypatch, tier, memo, action, why):
    user, parent, owner, dto = start(natural_questions, qdb, monkeypatch, tier, memo, action)
    assert dto == run(owner.get(user, parent))
    if tier != 'free':
        _question_only(dto)
        dto = run(answer(owner, user, dto, why + 'からです。', 'why'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == int(tier != 'free')
    assert dto == run(_decision_owner(monkeypatch).get(user, parent))
    text = dto['current_observation']['text']
    assert action[:-1] in text and (why in text) == (tier != 'free')
    assert all(word not in text for word in ('すぐに断った', '後から返信した', '責任感', '？'))
