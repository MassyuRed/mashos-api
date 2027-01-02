"""Synthetic diaries. Instruction changes must preserve the unmodified writer material."""
from dataclasses import replace
import json

import pytest

from cocolon_meaning_experience_engine import diary_attention as diary, joy_context as joy
from test_emlis_joy_context import context, guide


def attempt(**changes):
    fields = dict(memo='最後まで通せた。ほんとに嬉しい！', event='初めて片手で演奏できた。', strength='strong',
                  previous='まだ途中まで。昨日は出だしだけ。', action='片手で演奏する練習をした。')
    return guide(*context(**dict(fields, **changes))) or ''


def test_relative_day_is_scoped_to_earlier_record():
    assert joy._EARLIER_DAY in attempt()
    assert '演奏' not in attempt()


@pytest.mark.parametrize('changes', [
    dict(previous='昨日は固かったけど、今日は嬉しい。', action='粘土をこねる練習をした。'),
    dict(event='初めて高い音を出すことができた。', action='高い跳び箱の練習をした。'),
    dict(event='美咲が初めて片手で演奏できた。'),
    dict(event='公園で初めて自転車に乗るのに成功。', action='公園で笛の練習をした。'),
    dict(same_day=True), dict(previous='一昨日は出だしだけ。'), dict(strength='weak'),
    dict(event='カナが初めて片手で演奏できた。'),
    dict(event='母が初めて片手で演奏できた。'), dict(event='初めて片手で演奏できたらいいな。'),
    dict(event='初めて片手で演奏できた。昨日はできなかった。'),
    dict(previous='「昨日は出だしだけ」と先生が言った。'), dict(action='粘土をこねる練習をした。'),
    dict(action='片手で演奏した。'),
])
def test_no_unbound_comparison(changes):
    assert joy._EARLIER_DAY not in attempt(**changes)


def agreement(*, tail='そこ私も！', same_day=False, conflict=False, stale=False, private=False):
    source, request = context(f'ユウが「終わりの和音が好き」って。{tail}ちょっと嬉しい。', 'ユウと公演を聴いた。',
                              previous='冒頭が楽しい。', action='家で昔の録音を聴いた。', same_day=same_day)
    writer = json.loads(request.writer_material_json)
    prior = writer['records'][1]
    prior['unknowns'] = [dict(scope='SOURCE_SCOPE', reason='UNSUPPORTED_OR_UNCERTAIN_SOURCE_SCOPE')]
    if conflict:
        prior['conflicts'] = [{}]
    if stale:
        writer['records'][0]['active_fields'][0]['text'] = '別の記録'
    if private:
        source['past_user_records'][0]['original']['is_secret'] = True
    return guide(source, replace(request, material_json=json.dumps(source), writer_material_json=json.dumps(writer)))


def test_uncertain_prior_cannot_identify_the_current_object():
    assert joy._CURRENT_ONLY in agreement()
    assert not agreement(conflict=True)
    assert not agreement(stale=True)
    assert not agreement(private=True)
    assert not agreement(same_day=True)
    assert not agreement(tail='そこ私も違うと思う。')


_MEMO = 'そろそろ帰る準備をしていた時に友達から「もう一曲だけ弾きませんか？」と言われた。私もちょうど演奏を続けたいところで、少し嬉しかった。'


def invitation(memo=_MEMO, strength='weak', single=True):
    _, request = context(memo, '一度片づけた楽器をもう一度出して、二人で一緒に演奏した。', strength, single=single)
    messages = [dict(role='system', content='before'), dict(role='user', content=request.writer_material_json)]
    result = diary.guide(messages, request)
    if diary._INVITATION in result[0]['content']:
        assert result[1]['content'] == diary.present(json.loads(request.writer_material_json))
        return True


def test_degree_belongs_to_writer_outside_question():
    assert invitation()
    assert not invitation(strength='strong')
    assert not invitation(single=False)
    assert not invitation(_MEMO.replace('私も', '妹も'))
    assert not invitation(_MEMO.replace('友達から', '妹が友達から'))
    assert not invitation(_MEMO.replace('続けたい', 'やめたい'))
    assert not invitation(_MEMO.replace('少し', 'とても'))
    assert not invitation(_MEMO.replace('もう一曲だけ弾き', '帰り'))
    assert not invitation(_MEMO.replace('もう一曲だけ', '指示通りに'))
