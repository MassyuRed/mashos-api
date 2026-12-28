"""A standard Free first turn can use the short form without changing the source."""
import json
import pytest
from test_emlis_receiving_news import _replay, _input, natural_questions, qdb, run  # noqa: F401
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
        assert '聞き手' in turns[0]['content'] and memo not in turns[0]['content']
        user_input=json.loads(turns[-1]['content'])
        assert user_input['records'][0]['metadata']['category']==['仕事']
        assert [a['text'] for a in user_input['records'][0]['active_fields']]==[memo,action]
        saved=run(service.store.read(u,input_id=key))
        assert saved['events'][1]['payload']['free_turn']=='brief.v1'
    assert run(service.get(u,key))==result and len(calls)==1
