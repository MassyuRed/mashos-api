"""Separate who asked, how the writer answered, and why they did so."""
import hashlib
import json

import pytest

from test_analysis_cumulative import OWNER
from test_analysis_independent_reply_reasons import LEND, OTHER
from test_analysis_reply_anchors import _prepare, reader, receipt, service
from test_analysis_request_fields import _selection
from test_analysis_three_reply_history import _saved
from cocolon_meaning_experience_engine.cores.analysis.original_history import read_original_history


ERRANDS = [
    ('ちょうど自分も図書館に行くつもりだったから。', '弟に本の返却を頼まれて、私が引き受けた。'),
    ('夕方は歯医者の予約があって、集合時間に間に合わないから。', '町内会長に盆踊りのやぐらの組み立てを頼まれたけど、私は断った。'),
    ('去年の発表会で撮った写真が手元に残っていて、すぐに取りかかれるから。', 'ピアノの先生に教室のアルバム作りを頼まれたので、私が引き受けた。'),
]
REQUESTS = [
    ('先輩に新入部員の弓選びに付き合ってほしいと頼まれた。私も入部した頃に同じことで悩んだので、引き受けた。', ''),
    ('叔母に日曜の店番を頼まれた。もう友達と山に登る約束をしていたから、今回は断った。', ''),
    ('隣のおじさんに梅の収穫を手伝ってほしいと頼まれた。木から梅をもいでみたかったので、喜んで引き受けた。', ''),
]


@pytest.mark.parametrize('entries,keywords,corrected', [
    (ERRANDS, ['本の返却', '盆踊り', 'アルバム'], ('以前「私は断った」と書いたが、それは姉の返事だった。私は断っていない。',
                                        '町内会長に頼まれた盆踊りのやぐらの組み立てのこと。')),
    (REQUESTS, ['弓選び', '店番', '梅の収穫'], ('以前「もう友達と山に登る約束をしていたから、今回は断った」と書いたが、それは姉の返事だった。私は断っていない。',
                                       '叔母から頼まれた日曜の店番のこと。')),
])
def test_keep_all_three_replies_and_drop_only_the_reassigned_one(entries, keywords, corrected):
    p = _prepare(entries)
    selected = _selection(p) if entries[0][1] else receipt(p)
    artifact, coverage = read_original_history(p, phase='DIRECT_REPLY_PLAN', selection=selected)
    saved = _saved(artifact)
    assert coverage['mapped_count'] == 3 and len(saved['proof']) == 3
    for tier in ('plus', 'premium'):
        graph, text = service.map_projection_for_plan(artifact.safe_projection(authenticated_owner_scope=OWNER), tier)
        assert len(graph['edges']) == 3 and len(graph['nodes']) == 6
        for index, section in enumerate(text.split('\n\n')):
            assert keywords[index] in section
            assert ('断っています' if index == 1 else '引き受けています') in section
        if entries[0][1]:
            assert [node['explanation'] for node in graph['nodes']] == [v for entry in entries for v in entry]
        else:
            assert 'ほしいを頼まれ' not in text and '約束をしていたから' in text
            assert '叔母' in text and '先輩' in text and '隣のおじさん' in text
    later = _prepare(entries + [corrected, (OTHER, '')])
    artifact, _ = read_original_history(later, saved, phase='DIRECT_REASSIGNED_REPLY')
    assert _saved(artifact)['proof'] == saved['proof'][::2]


@pytest.mark.parametrize('event', [
    '弟に本の返却を頼まれて、姉が引き受けた。', '弟に本の返却を頼まれて、私が一部だけ引き受けた。',
    '弟に本の返却を頼まれて、私が引き受けたそうだ。', '弟に本の返却を頼まれて、私が引き受けた。取り消した。',
    '弟から美帆に本の返却を頼まれて、私は引き受けた。', '弟から妹に本を返してほしいと連絡があった。私は断った。',
    '友人が弟に本を返してほしいと頼まれた。私が引き受けた。', '弟に本の返却を頼まれたのは姉だ。引き受けた。',
    'コーチに受付を頼まれて、引き受けたと伝聞で聞いた。', '店長に今回も頼んでほしいと連絡があった。私は断った。',
    '兄に店番を頼まれたけど、来月だけ引き受けた。', '妹から姉が店番を引き受けてほしいと連絡があった。断った。',
    'コーチに電話を代わりにかけてほしいと頼まれた。母は断った。',
    '妹に相談の返事を頼まれて、引き受けるかどうか決めなかった。', '父に荷物の配送を頼まれて、私は断らなかった。',
])
def test_no_unattributed_or_partial_reply(event):
    assert not reader.reasoned_replies(_prepare([(LEND, ''), (ERRANDS[0][0], event)]))


@pytest.mark.parametrize('reason', [
    '叔母も図書館に行くつもりだったから。', '友人の代わりに店番を引き受けるつもりだったから。',
    '姉は夕方に予約があって、間に合わないから。', '予定があって、真司が間に合わないから。',
    '別の用件に答えたので。', '夕方は予定があって、断ろうか考えているから。', '単なる例文を書いているから。',
    '断ろうか考えているので。', '誰の返事か分からないから。', 'まだ迷っているから。', 'どうするか悩んでいるから。',
    'まだ検討しているから。', '他人の話を書いているから。', 'これは伝え聞いた話だから。',
    '兄が承諾したと言ったから。', '本人に頼まれ、代筆できるから。', '友人が自分に代わって行くから。',
    '実際には断らなかったから。', '友人と司会を引き受ける約束をしていたから。', '撮影の件は間違っているから。',
])
def test_do_not_join_another_decision_or_undecided_reason(reason):
    assert not reader.reasoned_replies(_prepare([(LEND, ''), (reason, ERRANDS[0][1])]))


@pytest.mark.parametrize('reason,event', [
    ('先に家で梱包できるから。', '顧問の先生に展覧会の準備を頼まれて、私が引き受けた。'),
    ('夕方は病院の予約があって、開演に間に合わないから。', '妹に入場券の配布を頼まれたので、今回は無理ですと断った。'),
    ('ちょうど私も体育館へ行くつもりだったから。', '弟に鍵の返却を頼まれて、いいよと返事した。'),
    ('倉庫に予備の資料があって、すぐに対応できるから。', '合唱団の代表から印刷を手伝ってほしいとメールが来た。私が引き受けた。'),
])
def test_other_direct_replies_use_the_right_field(reason, event):
    p = _prepare([ERRANDS[1], (reason, event)])
    assert not read_original_history(p, phase='DIRECT_REPLY_PLAN', selection=_selection(p, 'memo'))
    result, _ = read_original_history(p, phase='DIRECT_REPLY_PLAN', selection=_selection(p))
    graph, text = service.map_projection_for_plan(result.safe_projection(authenticated_owner_scope=OWNER), 'plus')
    assert len(graph['edges']) == 2
    assert event in [n['explanation'] for n in graph['nodes']]
    assert reason.removesuffix('。') in text


QUOTED = [
    ('帰りにどうせあの店の前を通るから。', '母に「帰りにクリーニング取ってきて」と頼まれて「いいよ」と答えた。'),
    ('今夜は早く寝て明日の始発に乗りたいから。', '同僚から今夜の棚卸しを手伝ってほしいと頼まれたけど、断った。'),
    ('うちのミシンなら厚い布も縫えるし、久々に使いたかったから。', '隣の奥さんにエプロンのひもを縫い直してと頼まれて、引き受けた。'),
]
SPOKEN = [
    ('部長から新入部員に部室の使い方を教えてほしいと頼まれた。自分も入ったときに助かったから、やると返事した。', ''),
    ('兄に土曜の朝に車を出してくれって頼まれた。あの山道を運転するのはまだ怖いので断った。', ''),
    ('ゼミの友達に発表の練習を聞いてと頼まれて、いいよって言った。ちょうど自分もそのテーマに興味があったから。', ''),
]


def _point_at(p, quotes):
    selected = _selection(p) if any(entry['field_path'] == 'memo_action' for entry in
                                    json.loads(p.material_json)['fields']) else receipt(p)
    packet = json.loads(selected['raw'])
    for node, quote in zip(packet['nodes'], quotes, strict=True):
        node['units'][0]['evidence'][0]['quote'] = quote
    selected['raw'] = json.dumps(packet, ensure_ascii=False)
    selected['raw_sha256'] = hashlib.sha256(selected['raw'].encode()).hexdigest()
    return selected


@pytest.mark.parametrize('entries,quotes,reason,wrong_quotes', [
    (QUOTED, ['いいよ', '断った', '引き受けた'], '久々に使いたかったから',
     [(0, '帰りにクリーニング取ってきて')]),
    (SPOKEN, ['やると返事した', 'あの山道を運転するのはまだ怖いので断った', 'いいよって言った'], 'そのテーマに興味があったから',
     [(0, '自分も入ったときに助かったから'), (2, 'ゼミの友達に発表の練習を聞いてと頼まれて'),
      (2, 'ちょうど自分もそのテーマに興味があったから')]),
])
def test_locate_the_spoken_answer_separately_from_a_quote_or_later_reason(entries, quotes, reason, wrong_quotes):
    p = _prepare(entries)
    for index, other in wrong_quotes:
        wrong = quotes.copy()
        wrong[index] = other
        assert not read_original_history(p, phase='DIRECT_REPLY_PLAN', selection=_point_at(p, wrong))
    artifact, coverage = read_original_history(p, phase='DIRECT_REPLY_PLAN', selection=_point_at(p, quotes))
    assert coverage['mapped_count'] == 3
    for tier in ('plus', 'premium'):
        graph, text = service.map_projection_for_plan(artifact.safe_projection(authenticated_owner_scope=OWNER), tier)
        assert len(graph['edges']) == 3 and len(graph['nodes']) == 6
        parts = text.split('\n\n')
        assert reason in parts[2] and reason not in ''.join(parts[:2])
        for i, quote in enumerate(quotes):
            assert quote in graph['nodes'][2 * i + 1]['explanation']
            assert ('断っています' if i == 1 else '引き受けています') in parts[i]


@pytest.mark.parametrize('line', [
    '母に「帰りに荷物を取ってきて」と頼まれて「いいよ」と答えたのは弟。',
    '母に「帰りに荷物を取ってきて」と頼まれて弟が「いいよ」と答えた。',
    '母に「帰りに荷物を取ってきて」と頼まれて「やらなくていいよ」と答えた。',
    '母に「帰りに荷物を取ってきて」と頼まれて「いいよ」と答えた。訂正、まだ答えていない。',
    '母に「帰りに荷物を取ってきて」と頼まれて「いいよ」と答えた。弟が行くから。',
    '母から新入部員に受付をしてほしいと頼まれた。今夜は都合が悪いので断った。',
    '部長から美帆に部室の使い方を教えてほしいと頼まれた。自分も助かったから、やると返事した。',
    'ゼミの友達に発表の練習を聞いてと頼まれて、いいよって言った。別の人が代わりに行けるから。',
    'ゼミの友達に発表の練習を聞いてと頼まれて、いいよって言った。まだ迷っているから。',
    'ゼミの友達に発表の練習を聞いてと頼まれて、先輩もいいよって言った。自分も興味があったから。',
])
def test_cannot_infer_an_answer_when_a_speaker_changes_in_the_quote_or_reason(line):
    assert not reader.reasoned_replies(_prepare([(LEND, ''), (line, '')]))
    assert not reader.reasoned_replies(_prepare([(LEND, ''), (QUOTED[0][0], line)]))


@pytest.mark.parametrize('reason', [
    'うちの太郎なら花子も行けるし、久々に使いたかったから。',
    'うちのミシンなら美帆も縫えるし、久々に使いたかったから。',
    '今夜は兄が早く寝て始発に乗りたいから。',
    '今夜はまだ返事を考えているから。',
])
def test_a_named_person_is_not_a_tool_or_a_calendar_time(reason):
    assert not reader.reasoned_replies(_prepare([(LEND, ''), (reason, QUOTED[2][1])]))


@pytest.mark.parametrize('message', [
    '部長から山田へ会場の片付けを手伝ってほしいと連絡があった。',
    '部長から課長へ手伝ってと連絡があった。', '部長から山田宛ての手伝いを頼まれた。',
    '部長から山田へ資料を持って行ってほしいとメールがあった。',
    '先輩から会議の件でと電話が来た。', '母から急ぎでと連絡があった。',
    '母から火曜までと連絡があった。', '母から仕事なんでと連絡があった。',
    '母から駅でと電話があった。', '先輩から忙しくてと電話が来た。',
])
def test_a_message_needs_a_requested_activity_without_another_addressee(message):
    assert not reader.reasoned_replies(_prepare([(LEND, ''), (message + '家でできるので引き受けた。', '')]))
    assert not reader.reasoned_replies(_prepare([(LEND, ''), ('家でできるので。', message + '引き受けた。')]))


@pytest.mark.parametrize('message', [
    '部長から会場へ来てほしいと連絡があった。', '部長から体育館へ資料を持ってきてと電話が来た。',
    '友達から原稿を読んでほしいとメールが来た。', '母から荷物を運んでと連絡があった。',
])
def test_destinations_and_voiced_verb_endings_can_belong_to_an_action(message):
    assert reader.reasoned_replies(_prepare([(LEND, ''), (message + '時間があるので引き受けた。', '')]))


@pytest.mark.parametrize('cause', [
    'まだ検討しているので', '別人のことを記録するので', 'あくまで会話例を考えているので',
    '仮の回答を作っているので', '回答を先延ばしにしているので', '返答を先延ばしにしているので',
    '他者の会話を書き起こしているので', '人のセリフを読むので', '他者の発言を書き起こしているので',
    'まだ決断を先送りするので', '結論を先送りするので', '台本通りに読むので',
])
def test_the_same_speaker_and_commitment_limits_apply_in_one_or_two_fields(cause):
    assert not reader.reasoned_replies(_prepare([(LEND, ''), ('叔父に部室の片付けを頼まれた。' + cause + '、引き受けた。', '')]))
    assert not reader.reasoned_replies(_prepare([(LEND, ''), (cause + '。', '叔父に部室の片付けを頼まれて、いいよと返事した。')]))


@pytest.mark.parametrize('answer', ['いいよと返事した', '引き受けた', '断った'])
def test_the_request_part_alone_is_never_the_reply_even_if_in_the_same_sentence(answer):
    p = _prepare([('家でできるから。', f'叔父に部室の片付けを頼まれて、{answer}。'), QUOTED[1], QUOTED[2]])
    words = [answer, '断った', '引き受けた']
    assert read_original_history(p, phase='DIRECT_REPLY_PLAN', selection=_point_at(p, words))
    words[0] = '叔父に部室の片付けを頼まれて'
    assert not read_original_history(p, phase='DIRECT_REPLY_PLAN', selection=_point_at(p, words))


@pytest.mark.parametrize('report', [
    '手伝えませんって', '手伝えないって', '手伝う予定だって', '人手不足だって', '残業で疲れていて', '困っていて',
])
def test_a_report_over_the_phone_is_not_a_request(report):
    event = f'叔父から「{report}」と連絡があった。家でできるので引き受けた。'
    assert not reader.reasoned_replies(_prepare([(LEND, ''), (event, '')]))


@pytest.mark.parametrize('entries,phrases,outcomes', [
    ([
        ('駅まで行くついでに寄れるから。', '姉からクリーニングの受け取りを頼まれて、引き受けた。'),
        ('帰りのバスに間に合わなくなるから。', '店長から閉店後の棚卸しを頼まれて、断った。'),
        ('配達先が通勤途中にあるから。', '隣の奥さんから町内会の資料を届けてほしいと頼まれて、引き受けた。'),
    ], ['ついでに寄れる', '間に合わなくなる', '配達先が通勤途中にある'], [True, False, True]),
    ([
        ('父から確定申告の書類の確認を頼まれた。税金には詳しくないので断った。', ''),
        ('後輩から製本機の使い方を教えてほしいと頼まれた。毎週使っていて手順がわかるので引き受けた。', ''),
        ('友人から結婚式の動画の編集を頼まれた。動画を編集した経験がないので断った。', ''),
    ], ['税金には詳しくない', '手順がわかる', '経験がない'], [False, True, False]),
    ([
        ('その日は朝から家で仕事をするので。', '兄から午前中に荷物を受け取ってほしいと頼まれて、私は引き受けた。'),
        ('昼休みは歯医者の予約が入っているから。', '同僚から昼の電話当番を代わってほしいと頼まれて、私は断った。'),
        ('土曜の午後は練習が休みで時間があるから。', 'いとこから子どもの自転車選びに付き合ってほしいと頼まれて、私は引き受けた。'),
    ], ['家で仕事をする', '予約が入っている', '練習が休みで時間がある'], [True, False, True]),
    ([
        ('友人に旅行中の猫の世話を頼まれた。毎日決まった時間に通える自信がないので、私は断った。', ''),
        ('母から古い写真の整理を頼まれた。自分のペースで少しずつ進められるから、私は引き受けた。', ''),
        ('部長から朝礼の司会を頼まれた。朝は保育園の送りで出社がぎりぎりになるので、私は断った。', ''),
    ], ['通える自信がない', '自分のペースで', '出社がぎりぎりになる'], [False, True, False]),
])
def test_circumstances_and_experience_do_not_establish_a_general_trait(entries, phrases, outcomes):
    p = _prepare(entries)
    plan = _selection(p) if entries[0][1] else receipt(p)
    artifact, _ = read_original_history(p, phase='DIRECT_REPLY_PLAN', selection=plan)
    for tier in ('plus', 'premium'):
        graph, text = service.map_projection_for_plan(artifact.safe_projection(authenticated_owner_scope=OWNER), tier)
        assert len(graph['edges']) == 3 and len(graph['nodes']) == 6
        for paragraph, phrase, accepted in zip(text.split('\n\n'), phrases, outcomes, strict=True):
            assert phrase in paragraph and ('引き受けています' if accepted else '断っています') in paragraph


@pytest.mark.parametrize('cause', [
    '美帆が通勤途中にあるから', '配達先が母の通勤途中にあるから', '先生が手順を教えるから',
    '後輩が手順をわかるので', '姉は手順がわかるので', '父は税金には詳しくないので',
    '後輩は編集した経験がないので', '配達先が通勤途中にあると聞いたから',
])
def test_location_and_experience_cannot_belong_to_another_speaker(cause):
    assert not reader.reasoned_replies(_prepare([(LEND, ''), (cause + '。', QUOTED[2][1])]))


@pytest.mark.parametrize('cause', [
    '昼休みは美帆の予約が入っているから', '朝は姉の予定が入っているから', '父が休みで時間があるから',
    '土曜は美帆が休みで時間があるから', '週末は姉の練習が休みで時間があるから',
    '太郎は毎日通える自信がないので', '自分の弟が自宅で進められるから',
    '朝は送りで美帆がぎりぎりになるので', '姉の出勤がぎりぎりになるので',
    '予約が入っているらしいから', '時間があると聞いたので',
])
def test_an_explicit_answer_does_not_transfer_someone_elses_schedule(cause):
    for row in [(cause + '。', '先輩から午後に受付を代わってほしいと頼まれて、私は断った。'),
                ('先輩から受付を頼まれた。' + cause + '、私は断った。', '')]:
        assert not reader.reasoned_replies(_prepare([(LEND, ''), row]))


@pytest.mark.parametrize('recipient', ['美帆に', '母に', '課長へ', '同僚宛に'])
def test_a_time_phrase_does_not_hide_a_second_addressee(recipient):
    event = f'先輩から午後に{recipient}荷物を運んでほしいと頼まれて、私は断った。'
    assert not reader.reasoned_replies(_prepare([(LEND, ''), ('昼休みは予約が入っているから。', event)]))
