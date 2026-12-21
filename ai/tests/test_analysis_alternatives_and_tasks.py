"""An explicit alternative and a wish to get started describe different states."""
import pytest

from cocolon_meaning_experience_engine import emlis_question as q
from cocolon_meaning_experience_engine.cores.analysis.answered_replies import _daily, held_answer_guidance
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_analysis_daily_lines import test_saved_question_map as _saved
from test_emlis_question_wording import choose, bind


@pytest.mark.parametrize('memo,action,replies,status,check,wish,value,last', [
    ('学校までバスで行くか、それとも歩くか、少し迷っています。', 'バスの運賃を調べた。',
     ['運賃がいちばん気になっています。', 'できれば、余裕を持って着きたいです。', '安全性です。'],
     'バスで行くか、歩くか', '運賃がいちばん', 'できれば、余裕を持って着きたい', '安全性', 'どちらにするかは未定'),
    ('参考書を開いた。資格の勉強をしたいけど、なかなか手につかない。', '',
     ['試験までの時間が少し心配です。', '問題を解きたいです。', '理解することです。'],
     '資格の勉強をしたい', '試験までの時間が少し心配', '問題を解きたい', '理解すること', 'なかなか手につかない'),
    ('夕食は自炊するかそれとも外食するか決めかねています。', '食材を確認した。',
     ['洗い物が一番心配です。', 'できたら、手間を省きたいです。', 'おいしさです。'],
     '自炊するか、外食するか', '洗い物が一番心配', 'できたら、手間を省きたい', 'おいしさ', 'どちらにするかは未定'),
    ('自分で調べるか、それとも先輩に相談するかで悩んでいます。', '質問をまとめました。',
     ['先輩の時間が気がかりです。', 'できれば、意見を聞きたいです。', '正確さです。'],
     '自分で調べるか、先輩に相談するか', '先輩の時間が気がかり', 'できれば、意見を聞きたい', '正確さ', '先輩に相談するかどうかは未定'),
    ('明日は散歩に行くか、それとも自宅で休むか考えている。', '天気予報を調べた。',
     ['天気がちょっと気がかりです。', '外の空気を吸いたいです。', '健康です。'],
     '散歩に行くか、自宅で休むか', '天気がちょっと気がかり', '外の空気を吸いたい', '健康', 'どちらにするかは未定'),
    ('新しい時計を買うかどうか迷っています。', '重さを比べた。',
     ['予算が一番気になります。', '長く使いたいです。', '品質を大事にしたいです。'],
     '新しい時計を買うかどうか', '予算が一番', '長く使いたい', '品質を大事にしたい', '買うかどうかは未定'),
    ('次の勉強会に参加しようか迷っています。', '会場を確認した。',
     ['帰りの時間です。', 'できれば、早めに帰りたいです。', '翌日の予定です。'],
     '勉強会に参加するかどうか', '帰りの時間', 'できれば、早めに帰りたい', '翌日の予定', '勉強会に参加するかどうかは未定'),
    ('企画書を書きたいのに、なかなか取りかかれません。', '提出期限を確認した。',
     ['締め切りが心配です。', 'まず見出しを書きたいです。', 'わかりやすさです。'],
     '企画書を書きたい', '締め切りが心配', 'まず見出しを書きたい', 'わかりやすさ', 'なかなか取りかかれない'),
    ('レポートを書きたいけど、まだ手をつけられない。', '資料を読み返した。',
     ['書き出しが気になります。', '資料を整理したいです。', '正確さです。'],
     'レポートを書きたい', '書き出し', '資料を整理したい', '正確さ', 'まだ手をつけられない'),
    ('部屋を片付けたいのに、どうしても始められない。', '掃除道具を用意した。',
     ['物の多さです。', '床から片付けたいです。', '動きやすさです。'],
     '部屋を片付けたい', '物の多さ', '床から片付けたい', '動きやすさ', 'どうしても始められない'),
    ('机の上を片づけたいけど、つい後回しにしている。', '片付ける場所を確認した。',
     ['片付ける順番です。', '書類を整理したいです。', '使いやすさです。'],
     '机の上を片づけたい', '片付ける順番', '書類を整理したい', '使いやすさ', 'つい後回しにしている'),
    ('英語の勉強をしたいのに、まだ始められていない。', '予定表を見た。',
     ['続けられるか心配です。', 'できれば毎日少しずつ進めたいです。', '自分のペースです。'],
     '英語の勉強をしたい', '続けられるか心配', 'できれば毎日少しずつ進めたい', '自分のペース', 'まだ始められていない'),
])
def test_saved_choice_or_task(choice_sql_source, monkeypatch, memo, action, replies, status, check, wish, value, last):
    _saved(choice_sql_source, monkeypatch, memo, action, replies, status, check, wish, value, last)
    reading = _daily(memo, action, replies)
    if '未定' not in last:
        assert 'もし' in reading['description'] and 'としたら' in reading['description']
        assert '進めるとき' in reading['detail'] and '伝えるとき' not in reading['detail']
        assert any('場合の希望' in side for side in reading['context'])
    if '参考書' in memo:
        assert '参考書を開きました。' in reading['description']


@pytest.mark.parametrize('separator', ['か、それとも', 'かそれとも', 'か、それとも、'])
@pytest.mark.parametrize('tier', ['Q3_PLUS', 'Q3_PREMIUM'])
def test_same_binding_for_an_explicit_alternative(separator, tier):
    thread, plan, question = choose(f'明日は自宅で休む{separator}散歩に行くか迷っています。', '天気を見た。', tier=tier)
    assert '自宅で休むか、散歩に行くか' in question.prompt_private
    bind(thread, plan, question)


def test_no_single_option_other_actor_or_answer_reversal():
    for text in ('自炊するか、それとも家で作るか迷う。', '兄は徒歩か、それともバスか迷っている。',
                 '徒歩か、それとも電車か、それともバスか迷う。', '歩くかそれともバスで行くか、もう決めた。'):
        assert not q.pending_experience(text, '')
    memo = '歩くか、それともバスで行くか迷っています。'
    for bad in (['運賃が一番心配ではありません。'], ['運賃は弟の気がかりです。'],
                ['時間です。', 'できれば、歩きたくないです。']):
        assert not _daily(memo, '', bad)


def test_study_guidance_cannot_imply_an_outgoing_reply():
    fields = [dict(field=1, source_role='ORIGINAL_INPUT', field_path='memo', text='資格の勉強をしたいけど、手につかない。'),
              dict(field=2, source_role='SUPPLEMENTAL_ANSWER', field_path='memo', text='試験までの時間です。')]
    guide = held_answer_guidance(dict(fields=fields, records=[{}]))
    assert '進み具合' in guide and '伝えていません' not in guide


def test_plan_requests_both_options_and_all_actual_answers_without_deciding():
    fields = [dict(field=1, source_role='ORIGINAL_INPUT', field_path='memo',
                   text='学校までバスで行くか、それとも歩くか、少し迷っています。'),
              dict(field=2, source_role='ORIGINAL_INPUT', field_path='memo_action', text='バスの運賃を調べた。')]
    material = dict(fields=fields, records=[{}])
    assert not held_answer_guidance(material)
    for index, answer in enumerate(('運賃がいちばん気になっています。', 'できれば、余裕を持って着きたいです。', '安全性です。'), 3):
        fields.append(dict(field=index, source_role='SUPPLEMENTAL_ANSWER', field_path='memo', text=answer))
        guide = held_answer_guidance(material)
        assert '両方の選択肢' in guide and '決めたとは読みません' in guide
        assert f'field {index}' in guide and f'field {index + 1}' not in guide
    fields[-1]['text'] = '今は答えたくありません。'
    assert not held_answer_guidance(material)
