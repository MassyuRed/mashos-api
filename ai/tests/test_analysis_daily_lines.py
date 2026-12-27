"""A line break is not an outcome. Hesitation does not imply indecision."""
from unittest.mock import AsyncMock

from contextlib import contextmanager

import pytest

from cocolon_meaning_experience_engine.cores.analysis.answered_replies import _daily
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source as choice_sql_source  # noqa: PLC0414
import test_analysis_emlis_pending_choice as home
from cocolon_meaning_experience_engine import emlis_question as q


@pytest.mark.parametrize('memo,action,replies,status,check,wish,value,last', [
    ('家まで電車で帰るか歩くか、まだ迷っています\n電車の時間を調べた。', '',
     ['気になるのは交通費です。', 'できれば早く帰りたいと思っています。', '時間を大切にしたいです。'],
     '電車で帰るか、歩くか', '交通費が気に', 'できれば早く帰りたい', '時間を大切にしたい', 'どちらにするかは未定'),
    ('週末の飲み会を断りたいけれど、切り出せない。', '返信の下書きを作った。',
     ['断り方です。', '誘ってくれたことにお礼を言いたいです。', '相手の気持ちです。'],
     '週末の飲み会を断りたい', '断り方', '誘ってくれたことにお礼を言いたい', '相手の気持ち', '切り出せない'),
    ('写真教室に申し込むか見送るか決めかねています\n\n募集要項を確認しました。', '',
     ['気になっているのは受講料です。', '基礎から学びたいと思っています。', '続けられることです。'],
     '写真教室に申し込むか、見送るか', '受講料', '基礎から学びたい', '続けられること', '写真教室に申し込むかどうかは未定'),
    ('献立を見ました。\r\n昼食は家で食べるか外で食べるか、悩んでいます。', '',
     ['洗い物が気になるんです。', 'できたら温かいものを食べたいです。', '手軽さを優先したいと思います。'],
     '家で食べるか、外で食べるか', '洗い物', '温かいものを食べたい', '手軽さ', 'どちらにするかは未定'),
    ('資料を読み返した\n同僚に相談するか自分で判断するか、少し迷っている。', '',
     ['同僚の負担が少し心配なんです。', '話を聞いてほしいと思っています。', '自分で考えることです。'],
     '同僚に相談するか、自分で判断するか', '同僚の負担が少し心配', '話を聞いてほしい', '自分で考えること', '同僚に相談するかどうかは未定'),
    ('来月の演奏会に行こうか考えています。', '開演時間を見た。',
     ['気になるのは、帰りの時間です。', 'ゆっくり楽しみたいと思います。', '自分のペースです。'],
     '来月の演奏会に行くかどうか', '帰りの時間', 'ゆっくり楽しみたい', '自分のペース', '演奏会に行くかどうかは未定'),
    ('今すぐ返信するか明日に返信するか迷っています。', 'LINEを確認した。',
     ['文面が気になっているんです。', 'きちんと伝えたいと思う。', '丁寧さです。'],
     '今すぐ返信をするか、明日に返信をするか', '文面', 'きちんと伝えたい', '丁寧さ', 'どちらにするかは未定'),
    ('同僚に頼まれたシフトの交代を断りたいけど、まだ言い出せない。', '勤務表を確認した。',
     ['同僚の反応が心配です。', '早めに伝えたいです。', '正直さです。'],
     'シフトの交代を断りたい', '同僚の反応が心配', '早めに伝えたい', '正直さ', 'まだ言い出せない'),
    ('先輩に手伝いを頼みたいけど、ためらっています。', '作業の残りを確認した。',
     ['先輩の負担が少し気になります。', '必要なところだけ頼みたいです。', '相手の時間です。'],
     '先輩に手伝いを頼みたい', '先輩の負担が少し気に', '必要なところだけ頼みたい', '相手の時間', 'ためらっている'),
    ('後輩を手伝いたいけど、声をかけられない。', '作業の様子を見た。',
     ['おせっかいにならないか心配です。', '必要かどうか聞きたいです。', '本人の意思です。'],
     '後輩を手伝いたい', 'おせっかいにならないか心配', '必要かどうか聞きたい', '本人の意思', '声をかけられない'),
    ('話したいことをメモした。姉に相談したいのに、なかなか言い出せない。', '',
     ['姉の都合です。', 'できれば直接話したいです。', '自分の気持ちです。'],
     '姉に相談したい', '姉の都合', 'できれば直接話したい', '自分の気持ち', 'なかなか言い出せない'),
    ('友達の力になりたいけど、声をかけるのをためらってる。', 'メッセージを読み返した。',
     ['相手の反応です。', 'まず話を聞きたいです。', '相手のペースです。'],
     '友達の力になりたい', '相手の反応', 'まず話を聞きたい', '相手のペース', '声をかけるのをためらっている'),
])
def test_saved_question_map(
        choice_sql_source, monkeypatch, memo, action, replies, status, check, wish, value, last):
    db = choice_sql_source
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    monkeypatch.setenv('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1')
    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', AsyncMock())
    with contextmanager(home.natural_questions.__wrapped__)(db, monkeypatch) as make:
        user, parent = home._input(make, db, 'premium', memo, action, ['生活'], '不安', 'medium')
        owner = home._replay(monkeypatch, 'もう決めましたね。', [])
        dto = home.run(owner.start(user, parent))
        for i, text in enumerate(replies):
            if i:
                dto = home.run(home.cont(owner, user, dto, f'continue-{i}'))
            assert dto['pending_question'] and not dto['current_observation']
            dto = home.run(home.answer(owner, user, dto, text, f'answer-{i}'))
        assert dto['state'] == 'COMPLETED' and dto['issued_count'] == 3
        assert dto == home.run(owner.get(user, parent))
        prepared = home.maps.prepare_semantic_map(user, home.sql_snapshot(db, user),
            prompt_version=home.core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
        service = home.service
        initial = home.run(service.ensure_map(user, model_source=home._model(prepared), paid_only=True))
        assert initial['report_id']
        for tier in ('plus', 'premium', 'plus', 'premium'):
            assert 'code' not in db.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
            view = service.map_response_for_renderer(home.run(service.ensure_map(user, ensure=False)), 'semantic.v3')
            assert view['report_id'] == initial['report_id']
            node, = view['meta']['nodes']
            assert node['node_kind'] == 'STATE_CONTEXT' and not view['meta']['edges']
            assert node['title'].endswith(last)
            assert status in view['content_text']
            if '未定' not in last:
                assert '未定' not in node['title'] and 'どちら' not in view['content_text']
            if '下書き' in action:
                assert '返信の下書きを作りました' in view['content_text']
            for body in (view['content_text'], node['explanation']):
                assert check in body and wish in body and '決めました' not in body
                assert (value in body) == (tier == 'premium')
            raw = home.run(service._rpc('analysis_cumulative_evidence',
                dict(p_user_id=user, p_id=view['report_id'], p_node=node['node_ref'])))
            original, = service._project_evidence(user, raw)
            assert original['id'] == parent


def test_no_extra_claim_actor_or_negation():
    choice = '家まで電車で帰るか歩くか、まだ迷っています'
    prep = '電車の時間を調べた'
    for text in (f'{choice}\n{prep}\n電車にした', f'{choice}\n友人が{prep}', f'{choice}\n{prep}わけではない',
                 f'{choice}\n{prep}\n{prep}', f'{choice}\n献立を見た'):
        assert not q.pending_experience(text, '')
    for answers in (['気になるのは交通費ではないです'], ['時間です', '早く帰りたいと思っていません'],
                    ['気になるのは交通費が心配です'], ['時間です', '早く帰りたいです', '安全と思う']):
        assert not _daily(choice, prep, answers)


def test_intent_without_a_preparation_is_not_a_choice_between_two_options():
    reading = _daily('先輩に相談したいけど、言い出せない。', '', ['先輩の負担です。'])
    assert reading['label'].endswith('言い出せない')
    assert '未定' not in str(reading) and '決まっていません' not in str(reading)


def test_model_guidance_names_each_bound_field_but_does_not_copy_answers():
    from cocolon_meaning_experience_engine.cores.analysis.answered_replies import held_answer_guidance

    def source(number, text, path='memo'):
        return dict(field=number, text=text, field_path=path,
                    source_role='ORIGINAL_INPUT' if number < 3 else 'SUPPLEMENTAL_ANSWER')

    fields = [source(1, '週末の飲み会を断りたいけれど、切り出せない。'),
              source(2, '返信の下書きを作った。', 'memo_action'),
              source(3, '断り方です。'), source(4, 'お礼を言いたいです。'), source(5, '相手の気持ちです。')]
    for end in (3, 4, 5):
        guide = held_answer_guidance(dict(records=[{}], fields=fields[:end]))
        assert all(f'field {n}' in guide for n in range(1, end + 1))
        assert f'field {end + 1}' not in guide
        assert all(f['text'] not in guide for f in fields)
    for bundle in (fields[:2], fields[:2] + fields[3:], fields[:4] + [source(5, 'わかりません。')],
                   [dict(fields[0], fragment_is_complete_field=False), *fields[1:]]):
        assert not held_answer_guidance(dict(records=[{}], fields=bundle))
    assert not held_answer_guidance(dict(records=[{}, {}], fields=fields))
