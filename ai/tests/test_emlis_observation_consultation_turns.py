"""A person seeking help in one part of a conversation can be listening in another."""
import json

import pytest

from cocolon_meaning_experience_engine.observation_action_context import receive_action_context
from test_emlis_combined_answer_reception import _replay
from test_emlis_concern_and_decision_follow import _input
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import insert_past
from test_emlis_q2_application import run


DRAFT = 'お二人とも話を聞いてほしかったのですね。お互いに相談できて、少し不安も和らいだようですね。'
WISH = '友人は「ただ話を聞いてほしい」と言った。私は一緒に解決策を考えてほしかった。'
ACTION = '友人から新居について相談された。私は黙って話を聞いた。その後、私が友人に帰省について相談した。友人は具体的な提案をした。'
MEMO = '私はただ話を聞いてほしかった。妹は「一緒に解決策を考えてほしい」と言った。'
NOW = '私が妹に旅行について相談した。妹は話を聞いた。その後、妹から家計について相談された。私は具体的な提案をした。'
PAST = '妹から家計について相談された。私は口を挟まずに話を聞いた。今度は私が妹に旅行について相談した。妹は助言をした。'
THEN = '妹は「話を聞いてほしい」と言った。私は助言をしてほしかった。'


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_speakers_wishes_and_actions_on_both_sides(tier, natural_questions, qdb, monkeypatch):
    for memo, action, category, mood, degree, ordered in [
        (WISH, ACTION, '人間関係', '不安', 'strong',
         ['ご友人から新居', '「ただ話を聞いてほしい」と言われ', '黙って話を聞いた', 'その後、ご自身が帰省',
          'ご友人が具体的な提案をした', '一緒に解決策を考えてほしかったというご自身の思い', '強い不安']),
        ('私は「意見を聞かせてほしい」と伝えた。姉は「アドバイスはいらない。ただ話を聞いてほしい」と言った。',
         '私は姉に資格の勉強について相談した。姉は助言をした。その後、姉から通勤について相談された。私は最後まで話を聞いた。',
         '生活', '喜び', 'medium',
         ['ご自身が資格の勉強', '「意見を聞かせてほしい」と伝え', 'お姉さんが助言をした', 'その後、お姉さんから通勤',
          '「アドバイスはいらない。ただ話を聞いてほしい」と言われ', '最後まで話を聞いた', '喜び']),
        ('私は、後輩が話を聞いてほしいのかなと思った。私は自分の考えを聞いてほしかった。',
         '後輩から当番について相談された。私はまず話を聞くことにした。今度は私が後輩に研修について相談した。後輩は最後まで話を聞いた。',
         '仕事', '悲しみ', 'weak',
         ['後輩から当番', '「話を聞いてほしいのかな」と思い', 'まず話を聞くことにした', 'ご自身が研修',
          '後輩が最後まで話を聞いた', 'ご自身の考えを聞いてほしかった', '少し悲しい']),
    ]:
        user, key = _input(natural_questions, qdb, tier, memo, action, [category], mood, degree)
        calls = []
        owner = _replay(monkeypatch, DRAFT, calls)
        result = run(owner.start(user, key))
        assert result['state'] == 'COMPLETED'
        text = result['current_observation']['text']
        offsets = [text.find(word) for word in ordered]
        assert min(offsets) >= 0 and offsets == sorted(offsets), text
        assert 'Emlis' in text and not any(word in text for word in ('お二人とも', '和らいだ', 'まず話を聞いた'))
        assert run(owner.get(user, key)) == result and len(calls) == 1
        original = run(owner.store.read(user, input_id=key))['original']
        assert (original['memo'], original['memo_action']) == (memo, action)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_matching_topics_not_positions_control_previous_action(tier, natural_questions, qdb, monkeypatch):
    user, key = _input(natural_questions, qdb, tier, MEMO, NOW, ['生活'], '不安', 'medium')
    row = insert_past(qdb, user, THEN)
    assert 'code' not in qdb.query(
        "update public.emotions set category=array['生活'],memo_action=$2,emotions=array['不安'],emotion_details=$3 where id=$1",
        [row, PAST, json.dumps([dict(type='不安', strength='weak')])])
    calls = []
    owner = _replay(monkeypatch, DRAFT, calls)
    result = run(owner.start(user, key))
    text = result['current_observation']['text']
    assert ('以前、妹さんから家計について相談を受けたときは、口を挟まずに話を聞いた' in text) == (tier != 'free')
    assert 'ご自身が旅行について相談したとき、妹さんが話を聞いた' in text
    assert '妹さんから家計について相談を受け、「一緒に解決策を考えてほしい」と言われ、具体的な提案をした' in text
    assert 'ただ話を聞いてほしかったというご自身の思い' in text
    assert all(part not in text for part in ('助言をしてほし', '少し不安', '和らいだ'))
    assert len(calls[0]['records']) == (1 if tier == 'free' else 2)
    assert run(owner.get(user, key)) == result and len(calls) == 1


def _record(memo=WISH, action=ACTION, date='2026-12-20T08:30:00Z'):
    return dict(memo=memo, memo_action=action, created_at=date, category=['生活'],
                emotions=['不安'], emotion_details=[dict(type='不安', strength='medium')])


def test_unstated_responses_and_times_are_not_supplied():
    words = '僕は「意見を聞かせてほしい」と伝えました。兄が「とても不安だ」と言いました。'
    action = '兄が僕に介護の相談をしました。僕は兄に仕事のことで相談しました。'
    text = receive_action_context(_record(words, action), DRAFT, [])
    assert 'お兄さんから介護について相談を受け、「とても不安だ」と言われた' in text
    assert 'ご自身がお兄さんに仕事について相談し、「意見を聞かせてほしい」と伝えた' in text
    assert all(word not in text for word in ('その後', '話を聞いた', '強い不安', '助言をした'))
    assert receive_action_context(_record(words, action), text, []) is None
    joined = ACTION.replace('相談された。', '相談され、').replace('相談した。', '相談して、')
    assert receive_action_context(_record(action=joined), DRAFT, []) == receive_action_context(_record(), DRAFT, [])


def test_ambiguous_or_unrelated_statements_do_not_force_a_switch():
    for record in [
        _record(WISH.replace('友人は', '同僚は')), _record(WISH.replace('言った', '言っていない')),
        _record(WISH.replace('私は', '友人は')), _record(WISH + 'というのは誤解です。'),
        _record(WISH.replace('私は', '')), _record(action=ACTION.replace('私は', '姉は')),
        _record(action=ACTION.replace('友人に', '母に')), _record(action=ACTION.replace('友人は', '私は')),
        _record(action=ACTION.replace('帰省について相談した', '帰省について相談したい')),
        _record(action=ACTION.replace('私が友人に', '友人から').replace('相談した', '相談された')),
        _record(action=ACTION + '後で話し直した。'), _record(action=ACTION.replace('相談された', '相談されたら')),
        dict(_record(), emotions=['自己理解']), dict(_record(), emotion_details=[]),
    ]:
        assert receive_action_context(record, DRAFT, []) is None, record
    record = _record(MEMO, NOW)
    prior = _record(THEN, PAST, '2026-12-19T08:30:00Z')
    baseline = receive_action_context(record, DRAFT, [])
    for past in [
        dict(original=prior, answers=[{}]), dict(original=prior, interpretation_corrections=[{}]),
        dict(original=prior, user_frame_feedback=[{}]), dict(original=dict(prior, category=['仕事'])),
        dict(original=dict(prior, memo_action=PAST.replace('家計', '仮題').replace('旅行', '家計').replace('仮題', '旅行'))),
        dict(original=dict(prior, memo_action=PAST.replace('家計', '家事'))),
        dict(original=dict(prior, memo_action=PAST.replace('妹', '母'), memo=THEN.replace('妹', '母'))),
        dict(original=dict(prior, created_at=record['created_at'])),
    ]:
        assert receive_action_context(record, DRAFT, [past]) == baseline


def test_one_turn_per_field_needs_both_the_switch_and_the_right_speaker():
    first = '友人から新居について相談された。友人は「ただ話を聞いてほしい」と言った。私は黙って話を聞いた。'
    second = 'その後、私が友人に帰省について相談した。私は一緒に解決策を考えてほしかった。友人は具体的な提案をした。'
    assert receive_action_context(_record(first, second), DRAFT, []) == receive_action_context(_record(), DRAFT, [])
    assert receive_action_context(_record(first, second.removeprefix('その後、')), DRAFT, []) is None
    wrong = first.replace('友人は「ただ話を聞いてほしい」と言った', '私は一緒に解決策を考えてほしかった')
    also_wrong = second.replace('私は一緒に解決策を考えてほしかった', '友人は「ただ話を聞いてほしい」と言った')
    assert receive_action_context(_record(wrong, also_wrong), DRAFT, []) is None


THREE = ('弟から進学について相談された。私は黙って話を聞いた。その後、私が弟に部屋探しについて相談した。'
         '弟は助言をした。最後に、弟からアルバイトについて相談された。私は考えを伝えた。')
THREE_NOTES = ('進学の相談で、弟は「話を聞いてほしい」と言った。部屋探しの相談で、私は助言をしてほしかった。'
               'アルバイトの相談で、弟は「意見を聞かせてほしい」と言った。')
FOUR = ('友人から通学について相談された。私はまず話を聞くことにした。次に、私が友人に試験について相談した。'
        '友人は意見を伝えた。その後、友人から通学について相談された。私はアドバイスをした。'
        '最後に、私が友人に試験について相談した。友人は最後まで話を聞いた。')
FOUR_NOTES = ('一度目は、私は友人が話を聞いてほしいのかなと思った。二度目は、私は一緒に解決策を考えてほしかった。'
              '三度目は、友人は「アドバイスがほしい」と言った。四度目は、私は「話を聞いてほしい」と伝えた。')


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_more_than_one_switch_and_partial_contact_reasons(tier, natural_questions, qdb, monkeypatch):
    for memo, action, category, emotion, degree, expected in [
        (THREE_NOTES, THREE, '人間関係', '不安', 'strong',
         ['弟さんから進学について「話を聞いてほしい」', '黙って話を聞いた', 'ご自身が弟さんに部屋探しについて',
          '助言をしてほしいという思い', '弟さんが助言をした', '弟さんからアルバイトについて「意見を聞かせてほしい」',
          '考えを伝えた', '強い不安']),
        ('当直の相談で、私はただ話を聞いてほしかった。講習の相談で、私は「意見を聞かせてほしい」と伝えた。'
         '担当の相談で、先輩は「助言はいらない。ただ話を聞いてほしい」と言った。',
         '私は先輩に講習について相談した。先輩は助言をした。次に、先輩から担当について相談された。'
         '私は話を最後まで聞いた。最後に、私が先輩に当直について相談した。先輩は具体的な提案をした。',
         '仕事', '悲しみ', 'weak',
         ['ご自身が講習について「意見を聞かせてほしい」', '先輩が助言をした', '先輩から担当について',
          '「助言はいらない。ただ話を聞いてほしい」', '話を最後まで聞いた', 'ご自身が先輩に当直について',
          'ただ話を聞いてほしいという思い', '先輩が具体的な提案をした', '少し悲しい']),
        (FOUR_NOTES, FOUR, '生活', '喜び', 'medium',
         ['ご友人から通学について', '「話を聞いてほしいのかな」と思い', 'まず話を聞くことにした',
          'ご自身がご友人に試験について', '一緒に解決策を考えてほしいという思い', 'ご友人が意見を伝えた',
          'ご友人から通学について「アドバイスがほしい」', 'アドバイスをした', 'ご自身が試験について「話を聞いてほしい」',
          'ご友人が最後まで話を聞いた', '喜び']),
        ('三度目は集合場所を伝えたかった。最初は電車の時間を確認したかった。', '夕方、叔母に三度電話した。',
         '生活', '不安', 'medium', ['夕方、叔母さんに三度電話した', '最初は電車の時間を確認したくて', '三度目は集合場所を伝えたかった', '不安']),
    ]:
        user, key = _input(natural_questions, qdb, tier, memo, action, [category], emotion, degree)
        calls = []
        draft = '二度目にも連絡して、相手の願いをかなえた優しい方ですね。何度も連絡することへの不安も和らいだのですね。'
        owner = _replay(monkeypatch, draft, calls)
        dto = run(owner.start(user, key))
        assert dto['state'] == 'COMPLETED'
        text = dto['current_observation']['text']
        offsets = [text.find(part) for part in expected]
        assert min(offsets) >= 0 and offsets == sorted(offsets), text
        assert 'Emlis' in text and all(s not in text for s in ('優しい', '願いをかなえ', '何度も連絡', '和らいだ'))
        if '電話' in action:
            assert '二度目' not in text and '伝えました' not in text
        assert run(owner.get(user, key)) == dto and len(calls) == 1
        original = run(owner.store.read(user, input_id=key))['original']
        assert (original['memo'], original['memo_action']) == (memo, action)


def test_ambiguous_roles_do_not_acquire_a_position_by_elimination():
    # Two mentions of the identical topic and speaker require a real index.
    for memo, action in [
        (FOUR_NOTES.replace('三度目は、', '通学の相談で、'), FOUR),
        (FOUR_NOTES.replace('三度目は、', ''), FOUR),
        (FOUR_NOTES.replace('三度目', '一度目'), FOUR),
        (FOUR_NOTES.replace('三度目', '五度目'), FOUR),
        (FOUR_NOTES.replace('四度目', '三度目'), FOUR),
        (FOUR_NOTES, FOUR.replace('次に、', '')),
        (FOUR_NOTES, FOUR.replace('次に、', '最後に、')),
        (THREE_NOTES, THREE.replace('弟は助言', '私は助言')),
        (THREE_NOTES, THREE.replace('弟からアルバイト', '兄からアルバイト')),
        (THREE_NOTES.replace('弟は「意見', '兄は「意見'), THREE),
        (THREE_NOTES.replace('部屋探し', '住居'), THREE),
        (THREE_NOTES, THREE.replace('助言をした', '助言をしたかった')),
        (THREE_NOTES + 'というのは勘違い。', THREE),
    ]:
        assert receive_action_context(_record(memo, action), DRAFT, []) is None
    only_one = receive_action_context(_record('最後は、私は「話を聞いてほしい」と言った。', FOUR), DRAFT, [])
    assert only_one.count('「話を聞いてほしい」') == 1 and '最後に、ご自身が試験について「話を聞いてほしい」' in only_one


def test_only_explicit_positions_and_correct_units_supply_purposes():
    action = '私は朝、同僚にメールを４通送りました。'
    memo = '４通目は地図を送りたかったからです。２通目は場所を確かめたかったからです。'
    text = receive_action_context(_record(memo, action), DRAFT, [])
    assert '朝、同僚にメールを４通送った' in text and '２通目は場所を確かめたくて、４通目は地図を送りたかった' in text
    assert '１通目' not in text and '３通目' not in text
    later = _record('十回目は集合時間を知らせたかった。', '午後、友達に電話を１２回かけました。')
    assert '十回目は集合時間を知らせたかった' in receive_action_context(later, DRAFT, [])
    for note, event in [
        (memo.replace('２通目', '４通目'), action), (memo.replace('２通目', '５通目'), action),
        (memo.replace('４通目', '４回目'), action), (memo.replace('２通目', '友人'), action),
        (memo, action.replace('私は', '弟は')), (memo, action.replace('４通', '２通')),
        (memo, action.replace('送りました', '送りませんでした')), (memo, '朝、同僚に４通電話しました。'),
        (memo, '朝、同僚に４通メールを送ることにした。'), (memo + '次の予定は未定。', action),
    ]:
        assert receive_action_context(_record(note, event), DRAFT, []) is None


HANDOVER = ('先輩から引き継ぎについて相談された。私は最後まで話を聞いた。'
            'その後、後輩から同じ件で相談された。私は具体的な提案をした。')
HANDOVER_NOTES = '後輩は「一緒に解決策を考えてほしい」と言った。先輩は「話を聞いてほしい」と言った。'
RETURN = ('同僚から研修について相談された。私は提案をした。次に私が同僚に日程について相談した。'
          '同僚は考えを伝えた。研修の話に戻り、私は最後まで話を聞いた。')
RETURN_NOTES = '研修の話に戻ったとき、「まず話を聞いてほしい」と言われた。日程の相談で、私は助言をしてほしかった。'
PARENTS = ('父から家電について相談された。私は黙って話を聞いた。次に母から家電について相談された。'
           '私は助言をした。その後、私が母に食事について相談した。母は話を聞いた。家電の話に戻り、私は具体的な提案をした。')
NO_SPEAKER = '家電の話に戻ったとき、「一緒に考えてほしい」と言われた。'


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_same_topic_and_returns_are_not_a_new_consultation(tier, natural_questions, qdb, monkeypatch):
    for memo, action, category, emotion, degree, expected in [
        (HANDOVER_NOTES, HANDOVER, '仕事', '不安', 'strong',
         ['先輩から引き継ぎについて「話を聞いてほしい」', '最後まで話を聞いた',
          '後輩から引き継ぎについて「一緒に解決策を考えてほしい」', '具体的な提案をした', '強い不安']),
        ('私は、妹が助言を求めていないのかなと思った。兄は「意見を聞かせてほしい」と言った。',
         '妹から祖父の介護について相談された。私は口を挟まずに話を聞いた。次に、兄から祖父の介護について相談された。私は自分の考えを伝えた。',
         '人間関係', '悲しみ', 'weak',
         ['妹さんから祖父の介護について相談され、「助言を求めていないのかな」と思い', '口を挟まずに話を聞いた',
          'お兄さんから祖父の介護について「意見を聞かせてほしい」', 'ご自身の考えを伝えた', '少し悲しい']),
        (RETURN_NOTES, RETURN, '仕事', '喜び', 'medium',
         ['同僚から研修について相談され、提案をした', 'ご自身が同僚に日程について相談したときは、助言をしてほしいという思い',
          '同僚が考えを伝えた', '研修の話に戻ったとき、同僚から「まず話を聞いてほしい」と言われ', 'ご自身は最後まで話を聞いた', '喜び']),
        (NO_SPEAKER, PARENTS, '生活', '不安', 'medium',
         ['お父さんから家電について相談され、黙って話を聞いた', 'お母さんから家電について相談され、助言をした',
          'ご自身が食事について相談したとき、お母さんが話を聞いた', '家電の話に戻ったとき、「一緒に考えてほしい」と言われ',
          'ご自身は具体的な提案をした', '不安']),
    ]:
        user, key = _input(natural_questions, qdb, tier, memo, action, [category], emotion, degree)
        calls = []
        owner = _replay(monkeypatch, '最後にお父さんにもう一度相談され、希望がかなって安心できたのですね。', calls)
        result = run(owner.start(user, key))
        assert result['state'] == 'COMPLETED'
        text = result['current_observation']['text']
        offsets = [text.find(part) for part in expected]
        assert min(offsets) >= 0 and offsets == sorted(offsets), text
        assert text.count('相談') == action.count('相談')
        assert 'Emlis' in text and all(s not in text for s in ('希望がかな', '安心でき', 'もう一度', '回目', '度目'))
        assert run(owner.get(user, key)) == result and len(calls) == 1
        original = run(owner.store.read(user, input_id=key))['original']
        assert (original['memo'], original['memo_action']) == (memo, action)


def test_return_with_and_without_evidence_for_the_speaker():
    for person, label in [('父', 'お父さん'), ('母', 'お母さん')]:
        note = NO_SPEAKER.replace('、「', f'、{person}から「')
        action = PARENTS.replace('家電の話に', f'{person}と家電の話に')
        for memo, event in [(note, PARENTS), (NO_SPEAKER, action)]:
            text = receive_action_context(_record(memo, event), DRAFT, [])
            assert f'家電の話に戻ったとき、{label}から「一緒に考えてほしい」と言われ' in text
    anonymous = NO_SPEAKER.replace('言われた', '言った')
    text = receive_action_context(_record(anonymous, PARENTS), DRAFT, [])
    assert '家電の話に戻ったとき、「一緒に考えてほしい」という言葉があり' in text
    memo = RETURN_NOTES.replace('研修の話に戻ったとき', '最初の話に戻った際').replace('言われた', '頼まれた')
    action = RETURN.replace('研修の話に戻り、私は', '最初の話に戻った。')
    text = receive_action_context(_record(memo, action), DRAFT, [])
    assert '研修の話に戻ったとき、同僚から「まず話を聞いてほしい」と頼まれた' in text
    assert '「最後まで話を聞いた」とも書かれていました。' in text


def test_ambiguous_or_contradictory_speakers_are_not_resolved_by_position():
    for memo, action in [
        (HANDOVER_NOTES.replace('後輩は', '先輩は'), HANDOVER),
        (HANDOVER_NOTES.replace('後輩は', ''), HANDOVER),
        (HANDOVER_NOTES.replace('先輩は', '姉は'), HANDOVER),
        (HANDOVER_NOTES, HANDOVER.replace('引き継ぎについて', '同じ件で')),
        (HANDOVER_NOTES, '私が友人に通学について相談した。' + HANDOVER),
        (NO_SPEAKER.replace('、「', '、姉から「'), PARENTS),
        (NO_SPEAKER.replace('、「', '、母から「'), PARENTS.replace('家電の話に', '父と家電の話に')),
        (NO_SPEAKER.replace('言われた', '言われなかった'), PARENTS),
        (NO_SPEAKER.replace('家電', '進学'), PARENTS),
        (NO_SPEAKER.replace('家電の話に戻ったとき、「', '父は「').replace('言われた', '言った'), PARENTS),
        (NO_SPEAKER, PARENTS.replace('戻り、私は具体的な提案をした', '戻りたい')),
        (NO_SPEAKER, PARENTS.replace('戻り、私は', '戻り、妹は')),
        (NO_SPEAKER, PARENTS.replace('戻り、私は具体的な提案をした', '戻り、話を聞かなかった')),
    ]:
        assert receive_action_context(_record(memo, action), DRAFT, []) is None, (memo, action)


def test_two_people_consulting_together_remain_one_event():
    action = '先輩と後輩から引き継ぎについて相談された。私は先輩の話を最後まで聞いた。私は後輩に具体的な提案をした。'
    text = receive_action_context(_record(HANDOVER_NOTES, action), DRAFT, [])
    assert '先輩と後輩から引き継ぎについて相談された' in text and text.count('相談') == 1
    assert '後輩は「一緒に解決策を考えてほしい」' in text and '先輩は「話を聞いてほしい」' in text
    assert 'ご自身は先輩の話を最後まで聞き、後輩に具体的な提案をした' in text
    for note, record in [
        (HANDOVER_NOTES, action.replace('先輩と後輩', '先輩と先輩')),
        (HANDOVER_NOTES, action.replace('私は後輩に', '私は同僚に')),
        (HANDOVER_NOTES, action.replace('私は後輩に', '私は')),
        (HANDOVER_NOTES.replace('先輩は', '同僚は'), action),
    ]:
        assert receive_action_context(_record(note, record), DRAFT, []) is None


MEETING = ('私は友人に朗読会について相談した。友人は話を聞いた。'
           'その後、私は友人に同じ件で相談した。友人は意見を伝えた。')
CHANGED = '一度目は参加すると決めた。二度目はその判断を訂正して、参加を見送ることにした。'
TRAINING = ('私が上司に新人研修について相談した。上司は助言をした。その後、私は上司に新人研修について相談した。'
            '上司は話を聞いた。最後に、私は上司に同じ件で相談した。')
REVISED = '最初は断るつもりだった。二回目に「断る」から「引き受ける」に判断を訂正した。'
STORAGE = '兄と姉から倉庫の整理について相談された。私は姉の話を最後まで聞いた。私は兄に提案をした。'
TOGETHER = '「姉：まず私の話を聞いてほしい。兄：一緒に方法を考えてほしい。」'
SOCIAL = ('先輩から懇親会について相談された。私は黙って話を聞いた。'
          'その後、後輩から同じ用件で相談された。私は考えを伝えた。')
THREE_LINES = '「後輩：具体的な提案をしてほしい。先輩：助言はいらない。ただ話を聞いてほしい。後輩：少し不安です。」'


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_revision_and_quoted_dialogue_survive_reloading(tier, natural_questions, qdb, monkeypatch):
    for memo, action, category, emotion, degree, ordered in [
        (CHANGED, MEETING, '生活', '不安', 'strong',
         ['朗読会について、ご友人に二度相談', 'ご友人は一度目に話を聞き、二度目に意見を伝えた',
          'ご自身は一度目に参加すると決め、二度目にその判断を訂正し、参加を見送ることにした', '強い不安']),
        (TOGETHER, STORAGE, '人間関係', '喜び', 'medium',
         ['お兄さんとお姉さんから倉庫の整理について相談された', 'お姉さんは「まず私の話を聞いてほしい」',
          'お兄さんは「一緒に方法を考えてほしい」', 'ご自身はお姉さんの話を最後まで聞き、お兄さんに提案をした', '喜び']),
        (THREE_LINES, SOCIAL, '仕事', '悲しみ', 'weak',
         ['先輩から懇親会について相談され、黙って話を聞いた', '後輩から懇親会について相談され、考えを伝えた',
          '後輩は「具体的な提案をしてほしい」', '先輩は「助言はいらない。ただ話を聞いてほしい」',
          '後輩からは「少し不安です」', '少し悲しいというご自身のお気持ち']),
        (REVISED, TRAINING, '仕事', '不安', 'medium',
         ['新人研修について、上司に三回相談', '上司は一回目に助言をし、二回目に話を聞いた',
          'ご自身は最初、断るつもりで、二回目にその判断を訂正し、引き受けることにした', '不安']),
    ]:
        user, key = _input(natural_questions, qdb, tier, memo, action, [category], emotion, degree)
        calls = []
        draft = '相談相手の意見のおかげで参加できたのですね。三回目に話を聞いてもらい、安心されたことが伝わってきます。'
        owner = _replay(monkeypatch, draft, calls)
        result = run(owner.start(user, key))
        assert result['state'] == 'COMPLETED'
        text = result['current_observation']['text']
        positions = [text.find(item) for item in ordered]
        assert min(positions) >= 0 and positions == sorted(positions), text
        assert 'Emlis' in text and all(s not in text for s in ('おかげ', '参加できた', '三回目', '安心された', '引き受けた'))
        assert run(owner.get(user, key)) == result and len(calls) == 1
        original = run(owner.store.read(user, input_id=key))['original']
        assert (original['memo'], original['memo_action']) == (memo, action)


def test_only_explicit_revisions_of_the_same_earlier_judgment_are_used():
    action = '僕は先輩に発表会について３回相談した。'
    memo = '２回目は、僕はその判断を訂正して、応募しないことにした。一回目は僕は応募することにした。'
    text = receive_action_context(_record(memo, action), DRAFT, [])
    assert '発表会について、先輩に三回相談' in text and '一回目に応募すると決め、２回目にその判断を訂正し、応募しないことにした' in text
    assert all(word not in text for word in ('答えた', '助言', '話を聞いた', '三回目', '応募した'))
    for words, event in [
        (CHANGED, MEETING.replace('その後、', '')),
        (CHANGED, MEETING.replace('同じ件で', '演奏会について')),
        (CHANGED, MEETING.replace('その後、私は友人に', 'その後、私は兄に').replace('友人は意見', '兄は意見')),
        (CHANGED, MEETING.replace('友人は意見', '私は意見')),
        (CHANGED.replace('参加を見送る', '参加する'), MEETING),
        (CHANGED.replace('二度目は', '二度目は友人が'), MEETING),
        (CHANGED.replace('を訂正して', 'を訂正せず'), MEETING),
        (REVISED.replace('二回目', '一回目'), TRAINING),
        (REVISED.replace('二回目', '四回目'), TRAINING),
        (REVISED.replace('二回目に', ''), TRAINING),
        (REVISED.replace('「断る」', '「見送る」'), TRAINING),
        (REVISED.replace('訂正した', '訂正したい'), TRAINING),
        (REVISED + 'これは取り消した。', TRAINING),
        (memo, action.replace('僕は', '姉は')),
        (memo, action.replace('相談した', '相談する予定だった')),
    ]:
        assert receive_action_context(_record(words, event), DRAFT, []) is None, (words, event)


def test_unlabelled_speech_is_not_inherited_and_quoted_first_person_stays_in_the_quote():
    for label in ('', '話者不明：', '？：'):
        memo = f'『兄: 私は少し不安です。{label}意見を聞かせてほしい。姉：私は話を聞いてほしい』'
        text = receive_action_context(_record(memo, STORAGE), DRAFT, [])
        assert 'お兄さんは「私は少し不安です」と話したのですね。「意見を聞かせてほしい」という言葉' in text
        assert 'お姉さんは「私は話を聞いてほしい」' in text
        assert 'ご自身は「' not in text and 'さんからは「意見' not in text
    memo = '「姉：私は判断を訂正した。\n兄：私はまだ決めていない。」'
    text = receive_action_context(_record(memo, STORAGE), DRAFT, [])
    assert 'お姉さんは「私は判断を訂正した」、お兄さんは「私はまだ決めていない」' in text
    assert 'その判断を訂正し' not in text
    for words, event in [
        (TOGETHER.replace('兄：', '弟：'), STORAGE), (TOGETHER.replace('兄：', '姉：'), STORAGE),
        (TOGETHER + 'とは言っていない。', STORAGE), (TOGETHER.rstrip('」'), STORAGE),
        (TOGETHER.replace('兄：', '兄：姉：'), STORAGE), (TOGETHER, STORAGE.replace('姉の話', '母の話')),
        (THREE_LINES, SOCIAL.replace('同じ用件で', '納期について')),
        (THREE_LINES.replace('先輩：', '先生：'), SOCIAL),
    ]:
        assert receive_action_context(_record(words, event), DRAFT, []) is None, (words, event)


def test_marked_turns_and_speaker_changes_use_their_own_boundaries():
    explicit = '一度目は' + MEETING.replace('その後、', '二度目には')
    text = receive_action_context(_record(CHANGED, explicit), DRAFT, [])
    assert '二度目にその判断を訂正し、参加を見送ることにした' in text
    for conflict in ('一度目には', '三度目には'):
        assert receive_action_context(_record(CHANGED, explicit.replace('二度目には', conflict)), DRAFT, []) is None
    expected = receive_action_context(_record(TOGETHER, STORAGE), DRAFT, [])
    for sep in ('、', '　', ' / ', '\n', '；'):
        memo = TOGETHER.replace('。兄：', sep + '兄: ')
        assert receive_action_context(_record(memo, STORAGE), DRAFT, []) == expected


REPEATED_LINES = '妹は「少し心配です」と言った。弟は「一緒に考えてほしい」と言った。妹は「少し心配です」と言った。'
TANK = '弟と妹から水槽の掃除について相談された。私は妹の話を最後まで聞いた。私は弟に意見を伝えた。'
REVISIONS = ('最初は引き受けるつもりだった。二度目に「引き受ける」から「断る」に判断を訂正した。'
             '三度目に「断る」から「引き受ける」に再訂正した。')
PROOFREADING = '私は先輩に校正の担当について三度相談した。'
NO_LABEL = '「父：屋根の色は青がいい。私は白がいい。母：雨どいも直したい。」'
ROOF = '父と母から屋根の修理について相談された。私は父に考えを伝えた。私は母の話を聞いた。'
WRITTEN = '私は町内会の役員を引き受けると書いた。訂正して、断ると書いた。再訂正。最初から保留にすると決めていた。'
ASSOCIATION = '私は父に町内会の役員について相談した。'


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_repeated_words_and_revisions_survive_reloading(tier, natural_questions, qdb, monkeypatch):
    for memo, action, category, emotion, degree, ordered in [
        (REPEATED_LINES, TANK, '人間関係', '悲しみ', 'weak',
         ['弟さんと妹さんから水槽の掃除について相談', '妹さんは「少し心配です」', '弟さんは「一緒に考えてほしい」',
          '妹さんはもう一度「少し心配です」', 'ご自身は妹さんの話を最後まで聞き、弟さんに意見を伝えた', '少し悲しい']),
        (REVISIONS, PROOFREADING, '仕事', '不安', 'strong',
         ['校正の担当について、先輩に三度相談', 'ご自身は最初、引き受けるつもりで',
          '二度目には「断る」と訂正', '三度目には「引き受ける」と再訂正', '強い不安']),
        (NO_LABEL, ROOF, '生活', '喜び', 'medium',
         ['お父さんとお母さんから屋根の修理について相談', 'お父さんは「屋根の色は青がいい」',
          '。「私は白がいい」という言葉', 'お母さんは「雨どいも直したい」',
          'ご自身はお父さんに考えを伝え、お母さんの話を聞いた', '喜び']),
        (WRITTEN, ASSOCIATION, '生活', '不安', 'medium',
         ['町内会の役員について、お父さんに相談', '書き直してくださった', 'ご自身は最初から保留にすると決めていた', '不安']),
    ]:
        user, key = _input(natural_questions, qdb, tier, memo, action, [category], emotion, degree)
        calls = []
        owner = _replay(monkeypatch, '葛藤しながら白を選び、役員を辞退したのですね。穏やかな気持ちが伝わりました。', calls)
        result = run(owner.start(user, key))
        assert result['state'] == 'COMPLETED'
        text = result['current_observation']['text']
        positions = [text.find(item) for item in ordered]
        assert min(positions) >= 0 and positions == sorted(positions), text
        assert 'Emlis' in text and all(s not in text for s in ('葛藤', '白を選', '辞退した', '穏やか', '引き受けた'))
        if memo == WRITTEN:
            assert '引き受け' not in text and '断る' not in text
        if memo == REPEATED_LINES:
            assert text.count('少し心配です') == 2 and text.count('相談') == 1
        assert run(owner.get(user, key)) == result and len(calls) == 1
        original = run(owner.store.read(user, input_id=key))['original']
        assert (original['memo'], original['memo_action']) == (memo, action)


def test_same_words_refer_to_the_marked_speaker_only():
    single = '妹から水槽の掃除について相談された。私は最後まで話を聞いた。'
    for memo, action in [('妹は「少し心配です」と言った。' * 3, single),
                         ('「妹：少し心配です。妹：少し心配です。妹：少し心配です。」', TANK)]:
        text = receive_action_context(_record(memo, action), DRAFT, [])
        assert '妹さんは「少し心配です」と三度話した' in text and text.count('相談') == 1
    shared = '「父：私は白がいい。母：私は白がいい。父：私は白がいい。」'
    text = receive_action_context(_record(shared, ROOF), DRAFT, [])
    assert 'お父さんは「私は白がいい」、お母さんは「私は白がいい」と話し、お父さんはもう一度「私は白がいい」' in text
    unnamed = receive_action_context(_record(shared.replace('母：', ''), ROOF), DRAFT, [])
    assert unnamed.count('「私は白がいい」') == 3 and 'お母さんは「' not in unnamed
    grouped = receive_action_context(_record(NO_LABEL, ROOF), DRAFT, [])
    separate = '「父：屋根の色は青がいい」 「私は白がいい」 『母：雨どいも直したい』'
    assert receive_action_context(_record(separate, ROOF), DRAFT, []) == grouped
    assert receive_action_context(_record('母は「父：白がいい」と言った。「青がいい」', ROOF), DRAFT, []) is None
    for note in ['「まだ決められない」「私は今のままがいい」「明日でもいい」',
                 '「まだ決められない。私は今のままがいい。明日でもいい。」']:
        text = receive_action_context(_record(note, ROOF), DRAFT, [])
        assert '「まだ決められない」、「私は今のままがいい」、「明日でもいい」という言葉' in text
        assert not any(s in text for s in ('お母さんは「', 'お父さんは「', 'ご自身は「', 'もう一度'))


def test_recorrection_keeps_the_correct_round_and_source():
    text = receive_action_context(_record(REVISIONS, PROOFREADING), DRAFT, [])
    reverse = '。'.join(reversed(REVISIONS.rstrip('。').split('。')))
    assert receive_action_context(_record(reverse, PROOFREADING), DRAFT, []) == text
    same = REVISIONS.replace('三度目に', '二度目に私は')
    one_round = receive_action_context(_record(same, PROOFREADING), DRAFT, [])
    assert '二度目には「断る」と訂正し、さらにその回の判断を「引き受ける」と再訂正した' in one_round
    assert '三度目' not in one_round
    four = '一回目は参加すると決めた。二回目はその判断を訂正して、欠席することにした。三回目はさらに判断を訂正して、登壇することにした。最後に判断を再訂正して、辞退することにした。'
    text = receive_action_context(_record(four, '私は同僚に学会について四回相談した。'), DRAFT, [])
    assert '二回目には「欠席する」と訂正し、三回目には「登壇する」と再訂正し、最後には「辞退する」と再訂正した' in text
    for memo, action in [
        (same.replace('再訂正', '訂正'), PROOFREADING),
        (REVISIONS.replace('三度目', '四度目'), PROOFREADING),
        (REVISIONS.replace('三度目に「断る」', '三度目に「見送る」'), PROOFREADING),
        (REVISIONS.replace('三度目に', '三度目に先輩は'), PROOFREADING),
        (REVISIONS.replace('再訂正した', '再訂正しなかった'), PROOFREADING),
        (REVISIONS + '最後の判断を撤回した。', PROOFREADING),
        (WRITTEN.replace('最初から', '最後に'), ASSOCIATION),
        (WRITTEN.replace('断ると', '留学を断ると'), ASSOCIATION),
        (WRITTEN.replace('最初から', '最初から父が'), ASSOCIATION),
        (WRITTEN, ASSOCIATION.replace('町内会の役員', '集金')),
        (REPEATED_LINES.replace('妹は', '父は', 1), TANK), (REPEATED_LINES + 'とは言っていない。', TANK),
        (NO_LABEL.replace('私は白がいい', 'それは撤回した'), ROOF), (NO_LABEL + 'というのは間違い。', ROOF),
    ]:
        assert receive_action_context(_record(memo, action), DRAFT, []) is None, (memo, action)


MAP_WORDS = '姉は「紙の地図がいい」と言った。姉は「手に持てる地図がいい」と言い換えた。姉は「紙の地図がいい」と言った。'
EXCURSION = '姉から遠足の準備について相談された。私は最後まで話を聞いた。'
TWO_JUDGMENTS = ('私は受付を引き受けると決めた。機材がないので、私は撮影を断ると決めた。'
                 '受付の判断を「引き受ける」から「断る」に訂正した。受付の判断を「断る」から「保留にする」に再訂正した。')
CONCERT = '私は同僚に音楽会について相談した。'
POSTPOSED = '「私は夜の便がいい」と言ったのは弟だった。「朝の便がいい」と話したのは妹だった。'
FLIGHTS = '妹と弟から帰省の便について相談された。私は弟に意見を伝えた。私は妹に提案をした。'
AFTERWARDS = '「人前で話すのが不安」「一人で練習したい」「人前で話すのが不安」。最初と最後は後輩の発言で、二つ目は先輩の発言だった。'
RESEARCH = '先輩と後輩から研究発表について相談された。私は後輩に提案をした。私は先輩に考えを伝えた。'


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_later_attribution_and_named_decisions_survive_reloading(tier, natural_questions, qdb, monkeypatch):
    for memo, action, category, emotion, degree, ordered in [
        (MAP_WORDS, EXCURSION, '人間関係', '喜び', 'medium',
         ['お姉さんから遠足の準備について相談を受けて、最後まで話を聞いた', 'お姉さんは「紙の地図がいい」',
          '「手に持てる地図がいい」と言い換え', 'もう一度「紙の地図がいい」', '喜び']),
        (TWO_JUDGMENTS, CONCERT, '仕事', '不安', 'strong',
         ['音楽会について、同僚に相談', '受付は初めに引き受けると決め', '撮影は機材がないので断ると決め',
          '受付については、「断る」と訂正したあと、「保留にする」と改めた', '強い不安']),
        (POSTPOSED, FLIGHTS, '生活', '不安', 'medium',
         ['妹さんと弟さんから帰省の便について相談', '弟さんは「私は夜の便がいい」', '妹さんは「朝の便がいい」',
          'ご自身は弟さんに意見を伝え、妹さんに提案をした', '不安']),
        (AFTERWARDS, RESEARCH, '仕事', '悲しみ', 'weak',
         ['先輩と後輩から研究発表について相談', '後輩は「人前で話すのが不安」', '先輩は「一人で練習したい」',
          '後輩はもう一度「人前で話すのが不安」', 'ご自身は後輩に提案をし、先輩に考えを伝えた', '少し悲しいというご自身の']),
    ]:
        user, key = _input(natural_questions, qdb, tier, memo, action, [category], emotion, degree)
        calls = []
        owner = _replay(monkeypatch, '夜の便を予約し、機材がないので受付を断ったのですね。ご自身は一人で練習したかったのですね。', calls)
        result = run(owner.start(user, key))
        assert result['state'] == 'COMPLETED'
        text = result['current_observation']['text']
        positions = [text.find(item) for item in ordered]
        assert min(positions) >= 0 and positions == sorted(positions), text
        assert 'Emlis' in text and all(s not in text for s in ('予約し', '機材がないので受付', 'ご自身は一人で', '受付を断った'))
        assert run(owner.get(user, key)) == result and len(calls) == 1
        original = run(owner.store.read(user, input_id=key))['original']
        assert (original['memo'], original['memo_action']) == (memo, action)


def test_different_words_are_not_automatically_a_paraphrase():
    reported = MAP_WORDS.replace('言い換えた', '話した')
    text = receive_action_context(_record(reported, EXCURSION), DRAFT, [])
    assert text.count('紙の地図がいい') == 2 and '手に持てる地図がいい' in text and '言い換え' not in text
    again = MAP_WORDS.removesuffix('と言った。') + 'と繰り返した。'
    assert receive_action_context(_record(again, EXCURSION), DRAFT, []) == receive_action_context(_record(MAP_WORDS, EXCURSION), DRAFT, [])
    for words in [
        MAP_WORDS.replace('と言った', 'と言い換えた', 1), MAP_WORDS.replace('姉は「手', '兄は「手'),
        MAP_WORDS.replace('言い換えた', '言い換えなかった'), again.replace('紙の地図がいい', '時計がいい', 1),
    ]:
        assert receive_action_context(_record(words, EXCURSION), DRAFT, []) is None


def test_positions_after_a_quote_do_not_fill_or_override_unrelated_speakers():
    equivalent = '「私は夜の便がいい」と弟が言った。「朝の便がいい」は妹の言葉だった。'
    assert receive_action_context(_record(equivalent, FLIGHTS), DRAFT, []) == receive_action_context(_record(POSTPOSED, FLIGHTS), DRAFT, [])
    later = POSTPOSED.replace('と言ったのは', '。そう言ったのは').replace('と話したのは', '。そう話したのは')
    assert receive_action_context(_record(later, FLIGHTS), DRAFT, []) == receive_action_context(_record(POSTPOSED, FLIGHTS), DRAFT, [])
    single = receive_action_context(_record('「朝の便がいい」と妹が話した。', FLIGHTS), DRAFT, [])
    assert '妹さんは「朝の便がいい」' in single and '弟さんは「' not in single
    quotes = '「青がいい」「赤がいい」「青がいい」。'
    mixed = receive_action_context(_record(quotes + '３番目は妹で、最初は弟だった。', FLIGHTS), DRAFT, [])
    assert '弟さんは「青がいい」と話したのですね。「赤がいい」という言葉もあり、妹さんは「青がいい」' in mixed
    assert 'もう一度' not in mixed
    for words in [
        quotes + '最初と一つ目は妹で、最後は弟だった。', quotes + '最初と四つ目は弟で、二番目は妹だった。',
        quotes + '最初は兄だった。', quotes + '最初は妹で、最後は弟ではなかった。',
        quotes.replace('「赤がいい」', '「弟：赤がいい」') + '二つ目は妹だった。',
        POSTPOSED.replace('と言ったのは弟だった', 'と妹が言ったのは弟だった'),
        POSTPOSED.replace('弟だった', '父だった'), POSTPOSED.replace('妹だった', '妹かもしれない'),
    ]:
        assert receive_action_context(_record(words, FLIGHTS), DRAFT, []) is None, words


def test_only_the_named_choice_changes_and_only_with_a_matching_prior():
    three = ('私は進行を断ると決めた。私は会計を引き受けることにした。私は演出を断ると決めた。'
             '会計の判断を訂正して、保留にすることにした。会計の判断を再訂正し、引き受けると決めた。')
    text = receive_action_context(_record(three, CONCERT), DRAFT, [])
    assert '進行は断ると決め、会計は初めに引き受けると決め、演出は断ると決め' in text
    assert '会計については、「保留にする」と訂正したあと、「引き受ける」と改めた' in text
    with_reasons = three.replace('私は演出', '私は時間がないので、演出').replace('再訂正し、引き', '再訂正し、予定が空いたので、引き')
    text = receive_action_context(_record(with_reasons, CONCERT), DRAFT, [])
    assert '演出は時間がないので断ると決め' in text
    assert '会計については、「保留にする」と訂正したあと、予定が空いたので「引き受ける」と改めた' in text
    for memo, action in [
        (TWO_JUDGMENTS.replace('受付の判断を「断る」', '撮影の判断を「断る」'), CONCERT),
        (TWO_JUDGMENTS.replace('受付の判断', 'その判断'), CONCERT),
        (TWO_JUDGMENTS.replace('撮影を', '受付を'), CONCERT),
        (TWO_JUDGMENTS.replace('「断る」から', '「見送る」から'), CONCERT),
        (TWO_JUDGMENTS.replace('に再訂正した', 'に再訂正したかった'), CONCERT),
        (TWO_JUDGMENTS.replace('私は撮影', '同僚は撮影'), CONCERT),
        (TWO_JUDGMENTS, CONCERT.replace('私', '姉')),
        (TWO_JUDGMENTS + '撮影の判断を訂正して、引き受けることにした。', CONCERT),
    ]:
        assert receive_action_context(_record(memo, action), DRAFT, []) is None, (memo, action)


COLORS = ('兄は「暖色がいい」と言った。兄は「オレンジ色がいい」と言い換えた。'
          '姉は「暖色がいい」と言った。兄は「暖色がいい」と繰り返した。')
LIGHTS = '姉と兄から照明の交換について相談された。私は兄に考えを伝えた。私は姉に提案をした。'
ASSIGNMENTS = ('私は配達を引き受けると決めた。私は検品を断ると決めた。'
               '配達の判断を「引き受ける」から「断る」に訂正した。検品の判断を「断る」から「引き受ける」に訂正した。'
               '配達の判断を再訂正し、車を借りられたので引き受けることにした。検品の判断を再訂正し、時間がないので保留にすることにした。')
SHIPPING = '私は上司に発送作業について相談した。'
SIZE = ('「私は小さい方がいい」と言ったのは母だった。「置き場所が心配」と話したのは父だった。'
        '訂正。最初に話したのは母ではなく父だった。')
FRIDGE = '母と父から冷蔵庫の購入について相談された。私は母に提案をした。私は父に意見を伝えた。'
VOLUME = ('「音が大きい」「耳に響く」「音が大きい」。最初と最後は先輩の発言で、二つ目は後輩の発言だった。'
          '訂正。最後は後輩の発言だった。')
AUDIO = '先輩と後輩から会場の音響について相談された。私は後輩に提案をした。私は先輩に考えを伝えた。'


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_interleaved_decisions_and_revised_speakers_survive_reloading(tier, natural_questions, qdb, monkeypatch):
    for memo, action, category, emotion, degree, ordered in [
        (COLORS, LIGHTS, '生活', '喜び', 'medium',
         ['照明の交換', 'お兄さんは「暖色がいい」と話し、「オレンジ色がいい」と言い換え',
          'お姉さんも「暖色がいい」', 'お兄さんはもう一度「暖色がいい」', 'お兄さんに考えを伝え、お姉さんに提案をした', '喜び']),
        (ASSIGNMENTS, SHIPPING, '仕事', '不安', 'strong',
         ['発送作業について、上司に相談', '配達は「引き受ける」、検品は「断る」と決めた',
          '配達は「断る」、検品は「引き受ける」と訂正', '配達は車を借りられたので「引き受ける」',
          '検品は時間がないので「保留にする」と改めた', '強い不安']),
        (SIZE, FRIDGE, '生活', '悲しみ', 'weak',
         ['冷蔵庫の購入', 'お父さんは「私は小さい方がいい」と話し、「置き場所が心配」とも話した',
          'ご自身はお母さんに提案をし、お父さんに意見を伝えた', '少し悲しいというご自身の']),
        (VOLUME, AUDIO, '仕事', '不安', 'medium',
         ['会場の音響', '先輩は「音が大きい」、後輩は「耳に響く」', '最後に「音が大きい」と話したのは後輩',
          '後輩に提案をし、先輩に考えを伝えた', '不安']),
    ]:
        user, key = _input(natural_questions, qdb, tier, memo, action, [category], emotion, degree)
        calls = []
        owner = _replay(monkeypatch, 'ご自身は小さい方を選び、時間がないため配達を断りましたね。検品を終えて安心されたのですね。', calls)
        result = run(owner.start(user, key))
        assert result['state'] == 'COMPLETED'
        text = result['current_observation']['text']
        positions = [text.find(item) for item in ordered]
        assert min(positions) >= 0 and positions == sorted(positions), text
        for phrase in ('選び', '時間がないため配達', '検品を終え', '安心', 'お母さんは「', '先輩はもう一度'):
            assert phrase not in text
        assert run(owner.get(user, key)) == result and len(calls) == 1
        original = run(owner.store.read(user, input_id=key))['original']
        assert (original['memo'], original['memo_action']) == (memo, action)


def test_revised_speaker_must_refer_to_one_previously_named_utterance():
    by_quote = SIZE.replace('最初に話したのは', '「私は小さい方がいい」と言ったのは')
    assert receive_action_context(_record(by_quote, FRIDGE), DRAFT, []) == receive_action_context(_record(SIZE, FRIDGE), DRAFT, [])
    revised = by_quote + '再訂正。最初の発言者は父ではなく母だった。'
    text = receive_action_context(_record(revised, FRIDGE), DRAFT, [])
    assert 'お母さんは「私は小さい方がいい」、お父さんは「置き場所が心配」' in text
    for memo, action in [
        (SIZE.replace('母ではなく父', '兄ではなく父'), FRIDGE),
        (SIZE.replace('母ではなく父', '母ではなく友人'), FRIDGE),
        (SIZE.replace('父だった。訂正', '母だった。再訂正'), FRIDGE),
        (SIZE.replace('母ではなく父だった', '父かもしれない'), FRIDGE),
        (SIZE.replace('最初に話したのは', '「大きい方」と言ったのは'), FRIDGE),
        (VOLUME.replace('最後は後輩', '「音が大きい」と話したのは後輩'), AUDIO),
        (VOLUME.replace('最後は後輩', '四番目は後輩'), AUDIO),
        (VOLUME.replace('最初と最後は', '最初は'), AUDIO),
        (VOLUME + '再訂正。二つ目は先輩だった。', AUDIO),
        (COLORS.replace('姉は「暖色がいい」と言った', '姉は「暖色がいい」と繰り返した'), LIGHTS),
        (COLORS.replace('兄は「オレンジ', '姉は「オレンジ'), LIGHTS),
    ]:
        assert receive_action_context(_record(memo, action), DRAFT, []) is None, memo


def test_revisions_compare_each_item_to_its_own_current_decision():
    replaced = ASSIGNMENTS.replace('再訂正し、車を借りられたので引き受けることにした', '「断る」から「引き受ける」に再訂正した')
    text = receive_action_context(_record(replaced, SHIPPING), DRAFT, [])
    assert '配達は「引き受ける」、検品は時間がないので「保留にする」' in text
    for memo in [
        replaced.replace('「断る」から「引き受ける」に再訂正', '「引き受ける」から「断る」に再訂正'),
        ASSIGNMENTS.replace('検品の判断を再訂正', '検品の判断を再訂正したかった'),
        ASSIGNMENTS.replace('検品の判断を再訂正', 'その判断を再訂正'),
        ASSIGNMENTS.replace('検品の判断を再訂正', '上司が検品の判断を再訂正'),
        ASSIGNMENTS.replace('検品の判断を再訂正', '配達の判断を再訂正'),
    ]:
        assert receive_action_context(_record(memo, SHIPPING), DRAFT, []) is None, memo


def test_matching_words_use_the_corrected_speaker_not_the_earlier_label():
    expected = receive_action_context(_record(COLORS, LIGHTS), DRAFT, [])
    for phrasing in ('姉も「暖色がいい」と言った', '「暖色がいい」と姉も言った'):
        revised = COLORS.replace('姉は「暖色がいい」と言った', phrasing)
        assert receive_action_context(_record(revised, LIGHTS), DRAFT, []) == expected
        assert receive_action_context(_record(revised + '訂正。三番目の発言者は兄だった。', LIGHTS), DRAFT, []) is None
    single = '「明るい方がいい」と言ったのは兄だった。訂正。そう言ったのは兄ではなく私だった。'
    text = receive_action_context(_record(single, LIGHTS), DRAFT, [])
    assert 'ご自身は「明るい方がいい」' in text and 'お兄さんは「' not in text
    assert receive_action_context(_record(SIZE.replace('最初に話したのは', '発言者は'), FRIDGE), DRAFT, []) is None
    unattributed = COLORS.replace('姉は「暖色がいい」と言った', '「昼白色がいい」。姉は「昼白色がいい」と言った')
    text = receive_action_context(_record(unattributed, LIGHTS), DRAFT, [])
    assert 'お姉さんは「昼白色がいい」' in text and 'お姉さんも' not in text


TASTING = ('「塩を減らしたい」「先に味見したい」「塩を減らしたい」。'
           '最初と最後は姉の発言で、二つ目は弟の発言だった。最初の発言者を姉から弟に訂正した。')
DINNER = '姉と弟から夕食の味付けについて相談された。私は姉に提案をした。私は弟に考えを伝えた。'
WALK = ('「片道だけ歩きたい」と言ったのは妹だった。「帰りはバスがいい」と言ったのは姉だった。'
        '最初に言ったのは妹ではなく姉だった。')
SCHOOL = '妹と姉から通学について相談された。私は妹に意見を伝えた。私は姉の話を聞いた。'


def test_explicit_speaker_replacements_do_not_require_a_separate_marker():
    revised = receive_action_context(_record(TASTING, DINNER), DRAFT, [])
    assert '弟さんは「塩を減らしたい」と話し、「先に味見したい」とも話した' in revised
    assert '最後に「塩を減らしたい」と話したのはお姉さん' in revised
    assert 'ご自身はお姉さんに提案をし、弟さんに考えを伝えた' in revised
    corrected = receive_action_context(_record(WALK, SCHOOL), DRAFT, [])
    assert 'お姉さんは「片道だけ歩きたい」と話し、「帰りはバスがいい」とも話した' in corrected
    assert '妹さんは「' not in corrected
    by_quote = WALK.replace('最初に言ったのは妹ではなく姉だった', '「片道だけ歩きたい」の発言者を妹から姉に訂正しました')
    assert receive_action_context(_record(by_quote, SCHOOL), DRAFT, []) == corrected
    restored = by_quote + '最初の発言者を姉から妹に再訂正した。'
    assert '妹さんは「片道だけ歩きたい」、お姉さんは「帰りはバスがいい」' in receive_action_context(
        _record(restored, SCHOOL), DRAFT, [])


def test_explicit_replacement_needs_a_unique_utterance_and_matching_prior_speaker():
    for memo, action in [
        (TASTING.replace('最初の発言者', '「塩を減らしたい」の発言者'), DINNER),
        (TASTING.replace('最初の発言者', '二つ目の発言者'), DINNER),
        (TASTING.replace('訂正した', '訂正しなかった'), DINNER),
        (TASTING.replace('訂正した', '再訂正した'), DINNER),
        (TASTING.replace('姉から弟', '姉から父'), DINNER),
        (WALK.replace('妹ではなく姉だった', '友人ではなく姉だった'), SCHOOL),
        (WALK.replace('妹ではなく姉だった', '妹ではなく姉かもしれない'), SCHOOL),
        (WALK.replace('最初に言ったのは', '最初は'), SCHOOL),
        (WALK.replace('最初に言ったのは', 'そう言ったのは'), SCHOOL),
    ]:
        assert receive_action_context(_record(memo, action), DRAFT, []) is None, memo
    quoted = '妹は「最初に言ったのは妹ではなく姉だった」と言った。妹は「最初に言ったのは妹ではなく姉だった」と繰り返した。'
    assert '妹さんは「最初に言ったのは妹ではなく姉だった」と二度' in receive_action_context(
        _record(quoted, SCHOOL), DRAFT, [])


def test_feeling_and_consecutive_decisions_do_not_explain_one_another():
    memo = ('私は案内を引き受けると決めた。私は設営を断ると決めた。'
            '案内の判断を「引き受ける」から「断る」に訂正した。'
            '設営の判断を訂正して、午後が空いたので、引き受けることにした。'
            '案内の判断を「断る」から「保留にする」に再訂正した。'
            '設営の判断を「引き受ける」から「断る」に再訂正した。')
    record = _record(memo, '私は同僚に見本市について相談した。')
    for strength, phrase in [('weak', '少し不安な気持ち'), ('medium', '不安'), ('strong', '強い不安')]:
        record['emotion_details'] = [dict(type='不安', strength=strength)]
        text = receive_action_context(record, DRAFT, [])
        assert '案内は「断る」、設営は午後が空いたので「引き受ける」' in text
        assert f'最後に、案内は「保留にする」、設営は「断る」と改めたことも、今の{phrase}も、Emlisに伝わりました。' in text
        assert text.count('と伺いました') == 1 and text.count('午後が空いた') == 1
    record.update(emotions=['喜び'], emotion_details=[dict(type='喜び', strength='medium')])
    text = receive_action_context(record, DRAFT, [])
    assert '喜び' in text and '不安' not in text
