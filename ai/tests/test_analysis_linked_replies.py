"""Bind the author's answer, not an adjacent request, condition or later action."""
import json

import pytest

from test_analysis_request_passages import _prepare, _selected, read_original_history, reader

STUDY = [
    ('ゼミの班長に、オンラインの打ち合わせで進行してくれないかと言われた。僕はその時間、図書館の閲覧席にいてしゃべれないから断った。', ''),
    ('研究室の先輩から明日の説明会で新入生の質問に口頭で答えてほしいって連絡が来た。大学の個室が取れたから声を出しても大丈夫。', '僕がやりますと返事した。'),
    ('同級生に配信中の質問を拾って一覧にしてほしいと頼まれた。また図書館からの参加だけど、チャットを見ながら黙って打つだけならできる。', '引き受けて、共有のファイルに質問を書き込んだ。'),
]
PARCELS = [
    ('雨予報。借り物の椅子をぬらしたくないから、今回は断った。', '子ども会から椅子を車で運んでほしいと頼まれた。'),
    ('', '釣り仲間から竿を運んでほしいと頼まれた。長いけど車の中に収まるから引き受けた。'),
    ('屋根のある通路で渡せる。それなら心配ないな。', '隣の店から看板の運搬を頼まれた。私は引き受けた。'),
]


@pytest.mark.parametrize('records', [STUDY, PARCELS])
def test_two_fields_same_record_and_completed_followup(records):
    p = _prepare(records)
    rows = reader.reasoned_replies(p)
    assert [r[-1] for r in rows] == [False, True, True]
    raw = json.loads(p.material_json)['fields']
    for num, field, *_ in rows:
        tag = field['episode']
        assert any(tag['note'] in s for s in records[num-1])
        for root in tag['roots']:
            assert any(f['record'] == num and f['field'] == root['field'] and root['quote'] in f['text']
                       for f in raw)
    _, coverage = read_original_history(p, phase='DIRECT_REPLY_PLAN', selection=_selected(p))
    assert coverage['mapped_count'] == 3


@pytest.mark.parametrize('wrong', [1, 3])
def test_a_real_but_wrong_cue_cannot_witness_a_reply(wrong):
    p = _prepare(STUDY)
    assert not read_original_history(p, phase='DIRECT_REPLY_PLAN', selection=_selected(p, wrong=wrong))


@pytest.mark.parametrize('answer', [
    'やる予定。', '引き受けて、', '引き受けて、とは言っていない。', '引き受けて、ほしいと言われた。',
    '田中さんが引き受けて、表を書いた。', '兄が引き受けて、表を書いた。', '引き受けたらしい。',
    '別の作業を引き受けた。', '断った。あとで撤回した。', '断ったのは僕ではない。',
    'まだ分からない。', 'と返した。', 'やりますと返事したそうだ。', '「引き受けた」と人から聞いた。',
    '引き受けた。やっぱり断った。', '空想で引き受けた。', '引き受けたのは係の人。', '断った夢を見た。',
    '引き受けて、いないと話した。', '引き受けて、いないと書いた。', '引き受けて、なんて言っていないと話した。',
    '引き受けて、という指示を伝えに行った。', '引き受けて、という文を書いた。',
])
def test_a_followup_alone_never_makes_an_answer_real(answer):
    records = STUDY[:2] + [(STUDY[2][0], answer)]
    assert not reader.reasoned_replies(_prepare(records))


@pytest.mark.parametrize('extra', [
    '同級生に後輩に送ってほしいと頼まれた。', '友達のメモでは、同級生に集計を頼まれた。',
    '同級生に宿題の話を聞かれた。', '先輩から、講師が質問に答えてほしいと頼まれた。',
    '別の人から引き受けてほしいと頼まれた。', '同級生に連絡を頼まれた。別件で見本を書いた。',
])
def test_no_reassignment_to_a_different_recipient(extra):
    assert not reader.reasoned_replies(_prepare(STUDY[:2] + [(extra + '時間があるから引き受けた。', '')]))


def test_short_reuse_is_only_for_an_unchanged_set_with_unrelated_additions():
    p = _prepare(STUDY + [('庭で花を見た。', '')])
    # The initial plan remains complete. The append-only proof check
    # projects the earlier records without introducing a new selection.
    assert reader.reply_view(p) is p
    assert reader.reply_view(p, retained=True).record_refs == tuple(m.saved_record_ref for m in p.frozen.members[:3])
    for line in ['質問を見た。', '庭で花を見た。先ほどの返事は取り消した。', '話を聞いた。返事は保留。']:
        changed = _prepare(STUDY + [(line, '')])
        assert reader.reply_view(changed, retained=True) is changed
