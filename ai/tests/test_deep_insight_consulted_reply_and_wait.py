"""A consultation gives context, not an answer. A hypothetical limit is not an action."""
import asyncio
from uuid import UUID

import pytest

import analysis_cumulative_service as maps
from api_deep_insight import HistoryQuestion
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from cocolon_meaning_experience_engine.deep_insight_question import _normal, _text_key
from cocolon_meaning_experience_engine.deep_insight_theme import THEME_EDITING_FORMS, THEME_TARGET_FORMS
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source as choice_sql_source
from test_deep_insight_answer_history import _execute
from test_deep_insight_question_generation import ask, material, run, select_theme_angle, source, theme_run
from test_deep_insight_reply_changes import _save_deep_answers, sql_script


_REQUEST = '私は友人から朗読会の伴奏を頼まれた。'
_ASK = '友人から朗読会の伴奏を頼まれ、'
_NO = '弟に相談してから断った'
_YES = '先輩の意見を聞いてから、引き受けた'
_WAIT = '人間関係', 'reconnect', 'boundary'
_DINNER = '人間関係', 'invitation', 'boundary'
_BEFORE = 'しばらく会っていない人に連絡しようか迷ったとき、'
_SENT = 'しばらく会っていない人に連絡したあと、'
_PRIOR = '返事が来ず、もう一度連絡するとしたら、最初の連絡からどれくらい待ちますか？'
_NEXT = '返事がなく、もう一度連絡するなら、最初の連絡からどれくらい待ちますか？'
_INVITED = '友達から食事に誘われたとき、'
_OLD = '食事に行くとしたら、どれくらいの時間なら無理なく過ごせますか？'
_PREVIOUS = '食事に行くなら、どれくらいの時間を無理なく一緒に過ごせそうですか？'
_NEW = 'どのくらいの時間なら、無理なく一緒に過ごせそうですか？'


@pytest.mark.parametrize('clause,step,act,verb', [
    (_NO, '弟に相談した', '断った', '断る'),
    (_YES, '先輩の意見を聞いた', '引き受けた', '引き受ける'),
    ('すぐには返事をせず、母と相談した後に、引き受けた', '母と相談した', '引き受けた', '引き受ける'),
    ('先に家族に相談したあと断りました', '家族に相談した', '断りました', '断る'),
    ('自分で考えてから引き受けました', '自分で考えた', '引き受けました', '引き受ける'),
])
@pytest.mark.parametrize('join', ['た。', 'て、'])
def test_decision_is_about_the_requester_and_reply_only(clause, step, act, verb, join):
    text = _REQUEST[:-2] + join + clause + '。'
    quote = clause if join == 'た。' else text[:-1]
    question = _ASK + step + 'あと、' + verb + '決め手になったのは何でしたか？'
    vague = f'「{quote}」と書いていましたが、そうしたのはなぜですか？'
    for part in (quote, act):
        result, calls = run(material(source(text)), ask(quote=part), 'そうしたのはなぜですか？')
        assert result.candidate.text == calls[-1][1]['question'] == question
        assert calls[0][1]['reply_pair']['返事の前にしたこと'] == step
        receipt = result.candidate.receipt
        start, end = receipt['start'], receipt['end']
        assert text[start:end] == calls[-1][1]['citation'] == quote
        assert short._decision(text, question, start, end)
        for wrong in (vague, question.replace('友人', '店長'), question.replace(step, '祖母に相談した')):
            assert not short._decision(text, wrong, start, end)
        assert not short._decision(text, question, start + 1, end)
    for previous in (vague, question):
        rows = material(source(text, emlis_skipped_question=previous))
        assert not run(rows, ask(quote=act))[0].candidate


@pytest.mark.parametrize('clause', [
    '弟が相談してから断った', '弟と相談してから母が断った', '弟に相談したあと、断ったと聞いた',
    '家族に相談してから断ったわけではない', '姉に相談してから断った。訂正。まだ保留中だ',
    '弟に相談してから別の依頼を断った', '弟に相談した。買い物をした。断った',
    '弟に相談したあと、先約があったので断った', '弟に相談したあと、断るつもりだ',
])
def test_unbound_replies_are_not_grounded_as_personal_decisions(clause):
    result, calls = run(material(source(_REQUEST + clause + '。')), ask(quote='断った'), 'そうしたのはなぜですか？')
    assert 'decision_candidate' not in calls[0][1] and not result.candidate


@pytest.mark.parametrize('draft', [_PRIOR, _NEXT, THEME_TARGET_FORMS[_WAIT]])
def test_recontact_follows_an_initial_message_and_preserves_personal_estimates(draft):
    theme, scene, angle = _WAIT
    result, _ = theme_run(theme, draft, choose_theme=select_theme_angle(scene, angle))
    assert result.candidate.text == _SENT + _NEXT
    for question in {_BEFORE + draft, result.candidate.text}:
        for answer, expected in [('３日くらい待ちます。', '３日くらい'), ('一晩は待ちたいです。', '一晩'),
                                 ('2〜3日かな。', '2〜3日'), ('一週間ほど空けます。', '一週間ほど'),
                                 ('二、三日です。', '二、三日'), ('半日空けます。', '半日'),
                                 ('少なくとも1週間は待ちます。', '少なくとも1週間'),
                                 ('２日ではなく、４日です。', '４日')]:
            assert short._theme(theme, question, answer)[2] == expected
        for answer in ('弟は3日待ちます。', '3日待ちました。', '3日待たない。', '週に1回', '5〜2日',
                       '少なくとも２日まで', '２', '翌日会うからです。'):
            assert not short._theme(theme, question, answer)
        assert not short._theme('仕事・学び', question, '３日待ちます。')


@pytest.mark.parametrize('draft', [_OLD, _PREVIOUS, _NEW, THEME_TARGET_FORMS[_DINNER]])
def test_dinner_duration_is_an_estimate_not_participation(draft):
    theme, scene, angle = _DINNER
    result, _ = theme_run(theme, draft, choose_theme=select_theme_angle(scene, angle))
    assert result.candidate.text == _INVITED + _NEW
    for question in {_INVITED + draft, result.candidate.text}:
        assert short._theme(theme, question, '1時間半くらいなら大丈夫です。')[2] == '1時間半くらい'
        for answer in ('3時間過ごしました。', '3日です。', '25時間', '2時間90分', '3〜1時間', '２'):
            assert not short._theme(theme, question, answer)


@pytest.mark.parametrize('old,shown', [
    (_BEFORE + _PRIOR, _SENT + _NEXT), (_BEFORE + _NEXT, _SENT + _NEXT), (_INVITED + _OLD, _INVITED + _NEW),
    (_INVITED + _PREVIOUS, _INVITED + _NEW),
])
def test_exact_archived_question_display_only(old, shown):
    item = HistoryQuestion(id=UUID(int=96), lane='theme', theme='人間関係', question_text=old,
                           issued_on='2026-12-20', answered_at='2026-12-20T16:00:00+09:00',
                           answer_text='そのときの状況によります。')
    assert item.model_dump()['question_text'] == shown and item.question_text == old
    assert item.model_dump()['answer_text'] == item.answer_text
    other = item.model_copy(update={'question_text': '例えば、' + old})
    assert other.model_dump()['question_text'] == other.question_text
    assert not short._theme(item.theme, other.question_text, '1時間ほどです。')


@pytest.mark.parametrize('clause,step,reason,key,estimate,label,history', [
    (_NO, '弟に相談した', '家族の予定と重なっていた', _WAIT, '少なくとも1週間は待ちます。',
     'もう一度連絡するなら、最初の連絡から待つ期間の目安は「少なくとも1週間」です。', ''),
    (_YES, '先輩の意見を聞いた', '以前からやってみたかった', _DINNER, '１時間ほどです。',
     '友達と食事に行くなら、無理なく一緒に過ごせそうなのは「１時間ほど」です。', _INVITED + _OLD),
    (_NO, '弟に相談した', '練習時間が取れなかった', _WAIT, '３日くらい待ちます。',
     'もう一度連絡するなら、最初の連絡から待つ期間の目安は「３日くらい」です。', _BEFORE + _NEXT),
])
def test_saved_consultation_and_personal_limit(
        choice_sql_source, monkeypatch, clause, step, reason, key, estimate, label, history):
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')
    text = _REQUEST + clause + '。'
    action = '引き受けた' if clause == _YES else '断った'
    verb = '引き受ける' if clause == _YES else '断る'
    target = _ASK + f'{step}あと、{verb}決め手になったのは何でしたか？'
    reason_answer = reason + 'からです。'

    def earlier(db, call, answers):
        for qid, (prompt, answer) in answers.items():
            if prompt == target:
                continue
            _execute(db, 'update public.deep_insight_questions set question_text=$1, text_key=$2 where user_id=$3 and id=$4',
                     history, _text_key(_normal(history)), OWNER, qid)
            answers[qid] = history, answer

    saved, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=action, record_text=text, record_target=target,
        theme_name=key[0], scene=key[1], theme_angle=key[2], theme_body=THEME_EDITING_FORMS[key],
        answers_by_lane=[('records', reason_answer), ('theme', estimate)],
        before_map=earlier if history else None)
    for tier in ('plus', 'premium'):
        _execute(choice_sql_source, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['report_id'] == saved['report_id'] and view['map_subscription_tier'] == tier
        decision, limit = view['meta']['overview']['primary_structures']
        polite = '引き受けました' if action == '引き受けた' else '断りました'
        assert decision['title'] == '友人から頼まれた朗読会の伴奏'
        assert decision['description'] == f'{step}あと、朗読会の伴奏を{polite}。決め手になったのは、{reason}ことです。'
        assert limit['scope'] == 'self_report' and limit['description'] == label
        assert all(s['description'] in view['content_text'] for s in (decision, limit))
        nodes = {n['node_ref']: n for n in view['meta']['nodes']}
        edge, = view['meta']['edges']
        assert edge['explanation'] == decision['description']
        assert nodes[edge['to_ref']]['title'] == f'{step}あと、朗読会の伴奏を{action}'
        assert nodes[edge['to_ref']]['explanation'] == text
        for ref, expected in ((edge['from_ref'], reason_answer), (limit['node_refs'][0], estimate)):
            raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=ref)
            item, = maps._project_evidence(OWNER, raw)
            q, a = answers[item['id']]
            assert a == nodes[ref]['explanation'] == expected
            assert item['deep_insight'] == dict(question_text=q, answer_text=a)
            reread = call('deep_insight_question_by_id', p_question_id=item['id'])
            assert reread.get('question', reread)['question_text'] == q


@pytest.mark.parametrize('judgement, accepted', [
    ('弟に確認してから断った', True),
    ('断った', False),
    ('母に確認してから断った', False),
])
def test_review_requires_the_whole_reply_with_the_check_before_it(judgement, accepted):
    record = '私は先輩から写真展の会場設営を頼まれた。弟に確認してから断った。'
    result, calls = run(material(source(record)), ask(quote='弟に確認してから断った'),
                        'どんな理由からですか？',
                        reading={'本人の判断': judgement, '動機': '', '判定': '出題'})
    assert calls[-1][1]['citation'] == '弟に確認してから断った'
    assert bool(result.candidate) is accepted
    if accepted:
        assert result.candidate.text == '先輩から写真展の会場設営を頼まれ、弟に確認したあと、断る決め手になったのは何でしたか？'


@pytest.mark.parametrize('evidence, accepted', [
    ('弟に確認してから断った', True),
    ('私は先輩から写真展の会場設営を頼まれた。弟に確認してから断った', True),
    ('弟に確認してから断った。', True),
    ('私は先輩から写真展の会場設営を頼まれた。弟に確認してから断った。', True),
    ('弟に確認してから断った。。', False),
    ('弟に確認してから断った。理由は不明。', False),
    ('弟に確認してから断った？', False),
    ('私は先輩から写真展の会場設営を頼まれた。母に確認してから断った。', False),
    ('私は店長から写真展の会場設営を頼まれた。弟に確認してから断った', False),
    ('私は先輩から写真展の会場設営を頼まれた。姉に確認してから断った', False),
    ('断った', False),
])
def test_independent_review_of_checked_reply_preserves_both_people(evidence, accepted):
    record = '私は先輩から写真展の会場設営を頼まれた。弟に確認してから断った。'
    for motive in ('', '弟に確認したから'):
        result, calls = run(material(source(record)), ask(quote='弟に確認してから断った'),
                            'どんな理由からですか？',
                            reading={'返事を含む原文': evidence, '動機': motive, '判定': '出題'})
        assert '返事を含む原文' in calls[-1][1]['出力形式']
        assert bool(result.candidate) is (accepted and not motive)
