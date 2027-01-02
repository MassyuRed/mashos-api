"""Keep the author, original form of the request and separate circumstances together."""
import hashlib
import json

import pytest

from cocolon_meaning_experience_engine.cores.analysis.original_history import read_original_history
from test_analysis_composed_requests import _point_at
from test_analysis_cumulative import OWNER
from test_analysis_independent_reply_reasons import LEND
from test_analysis_reply_anchors import _prepare, reader, service
from test_analysis_request_fields import _selection


RESOURCES = [
    ('自宅にはこの大きな衣装を置ける場所がないので。', '会長から衣装を預かってほしいと頼まれた。私は断った。'),
    ('今週は工房のペーパーカッターが使えるから。', '楽団の友人から招待状の制作を頼まれた。私は引き受けた。'),
    ('地元にみんなで演奏できる場所がないので。', '音楽仲間から本番に向けた合同練習の会場探しを頼まれた。私は断った。'),
]
PUBLICATIONS = [
    ('登山部の部長から、私の旅行記を部の文集に載せてほしいと頼まれた。読めるのは部員だけだから、私は引き受けた。', ''),
    ('教室の先生から、手書きの詩を写真に撮って学校のブログに載せてほしいと頼まれた。自分の字を人に見せるのが苦手なので、私は断った。', ''),
    ('同期会の幹事から、入学の時に書いた作文を会員用のサイトに掲載してほしいと頼まれた。同期しか読めないから、私は引き受けた。', ''),
]
CHECKS = [
    ('幹事の凛子に「金曜の食事会、片付けまで手伝ってくれない？」と頼まれた。金曜は終バスが早くて、最後まで残ったら帰れない。'
     '悪いけど「片付けには残れないよ」と断った。', 'バスの時刻表を調べた。'),
    ('姉に棚を塗ってほしいと頼まれた。ペンキが同じ色で、まだ家にある。「いいよ、明日やるよ」と引き受けた。', '塗料の残量を確認した。'),
    ('友人から「公演の日、机を車で運んでもらえる？」とメールが来た。横にしてもその幅だとドアが閉まらない。'
     '「ごめん、運べない」と断った。', '荷室の幅にメジャーを当てた。'),
]


def _checked_plan(p, first='片付けには残れないよ'):
    receipt = _selection(p, path='memo')
    packet = json.loads(receipt['raw'])
    for node, quote in zip(packet['nodes'], [first, '明日やるよ', '運べない'], strict=True):
        node['units'][0]['evidence'][0]['quote'] = quote
    raw = json.dumps(packet, ensure_ascii=False)
    return dict(receipt, raw=raw, raw_sha256=hashlib.sha256(raw.encode()).hexdigest())


@pytest.mark.parametrize('rows,answers', [
    (RESOURCES, [False, True, False]), (PUBLICATIONS, [True, False, True]), (CHECKS, [False, True, False]),
])
def test_request_circumstance_and_answer_are_retained_for_both_plans(rows, answers):
    p = _prepare(rows)
    if rows == CHECKS:
        plan = _checked_plan(p)
    else:
        plan = _point_at(p, ['私は引き受けた' if yes else '私は断った' for yes in answers])
    artifact, coverage = read_original_history(p, phase='DIRECT_REPLY_PLAN', selection=plan)
    assert coverage['mapped_count'] == 3
    for tier in ('plus', 'premium'):
        graph, text = service.map_projection_for_plan(artifact.safe_projection(authenticated_owner_scope=OWNER), tier)
        assert len(graph['edges']) == 3 and len(graph['nodes']) == 6
        for block, (memo, _), yes in zip(text.split('\n\n'), rows, answers, strict=True):
            assert (memo if rows == RESOURCES else memo.split('。')[1]).removesuffix('。') in block
            assert ('引き受けています。' if yes else '断っています。') in block
        if rows == CHECKS:
            assert '手伝ってくれない？' in text and '運んでもらえる？' in text
            assert '理由を' not in text


@pytest.mark.parametrize('cue', ['悪いけど', '最後まで残ったら帰れない', 'と頼まれた'])
def test_apology_context_and_request_do_not_locate_the_answer(cue):
    p = _prepare(CHECKS)
    assert not read_original_history(p, phase='DIRECT_REPLY_PLAN', selection=_checked_plan(p, cue))


@pytest.mark.parametrize('entry,old,new', [
    (CHECKS[0], '「片付け', '美穂が「片付け'),
    (CHECKS[0], 'と断った', 'と断ろうと思った'),
    (CHECKS[0], 'と断った', 'と引き受けた'),
    (CHECKS[0], 'バスの', '後で撤回した。バスの'),
    (CHECKS[0], '金曜の食事会、', '山田さんに'),
    (CHECKS[1], '家にある。', '家にあるそうだ。'),
    (CHECKS[1], '明日やるよ', '明日ならやるよ'),
    (CHECKS[2], 'と断った', 'と断ったのは父だった'),
    (CHECKS[2], '運んで', '貸して'),
    (RESOURCES[0], '自宅', '友人の自宅'),
    (RESOURCES[1], '工房の', '工房の姉の'),
    (RESOURCES[2], '本番に', '母に'),
    (PUBLICATIONS[0], '私の', '母の'),
    (PUBLICATIONS[1], '学校の', '友人に学校の'),
    (PUBLICATIONS[2], '、私は', '、妹が'),
])
def test_circumstance_must_not_transfer_another_persons_reply_or_intent(entry, old, new):
    assert any(old in field for field in entry)
    changed = tuple(field.replace(old, new) for field in entry)
    assert not reader.reasoned_replies(_prepare([(LEND, ''), changed]))
