from dataclasses import replace
import pytest
from cocolon_meaning_experience_engine.diary_resonance import _apparent_object, receive
from test_emlis_diary_possibility import entry


_EVENT = '砂浜に動物の足跡らしき跡を見つけた。'
_MEMO = '夕べここを歩いていたのかな。'
_DRAFT = '動物の足跡を見つけたんですね。'


@pytest.mark.parametrize('event, draft, expected', [
    (_EVENT, _DRAFT, '動物の足跡らしき跡を見つけたんですね。'),
    ('工房で祖父の署名らしき文字に気づいた。', '祖父の署名を見て、驚いたのですね。', '祖父の署名らしき文字を見て、驚いたのですね。'),
])
def test_preserve_what_was_only_a_resemblance(event, draft, expected):
    req = entry(_MEMO, event, '平穏')
    assert receive(req, draft) == expected
    assert not receive(replace(req, eius_reread=True), draft)
    assert not receive(replace(req, eius_context_json='{}'), draft)


@pytest.mark.parametrize('event, memo, draft', [
    (_EVENT, 'そのあと足跡だとわかった。', _DRAFT),
    (_EVENT, '本当は違った。', _DRAFT),
    (_EVENT, '波の跡だった。', _DRAFT),
    ('妹が' + _EVENT, _MEMO, _DRAFT),
    (_EVENT, _MEMO, '弟が動物の足跡を見つけたんですね。'),
    (_EVENT, _MEMO, '動物の足跡を見つけませんでしたね。'),
    (_EVENT, '「あれは何？」と言った。', _DRAFT),
    (_EVENT, 'その見方は否定された。', _DRAFT),
    (_EVENT, 'そうではない。', _DRAFT),
    (_EVENT, _MEMO, '「動物の足跡を見つけた」と話したのですね。'),
    (_EVENT, _MEMO, '動物の足跡を見つけたわけではないんですね。'),
    (_EVENT, _MEMO, '動物の足跡を見つけたかもしれないんですね。'),
    (_EVENT, _MEMO, '足跡を見て、足跡を調べたのですね。'),
    (_EVENT, _MEMO, '小動物の爪跡を見つけたんですね。'),
    ('砂浜で動物の足跡を見つけた。', _MEMO, _DRAFT),
    ('足跡らしき跡を見つけなかった。', _MEMO, _DRAFT),
    ('弟が「足跡らしき跡を見つけた」と言った。', _MEMO, _DRAFT),
])
def test_no_rewriting_other_claims_or_answers(event, memo, draft):
    assert not _apparent_object(dict(memo_action=event, memo=memo), draft)
