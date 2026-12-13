"""The earlier record can supply a selection, not the reason for a feeling."""
import json
from uuid import uuid4

import pytest

from cocolon_meaning_experience_engine.natural_reply import _receive_separate_selections
from test_emlis_combined_answer_reception import _replay
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_q2_application import run


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('joy,worry', [('strong', 'weak'), ('weak', 'strong')])
def test_mixed_degrees_in_the_reply_do_not_change_the_subjects(natural_questions, qdb, monkeypatch, tier, joy, worry):
    memo = '作品展に出せるのがうれしい。会場まで一人で運べるか心配。'
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    levels = {'喜び': joy, '不安': worry}
    assert 'code' not in qdb.query(
        'update public.emotions set memo_action=$2, category=$3, emotions=$4, emotion_details=$5 where id=$1',
        [parent, '台車の幅を測った。', ['趣味'], list(levels),
         json.dumps([dict(type=name, strength=degree) for name, degree in levels.items()])])
    calls, reads = [], []
    owner = _replay(monkeypatch, '台車の幅を測ったことで不安は消えたのですね。作品展への喜びが伝わります。', calls)
    available = True
    prior = str(uuid4())

    async def chart(user_id, before, *, current_record, source_id=None, **kwargs):
        assert user_id == user and current_record['id'] == parent and source_id in (None, prior)
        reads.append(source_id)
        if available:
            return dict(version='emlis.kokoro.comparison.v1', revision='c' * 64, source_id=prior,
                        same_day=False, previous={'不安': joy, '喜び': worry}, current=levels)

    owner.kokoro_comparison_source = chart
    result = run(owner.start(user, parent))
    assert result['state'] == 'COMPLETED' and run(owner.get(user, parent)) == result
    text = result['current_observation']['text']
    assert ('作品展に出せるのがとてもうれしい' if joy == 'strong' else '作品展に出せるのが少しうれしい') in text
    assert ('運べるか、少し心配' if joy == 'strong' else '運べるか、とても心配') in text
    assert '消えた' not in text and 'Emlis' in text
    assert bool(reads) == ('前日' in text) == (tier != 'free')
    if tier != 'free':
        assert ('不安が弱く、喜びが強く' if joy == 'strong' else '喜びが弱く、不安が強く') in text
    available = False
    revised = run(owner.get(user, parent))['current_observation']['text']
    assert '前日' not in revised and '運べるか' in revised and len(calls) == 1


def test_two_craft_selections_do_not_establish_a_day_or_a_change_in_outlook():
    current = dict(memo='陶芸教室で器を作りました。今回は白い土を選びました。少し安心しました。',
                   memo_action='替えの刃が店頭受取の対象だったので、私は削りべらを買いました。',
                   category=['趣味'], emotions=['平穏'], created_at='2026-12-01T09:00:00Z')
    previous = dict(current, memo='陶芸教室で器を作りました。前回は赤い土を選びました。',
                    created_at='2026-12-01T08:00:00Z')
    other = dict(previous, memo='', memo_action='替えの刃が店頭受取の対象ではなかったので、私は削りべらを買いませんでした。')
    draft = '昨日は赤い土を選んで、白い土を選んだことで気持ちが変わりましたね。'
    text = _receive_separate_selections(current, [dict(original=other), dict(original=previous)], draft)
    assert '前回は赤い土を、今回は白い土を選んだ' in text and '少し安心' in text
    assert '削りべらを買った' in text and '昨日' not in text and '変わ' not in text
    for invalid in [dict(previous, created_at=current['created_at']), dict(previous, memo_action=other['memo_action']),
                    dict(previous, memo='姉は赤い土を選びました。')]:
        assert _receive_separate_selections(current, [dict(original=invalid)], draft) is None
    assert _receive_separate_selections(current, [dict(original=previous)], '今回は白い土を選んだんですね。') is None
