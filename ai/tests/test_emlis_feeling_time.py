"""An initial contrast and a later answer must retain their own feeling and degree."""
import pytest

from cocolon_meaning_experience_engine.initial_observation_scope import receive_initial_scope
from test_emlis_combined_answer_reception import _replay
from test_emlis_concern_and_decision_follow import _input
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_q2_application import answer, run


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_time_specific_reception_and_reread(natural_questions, qdb, monkeypatch, tier):
    for memo, action, label, strength, proposed, expected, absent in [
        ('町を離れたときは寂しかった。今は思い出すと嬉しい。', '', '喜び', 'strong',
         '町を離れたときは嬉しかったのですね。今は寂しいですね。',
         ('町を離れたときは寂しかった', '今は思い出すと、とても嬉しい'), ('今は寂しい',)),
        ('初めて舞台に立ったときは怖かった。今は舞台に立つと楽しい。', '', '喜び', 'strong',
         '舞台に立ったときは楽しかったのですね。今は怖さが強いのですね。',
         ('初めて舞台に立ったときは怖かった', '今は舞台に立つと、とても楽しい'), ('怖さが強い',)),
        ('卒業したときは寂しかった。今は写真を見ると少し嬉しい。', '帰りに本を買った。', '喜び', 'weak',
         '卒業したときは嬉しかったのですね。今は写真を見るととても寂しいのですね。',
         ('卒業したときは寂しかった', '今は写真を見ると少し嬉しい'), ('とても',)),
        ('前は一人で歩くのが怖かった。今は一人で歩くのが楽しい。', '', '喜び', 'medium',
         '前は一人で歩くのが楽しくて、今は怖いのですね。',
         ('一人で歩くのが、前は怖かった', '今は楽しい'), ('今は怖い',)),
        ('海岸で写真を撮ったときは嬉しかった。今はその写真を見ると少し寂しい。', '', '悲しみ', 'weak',
         'あの頃は寂しく、今はもう寂しくないのですね。',
         ('撮ったときは嬉しかった', '今はその写真を見ると少し寂しい'), ('寂しくない',)),
        ('手紙を受け取ったときは嬉しかった。今は読み返すと少し寂しい。', '', '悲しみ', 'weak',
         '今はとても寂しいのですね。手紙を受け取っても嬉しくなかったのですね。',
         ('受け取ったときは嬉しかった', '今は読み返すと少し寂しい'), ('とても', '嬉しくなかった')),
    ]:
        user, parent = _input(natural_questions, qdb, tier, memo, action, ['生活'], label, strength)
        calls = []
        owner = _replay(monkeypatch, proposed, calls)
        completed = run(owner.start(user, parent))
        assert completed['state'] == 'COMPLETED'
        observed = completed['current_observation']['text']
        assert all(word in observed for word in expected), observed
        assert not any(word in observed for word in absent), observed
        assert run(owner.get(user, parent)) == completed and len(calls) == 1
        source = run(owner.store.read(user, input_id=parent))['original']
        assert (source['memo'], source['memo_action']) == (memo, action)


@pytest.mark.parametrize('tier', ['plus', 'premium'])
def test_answer_does_not_change_the_feeling_or_its_time(natural_questions, qdb, monkeypatch, tier):
    for written, proposed, expected in [
        ('今は少し寂しいです。', '今は少し嬉しいのですね。', '今は少し寂しい'),
        ('今は少し寂しいです。', '当時の悲しみが、寂しさに変わったんですね。', '今は少し寂しい'),
        ('今は少し寂しいです。', '今は少し寂しいのですね。誘われたことが切実な願いを呼び覚ましたんですね。', '今は少し寂しい'),
        ('その時はとても怖かったです。', 'そのとき、とても楽しそうだったのですね。', 'とても怖かった'),
        ('今は少し怖いです。', '今は怖くありませんね。', '今は少し怖い'),
        ('今は寂しくないです。', 'いまも寂しさが続いているのですね。', '今は寂しくない'),
        ('その時は少し怖かったです。', '少し怖いのですね。', '少し怖かった'),
        ('今は少し寂しいです。', '今は少し寂しいのですね。', None),
        ('その時はとても怖かったです。', 'そのときは悲しかったのですね。とても怖かったことも伝わってきました。', None),
    ]:
        user, parent, _, _ = natural_questions(tier=tier, memo='陶芸体験に誘われたのに、悲しかった。')
        calls = []
        owner = _replay(monkeypatch, proposed, calls)
        opened = run(owner.start(user, parent))
        assert opened['pending_question'] and not opened['current_observation'] and not calls
        completed = run(answer(owner, user, opened, written))
        assert completed['state'] == 'COMPLETED'
        observed = completed['current_observation']['text']
        if expected:
            assert expected in observed and ('悲しかった' in observed or '悲しくて' in observed), observed
            assert proposed not in observed
        else:
            assert observed == proposed
        assert [e['text'] for e in completed['timeline'] if e['kind'] == 'ANSWER'] == [written]
        assert run(owner.get(user, parent)) == completed and len(calls) == 1


def test_explicit_topics_reported_speech_and_faithful_candidates():
    memo = '引っ越したときは寂しかった。今は思い出すと嬉しい。'
    record = dict(memo=memo, emotions=['喜び'], memo_action='')
    for faithful in ('今はうれしいのですね。引っ越したときは寂しかったのですね。',
                     '今は思い出すとうれしいですね。', 'そのときはさびしかったのですね。'):
        assert receive_initial_scope(record, faithful) is None
    for written in ('姉が' + memo, '「' + memo + '」と友達が言った。', 'もし' + memo,
                    memo.replace('嬉しい。', '嬉しいかもしれない。')):
        assert receive_initial_scope(dict(record, memo=written), '今は寂しいのですね。') is None
    assert receive_initial_scope(dict(record, memo_action='あの頃を思い出したくて写真を開いた。'),
                                 '今は寂しいのですね。') is None


def test_within_sentence_and_still_now_do_not_swap_past_and_current():
    record = dict(memo='言葉をかけてもらったときは嬉しかった。今は思い出すと少し寂しい。',
                  emotions=['悲しみ'], memo_action='')
    for draft in ('今でもうれしいのですね。', '言葉をかけてもらったときは寂しくて、今は少し寂しいのですね。'):
        repaired = receive_initial_scope(record, draft)
        assert '言葉をかけてもらったときは嬉しかった' in repaired
        assert '今は思い出すと少し寂しい' in repaired
    for draft in ('今は妹さんが嬉しいのですね。', '今はもううれしいわけではないのですね。',
                  'そのときは嬉しくて、今は少し寂しいのですね。'):
        assert receive_initial_scope(record, draft) is None


def test_two_reactions_do_not_specify_a_priority_or_a_reason():
    record = dict(memo='村を出たときは寂しかった。今は思い出すと嬉しい。', memo_action='',
                  emotions=['喜び'], emotion_details=[dict(type='喜び', strength='strong')])
    for addition in ('この対比が一番大切にされているのですね。',
                     'その頃のことをどう捉え直したかが伝わります。',
                     '寂しさの中に喜びを見出しているのですね。',
                     '寂しかったからこそ、今は嬉しいのですね。'):
        draft = '今は思い出すと、とても嬉しいのですね。' + addition
        result = receive_initial_scope(record, draft)
        assert addition not in result and '村を出たときは寂しかった' in result
        assert '今は思い出すと、とても嬉しい' in result
    assert 'とても嬉しい' in receive_initial_scope(record, '今は思い出すと嬉しいのですね。')
    assert receive_initial_scope(record, '今は思い出すと、とても嬉しいのですね。') is None
    assert receive_initial_scope(record, '「一番大切」という言葉ですね。') is None


def test_nominal_fragment_does_not_fall_back_to_quoting_the_whole_record():
    memo = '便りをもらったときは嬉しかった。今は読み返すと少し寂しい。'
    record = dict(memo=memo, emotions=['悲しみ'], memo_action='')
    for draft in ('便りをもらった時の嬉しさと、今は読み返して感じる少しの寂しさ。その気持ちの変化を、Emlis は確かに受け止めています。',
                  f'「{memo}」と書いてくださったのですね。'):
        result = receive_initial_scope(record, draft)
        assert 'もらったときは嬉しかった' in result and '今は読み返すと少し寂しい' in result
        assert memo not in result and 'と書いて' not in result


def test_only_current_joy_can_keep_its_selected_degree_in_a_time_contrast():
    from cocolon_meaning_experience_engine.diary_attribution import _intensity
    from cocolon_meaning_experience_engine.initial_observation_scope import _matches_current_joy

    record = dict(memo='駅を離れたときは寂しかった。今は思い出すと嬉しい。', memo_action='',
                  emotions=['喜び'], emotion_details=[dict(type='喜び', strength='strong')])
    response = receive_initial_scope(record, '今は寂しいんですね。')
    assert _matches_current_joy(record, response) and not _intensity(record, response)
    assert not _matches_current_joy(record, response.replace('とても嬉しい', '嬉しい'))
    assert not _matches_current_joy(record, response.replace('寂しかった', 'とても寂しかった'))
    assert not _matches_current_joy(record, response + '一番大切な駅なのですね。')
    for change in [dict(memo='姉が' + record['memo']), dict(memo='「' + record['memo'] + '」'),
                   dict(memo=record['memo'].replace('嬉しい', '少し嬉しい')),
                   dict(memo_action='あの日のことを思い出したくて写真を見た。'),
                   dict(emotion_details=[dict(type='喜び', strength='medium')]),
                   dict(emotion_details=[dict(type='喜び', strength='weak')])]:
        assert not _matches_current_joy(dict(record, **change), response)
