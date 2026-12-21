"""Keep the strength of a concern with the answer that expressed it."""
import pytest

from cocolon_meaning_experience_engine import emlis_question as q
from cocolon_meaning_experience_engine.cores.analysis.answered_replies import _daily
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_analysis_unsettled_home_choices import test_saved_consideration_shows_the_answer_and_open_decision as _saved


@pytest.mark.parametrize('memo,action,replies,status,check,wish,value,decision', [
    ('駅までタクシーで行くか歩くか、悩んでいます。', 'ルートを調べた。',
     ['交通費が少し気になります。', 'できれば早く着きたいです。', '大切にしたいのは安全です。'],
     'タクシーで行くか、歩くか', '交通費が少し気に', 'できれば早く着きたい', '安全', 'どちらにするか'),
    ('昼ご飯は外食するか家で食べるか、少し迷っています。', '予算を見た。',
     ['食費がちょっと心配です。', 'できたらゆっくり食べたいです。', '優先したいのは休む時間です。'],
     '外食するか、家で食べるか', '食費がちょっと心配', 'できたらゆっくり食べたい', '休む時間', 'どちらにするか'),
    ('今から原稿を書くか明日に回すか迷っています。', '締め切りを確認した。',
     ['締め切りがかなり気になっています。', 'できれば早く終わらせたいです。', '大事にしたいのは正確さです。'],
     '原稿を書くか、明日に回すか', '締め切りがかなり気に', 'できれば早く終わらせたい', '正確さ', '原稿をいつ書くか'),
    ('このスニーカーを買うかどうか考え中です。', '口コミを読みました。',
     ['値段がとても気になります。', 'できれば毎日履きたいです。', '大切にしたいのは履き心地です。'],
     'スニーカーを買うかどうか', '値段がとても気に', 'できれば毎日履きたい', '履き心地', '買うかどうか'),
    ('次の休みは外に出るか自宅で休むか迷う。', 'カレンダーを見た。',
     ['天気が少し心配です。', 'できたら気分転換をしたいです。', '優先したいのは体調です。'],
     '外に出るか、自宅で休むか', '天気が少し心配', 'できたら気分転換をしたい', '体調', 'どちらにするか'),
    ('今日中に返信するか明日の朝にするか悩んでいます。', '文面を読み返した。',
     ['相手の都合が少し気になっています。', 'できれば丁寧に伝えたいです。', '大切にしたいのは相手の気持ちです。'],
     '今日中に返信をするか、明日の朝にするか', '相手の都合が少し気に', 'できれば丁寧に伝えたい', '相手の気持ち', 'どちらにするか'),
    ('先輩に相談するか自分で進めるか、まだ決めかねている。', '資料を読み返した。',
     ['先輩の負担です。', '進め方を確認したいです。', '相手の時間です。'],
     '先輩に相談するか、自分で進めるか', '先輩の負担', '進め方を確認したい', '相手の時間', '先輩に相談するかどうか'),
    ('自分で考えるか姉に相談するか迷ってる。', '相談したいことをメモした。',
     ['姉の都合が気になります。', '話を聞いてほしいです。', '自分の気持ちです。'],
     '自分で考えるか、姉に相談するか', '姉の都合が気に', '話を聞いてほしい', '自分の気持ち', '姉に相談するかどうか'),
    ('週末の写真展に行こうかどうか、迷い中。', '開館時間を調べた。',
     ['混雑です。', 'ゆっくり作品を見たいです。', '自分のペースです。'],
     '週末の写真展に行くかどうか', '混雑', 'ゆっくり作品を見たい', '自分のペース', '週末の写真展に行くかどうか'),
    ('予定表を見た。来月の同窓会に参加するかどうか考えています。', '',
     ['帰りの時間が心配です。', '久しぶりに友達と話したいです。', '翌日の予定です。'],
     '同窓会に参加するかどうか', '帰りの時間が心配', '久しぶりに友達と話したい', '翌日の予定', '来月の同窓会に参加するかどうか'),
    ('陶芸教室に申し込むか、今回は見送るかで悩んでいる。', '受講料を確認した。',
     ['費用が気になります。', '新しいことに挑戦したいです。', '予算です。'],
     '陶芸教室に申し込むか、今回は見送るか', '費用が気に', '新しいことに挑戦したい', '予算', '陶芸教室に申し込むかどうか'),
    ('今度の講習会に申し込もうかどうか決めきれない。', '案内を読んだ。',
     ['日程です。', '仕事に活かしたいです。', '学べる内容です。'],
     '講習会に申し込むかどうか', '日程', '仕事に活かしたい', '学べる内容', '今度の講習会に申し込むかどうか'),
])
def test_answered_choice_keeps_the_subject_and_modifiers(
        choice_sql_source, monkeypatch, memo, action, replies, status, check, wish, value, decision):
    scene = q.pending_experience(memo, action)
    assert check in q.schedule_prompt(scene, replies[:1])[1]
    assert wish in q.schedule_prompt(scene, replies[:2])[1]
    assert not q.schedule_prompt(scene, replies)
    _saved(choice_sql_source, monkeypatch, memo, action, replies, status, check, wish, value, decision)


@pytest.mark.parametrize('answers', [
    ['妹は天気が少し心配です。'], ['天気が少し。'], ['天気が少し心配だった。'],
    ['天気が少し気になると言われました。'], ['天気が少し気になります。出かけます。'],
    ['天気が少し心配ではないです。'], ['天気です。', 'できれば姉は休みたいです。'],
    ['天気です。', 'できれば明日やりたいです。'], ['天気です。', 'できれば休みたいわけではありません。'],
    ['天気です。', '休みたいです。', '大切にしたいのは健康を優先したいです。'],
    ['天気です。', '休みたいです。', '友人が優先したいのは健康です。'],
])
def test_modifiers_do_not_excuse_contradictory_or_unrelated_answers(answers):
    assert not _daily('次の休みは外に出るか自宅で休むか迷う。', '', answers)


@pytest.mark.parametrize('memo,action,replies,condition', [
    ('同窓会に参加するかどうか迷っています。', '予定表を見た。',
     ['帰りの時間が心配です。', '久しぶりに友達と話したいです。'], '参加する'),
    ('週末の写真展に行こうかどうか、迷い中。', '開館時間を調べた。',
     ['混雑です。', 'ゆっくり作品を見たいです。'], '行く'),
    ('今度の講習会に申し込もうかどうか決めきれない。', '案内を読んだ。',
     ['日程です。', '仕事に活かしたいです。'], '申し込む'),
])
def test_reply_to_if_question_keeps_the_condition_in_both_views(memo, action, replies, condition):
    scene = _daily(memo, action, replies)
    assert '未定' in scene['label']
    assert f'もし{condition}としたら、' in scene['description']
    assert scene['description'] == scene['detail']
    assert scene['context'][-1].startswith(f'{condition}場合の希望')


def test_joint_qualification_can_be_reviewed_but_unknown_answer_cannot_be_published():
    from types import SimpleNamespace
    from cocolon_meaning_experience_engine.cores.analysis.answered_replies import answered_structures

    prep = '予定表を見た。'
    choice = '来月の同窓会に参加するかどうか考えています。'
    concern = '帰りの時間が心配です。'
    wish = '久しぶりに友達と話したいです。'
    priority = '翌日の予定です。'
    binding = SimpleNamespace(record_ref='one', pending_daily_choice=True, reply_reasons=())
    source = SimpleNamespace(frozen=SimpleNamespace(
        sources=[binding], members=[SimpleNamespace(saved_record_ref='one')]), fields=[])
    fields, evidence = [], []
    for i, text in enumerate((prep + choice, concern, wish, priority), 1):
        source.fields.append((i, text, 'one', None))
        fields.append(dict(field=i, record=1, field_path='memo', text=text,
                           source_role='ORIGINAL_INPUT' if i == 1 else 'SUPPLEMENTAL_ANSWER'))
        evidence.append(dict(field=i, quote=text))

    def candidates(*unknowns, preview=False):
        unit = dict(evidence=evidence, source_mode='RECORDED',
                    unknowns=[dict(source_field=i, source_quote=s) for i, s in unknowns])
        node = dict(node_id='n1', perspective='SELF', units=[unit])
        return list(answered_structures(source, dict(fields=fields), [node], set(), preview=preview))

    for unresolved in ((1, choice), (1, choice.rstrip('。'))):
        assert candidates(unresolved, (2, concern), preview=True)
        assert not candidates(unresolved, (2, concern))
        result, = candidates(unresolved)
        assert 'もし参加するとしたら' in result['visible']['description']
        assert '参加するかどうかは未定' in result['scenes'][0][1]
        for other in ((1, prep), (2, '心配'), (3, wish), (4, priority), (1, concern)):
            assert not candidates(unresolved, other, preview=True)
            assert not candidates(unresolved, other)
    evidence.pop()
    assert not candidates((1, choice), (2, concern), preview=True)
