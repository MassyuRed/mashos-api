"""Japanese recipient voice is specific to Emlis, including follow-ups."""

import json
from types import SimpleNamespace

import httpx
import pytest

from cocolon_meaning_experience_engine.natural_reply import (
    QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource)
from cocolon_meaning_experience_engine.observation_voice import (
    polite_text, respectful_observation, unresolved_wish)
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import _active_application_owner
from test_emlis_q2_application import run


@pytest.mark.parametrize('before,after', [
    ('届いたんだな。少しの不安も確かにある。Emlisにはそう読める。迷っているんだろうな。',
     '届いたんですね。少しの不安も確かにあります。Emlisにはそう読めます。迷っているのでしょうね。'),
    ('「『また来る？』と聞いたんだよ」と教えてくださったのですね。\n\n返事はまだ分からない。',
     '「『また来る？』と聞いたんだよ」と教えてくださったのですね。\n\n返事はまだ分からないのですね。'),
    ('前は楽しかったですね。今は違うんだ。次は少し怖いです。', '前は楽しかったですね。今は違うんです。次は少し怖いです。'),
    ('その日に選んだ。', 'その日に選んだのですね。'),
    ('その日に読んだね。', 'その日に読んだのですね。'),
    ('嬉しかった.まだ迷っている。', '嬉しかったのですね.まだ迷っています。'),
    ('嬉しくなかった。Emlisもそう感じた。', '嬉しくなかったのですね。Emlisもそう感じました。'),
    ('あの頃はつらかった。今は落ち着いています。', 'あの頃はつらかったのですね。今は落ち着いています。'),
    ('準備している！　何をするかはまだ分からない', '準備しています！　何をするかはまだ分からないのですね'),
    ('友人の「うれしいな。ありがとう！」という言葉が残っている。', '友人の「うれしいな。ありがとう！」という言葉が残っています。'),
    ('「今はつらい」と伺いました。\nEmlisも覚えています。', '「今はつらい」と伺いました。\nEmlisも覚えています。'),
    ('乗り換えがとても心配なんだね。\nどうか迷わずに着けますように。',
     '乗り換えがとても心配なんですね。\nどうか迷わずに着けますように。'),
    ('「また来てね」と言われたのですね。また会えますように！',
     '「また来てね」と言われたのですね。また会えますように！'),
])
def test_only_change_the_enclosing_voice(before, after):
    assert polite_text(before) == after
    assert polite_text(after) == after


@pytest.mark.parametrize('text', [
    'また会えるように。',
    'また会えますようにと。',
    '以前にもお伝えしましたように。',
    'また会えますように\nと伝えたのですね。',
    '一人で悩んでいたのか。どうか少しでも不安が和らぎますように。',
])
def test_only_a_complete_polite_wish_can_close_an_observation(text):
    assert polite_text(text) is None


def application(memo, action='', **kw):
    return SimpleNamespace(material_json=json.dumps({
        'current': {'memo': memo, 'memo_action': action, 'emotions': ['喜び', '不安']}, **kw
    }, ensure_ascii=False))


def test_unsupported_voice_cannot_bypass_the_check_or_reuse_a_discarded_answer():
    request = application('何を書くか迷っています。', interpretation_corrections=[{'text': '古い解釈'}])
    reply = respectful_observation('「閉じない引用だから常体だ。', request, initial=False)
    assert '古い解釈' not in reply and '常体' not in reply and polite_text(reply) == reply


def test_a_tentative_choice_is_distinct_from_a_decision_in_another_topic():
    memo = ('歌詞が届いたと思った。音程を褒められるより嬉しかった。'
            '来月も歌いたい気持ちはあるけど、広い会場で歌うのは不安だ。')
    request = application(memo, '申し込みの期限を手帳に記入した。')
    for bad in ('参加を決めたのですね。', '嬉しかったようです。申し込みを手帳に記入したのですね。'):
        reply = respectful_observation(bad, request, initial=True)
        assert '歌詞が届いた' in reply and '音程を褒められるより' in reply
        assert '不安なのですね。' in reply and '決めた' not in reply and '手帳' not in reply
    for request in (application(memo, '歌うことにしました。'),
                    application(memo, current_answers=[dict(text='もう申し込みました。')]),
                    application('「' + memo + '」と妹が言った。')):
        assert not unresolved_wish(json.loads(request.material_json))
        reply = 'お話しくださってありがとうございます。'
        assert respectful_observation(reply, request, initial=True) == reply


def test_keep_the_good_sentence_when_a_decision_is_not_in_evidence():
    request = application('行きたい気持ちはあるけど、まだ迷っている。')
    reply = respectful_observation('まだ迷っているんですね。参加を決断したのですね。', request, initial=True)
    assert reply == 'まだ迷っているんですね。'
    accurate = '参加するかどうかはまだ決めていないのですね。'
    assert respectful_observation(accurate, request, initial=True) == accurate


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('draft', [
    ('友達から「なんか雨の匂いがするね」と返ってきたんだな。少しの不安も確かにある。'
     '応募をカレンダーに登録したことで自信を持っているように読める。その成功体験が力になっているんだろうな。'),
    '写真が上手だと言われるよりも嬉しかったのですね。写真展への応募も決めたのですね。',
    '写真が上手だと言われるよりも嬉しかったのですね。勇気が少し足りないのですね。',
])
def test_draft_is_checked_before_receipt_and_saved_for_reread(natural_questions, qdb, monkeypatch, tier, draft):
    memo = ('自分が写真を撮ったときに感じていた空気まで、誰かに伝わるんだなって思った。'
            '写真が上手だと言われるよりも、ずっと嬉しかった。\n'
            '今度の写真展にも出してみたい気持ちはあるけど、知らない人に自分の写真を見てもらうとなると、少し勇気がいるな。')
    action = ('雨上がりの商店街を撮った写真を友達に送ったら、「なんか雨の匂いがするね」と返ってきた。\n'
              'そのあと、地元の写真展の募集ページを開いて、応募の締め切りをカレンダーに登録した。')
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    details = [dict(type='喜び', strength='strong'), dict(type='不安', strength='weak')]
    assert 'code' not in qdb.query(
        "update public.emotions set memo_action=$2, category=array['趣味','人間関係'], "
        "emotion_details=$3, emotions=array['喜び','不安'] where id=$1", [parent, action, json.dumps(details)])
    prompts = []

    def transport(request):
        prompts.append(json.loads(request.content)['messages'][0]['content'])
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': draft}}]})

    provider = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='synthetic-only', transport=httpx.MockTransport(transport))
    owner = _active_application_owner(monkeypatch, provider, 'paid', display_name='テスト')
    saved = run(owner.start(user, parent))
    assert saved['state'] == 'COMPLETED'
    text = saved['current_observation']['text']
    assert '上手だと言われるよりも' in text and '空気まで' in text and 'ずっと嬉しかったのですね。' in text
    assert '出してみたい' in text and '少し勇気がいるのですね。' in text
    assert all(word not in text for word in ('決めた', '応募を', '自信', '足りない', '成功体験', 'んだな'))
    assert run(owner.get(user, parent)) == saved
    snapshot = run(owner.store.read(user, input_id=parent))
    assert snapshot['original']['memo'] == memo and snapshot['original']['memo_action'] == action
    receipt, = [event['payload'] for event in snapshot['events']
                if event['payload'].get('stage') == 'NATURAL_REPLY_RECEIVED']
    assert receipt['reply']['text'] == text and receipt['provider_reply_text'] == draft
    assert len(prompts) == 1 and '敬語' in prompts[0]
