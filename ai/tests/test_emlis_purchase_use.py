"""When the choice remains open, let the use and the checks shape the reply."""
import pytest

from cocolon_meaning_experience_engine import emlis_question as q
from cocolon_meaning_experience_engine.natural_reply import _weighing_response
from test_emlis_preparation_voice import (
    EARLIER, CASES, test_limited_check_and_each_answer_survive_reopen as _exercise,
    natural_questions, qdb, consent,  # noqa: F401
)

PURCHASES = [EARLIER[3], CASES[4],
    ('リュックを買うかどうか迷っています。', '重さだけ確認した。', '趣味', '喜び','weak','重さだけ確認した','少しうれしい',
     ('予算が気になります。','旅行に持っていきたいです。','軽さです。'),('予算が気に','旅行に持っていきたい','軽さ')),
    ('新しいジャケットを買うか悩んでいます。','素材だけ先に調べた。','生活','喜び','medium','素材だけ先に調べた','うれしい',
     ('値段が気になります。','毎日着たいです。','着心地です。'),('値段','毎日着たい','着心地')),
    ('ノートパソコンを買うか考えています。','容量だけ確認した。','仕事','喜び','strong','容量だけ確認した','とてもうれしい',
     ('重さが心配です。','仕事で使いたいです。','持ち運びやすさです。'),('重さが心配','仕事で使いたい','持ち運びやすさ')),
    ('電子書籍を買うか迷っています。','まず価格を調べた。','趣味','喜び','weak','まず価格を調べた','少しうれしい',
     ('予算が気になります。','通勤で読みたいです。','値段です。'),('予算が気に','通勤で読みたい','値段'))]


@pytest.mark.parametrize('case', PURCHASES[2:])
@pytest.mark.parametrize('tier,count', [('free', 0), ('plus', 1), ('premium', 3)])
def test_more_checks_reopen(natural_questions, qdb, monkeypatch, consent, case, tier, count):
    _exercise(natural_questions, qdb, monkeypatch, consent, case, tier, count)


@pytest.mark.parametrize('count', range(4))
def test_follow_reflects_which_check_and_which_wish(count):
    endings = set()
    for m, a, _, mood, level, prep, feeling, replies, details in PURCHASES:
        scene = q.pending_experience(m, a)
        original = dict(emotions=[mood], emotion_details=[dict(type=mood, strength=level)])
        text = _weighing_response(scene, replies[:count], original)
        assert all(t in text for t in [scene.subject, prep, feeling, *details[:count]])
        assert all(t not in text for t in details[count:])
        assert text.count('伺いました') <= 1 and '買いました' not in text
        endings.add(text.rstrip('。').split('。')[-1])
    assert len(endings) >= 5


@pytest.mark.parametrize('case', PURCHASES)
def test_previous_and_current_prompts_bind_to_the_same_wish(case):
    m, a, *_, replies, terms = case
    scene = q.pending_experience(m, a)
    prefix = replies[:2]
    previous = ('pending_priority', terms[1] + 'とき、買うかどうかの決め手になりそうなのは何ですか？')
    assert q.schedule_prompt(scene, prefix, issued_prompt=previous[1]) == previous
    current = q.schedule_prompt(scene, prefix)
    assert terms[1] in current[1] and '一番大切にしたい' in current[1]
    assert q.schedule_prompt(scene, prefix, issued_prompt='別の人の希望ですか？') == current
    assert not q.schedule_prompt(scene, replies)


@pytest.mark.parametrize('action', ['姉が重さだけ確認した。', 'まず容量を調べる予定だ。', '素材だけは見なかった。', '在庫だけ見て買った。'])
def test_no_question_based_on_someone_elses_check_or_a_purchase(action):
    assert not q.pending_experience(PURCHASES[2][0], action)
