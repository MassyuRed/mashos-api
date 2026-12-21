"""Only the named request changes. The full written trail stays in a Piece."""
import pytest

from cocolon_meaning_experience_engine.piece_consultation_episode import saved_request_and_reply
from test_piece_later_replies import POST, PRE, _make_piece, _request, long_piece_memo_span


SCENES = (
    '私は先輩から音響と照明を頼まれた。音響は経験があったので引き受けた。照明は時間がなかったので断った。照明を断った理由を「時間がなかった」から「授業と重なった」に訂正した。',
    '私は先輩から音響と照明を頼まれた。音響は体力がなかったので断った。照明は時間があったので引き受けた。音響を断った理由を「体力がなかった」から「日程が合わなかった」に訂正した。',
    '私は後輩に記帳と会計を頼まれた。記帳は仕事があったので断った。会計は予定があったので断った。記帳を断った理由だけを「仕事があった」から「試験と重なった」へ訂正した。',
    '僕は友人から集金と清掃を頼まれた。集金は慣れていたので引き受けた。清掃は人手が足りなかったので引き受けた。清掃を引き受けた理由は、人手が足りなかったからではなく、友人と分担できるからだ。',
    '私は姉から送迎を頼まれた。私は妹からも送迎を頼まれた。姉の送迎は仕事があったので断った。妹の送迎は時間があったので引き受けた。姉の送迎を断った理由を「仕事があった」から「車が使えなかった」に訂正した。',
    '私は先生から設営と撤収と誘導を頼まれた。設営は講義があったので断った。誘導は時間があったので引き受けた。撤収は体力がなかったので断った。設営を断った理由を「講義があった」から「電車がなかった」に訂正した。',
    '私は友達から運搬と梱包を頼まれた。運搬は先約があったので断った。梱包は経験があったので引き受けた。訂正、運搬を断ったのは、けがをしていたからだ。',
    '僕は先輩から配膳と皿洗いを頼まれた。配膳は時間があったので引き受けた。皿洗いは先約があったので断った。配膳を引き受けた理由は、時間があったからではなく、接客が好きだったからだ。',
    '私は友達から受付と会計を頼まれました。受付は経験があったので引き受けました。会計は時間がなかったので断りました。受付を引き受けた理由を「経験があった」から「挑戦したかった」に訂正しました。',
)


@pytest.mark.parametrize('index', range(len(SCENES)))
@pytest.mark.parametrize('form', ('long', 'split', 'short'))
def test_keep_the_other_reason_and_the_complete_edit(index, form):
    scene = SCENES[index]
    tier = ('free', 'plus', 'premium')[(index + ('long', 'split', 'short').index(form)) % 3]
    lead, _, rest = scene.partition('。')
    memo, action = (lead + '。', rest) if form == 'split' else (scene, '')
    fields = {'memo_0': memo}
    if action:
        fields['memo_action_1'] = action
    request = _request(PRE + memo + POST if form == 'long' else memo, action, tier)
    assert _make_piece(request, fields) == '\n\n'.join(fields.values())
    last = next(reversed(fields))
    with pytest.raises(ValueError):
        _make_piece(request, {**fields, last: fields[last].rstrip('。').rsplit('。', 1)[0] + '。'})


@pytest.mark.parametrize('bad', (
    '音響を断った理由を「時間がなかった」から「授業と重なった」に訂正した。',
    '照明を引き受けた理由を「時間がなかった」から「授業と重なった」に訂正した。',
    '照明を断った理由を「経験があった」から「授業と重なった」に訂正した。',
    '断った理由を「時間がなかった」から「授業と重なった」に訂正した。',
    '照明を断った理由を「時間がなかった」から「友人が断った」に訂正した。',
    '照明を断った理由を「時間がなかった」から「時間がなかった」に訂正した。',
    '訂正、プロジェクターを断ったのは、授業と重なったからだ。',
))
def test_do_not_guess_or_remove_an_unresolved_edit(bad):
    lead, _, rest = SCENES[0].partition('。')
    action = rest.rsplit('。', 2)[0] + '。' + bad
    assert not saved_request_and_reply(lead + '。', action)
    assert long_piece_memo_span(PRE + lead + '。' + action + POST, action='') is None


def test_two_requesters_need_a_unique_target_even_when_their_tasks_are_identical():
    memo, _, action = SCENES[4].partition('。')
    assert saved_request_and_reply(memo + '。', action)
    assert not saved_request_and_reply(memo + '。', action.replace('姉の送迎を断った理由', '送迎を断った理由'))
