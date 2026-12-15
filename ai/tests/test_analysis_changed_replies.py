"""A reason for changing an answer is not the reason for the first reply."""
import pytest

from test_analysis_ordinary_structures import _choices_for_view, _recorded_pairs, map_projection_for_plan


FILM = (
    ('友人から映画に誘われた。いったん断ったけど、予定が空いたので', '誘いに応じた。'),
    ('友人から映画に誘われた。行くと返事をしたけれど、急用が入ったので', '断った。'),
)
DESK = (
    ('同僚から受付を頼まれた。最初は断ったけど、先約がなくなったので', '引き受けた。'),
    ('同僚から受付を頼まれた。いったん引き受けたけど、急用ができたので', '断った。'),
)


@pytest.mark.parametrize('reading,records,initial,reasons', [
    ('invitation_context', FILM, ('断りました', '行くと返事をしました'), ('予定が空いた', '急用が入った')),
    ('request_context', DESK, ('断りました', '引き受けました'), ('先約がなくなった', '急用ができた')),
])
def test_compare_the_last_reply_and_keep_the_earlier_one_in_the_account(reading, records, initial, reasons):
    saved = _choices_for_view(reading, records)
    plus, summary = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert len(plus['edges']) == 1 and plus['edges'] == premium['edges']
    assert all(not n['context'] for n in plus['nodes'])
    for (thought, action), first, reason, node in zip(records, initial, reasons, premium['nodes'], strict=True):
        assert first in summary and reason in summary and first in detail and reason in detail
        assert node['title'] == action[:-1]
        assert node['explanation'] == thought + '、' + action
        assert node['context'] == ['選んだ理由', reason]
        assert f'{action[:-1]}のは、{reason}からです。' in detail
    assert '行きました' not in summary + detail and '受付をしました' not in summary + detail
    assert map_projection_for_plan(saved, 'plus') == (plus, summary)
    saved['nodes'][1]['explanation'] = saved['nodes'][0]['explanation']
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('context', [
    '断ろうと思ったけど、急用が入ったので',
    '姉が断ったけど、予定が空いたので',
    '断ったけど、姉の予定が空いたので',
    '引き受けたけど、急用が入ったので',
    '断ったけど、予定が空いたらしいので',
    '断ったけど、予定が空いた',
    '断った。その後、予定が空いた。だからと友人が言ったので',
    '返事を保留したが、もし予定が空いたら',
    '行くと返事をした。その後、食事にも誘われた。予定が空いたので',
])
def test_change_requires_own_reply_explicit_link_and_no_second_invitation(context):
    changed = ('友人から映画に誘われた。' + context, '誘いに応じた。')
    assert not _recorded_pairs((FILM[1], changed), 'invitation_context')


@pytest.mark.parametrize('unconfirmed', [None, 0, 1, 2])
def test_each_part_of_the_earlier_reply_is_grounded_in_the_record(unconfirmed):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_choice_evidence import _context_choice

    context = ('同僚から受付を頼まれた。', '最初は断った。', 'その後、先約がなくなったので')
    roots = [dict(field=1, quote=''.join(context)), dict(field=2, quote='引き受けた。')]
    thoughts = {(1, q.rstrip('。')) for q in context}
    events = {(2, '引き受けた')}
    recorded = set(thoughts)
    if unconfirmed is not None:
        recorded.remove((1, context[unconfirmed].rstrip('。')))
    reply = _context_choice(1, roots, thoughts, events, recorded)
    assert bool(reply) == (unconfirmed is None)
