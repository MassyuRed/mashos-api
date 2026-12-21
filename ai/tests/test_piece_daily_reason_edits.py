"""Keep the entire written reason trail, including corrections in the action field."""

import pytest

from cocolon_meaning_experience_engine.piece_consultation_episode import saved_request_and_reply
from cocolon_meaning_experience_engine.piece_semantic_admission import PieceSemanticUnsupported
from test_piece_later_replies import _make_piece, _request


SCENES = (
    '静かな場所で集中したかったし、資料も必要だったので、私は図書館で勉強した。いや、資料が必要だったんじゃなくて、家では集中できなかった。',
    '翌朝が早かったし、疲れていたので、私は早めに寝た。正確には、疲れていたのではなく、頭が痛かった。',
    '食費を節約したかったし、冷蔵庫に野菜も残っていたので、私は夕飯を作った。食費を節約したかったからではなく、料理を楽しみたかったからだ。',
    '雨が強かったし、荷物も重かったので、私は電車で通勤した。訂正、雨が強かったのではなく、風が強かった。荷物が重かったのではなく、自転車が壊れていた。',
    '時間があったし、外の空気を吸いたかったので、私は海沿いを歩いた。時間があったんじゃなくて、気分転換をしたかった。外の空気を吸いたかったんじゃなくて、海を見たかった。',
    'お腹が空いていたし、体も冷えていたので、私はスープを作った。訂正、体が冷えていたのではなく、野菜が余っていた。訂正、お腹が空いていたのではなく、温かいものを食べたかった。',
    '仕事が忙しかったし、雨も強かったので、私は洗濯物を乾燥機にかけた。仕事が忙しかったのではなく、時間がなかった。再訂正、時間がなかったのではなく、早く乾かしたかった。',
    '集中したかったし、席も空いていたので、私はカフェで本を読んだ。いや、集中したかったんじゃなくて、気分転換をしたかった。いや、気分転換をしたかったんじゃなくて、一人になりたかった。',
    '時間がなかったし、風も強かったので、私はタクシーで帰った。訂正、風が強かったのではなく、雪が強かった。再訂正、雪が強かったのではなく、足を痛めていた。',
)


@pytest.mark.parametrize('index,boundary', [
    (index, boundary) for index, scene in enumerate(SCENES)
    for boundary in range(scene.count('。'))
])
def test_daily_decision_keeps_edits_in_written_order(index, boundary):
    sentences = [text + '。' for text in SCENES[index][:-1].split('。')]
    # Zero means one field. Otherwise the split is after this many sentences.
    split = boundary or len(sentences)
    memo, action = ''.join(sentences[:split]), ''.join(sentences[split:])
    tier = ('free', 'plus', 'premium')[(index + boundary) % 3]
    request = _request(memo, action, tier)
    slots = {'memo_0': memo}
    if action:
        assert saved_request_and_reply(memo, action)
        slots['memo_action_1'] = action
    assert _make_piece(request, slots) == '\n\n'.join(slots.values())
    with pytest.raises(ValueError):
        _make_piece(request, {'memo_0': sentences[0]})
    if len(sentences[split:]) > 1:
        with pytest.raises(ValueError):
            _make_piece(request, {**slots, 'memo_action_1': ''.join(reversed(sentences[split:]))})


def test_edit_each_reason_then_revisit_the_first():
    memo = '体力が残っていたし、時間もあったので、僕は河川敷を走った。'
    action = ('時間があったからじゃなくて、体を動かしたかったから。'
              '正しくは、体力が残っていたのではなく、気分転換をしたかった。'
              'いや、体を動かしたかったんじゃなくて、外の空気を吸いたかった。')
    assert saved_request_and_reply(memo, action)
    request = _request(memo, action, 'premium')
    assert _make_piece(request, dict(memo_0=memo, memo_action_1=action)) == memo + '\n\n' + action
    with pytest.raises(ValueError):
        _make_piece(request, dict(memo_0=memo, memo_action_1=action.partition('。')[2]))


@pytest.mark.parametrize('edit', (
    'いや、疲れていたんじゃなくて、妹が料理を楽しみたかった。',
    '疲れていたのではなく、料理を楽しみたかったと友人が言った。',
    '疲れていたのではなく、料理を楽しみたかったらしい。',
    '疲れていたのではなく、料理を楽しみたかった。いや、疲れていたんじゃなくて、気分転換をしたかった。',
    '時間がなかったのではなく、疲れていた。',
    '疲れていたからではなく、時間がなかったからだ。',
    '疲れていたんじゃなくて、疲れていた。',
    '予定がなかったのではなく、気分転換をしたかった。',
    '片方の理由ではなく、気分転換をしたかった。',
    '正しくは、時間がなかったのではなく、気分転換をしたかった。これは作り話だった。',
    '正しくは、時間がなかったのではなく、気分転換をしたかった。撤回した。',
    '時間がなかったのではなく、気分転換をしたかった。もう一つも訂正。',
))
def test_unbound_edit_cannot_leave_the_superseded_memo_as_the_piece(edit):
    memo = '疲れていたし、時間もなかったので、私は夕飯を作った。'
    assert not saved_request_and_reply(memo, edit)
    with pytest.raises(PieceSemanticUnsupported, match='piece_model_unresolved_revision'):
        _make_piece(_request(memo, edit, 'plus'), {'memo_0': memo})


@pytest.mark.parametrize('actor', ('友人が', '父は', '私と姉は', '私の代わりに弟が'))
def test_another_person_is_not_the_author_of_the_daily_action(actor):
    memo = f'時間があったし、席も空いていたので、{actor}喫茶店で本を読んだ。'
    action = '時間があったのではなく、気分転換をしたかった。'
    assert not saved_request_and_reply(memo, action)
