"""Separate uncredited speech, a trip to the shops, and the writer's choices."""
import pytest

from cocolon_meaning_experience_engine.emlis_question import completed_reply
from cocolon_meaning_experience_engine.observation_action_context import receive_action_context
from test_emlis_combined_answer_reception import _replay
from test_emlis_concern_and_decision_follow import _input
from test_emlis_natural_question_application import _question_only, natural_questions, qdb
from test_emlis_q2_application import answer, run
from test_emlis_question_wording import bind, choose


BIKE = '来週から自転車で会社に行くことにした。'
REST = '今夜は寝る前にスマホを見るのを控えることにした。'
VOICES = '『妹：土曜日がいい。兄：日曜の午後なら行ける。駅前で待ち合わせよう。お昼はどうする？』'
MEET = '妹と兄から家族旅行について相談された。私は妹に意見を伝えた。私は兄に提案をした。'
EDITS = ('私は受付を引き受けると決めた。私は案内を断ると決めた。'
         '受付の判断を「引き受ける」から「断る」に訂正した。案内の判断を「断る」から「引き受ける」に訂正した。'
         '帰りに本屋に寄った。'
         '受付の判断を再訂正し、午後が空いたので引き受けることにした。案内の判断を再訂正し、時間がないので保留にすることにした。')
FEST = '私は同僚に文化祭について相談した。'


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo,action,labels,raw,expected', [
    (VOICES, MEET, ('生活', '悲しみ', 'medium'), 'あなたが駅前で会う約束をしたのではないでしょうか。',
     ('妹さんは「土曜日がいい」', 'お兄さんは「日曜の午後なら行ける」', '「駅前で待ち合わせよう」という言葉',
      '「お昼はどうする」という問いかけ', '妹さんに意見を伝え、お兄さんに提案', 'ご自身の悲しみ')),
    (EDITS, FEST, ('仕事', '不安', 'strong'), '責任感からどちらも引き受けたのですね。',
     ('受付は「引き受ける」、案内は「断る」', '受付は「断る」、案内は「引き受ける」', '帰りに本屋に寄ったこと',
      '受付は午後が空いたので「引き受ける」', '案内は時間がないので「保留にする」', '今の強い不安')),
])
def test_saved_source_order(tier, memo, action, labels, raw, expected, natural_questions, qdb, monkeypatch):
    category, label, degree = labels
    user, key = _input(natural_questions, qdb, tier, memo, action, [category], label, degree)
    owner = _replay(monkeypatch, raw, [])
    dto = run(owner.start(user, key))
    assert dto['state'] == 'COMPLETED' and not dto['issued_count'] and not dto['can_continue']
    assert dto == run(owner.get(user, key))
    text = dto['current_observation']['text']
    positions = [text.index(fragment) for fragment in expected]
    assert positions == sorted(positions)
    assert all(w not in text for w in ('責任感', '約束をした', 'でしょうか', '？', 'ご自身は「', 'お兄さんは「駅前'))
    saved = run(owner.store.read(user, input_id=key))['original']
    assert (saved['memo'], saved['memo_action']) == (memo, action)


def test_an_unknown_or_conflicting_change_is_not_an_errand():
    for line in ('兄が本屋に寄った', '本屋に寄ろうと思った', '受付をやめた', '私は案内を断ることにした'):
        fields = dict(memo=EDITS.replace('帰りに本屋に寄った', line), memo_action=FEST,
                      emotions=['不安'], emotion_details=[dict(type='不安', strength='strong')])
        assert receive_action_context(fields, '両方を断ったのですね。', []) is None


def test_missing_speaker_inside_dialogue_does_not_inherit_a_name():
    for label, expected in [('', 'あり、「お昼はどうする」'), ('妹：', '妹さんから「お昼はどうする」')]:
        fields = dict(memo=f'『兄：午後がいい。{label}お昼はどうする？妹：お弁当にしよう』', memo_action=MEET,
                      emotions=['不安'], emotion_details=[dict(type='不安', strength='weak')])
        text = receive_action_context(fields, '駅前で食べたのですね。', [])
        assert expected in text and 'という問いかけ' in text and '妹さんから「お弁当にしよう」' in text
        assert 'お兄さんから「お昼' not in text and 'ご自身から「お昼' not in text and '？' not in text


@pytest.mark.parametrize('memo', [REST, '今夜は寝る前に携帯を見るのをやめることにしました。', '仕事の後はSNSを見るのを控えると決めた。'])
def test_planned_change_is_not_already_done(memo):
    for tier in ('Q3_PLUS', 'Q3_PREMIUM'):
        thread, plan, q = choose(memo, tier=tier, categories=['生活'])
        assert 'のは、どんな理由からですか？' in q.prompt_private
        bind(thread, plan, q)
    for other in ('母が' + memo, memo + 'よく眠りたいからです。', memo + 'やっぱりやめた。'):
        assert not completed_reply(other, '')


@pytest.mark.parametrize('tier,limit', [('free', 0), ('plus', 1), ('premium', 3)])
@pytest.mark.parametrize('memo,label,answers,focus', [
    (BIKE, '喜び', ['満員電車を避けたいからです。', '雨の日はバスで通勤します。', '安全を大切にしています。'],
     ['満員電車を避けたい', '雨の日はバスで通勤する', '安全に通えること']),
    (REST, '不安', ['ゆっくり眠りたかったからです。', '休みの前日は音楽を聴きます。', '自分の時間を大切にしています。'],
     ['ゆっくり眠りたかった', '休みの前日は音楽を聴く', 'ご自身の時間を心地よく']),
])
def test_follow_changes_only_after_the_relevant_answers(tier, limit, memo, label, answers, focus,
                                                       natural_questions, qdb, monkeypatch):
    user, key = _input(natural_questions, qdb, tier, memo, '', ['生活'], label, 'strong' if memo == BIKE else 'weak')
    owner = _replay(monkeypatch, '自転車で通ったらよく眠れたのですね。', [])
    dto = run(owner.start(user, key))
    for i, words in enumerate(answers[:limit]):
        _question_only(dto)
        assert ['理由から', 'どんなとき', '何を大切に'][i] in dto['pending_question']['text']
        dto = run(answer(owner, user, dto, words, f'answer-{i}'))
        if i + 1 < limit:
            assert dto['can_continue'] and not dto['current_observation']
            dto = run(owner.action(user, dto['thread_id'], action='continue', expected_revision=dto['revision'],
                                   idempotency_key=f'continue-{i}'))
    assert dto['state'] == 'COMPLETED' and dto['issued_count'] == limit and not dto['can_continue']
    assert dto == run(owner.get(user, key))
    text = dto['current_observation']['text']
    assert memo[:-1] in text and 'Emlis' in text
    assert not any(phrase in text for phrase in ('自転車で通った', 'よく眠れた', '？'))
    for i, phrase in enumerate(focus, 1):
        assert (phrase in text) == (i <= limit)


@pytest.mark.parametrize('strength,words', [('weak', '少しうれしい'), ('medium', '今の喜び'), ('strong', '今の大きな喜び')])
def test_free_commute_acknowledges_degree_without_repeating_transport(strength, words, natural_questions, qdb, monkeypatch):
    user, key = _input(natural_questions, qdb, 'free', BIKE, '', ['生活'], '喜び', strength)
    owner = _replay(monkeypatch, '自転車に乗って元気になれたのですね。', [])
    dto = run(owner.start(user, key))
    assert dto == run(owner.get(user, key)) and dto['state'] == 'COMPLETED'
    text = dto['current_observation']['text']
    assert words in text and 'Emlis' in text and text.count('自転車') == 1
    assert '元気' not in text and '通勤のお話' not in text and text.count('。') == 2
    assert ('大きな喜び' in text) == (strength == 'strong')
