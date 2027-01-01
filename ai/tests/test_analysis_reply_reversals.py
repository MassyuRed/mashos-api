"""The original record can overturn a reply even when its selected span is exact."""
import hashlib
import json

import pytest

from test_analysis_named_contacts import _prepare
from test_analysis_reply_anchors import ASK, answer, core, reader, read_original_history


def _original_pair(first, second, *, split):
    """Point at each reply, deliberately leaving any postscript out of the PLAN."""
    records = [(memo, ASK) if split else (ASK + memo, '') for memo in (first, second)]
    parent = _prepare(records)
    messages = reader.selection_messages(parent, core.semantic_node_local_v4_wire_messages(parent, 'PLAN'))
    data = json.loads(messages[1]['content'])
    data['fields'] = [field for field in data['fields'] if field['field_path'] == 'memo']
    raw = answer([messages[0], dict(messages[1], content=json.dumps(data))], part=0 if split else 1)
    selection = dict(phase='PLAN', raw=raw, messages_sha256=core.semantic_map_hash(messages),
                     raw_sha256=hashlib.sha256(raw.encode()).hexdigest(), finish_reason='stop')
    return parent, selection


@pytest.mark.parametrize('split', [False, True])
@pytest.mark.parametrize('postscript', [
    'あとでキャンセルした。', 'でも結局断ることにした。', 'その後、やめることにした。',
    'とメモしたのは弟。', 'という夢を見た。', 'これは例文だ。', '私は実は受けていない。',
    'という想像をしていた。', 'これは夢だった。',
])
def test_a_selected_acceptance_cannot_override_the_rest_of_the_record(split, postscript):
    parent, selection = _original_pair('私は引き受けた。' + postscript, '私は断った。', split=split)
    assert not reader.verified(parent, selection, {})
    assert read_original_history(parent, selection=selection) is None
    assert not reader.eligible(parent)


@pytest.mark.parametrize('split', [False, True])
@pytest.mark.parametrize('postscript', [
    '少し緊張する。', '娘も出かけるのを楽しみにしているようだ。', '次の休みは晴れそうだ。',
])
def test_a_separate_reaction_does_not_take_the_place_of_a_complete_reply(split, postscript):
    parent, selection = _original_pair('私は引き受けた。' + postscript, '私は断った。', split=split)
    reading = reader.verified(parent, selection, {})
    assert reading and reading['comparison']
    assert postscript.rstrip('。') not in reading['visible']['description']
    assert read_original_history(parent, selection=selection)


def test_only_the_requesters_thanks_can_follow_the_decision():
    thanks = '野島さんが「ありがとう」と笑った。'
    parent, selection = _original_pair('私は引き受けた。' + thanks, '私は断った。', split=False)
    reading = reader.verified(parent, selection, {})
    assert reading and reading['comparison']
    assert 'ありがとう' not in reading['visible']['description']
    assert read_original_history(parent, selection=selection)
    unrelated, _ = _original_pair('私は引き受けた。' + thanks.replace('野島', '森田'), '私は断った。', split=False)
    assert not reader.eligible(unrelated)


@pytest.mark.parametrize('request_verb,yes,no', [
    ('読んで', '読むよ', '今日は読めない'),
    ('運んで', '運ぶね', 'ごめん、今回は運べません'),
    ('書いて', 'はい、書くよ', '今は書けない'),
    ('探して', '探すよ', '探せません'),
    ('繋いで', '繋ぐよ', '繋げない'),
])
def test_quote_repeats_the_requested_predicate(request_verb, yes, no):
    event = f'先輩に「資料を{request_verb}くれる？」と聞かれた。'
    first, second = f'私は「{yes}」と答えた。', f'私は「{no}」と返した。'
    for rows in ([(first, event), (second, event)], [(event + first, ''), (event + second, '')]):
        assert reader.eligible(_prepare(rows))
    for other in ['私は「直せない」と返した。', '友人が「' + no + '」と返した。',
                  '私は「' + yes + '、たぶん」と答えた。', '私は「明日なら' + yes + '」と答えた。']:
        assert not reader.eligible(_prepare([(other, event), (second, event)]))
        assert not reader.eligible(_prepare([(first, event), (other, event)]))


def test_reply_is_not_the_reaction_and_cannot_be_reassigned():
    yes, no = '私は引き受けた。', '私は断った。'
    other = ASK + no
    for line in ['野島さんはうなずいた。', '野島さんが笑顔で帰った。', '野島さんはほっとした。']:
        p, selection = _original_pair(yes + line, no, split=False)
        entry = reader.verified(p, selection, {})
        assert entry and all(line.rstrip('。') not in scene[2] for scene in entry['scenes'])
        assert reader.eligible(_prepare([(yes + line, ASK), (no, ASK)]))
    for tail in ['別の人がうなずいた。', '野島さんが帰った。でも断ることにした。', '妹が笑った。']:
        assert not reader.eligible(_prepare([(ASK + yes + tail, ''), (other, '')]))
    assert not reader.eligible(_prepare([(ASK + yes, 'あとでキャンセルした。'), (other, '')]))
    assert not reader.eligible(_prepare([(ASK + yes, ''), (other, ''), ('その返事は白紙にした。', '')]))
    assert reader.eligible(_prepare([(ASK + yes, ''), (other, ''), ('バスの予約をキャンセルした。', '')]))
    assert reader.eligible(_prepare([(ASK + '会議がキャンセルになったので私は引き受けた。', ''), (other, '')]))


def test_pending_prompts_keep_original_source_menu_and_distinct_record_numbers():
    p = _prepare([('私はまだ返事をしていない。', ASK), ('私はまだ返事をしていない。', ASK)])
    current = core.semantic_node_local_v4_messages(p, 'PLAN')
    prior = core.semantic_node_local_v4_messages(p, 'PLAN', correction_plan=False)
    assert current[1] == prior[1] and current[0] != prior[0]
    instructions = current[0]['content']
    assert '未回答' in instructions and ASK not in instructions
    for i in (1, 2):
        fields = [str(f['field']) for f in json.loads(current[1]['content'])['fields'] if f['record'] == i]
        assert f"record {i}のfield {'、'.join(fields)} " in instructions
    assert not reader.eligible(p)
    material = json.loads(p.material_json)
    assert not reader.pending_plan(dict(material, received_answer_plan={'q': 1}))
    for changed in (dict(fragment_is_complete_field=False), dict(source_role='SUPPLEMENT')):
        fields = material['fields'][:]
        fields[0] = dict(fields[0], **changed)
        assert not reader.pending_plan(dict(material, fields=fields))


def test_unquoted_sent_reply_needs_an_uninterrupted_voice():
    def pair(line, first=''):
        request = '北村さんに水やりを頼まれた。'
        return _prepare([(first + request + '今日は私が断った。', ''), (first + request + line, '')])

    assert reader.eligible(pair('引き受けます、と返信した。'))
    assert reader.eligible(pair('今度は早く行けると分かった。引き受けます、と伝えた。', '今日は図書館に寄った。'))
    for other in ['弟は早く行ける。', '代わりに田中さんが返事をした。', '友達が言った。', 'できるなら、']:
        assert not reader.eligible(pair(other + '引き受けます、と伝えた。'))
    for line in ['引き受けます、と思った。', '引き受けます、と伝える予定だ。', '引き受けます、と伝えた。と後で聞いた。']:
        assert not reader.eligible(pair(line))
    assert not reader.eligible(pair('引き受けます、と伝えた。', '妹の手紙を読んだ。'))


def test_separate_quoted_request_does_not_supply_the_attribution_of_the_answer():
    ask = '前田さんに「会場の飾り付けを手伝ってくれる？」と聞かれた。'
    for cases in [[('私は引き受けた。と記したのは兄。', ask), ('私は断った。', ask)],
                  [('私は断った。', ask), ('私は引き受けた。と記したのは兄。', ask)]]:
        parent = _prepare(cases)
        system, source = core.semantic_node_local_v4_messages(parent, 'PLAN')
        assert '誰の言葉' in system['content']
        for f in json.loads(source['content'])['fields']:
            mentioned = f"field {f['field']}のpassages" in system['content']
            assert mentioned == (f['field_path'] == 'memo')
        assert source == core.semantic_node_local_v4_messages(parent, 'PLAN', correction_plan=False)[1]
        assert not reader.eligible(parent)
