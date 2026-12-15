"""Compare named requests or invitations only when the stated reason carries across topics."""
import pytest

from test_analysis_ordinary_structures import _choices_for_view, _recorded_pairs, map_projection_for_plan


INVITATIONS = (
    ('友人から映画に誘われた。見たかったけど、翌朝が早かったので', '断った。'),
    ('同僚から夕食に誘われた。行きたかったけど、翌朝が早かったから', '返事を保留した。'),
)
REQUESTS = (
    ('仕事では、上司から受付を頼まれた。先約があったので', '断った。'),
    ('私生活では、友達に引っ越しの手伝いを頼まれた。先約があったから', '返事を保留した。'),
)
SHARED_AIM = (
    ('友人から映画に誘われた。先にした約束を守りたかったので', '断った。'),
    ('同僚から食事に誘われた。先にした約束を守りたかったから', '返事を保留した。'),
)
COMPETING_REASONS = (
    ('同僚から会議の進行を頼まれた。引き受けたかったけど、先約があったので', '断った。'),
    ('上司から受付を頼まれた。役に立ちたかったけど、先約があったので', '返事を保留した。'),
)
SAME_REPLY = (
    ('同僚からランチに誘われた。先約があったので', '断った。'),
    ('親友から旅行に誘われた。先約があったので', '断った。'),
)


@pytest.mark.parametrize('mode,notes,reason', [
    ('invitation_context', INVITATIONS, '翌朝が早かった'),
    ('request_context', REQUESTS, '先約があった'),
    ('invitation_context', SHARED_AIM, '先にした約束を守りたかった'),
    ('request_context', COMPETING_REASONS, '先約があった'),
    ('invitation_context', SAME_REPLY, '先約があった'),
])
def test_each_reply_remains_with_its_own_topic_and_reason(mode, notes, reason):
    saved = _choices_for_view(mode, notes)
    plus, text = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert plus['edges'] == premium['edges'] and len(plus['edges']) == 1
    assert all(not n['context'] for n in plus['nodes'])
    assert text.count(reason) == 2 and detail.count(reason) == 1
    for (thought, action), node in zip(notes, premium['nodes'], strict=True):
        event, rest = thought.split('。')
        assert event in text and event in detail
        if 'けど' in rest:
            want = rest.split('けど')[0]
            assert want in text and want in detail
        assert node['title'] == action[:-1]
        assert node['context'] == ['選んだ理由', thought[:-2]]
        assert node['explanation'] == thought + '、' + action
    assert all(v not in text + detail for v in ('必ず', 'いつも', '行きました', '参加しました'))
    assert map_projection_for_plan(saved, 'plus') == (plus, text)
    saved['nodes'][1]['explanation'] = saved['nodes'][0]['explanation']
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('second', [
    ('同僚から夕食に誘われた。行きたかったけど、翌朝が早かった。', '返事を保留した。'),
    ('同僚から夕食に誘われた。翌朝が早かったけど、行きたかったので', '誘いに応じた。'),
    ('同僚から夕食に誘われた。翌朝が早いかもしれないので', '断った。'),
    ('同僚から夕食に誘われた。母は翌朝が早かったので', '断った。'),
    ('同僚から夕食に誘われた。翌朝が早かったから', '姉が断った。'),
    ('同僚から夕食に誘われた。翌朝が早かったので', '旅行を断った。'),
    ('同僚から夕食に誘われた。翌朝が早かったので', '断るつもりだった。'),
])
def test_similar_words_or_another_person_are_not_shared_grounds(second):
    assert not _recorded_pairs((INVITATIONS[0], second), 'invitation_context')
