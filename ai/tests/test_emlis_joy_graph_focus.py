"""A shared emotion can be compared without conflating the two activities."""
from dataclasses import replace

import pytest

from cocolon_meaning_experience_engine.kokoro_history import shared_joy_comparison
from test_emlis_kokoro_shared_joy import _reading_pair


def _selection(lead, activity, *, prior='', now='medium', before='strong', edit=None):
    def amend(s, w, c):
        for index, (row, memo, strength) in enumerate((
            (s['current'], f'{lead}。いつもどおり二人で{activity}ことがうれしかった。', now),
            (s['past_user_records'][0]['original'], f'工房で練習した。一人で{prior}ことがうれしかった。', before),
        )):
            v = w['records'][index]
            row['memo'] = v['active_fields'][0]['text'] = memo
            row['emotion_details'][0]['strength'] = strength
        c.update(previous={'喜び': before}, current={'喜び': now})
        if not prior:
            s['past_user_records'] = []
            w['records'] = w['records'][:1]
        if edit:
            edit(s, w, c)

    chart, material, draft = _reading_pair(amend)
    if not prior:
        material = replace(material, eius_record_ids=())
    return chart, material, replace(draft, text=f'海さん、\nいつも通り二人で{activity}ことがうれしかったのですね。')


@pytest.mark.parametrize('previous,current', [
    ('木を運べた', '木を削れた'), ('絵本を選べた', '絵本を読めた'), ('布を染めた', '糸を染めた'),
])
def test_two_activities_compare_only_the_selection(previous, current):
    chart, material, draft = _selection('工房で誘うのを少しためらった', current, prior=previous)
    expected = ('海さん、\n同じ日の前の入力では、喜びを今回より一段強く記録していましたね。'
                f'工房で誘うのを少しためらったあとの「いつもどおり二人で{current}」という喜びが、Emlisにも伝わってきました。')
    assert shared_joy_comparison(chart, material, draft) == expected
    # Even if the candidate mixed in a claim about the previous activity, do
    # not use it to infer a connection, a reason, or a preference.
    mixed = replace(draft, text=draft.text + f'以前一人で{previous}おかげですね。')
    assert shared_joy_comparison(chart, material, mixed) == expected
    for change in (dict(eius_record_ids=()), dict(eius_reread=True), dict(brief_free_turn=True)):
        assert shared_joy_comparison(chart, replace(material, **change), draft) is None


@pytest.mark.parametrize('edit', [
    lambda s, w, c: s['past_user_records'][0]['original'].update(is_secret=True),
    lambda s, w, c: s['past_user_records'][0].update(answers=['補足']),
    lambda s, w, c: s['past_user_records'][0].update(interpretation_corrections=['訂正']),
    lambda s, w, c: w['records'][1].update(active_state='PENDING'),
    lambda s, w, c: w['records'][1]['active_fields'][0].update(text='編集後'),
    lambda s, w, c: w['records'][0].update(source_updates=['編集']),
    lambda s, w, c: c.update(source_id='different'),
    lambda s, w, c: c.update(same_day=False),
    lambda s, w, c: c.update(previous={'喜び': 'weak'}),
])
def test_unconfirmed_history_does_not_become_chart_only(edit):
    pair = _selection('工房で誘うのを少しためらった', '木を削れた', prior='木を運べた', edit=edit)
    assert shared_joy_comparison(*pair) is None


@pytest.mark.parametrize('strength,before,word', [
    ('weak', 'strong', '少し'), ('strong', 'weak', 'とても'), ('medium', 'strong', ''),
])
def test_only_a_chart_keeps_the_date_and_degree_on_the_right_clauses(strength, before, word):
    chart, material, draft = _selection('今朝は工房で声をかけるのを迷った', '器を磨けた', now=strength, before=before)
    body = shared_joy_comparison(chart, material, draft)
    assert '今朝は工房で声をかけるのを迷った' in body and '二人で器を磨けた' in body
    assert body.count('今朝') == 1 and '声をかけた' not in body and '一人で' not in body
    assert body.index('記録') < body.index('二人で器を磨けた') < body.index('Emlis')
    if word:
        assert word + 'うれしかったんですね' in body and '二段' in body
