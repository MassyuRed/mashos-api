"""Keep two preparations distinct when the occasion and concern are the same."""
import pytest

from cocolon_meaning_experience_engine.observation_action_context import receive_action_context
from test_emlis_mixed_preparations import _details


@pytest.mark.parametrize('memo,previous,current', [
    ('明日の演奏会に出るのが楽しみ。でも、途中で間違えないか不安。', 'ギターを練習した', '譜面を確認した'),
    ('初めての国内旅行が楽しみ。でも、電車に乗り遅れないか不安。', '出発時刻を確認した', '駅までの行き方を調べた'),
])
def test_changed_preparation_needs_same_focus(memo, previous, current):
    record = dict(memo=memo, memo_action=current + '。', created_at='2026-12-15T02:00:00Z', category=['趣味'],
                  emotions=['不安', '喜び'], emotion_details=_details('strong', 'weak'))
    older = dict(record, memo=memo.replace('明日', '明後日'), memo_action=previous + '。',
                 created_at='2026-12-14T02:00:00Z', emotion_details=_details('weak', 'strong'))
    draft = '練習を重ねたことで自信がついたのですね。'
    text = receive_action_context(record, draft, [dict(original=older)])
    assert 'とても楽しみ' in text and '少し不安' in text and '不安は小さく' in text
    assert f'前は「{previous}」、今回は「{current}」' in text and '自信' not in text
    other = dict(original=dict(older, category=['仕事']))
    alone = receive_action_context(record, draft, [other])
    assert current in alone and '少し不安' in alone and 'とても楽しみ' in alone
    close = ('安心して旅に出られるよう、Emlisも願っています。' if '旅行' in memo
             else '演奏を楽しめるよう、Emlisも応援しています。')
    assert text.endswith(close) and alone.endswith(close)
    assert not any(invented in alone for invented in (previous, '自信', '前より', '前の記録'))
    assert receive_action_context(record, draft, [dict(other, answers=[{}])]) is None
    for change in [dict(memo_action='姉が' + current + '。'), dict(memo_action='資料を確認した。'),
                   dict(memo=memo.replace('不安', '心配')), dict(memo='前の記録を訂正。' + memo),
                   dict(memo_action='母に調べてもらった。')]:
        assert receive_action_context(dict(record, **change), draft, [dict(original=older)]) is None
