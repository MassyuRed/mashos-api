"""News about another person's selection is distinct from my own upcoming event."""
import pytest

from cocolon_meaning_experience_engine.observation_action_context import receive_action_context
from test_emlis_mixed_preparations import _details


@pytest.mark.parametrize('sender,who,news,when,event', [
    ('姉', 'お姉さん', '就職', '明日', '面接'), ('弟', '弟さん', '進学', '来週', '試験'),
    ('妹', '妹さん', '出場', '明後日', '審査'),
])
def test_keep_the_reported_success_separate_from_my_event(sender, who, news, when, event):
    memo = f'{sender}の{news}が決まって嬉しい。でも、{when}の自分の{event}が不安。'
    record = dict(memo=memo, memo_action=f'{sender}から「{news}が決まった」と連絡が来た。',
                  emotions=['不安', '喜び'], emotion_details=_details('medium', 'strong'))
    draft = f'ご自身の{news}が決まってとても嬉しいのですね。{who}の{event}が少し不安なのですね。'
    corrected = receive_action_context(record, draft, [])
    assert f'{who}から「{news}が決まった」と連絡' in corrected
    assert f'{when}はご自身の{event}があって、とても不安' in corrected
    assert 'とても嬉しい' not in corrected and '少し不安' not in corrected
    assert receive_action_context(record, corrected, []) is None
    for alternative in [
        dict(record, memo_action=f'母から「{news}が決まった」と連絡が来た。'),
        dict(record, memo_action=f'{sender}から「{news}が決まらなかった」と連絡が来た。'),
        dict(record, memo_action=f'{sender}から「転職が決まった」と連絡が来た。'),
        dict(record, memo=memo.replace('自分の', sender + 'の')),
        dict(record, memo=memo.replace('決まって', '決まりそうで')),
    ]:
        assert receive_action_context(alternative, draft, []) is None
