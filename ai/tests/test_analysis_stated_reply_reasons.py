"""A wish or a circumstance explains the named reply, not completion of the work."""
from copy import deepcopy
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.acceptance_reasons import (
    REASON_REPLY_EDGE, accepted_choice, comparison, single_acceptance, single_record_reply,
)
from test_analysis_consultation_turns import _save


RAIN = '雨が強かったため、私は河川敷の清掃を断った。'
HOST = '私は朗読会の司会を引き受けた。大勢の前で話してみたかったからだ。'
BIKE = '僕が駅伝の撮影を断ったのは、自転車が使えなかったからだ。'
MEET = '私は新しい人と知り合いたかったので、交流会の受付を引き受けた。'
WIND = '私は風が強かったので、野鳥観察会の案内を断った。'
LEARN = '私は鳥の名前を覚えたかったので、野鳥観察会の案内を引き受けた。'
TRY = '私は会場でアナウンスをやりたかったので、朗読会の司会を引き受けた。'
AVOID = '私は声を出したくなかったので、朗読会の司会を断った。'


@pytest.mark.parametrize('text, task, why, choice, polite, invented', [
    (RAIN, '河川敷の清掃', '雨が強かった', '断った', '断りました', '清掃が中止'),
    (HOST, '朗読会の司会', '大勢の前で話してみたかった', '引き受けた', '引き受けました', '話してみたので'),
    (BIKE, '駅伝の撮影', '自転車が使えなかった', '断った', '断りました', '自転車が壊れた'),
    (MEET, '交流会の受付', '新しい人と知り合いたかった', '引き受けた', '引き受けました', '知り合った'),
    (TRY, '朗読会の司会', '会場でアナウンスをやりたかった', '引き受けた', '引き受けました', 'アナウンスをやった'),
    (AVOID, '朗読会の司会', '声を出したくなかった', '断った', '断りました', '声が出なかった'),
    ('わたしは疲れていたため撮影を断りました。', '撮影', '疲れていた', '断った', '断りました', '体調が悪い'),
    ('僕は人前で話すことに興味があったので、発表会の司会を引き受けた。',
     '発表会の司会', '人前で話すことに興味があった', '引き受けた', '引き受けました', '人前で話した'),
])
def test_the_same_recorded_reason_and_decision_are_visible_in_text_and_diagram(text, task, why, choice, polite, invented):
    saved = _save(((text, ''),), reading='acceptance_reasons')
    stored = json.loads(json.dumps(saved, ensure_ascii=False))
    assert stored['nodes'][0]['explanation'] == text
    for tier in ('plus', 'premium', 'plus'):
        graph, body = map_projection_for_plan(stored, tier)
        axis, = graph['overview']['primary_structures']
        node, = graph['nodes']
        assert axis['scope'] == 'in_this_record' and axis['node_refs'] == [node['node_ref']]
        assert not graph['edges'] and node['evidence_badge_count'] == 1
        assert node['title'] == f'{why}ので、{task}を{choice}'
        assert all(word in node['explanation'] for word in (task, why))
        assert all(word not in body + str(graph) for word in (invented, 'いつも', '傾向', '時間の都合', '訂正'))
        if tier == 'premium':
            assert body.endswith(f'{task}を{choice}のは、{why}からです。')
            assert node['context'] == ['理由と返事', node['title']]
        else:
            assert body.endswith(f'{task}を{polite}。理由として「{why}」と書いています。')
            assert not node['context']
    assert saved == stored


@pytest.mark.parametrize('notes, accepted, declined', [
    ((WIND, LEARN), '鳥の名前を覚えたかった', '風が強かった'),
    ((LEARN, WIND), '鳥の名前を覚えたかった', '風が強かった'),
    ((TRY, AVOID), '会場でアナウンスをやりたかった', '声を出したくなかった'),
    ((LEARN, WIND.replace('風が強かった', '仕事が長引いた')), '鳥の名前を覚えたかった', '仕事が長引いた'),
])
def test_a_personal_wish_and_another_reason_belong_to_their_respective_replies(notes, accepted, declined):
    saved = _save(tuple((text, '') for text in notes), reading='acceptance_reasons')
    before = deepcopy(saved)
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert brief.endswith(f'{accepted}ので引き受け、{declined}ので断りました。')
    assert f'引き受けたのは、{accepted}からです。' in detail
    assert detail.endswith(f'{declined}ので断りました。')
    assert '時間の都合' not in brief + detail
    assert plus['edges'] == premium['edges']
    for graph in (plus, premium):
        edge, = graph['edges']
        assert edge['label'] == REASON_REPLY_EDGE
        assert [edge['from_ref'], edge['to_ref']] == graph['accessibility_linear_order']
        for note, node in zip(notes, graph['nodes'], strict=True):
            this, other = (accepted, declined) if accepted in note else (declined, accepted)
            assert note == node['explanation'] and this in node['title'] and other not in str(node)
            assert node['context'] == (['理由と返事', node['title']] if graph is premium else [])
    assert saved == before
    saved['nodes'][0]['explanation'] = notes[1]
    assert map_projection_for_plan(saved, 'plus') == map_projection_for_plan(saved, 'premium')


@pytest.mark.parametrize('text', [
    RAIN.replace('私は', ''), RAIN.replace('私は', '隣人が'), RAIN.replace('ため', 'とき'),
    RAIN.replace('ため', 'らしいので'), RAIN.replace('ため、', '。'),
    RAIN.replace('断った', '断らなかった'), RAIN.replace('断った', '断ろうとした'),
    RAIN + '訂正、実際には引き受けました。', '例として、' + RAIN,
    HOST.replace('私は', '姉は'), HOST.replace('からだ', ''), HOST.replace('。大勢', '。弟が大勢'),
    HOST.replace('引き受けた。', '引き受けたかった。'), HOST.replace('。大勢', '。ほかの予定もあった。大勢'),
    HOST.replace('話してみたかった', '話してみたかったらしい'),
    BIKE.replace('僕が', '監督が'), BIKE.replace('からだ', 'かもしれないからだ'),
    MEET.replace('私は', '友人は'), MEET.replace('知り合いたかった', '知り合いたがっていた'),
    MEET.replace('受付を引き受けた。', '受付を引き受ける予定だ。'),
    TRY.replace('私は', '私は妹が'), TRY.replace('やりたかった', 'やりたかったと聞いた'),
    AVOID.replace('声を', '同僚が声を'), AVOID.replace('断った。', '断りたかった。'),
    '「' + AVOID + '」と先輩が言った。', 'もし' + TRY,
])
def test_unconfirmed_choice_reason_or_other_speaker_is_not_an_independent_decision(text):
    assert not single_acceptance(text)


@pytest.mark.parametrize('other', [
    WIND.replace('野鳥観察会の案内', '野鳥観察会の撮影'),
    WIND.replace('私は', '先輩が'), WIND.replace('風が強かった', '鳥の名前を覚えたかった'),
    WIND.replace('断った', '断ろうとした'), WIND + '本当は引き受けた。', LEARN,
])
def test_same_task_and_distinct_reasons_are_both_required_for_opposite_replies(other):
    assert not comparison((other, LEARN))


def test_a_wish_can_explain_the_decision_but_cannot_itself_confirm_that_decision():
    field = dict(field=7, source_role='ORIGINAL_INPUT', text=HOST)
    action, _, why = HOST.partition('。')

    def choose(*quotes):
        return accepted_choice(1, {'memo': (field, HOST)}, {7: quotes})

    assert choose(('RECORDED', action + '。'), ('PERSON_WISH', why))
    assert not choose(('PERSON_WISH', HOST))
    assert not choose(('PERSON_WISH', action + '。'), ('RECORDED', why))
    assert not choose(('RECORDED', action + '。'))
    assert not choose(('RECORDED', why))
    assert not choose(('RECORDED', action + '。'), ('PERSON_WISH', '別の理由だったからだ。'))
    field.update(fragment_is_complete_field=False)
    assert not choose(('RECORDED', HOST))


@pytest.mark.parametrize('reason,action,why,reply', [
    ('自転車が使えなかったので、', '私は駅伝の撮影を断った。', '自転車が使えなかった', '駅伝の撮影を断った'),
    ('会場でアナウンスをやりたかったので、', '私は朗読会の司会を引き受けた。', '会場でアナウンスをやりたかった', '朗読会の司会を引き受けた'),
    ('雨が強かったため、', '私は河川敷の清掃を断った。', '雨が強かった', '河川敷の清掃を断った'),
])
def test_one_sentence_written_across_original_fields_has_one_record_in_text_and_diagram(reason, action, why, reply):
    saved = _save(((reason, action),), reading='acceptance_reasons')
    stored = json.loads(json.dumps(saved, ensure_ascii=False))
    for tier in ('plus', 'premium', 'plus'):
        graph, body = map_projection_for_plan(stored, tier)
        axis, = graph['overview']['primary_structures']
        node, = graph['nodes']
        assert axis['scope'] == 'in_this_record' and axis['node_refs'] == [node['node_ref']]
        assert node['evidence_badge_count'] == 1 and not graph['edges']
        assert stored['nodes'][0]['explanation'] == reason + action
        assert node['title'] == f'{why}ので、{reply}'
        assert node['explanation'] == single_acceptance(reason + action)['description']
        assert body.startswith(f'{reply}理由') and why in body
        if tier == 'premium':
            assert body.endswith(f'{reply}のは、{why}からです。')
    assert saved == stored


def _split(reason='雨が強かったため、', reply='私は河川敷の清掃を断った。'):
    return [dict(field=i, record=1, field_path=k, source_role='ORIGINAL_INPUT', text=t)
            for i, (k, t) in enumerate((('memo', reason), ('memo_action', reply)), 1)]


def _choose(fields, origins=None):
    return accepted_choice(1, {f['field_path']: (f, f['text']) for f in fields},
                           origins or {f['field']: [('RECORDED', f['text'])] for f in fields})


@pytest.mark.parametrize('fields', [
    _split('雨が強かった。'), _split('撮影を断った理由は雨が強かったから、'),
    _split('昨日は雨が強かったので、'), _split('姉が司会をやりたかったので、'),
    _split(reply='友人は清掃を断った。'), _split(reply='昨日は私は河川敷の清掃を断った。'),
    _split(reply='明日私は河川敷の清掃を断る。'), _split(reply='私は河川敷の清掃を断る予定だ。'),
])
def test_two_notes_must_form_one_sentence_about_the_same_decision(fields):
    assert not single_record_reply(fields)
    assert not _choose(fields)


@pytest.mark.parametrize('update', [dict(record=2), dict(field=1), dict(source_role='USER_DEEP_INSIGHT_ANSWER'),
                                    dict(fragment_is_complete_field=False)])
def test_a_split_decision_requires_distinct_complete_inputs_from_one_record(update):
    fields = _split()
    fields[-1].update(update)
    assert not single_record_reply(fields)
    assert not _choose(fields)


def test_both_original_fields_must_be_cited_in_full_without_promoting_a_wish_to_an_action():
    fields = _split()
    reason, action = [f['text'] for f in fields]
    choice = _choose(fields[::-1])
    assert list(choice.roots) == [dict(field=1, quote=reason), dict(field=2, quote=action)]
    assert single_record_reply(fields[::-1]) == single_acceptance(reason + action)
    assert not _choose(fields, {1: [('RECORDED', reason)]})
    assert not _choose(fields, {1: [('RECORDED', reason)], 2: [('PERSON_WISH', action)]})
    assert not _choose(fields, {1: [('RECORDED', reason[:-2])], 2: [('RECORDED', action)]})
    assert not _choose(fields, {1: [('RECORDED', action)], 2: [('RECORDED', reason)]})


@pytest.mark.parametrize('reason,also', [
    ('雨が強かった', '雨も強かった'), ('時間があった', '時間もあった'),
    ('子どもの送迎があった', '子どもの送迎もあった'),
])
def test_a_change_of_particle_does_not_make_the_reasons_different(reason, also):
    declined = f'私は{reason}ので、町内会の清掃を断った。'
    accepted = f'私は{also}ので、町内会の清掃を引き受けた。'
    assert single_acceptance(declined) and single_acceptance(accepted)
    assert not comparison((declined, accepted))


def test_an_ambiguous_future_reply_is_not_a_job_name():
    assert not single_acceptance('私は明日撮影を断った。雨が強かったからだ。')
    fields = _split(reply='私は来週撮影を断った。')
    assert not single_record_reply(fields) and not _choose(fields)
    assert single_acceptance('私は明日の撮影を断った。雨が強かったからだ。')['title'] == '明日の撮影を断った理由'
