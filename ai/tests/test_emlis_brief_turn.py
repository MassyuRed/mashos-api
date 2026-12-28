"""A standard Free first turn can use the short form without changing the source."""
import json
import pytest
from test_emlis_receiving_news import _replay, _input, natural_questions as natural_questions, qdb as qdb, run
from cocolon_meaning_experience_engine.natural_reply import build_natural_reply_messages
from dataclasses import replace


@pytest.mark.parametrize('tier', ['free','plus','premium'])
def test_writer_identity_is_bound_for_a_new_short_turn_only(tier, natural_questions, qdb, monkeypatch):
    memo = '完成までに間に合うかどうかが心配。'
    action = '明日の発表の資料を作った。'
    u, key = _input(natural_questions, qdb, tier, memo, action, ['仕事'], '不安', 'medium')
    calls = []
    service = _replay(monkeypatch, '明日の発表の資料を作りながら、間に合うか心配なんですね。', [])
    source = service.natural_reply_source
    async def capture(request):
        calls.append(request)
        return await source(request)
    capture.model = source.model
    service.natural_reply_source = capture
    result = run(service.start(u,key))
    if result.get('pending_question'):
        assert tier!='free' and not calls
        return
    assert len(calls)==1 and result['state']=='COMPLETED'
    request, = calls
    assert request.brief_free_turn is (tier=='free')
    turns = build_natural_reply_messages(request)
    old = build_natural_reply_messages(replace(request,brief_free_turn=False))
    assert turns[-1] == old[-1] and (turns!=old) == (tier=='free')
    if tier=='free':
        assert 'Emlis' in turns[0]['content'] and '心配' in turns[0]['content'] and memo not in turns[0]['content']
        user_input=json.loads(turns[-1]['content'])
        assert user_input['records'][0]['metadata']['category']==['仕事']
        assert [a['text'] for a in user_input['records'][0]['active_fields']]==[memo,action]
        saved=run(service.store.read(u,input_id=key))
        assert saved['events'][1]['payload']['free_turn']=='brief.v1'
    assert run(service.get(u,key))==result and len(calls)==1


@pytest.mark.parametrize('writer,accepted', [
    ('休みの日にまで連絡が来るのは、嫌だったんですね。少しお疲れなのではないでしょうか。', True),
    ('休みの日にまで連絡が来るのは、嫌だったんですね。いま、どうしたいですか？', True),
    ('休みの日にも連絡が来てお疲れなのではないでしょうか。', False),
    ('どうしたいですか？ 連絡は嫌だったんですね。', False),
])
def test_only_the_complete_valid_observation_before_an_extra_question_survives(
        natural_questions, qdb, monkeypatch, writer, accepted):
    u, key = _input(natural_questions, qdb, 'free', '休みの日にまで連絡が来るのは嫌だった。',
                    'メッセージを閉じた。', ['仕事'], '怒り', 'medium')
    calls = []
    service = _replay(monkeypatch, writer, calls)
    result = run(service.start(u, key))
    assert result['pending_question'] is None and len(calls) == 1
    if accepted:
        assert result['state']=='COMPLETED'
        assert result['current_observation']['text']=='休みの日にまで連絡が来るのは、嫌だったんですね。'
    else:
        assert result['state']=='RESPONSE_FAILED'
    assert result == run(service.get(u, key)) and len(calls) == 1


@pytest.mark.parametrize('memo,action,mood,want', [
    ('楽しみにしていたのに雨。','窓の外を見た。','悲しみ','楽しみにしていた分、残念でしたね'),
    ('楽しみにしていたのに雨。','窓の外を見た。','喜び', None),
    ('手が震えて話せなかった。','会議で新しい企画について発表。','不安','不安でしたね'),
    ('手が震えて話せなかった。','会議で同僚が新しい企画について発表。','不安',None),
    ('休みの日まで連絡が来るのは嫌だ。','メッセージを閉じた。','怒り','腹が立ちますよね'),
    ('休みの日まで連絡が来るのは嫌だ。','母がメッセージを閉じた。','怒り',None),
    ('続きを読みたい。','図書館に立ち寄った。','喜び','楽しみ'),
    ('続きを読みたい。','まだ図書館に立ち寄っていない。','喜び',None),
])
def test_written_scene_only(memo, action, mood, want):
    from cocolon_meaning_experience_engine.observation_voice import _brief_contrast
    text = _brief_contrast(dict(memo=memo, memo_action=action, emotions=[mood],
                                emotion_details=[dict(type=mood, strength='medium')]))
    if want:
        assert want in text and text.count('。') <= 2
    else:
        assert text is None
