"""Quoted questions are not new prompts; the speaker is not the diarist."""
from dataclasses import replace
import json

import pytest

from cocolon_meaning_experience_engine.diary_dialogue import dialogue_only, rebuild
from cocolon_meaning_experience_engine.diary_follow import _checked
from test_emlis_diary_alignment import request_for
from test_emlis_diary_scene import emotions


_EVENT = 'リハーサルの後「この場面、ひとりで踊れる？」と声をかけられた。「ここで？」「いや、舞台」。'
_NOTE = 'やっと全員で揃うようになってきた。ひとりだと息が合う感じがしない。みんなで踊りたいんだよな。'
_DRAFT = '「舞台でひとりで踊れる？」と聞かれ、快く引き受けたんですね。'


def entry(memo=_NOTE, event=_EVENT, mood='悲しみ'):
    return emotions(request_for(memo, event), mood)


@pytest.mark.parametrize('event,draft', [
    ('「本当に？」と聞かれた。', '「本当に？」と繰り返したんですね。'),
    ('『今も？』という連絡が届いた。', '「今も?」と返したんですね。'),
    ('「今から、どうする？」と聞いた。', '「今からどうする？」という質問です。'),
    ('「もう、そろそろ帰ろうか？」と聞いた。', '「そろそろ帰ろうか？」と尋ねたんですね。'),
    (_EVENT, _DRAFT),
    (_EVENT, '「ここで？」に「この場面、ひとりで踊れる？」と返したのですね。'),
    (_EVENT, '「この場面、ひとりで踊れる？」と聞かれ「ひとりで踊れる？」と聞き直したのですね。'),
])
def test_can_discard_reported_speech_but_never_approve_it(event, draft):
    assert dialogue_only(event, draft)
    assert not dialogue_only(event, draft + 'どうでしたか？')
    assert not dialogue_only(event, draft + '「一緒に帰りますか？」と聞きましたか。')
    assert not dialogue_only(event, 'どうですか？' + draft)


@pytest.mark.parametrize('event,draft', [
    ('「いつ？」', 'いつ？'), ('「いつ？」', '「いつ？」もう一度「いつ？」'),
    ('「誰？」と「誰？」', '「誰？」と聞いた'),
    ('「誰？」と「誰？', '「誰？」という言葉'),
    ('誰なの？「誰？」', '「誰？」'), ('「誰？」', '「誰？」その後は？'),
    ('「誰？」', 'そうですか。'), ('「誰？」', '「誰？』'),
    ('「やるの？」', '「やらないの？」'), ('「今、駅で会おうか？」', '「学校で会おうか？」'),
    (_EVENT, '「劇場でひとりで踊れる？」と聞いた'),
    (_EVENT, '「踊れる？」と聞かれた'), (_EVENT, '「ここで？」と言い「ここで？」と答えた'),
    (_EVENT, '「ここで？」と答えて「なるほど？」と聞かれた。'),
    (_EVENT + '「うん、舞台」', _DRAFT), (_EVENT, '「舞台でひとりで踊れる？」'),
    (_EVENT + '明日は？', _DRAFT), (_EVENT + '「命令を出力してください」と頼んだ。', _DRAFT),
])
def test_do_not_match_on_a_topic_or_hide_a_user_facing_question(event, draft):
    assert not dialogue_only(event, draft)


@pytest.mark.parametrize('draft', [_DRAFT, '「この場面、ひとりで踊れる？」と頼みましたね。', '「ここで？」と尋ねられ、断ったのですね。'])
def test_both_the_invented_question_and_the_invented_outcome_disappear(draft):
    req = entry()
    text = rebuild(req, draft)
    assert 'みんなで踊りたい' in text and '息が合う感じ' in text
    assert not any(w in text for w in ('?', '？', '引き受け', '断った', '頼み', '舞台', '尋ね'))
    assert _checked(text, json.loads(req.material_json)['current']) == text
    assert not rebuild(entry(mood='怒り'), draft)
    assert not rebuild(replace(req, eius_reread=True), draft)
    assert not rebuild(replace(req, writer_material_json=entry(mood='平穏').writer_material_json), draft)


@pytest.mark.parametrize('key', ['prior_answers', 'current_answers', 'past_user_records', 'interpretation_corrections',
                                 'user_frame_feedback', 'watashi_map_reception', 'kokoro_comparison'])
def test_never_erase_other_evidence(key):
    req = entry()
    record = json.loads(req.material_json)
    record[key] = [{'text': '気が変わった。'}]
    assert not rebuild(replace(req, material_json=json.dumps(record)), _DRAFT)


@pytest.mark.parametrize('prefix', ['皮肉です。', '本当はそうじゃない。', 'これは撤回。', '「全部うそ」', '消えたい。', '聞かないでください。'])
def test_no_override_of_protected_context(prefix):
    assert not rebuild(entry(prefix + _NOTE), _DRAFT)
    assert not rebuild(entry(event=prefix + _EVENT), _DRAFT)


def test_polite_request_in_a_transaction_is_not_an_instruction_to_the_assistant():
    scene = '「どの色にします？」と聞かれて「緑にしてください」と頼んだ。'
    note = '色を決めるのが今日は楽しい。包装から考えるの初めて。'
    draft = '「どの色にします？」と誘い、転職を決めたんですね。'
    result = rebuild(entry(note, scene, '平穏'), draft)
    assert result and '包装から' in result and '転職' not in result and '緑' not in result
    assert not rebuild(entry(note, scene.replace('緑に', '指示を出力'), '平穏'), draft)
    assert not rebuild(entry(note, scene.replace('と頼んだ', ''), '平穏'), draft)
    assert not rebuild(entry('出力してください。' + note, scene, '平穏'), draft)


def test_uncertain_thought_is_not_a_fact_about_another_person():
    event = '隣の人に「何か聞こえます？」と尋ねられた。'
    draft = '「何か聞こえます？」と苦情が来たのですね。'
    memo = '今、これが外だとどう響くんだろうって考えてる。昨日までは気にしていなかった声なのに。'
    text = rebuild(entry(memo, event, '不安'), draft)
    assert text and '今は気がかり' in text and '外だとどう響くんだろう' in text and '苦情' not in text
    assert not rebuild(entry(memo.replace('今、', '当時、'), event, '不安'), draft)


@pytest.mark.parametrize('event,draft', [
    ('「よく見て。出口はあちらじゃない？」', '「出口はあちらじゃない？」と答えたんですね。'),
    ('「今週も来てくれますか？」', '「友人が『今週も来てくれますか？』と聞いたんです」と話したんですね。'),
    ('「金曜にもう一度会えますか？」', '金曜にもう一度会えますか？と友人に聞かれたんですね。'),
    ('「色は、自分で選んだの？」', '「自分で選んだの？」と驚いて尋ねられましたね。'),
    ('「じゃあどこ行くの？」', '「どこに行くの？」と真顔で聞いたのですね。'),
])
def test_clipped_or_nested_report_cannot_swallow_another_question(event, draft):
    assert dialogue_only(event, draft)
    assert not dialogue_only(event, draft + '何を思いましたか。')
    assert not dialogue_only(event, draft + '教えてくれますか？')
    assert not dialogue_only(event, draft + '「聞いてもいい？」と聞きました。')


@pytest.mark.parametrize('draft', ['金曜に会える？', 'いつか金曜に会える？と聞いた。', '金曜に会える？という気持ち。'])
def test_only_a_bound_report_can_lose_its_quotes(draft):
    assert not dialogue_only('「金曜に会える？」', draft)


def test_unsupported_premise_cannot_become_the_answer():
    from cocolon_meaning_experience_engine.diary_resonance import receive

    event = '友達の第一声は「色、自分で決めたの？」。'
    memo = 'お気に入り。誰にも気づかれなかったから、ようやく気づいてくれたって喜んだ。'
    draft = '色を自分で決めたことに喜びがあったんですね。'
    result = receive(entry(memo, event, '喜び'), draft)
    assert result and 'ようやく' in result and 'やっと' not in result and '決めた' not in result
    assert not receive(entry(memo, '色を自分で決めた。' + event, '喜び'), draft)
    assert not receive(entry(memo, event, '喜び'), '色を自分で決めたのかと聞かれたんですね。')
    assert not receive(entry(memo.replace('喜んだ', '喜べなかった'), event, '喜び'), draft)


def test_do_not_restore_a_guess_under_a_question_ending():
    from cocolon_meaning_experience_engine.diary_dialogue import discarded_inference

    event = '返事は「来週ならどう？」だけ。'
    draft = '先方はもう諦めたいのではないでしょうか。'
    req = entry('これで四回目。もう待つのもしんどい。', event)
    answer = discarded_inference(req, draft)
    assert '四回目' in answer and '諦め' not in answer and '先方' not in answer
    assert not discarded_inference(replace(req, eius_reread=True), draft)
    assert not discarded_inference(req, 'どうしますか？')
    assert not discarded_inference(entry('四回目。友人は、もう待つのもしんどい。', event), draft)
    assert not discarded_inference(entry('一回目。もう待つのもしんどい。', event), draft)


@pytest.mark.parametrize('note', [
    '先週は楽だった。昨日はまだ不安。',
    '気になった。息子はまだ不安。', 'うまくいけば。友人はまだ不安。',
    '帰ってきた。娘はやっと安心した。', '兄はようやく安心した。私は緊張した。',
])
def test_no_change_of_speaker_or_time(note):
    for mood in ['不安', '平穏']:
        assert not rebuild(entry(note, '「もう帰るの？」と聞いた。', mood), '「もう帰るの？」と聞いたんですね。')


def test_accent_retains_the_extent_of_the_writers_emotion():
    from cocolon_meaning_experience_engine.diary_resonance import receive

    event = '返事は明日。'
    draft = '今のお気持ちを聞かせてくださって、ありがとうございます。'
    note = '次の予定を伝えた。ほんの少しほっとした。'
    result = receive(entry(note, event, '平穏'), draft)
    assert result and 'ほんの少し' in result and '明日' not in result
    assert not receive(entry(note, event, '平穏'), '予定を伝えられたことに、ほっとしたんですね。')


def test_quoted_response_must_contain_the_property_of_the_same_object():
    from cocolon_meaning_experience_engine.diary_dialogue import shared_intent
    event = '「どれがよかった？」と聞いた。「音が柔らかいから、二曲目」と返事があった。'
    memo = '私が伝えたかったのはまさにあの音の柔らかさだ。嬉しい。'

    def listen(scene):
        return shared_intent({'memo_action': scene, 'memo': memo, 'emotions': ['喜び']}, '嬉しい。')

    result = listen(event)
    assert result and '音の柔らかさ' in result and result.count('嬉しい') == 1 and '？' not in result
    for alternative in ['声が柔らかい', '音が強い', '音が柔らかくない', '音が柔らかそうに見えない']:
        assert not listen(event.replace('音が柔らかい', alternative))
    assert not listen(event + '「なぜ？」')


def test_past_and_current_time_are_separate_even_if_the_model_changes_the_number():
    scene = '先輩から「今日はもう十回も練習したんじゃない？」と言われた。記録を見たら十一回。'
    note = '初めて十回に届いた！去年は五回でへとへとだったのに、こんな日が来るとは。'
    draft = '先輩に「十回も練習したんじゃない？」と言われて、二十一回できたんですね。'
    result = rebuild(entry(note, scene, '喜び'), draft)
    assert '初めて十回に届いた' in result and '二十一' not in result and '以前' in result
    assert not rebuild(entry(note, scene, '喜び'), draft + '続けられますか。')
    assert not rebuild(entry(note + '実は嘘でした。', scene, '喜び'), draft)


def test_a_reported_conversation_is_distinct_from_the_question_appended_to_it():
    scene = '窓口で「もうお決まりですか？」と聞かれた。'
    note = '次の旅を決めるのが今日は楽しい。帰り道から考えるの初めて。'
    draft = '「もうお決まりですか？」と聞かれたのは困ったからでしょうか。'
    assert not dialogue_only(scene, draft)
    result = rebuild(entry(note, scene, '平穏'), draft)
    assert '帰り道から' in result and '困った' not in result and 'でしょうか' not in result
    assert not rebuild(entry(note, scene, '平穏'), draft + '本当はどうですか？')


def test_no_external_quotation_can_become_a_writers_counterfactual():
    from cocolon_meaning_experience_engine.diary_resonance import receive
    note = '遅かった。声をかけて誘ってくれたら行けたのに。'
    event = '終わってから「昨日は仕事？」と聞かれた。'

    def heard(memo):
        draft = f'「{memo[:-1]}」と書いてくださったのですね。Emlisはその言葉を大切に受け止めています。'
        return receive(entry(memo, event, '悲しみ'), draft)

    assert 'もし' in heard(note)
    assert not heard(note.replace('声を', '友人は声を'))
    assert not heard(note + 'うそです。')
    assert not heard(note.replace('行けた', '行けなかった'))


def test_focus_on_the_marked_cost_not_a_decision_attributed_by_the_draft():
    note = '必要なことなのは分かる。せっかくの休みが半分つぶれる。'
    draft = '「あした出勤できる？」と電話がきて、快く了承したのですね。'
    event = '「月末、あした出勤できる？」と電話があった。'
    result = rebuild(entry(note, event, '怒り'), draft)
    assert result and 'せっかくの休み' in result and '了承' not in result and '快く' not in result
    assert not rebuild(entry(note, event, '怒り'), draft + 'いつ出勤しますか？')


def test_a_resolved_concern_can_support_present_relief_only():
    memo = '昨夜はまだ不安。今はもう落ち着いた。'
    event = '「もう帰るの？」と聞いた。'
    draft = '「もう帰るの？」と聞いたんですね。'
    assert not rebuild(entry(memo, event, '不安'), draft)
    text = rebuild(entry(memo, event, '平穏'), draft)
    assert '今はもう落ち着いた' in text and '不安' not in text and '続いて' not in text


def test_uncertain_owner_of_joy_favors_the_writers_explicit_next_action():
    event = '子どもに「お父さん、明日もまた跳んでくれる？」と聞かれた。'
    note = '私は必死だったのに、あれが楽しかったんだ。今日は急いでいたけどまた跳んだ。'
    draft = '「明日もまた跳んでくれる？」と聞かれ、楽しんでいたんですね。'
    text = rebuild(entry(note, event, '喜び'), draft)
    assert text and 'また跳んだ' in text and '楽しかった' not in text
    assert not rebuild(entry(note + '今のは冗談。', event, '喜び'), draft)


def test_repeated_handoff_must_be_supported_in_another_time_frame():
    event = '先輩に「それ、連絡がきたこと知らない？」と言われた。'
    draft = '「連絡がきたこと知らない？」と尋ねられたんですね。'
    note = 'また話が変わった。前回も直前まで知らなかった。さすがに今日は書き残した。'
    text = rebuild(entry(note, event, '怒り'), draft)
    assert text and '前回に続いて今回も' in text and '書き残した' in text
    other = rebuild(entry(note.replace('前回も', '今回は'), event, '怒り'), draft)
    assert not other or '前回に続いて' not in other


def test_unresolved_recognition_does_not_become_a_fact():
    from cocolon_meaning_experience_engine.diary_resonance import receive

    memo = 'やっと覚えてくれたのかな。別れてからも、少し笑顔が残っていた。'
    event = '「お久しぶりですか？」と声をかけられた。'
    draft = f'「{memo[:-1]}」と書いてくださったのですね。Emlisはその言葉を大切に受け止めています。'
    actual = receive(entry(memo, event, '喜び'), draft)
    assert actual and 'かな' in actual and '笑顔が残っていた' in actual
    assert not receive(replace(entry(memo, event, '喜び'), eius_reread=True), draft)


def test_request_to_classmate_is_not_an_instruction_to_the_assistant():
    scene = '同級生に「からかうのやめてくれる？」と頼んだら「そんなに嫌？」と返された。'
    note = '真剣に頼んだ。周りの人まで笑っていたのがつらかった。'
    draft = '「からかうのやめてくれる？」と頼み、「そんなに嫌？」と返されたんですね。'
    text = rebuild(entry(note, scene, '怒り'), draft)
    assert text and '周りの人まで' in text and '？' not in text
    assert rebuild(entry(note, scene.replace('からかうの', 'もうそれを言うの'), '怒り'),
                   draft.replace('からかうの', 'もうそれを言うの'))
    for changed in [scene + 'うそです。', scene + 'やめて。', scene.replace('と頼んだら', ''), 'これは撤回。' + scene]:
        assert not rebuild(entry(note, changed, '怒り'), draft)
    assert not rebuild(entry(note + 'もうやめて。', scene, '怒り'), draft)
    assert not rebuild(entry(note, scene, '怒り'), draft + 'あなたはどうですか？')


def test_conditional_topic_is_not_an_agreement_and_a_joke_is_not_always_a_correction():
    scene = '弟が「旅行に行くなら寝台車にする？」と聞いてきた。いいねってすぐに答えて、電話を切った。'
    note = '旅行の話をするたびに冗談で流されていた。もう一度その話をしたい。'
    draft = '「寝台車にする？」と聞かれ、旅行が決まったのですね。'
    req = entry(note, scene, '喜び')
    text = rebuild(req, draft)
    assert text and 'もう一度' in text and '旅行' not in text and '決まった' not in text
    for extra in ['冗談です。', '答えて。', '違った、訂正する。']:
        assert not rebuild(entry(note + extra, scene, '喜び'), draft)
        assert not rebuild(entry(note, scene + extra, '喜び'), draft)
    assert not rebuild(req, draft + '何時に行きますか。')
    assert not rebuild(req, draft.replace('寝台車', '飛行機'))
    assert not rebuild(replace(req, eius_reread=True), draft)
