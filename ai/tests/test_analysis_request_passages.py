"""Request, circumstance and answer must all belong to the same record."""
import hashlib
import json

import pytest

from test_analysis_reply_anchors import (_prepare, read_original_history, reader, receipt, service)
from test_analysis_cumulative import OWNER

HOURS = [
    ('夜勤が終わったら朝は眠りたい。', '父から庭の水やりを頼まれた。夜勤明けなので無理と返した。'),
    ('町内会の会長から日曜の朝の受付を頼まれた。前日は勤務がないからしっかり寝て行ける。やります！って送った。', ''),
    ('', '部長に早朝の見回りを頼まれた。距離は短いけど夜勤のあとで寝る時間が減るから今回は断った。'),
]
DELIVERY = [
    ('お隣さんから冷凍の食品を夜まで預かってほしいって。冷凍庫に入らないし、溶かしてしまいそう。', '悪いけど今日は預かれないって断った。'),
    ('上の階の人に宅配の雑誌を一晩預かれないか聞かれた。廊下に置いても濡れないし、いいですよと答えた。', '届いた箱を棚に置いた。'),
    ('下の階の奥さんが、届いたベッドを夕方まで預かってくれないかって。幅が広くて玄関に入らないからお断りした。', ''),
]
PLAY = [
    ('劇団の先輩から日曜の照明を頼まれた。稽古で自分でも立ち位置を確かめられた。', '日曜は私がやりますと返事した。'),
    ('演出さんに本番で雨の音を出してほしいと言われた。台本を見てもどの場面か分からない。ぶっつけは怖いので断った。', ''),
    ('座長に頼まれて、再演の曲出しは引き受けた。通し稽古を見ていなくても前と合図が同じだと分かったから。', '台本を並べて確かめた。'),
]


def _selected(parent, *, wrong=None):
    selected = receipt(parent)
    plan = json.loads(selected['raw'])
    messages = reader.selection_messages(parent, reader.core.semantic_node_local_v4_wire_messages(parent, 'PLAN'))
    fields = json.loads(messages[1]['content'])['fields']
    nodes = []
    for i, field, *_ in reader.reasoned_replies(parent):
        item = next(f for f in fields if f['field'] == field['field'])
        cues = [c[0] for s in item['passages'] for c in s if isinstance(c, list)]
        word = field['answer_word']
        if wrong == i:
            word = next(c for c in cues if word not in c)
        cue = next(c for c in cues if word in c)
        evidence = dict(field=item['field'], quote=cue)
        nodes.append(dict(node_id=f'n{i}', units=[dict(evidence=[evidence])]))
    selected['raw'] = json.dumps(dict(plan, nodes=nodes), ensure_ascii=False)
    selected['raw_sha256'] = hashlib.sha256(selected['raw'].encode()).hexdigest()
    return selected


@pytest.mark.parametrize('records,accepted', [
    (HOURS, [False, True, False]), (DELIVERY, [False, True, False]), (PLAY, [True, False, True])
])
def test_keep_separate_requests_and_full_notes(records, accepted):
    parent = _prepare(records)
    assert [row[-1] for row in reader.reasoned_replies(parent)] == accepted
    artifact, coverage = read_original_history(parent, phase='DIRECT_REPLY_PLAN', selection=_selected(parent))
    assert coverage['mapped_count'] == 3
    for tier in ('plus', 'premium'):
        graph, text = service.map_projection_for_plan(artifact.safe_projection(authenticated_owner_scope=OWNER), tier)
        assert len(graph['nodes']) == 6 and len(graph['edges']) == 3
        assert '理由' not in text and '傾向' not in text
        for idx, edge in enumerate(graph['edges']):
            assert ('引き受けています' in edge['explanation']) == accepted[idx]
            for node in graph['nodes'][2*idx:2*idx+2]:
                assert any(node['explanation'] in raw for raw in records[idx])


@pytest.mark.parametrize('wrong', [1, 2, 3])
def test_request_or_reason_cannot_become_an_answer_by_expansion(wrong):
    p = _prepare(HOURS)
    assert not read_original_history(p, phase='DIRECT_REPLY_PLAN', selection=_selected(p, wrong=wrong))


@pytest.mark.parametrize('amend', [
    '母が断った。', '仲間が断った。', '友人が代わりに断った。', '断ったそうだ。', '断ったのは私ではない。',
    '断ったと書いた下書き。', '断ったらどうなるかな。', '断った。訂正、返事はまだ。', '保留した。',
    '断った。別件を引き受けた。', 'お断りしたけど取り消した。', '断った。実際には逆だ。', '「断った」',
    '今回は断りたい。', '断ったらしい。', '断ったことにした。', '断るつもり。', 'やっぱり断った。',
])
def test_unattested_or_withdrawn_response_is_not_admitted(amend):
    action = HOURS[2][1].replace('今回は断った。', amend)
    assert not reader.reasoned_replies(_prepare(HOURS[:2] + [('', action)]))


@pytest.mark.parametrize('context', [
    '誰でも読める記事に載せるのは嫌だ。', '別の件だけど夜勤明けは眠い。', '母が夜勤に行った。',
    '夜勤のことは無関係。', '夜勤の話は余談。', '夜勤明けなので別の依頼を断った。',
])
def test_unsupported_context_does_not_attach_to_a_request(context):
    assert not reader.reasoned_replies(_prepare([(context, HOURS[0][1])] + HOURS[1:]))
