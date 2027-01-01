"""The evidence selected by Gemma must be the author's actual recorded reply."""
import asyncio
import hashlib
import json
from unittest.mock import AsyncMock

from fastapi import HTTPException
import pytest

from test_analysis_named_contacts import _prepare
from test_analysis_reply_anchors import (
    ASK, NO, YES, answer, core, prepared, reader, receipt, read_original_history, service, source,
)


FIRST = '友人から町内清掃の受付を頼まれて、一晩考えてから引き受けた。腕章はどこにしまったかな。'
SECOND = '友人から町内清掃の受付を頼まれて、朝まで考えてから断った。今回は帰省する日だった。'


def test_postscript_is_not_the_decision():
    parent = prepared(FIRST, SECOND)
    assert reader.eligible(parent)
    result = reader.verified(parent, receipt(parent, 0), {})
    assert result['comparison'] is True
    assert '腕章' not in result['visible']['description']
    assert '引き受けた' in result['scenes'][0][2]
    assert not reader.verified(parent, receipt(parent, -1), {})
    assert not reader.verified(prepared(FIRST, SECOND + '書き直す。'), receipt(parent, 0), {})


@pytest.mark.parametrize('postscript', [
    'でもその返事は撤回した。', 'と書いたけど、実際は答えていない。', '違う、答えたのは同僚だ。',
    'これは本人の返事の練習だった。', '引き受けたのは母だ。', 'あとで辞退した。', '「そう言ったのは弟」と聞いた。',
])
def test_postscript_can_invalidate_the_decision(postscript):
    assert not reader.eligible(prepared(FIRST.split('。')[0] + '。' + postscript, SECOND))


def test_context_is_attributed_without_a_new_causal_claim():
    parent = prepared(ASK + '一度は大鍋を使ってみたかった。私は引き受けた。', ASK + '車検で出かける日だ。私は断った。')
    projection = reader.verified(parent, receipt(parent), {})['visible']
    assert '一度は大鍋を使ってみたかった' in projection['description']
    assert '車検で出かける日だ' in projection['description']
    assert 'から断った' not in projection['description']


def test_same_reply_different_conditions_are_not_a_change_of_decision():
    parent = prepared(YES, ASK + '予定が気になって返事を保留した。翌日、午後に時間が取れたので引き受けた。')
    result = reader.verified(parent, receipt(parent), {})
    assert result['comparison'] is False
    assert '断った' not in result['visible']['description']
    assert read_original_history(parent, selection=receipt(parent))
    assert not reader.eligible(prepared(YES, YES))


def chosen(parent, path):
    messages = reader.selection_messages(parent, core.semantic_node_local_v4_wire_messages(parent, 'PLAN'))
    material = json.loads(messages[1]['content'])
    material['fields'] = [f for f in material['fields'] if f['field_path'] == path]
    raw = answer([messages[0], dict(messages[1], content=json.dumps(material))])
    return dict(phase='PLAN', raw=raw, messages_sha256=core.semantic_map_hash(messages),
                raw_sha256=hashlib.sha256(raw.encode()).hexdigest(), finish_reason='stop')


def test_split_fields_are_checked_as_one_record_and_both_are_retained():
    event = '先輩に展示の準備を頼まれた。'
    parent = _prepare([('もう予定がある。私は断った。', event), ('時間が取れた。私は引き受けた。', event)])
    assert reader.eligible(parent)
    assert not reader.verified(parent, chosen(parent, 'memo_action'), {})
    selected = chosen(parent, 'memo')
    result = reader.verified(parent, selected, {})
    assert [{r['field'] for r in roots} for roots, _, _ in result['scenes']] == [{1, 2}, {3, 4}]
    assert '翌日' not in result['visible']['description']
    assert read_original_history(parent, selection=selected)


@pytest.mark.parametrize('memo,event', [
    ('私なら引き受けた。', ASK), ('私は迷った。妹が引き受けた。', ASK), ('私は別の件を引き受けた。', ASK),
    ('私は引き受けた。', ASK.replace('野島', '高橋')), ('私は引き受けた。', ASK.replace('豚汁', '団子')),
    ('父に言われて、私は引き受けた。', ASK + 'でも撤回された。'), ('私はまだ返事をしていない。', ASK),
])
def test_no_splicing_different_speakers_or_tasks(memo, event):
    assert not reader.eligible(_prepare([(memo, event), ('私は断った。', ASK)]))


@pytest.mark.parametrize('stage,status,unbound,success', [
    ('phase_admission', 200, True, True), ('phase_admission', 200, False, False),
    ('phase_wire', 200, True, False), ('http_status', 503, True, False), ('transport', None, False, False),
])
def test_only_reopen_a_recognized_unbound_relation(monkeypatch, stage, status, unbound, success):
    parent = prepared(YES, NO)

    async def failed(*args, **kwargs):
        try:
            raise source.MapAcquisitionFailure('DIRECT', 'RELATIONS', stage, status, unbound=unbound)
        except source.MapAcquisitionFailure:
            raise HTTPException(503, 'analysis_model_source_unavailable') from None

    selection = AsyncMock(return_value=receipt(parent))
    monkeypatch.setattr(service, '_model_response', selection)
    monkeypatch.setattr(service, '_semantic_history_map', failed)
    monkeypatch.setattr(service, 'read_maps', AsyncMock(return_value={'subscription_tier': 'plus', 'items': []}))
    monkeypatch.setattr(service, 'observed_mode', lambda: 'development')
    task = service._read_current_history_map(object(), parent, per_phase=False, current_row=None, monthly=False, tier='plus')
    if success:
        artifact, coverage = asyncio.run(task)
        assert coverage['mapped_count'] == 2
        assert artifact.private_evidence()['graph']['meaning_review']['original_history']['provider_phase'] == 'DIRECT_RELATION_UNBOUND'
        selection.assert_awaited_once()
    else:
        with pytest.raises(HTTPException):
            asyncio.run(task)
        selection.assert_not_awaited()


def test_deciding_is_not_saying_yes_and_a_quote_must_match_the_requested_action():
    ask = '高田さんに休日の店番を代わってほしいと頼まれた。'
    yes = ask + 'その日は時間があった。代わることにした。'
    no = ask + '帰省する予定があるので断った。'
    p = prepared(yes, no)
    assert reader.eligible(p)
    result = reader.verified(p, receipt(p), {})
    assert '引き受けることにした' in result['visible']['description']
    assert '返事をした' not in result['visible']['description']
    for text in ['送り迎えをすることにした。', '行くことにした。', '代わろうと思った。',
                 '代わることにしたらしい。', '友達が代わることにした。', '代わらなくていいよと伝えた。']:
        assert not reader.eligible(prepared(ask + text, no))


def test_split_decision_can_be_followed_by_a_feeling_but_not_a_reversal():
    parent = _prepare([('私は断った。残念だった。', ASK), ('私は引き受けた。少し心配。', ASK)])
    selected = chosen(parent, 'memo')
    assert reader.verified(parent, selected, {}) is None
    for tail in ('撤回した。', 'でもあとで辞退した。', 'あれは母の話だ。'):
        assert not reader.eligible(_prepare([('私は断った。', ASK), ('私は引き受けた。' + tail, ASK)]))


def test_matching_request_and_an_actual_outgoing_quote():
    ask = '部長に「説明会の受付を手伝ってくれる？」と聞かれた。'
    parent = _prepare([('私は「今週は無理です」と返事した。', ask), ('僕は「いいよ」と答えた。', ask)])
    assert reader.eligible(parent)
    assert reader.verified(parent, chosen(parent, 'memo'), {})
    for other in ['妹は「いいよ」と答えた。', '私は「できるかも」と答えた。', '私は「行かなくていいよ」と伝えた。',
                  '私は「いいよ」と打った。送れなかった。', '私は「いいよ」と答えた。でも撤回した。']:
        assert not reader.eligible(_prepare([('私は断った。', ask), (other, ask)]))


def test_an_incoming_question_in_the_same_sentence_is_not_the_reply():
    opening = '西さんに「日曜の受付を手伝ってくれる？」と聞かれて、'
    a = opening + '私は断った。手帳を閉じた。'
    b = opening + '私は引き受けた。メモを残した。'
    assert reader.eligible(prepared(a, b))
    assert not reader.eligible(prepared(a, b.replace('私は', '妹は')))
    assert not reader.eligible(prepared(a, b.replace('日曜', '土曜')))


def test_quoted_question_bound_to_the_named_requester_after_it():
    prompt = '「来週の朝に荷物を運ぶのを手伝ってくれる？」と小山さんに聞かれた。'
    yes = '天気はよかった。私は散歩をした。' + prompt + '僕は「いいですよ、手伝います」と答えた。'
    no = prompt + '僕は用事があるので断った。'
    assert reader.eligible(prepared(yes, no))
    assert not reader.eligible(prepared(yes.replace('小山', '西山'), no))
    assert not reader.eligible(prepared(yes.replace('に聞かれた', 'に聞いた'), no))
    assert not reader.eligible(prepared(yes.replace('いいですよ、手伝います', '誰かが手伝えばいいよ'), no))


def test_quote_may_repeat_the_requested_action_but_not_an_unrelated_one():
    ask = '叔母に、夕飯を食べていってほしいと頼まれた。'
    yes = '私は「うん、食べていくよ」と返事した。'
    no = '私は今回は断った。'
    assert reader.eligible(_prepare([(yes, ask), (no, ask)]))
    assert not reader.eligible(_prepare([(yes.replace('食べ', '見'), ask), (no, ask)]))


def test_if_plan_also_includes_the_request_both_parts_must_be_admitted():
    parent = prepared(YES, NO)
    first, pause, last = (receipt(parent, n) for n in (0, 1, -1))

    def with_lead(lead, final=last):
        data = json.loads(final['raw'])
        for n, extra in zip(data['nodes'], json.loads(lead['raw'])['nodes'], strict=True):
            n['units'] = extra['units'] + n['units']
        raw = json.dumps(data, ensure_ascii=False)
        return dict(final, raw=raw, raw_sha256=hashlib.sha256(raw.encode()).hexdigest())

    assert reader.verified(parent, with_lead(first), {})
    assert not reader.verified(parent, with_lead(pause), {})
    assert not reader.verified(parent, with_lead(first, pause), {})


def test_no_heading_built_from_a_cut_off_verb():
    ask = '同僚から「棚の扉を直してくれない？」と頼まれた。'
    parent = _prepare([('私は引き受けた。', ask), ('私は断った。', ask)])
    result = reader.verified(parent, chosen(parent, 'memo'), {})
    assert '直の依頼' not in result['visible']['title']


def test_three_selected_passages_must_contain_one_actual_reply():
    yes = ASK + '私は引き受けた。久々に早起きだ。'
    no = ASK + '私は断った。家を出たら風が冷たかった。'
    p = prepared(yes, no)
    first, middle, last = (receipt(p, n) for n in (0, 1, 2))
    payload = json.loads(first['raw'])
    for i, node in enumerate(payload['nodes']):
        reply = json.loads(middle['raw'])['nodes'][i]['units'][0]
        extra = json.loads(last['raw'])['nodes'][i]['units'][0]
        reply['evidence'] += extra['evidence']
        node['units'].append(reply)
    raw = json.dumps(payload, ensure_ascii=False)
    selected = dict(first, raw=raw, raw_sha256=hashlib.sha256(raw.encode()).hexdigest())
    assert reader.verified(p, selected, {})
    assert not reader.verified(p, last, {})


def test_two_distinct_cues_expanding_to_the_same_author_sentence_are_one_witness():
    event = '先輩に会場の設営を頼まれた。'
    parent = _prepare([('今日の午後は忙しくて、私は断った。', event),
                       ('休みが取れそうで、私は引き受けた。', event),
                       ('庭を掃いた。', ''), ('霜が降りた。', '')])
    selected = chosen(parent, 'memo')
    plan = json.loads(selected['raw'])
    plan['nodes'][1]['units'] = [
        dict(evidence=[dict(field=3, quote='私は引き受けた')]),
        dict(evidence=[dict(field=3, quote='休みが取れそうで')]),
    ]
    raw = json.dumps(plan, ensure_ascii=False)
    result = reader.verified(parent, dict(selected, raw=raw, raw_sha256=hashlib.sha256(raw.encode()).hexdigest()), {})
    assert result and len(result['scenes']) == 2
    assert [root['field'] for root in result['scenes'][1][0]] == [3, 4]


@pytest.mark.parametrize('event', [
    '桜井さんが「棚の整理を手伝ってほしい」と私に頼んだ。',
    '桜井さんがここまで来て、「棚の整理を手伝ってほしい」と僕にお願いした。',
    '閉店の時、桜井さんに「棚の整理を手伝ってほしい」と頼まれた。',
    '会議が終わるころ、桜井さんから「棚の整理を手伝ってほしい」と頼まれた。',
])
def test_incoming_request_uses_its_recorded_subject_and_recipient(event):
    p = _prepare([('私は断った。用事があったからだ。', event), ('僕は引き受けた。', event)])
    assert reader.eligible(p)
    assert not reader.eligible(_prepare([('私は断った。', event), ('僕は引き受けた。', event.replace('桜井', '川井'))]))
    assert not reader.eligible(_prepare([('私は断った。', event), ('僕は引き受けた。', event.replace('整理', '掃除'))]))


@pytest.mark.parametrize('event', [
    '私が「棚の整理を手伝ってほしい」と桜井さんに頼んだ。',
    '桜井さんが「棚の整理を手伝ってほしい」と妹に頼んだ。',
    '桜井さんが「棚の整理を手伝ってほしい」と僕に頼んだそうだ。',
    '桜井さんが「棚の整理を手伝ってほしい」と私に頼んだ。訂正。頼まれたのは姉。',
    '先輩が代わりに「棚の整理を手伝ってほしい」と僕に頼んだ。',
    '誰かが「棚の整理を手伝ってほしい」と僕に頼んだ。',
])
def test_reject_reversed_or_reported_requests(event):
    assert not reader.eligible(_prepare([('私は断った。', event), ('私は引き受けた。', event)]))


def test_later_explicit_explanation_is_not_lost():
    first = ASK + '私は引き受けた。前の鍋が借りられたからだ。次は何を作ろう。'
    second = ASK + '私は断った。翌朝、散歩をした。'
    p = prepared(first, second)
    assert reader.eligible(p)
    result = reader.verified(p, receipt(p, 1), {})
    assert '前の鍋が借りられたからだ' in result['visible']['description']
    assert '散歩' not in result['visible']['description']


def test_preparing_for_an_activity_is_distinct_from_rehearsing_the_reply():
    event = '楽団の泉が「合奏に加わってほしい」と私に頼んだ。'
    parent = _prepare([('私は引き受けた。ずっと練習してきた曲だからだ。', event), ('私は断った。', event)])
    assert reader.eligible(parent)
    for attempt in ('返事の練習で私は引き受けた。', '練習として私は引き受けた。', '私は引き受けるつもりだった。'):
        assert not reader.eligible(_prepare([(attempt, event), ('私は断った。', event)]))


def test_going_to_get_something_requires_the_same_requested_verb():
    event = '昼休みの少し前に、古川さんから「スープを買ってきてくれる？」と頼まれた。'
    reply = '私は「いいよ、買ってくるね」と答えた。'
    assert reader.eligible(_prepare([(reply, event), ('私は断った。', event)]))
    for change in ('取ってくるね', '買いたい', '買ってくるつもり'):
        assert not reader.eligible(_prepare([(reply.replace('買ってくるね', change), event), ('私は断った。', event)]))


@pytest.mark.parametrize('ask', [
    '向井さんが私に「来週の受付を手伝ってほしい」と頼んできた。',
    '向井さんが僕に「来週の受付を手伝ってくれる？」と聞いた。',
    '向井さんから私宛てに「来週の受付を手伝ってくれる？」とメールが来た。',
])
def test_explicit_recipient_before_the_request_in_either_layout(ask):
    yes = '私は引き受けた。少し緊張する。'
    no = '時間が合わないので、私は断った。'
    assert reader.eligible(prepared(ask + yes, ask + no))
    assert reader.eligible(_prepare([(yes, ask), (no, ask)]))
    someone_else = ask.replace('私', '妹').replace('僕', '友人')
    assert not reader.eligible(prepared(ask + yes, someone_else + no))
    assert not reader.eligible(_prepare([(yes, ask), (no, someone_else)]))


@pytest.mark.parametrize('ask', [
    '向井さんが私に「受付を手伝ってくれる？」と聞いたそうだ。',
    '向井さんが私に「今日は雨かな？」と聞いた。',
    '向井さんが弟に「受付を手伝ってくれる？」と聞いた。',
    '向井さんが私に「受付を手伝ってくれる？」と聞いたと姉から聞いた。',
    '向井さんが私に「受付を手伝ってくれる？」と聞いたという例文。',
    '私が向井さんに「受付を手伝ってくれる？」と聞いた。',
])
def test_no_outgoing_or_unrelated_questions(ask):
    assert not reader.eligible(prepared(ask + '私は引き受けた。', ask + '私は断った。'))


def _pair_projection():
    axes, nodes = [], []
    for ref, answer, reason in [('n1', '断った', '私は先約があった'), ('n2', '引き受けた', '私は時間が空いた')]:
        axes.append(dict(scope='in_this_record', node_refs=[ref], title=answer + '場面',
                         criterion=answer, description=reason + 'と記録しています。'))
        nodes.append(dict(node_ref=ref, perspective='SELF', node_kind='CHOICE_OUTPUT',
                          summary=answer, evidence_badge_count=1, unknowns=[], context=[]))
    return dict(wire_kind='watashi.map.v3', nodes=nodes, edges=[], overview=dict(primary_structures=axes))


def _separate_parent():
    return prepared(ASK + '私は先約があったので、断った。', ASK + '私は時間が空いたので、引き受けた。')


@pytest.mark.parametrize('change', ['edge', 'unknown', 'other', 'other_reason', 'duplicate', 'extra', 'mismatch'])
def test_only_link_distinct_matching_personal_decisions(change):
    parent, p = _separate_parent(), _pair_projection()
    assert reader.separate_replies(parent, p)
    axes = p['overview']['primary_structures']
    if change == 'edge':
        p['edges'].append({})
    if change == 'unknown':
        p['nodes'][0]['unknowns'].append('不明')
    if change == 'other':
        p['nodes'][1]['perspective'] = 'OTHER'
    if change == 'other_reason':
        axes[0]['description'] = '迎えが必要だったと記録しています。'
    if change == 'duplicate':
        axes[0]['node_refs'] = ['n2']
    if change == 'extra':
        axes.append(axes[0])
    if change == 'mismatch':
        p['nodes'][0]['summary'] = '保留した'
    assert not reader.separate_replies(parent, p)


@pytest.mark.parametrize('state', ['ok', 'no_witness', 'stale', 'prior', 'missing', 'timeout', 'owner_change'])
def test_review_both_or_retain_first_reading(monkeypatch, state):
    from unittest.mock import Mock
    parent = _separate_parent()
    artifact = Mock()
    artifact.safe_projection.return_value = _pair_projection()
    original = artifact, {}
    receipt_value = receipt(parent)
    if state == 'stale':
        receipt_value['messages_sha256'] = '0' * 64
    selection = AsyncMock(return_value=None if state == 'no_witness' else receipt_value)
    if state == 'missing':
        selection.side_effect = HTTPException(503, 'analysis_model_source_unavailable')
    if state == 'timeout':
        selection.side_effect = HTTPException(504, 'analysis_model_source_timeout')
    if state == 'owner_change':
        selection.side_effect = HTTPException(409, 'analysis_source_changed')
    monkeypatch.setattr(service, '_model_response', selection)
    monkeypatch.setattr(service, '_semantic_history_map', AsyncMock(return_value=original))
    monkeypatch.setattr(service, 'read_maps', AsyncMock(return_value={
        'subscription_tier': 'plus', 'items': [{}] if state == 'prior' else []}))
    monkeypatch.setattr(service, 'observed_mode', lambda: 'development')
    task = service._read_current_history_map(object(), parent, per_phase=False, current_row=None, monthly=False, tier='plus')
    if state == 'owner_change':
        with pytest.raises(HTTPException) as exc:
            asyncio.run(task)
        assert exc.value.status_code == 409
        return
    result = asyncio.run(task)
    if state == 'ok':
        review = result[0].private_evidence()['graph']['meaning_review']
        assert review['original_history']['provider_phase'] == 'DIRECT_SEPARATE_REPLIES'
        assert review['reply_selection']['phase'] == receipt_value
        assert result[1]['mapped_count'] == 2
    else:
        assert result is original
    assert selection.await_count == (0 if state == 'prior' else 1)


def test_another_persons_reaction_must_follow_the_complete_decision():
    yes = '私は時間が取れたので引き受けた。'
    no = '私は電車に間に合わないので断った。'
    note = '娘も出かけるのを楽しみにしているようだ。'
    assert reader.eligible(_prepare([(yes + note, ASK), (no, ASK)]))
    assert reader.eligible(prepared(ASK + yes + note, ASK + no))
    assert not reader.eligible(_prepare([(note + yes, ASK), (no, ASK)]))
    for unsafe in ['母がやっぱり断った。', '娘が代わったので喜んでいた。', '弟が本人のふりをして答えた。',
                   '本人が返事を取り消してほっとしていた。', '本人もそう言って喜んでいた。']:
        assert not reader.eligible(_prepare([(yes + unsafe, ASK), (no, ASK)]))


def test_outgoing_reply_and_thanks_do_not_switch_speakers():
    ask = '先輩の青木さんに、会場の準備を手伝ってほしいと頼まれた。'
    no = '電車の時間があるから私は断った。'
    yes = '午前中は時間があるし、私は引き受けた。'
    assert reader.eligible(prepared(ask + yes + '先輩が「ありがとう」と笑った。', ask + no))
    for later in ['先輩が「やはり断る」と笑った。', '別の人が「ありがとう」と笑った。', 'と書いたのは妹だった。']:
        assert not reader.eligible(prepared(ask + yes + later, ask + no))


def test_quote_after_event_and_recipient():
    ask = '試合が終わると、監督の三木さんが私に「道具を片付けてくれる？」と頼んだ。'
    no = '明日は用事があるので私は断った。'
    yes = 'まだ時間があったので、私は「やっておきます」と答えた。'
    assert reader.eligible(_prepare([(yes, ask), (no, ask)]))
    for invalid in [yes.replace('私', '弟'), yes.replace('やっておきます', 'できればやっておきます'),
                    yes + 'でもあとで取り消した。']:
        assert not reader.eligible(_prepare([(invalid, ask), (no, ask)]))


def test_native_sentence_expansion_keeps_only_the_decision():
    first = '駅で靴を買う予定だった。近所の岸さんから「金曜の配達を手伝ってくれる？」と頼まれたけど、電車に間に合わないので僕は断った。駅前はにぎやかだった。'
    second = '近所の岸さんから「金曜の配達を手伝ってくれる？」と頼まれたけど、今日は夕方まで時間がある。自転車もあるので、僕は「はい、やります」と答えた。'
    parent = prepared(first, second)
    assert reader.eligible(parent)
    proof = receipt(parent)
    payload = json.loads(proof['raw'])
    def selected(a, b, c):
        payload['nodes'][0]['units'] = [
            {'evidence': [{'field': 1, 'quote': a}]},
            {'evidence': [{'field': 1, 'quote': b}, {'field': 1, 'quote': c}]}]
        payload['nodes'][1]['units'] = [
            {'evidence': [{'field': 2, 'quote': '今日は夕方まで時間がある'}]},
            {'evidence': [{'field': 2, 'quote': 'やります'}]}]
        raw = json.dumps(payload, ensure_ascii=False)
        return dict(proof, raw=raw, raw_sha256=hashlib.sha256(raw.encode()).hexdigest())
    pick = selected('駅で靴を買う予定だった', '電車に間に合わないので僕は断った', '駅前はにぎやかだった')
    out = reader.verified(parent, pick, {})
    assert out and out['comparison']
    assert 'にぎやか' not in out['visible']['description']
    assert '電車に間に合わない' in out['visible']['description']


def test_spoken_decline_must_match_the_request_after_the_apology():
    event = '休憩中に山岳部の柳さんから「荷物を運ぶのを手伝ってくれる？」と声をかけられた。'
    yes = '今日は時間が取れたので、私は引き受けた。'
    no = '次の便に間に合わなくて、私は「すみません、今回は手伝えない」と返した。'
    parent = _prepare([(yes, event), (no, event)])
    assert reader.eligible(parent)
    opening = reader._directed_event(event)
    assert opening[0] == '山岳部の柳さん'
    assert not reader.eligible(_prepare([(yes, event), (no.replace('手伝えない', '教えられない'), event)]))
    assert not reader.eligible(_prepare([(yes, event), (no, event.replace('柳さん', '三谷さん'))]))
    assert not reader.eligible(_prepare([(yes, event), (no, event.replace('声をかけられた', '声をかけられたそうだ'))]))


def test_one_complete_request_and_reply_with_a_separate_postscript_pointer():
    ask = '近所の川原さんから「来週の店番を代わってもらえる？」と頼まれた。'
    no = ask + '私は先約があったので、断った。'
    yes = ask + '私は予定がなくなったので、引き受けた。'
    after = '少し帰りが遅くなりそう'
    parent = prepared(no, yes + after + '。')
    proof = receipt(parent)
    payload = json.loads(proof['raw'])
    payload['nodes'][0]['units'] = [{'evidence': [dict(field=1, quote=no)]}]
    payload['nodes'][1]['units'] = [{'evidence': [dict(field=2, quote=yes)]},
                                   {'evidence': [dict(field=2, quote=after)]}]
    raw = json.dumps(payload, ensure_ascii=False)
    pick = dict(proof, raw=raw, raw_sha256=hashlib.sha256(raw.encode()).hexdigest())
    entry = reader.verified(parent, pick, {})
    assert entry and entry['comparison']
    assert '予定がなくなった' in entry['visible']['description']
    assert '帰り' not in entry['visible']['description']
    assert not reader.eligible(prepared(no, yes + 'しかし、やっぱり断った。'))
