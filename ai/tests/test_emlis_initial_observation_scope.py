"""Keep a first reply within the writer's actual events, feelings and wishes."""
from types import SimpleNamespace
import json

import pytest

from cocolon_meaning_experience_engine.initial_observation_scope import receive_initial_scope
from cocolon_meaning_experience_engine.observation_voice import respectful_observation
from test_emlis_combined_answer_reception import _replay
from test_emlis_concern_and_decision_follow import _input
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_q2_application import run


@pytest.mark.parametrize('tier,memo,action,label,strength,draft,expected,excluded', [
    ('free', '明日は音楽室を利用できないと昨夜知らされて、私は悲しかった。', '', '悲しみ', 'medium',
     '音楽室を利用できないと聞かれて悲しかったのですね。楽しみにしていた時間が失われたのですね。',
     ('昨夜', '明日は音楽室を利用できない', '悲しかった'), ('失われ', '楽しみに', '聞かれて')),
    ('free', '今日は最後まで泳げなかった。前回より悔しかった。', '息継ぎだけ練習した。', '悲しみ', 'medium',
     '前回より悔しかったのですね。息継ぎを練習したことは、成長の証拠です。',
     ('最後まで泳げな', '前回より悔しかった', '息継ぎだけ練習した'), ('成長', '証拠')),
    ('free', '今朝は最後まで走れなかった。昨日より悔しかった。', '', '悲しみ', 'medium',
     '最後まで走れて、昨日より嬉しかったのですね。',
     ('最後まで走れなかった', '昨日より悔しかった'), ('走れて', '嬉しかった')),
    ('free', '手紙を受け取ったときは嬉しかった。今は読み返すと少し寂しい。', '', '悲しみ', 'weak',
     '手紙を受け取ったときは寂しかったのですね。今は嬉しいのですね。',
     ('受け取ったときは嬉し', '今は読み返すと少し寂しい'), ('今は嬉し', 'ときは寂し')),
    ('free', 'その日は参加できなくて残念だったけど、今度は自分で選びたい。', '', '悲しみ', 'medium',
     '今度は自分で選ぶことにしたのですね。前向きな決断ですね。',
     ('参加できなくて残念だった', '今度は自分で選びたい'), ('ことにした', '前向き', '決断')),
    ('plus', '案内を頼まれてその場で断った。', '帰りに本を買った。', '不安', 'medium',
     '読書の時間を優先したかったから断ったのですね。',
     ('案内を頼まれて', 'その場で断った', '不安'), ('読書', '優先')),
])
def test_saved_first_observation_keeps_what_the_author_said(
        natural_questions, qdb, monkeypatch, tier, memo, action, label, strength, draft, expected, excluded):
    user, parent = _input(natural_questions, qdb, tier, memo, action, ['生活'], label, strength)
    calls = []
    owner = _replay(monkeypatch, draft, calls)
    dto = run(owner.start(user, parent))
    assert dto['state'] == 'COMPLETED'
    text = dto['current_observation']['text']
    assert all(part in text for part in expected)
    assert not any(part in text for part in excluded)
    assert run(owner.get(user, parent))['current_observation'] == dto['current_observation']
    saved = run(owner.store.read(user, input_id=parent))
    assert saved['original']['memo'] == memo
    assert saved['original']['memo_action'] == action
    assert len(calls) == 1


@pytest.mark.parametrize('memo,action,draft', [
    ('今日は最後まで泳げなかった。前回より悔しかった。', '息継ぎだけ練習した。', '前回より悔しかったんですね。'),
    ('今日は最後まで泳げなかった。前回より悔しかった。', '前向きになりたくて練習した。', '前向きになりたかったのですね。'),
    ('妹が遊びに来たときは嬉しかった。今は思い出すと少し寂しい。', '', '成長の証拠ですね。'),
    ('その日は行けなくて残念だったけど、次は選びたいと思う。', '', '決断されたのですね。'),
    ('「その日は行けなくて残念だったけど、次は自分で選びたい」', '', '決断されたのですね。'),
    ('明日は工房を使えないと今朝聞かされて、私は悲しかった。', '', 'いつかまた使えますように。'),
])
def test_faithful_or_qualified_sources_are_not_rewritten(memo, action, draft):
    assert receive_initial_scope(dict(memo=memo, memo_action=action, emotions=['悲しみ']), draft) is None


@pytest.mark.parametrize('field', [
    'past_user_records', 'current_answers', 'interpretation_corrections', 'user_frame_feedback',
])
def test_initial_reading_does_not_replace_a_reply_with_more_evidence(field):
    current = dict(memo='その日は参加できなくて残念だったけど、今度は自分で選びたい。',
                   memo_action='', emotions=['悲しみ'])
    request = SimpleNamespace(material_json=json.dumps({'current': current, field: [{}]}))
    reply = '前向きな決断ですね。'
    assert respectful_observation(reply, request, initial=True) == reply
