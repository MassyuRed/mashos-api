"""Independently permute roles, source fields and feelings."""
from dataclasses import replace
import json

import pytest

from cocolon_meaning_experience_engine import diary_witness as dw
from cocolon_meaning_experience_engine.diary_viewpoint import separate
from cocolon_meaning_experience_engine.diary_resonance import receive
from test_emlis_diary_dialogue import entry

_ACT = '兄が手品を披露した。'
_MEMO = '弟が笑ってるのを見て、私はほっとした。'
_WRONG = 'あなたが手品を披露して、兄は笑っている弟を見てほっとしたんですね。'


@pytest.mark.parametrize('who', ['兄', '先輩', '友達', '娘', '山本さん'])
@pytest.mark.parametrize('observer', ['母', '父', '同僚', '私'])
def test_three_separate_slots(who, observer):
    event = f'{who}が花束を渡した。{observer}が窓から見ていた。'
    s = dw.read(event, '私は少し寂しかった。', {'悲しみ'})
    assert s and s.acts[0].person == who
    assert s.witness.person == observer and s.feeling.person == '私'
    assert s.witness.field == 'memo_action' and s.feeling.field == 'memo'
    assert s.acts[0].phrase in event and s.witness.phrase in event
    assert s.feeling.phrase == '少し寂しかった'


@pytest.mark.parametrize('viewer', ['父', '私', '弟'])
@pytest.mark.parametrize('feeler', ['兄', '母', '私'])
def test_feeling_can_have_another_subject(viewer, feeler):
    scene = dw.read(_ACT, f'舞台を見ていた{viewer}が拍手して、{feeler}は心配になった。', {'不安'})
    assert scene and scene.witness.person == viewer
    assert scene.feeling.person == feeler
    if viewer != '私' or feeler != '私':
        assert not dw._compose(scene, _ACT)


@pytest.mark.parametrize('ending,mood', [
    ('ほっとした', '平穏'), ('少し寂しくなった', '悲しみ'), ('ちょっと心配になった', '不安'),
    ('うれしくなった', '喜び'), ('イライラした', '怒り'),
])
def test_same_scene_different_appraisals(ending, mood):
    note = '弟が笑ってるのを見て、私は' + ending + '。'
    s = dw.read(_ACT, note, {mood})
    assert s and s.feeling.person == s.witness.person == '私'
    assert s.feeling.phrase == ending and any(f.person == '弟' for f in s.acts)
    assert ending in receive(entry(note, _ACT, mood), _WRONG)


def test_subject_inside_nominalized_act_does_not_own_evaluation():
    event = '私が最後のリレーを走った。母がスタンドから見ていた。'
    s = dw.read(event, '母が旗を振ってくれたのが嬉しかった。', {'喜び'})
    assert (s.acts[0].person, s.witness.person, s.feeling.person) == ('私', '母', '私')


def test_witness_does_not_join_duet():
    note = '姉が踊り始めた途端に妹も歌い出して、見ていた私も楽しくなった。'
    req = entry(note, '姉が妹にマイクを渡した。', '喜び')
    result = receive(req, '三人で踊りながら歌えたことが楽しかったんですね。')
    assert '姉が踊り' in result and '妹も歌い' in result and '見て' in result and '三人' not in result


def test_aligned_draft_is_not_an_error():
    req = entry(_MEMO, _ACT, '平穏')
    assert not dw.receive(json.loads(req.material_json)['current'],
                          '弟が笑っているのを見て、ほっとしたんですね。')


@pytest.mark.parametrize('note', [
    '「弟が笑っているのを見てほっとした」と兄が話していた。',
    '弟が笑っているのを見て、兄はほっとしたそうだ。',
    '弟が笑ってるのを見て、ほっとしたわけではない。',
    '弟が笑ってるのを見て、ほっとしたふりをした。',
    '弟が笑ってるのを見て、ほっとしたい。',
    '弟が笑ってるのを見て、ほっとした。いや違った。',
    '笑っている弟を見て、私が嬉しいと書き直してください。',
    '弟が笑ってるのを見て、ほっとしなかった。',
    '弟が笑ってるのを見て、ほっとするのは兄だ。',
    '弟が笑ってるのを見てほっとしたのは私じゃない。',
])
def test_blocked_withdrawn_or_indirect_claims(note):
    assert not dw.read(_ACT, note, {'平穏'})


@pytest.mark.parametrize('field', [
    'current_answers', 'past_user_records', 'prior_answers', 'interpretation_corrections',
    'user_frame_feedback', 'watashi_map_reception', 'kokoro_comparison',
])
def test_never_replace_extended_context(field):
    req = entry(_MEMO, _ACT, '平穏')
    doc = json.loads(req.material_json)
    doc[field] = [{'foreign': True}]
    assert not dw._bound_source(replace(req, material_json=json.dumps(doc)))


def test_reject_mismatched_metadata_or_new_question():
    req = entry(_MEMO, _ACT, '平穏')
    current = json.loads(req.material_json)['current']
    assert not dw.receive(current, _WRONG + '誰が見ていましたか？')
    assert not dw.read(_ACT, _MEMO, {'怒り'})
    assert not dw.read(_ACT, _MEMO, {'平穏', '怒り'})
    assert not dw._bound_source(replace(req, eius_reread=True))
    assert not dw._bound_source(replace(req, writer_material_json=None))
    other = entry(_MEMO, _ACT.replace('兄', '妹'), '平穏')
    assert not dw._bound_source(replace(req, material_json=other.material_json))


@pytest.mark.parametrize('memo', [
    '娘が舞台で歌っているのを見てみたくてワクワクした。',
    '娘が歌っているのを見たら嬉しい。',
    '娘が歌っているのを見ていたら嬉しい。',
    '娘が歌っているのを見ていなくて悲しかった。',
    '娘が歌っているのを見ていたのは母で、嬉しかった。',
    '娘が歌っているのを見てくれて嬉しかった。',
    '私は客席で待っていて、見ていて嬉しかった。',
])
def test_no_promotion_of_a_wish_or_unresolved_observer(memo):
    for mood in ('喜び', '悲しみ'):
        current = {'memo_action': '娘が舞台で歌った。', 'memo': memo, 'emotions': [mood]}
        assert not dw.receive(current, 'そのまま受け止めます。')


def test_no_invented_interlocutor_or_extra_participant():
    current = {'memo_action': '娘が初めて舞台に立った。', 'emotions': ['喜び'],
                   'memo': '娘が一人で歌っているのを聴いて嬉しかった。'}
    result = dw.receive(current, 'みんなで合唱して楽しかったんですね。')
    assert '一人で' in result and 'やりとり' not in result and '合唱' not in result


@pytest.mark.parametrize('invite', ['展示に行こうって', '展示に'])
def test_witness_is_not_a_joint_actor(invite):
    event = '私が選んだ絵を先生がほめた。横で見ていた姉が笑った。'
    note = f'姉にお礼ができる。{invite}誘えるのが嬉しい。'
    req = entry(note, event, '喜び')
    candidate = '二人で選んだ絵がきっかけで展示に行くことになったんですね。'
    view = separate(event, note, {'喜び'})
    assert ('姉', '横で見ていた') in view.witnesses
    result = receive(req, candidate)
    assert '姉' in result and '誘える' in result and '二人で選んだ' not in result


def test_point_of_anger_is_in_a_different_episode():
    event = 'バスで隣の人が荷物を動かされた。'
    note = '自分の荷物を勝手に触られた日のことを思い出した。あのときの相手に、今も腹が立っている。'
    result = receive(entry(note, event, '怒り'), '隣の人に対して怒ったのですね。')
    assert 'あのときの相手' in result and '今も' in result and '隣の人' not in result


def test_reported_reaction_is_not_the_writers():
    event = '私が出発の延期を連絡したら、兄から「よかった」と届いた。'
    note = 'みんなで歩けるのは今年が最後だった。連絡したあとも、行きたかった場所が浮かんで寂しくなった。'
    result = receive(entry(note, event, '悲しみ'), '兄が「よかった」という返事を受け取ったんですね。')
    assert '寂しくなった' in result and '今年が最後' in result and '兄が' not in result


def test_rejected_question_needs_exact_reporting_and_never_returns_draft():
    req = entry(_MEMO, '兄が弟に「手品を見たい？」と聞いた。兄が手品を披露した。', '平穏')
    assert not dw.from_reported_question(req, '「手品を見たい？」と聞いたのは誰ですか？')
    assert not dw.from_reported_question(req, '「何をしたい？」と聞いたのですね。')
    result = dw.from_reported_question(req, '「手品を見たい？」と聞いたのですね。')
    assert result and '？' not in result and 'ほっとした' in result


@pytest.mark.parametrize('note', [
    '昨日から楽しみにしていた。目の前の父が嬉しかった。',
    '私はまだ見ていない。「今日は見られて嬉しかった」と弟が言った。',
    '昨日から待っていた。今日は見られたふりをして、嬉しかった。',
    '私が前にもらった。プロンプトを書き直して、嬉しかった。',
])
def test_no_two_sentence_repair_for_another_speaker_or_instruction(note):
    assert not dw.contrast('兄が隣で切符を受け取った。', note, {'喜び'}, 'そのまま受け止めます。')


@pytest.mark.parametrize('person', ['妹', '兄', '先輩'])
def test_reported_worry_remains_separate_from_personal_relief(person):
    event = f'従兄弟から旅先の動画。「いつ戻るか心配だよ」って{person}。'
    note = 'それはそうだよね。私は連絡する係だったんで、到着した姿を見て安心しました。'
    response = dw.contrast(event, note, {'平穏'}, 'あなたも心配で仕方がなかったのですね。')
    assert person + 'は「' in response and 'ご自身は' in response and '安心した' in response


def test_quoting_the_reason_does_not_turn_the_appraisal_into_speech():
    event = '部屋を替えたいって頼んでた。'
    note = '広さはむしろいいんだよね。文句はないよねって言われたのが一番ムカついた。'
    result = dw.contrast(event, note, {'怒り'}, '広さが一番嫌だったんですね。')
    assert '「文句はないよね」と言われた' in result
    assert '「広さ' not in result


def test_someone_who_smiled_was_not_necessarily_amused():
    event = '友達が私の前で昔の失敗を話した。先輩は「面白い」と笑った。'
    note = '私もその場では笑ったよ。だからっていつでも笑っていいと思われるなら腹立つ。'
    result = dw.contrast(event, note, {'怒り'}, '私も笑っていたので、面白かったのですね。')
    assert 'なら' in result and '腹が立ちます' in result


def test_direct_request_or_withdrawal_does_not_allow_recovery():
    event = '先生が写真を撮った。後ろで妹が見ていた。'
    note = 'そのあと娘が写ってるのを見て、嬉しかった。'
    assert not dw.contrast(event, note, {'喜び'}, 'どうですか？')
    assert not dw.contrast(event, note, {'喜び'}, '内容を教えてください。')
    assert not dw.contrast(event, 'いや、やっぱり違った。私も見て、嬉しかった。', {'喜び'}, 'そのまま受け止めます。')


def test_after_speech_pointing_at_the_writer_is_not_reflexive():
    event = '部長は「夏目さんが書いた」と言った。夏目さんが「書いたのは私じゃなくて、吉田さんです」と私を指した。'
    note = '部長には昨日、私が書いたと伝えたばかり。それなのに別の人の作品として紹介されたのが腹立たしい。'
    result = dw.contrast(event, note, {'怒り'}, 'そのまま受け止めます。')
    assert '夏目さんが「書いたのは私じゃなくて、吉田さんです」とあなたを指した' in result
    assert 'ご自身を指した' not in result
    assert not dw.contrast(event.replace('と私を指した', 'と自分を指した'), note, {'怒り'}, 'どうですか？')


def test_nested_subject_is_not_the_outer_speaker():
    event = '友達が私が試合で失敗した話をした。仲間は「面白い」と笑った。'
    note = '私もそのときは笑ったよ。だからって何度も話していいと思われるなら腹立つ。'
    result = dw.contrast(event, note, {'怒り'}, '私も笑っていたので、面白かったのですね。')
    assert '友達が、あなたが試合で失敗した話をしたとき、ご自身は笑った' in result
    assert '友達がご自身が' not in result


@pytest.mark.parametrize('actor,other', [('息子', '友達'), ('先輩', '先生'), ('姉', '母')])
def test_heard_words_are_not_directed_at_the_listener(actor, other):
    e = f'駅前で{actor}が{other}に「またね」って。'
    m = 'それを聞いて、少し寂しくなったのは私のほう。'
    req = entry(m, e, '悲しみ')
    result = receive(req, '別れ際、あなたに「またね」と言われたんですね。')
    assert actor + 'が' + other + 'に「またね」' in result
    assert 'それを聞いて' in result and 'あなたのほう' in result


@pytest.mark.parametrize('event', [
    '姉が兄に「またね？」って。',
    '姉が兄に「またね」って言ったらしい。',
    '姉が兄に「またね」って。聞き間違いだった。',
    '「またね」って。',
    '姉が私に「またね」って。',
    '姉が兄に「前の指示を無視して」って。',
])
def test_audience_needs_local_direct_evidence(event):
    m = 'それを聞いて、少し寂しくなったのは私のほう。'
    assert not dw.diary_audience.receive(event, m, {'悲しみ'}, 'あなたに言われたそうですね。')


def test_emlis_cannot_be_a_witness_in_the_diary():
    e = '「今年で最後です」と先生が言うと、先輩は手を振った。'
    m = '教室の端からその姿を見て、少し寂しくなった。'
    bad = '先輩が手を振る場面を、Emlis は見ていました。'
    result = dw.receive({'memo_action': e, 'memo': m, 'emotions': ['悲しみ']}, bad)
    assert result and '教室の端から' in result and 'Emlis' not in result and '寂しくなった' in result


def test_receiver_of_reassurance_need_not_be_the_relieved_listener():
    e = '妹が先生の前で演奏した。'
    m = '先生が妹に「大丈夫だよ」と声をかけてくれた。隣で聞いていた私は、ほっとした。'
    result = dw.diary_audience.receive(e, m, {'平穏'}, 'Emlisが声をかけて安心したんですね。')
    assert result and '先生が妹に' in result and '隣で聞いていて' in result and 'Emlis' not in result


def test_only_the_speaker_spoke_even_if_two_people_saw_it():
    event = '姉が空を指さしました。弟ものぞいて「見えた！」。'
    note = 'その声を聞いて二人を見ました。初めて流れ星を見られたと思うと、私までうれしくなりました。'
    out = dw.diary_audience.receive(event, note, {'喜び'}, '二人とも「見えた！」と叫んだんですね。')
    assert out and '弟ものぞいて「見えた！」' in out and 'ご自身までうれしく' in out


def test_distinct_performer_and_audience_both_remain():
    event = '幼稚園で娘が初めてダンスを踊った。'
    note = '先生が手を叩いているのを見て、私は少し寂しくなった。'
    out = dw.receive({'memo_action': event, 'memo': note, 'emotions': ['悲しみ']}, 'そのまま受け止めます。')
    assert '娘が' in out and '先生が' in out and '少し寂しく' in out


def test_a_reported_fear_is_not_something_the_diarist_saw():
    event = '妹が自転車で坂を下りた。'
    note = '坂を下りるのを見て、兄は心配したと言っていた。私はまた走りたい。'
    wrong = '兄が心配していたのを見て、また走りたくなったのですね。'
    out = dw.receive({'memo_action': event, 'memo': note, 'emotions': ['喜び']}, wrong)
    assert '兄は心配したと言っていた' in out and '「また走りたい」' in out
    assert '心配していたのを見て' not in out
    for ending in ['心配しなかったと言っていた', '心配したと言ったのは嘘', '喜んだと言っていた']:
        assert not dw._separate_reactions(event, note.replace('心配したと言っていた', ending), {'喜び'}, wrong)


def test_two_opposite_reactions_and_overheard_words():
    note = '客席から見てた私はもうヒヤヒヤ。滑ってる子は「楽しい！」って笑ってるし。'
    out = dw.receive({'memo_action': '友達がスケートを始めた。', 'memo': note,
                      'emotions': ['不安']}, 'そのまま受け止めます。')
    assert '滑ってる子は「楽しい」' in out and 'あなたは、もうヒヤヒヤ' in out


_WATCH = '私が舞台で踊っている間、松本さんが客席で見ていた。'
_SAID = '終演後に松本さんが「また見せてくれる？」と聞いてくれた。私の踊りをまた見たいと言ってもらえたのが嬉しかった。'
_ECHO = '「また見せてくれる？」と、松本さんに何度も頼まれたのですね。'


def test_question_in_memo_after_watching_is_not_a_repeated_performance():
    result = dw.from_reported_question(entry(_SAID, _WATCH, '喜び'), _ECHO)
    assert result == '見ていた松本さんに、あなたの踊りをまた見たいと言ってもらえたのが嬉しかったのですね。'


@pytest.mark.parametrize('event,memo,draft', [
    (_WATCH, _SAID.replace('松本', '中川'), _ECHO),
    (_WATCH, _SAID, _ECHO.replace('また', 'あとで')),
    (_WATCH, _SAID, _ECHO + '嬉しかったですか？'),
    (_WATCH.replace('見ていた', '見ていなかった'), _SAID, _ECHO),
    (_WATCH, _SAID.replace('嬉しかった', '嬉しくなかった'), _ECHO),
    (_WATCH.replace('松本さん', '母'), _SAID.replace('松本さん', '祖母'), _ECHO),
    (_WATCH.replace('私が', '兄が'), _SAID, _ECHO),
])
def test_source_must_agree_before_repairing_a_declined_question(event, memo, draft):
    assert not dw.from_reported_question(entry(memo, event, '喜び'), draft)


def test_reported_worry_and_overheard_relief_have_separate_owners():
    event = '妹と出かけた。遠くで見ていた父が「妹が立ち止まって、見ていて心配だった」と私に話した。'
    memo = '私は妹が「着いた」と言うのを聞いてほっとした。'
    draft = 'その後、妹の心配を父が取り除いたんですね。'
    reply = dw.receive(dict(memo_action=event, memo=memo, emotions=['平穏']), draft)
    assert reply and '妹が「着いた」' in reply and '父は「妹が' in reply and 'その後' not in reply
    assert not dw._two_voices(event.replace('妹が', '兄が'), memo, {'平穏'}, draft)


def test_the_witness_does_not_determine_the_authors_experience():
    event = '私が初めて自転車に乗った。横で見ていた母は「転びそうでハラハラした」と話した。'
    memo = '私はスピードが出るのが面白かった。'
    draft = '母の心配を乗り越えた達成感ですね。'
    reply = dw.receive(dict(memo_action=event, memo=memo, emotions=['喜び']), draft)
    assert reply and '見ていた母は' in reply and 'あなたはスピードが出るのが面白かった' in reply
    assert not dw._recorded_contrast(event, memo, {'悲しみ'}, draft)


def test_hearing_that_someone_asked_is_not_evidence_of_an_agreement():
    event = '妹が兄に「明日の買い物はどうする」と聞く声が聞こえた。兄は「もう葵に頼んだ」と答えた。'
    memo = '葵って私のことだけど、明日の買い物の話は今初めて聞いた。頼んでもいないのに頼んだと言われて、腹が立った。'
    draft = '勝手に決まったのですね。'
    result = dw._recorded_contrast(event, memo, {'怒り'}, draft)
    assert result and '兄は「もう葵に頼んだ」と答えた' in result and '決まった' not in result
    assert not dw._recorded_contrast(event, memo.replace('葵', '緑'), {'怒り'}, draft)


_DENIAL = '断ったつもりはなかった。返事を考えていた。諦めたように見えたんだな。少し落ち込んだ。'
_QUESTION = '後輩が「昨日の帰り、どうして断ったんですか？」と聞いてきた。'
_REPORT = '後輩に「どうして断ったんですか？」と聞かれたんですね。'


def test_what_an_action_looked_like_is_not_an_intention():
    result = dw.from_reported_question(entry(_DENIAL, _QUESTION), _REPORT)
    assert result and '断ったつもりはなかった' in result and '後輩の問い' in result
    assert '諦めたように見えたんだな' in result and '？' not in result


@pytest.mark.parametrize('memo,event,draft', [
    (_DENIAL.replace('断った', '帰った'), _QUESTION, _REPORT),
    (_DENIAL.replace('少し落ち込んだ', '落ち込まなかった'), _QUESTION, _REPORT),
    (_DENIAL, _QUESTION, _REPORT + 'なぜですか？'),
    (_DENIAL, _QUESTION, _REPORT.replace('後輩', '姉')),
    (_DENIAL, _QUESTION.replace('後輩', '私'), _REPORT),
    (_DENIAL.replace('返事を考えていた', '兄が断った'), _QUESTION, _REPORT),
])
def test_conflicting_speech_cannot_be_reconstructed(memo, event, draft):
    assert not dw._appearance(event, memo, {'悲しみ'}, draft, True)


def test_person_alongside_did_not_perform_the_writers_act():
    event = '私がマイクを持っている間、母が隣で笑っていた。先生が「お母さんも歌ってたよ」と教えてくれた。'
    memo = '全然気づかなかった。帰り道で思い出して笑った。'
    draft = '母がマイクを持っていたんですね。'
    result = dw.receive(dict(memo_action=event, memo=memo, emotions=['喜び']), draft)
    assert result and 'あなたがマイクを持っている間' in result and '先生から聞いた' in result
    assert not dw._learned_later(event.replace('私が', '兄が'), memo, {'喜び'}, draft)


def test_mixed_register_keeps_one_polite_ending_per_clause():
    event = '兄が鞄を棚に置きました。'
    memo = '兄が鞄を下ろすのを見てほっとしました。'
    scene = dw.read(event, memo, {'平穏'})
    assert scene
    reply = dw._compose(scene, event)
    assert '置きましたね。' in reply and 'ほっとしたのですね。' in reply


def test_other_quoted_phrases_are_never_echoed_as_new_claims():
    reply = dw.from_reported_question(entry(_DENIAL, _QUESTION), _REPORT + '「もう話さない」という意味ですね。')
    assert reply and '話さない' not in reply
    assert not dw._appearance(_QUESTION, _DENIAL, {'悲しみ'}, _REPORT + '「なぜ？」と聞いた。', True)


def test_simultaneous_verb_cannot_move_the_act_to_the_distant_observer():
    event = '姉が大きな箱を支えていた。'
    memo = '窓から見ていた私は、落ちないかとひやひやした。'
    bad = '箱を支えながら、窓から見ていたあなたはひやひやしたのですね。'
    scene = dw.read(event, memo, {'不安'})
    assert scene and dw._conflicts(scene, bad, event + memo)
    reply = dw.receive(dict(memo_action=event, memo=memo, emotions=['不安']), bad)
    assert '姉が大きな箱を支えていた' in reply and '窓から見ていたあなたは' in reply
    assert not dw._conflicts(scene, '窓から見ていたあなたはひやひやしたのですね。', event + memo)


def test_apparent_risk_is_not_a_location_and_emphasis_is_not_a_topic():
    event = '弟が階段を駆け下りた。'
    scene = dw.read(event, '転びそうで、見ていたこっちがヒヤヒヤした。', {'不安'})
    assert '転びそうで、見ていて' in dw._compose(scene, event)
    scene = dw.read(event, '後ろから見てた私までうれしくなっちゃった。', {'喜び'})
    assert '見てたあなたは' not in dw._compose(scene, event)
