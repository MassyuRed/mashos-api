"""The witness of a scene and the person in it have different actions."""
import pytest

from emlis_choice_reason import quoted_reply_revision, read_choice_reason
from emlis_watashi_map_context import _current_choice
from test_eius_reason_withdrawals import RECORD, select


@pytest.mark.parametrize('field', ['memo', 'memo_action'])
@pytest.mark.parametrize('source,old,writer,reason', [
    ('運動会の撮影を引き受けた。', '「予定がなかったから」じゃない。', '', '息子が走るところを撮りたかった'),
    ('取材を断った。', '「仕事が多かった」は誤りです。', '私は、', '母が練習している様子を撮影したくなかった'),
    ('録音を引き受けた。', '「時間が余っていたから」は違う。', '', '友人がピアノを弾くのを録りたかった'),
    ('卒業式のビデオ係を引き受けた。', '「機材に詳しいから」じゃないです。', '', '娘が卒業証書を受け取る瞬間を残したかった'),
    ('発表会の撮影を引き受けた。', '「仕事で撮ってるから」は違う。', '', '弟が踊るところを自分のカメラで撮りたかった'),
    ('文化祭の受付を断った。', '「人と話すのが苦手だから」ではなく、', '', '友人が舞台で歌う姿を客席から見たかった'),
    ('取材を引き受けた。', '「忙しかった」は違います。', '僕は', '子どもたちが泳ぐ姿を動画に残したかった'),
    ('当番を断った。', '「休みたかった」は誤りです。', '', '佐々木さんが初めて登壇する場面を見届けたいと思った'),
])
def test_a_scene_is_the_object_of_the_wish(field, source, old, writer, reason):
    row = {field: source, 'category': ['生活']}
    literal = writer + reason + 'からです。'
    note = old + literal
    assert quoted_reply_revision(row, note) == (source[:-1], reason, literal)
    assert select(note, record=row) == [literal]
    assert select(note, record=row, current=dict(row, category=['趣味'])) == []
    assert select(note + '今の訂正は取り消します。', record=row) == []
    assert select(note, record=row, current=dict(row, **{field: '別の当番を引き受けた。'})) == []


@pytest.mark.parametrize('unsupported', [
    '息子が写真を撮りたかったからです。', '母が私の走る姿を見たかったから。', '息子は弟が走る姿を見たかったから。',
    '父が息子が走る姿を撮影したかったから。', '姉が走るところを撮りたかったのは母です。',
    '息子が走る姿を撮りたかったのかもしれない。', '娘が踊るところを撮影したそうです。',
    '息子が泳ぐ姿を見たいと聞いたから。', '兄が踊るのを見たかったと母が言っていたから。',
    '先生が演奏するところを見たかったそうです。', '父が弾くところを見たかったと聞いたよ。',
    '息子が走るところを撮りたかったから。やっぱり違います。', '母が走る姿を撮ってほしかったから。',
    '娘が踊るところを撮ってもらいたかったから。', '妹が演奏する姿を見たかったから断った。',
    '親が誰かの走るところを見たかったから。', '息子が走ったので残したかったから。',
    '姉が娘の姿を撮りたかったから。', '彼が旧友の写真を撮りたかったから。',
])
def test_no_report_other_wish_or_unresolved_edit_is_assigned_to_the_writer(unsupported):
    record = dict(memo='撮影を引き受けた。', category=['生活'])
    note = '「暇だった」は違います。' + unsupported
    assert quoted_reply_revision(record, note) is None
    assert select(note, record=record) == []


def test_an_explicit_choice_still_has_to_match_the_record_and_the_speaker():
    choice = _current_choice(RECORD)
    wish = '後輩が演奏するところをこの目で見たかった'
    note = f'当番を断ったのは、{wish}からです。'
    assert read_choice_reason(choice, note) == (('当番を断った', wish), note)
    assert read_choice_reason(choice, note.replace('断った', '引き受けた')) is None
    assert read_choice_reason(choice, '上司が' + note) is None
    assert read_choice_reason(choice, note.replace(wish, '上司が演奏を聴きたかった')) is None


@pytest.mark.parametrize('old,after,applies', [
    ('「編集が得意だから」というのは違う。', '妹が絵本を読むところを撮りたかったから。', True),
    ('「早起きが嫌だった」んじゃない。', '兄が泳ぐところを見たかったんです。', True),
    ('「映像を作るのが好きだから」というのは違う。', '祖母が作品の前で笑っているところを撮りたかったんだ。', True),
    ('「仕事がなかった」は違う。', '息子が発表するところを見に行きたかったからです。', True),
    ('「早起きが嫌だった」は違う。', '兄が泳ぐところを見たかったんです。', False),
    ('「早起きが嫌だった」んじゃない。', '兄が泳ぐところを見たかった。', False),
    ('「先生が好きだった」んじゃない。', '兄が泳ぐところを見たかったんです。', False),
    ('「早起きが嫌だった」んじゃない。', '兄が撮りたかったんです。', False),
])
def test_an_objection_to_an_assessment_stays_in_the_original_note_only(old, after, applies):
    row = dict(memo='当番を断った。', category=['生活'])
    assert select(old + after, record=row) == ([after] if applies else [])


@pytest.mark.parametrize('field', ['memo', 'memo_action'])
@pytest.mark.parametrize('source,rejected,wish,ending', [
    ('水族館の写真係を引き受けた。', '「入館料が無料だから」は違う。', 'ペンギンが泳ぐところを撮りたかった', 'から。'),
    ('農園の当番を断った。', '「体力がないから」ではなく、', '飼い猫が初めて外を歩く様子を見たかった', 'んです。'),
    ('祭りの撮影を引き受けた。', '「機材を使いたかったから」は訂正します。', '祖母が太鼓をたたくところを撮りたかった', 'んです。'),
    ('上映会の案内を断った。', '「座席が有料だから」は違う。', '飼い犬が水に飛びこむ姿を撮りたかった', 'から。'),
    ('音楽会の録音を引き受けた。', '「時間があるから」じゃない。', 'いとこが歌をうたうところを録りたかった', 'んだ。'),
    ('取材を引き受けた。', '「報酬が高いから」は違う。', 'ウサギが跳ねる瞬間を写真に残したかった', 'から。'),
    ('自治会の当番を断った。', '「時間が足りないから」じゃない。', '弟が弁当を食べるところを見たかった', 'から。'),
    ('試合の記録係を引き受けた。', '「人数が足りなかったから」は違います。', '息子がゴールを決める瞬間を動画に残したかった', 'んです。'),
    ('音楽会の手伝いを断った。', '「準備が大変だったから」じゃないよ。', '母がピアノを弾くところを客席から見たかった', 'から。'),
])
def test_denied_cost_or_availability_is_not_part_of_the_new_explanation(field, source, rejected, wish, ending):
    row = {field: source, 'category': ['仕事']}
    note = rejected + wish + ending
    assert quoted_reply_revision(row, note) == (source[:-1], wish, wish + ending)
    assert select(note, record=row) == [wish + ending]
    assert select(note, record=row, current=dict(row, category=['趣味'])) == []
    assert select(note, record=row, current=dict(row, **{field: '店番を断った。'})) == []
    assert select(note + 'やっぱり違います。', record=row) == []


@pytest.mark.parametrize('after', [
    '父が飼い犬の姿を撮りたかったから。', 'いとこが写真を撮りたかったから。',
    '祖母が太鼓をたたくところを撮りたかったらしいから。', 'ゾウが水浴びするところを見たかったのは兄です。',
    'リスが餌を食べるところを撮りたかったって父が話していた。', '姉がウサギが跳ねるところを撮りたかったから。',
    '兄は弟が弁当を食べるところを見たかったから。', '母が外を歩くところを撮りたかったと弟が言ったから。',
    '飼い犬が水を飲むところを撮りたかったんだって。', '私が歩くところを撮りたかったから。',
    '祖母が太鼓をたたくところを撮りたかったから断った。', '祖母が太鼓をたたくところを撮りたかった。',
])
def test_the_rejected_premise_never_establishes_who_wanted_what(after):
    row = dict(memo='撮影を引き受けた。', category=['仕事'])
    note = '「費用が安いから」は違う。' + after
    assert quoted_reply_revision(row, note) is None
    assert select(note, record=row) == []


@pytest.mark.parametrize('source,edited,match', [
    ('公園の清掃を引き受けた。', '当番を断った', False),
    ('学芸会で舞台の袖を手伝ってほしいと言われて断った。', '当番を断った', False),
    ('公民館の発表会で受付を断った。', '当番を断った', False),
    ('公民館の発表会で受付を断った。', '受付を断った', True),
    ('市民マラソンで給水所の当番を引き受けた。', '当番を引き受けた', False),
    ('市民マラソンで給水所の当番を引き受けた。', '給水所の当番を断った', False),
    ('市民マラソンで給水所の当番を引き受けました。', '給水所の当番を引き受けた', True),
    ('公園の清掃を引き受けた。', '公園の案内を引き受けた', False),
    ('当番を断った。', '農園の当番を断った', False),
    ('農園の当番を断りました。', '農園の当番を引き受けた', False),
    ('農園の当番を断りました。', '農園の当番を断った', True),
    ('公園の清掃を引き受けた。', '公園の清掃を引き受けた', True),
])
def test_a_new_explanation_stays_with_the_whole_reply(source, edited, match):
    row = dict(memo_action=source, category=['仕事'])
    note = edited + 'のは、時間を作りたかったからです。'
    assert select(note, record=row) == ([note] if match else [])


@pytest.mark.parametrize('note', [
    '「孫が踊る姿を見たかったから」って言っていたのは母です。',
    '妹が「父が太鼓を叩く姿を見たかったんです」と言っていた。私の理由とは違います。',
    '競技に詳しいからじゃないです。弟が最後まで泳ぎ切るところをすぐそばで見たかったんです。',
    '頼まれたからではなく、友人がここまで走ってくる姿を見たかったんです。',
])
def test_an_unresolved_report_or_correction_is_not_reused_wholesale(note):
    row = dict(memo='公民館の発表会で受付を断った。', category=['仕事'])
    assert select(note, record=row) == []


_AT_MEET = '地区の水泳記録会でタイム係を引き受けた。'
_WATCH = '弟が最後まで泳ぎ切るところをすぐそばで見たかった'
_ASSIGN = '学芸会で舞台の袖を手伝ってほしいと言われて断った。'


@pytest.mark.parametrize('field', ['memo', 'memo_action'])
@pytest.mark.parametrize('source,denial,reason', [
    (_AT_MEET, '競技に詳しいからじゃないです。', _WATCH),
    (_ASSIGN, '「人前が苦手だから」ではなく、', '娘が初めて一人で台詞を言う姿を客席から見たかった'),
    ('市民マラソンで給水所の当番を引き受けた。', '頼まれたからではなく、', '友人がここまで走ってくる姿を見たかった'),
    ('図書館の読み聞かせを頼まれて、今回は断った。', '人前に出るのを避けたかったわけじゃないんです。',
     '弟の卒業式で、弟が名前を呼ばれて返事をするところを見たかった'),
    ('夏祭りの会場の片付けを引き受けた。', '暇だったからではなくて、', '提灯の明かりを一斉に消す瞬間に立ち会いたかった'),
])
def test_a_single_event_and_reply_keep_only_the_explanation_for_that_reply(field, source, denial, reason):
    from emlis_current_map_explanations import receive_choice_purpose

    rec = {field: source, 'category': ['仕事']}
    literal = reason + 'んです。'
    note = denial + literal
    assert quoted_reply_revision(rec, note) == (source[:-1], reason, literal)
    assert select(note, record=rec) == [literal]
    assert not select(note, record=rec, current=dict(rec, category=['趣味']))
    assert not select(note, record=rec, current=dict(rec, **{field: '別の係を引き受けた。'}))
    assert not select(note + '前の説明を撤回します。', record=rec)
    assert not select('妹が「' + note + '」と言った。', record=rec)
    material = dict(current=rec, interpretation_corrections=[{}])
    for candidate in ('写真を撮れてよかったですね。', '忙しかったからですね。'):
        reread = receive_choice_purpose(material, note, candidate)
        assert source[:-1] in reread and reason[:-4] in reread
        assert denial not in reread and candidate not in reread


@pytest.mark.parametrize('source', [
    '妹は' + _AT_MEET, '兄が' + _AT_MEET, '妹の代わりに' + _AT_MEET,
    '上司の代理でタイム係を引き受けた。', _AT_MEET + '後で断った。', _AT_MEET + 'これは弟の話だ。',
    _AT_MEET.replace('引き受けた', '引き受ける予定だ'), _AT_MEET.replace('引き受けた', '断った'),
])
def test_an_unquoted_denial_does_not_identify_the_writer_of_a_different_offer(source):
    note = '競技に詳しいからじゃないです。' + _WATCH + 'んです。'
    row = dict(memo=source, category=['仕事'])
    assert not quoted_reply_revision(row, note)
    if '引き受けた' in source or '断った' in source:
        assert not select(note, record=row)


@pytest.mark.parametrize('reason', [
    '弟が泳ぎ切るところを見たかったと聞いたんです。', '弟が写真を撮りたかったんです。',
    '弟が泳ぎ切るところを母がすぐそばで見たかったんです。', '弟の卒業式で、妹が歌うところを見たかったんです。',
    '母が「弟が走る姿を見たかった」と話していました。', '息子が泳ぐ瞬間を見られたんです。',
    '妹が弟が泳ぐところを見たかったんです。', '弟が泳ぐ瞬間を見たかったんです。これは兄の話です。',
])
def test_a_reported_speakers_wish_is_not_merged_with_the_current_reply(reason):
    note = '頼まれたからではなく、' + reason
    row = dict(memo=_AT_MEET, category=['仕事'])
    assert not quoted_reply_revision(row, note)
    if 'たかった' in note:
        assert not select(note, record=row)


def test_another_people_sentence_does_not_detach_the_writers_explicit_response():
    row = dict(memo='夏祭りの片付けは私が断った。妹も頼まれたそうだ。', category=['仕事'])
    assert not select('当番を断ったのは、始発の電車がなかったからです。', record=row)
    assert not select('引き受けたのは妹のほうです。妹は明かりが消える瞬間を見たかったそうです。', record=row)
    assert not select('夏祭りの片付けを引き受けたのは、時間に余裕があったからです。', record=row)


def test_an_unresolved_wish_is_not_proof_of_success():
    from emlis_current_map_explanations import receive_choice_purpose

    row = dict(memo=_AT_MEET, category=['仕事'])
    note = '「孫の泳ぐ姿を撮りたかったから」って言っていたのは母です。'
    material = dict(current=row, interpretation_corrections=[{}])
    with pytest.raises(ValueError, match='eius_unverified_outcome'):
        receive_choice_purpose(material, note, '写真を撮れてよかったですね。')
    safe = 'そう話していたのはお母さまだったんですね。'
    assert receive_choice_purpose(material, note, safe) == safe


def test_explicit_owner_not_the_reported_wish_is_acknowledged():
    from emlis_current_map_explanations import receive_choice_purpose

    row = dict(memo='夏祭りの片付けは私が断った。妹も頼まれたそうだ。', category=['仕事'])
    note = '引き受けたのは妹のほうです。妹は明かりが消える瞬間を見たかったそうです。'
    material = dict(current=row, interpretation_corrections=[{}])
    assert receive_choice_purpose(material, note, '写真を撮れてよかったですね。') == '引き受けたのは、妹さんだったんですね。'
    assert not select(note, record=row)
