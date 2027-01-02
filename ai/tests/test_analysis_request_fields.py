"""An explicit cause can be in another original field, never in another record."""
import hashlib
import json

import pytest

import analysis_cumulative_service as service
from cocolon_meaning_experience_engine.cores.analysis.original_history import read_original_history
from test_analysis_cumulative import OWNER
from test_analysis_independent_reply_reasons import CARRY, LEND, OTHER
from test_analysis_reply_anchors import _prepare, reader, receipt
from test_analysis_three_reply_history import _saved


ROLES = [
    ('姉から日曜の朝に甥の子守りを頼まれた。朝は自分の試合に出たいから断った。', ''),
    ('監督から練習後のコートの鍵返しを頼まれた。帰りに管理棟の前を通るので引き受けた。', ''),
    ('同僚から土曜の早番を頼まれたけど、次の大会に向けて朝練に出たいから断った。', ''),
]
REASONS = [
    ('自分のペースで何度でも書き直せるのが決め手だった。', '友達から結婚式の席札の宛名書きを頼まれた。引き受けた。'),
    ('一人で大勢の前に立つのがどうしても苦手だから。', '町内会長から夏祭りの司会を頼まれたけど、断った。'),
    ('家で録り直せるなら落ち着いて読めると思ったので。', '兄から自主映画のナレーションを頼まれた。引き受けた。'),
]


def _selection(parent, path='memo_action', part=-1):
    selected = receipt(parent, part)
    packet = json.loads(selected['raw'])
    fields = json.loads(parent.material_json)['fields']
    keep = {f['field'] for f in fields if f['field_path'] == path}
    nodes = [n for n in packet['nodes'] if n['units'][0]['evidence'][0]['field'] in keep]
    if part == -1:
        # A single passage can contain both the request and the reply.
        # Simulate selecting the answer, not the first offered clause.
        wire = reader.core.semantic_node_local_v4_wire_messages(parent, 'PLAN')
        menu = {f['field']: f['passages'][-1] for f in json.loads(wire[1]['content'])['fields']}
        for node in nodes:
            root = node['units'][0]['evidence'][0]
            if '頼まれ' in root['quote']:
                root['quote'] = next(c[0] for c in reversed(menu[root['field']]) if isinstance(c, list))
    packet['nodes'] = [dict(node, node_id=f'n{i}') for i, node in enumerate(nodes, 1)]
    selected['raw'] = json.dumps(packet, ensure_ascii=False)
    selected['raw_sha256'] = hashlib.sha256(selected['raw'].encode()).hexdigest()
    return selected


@pytest.mark.parametrize('entries,correction', [
    (ROLES, ('以前「帰りに管理棟の前を通るので引き受けた」と書いたが、それは弟の返事だった。私は引き受けていない。',
             '監督から頼まれた練習後のコートの鍵返しのこと。')),
    (REASONS, ('以前「断った」と書いたが、それは姉の返事だった。私は断っていない。',
               '町内会長から頼まれた夏祭りの司会のこと。')),
])
def test_reply_and_reason_keep_their_original_field_on_update(entries, correction):
    parent = _prepare(entries)
    assert len(reader.reasoned_replies(parent) or []) == 3
    plan = _selection(parent, 'memo' if entries == ROLES else 'memo_action')
    if entries == ROLES:
        assert not read_original_history(parent, phase='DIRECT_REPLY_PLAN', selection=receipt(parent))
    outcome, coverage = read_original_history(parent, phase='DIRECT_REPLY_PLAN', selection=plan)
    assert coverage['mapped_count'] == 3
    for tier in ('plus', 'premium'):
        graph, text = service.map_projection_for_plan(outcome.safe_projection(authenticated_owner_scope=OWNER), tier)
        assert len(graph['edges']) == 3
        assert len(graph['nodes']) == 6
        if entries == REASONS:
            assert [n['explanation'] for n in graph['nodes']] == [item for pair in entries for item in pair]
            assert 'なら落ち着いて読めると思ったので' in text
        else:
            assert '甥の子守り' in text and '出たいから断った' in text
            assert '管理棟の前を通るので引き受けた' in text and '朝練に出たいから断った' in text
    saved = _saved(outcome)
    # A later correction removes both roots of just the targeted relationship.
    changed = _prepare(entries + [correction, (OTHER, '')])
    new, _ = read_original_history(changed, saved, phase='DIRECT_REASSIGNED_REPLY')
    assert _saved(new)['proof'] == saved['proof'][::2]


def test_provider_must_select_the_reply_not_just_its_reason():
    parent = _prepare(REASONS)
    for selection in (_selection(parent, 'memo'), _selection(parent, part=0)):
        assert not read_original_history(parent, phase='DIRECT_REPLY_PLAN', selection=selection)


@pytest.mark.parametrize('reason', [
    '誰かに頼まれたから。', '私は断っていないから。', '母が好きだから。',
    '後輩は自宅で練習できるから。', 'あの人の都合だと聞いたから。',
    '暇だからと兄が言ったので。', '他の仕事を断ったから。', '一緒に行きたい。', '実は違う。', 'たぶん時間があるから。',
    '暇だから。やっぱり断った。', '引き受けるなら好都合だから。', '家でできるらしいから。', '辞退したから。',
    '父に代わって書いたので。', 'もしかしたらできるかもしれないから。', '予定の変更があったから。',
])
def test_cannot_project_a_report_or_an_unrelated_choice_as_the_reason(reason):
    assert not reader.reasoned_replies(_prepare([(LEND, ''), (reason, REASONS[0][1])]))


@pytest.mark.parametrize('event', [
    '友達から先生に司会を頼まれた。引き受けた。', '兄から美帆に撮影を頼まれた。引き受けた。',
    '兄から通訳を頼まれた。姉が引き受けた。', '妹が母から司会を頼まれた。断った。',
    '兄から撮影を頼まれた。引き受けたらしい。', '兄から撮影を頼まれた。夕方だけ引き受けた。',
    '兄から撮影を頼まれた。引き受けた。翌日撤回した。', '友達から撮影を頼まれた。断ったのは姉だった。',
    '今日から撮影を頼まれた。断った。', '部長から人に頼まれた。断った。', '姉から子守りを頼まれた。母も朝練に出たいから断った。',
])
def test_cannot_supply_the_missing_subject_or_enlarge_a_partial_answer(event):
    assert not reader.reasoned_replies(_prepare([(LEND, ''), (REASONS[0][0], event)]))


@pytest.mark.parametrize('pair', [
    ('子どもを迎えに行きたいから。', '父から庭の手入れを頼まれた。私は断った。'),
    ('週末に自宅で試せるなら無理なく進められると思ったので。', '上司から資料の確認を頼まれた。引き受けた。'),
    ('部長から休日の受付を頼まれた。私は腰が痛かったから断った。', ''),
    ('コーチから道具の準備を頼まれたが、次の試合を見たいから断った。', ''),
])
def test_new_roles_and_separate_reasons_survive_different_wording(pair):
    assert len(reader.reasoned_replies(_prepare([(LEND, ''), pair])) or []) == 2


@pytest.mark.parametrize('reason', [
    '自宅でできるなら姉が準備できると思ったので。',
    '先輩が運べるなら一人で進められると思ったので。',
    '家でできるなら断ると思ったので。',
    '何度でも彼が書き直せるのが決め手だった。',
    '弟が人前で話すのがどうしても苦手だから。',
])
def test_reason_cannot_borrow_the_other_persons_ability(reason):
    assert not reader.reasoned_replies(_prepare([(LEND, ''), (reason, REASONS[0][1])]))


@pytest.mark.parametrize('reason_first', [False, True])
def test_only_full_reason_from_same_record_may_accompany_an_actual_answer(reason_first):
    parent = _prepare(REASONS)
    answer, why = _selection(parent), _selection(parent, 'memo')
    packet = json.loads(answer['raw'])
    for node, linked in zip(packet['nodes'], json.loads(why['raw'])['nodes'], strict=True):
        node['units'].extend(linked['units'])
        if reason_first:
            node['units'].reverse()

    def read():
        raw = json.dumps(packet, ensure_ascii=False)
        plan = dict(answer, raw=raw, raw_sha256=hashlib.sha256(raw.encode()).hexdigest())
        return read_original_history(parent, phase='DIRECT_REPLY_PLAN', selection=plan)

    assert read()[1]['mapped_count'] == 3
    first, second, _ = packet['nodes']
    first['units'][int(not reason_first)] = second['units'][int(not reason_first)]
    with pytest.raises(reader.core.AnalysisSemanticMapError, match="analysis_semantic_plan_record_owner_invalid"):
        read()


EXTRA_REASONS = [
    ('手元の写真を見ながら家で描けるから。', '妹から結婚式のウェルカムボード作りを頼まれた。引き受けた。'),
    ('平日の夜に店を空けられないから。', '会長から商店街の夜回りを頼まれたけど、断った。'),
    ('休憩中に少しずつ選べるのが決め手だった。', '後輩から展示用の写真選びを頼まれた。引き受けた。'),
]


EXTRA_ROLES = [
    ('祖父から畑の水やりを頼まれた。犬の散歩で毎朝そこを通るので引き受けた。', ''),
    ('店長から日曜の店番を頼まれたけど、子どもの発表会を見たいから断った。', ''),
    ('先輩からバザーの値札作りを頼まれた。余っている色紙を使えるので引き受けた。', ''),
]


@pytest.mark.parametrize('entries', [EXTRA_REASONS, EXTRA_ROLES])
def test_new_activities_bind_each_reason_to_the_same_writers_reply(entries):
    parent = _prepare(entries)
    assert len(reader.reasoned_replies(parent) or []) == 3
    selection = _selection(parent, 'memo_action' if entries == EXTRA_REASONS else 'memo')
    artifact, coverage = read_original_history(parent, phase='DIRECT_REPLY_PLAN', selection=selection)
    assert coverage['mapped_count'] == 3
    for tier in ('plus', 'premium'):
        graph, text = service.map_projection_for_plan(artifact.safe_projection(authenticated_owner_scope=OWNER), tier)
        assert len(graph['edges']) == 3
        assert len(graph['nodes']) == 6
        assert [proof['contrasts'] for proof in _saved(artifact)['proof']] == [[], [], []]
        if entries == EXTRA_REASONS:
            assert [n['explanation'] for n in graph['nodes']] == [item for pair in entries for item in pair]
        else:
            assert '祖父から畑の水やり' in text and '子どもの発表会を見たいから断った' in text
            assert '余っている色紙を使えるので引き受けた' in text


@pytest.mark.parametrize('line', [
    '子どもが発表会を見たいから断った。', '子どもの父が行きたいから断った。',
    '子どもの祖母は朝練に出たいから断った。', '練習を見ながら美穂が行きたいから断った。',
    '美穂が話しながら答えたいから断った。',
])
def test_no_change_of_speaker_during_or_before_an_activity(line):
    diary = '祖母から留守番を頼まれた。' + line
    assert not reader.reasoned_replies(_prepare([(LEND, ''), (diary, '')]))


@pytest.mark.parametrize('cause', [
    '本当にあったことじゃないから。', '自分の体験じゃないから。', '人づてに聞いたから。', 'そんなことしてないから。',
    '決めていないから。', '見本として書いたから。', '実際にあったことではないので。', '自分の経験でないから。',
    '別人の予定を書いただけだから。', '本当にしたわけじゃなかったから。', 'フィクションとして書いたので。',
    '人から聞いただけなので。', '伝え聞いていたので。', '作り話で書いたから。', '本当か分からないから。',
    'まだ決まっていないから。', '返答を保留したから。', 'まだ決断してないので。', '答えた覚えがないから。',
    '日記の記入例を写したから。', '単なる想像だったので。', '小説の一節だったから。', '人の文章を転載したから。',
    '知人の真似をしたから。', '言い直したかったから。', '嘘を書いたのが決め手だった。', '架空の場面を想定したので。',
    '受けようか考えているから。', '断ろうか考えているので。', '検討中なので。', '受けるかどうか迷っているから。',
    'まだ決めかねているから。', 'これから考えるつもりなので。', 'まだ決められないから。',
    '他人の話をまねできるから。', 'サンプルとして書き直せるから。', 'こちらの出来事じゃないと説明できるから。',
])
def test_an_apparent_cause_may_disown_the_entire_report(cause):
    p = _prepare([(cause, REASONS[0][1]), REASONS[1]])
    assert not reader.reasoned_replies(p)
    assert not read_original_history(p, phase='DIRECT_REPLY_PLAN', selection=_selection(p))


@pytest.mark.parametrize('clause', [
    '実際にしたことじゃないので', '人づてに聞いたので', 'まだ決めていないので',
    '単なる見本として書いたので', '本当ではないので', 'そんなことしてないので',
])
def test_qualifiers_cannot_supply_an_in_sentence_response_either(clause):
    row = ('妹から撮影を頼まれた。' + clause + '断った。', '')
    assert not reader.reasoned_replies(_prepare([(LEND, ''), row]))


@pytest.mark.parametrize('constraint', [
    '準備をしていない', '休みではない', '休みではなかった', '講習を受けていない',
    '予定が決まらない', '日程が決まっていなかった', '体調が万全ではない',
])
def test_negative_constraint_is_not_a_denied_reply(constraint):
    parent = _prepare([(LEND, ''), (CARRY.replace('腰が痛かった', constraint), '')])
    assert len(reader.reasoned_replies(parent)) == 2
    selected = receipt(parent)
    result, _ = read_original_history(parent, phase='DIRECT_REPLY_PLAN', selection=selected)
    for tier in ('plus', 'premium'):
        _, text = service.map_projection_for_plan(result.safe_projection(authenticated_owner_scope=OWNER), tier)
        assert constraint + 'ので断った' in text


@pytest.mark.parametrize('extra', [1, 2])
def test_short_history_keeps_reply_fields_distinct_after_new_events(extra):
    answers = [
        ('犬の散歩が好きなので引き受けた。', '山口さんから留守中の犬の散歩を頼まれた。'),
        ('腰を痛めていて重い物を持てないので断った。', '石川さんから引っ越しの手伝いを頼まれた。'),
        ('写真を撮るのが得意なので引き受けた。', '中村さんから町内会のお祭りの撮影を頼まれた。'),
    ]
    initial = _prepare(answers)
    artifact, _ = read_original_history(initial, phase='DIRECT_REPLY_PLAN', selection=_selection(initial, 'memo'))
    saved = _saved(artifact)
    latest = _prepare(answers + [('美術館で絵を見た。', ''), ('庭で花を見た。', '')][:extra])
    system, _ = reader.selection_messages(latest, reader.core.semantic_node_local_v4_wire_messages(latest, 'PLAN'))
    for n, (answer, request) in enumerate(answers, 1):
        assert f'n{n}はrecord {n}です。field {2*n}（依頼）とfield {2*n-1}（理由と返事）' in system['content']
        assert answer not in system['content'] and request not in system['content']
    assert 'n4はrecord 4のfield 7から1か所' in system['content']
    selected = _selection(latest, 'memo')
    updated, coverage = read_original_history(latest, saved, phase='DIRECT_REPLY_UPDATE', selection=selected)
    assert coverage['processed_count'] == 3 + extra and coverage['mapped_count'] == 3
    assert _saved(updated)['proof'] == saved['proof']
    # Reproduce a provider selecting only the incoming request on record one.
    packet = json.loads(selected['raw'])
    packet['nodes'][0]['units'][0]['evidence'][0] = dict(field=2, quote=answers[0][1].rstrip('。'))
    raw = json.dumps(packet, ensure_ascii=False)
    bad = dict(selected, raw=raw, raw_sha256=hashlib.sha256(raw.encode()).hexdigest())
    assert not read_original_history(latest, saved, phase='DIRECT_REPLY_UPDATE', selection=bad)
