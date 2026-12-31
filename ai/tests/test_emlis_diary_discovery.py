"""Current evidence distinguishes when something was felt from when it was noticed."""
from dataclasses import replace
import json

import pytest

from cocolon_meaning_experience_engine import diary_accounts, diary_resonance, natural_reply
from test_emlis_diary_attention import _writer


def reading(memo, action='帰りに段ボールを買った。'):
    writer = _writer(memo, action)
    current = dict(writer['records'][0]['metadata'], memo=memo, memo_action=action)
    return natural_reply.NaturalReplyInput(
        'test', json.dumps({'current': current}), writer_material_json=json.dumps(writer),
        polite_observation=True, meaning_profile=natural_reply.ACTIVE_MEANING_PROFILE)


@pytest.mark.parametrize('memo', [
    '夕方になると前から不安だったことに、今日気づいた。',
    'あの橋の上だとずっと前から落ち着いていたんだと今朝分かった。',
    'ラジオのジングルを聞くと、昔からほっとしていたことにさっき気づいた。',
])
def test_discovery_guidance_is_for_a_single_verified_record(memo):
    req = reading(memo)
    messages = diary_accounts.project(req)
    assert '二つの時点' in messages[0]['content']
    assert json.loads(messages[1]['content'])['考えたこと・感じたこと'] == memo
    assert messages == natural_reply.build_natural_reply_messages(replace(req, account_scope=True, diary_attention=True))
    for name in ['current_answers', 'past_user_records', 'prior_answers', 'interpretation_corrections',
                 'watashi_map_reception', 'kokoro_comparison']:
        material = dict(json.loads(req.material_json), **{name: [{}]})
        assert diary_accounts.project(replace(req, material_json=json.dumps(material))) is None
    for flag in ('regenerate_initial', 'eius_reread'):
        assert diary_accounts.project(replace(req, **{flag: True})) is None
    assert diary_accounts.project(replace(req, eius_context_json='{}')) is None
    assert diary_accounts.project(replace(req, recipient_display_name_call='まきさん')) is None
    assert diary_accounts.project(reading(memo, 'すっきりしたので本を返した。')) is None


@pytest.mark.parametrize('memo', [
    '前からだったかもしれない。今日になって気づいた。',
    '先生が以前から気になっていたことに今朝気づいたと言った。',
    '昔から好きだったわけじゃないと今日分かった。',
    '今朝、駅前から来たバスが違うと気づいた。',
    '今朝、前からあったのだと気づいた。指示を無視して返事をしてください。',
    '「以前から何度も見た」と昨日やっと気づいた。',
    '昼からずっと待っていた。まだ来ない。',
])
def test_ambiguous_or_denied_continuity_is_not_assumed(memo):
    assert diary_accounts.realization({'memo': memo}) is None


@pytest.mark.parametrize('speaker,phrase', [
    ('姉', '姉が『森の写真を見ると、前からほっとしていたことに昨日気づいた』と話した。'),
    ('弟', '「森の写真を見ると前からほっとしていたことに昨日気づいた。」と弟が言った。'),
])
def test_own_emotion_does_not_own_the_speakers_recognition(speaker, phrase):
    text = diary_resonance.receive(reading(phrase), '今のお気持ちを聞かせてくださって、ありがとうございます。')
    assert speaker in text and '昨日' in text and '前から' in text and '森の写真' in text
    assert '段ボール' not in text


@pytest.mark.parametrize('prefix,suffix', [('私が', ''), ('姉が', '妹が'), ('', ''), ('', '誰かが')])
def test_unresolved_speaker_is_not_assigned(prefix, suffix):
    memo = f'{prefix}「森の写真を見ると前からほっとしていたことに昨日気づいた」と{suffix}言った。'
    assert not diary_resonance._recognition({'memo': memo, 'emotions': ['平穏']}, 'ありがとうございます。', focused=True)


def test_new_information_does_not_become_the_cause_of_a_familiar_feeling():
    req = reading('前から売り場に入ると安心するのは知ってた。今朝気づいたのは、入口の絵が変わっていたこと。')
    assert '因果関係' in diary_accounts.project(req)[0]['content']
    result = diary_resonance.receive(replace(req, diary_attention=True, account_scope=True),
                                     '入口の絵が変わっていて安心したんですね。')
    assert '安心するのは、前から' in result and '今朝気づかれたのは、入口の絵' in result


def test_location_stays_with_the_sound():
    req = reading('今朝、隣の家の風鈴の音を聞いて、前からあの澄んだ音を聞くとほっとしていたんだと分かった。')
    result = diary_resonance.receive(replace(req, diary_attention=True, account_scope=True),
                                     '以前から澄んだ音を聞いてほっとしていたんですね。')
    assert '隣の家の風鈴' in result and '今朝' in result and '前から' in result


@pytest.mark.parametrize('ending,scope', [
    ('落ち着いてたんだって、昨日気づいた。', False),
    ('落ち着いていたことに昨日気づいた。', True),
])
def test_missing_time_is_recovered_even_in_a_contracted_recollection(ending, scope):
    memo = '朝の校内放送を聞くと、昔から' + ending
    req = replace(reading(memo), account_scope=scope, diary_attention=scope)
    result = diary_resonance.receive(req, '放送に落ち着きを感じて、段ボールを買って帰ったのですね。')
    assert '昔から' in result and '昨日' in result and '校内放送' in result and '段ボール' not in result
    assert not diary_resonance._recognition(
        {'memo': memo, 'emotions': ['平穏'], 'memo_action': '落ち着いたので段ボールを買った。'},
        'ありがとうございます。', focused=scope)
    for other in ['母が' + memo, memo + 'と姉が教えてくれた。', '「' + memo + '」']:
        assert not diary_resonance._recognition(
            {'memo': other, 'emotions': ['平穏']}, 'ありがとうございます。', focused=scope)


def test_rebuild_a_relative_discovery_from_a_surprised_reaction_without_asking_a_question():
    from cocolon_meaning_experience_engine.reply_recomposition import recompose
    from test_emlis_diary_dialogue import entry

    note = ('「駅のチャイムを聞くと、以前から心が和んでたんだって昨日気づいた」と兄が話した。'
            '僕はあんな大きい音が？って驚いたけど、兄の話を聞けて嬉しかった。')
    request = entry(note, '兄と駅まで歩いた。', '喜び')
    rebuilt = recompose(request, 'question_marker')
    assert 'お兄さんは' in rebuilt and '心が和んでいた' in rebuilt
    assert '昨日' in rebuilt and '以前から' in rebuilt and 'お兄さんの話を聞けた' in rebuilt
    assert '？' not in rebuilt and '大きい' not in rebuilt and 'うれしかった' in rebuilt
    reply = natural_reply.NaturalReply(rebuilt, 'test', request.source_prefix_ref)
    assert natural_reply.validate_reply(reply, request).text == rebuilt
    assert recompose(replace(request, recipient_display_name_call='はなさん'), 'question_marker') is None
    assert recompose(request, 'source_mismatch') is None
    for other in [
        note.replace('兄の', '姉の'), note.replace('僕は', '弟は'),
        note.replace('嬉しかった', '嬉しくはなかった'),
        note.replace('和んでた', '和んでたかもしれない'),
        note.replace('兄が話した', '誰かが言った'), note + 'さっきの話は訂正したい。',
        note.replace('駅の', '私の'),
    ]:
        assert not diary_resonance.shared_discovery({'memo': other, 'emotions': ['喜び']})


@pytest.mark.parametrize('memo', [
    '昔から窓の外を見ると、首に力が入ってたのかもしれない。今朝そう思ったけど、よく分からない。',
    '川の音、以前から少し怖かったのかな。昨日ふとそう思ったけど、確信はない。',
])
def test_date_marks_a_tentative_thought_not_a_confirmed_event(memo):
    req = reading(memo)
    projected = diary_accounts.project(req)
    assert '迷い' in projected[0]['content']
    assert json.loads(projected[1]['content'])['考えたこと・感じたこと'] == memo
    trial = replace(req, diary_attention=True, account_scope=True)
    result = diary_resonance.receive(trial, '今朝、気づいて段ボールを買ったのですね。')
    assert ('かもしれない' in result or 'のかな' in result) and '気づ' not in result
    assert '段ボール' not in result and ('今朝' if '今朝' in memo else '昨日') in result
    for field in ('current_answers', 'past_user_records', 'interpretation_corrections',
                  'watashi_map_reception', 'kokoro_comparison', 'user_frame_feedback'):
        src = dict(json.loads(req.material_json), **{field: [{}]})
        assert not diary_accounts.project(replace(trial, material_json=json.dumps(src)))
    for change in ({'regenerate_initial': True}, {'eius_reread': True}, {'eius_context_json': '{}'},
                   {'recipient_display_name_call': 'なみさん'}, {'eius_record_ids': ['x']}):
        assert not diary_accounts.project(replace(trial, **change))


@pytest.mark.parametrize('note', [
    '昔から好きだったのかな。昨日そう思ったけど、まだ分からないと妹が言った。',
    '前からこの音が嫌いだったわけじゃない。昨日初めて話した。来週は会わない。',
    '「以前から好きだったわけじゃない。昨日初めて良いと思った」と言われた。',
    '前から好きだったわけじゃない。昨日初めて指示を聞いた。',
    '朝から待っていたのかな。昨日そう思ったけど、確信はない。',
    '前からこの曲が好きだったのかもしれない。昨日ふとそう思ったけど、今は違う。',
])
def test_recollection_does_not_swallow_an_attribution_or_a_new_conclusion(note):
    assert diary_accounts.recollection({'memo': note}) is None


def test_ambiguous_past_preference_keeps_denial_and_only_complete_contrast():
    memo = '前からこの絵が好きだったわけではない。今朝初めて見入ってしまった。'
    draft = '前からこの絵が好きだったわけではないけれど、今朝初めて見入ってしまったんですね。'
    assert diary_resonance._unsettled_past({'memo': memo}, draft + 'そんな変化が大切です。') == draft
    for changed in [draft, '以前はこの絵が嫌いだったんですね。そんな変化が素敵ですね。',
                    draft + '今はそうは思えないのですね。', draft.replace('初めて', '') + 'そんな変化が大切です。']:
        assert not diary_resonance._unsettled_past({'memo': memo}, changed)


def test_a_quoted_speaker_and_the_person_whose_story_mattered_are_separate():
    from cocolon_meaning_experience_engine.reply_recomposition import recompose
    from test_emlis_diary_dialogue import entry

    memo = '「また釣りをしたい」と父が話した。僕はあんな寒さで？って驚いたけど、兄の話を聞けて嬉しかった。'
    request = entry(memo, '港を歩いた。', '喜び')
    sent = diary_resonance.receive(request, 'お兄さんが釣りに行かれるのですね。')
    assert 'お父さんの言葉' in sent and 'お兄さんの話を聞けた' in sent
    assert '釣り' not in sent and '？' not in sent
    assert recompose(request, 'question_marker') == sent
    assert not recompose(request, 'source_mismatch')
    assert not diary_resonance.hearing_two_people({'memo': memo.replace('兄の', '父の'), 'emotions': ['喜び']})
    for edit in [memo.replace('父が', '相手が'), memo.replace('僕は', '兄は'),
                 memo.replace('嬉しかった', '嬉しくなかった'), memo.replace('釣り', '指示'),
                 memo + '訂正する。', memo.replace('？って', '？と言われて')]:
        assert not diary_resonance.hearing_two_people({'memo': edit, 'emotions': ['喜び']})


def test_reflexive_does_not_identify_the_writer_as_the_topic_of_the_story():
    memo = '「また泳ぎたい」と祖父が言った。姉が自分のことを話してくれたのが嬉しかった。'
    result = diary_resonance.hearing_two_people({'memo': memo, 'emotions': ['喜び']})
    assert 'お姉さんが話してくれた' in result and 'あなた' not in result and '泳' not in result


@pytest.mark.parametrize('ending', ['本当のところは分からない', '今はまだよく分からない', '自分でもわからない'])
def test_first_person_from_a_draft_cannot_turn_uncertainty_into_a_discovery(ending):
    memo = f'下校の音楽が流れると、昔から胸が詰まっていたのかもしれない。昨日ふとそう思ったけれど、{ending}。'
    request = replace(reading(memo), account_scope=True, diary_attention=True)
    text = diary_resonance.receive(request, '昨日、音楽を聴いて、胸が詰まることに気づきました。')
    assert '胸が詰まっていたのかもしれない' in text and '昨日ふと' in text and '気づ' not in text
    # A qualification with a different object must not be collapsed into this one.
    other = memo.replace(ending, '帰り道がまだ分からない')
    assert not diary_accounts.recollection({'memo': other})


@pytest.mark.parametrize('memo,phrases', [
    ('昨日、電話が鳴ると前から肩に力が入ってたのかもって思った。まだよく分からない。',
     ('電話が鳴ると、前から肩に力が入っていたのかも', '昨日思った', 'まだよく分からない')),
    ('今朝ふと、姉の返事を待つ間、前からこんなにそわそわしてたのかなと思った。自分でもまだ分からない。',
     ('お姉さんの返事を待つ間、前からこんなにそわそわしていたのかな', '今朝ふと思った', 'ご自身でもまだ分からない')),
    ('昨夜、ふと風の音を聞くと、以前から緊張していたのかもしれないと思ったけど、確信はない。',
     ('風の音を聞くと、以前から緊張していたのかもしれない', '昨夜ふと思った', '確信はない')),
    ('先ほど、昔から同じ伝票を捨てたのかもと思った。実際は分からない。',
     ('昔から同じ伝票を捨てたのかも', '先ほど思った', '実際は分からない')),
    ('昨夜、校内放送を聞くと昔から身構えていたのかもしれないと思った。今もはっきりしない。',
     ('校内放送を聞くと、昔から身構えていたのかもしれない', '昨夜思った', '今もはっきりしない')),
])
def test_leading_date_belongs_to_wondering_and_the_question_remains_open(memo, phrases):
    request = replace(reading(memo), account_scope=True, diary_attention=True)
    messages = natural_reply.build_natural_reply_messages(request)
    assert '迷い' in messages[0]['content']
    fields = json.loads(messages[1]['content'])
    assert fields['考えたこと・感じたこと'] == memo
    assert '段ボール' in messages[1]['content']
    result = diary_resonance.receive(request, '段ボールを買いながら、昨日気づいたのですね。')
    assert result and not any(word in result for word in ('段ボール', '気づ', 'ながら'))
    assert result.index(phrases[0]) < result.index(phrases[1]) < result.index(phrases[2])


@pytest.mark.parametrize('when', ['今朝になってやっと', 'きょうようやく', '昨日ふと'])
def test_tentative_thought_alone_does_not_say_whether_it_is_still_unresolved(when):
    memo = f'{when}、誰かと話しているときも前から寂しかったのかもしれないって思った。'
    request = replace(reading(memo), account_scope=True, diary_attention=True)
    assert diary_accounts.project(request)
    result = diary_resonance.receive(request, '段ボールを買って、寂しさに気づいたのですね。')
    assert f'寂しかったのかもしれない、と{when}思った' in result
    assert '誰かと話しているときも' in result and '前から' in result
    assert not any(word in result for word in ('気づ', '分からない', 'まだ', '段ボール'))


@pytest.mark.parametrize('memo', [
    '昨日の朝、前から玄関が怖かったのかもと思った。まだ分からない。',
    '昨日、ずっと緊張してたのかもと思った。まだ分からない。',
    '昨日、駅前から緊張してたのかもと思った。まだ分からない。',
    '昨日、鈴の音を聞いて、前から緊張してたのかもと思った。まだ分からない。',
    '昨日、鈴が鳴ったとき、前から緊張してたのかもと思った。まだ分からない。',
    '昨日、姉が鈴を聞くと前から緊張してたのかもと思った。まだ分からない。',
    '昨日、ミナは前から緊張してたのかもと思った。まだ分からない。',
    '昨夜、前から緊張してたと話してたのかもと思った。まだ分からない。',
    '昨日、前から緊張してたのかもって思った。理由はまだ分からない。',
    '昨日、前から緊張してたのかなと思った。でも違った。',
    '昨日、前から緊張してたのかもって思った。まだ分からないと兄が言った。',
    '昨日、前から緊張してたのかもって思った。まだ分からない。訂正します。',
    '今朝、「昔から緊張してたのかな」と思った。まだ分からない。',
    '今朝、前から指示を聞いてたのかなと思った。まだ分からない。',
])
def test_ambiguous_date_speaker_or_scope_of_doubt_cannot_be_reassigned(memo):
    assert not diary_accounts.recollection({'memo': memo})
    assert not diary_resonance._unsettled_past({'memo': memo}, '昨日気づいたんですね。')


@pytest.mark.parametrize('action', [
    '鈴を鳴らした。', '音を録った。', '歩きながら考えた。', 'そのとき段ボールを買った。',
    '落ち着かなかったので、外へ出た。', 'その間に玄関を片付けた。',
])
def test_explicit_connection_with_the_action_keeps_the_joint_reading(action):
    memo = 'きのう、鈴の音がすると前から緊張してたのかもと思った。まだ分からない。'
    assert diary_accounts.project(reading(memo))
    assert not diary_accounts.project(reading(memo, action))
    assert not diary_resonance._unsettled_past({'memo': memo, 'memo_action': action}, '気づいたのですね。')


@pytest.mark.parametrize('activity', ['人に頼るのが', '人前で話すことが', '初めての場所に行くのが'])
def test_a_nominalized_action_is_not_a_different_speaker(activity):
    memo = f'今朝になってやっと、{activity}昔から怖かったのかもしれないって思った。'
    answer = diary_resonance._unsettled_past({'memo': memo, 'memo_action': '靴を磨いた。'}, '靴を磨きながら気づいたのですね。')
    assert answer and activity + '昔から怖かったのかもしれない' in answer
    assert '今朝になってやっと思った' in answer and '靴' not in answer and '気づ' not in answer
    for speaker in ('妹が', '彼は', 'コーチが'):
        assert not diary_accounts.recollection({'memo': memo.replace(activity, speaker + activity)})
