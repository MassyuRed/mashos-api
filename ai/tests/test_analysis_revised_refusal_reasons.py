"""A correction to a reason does not change an actual refusal or a separate occasion."""
from copy import deepcopy
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.acceptance_reasons import (
    REFUSAL_EDGE, accepted_choice, comparison, single_acceptance,
)
from test_analysis_consultation_turns import _save

FIRST = ('寝不足だったし、予定が重なっていたので、私は朝市の手伝いを断った。'
         '訂正、寝不足だったのではなく、足が痛かった。'
         'もう一つ訂正、予定が重なっていたのではなく、家族の送迎があった。')
SECOND = ('足が痛かったし、車が使えなかったので、私は朝市の手伝いを断った。'
          '訂正、車が使えなかったのではなく、雨が強かった。')
REMOVED = ('寝不足だった', '予定が重なっていた', '車が使えなかった')
SHARED = '足が痛かった'
FAMILY = '家族の送迎があった'
RAIN = '雨が強かった'


@pytest.mark.parametrize('records', [(FIRST, SECOND), (SECOND, FIRST)])
def test_the_same_refusal_has_one_common_and_one_distinct_reason_per_record(records):
    saved = _save(tuple((text, '') for text in records), reading='acceptance_reasons')
    before = deepcopy(saved)
    assert [node['explanation'] for node in saved['nodes']] == list(records)
    for tier in ('plus', 'premium', 'free', 'plus'):
        graph, body = map_projection_for_plan(saved, tier)
        assert '朝市の手伝いを断った' in body and '引き受け' not in body
        assert all(reason not in json.dumps(graph, ensure_ascii=False) for reason in REMOVED)
        assert len(graph['edges']) == 1 and graph['edges'][0]['label'] == REFUSAL_EDGE
        if tier == 'free':
            continue
        assert all(word in body for word in (SHARED, FAMILY, RAIN))
        assert '共通' in body
        assert ('二つの理由を書き直し' in body) is (tier == 'premium')
        if tier == 'premium':
            assert '「足が痛かった」という理由はそのままに' in body
            assert '「雨が強かった」と書き直しています' in body
        for node, text in zip(graph['nodes'], records, strict=True):
            expected, other = (FAMILY, RAIN) if text == FIRST else (RAIN, FAMILY)
            assert node['title'] == SHARED + '／' + expected
            assert expected in node['explanation'] and other not in str(node)
            assert node['context'] == (['断った理由', node['title']] if tier == 'premium' else [])
    assert saved == before


@pytest.mark.parametrize('note, actual', [
    (FIRST, (SHARED, FAMILY)),
    (FIRST.replace('訂正、寝不足だったのではなく、', '訂正、一つ目の理由は、')
          .replace('もう一つ訂正、予定が重なっていたのではなく、', '訂正、二つ目の理由は、'), (SHARED, FAMILY)),
    (SECOND.replace('訂正、', '言い直すと、'), (SHARED, RAIN)),
    (SECOND.replace('訂正、車が使えなかったのではなく、雨が強かった。',
                    '車が使えなかったからではなく、雨が強かったからです。'), (SHARED, RAIN)),
    ('私は清掃当番を断りました。先約があったし、翌朝が早かったからです。'
     '訂正、先約があったのではなく、体調が悪かった。', ('体調が悪かった', '翌朝が早かった')),
    ('時間がなかったし、先約もあったので、私は朝の見守りを断った。'
     '朝の見守りを断った理由は先約があったからではなく、通院の予定があったからです。',
     ('時間がなかった', '通院の予定があった')),
    ('友人から町内会の清掃を頼まれた。時間もなかったし、腰が痛かったので、私は断った。'
     '訂正、時間がなかったのではなく、寝不足だった。再訂正、寝不足だったのではなく、雨が強かった。',
     (RAIN, '腰が痛かった')),
])
def test_single_refusal_does_not_need_another_event_and_binds_each_current_reason(note, actual):
    saved = _save(((note, ''),), reading='acceptance_reasons')
    for tier in ('plus', 'premium'):
        graph, body = map_projection_for_plan(saved, tier)
        node, = graph['nodes']
        assert node['title'] == '／'.join(actual)
        assert not graph['edges']
        assert all(word in body and word in node['explanation'] for word in actual)
        assert '引き受け' not in str(graph)
        assert '断った理由' in body
        if tier == 'premium':
            assert node['context'] == ['断った理由', node['title']]


@pytest.mark.parametrize('invalid', [
    FIRST.replace('私は', '家族が'),
    FIRST.replace('私は', '先輩は'),
    FIRST.replace('断った。', '断りたかった。'),
    FIRST.replace('断った。', '断らなかった。'),
    FIRST.replace('足が痛かった', '妹は足が痛かった'),
    FIRST.replace('予定が重なっていたのではなく', '先約があったのではなく'),
    FIRST.replace('予定が重なっていたのではなく', '足が痛かったのではなく'),
    FIRST.replace('もう一つ訂正、', '妹が訂正、'),
    FIRST.replace('寝不足だったし', '予定が重なっていたし'),
    SECOND.replace('訂正、車が使えなかったのではなく、', '訂正、理由は、'),
    SECOND.replace('雨が強かった', '雨が強かったらしい'),
    SECOND.replace('訂正、車が使えなかったのではなく、', '受付を断った理由は車が使えなかったからではなく、')
          .replace('雨が強かった。', '雨が強かったからです。'),
    SECOND.replace('雨が強かった', '足も痛かった'),
    SECOND + '訂正、車が使えなかったのではなく、風が強かった。',
    SECOND + '本当は引き受けました。',
])
def test_wrong_actor_reason_or_target_is_not_a_reply_revision(invalid):
    assert not single_acceptance(invalid)
    assert not comparison((FIRST, invalid))


def test_boundary_between_an_accepted_and_a_declined_task_is_not_ignored():
    assert not comparison((FIRST, SECOND.replace('断った', '引き受けた')))
    assert not comparison((FIRST, SECOND.replace('朝市の手伝い', '運動会の手伝い')))


def test_must_cite_every_correction_and_preserve_the_owner():
    field = dict(field=11, source_role='ORIGINAL_INPUT', text=FIRST)
    def selected(*quotes):
        return accepted_choice(3, {'memo': (field, FIRST)}, {11: quotes})
    original, changed, other = FIRST.rstrip('。').split('。')
    assert selected(('RECORDED', original), ('RECORDED', changed), ('RECORDED', other))
    assert not selected(('RECORDED', original), ('RECORDED', changed))
    assert not selected(('RECORDED', original), ('RECORDED', other))
    assert not selected(('PERSON_WISH', original), ('RECORDED', changed), ('RECORDED', other))
    assert not selected((None, FIRST))
    field['source_role'] = 'SUPPLEMENTAL_ANSWER'
    assert not selected(('RECORDED', FIRST))


@pytest.mark.parametrize('reading', ['recorded_context', 'shared_action', 'acceptance_reasons', 'paired_requests'])
def test_no_shorter_reading_can_restore_a_superseded_reason(reading):
    from test_analysis_ordinary_structures import _recorded_pairs

    unclear = FIRST.replace('予定が重なっていたのではなく', '体調が悪かったのではなく')
    assert not _recorded_pairs(((unclear, ''), (SECOND, '')), reading)
    for item in _recorded_pairs(((FIRST, ''), (SECOND, '')), reading):
        assert item['connection'][1] == REFUSAL_EDGE
        assert not any(reason in str(item['visible']) for reason in REMOVED)


def test_previous_acceptance_with_a_shared_reason_still_matches_the_saved_axis():
    action = '時間もあったので、私は収穫祭の受付を引き受けた。'
    records = ('郷土料理を学びたかったし、' + action + '訂正、郷土料理を学びたかったのではなく、地域の活動を支えたかった。',
               '写真を撮りたかったし、' + action)
    branches = comparison(records)
    assert branches['criterion'] == 'どちらも収穫祭の受付を引き受けていますが、その理由は異なります。'
    assert branches['description'] == (branches['criterion'] + '一方では「地域の活動を支えたかった」と「時間もあった」、'
                                       'もう一方では「写真を撮りたかった」と「時間もあった」と書いています。')
    assert '共通する理由は「時間もあった」です。' in branches['detail']
    assert '郷土料理' not in str(branches)
