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
