"""Keep what was actually decided separate from timing and stock estimates."""
import pytest

from test_analysis_composed_requests import _point_at
from test_analysis_request_fields import OWNER, _prepare, _selection, read_original_history, reader, service


TIMES = [
    ('七時に出れば、八時の集合までに間に合うから。', '真田さんに当日の朝に機材を届けるように頼まれて、引き受けた。'),
    ('開店から閉店まで、私は店で販売の仕事があるから。', '兄に店頭の掃除を頼まれたけど、断った。'),
    ('担当が最初の一時間だけで、終了の頃にはもう時間があるので。', '部長から荷物の片付けを頼まれて、私が引き受けた。'),
]
STOCK = [
    ('家で明日使う分を残しても、二枚分は余っている。これなら譲れるね。', '手芸仲間の中谷さんに布を分けてと頼まれて、いいよと答えた。'),
    ('手元にあるのは、自分の机に敷く分で全部。', '妹からシートを少し譲ってほしいと連絡が来たけど、今回は断った。'),
    ('うちの教室にすべて配る予定で、余分な本は一冊もない。', '隣の本田さんに英語の本を二冊欲しいと頼まれた。すみませんと断った。'),
]


@pytest.mark.parametrize('rows,answers,link', [
    (TIMES, ['引き受けた', '断った', '私が引き受けた'], '返事とその理由'),
    (STOCK, ['いいよと答えた', '今回は断った', 'すみませんと断った'], '返事とそのときの思い'),
])
def test_thought_must_not_stand_in_for_the_answer_or_become_a_completed_event(rows, answers, link):
    parent = _prepare(rows)
    assert not read_original_history(parent, phase='DIRECT_REPLY_PLAN', selection=_selection(parent, 'memo'))
    wrong = [rows[0][1].partition('、')[0], *answers[1:]]
    assert not read_original_history(parent, phase='DIRECT_REPLY_PLAN', selection=_point_at(parent, wrong))
    artifact, _ = read_original_history(parent, phase='DIRECT_REPLY_PLAN', selection=_point_at(parent, answers))
    for tier in ('plus', 'premium'):
        graph, text = service.map_projection_for_plan(artifact.safe_projection(authenticated_owner_scope=OWNER), tier)
        assert [n['explanation'] for n in graph['nodes']] == [s for pair in rows for s in pair]
        assert [e['label'] for e in graph['edges']] == [link] * 3
        if rows is TIMES:
            assert '機材を届けるように頼まれたとき' in text and '七時に出れば' in text
            assert '七時に出た' not in text and '届けました' not in text
        else:
            assert '理由' not in text and '配る予定' in text and '配った' not in text
            assert '手芸仲間の中谷さんからの依頼を引き受けています' in text
            assert text.count('断っています') == 2


@pytest.mark.parametrize('row', [
    (TIMES[0][0], TIMES[0][1].replace('引き受けた', final)) for final in
    ['姉が引き受けた', '引き受けたそうだ', '引き受けた。取り消した', '引き受ける予定だ', 'まだ決めていない']
] + [
    (TIMES[0][0], TIMES[0][1].replace('機材', '弘に機材')),
    (TIMES[0][0].replace('出れば', '断れば'), TIMES[0][1]),
    (TIMES[1][0].replace('私は', '藍は'), TIMES[1][1]),
    (TIMES[2][0].replace('時間がある', '時間があると聞いた'), TIMES[2][1]),
    (STOCK[0][0], STOCK[0][1].replace('中谷さんに', '中谷さんから花さんに')),
    (STOCK[1][0], STOCK[1][1].replace('今回は断った', '友達が断った')),
    (STOCK[1][0], STOCK[1][1].replace('今回は断った', '断った気がする')),
    (STOCK[2][0], STOCK[2][1].replace('すみませんと断った', '断ろうと思った')),
    (STOCK[2][0].replace('余分な本', '余分な鉛筆'), STOCK[2][1]),
    (STOCK[2][0].replace('配る予定', '引き受ける予定'), STOCK[2][1]),
])
def test_no_crossing_people_objects_or_unconfirmed_decisions(row):
    other = TIMES[0] if '時' not in row[0] else STOCK[0]
    assert not reader.reasoned_replies(_prepare([other, row]))
