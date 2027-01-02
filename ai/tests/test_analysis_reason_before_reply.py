"""A prediction inside the reason does not turn an actual answer into a prediction."""
import pytest

from test_analysis_composed_requests import _point_at
from test_analysis_request_fields import OWNER, _prepare, read_original_history, reader, service

PAIRS = [
    ('春代さんから、私の陶器を店の前に並べてほしいと頼まれた。', '風で取っ手が欠けそうだから断った'),
    ('妹に私が描いた地図を案内に使わせてと頼まれた。', '複製した図なら実物を汚さずに済むから、いいよと返事した'),
    ('来月の演奏会で流す曲を選んでくれないかと幹事に頼まれたけど、', 'まだ候補の曲を一度も聴けていないからお断りした'),
]


def test_select_reply_with_its_own_cause_and_original_request():
    rows = [(ask + line + '。', '') for ask, line in PAIRS]
    p = _prepare(rows)
    cues = [PAIRS[0][1], 'いいよと返事した', PAIRS[2][1]]
    for index, wrong in [(1, '複製した図なら実物を汚さずに済むから'), (0, '春代さんから'),
                         (2, PAIRS[2][0].rstrip('、'))]:
        bad = cues.copy()
        bad[index] = wrong
        assert not read_original_history(p, phase='DIRECT_REPLY_PLAN', selection=_point_at(p, bad))
    artifact, _ = read_original_history(p, phase='DIRECT_REPLY_PLAN', selection=_point_at(p, cues))
    for tier in ('plus', 'premium'):
        graph, text = service.map_projection_for_plan(artifact.safe_projection(authenticated_owner_scope=OWNER), tier)
        assert len(graph['edges']) == 3 and len(graph['nodes']) == 6
        assert [n['explanation'] for n in graph['nodes'][1::2]] == [a + '。' for _, a in PAIRS]
        assert '欠けそうだから' in text and '欠けた' not in text
        assert '幹事に頼まれたとき' in text and 'から「私' not in text
        assert '複製した図なら実物を汚さずに済むから' in text
        assert ['断っています' in part for part in text.split('\n\n')] == [True, False, True]


@pytest.mark.parametrize('change', [
    '向かいの席に座っていた葵は自信がないから断った。', 'クラスメートの陽が持てないから断った。',
    '実際の話じゃないから断った。', '風で取っ手が欠けそうだから妹が断った。', '風で取っ手が欠けそうだから断ったそうだ。',
    '風で取っ手が欠けそうだから断る予定。', '風で取っ手が欠けそうだから断った。やっぱり引き受けた。',
    '姉は風で取っ手が欠けそうだから断った。', '風で取っ手が欠けそうなら断った。',
    '風で取っ手が欠けそうだから断ったと聞いた。', '風で取っ手が欠けそうだから別の依頼を断った。',
    '妹なら置き場に困らずに済むから、いいよと返事した。', '母の話では風で取っ手が欠けそうだから断った。',
    '自分なら風で取っ手が欠けそうだから断った。', '風で取っ手が欠けそうだからと断ったのは弟だ。',
])
def test_other_voice_and_unconfirmed_answer_do_not_supply_a_missing_reply(change):
    rows = [(PAIRS[0][0] + change, ''), (''.join(PAIRS[1]) + '。', '')]
    assert not reader.reasoned_replies(_prepare(rows))


def test_time_modifier_and_independent_object():
    assert not reader._mentions_object('月', '来月の演奏会で流す曲を選んで')
    assert reader._mentions_object('月', '来月の写真展で月を撮って')
    assert reader._mentions_object('月', '月の写真を撮って')


def test_recipient_before_a_relative_clause_is_not_the_writer():
    other = ('部長から彩に式で読む詩を選んでくれないかって。うまく選べないから断った。', '')
    assert not reader.reasoned_replies(_prepare([other, (''.join(PAIRS[1]) + '。', '')]))


AUDIENCE = [
    ('同僚に研究会で発表をしてと頼まれた。聞くのはいつもの三人だけだそうで、それならいいよって答えた。', ''),
    ('友人から写真をパンフレットに載せてほしいと頼まれた。誰に見られるかわからないのが不安で、お断りした。', ''),
    ('大学の後輩に卒業生の会報に一言書いてほしいと言われた。誰でも読める所に自分の話が載るのは気が進まない。ごめんねって断った。', ''),
]


def test_audience_report_is_context_not_a_fact_about_the_event():
    p = _prepare(AUDIENCE)
    cues = ['それならいいよって答えた', 'お断りした', 'ごめんねって断った']
    bad = _point_at(p, ['聞くのはいつもの三人だけだそうで'] + cues[1:])
    assert not read_original_history(p, phase='DIRECT_REPLY_PLAN', selection=bad)
    root, _ = read_original_history(p, phase='DIRECT_REPLY_PLAN', selection=_point_at(p, cues))
    graph, text = service.map_projection_for_plan(root.safe_projection(authenticated_owner_scope=OWNER), 'plus')
    assert len(graph['edges']) == 3 and len(graph['nodes']) == 6
    assert '三人だけだそうで' in text and '理由' not in text and '気が進まない' in text
    assert '誰でも読める所' in graph['nodes'][4]['explanation']
    assert graph['nodes'][5]['explanation'] == 'ごめんねって断った。'


@pytest.mark.parametrize('original,change', [
    ('聞くのは', '父が聞くのは'), ('いつもの三人', '誰かの話ではいつもの三人'),
    ('それなら', '妹がそれなら'), ('答えた', '答えたらしい'), ('答えた', '答えた。撤回した'),
    ('同僚に', '同僚から直子に'), ('同僚に', '同僚のつもりで'), ('発表を', '私の代わりに発表を'),
])
def test_uncertain_audience_is_not_licence_to_assume_the_speaker(original, change):
    variant = AUDIENCE[0][0].replace(original, change)
    assert not reader.reason_before_reply.audience_response([dict(field_path='memo', text=variant)])


@pytest.mark.parametrize('line', [
    '先輩から廊下の掃除をしてほしいと頼まれた。関係者しか見ないから引き受けた。',
    '先輩から植木の手入れをしてほしいと頼まれた。隣の班しか見ないので引き受けた。',
    '同僚に机の移動をしてと頼まれた。聞くのはいつもの三人だけだそうで、それならいいよって答えた。',
    '友人から寝室の掃除をしてほしいと頼まれた。誰に見られるかわからないのが不安で、お断りした。',
])
def test_audience_does_not_establish_publication_for_an_unrelated_task(line):
    assert not reader.reasoned_replies(_prepare([(line, ''), AUDIENCE[1]]))
