"""A commitment and the amount actually done must stay in their own entry."""

import pytest

from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import AnalysisSemanticMapError
from test_analysis_reply_boundaries import _review
from test_analysis_request_passages import _prepare, reader, service, OWNER


_JOBS = [
    ('母に庭の水やりを頼まれた。もうすぐ出勤の時間だった。', '「玄関の二鉢なら水をやれるよ」と答えた。'),
    ('同僚に資料の印刷を頼まれた。打ち合わせまであと二十分だった。',
     '「三十部なら手伝えます」と答えた。印刷機が途中で止まって、十部しか刷れなかった。'),
    ('弟にギターの練習相手を頼まれた。七時には夕飯を作り始めたかった。', '「六時半から三十分なら付き合えるよ」と答えた。'),
]


@pytest.mark.parametrize('task,limit,action', [
    ('資料の印刷', '三十部', '印刷機が途中で止まって、十部しか刷れなかった'),
    ('チラシのコピー', '２０枚', '５枚だけコピーした'),
    ('案内状の封入', '三十通', '先輩の隣で十通分だけ封筒に入れた'),
    ('案内状の封入', '20通', '7通だけ封筒に入れた'),
])
def test_report_actual_amount_without_claiming_the_entire_job_is_done(task, limit, action):
    rows = _JOBS.copy()
    rows[1] = ('先輩に' + task + 'を頼まれた。打ち合わせまであと二十分だった。',
               '「' + limit + 'なら手伝えます」と答えた。' + action + '。')
    artifact, _ = _review(rows)
    for tier in ('plus', 'premium'):
        graph, text = service.map_projection_for_plan(artifact.safe_projection(authenticated_owner_scope=OWNER), tier)
        assert rows[1][1][:-1] in text
        assert [limit in e['explanation'] and action in e['explanation'] for e in graph['edges']] == [False, True, False]
        assert '完了' not in text and '決め手' not in text


@pytest.mark.parametrize('before,after', [
    ('印刷機が途中で止まって、', '友人が'), ('十部しか', '十通しか'),
    ('印刷を', '保管を'), ('と答えた', 'と姉に答えた'), ('と答えた', 'と同僚が答えた'),
    ('と答えた', 'と答えたそうだ'), ('と答えた', 'と答えた後に撤回した'),
    ('と答えた', 'と答えようと思った'), ('と答えた', 'と下書きに書いた'),
    ('と答えた', 'と答えた。いや、断った'), ('十部しか', '十部しかと聞いたが十部しか'),
    ('十部しか刷れなかった。', '十部しか刷れなかったという話。'),
])
def test_the_actor_unit_or_decision_no_longer_matches(before, after):
    rows = _JOBS.copy()
    rows[1] = tuple(x.replace(before, after) for x in rows[1])
    assert rows[1] != _JOBS[1]
    assert not reader.reasoned_replies(_prepare(rows))


@pytest.mark.parametrize('field,quote', [
    (2, '玄関の二鉢なら水をやれるよ'), (4, '六時半から三十分なら付き合えるよ'),
    (4, '十部しか刷れなかった'), (4, 'と答えた'), (3, '同僚に資料の印刷を頼まれた'),
])
def test_reject_borrowed_replies_and_subsequent_progress(field, quote):
    def substitute(units):
        units[0]['evidence'][0].update(field=field, quote=quote)
    if field == 2 or quote.startswith('六時半'):
        # Native admission rejects evidence copied from another entry
        # before the application compares the selected sentence.
        reason = 'record_owner' if field == 2 else 'choice'
        with pytest.raises(AnalysisSemanticMapError, match=f'analysis_semantic_plan_{reason}_invalid'):
            _review(_JOBS, substitute)
    else:
        assert not _review(_JOBS, substitute)


_TASKS = [
    ('姉の引っ越し。重い荷物は持たないようにしようと思った。',
     '食器の荷造りだけ引き受けた。お皿を新聞紙に包んだ。'),
    ('同僚に棚卸しを手伝ってほしいと言われた。店番までに数えられるのは一棚くらいだ。',
     '奥の棚を一つ引き受けて、並んでいた帽子を数えた。'),
    ('友達が庭の草取りに人手がほしいって。今日は夕方まで空いている。',
     '草取りから片付けまで引き受けた。二人で草を抜いて、最後に私が袋を運んだ。'),
]


def test_a_report_of_accepting_a_limited_job_need_not_include_a_reply():
    artifact, coverage = _review(_TASKS)
    assert coverage['mapped_count'] == 3
    for plan in ('plus', 'premium'):
        graph, text = service.map_projection_for_plan(artifact.safe_projection(authenticated_owner_scope=OWNER), plan)
        assert '答え' not in text and '依頼' not in text and '全部' not in text
        assert len(graph['edges']) == 3
        for (_, line), edge in zip(_TASKS, graph['edges']):
            assert line[:-1] in edge['explanation']
            assert edge['label'] == '引き受けた範囲と行動'

    def choose_followup(units):
        units[0]['evidence'][0]['quote'] = '並んでいた帽子を数えた'
    assert not _review(_TASKS, choose_followup)


@pytest.mark.parametrize('index,old,new', [
    (0, '食器の', '弟が食器の'), (0, '姉の', 'これは姉の'),
    (0, '引き受けた。', '引き受けたらしい。'), (0, '引き受けた。', '引き受けたと聞いた。'),
    (0, 'お皿を', '実は取り消した。お皿を'), (0, 'お皿を', '父がお皿を'),
    (0, '重い荷物', '弟の話によると、重い荷物'), (1, '同僚に', '同僚が姉に'),
    (1, '棚卸し', '姉に棚卸し'), (1, '並んでいた', '母の代わりに並んでいた'),
    (1, '同僚に', '同僚にこんなふうに言われた。'), (2, '私が', '友達が'),
    (2, '草取りから片付けまで', 'ほんとうは断ったけど草取りだけ'),
    (2, '袋を運んだ。', '袋を運んだ。後で撤回した。'),
])
def test_skip_unclear_or_other_peoples_actions(index, old, new):
    rows = _TASKS.copy()
    rows[index] = tuple(x.replace(old, new) for x in rows[index])
    assert rows[index] != _TASKS[index]
    assert not reader.reasoned_replies(_prepare(rows))


@pytest.mark.parametrize('offer,task,progress', [
    ('十通なら手伝えるよ', '招待状の封入', '五通分を封筒に入れたところで電話が鳴った'),
    ('十枚なら書けるよ', '手紙の宛名書き', '子どもが起きるまでに六枚書いた'),
    ('二十枚なら手伝えるよ', '手紙の宛名書き', '会議が始まるまでに三枚書いた'),
])
def test_a_time_boundary_is_not_a_different_actor(offer, task, progress):
    rows = _JOBS.copy()
    rows[1] = ('先輩に' + task + 'を頼まれた。もうすぐ休憩が終わる。', '「' + offer + '」と答えた。' + progress + '。')
    artifact, _ = _review(rows)
    graph, text = service.map_projection_for_plan(artifact.safe_projection(authenticated_owner_scope=OWNER), 'plus')
    assert offer in graph['edges'][1]['explanation'] and progress in text
    rows[1] = (rows[1][0], rows[1][1].replace('。' + progress, '。先輩が' + progress))
    assert not reader.reasoned_replies(_prepare(rows))


@pytest.mark.parametrize('scheduled', [
    '午後は図書館で調べものをするつもりだった。', '明日朝は歯医者に行くつもりだ。',
])
def test_scheduled_activity_does_not_turn_an_actual_reply_into_a_hypothetical(scheduled):
    rows = _JOBS.copy()
    prefix = '母に庭の水やりを頼まれた。'
    rows[0] = (prefix + scheduled, rows[0][1])
    artifact, _ = _review(rows)
    _, text = service.map_projection_for_plan(artifact.safe_projection(authenticated_owner_scope=OWNER), 'premium')
    assert scheduled[:-1] in text
    for plan in ('午後は返事をするつもりだった。', '午後は断るつもりだった。', '別の人の話。' + scheduled):
        rows[0] = (prefix + plan, rows[0][1])
        assert not reader.reasoned_replies(_prepare(rows))


@pytest.mark.parametrize('activity', [
    '妹一人で食器の梱包だけ引き受けた。茶碗を一枚ずつ包んだ。',
    '田中さんだけ引き受けた。茶碗を一枚ずつ包んだ。',
    '弟と母だけ引き受けた。茶碗を一枚ずつ包んだ。',
    '食器だけ引き受けた。妹一人で茶碗を一枚ずつ包んだ。',
    '食器だけ引き受けた。姉だけで食器を運んだ。',
    '食器だけ引き受けた。愛美ひとりで食器を運んだ。',
    '食器だけ引き受けた。引っ越し業者だけで食器を運んだ。',
    '花子一人で荷造りだけ引き受けた。食器を運んだ。',
    'マキだけ引き受けた。食器を運んだ。',
])
def test_a_participant_without_a_subject_particle_is_not_the_writer(activity):
    rows = _TASKS.copy()
    rows[0] = ('姉の引っ越し。今日は朝から仕事だった。', activity)
    assert not reader.reasoned_replies(_prepare(rows))
