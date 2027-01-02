"""Keep the role, item, medium and addressee of an incoming request separate."""
import pytest

from cocolon_meaning_experience_engine.cores.analysis.original_history import read_original_history
from test_analysis_composed_requests import _point_at
from test_analysis_reply_anchors import _prepare, reader, service
from test_analysis_cumulative import OWNER
from test_analysis_independent_reply_reasons import LEND


_SEPARATE = [
    ('家に厚い布も縫えるミシンがあるから。', '祖母にジーンズの裾上げを頼まれた。私は引き受けた。'),
    ('今の部屋には大きな布を広げる場所がないので。', '劇団の座長から舞台の幕を縫ってほしいと頼まれた。私は断った。'),
    ('ちょうど同じ色の糸を持っていたから。', '妹から制服のボタン付けを頼まれた。私は引き受けた。'),
]
_JOINED = [
    ('コーチに水泳教室の広告に出てほしいと頼まれた。顔写真が街中に出るのは嫌なので私は断った。', ''),
    ('司書さんから図書館の展示用に本の紹介文を頼まれた。ペンネームで書けるから私は引き受けた。', ''),
    ('広報委員から卒業生として学校のサイトに寄稿してほしいと頼まれた。ネットに本名を載せたくないので私は断った。', ''),
]
_TOOL = [
    ('倉庫に木材も切れる工具があるので。', '父に棚板の加工を頼まれた。私が引き受けた。'),
    ('職場には資料を並べるスペースがないから。', '同僚に写真の分類を頼まれた。私は断った。'),
    ('予備の紙を持っているので。', '顧問の先生に名札の作成を頼まれた。私は引き受けた。'),
]
_MEDIA = [
    ('先輩に部活のポスターに出てほしいと頼まれた。実名がポスターに載るのは不安なので私は断った。', ''),
    ('学校の司書から閲覧用に小説の感想文を頼まれた。匿名で書けるから私は引き受けた。', ''),
    ('編集委員から会報に寄稿してほしいと頼まれた。連絡先を公表したくないので私は断った。', ''),
]


@pytest.mark.parametrize('entries,accept', [
    (_SEPARATE, [True, False, True]), (_TOOL, [True, False, True]),
    (_JOINED, [False, True, False]), (_MEDIA, [False, True, False]),
    ([
        ('作業場で電源が使えるから。', '友人から照明の確認を頼まれた。私は引き受けた。'),
        ('並べるスペースがないので。', '兄から商品の仕分けを頼まれた。私は断った。'),
        ('工房で工具が利用できないから。', '父から本棚の修理を頼まれた。私は断った。'),
    ], [True, False, False]),
    ([
        ('先輩から部活の文集に作文を載せてほしいと頼まれた。部員しか読まないので引き受けた。', ''),
        ('先生から学校の広報紙に私の写真を掲載してほしいと頼まれた。知らない人に顔を見せたくないので断った。', ''),
        ('店長から店内に私の作品を展示してほしいと頼まれた。関係者しか見ないので引き受けた。', ''),
    ], [True, False, True]),
    ([
        ('部長から会報誌に記事を載せてほしいと頼まれた。私の原稿をネット上に残したくないので断った。', ''),
        ('顧問の先生から展示室に絵を飾ってほしいと頼まれた。参加者しか見ないので引き受けた。', ''),
        ('編集委員から新聞に顔写真を掲載してほしいと頼まれた。大勢の人に写真を見せたくないので断った。', ''),
    ], [False, True, False]),
])
def test_only_the_selected_reply_can_be_explained(entries, accept):
    p = _prepare(entries)
    openings, quotes, reasons = [], [], []
    for note, event in entries:
        request, reply, _ = (event or note).split('。')
        openings.append(request)
        quotes.append(reply)
        reasons.append((note if event else reply).removesuffix('。'))
    for i in range(3):
        wrong = quotes.copy()
        wrong[i] = openings[i]
        assert not read_original_history(p, phase='DIRECT_REPLY_PLAN', selection=_point_at(p, wrong))
    artifact, coverage = read_original_history(p, phase='DIRECT_REPLY_PLAN', selection=_point_at(p, quotes))
    assert coverage['mapped_count'] == 3
    for tier in ('plus', 'premium'):
        graph, text = service.map_projection_for_plan(artifact.safe_projection(authenticated_owner_scope=OWNER), tier)
        assert len(graph['nodes']) == 6 and len(graph['edges']) == 3
        parts = text.split('\n\n')
        assert len(parts) == 3
        for block, yes, why in zip(parts, accept, reasons, strict=True):
            assert ('引き受けています。' if yes else '断っています。') in block
            assert '「' + why + '」' in block and text.count(why) == 1


@pytest.mark.parametrize('cause', [
    '弟の家に布も縫えるミシンがあるから。', '同僚が予備の紙を持っているから。', '手元に道具があるらしいから。',
    '自宅に厚い布も縫えるミシンがあると聞いたので。', '同じ色の糸を持っていたと妹が言ったので。',
    '今の部屋には大きな布を広げる場所がないという話だから。', '父から伝言を頼まれたので。',
    '家に服を縫えるミシンがあると書いたのは姉だから。', '必要な機材を持っているという仮の話だから。',
    '兄の顔写真が広告に載るのは心配なので。', '本名を公開したくないと言っていたから。',
])
def test_never_promote_a_third_party_or_a_hypothetical_reason(cause):
    assert not reader.reasoned_replies(_prepare([(LEND, ''), (cause, _SEPARATE[0][1])]))


@pytest.mark.parametrize('opening', [
    'コーチに母に学校の広告に出てほしいと頼まれた',
    '編集委員から田中に会報に寄稿してほしいと頼まれた',
    '編集委員から美帆へ寄稿してほしいと頼まれた',
    '司書さんから図書館の展示用に美帆に紹介文を頼まれた',
    '司書さんから顧問の先生に展示用の絵を頼まれた',
    '座長から友達宛に幕を縫ってほしいと頼まれた',
    '学校の司書に紹介文を頼まれたそうだ', '座長から広告に出てほしいと言われたのは弟だった',
])
def test_medium_or_purpose_cannot_hide_a_second_recipient(opening):
    line = opening + '。実名が広告に載るのは不安なので私は断った。'
    assert not reader.reasoned_replies(_prepare([(LEND, ''), (line, '')]))


@pytest.mark.parametrize('reply', [
    '顔写真が街中に出るのは嫌なので姉は断った。', '本名を載せたくないので私は断ったらしい。',
    '写真が広告に出るのは嫌なので私は断るか考えている。', '弟が断ったと聞いたので私は断った。',
    '連絡先を載せたくないので私は断った。と書いたのは友人だ。', '本名を載せたくないので私は断った。訂正、保留した。',
])
def test_an_explicit_decision_must_belong_to_the_writer(reply):
    event = '編集委員から広報誌に寄稿してほしいと頼まれた。' + reply
    assert not reader.reasoned_replies(_prepare([(LEND, ''), (event, '')]))


@pytest.mark.parametrize('entries,outcomes', [
    ([
        ('父に郵便物の受け取りを頼まれた。その時間帯には自宅にいないので、私は断った。', ''),
        ('先輩から展示の準備を頼まれた。その頃は会場にいるので、私は引き受けた。', ''),
        ('母から野菜の収穫を頼まれた。十時には実家にいるので、私は引き受けた。', ''),
    ], [False, True, True]),
    ([
        ('店の開店前なら通り道で寄れるから。', '叔父から朝の花壇の水やりを頼まれた。私は引き受けた。'),
        ('その日は朝から遠くに出かけるので。', '姉から留守中の宅配便の受け取りを頼まれた。私は断った。'),
        ('前にも同じ型を直した経験があるので。', '同僚から自転車の修理を頼まれた。私は引き受けた。'),
    ], [True, False, True]),
    ([
        ('母から庭の枝切りを頼まれた。高い場所に登るのが怖いので、私は断った。', ''),
        ('父から玄関の電球の交換を頼まれた。手元に脚立があるので、私は引き受けた。', ''),
        ('兄から洗濯機の移動を頼まれた。重い物を持つ自信がないので、私は断った。', ''),
    ], [False, True, False]),
    ([
        ('友人から人形劇の効果音を作ってほしいと頼まれた。家で録音できるので引き受けた。', ''),
        ('店長から店内放送の収録を頼まれた。自分の声を店内で流したくないので断った。', ''),
        ('妹から紙芝居の練習を聞いてほしいと頼まれた。夕方なら時間があるので引き受けた。', ''),
    ], [True, False, True]),
    ([
        ('退勤後なら帰り道で立ち寄れるので。', '母から野菜の受け取りを頼まれた。私は引き受けた。'),
        ('自宅に工具がないから。', '弟から戸棚の修理を頼まれた。私は断った。'),
        ('以前にも作った経験があるので。', '先輩から表紙の作成を頼まれた。私は引き受けた。'),
    ], [True, False, True]),
])
def test_recorded_conditions_qualify_the_circumstances_not_the_decision(entries, outcomes):
    p = _prepare(entries)
    quotes = [(event or memo).split('。')[1].split('、')[-1] for memo, event in entries]
    packet = _point_at(p, quotes)
    artifact, coverage = read_original_history(p, phase='DIRECT_REPLY_PLAN', selection=packet)
    assert coverage['mapped_count'] == 3
    graph, text = service.map_projection_for_plan(artifact.safe_projection(authenticated_owner_scope=OWNER), 'plus')
    assert len(graph['edges']) == 3 and len(graph['nodes']) == 6
    for block, (memo, event), accepted in zip(text.split('\n\n'), entries, outcomes, strict=True):
        why = memo.removesuffix('。') if event else memo.split('。')[1]
        assert why in block
        assert ('引き受けています。' if accepted else '断っています。') in block


@pytest.mark.parametrize('reply', [
    '妹なら時間があるので引き受けた。', 'もし夕方なら引き受けた。', '夕方なら時間があるので引き受けるつもりだ。',
    '夕方なら友人が来られるので引き受けた。', '夕方なら時間があるので母が引き受けた。',
    '夕方なら時間があると聞いたので引き受けた。', '夜なら引き受けたかもしれない。',
    '手元に工具があると弟が言ったので、私は引き受けた。', '兄は高い場所に登るのが怖いので、私は断った。',
    '前にも妹が組み立てた経験があるので、私は引き受けた。', '夜なら時間があるという例文を書いた。',
])
def test_qualifiers_never_establish_a_hypothetical_or_another_persons_reply(reply):
    line = '妹から資料の複写を頼まれた。' + reply
    assert not reader.reasoned_replies(_prepare([(LEND, ''), (line, '')]))


@pytest.mark.parametrize('cause', [
    '人がいる場所があるから。', '犬がいる場所がないので。', '皆が来る場所があるから。',
    '母が干す場所がないので。', '干す場所がないかもしれないので。', '並べる場所がないのは別の依頼だから。',
    '職場で弟が使えるから。', '工房で工具が使えると聞いたから。', '庭で電源が使えるわけではないから。',
    'その時間には妹が家にいるので。', 'その時間は家にいるはずだから。', 'その時間には家にいるという話だから。',
    'その時間に家にいるのは父だから。', 'その頃には別の作業を引き受けるから。',
])
def test_availability_needs_a_direct_statement_with_no_other_subject(cause):
    assert not reader.reasoned_replies(_prepare([(LEND, ''), (cause, _SEPARATE[0][1])]))


@pytest.mark.parametrize('task', [
    '美帆に会報に顔写真を載せて', '会場に父の似顔絵を飾って', '教室に母に私の作品を掲示して',
    '先生に顔写真を載せて', '会場に作品を届けて', '庭の草取りをして', '私に絵を展示して',
])
def test_audience_never_creates_an_unstated_display_request(task):
    line = f'先輩から{task}ほしいと頼まれた。部員しか見ないので引き受けた。'
    assert not reader.reasoned_replies(_prepare([(LEND, ''), (line, '')]))


@pytest.mark.parametrize('reply', [
    '会員しか見ないかもしれないので引き受けた。', '会員しか見ないので弟が引き受けた。',
    '知らない人に顔を見せたくないので断るか迷った。', '知らない人に顔を見せたくないので断ったらしい。',
    '会員しか見ないので引き受けたわけではない。', '知らない人に顔を見せたくないので別の依頼を断った。',
    '会員しか見ないと聞いたので引き受けた。', '会員しか見ないので引き受けた。訂正、保留した。',
])
def test_audience_never_proves_a_final_decision(reply):
    line = '先輩から会報に顔写真を載せてほしいと頼まれた。' + reply
    assert not reader.reasoned_replies(_prepare([(LEND, ''), (line, '')]))
