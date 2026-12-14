"""A supplemental answer does not change who spoke, how strongly or when they felt it."""
import httpx
import pytest

from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import _active_application_owner
from test_emlis_q2_application import answer, run


@pytest.mark.parametrize('tier', ['plus', 'premium'])
def test_received_answer_perspective_through_storage(natural_questions, qdb, monkeypatch, tier):
    request = '朗読会の進行を頼まれたのに、嬉しくなかった。'
    invitation = '灯台の見学に誘われたのに、悲しかった。'
    praise = '褒められたのに、嬉しくなかった。'
    cases = (
        (request, 'その時は私は怖くなかったです。', '進行を頼まれたときは怖かったのですね。',
         ('嬉しくなかった', '怖くなかった'), ('怖かった', '嬉しくなくて')),
        (invitation, '今は僕には怖いです。', '見学に誘われたとき、怖かったのですね。',
         ('悲しかった', '今は怖い'), ('怖かった',)),
        (request, 'そのときは私には少し重かったです。', 'そのときは会場が重かったのですね。',
         ('そのとき', '少し重かった'), ('会場',)),
        (request, '今は私には重いです。', '今は私には重いのですね。',
         ('今は重い',), ('私には',)),
        (request, '今は私には少し重いです。', 'Emlisは少し重いです。',
         ('今は少し重い',), ('Emlisは',)),
        (request, 'そのときは怖かったです。', '怖かったのはお母さんだったのですね。',
         ('そのとき', '怖かった'), ('お母さん',)),
        (request, 'その時は少し怖かったです。', 'そのとき、ご友人はとても怖かったのですね。',
         ('少し怖かった',), ('ご友人', 'とても')),
        (praise, 'その時は怖かった。', '妹さんはそのとき怖かったのですね。', ('怖かった',), ('妹さん',)),
        (praise, 'その時は怖かった。', '今はご自身が怖いのですね。', ('怖かった',), ('今は', '怖い')),
        (praise, 'その時は怖かった。', '怖かったわけではないのですね。', ('怖かった',), ('わけではない',)),
        (praise, 'その時は私は嬉しかった。', '嬉しかったのは妹さんなのですね。',
         ('最初の記録では「嬉しくなかった」', '今のお答えでは「嬉しかった」'), ('妹さん', '嬉しくなくて', '訂正')),
        (praise, 'その時はうれしかった。', 'うれしかったのはお父さんなのですね。',
         ('最初の記録では「嬉しくなかった」', '今のお答えでは「うれしかった」'), ('お父さん', '嬉しくなくて')),
        (praise, '書き方を間違えた。その時は嬉しかった。', '嬉しかったのは妹さんなのですね。',
         ('そのときは嬉しかった',), ('妹さん', '嬉しくなかった', '最初の記録')),
        (praise, 'その時は私は嬉しかった。記録が間違っていた。', 'そのときは嬉しくなかったのですね。',
         ('そのときは嬉しかった',), ('嬉しくなかった', '最初の記録')),
        (request, '友人は「書き方を間違えた」と言った。', '最初の記録を訂正してくださったのですね。',
         ('ご友人', '「書き方を間違えた」'), ('訂正',)),
        (request, '友人は「書き方を間違えた」と言った。', 'ご友人の言葉を聞いて、あなたが記録を訂正したのですね。',
         ('ご友人', '「書き方を間違えた」'), ('訂正',)),
        (request, 'その時は嬉しかった。友人は「メモを見た。書き方を間違えた。」と言った。',
         '書き方を間違えたのですね。実は嬉しかったのですね。',
         ('ご友人', '「書き方を間違えた」', 'その時は嬉しかった'), ('実は',)),
        (invitation, '今は僕には怖いです。', '今の怖さが、悲しさとして表れたように感じます。',
         ('悲しかった', '今は怖い'), ('表れた',)),
        (request, '友人は「表現を誤っていた」と言った。', 'そのきっかけとして、ご友人の言葉が心に残ったのですね。',
         ('ご友人', '「表現を誤っていた」'), ('きっかけ', '心に残った')),
        # Keep faithful wording, including a first-person quotation, exactly as generated.
        (praise, 'その時は私は嬉しかった。', '最初は「嬉しくなかった」、今のお答えでは「嬉しかった」と伺いました。', (), ()),
        (praise, 'その時は嬉しかった。書き方を間違えた。', '褒められたときは嬉しかったのですね。', (), ()),
        (praise, 'その時は怖かった。', 'ご自身はそのとき怖かったのですね。', (), ()),
        (praise, '今は怖いです。', '今はご自身が怖いのですね。', (), ()),
        (praise, 'その時は怖くなかった。', '怖かったわけではないのですね。', (), ()),
        (request, '今は私には重いです。', '「今は私には重い」と聞かせてくださったのですね。', (), ()),
        (request, 'その時は怖かったです。', 'そのとき、怖かったのですね。お話しくださってありがとうございます。', (), ()),
        (request, '友人は「書き方を間違えた」と言った。', 'ご友人が「書き方を間違えた」と話されたのですね。', (), ()),
    )
    for memo, written, generated, expected, excluded in cases:
        user, parent, _, _ = natural_questions(tier=tier, memo=memo)
        calls = []

        def respond(_):
            calls.append(generated)
            return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
                {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': generated}},
            ]})

        provider = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
            model=QWEN_9B_NATURAL_ALIAS, api_key='fixture-only', transport=httpx.MockTransport(respond))
        owner = _active_application_owner(monkeypatch, provider, 'paid')
        owner.kokoro_comparison_source = None
        opened = run(owner.start(user, parent))
        assert opened['pending_question'] and not opened['current_observation'] and not calls
        done = run(answer(owner, user, opened, written))
        assert done['state'] == 'COMPLETED' and done['issued_count'] == 1
        assert run(owner.get(user, parent)) == done
        assert calls == [generated]
        assert [row['text'] for row in done['timeline'] if row['kind'] == 'ANSWER'] == [written]
        observed = done['current_observation']['text']
        if not expected:
            assert observed == generated
        assert all(word in observed for word in expected), (written, observed)
        assert not any(word in observed for word in excluded), (written, observed)
