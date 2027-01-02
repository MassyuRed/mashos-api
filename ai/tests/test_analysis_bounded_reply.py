"""Keep the requested task, response limit and subsequent action in their own roles."""

import pytest

from test_analysis_reply_boundaries import _review
from test_analysis_request_passages import _prepare, reader, service, OWNER


_BUNDLE = [
    ('母から、帰りに買い物をしてほしいと電話があった。閉店には間に合う。',
     '「うん、買って帰るね」と返事をした。'),
    ('昼休みに同僚が、封筒に宛名シールを貼るのを手伝ってほしいって。窓口に戻るまであと十分。',
     '「一束だけならできるよ」と言って、一束分の封筒にシールを貼った。'),
    ('友達に今夜の人数が足りないから来てくれないかと聞かれた。仕事が終わる頃には試合も終わってる。',
     '今日は行けないとメッセージを返した。'),
]
_VISIT = [
    ('弟に引っ越しの荷造りを頼まれた。昼から歯医者の予定だ。',
     '朝の二時間だけ付き合うよ、と弟に返した。十時に弟の家を出た。'),
    ('姉から夕方に子供を迎えに行ってほしいと頼まれた。五時に用事がある。',
     '「今日は行けないよ」と姉に電話した。'),
    ('夕方、先輩から発表の練習を聞いてほしいって。次のバスは一時間後だ。',
     'バスに乗るまでの五分でよければと返事をして、出だしのところを聞いた。'),
]


@pytest.mark.parametrize('records', [_BUNDLE, _VISIT])
def test_store_the_actual_reply_including_its_limit_and_only_the_action_as_recorded(records):
    artifact, coverage = _review(records)
    assert coverage['mapped_count'] == len(records)
    for tier in ('plus', 'premium'):
        graph, text = service.map_projection_for_plan(artifact.safe_projection(authenticated_owner_scope=OWNER), tier)
        assert len(graph['nodes']) == 6 and len(graph['edges']) == 3
        assert '決め手' not in text and '傾向' not in text and 'すべて' not in text
        for i, (thought, action) in enumerate(records):
            explanation = graph['edges'][i]['explanation']
            assert thought.partition('。')[2].rstrip('。') in explanation
            if action.startswith('「うん'):
                assert '「うん、買って帰るね」' in explanation
                assert '買って帰りました' not in explanation
            else:
                assert action.removesuffix('。') in explanation


@pytest.mark.parametrize('source,offset,old,substitute', [
    (_BUNDLE, 0, '母から', '母に'),
    (_BUNDLE, 0, '母から', '姉が母から'),
    (_BUNDLE, 1, '同僚が', '同僚が弟に'),
    (_BUNDLE, 1, '封筒に宛名シール', '部長宛にメッセージ'),
    (_BUNDLE, 1, '「一束', '隣人が「一束'),
    (_BUNDLE, 1, 'だけならできるよ', 'だけならできるかもしれない'),
    (_BUNDLE, 1, '一束分の', '後輩が一束分の'),
    (_BUNDLE, 1, '一束分の', 'その後に撤回して、一束分の'),
    (_BUNDLE, 1, '貼った。', '貼った。でも返事は撤回した。'),
    (_BUNDLE, 2, '今日は行けないと', '妹は今日は行けないと'),
    (_BUNDLE, 2, 'メッセージを返した', 'メッセージを返すつもりだ'),
    (_VISIT, 0, 'と弟に', 'と兄に'),
    (_VISIT, 0, '弟の家を出た', '弟の家を出たそうだ'),
    (_VISIT, 1, '姉に電話した', '母に電話した'),
    (_VISIT, 1, '姉に電話した', '姉に電話したのは兄だ'),
    (_VISIT, 1, '「今日は', '妹の代理で「今日は'),
    (_VISIT, 2, '出だしのところ', '友達の返事'),
    (_VISIT, 2, '出だしのところ', '弟の話'),
    (_VISIT, 2, 'バスに乗る', '友人がバスに乗る'),
])
def test_another_voice_changed_answer_or_plan_is_not_a_reply(source, offset, old, substitute):
    changed = source.copy()
    changed[offset] = tuple(v.replace(old, substitute) for v in source[offset])
    assert changed != source
    assert not reader.reasoned_replies(_prepare(changed))


def test_the_completed_task_is_not_a_witness_for_the_reply():
    def change(units):
        units[0]['evidence'][0]['quote'] = '一束分の封筒にシールを貼った'
    assert not _review(_BUNDLE, change)


def test_checking_the_time_does_not_prove_participation():
    rows = [_BUNDLE[0], ('班長から公園の掃除を頼まれた。午前中は時間がある。',
                        '「私も参加します」と答えた。集合時刻を回覧板で確認した。'), _BUNDLE[2]]
    artifact, _ = _review(rows)
    _, text = service.map_projection_for_plan(artifact.safe_projection(authenticated_owner_scope=OWNER), 'plus')
    assert '「私も参加します」と答えました' in text and '掃除に参加しました' not in text

    def change(units):
        units[0]['evidence'][0]['quote'] = '集合時刻を回覧板で確認した'
    assert not _review(rows, change)
    for amendment in ['後輩が集合時刻を回覧板で確認した。', '集合時刻を確認した。やっぱり断った。']:
        rows[1] = (rows[1][0], '「私も参加します」と答えた。' + amendment)
        assert not reader.reasoned_replies(_prepare(rows))


def test_shift_coverage_is_distinct_from_answering_on_someones_behalf():
    rows = [
        ('近所の友人に受付を代わってほしいと言われた。今日は三時に迎えがある。',
         '「二時半までなら代われるよ」と伝えた。'),
        ('弟から本を運んでほしいと頼まれた。家を出るまで五分ある。',
         '「一箱だけなら運べるよ」と返した。玄関の一箱を車に積んだ。'),
        ('友達からスピーチを聞いてほしいと連絡が来た。今夜は授業がある。',
         '「十五分なら聞けるよ」と返信した。'),
    ]
    artifact, _ = _review(rows)
    _, text = service.map_projection_for_plan(artifact.safe_projection(authenticated_owner_scope=OWNER), 'premium')
    assert '二時半までなら代われるよ' in text and '一箱だけなら運べるよ' in text
    assert '聞きました' not in text and '十五分なら聞けるよ' in text
    for index, before, after in [(0, '受付', '返信'), (0, '「二時半', '友人の代わりに「二時半'),
                                 (1, '玄関の', '後輩が玄関の'), (2, '友達から', '母が友達から')]:
        bad = rows.copy()
        bad[index] = tuple(part.replace(before, after) for part in rows[index])
        assert not reader.reasoned_replies(_prepare(bad))


def test_apology_alone_is_neither_a_refusal_nor_evidence_of_the_following_action():
    rows = [_VISIT[0],
            ('友達から店の片付けを頼まれた。今夜は仕事が長引きそうだし終電も気になる。',
             '「ごめんなさい、今夜は行けません」と断った。仕事を終えて家に帰った。'),
            _VISIT[-1]]
    artifact, _ = _review(rows)
    graph, _ = service.map_projection_for_plan(artifact.safe_projection(authenticated_owner_scope=OWNER), 'plus')
    assert '今夜は行けません' in graph['edges'][1]['explanation']
    for fragment in ('ごめんなさい', '仕事を終えて家に帰った'):
        def replace(units):
            units[0]['evidence'][0]['quote'] = fragment
        assert not _review(rows, replace)
