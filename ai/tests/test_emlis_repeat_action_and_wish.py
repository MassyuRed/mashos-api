from dataclasses import replace
import json
import pytest
from test_emlis_ordinary_scene import diary, respectful_observation

OPEN = '古い映像を再生したら祖母の声が入っていた。'
ACT = '嬉しくて何回も再生した。'
DRAFT = '何回も再生したくなるほど、大切な時間だったのですね。'


def received(memo, draft=DRAFT, **kwargs):
    return respectful_observation(draft, diary(memo, **kwargs), initial=True)


@pytest.mark.parametrize('last', ['何回も再生した', '何度も巻き戻して聞いた', '何度も巻き戻して聞きたい'])
def test_completed_replay_and_wanted_replay_are_different(last):
    result = received(OPEN + 'うれしくて' + last + '。', strength='strong')
    assert '「' + last + '」' in result and '声が入っていた' in result
    assert '大切' not in result and 'Emlis' in result and '再生したくなる' not in result


@pytest.mark.parametrize('other', ['弟が嬉しくて何回も再生した。', '嬉しくて何回も再生したかった。',
    '嬉しくて何回も再生したと聞いた。', '「嬉しくて何回も再生した」と兄が言った。',
    '嬉しくて何回も再生した。今のは母の話。', '嬉しくて何回も再生したという夢だった。'])
def test_declines_attribution_conflicts_and_qualified_desires(other):
    assert received(OPEN + other) == DRAFT


def test_do_not_replace_good_draft_or_other_sources():
    memo = OPEN + ACT
    good = '何回も再生したほどうれしかったんですね。'
    assert received(memo, good) == good
    assert received(memo, history=True) == DRAFT
    assert received(memo, action='聞いたのは弟だった。') == DRAFT
    req = diary(memo)
    writer = json.loads(req.writer_material_json)
    writer['records'][0]['active_fields'][0]['text'] = '別の出来事。'
    for other in (replace(req, writer_material_json=json.dumps(writer)), replace(req, eius_context_json='{}')):
        assert respectful_observation(DRAFT, other, initial=True) == DRAFT
    assert respectful_observation(DRAFT, req, initial=False) == DRAFT


def test_first_experience_does_not_need_a_value_judgment():
    memo = '自分の作品が初めて雑誌に載った。うれしくて何度もページを開いた。'
    result = received(memo, '特別なものになったんですね。', strength='strong')
    assert 'ご自身の作品が初めて雑誌に載った' in result
    assert '「何度もページを開いた」' in result and '特別' not in result
