"""Use only the stated reason and completed answer for each incoming request."""
import pytest

from cocolon_meaning_experience_engine.cores.analysis.original_history import read_original_history
from test_analysis_composed_requests import _point_at
from test_analysis_cumulative import OWNER
from test_analysis_independent_reply_reasons import LEND
from test_analysis_reply_anchors import _prepare, reader, service


@pytest.mark.parametrize('rows,accepted', [
    ([
        ('衣装を収納する場所がないので。', '友人から衣装の保管を頼まれた。私は断った。'),
        ('朗読を録音するスペースがあるから。', '先輩から音声の収録を頼まれた。私は引き受けた。'),
        ('その時間なら家にいるので。', '隣人から荷物の受け取りを頼まれた。私は引き受けた。'),
    ], [False, True, True]),
    ([
        ('木材を磨く場所がないので。', '母から棚の修理を頼まれた。私は断った。'),
        ('学校の裁断機が使えるから。', '友人から用紙の加工を頼まれた。私は引き受けた。'),
        ('職場のスキャナーが利用できるので。', '兄に写真の複写を頼まれた。私は引き受けた。'),
    ], [False, True, True]),
    ([
        ('先生から学校新聞に私の俳句を載せてほしいと頼まれた。まだ人に読まれたくないので断った。', ''),
        ('友人から冊子に私の献立を掲載してほしいと頼まれた。会員だけに配るので引き受けた。', ''),
        ('部長から部の文集に私の研究日誌を載せてほしいと頼まれた。自分の字を大勢に見られたくないから断った。', ''),
    ], [False, True, False]),
    ([
        ('父から晩に荷物を運んでほしいと頼まれた。その時間なら実家にいるので引き受けた。', ''),
        ('友人から資料の印刷を頼まれた。夕方なら職場にいないので断った。', ''),
        ('母から夕食後に皿を洗ってほしいと頼まれた。その頃なら家にいるから引き受けた。', ''),
    ], [True, False, True]),
])
def test_preserve_each_available_reason_and_outcome(rows, accepted):
    p = _prepare(rows)
    quotes = [(event or note).split('。')[1] for note, event in rows]
    artifact, coverage = read_original_history(p, phase='DIRECT_REPLY_PLAN', selection=_point_at(p, quotes))
    assert coverage['mapped_count'] == 3
    for tier in ('plus', 'premium'):
        graph, text = service.map_projection_for_plan(artifact.safe_projection(authenticated_owner_scope=OWNER), tier)
        assert len(graph['nodes']) == 6 and len(graph['edges']) == 3
        for block, (note, event), yes in zip(text.split('\n\n'), rows, accepted, strict=True):
            assert (note.removesuffix('。') if event else note.split('。')[1]) in block
            assert ('引き受けています。' if yes else '断っています。') in block


@pytest.mark.parametrize('reason', [
    '姉が収納する場所がないので。', '録音する場所があると聞いたので。', '隣人が家にいるから。',
    '兄が塗る場所がないので。', '職場の妹が使えるので。', '職場のプリンターが使えるらしいから。',
    'その時間なら父が実家にいるので。', 'その頃なら家にいるはずだから。', 'もし夕食後なら家にいるから。',
])
def test_unproven_or_another_persons_availability_is_not_a_reason(reason):
    event = '母から棚の修理を頼まれた。私は引き受けた。'
    assert not reader.reasoned_replies(_prepare([(LEND, ''), (reason, event)]))


@pytest.mark.parametrize('task,reply', [
    ('文集に私の詩を載せて', '人に読まれたくないので隣人が断った。'),
    ('妹に冊子に私の詩を掲載して', '人に読まれたくないので断った。'),
    ('文集に姉の練習日誌を載せて', '人に読まれたくないので断った。'),
    ('会場に絵を展示して', '参加者にしか配らないので引き受けた。'),
    ('冊子に私の詩を掲載して', '人に読まれたくないので母が断った。'),
    ('冊子に私の詩を掲載して', '参加者にしか配らないので断るか迷った。'),
    ('冊子に私の詩を掲載して', '参加者にしか配らないと聞いたので引き受けた。'),
])
def test_require_a_matching_request_and_the_authors_completed_reply(task, reply):
    line = f'先生から{task}ほしいと頼まれた。{reply}'
    assert not reader.reasoned_replies(_prepare([(LEND, ''), (line, '')]))
