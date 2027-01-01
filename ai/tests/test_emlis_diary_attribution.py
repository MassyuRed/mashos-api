"""Distinguish a report, an authored reason, and an interpretation of either."""
from dataclasses import replace
import json

import pytest

from cocolon_meaning_experience_engine import diary_attribution as attribution
from cocolon_meaning_experience_engine.natural_reply import NaturalReplyInput
from test_emlis_diary_attention import _writer


def _request(memo, action='', mood='喜び', *, degree='medium', **sources):
    writer = _writer(memo, action)
    metadata = writer['records'][0]['metadata']
    metadata.update(emotions=[mood], emotion_details=[dict(type=mood, strength=degree)])
    current = dict(metadata, memo=memo, memo_action=action)
    return NaturalReplyInput('test', json.dumps(dict(current=current, **sources)),
        writer_material_json=json.dumps(writer), polite_observation=True)


@pytest.mark.parametrize('event,added', [
    ('棚に新しい本を並べた。', '新しい本を棚に並べて、穏やかな時間を過ごせているのですね。'),
    ('夜、風呂を掃除した。', '風呂の掃除にも心の余裕がつながっているようです。'),
    ('切手を買った。', 'その安心が切手を買う日常にもつながっているようですね。'),
])
def test_the_same_mood_cannot_be_moved_to_another_time_or_activity(event, added):
    req = _request('昨日は電話がこなくて心配だった。今朝は返事が来てほっとした。', event)
    clean = '今朝、返事が来てほっとしたんですね。'
    fixed = attribution.review(req, clean + added)
    assert all(x in fixed for x in ('昨日', '電話', '心配', '今朝', '返事', 'ほっと'))
    assert not any(x in fixed for x in ('掃除', '切手', '本を', '余裕', '時間'))
    assert attribution.review(req, clean) is None
    assert attribution.review(req, fixed) is None


def test_an_explicit_connection_survives():
    hope = '審査の結果が出た。次に進めるのがうれしい。'
    event = '駅前で花を買った。'
    draft = '次に進めるのがうれしくて、花を買ったのですね。'
    fixed = attribution.review(_request(hope, event), draft)
    assert '次に進める' in fixed and 'うれし' in fixed and '花' not in fixed
    assert attribution.review(_request(hope + 'お祝いに花を買った。', event), draft) is None
    linked = _request('水筒を洗っているうちに、少し落ち着いた。', '水筒を洗った。', '平穏')
    clean = '水筒を洗ううちに、少し落ち着いたのですね。'
    assert attribution.review(linked, clean) is None
    assert attribution.review(linked, clean + '穏やかな時間が流れていたのですね。') == (
        '水筒を洗っているうちに、少し落ち着いたんですね。')


@pytest.mark.parametrize('speaker', ['友人', '同僚', '妹', '姉', '田中さん'])
def test_the_other_speaker_does_not_explain_how_the_author_came_to_a_preference(speaker):
    heard = speaker + 'が『以前は苦手だったのかも』と話した。'
    req = _request(heard + '私は運転が好き。', '車で迎えに来てもらった。')
    guess = 'その言葉を聞いて、運転が好きな自分について考えたのですね。'
    fixed = attribution.review(req, guess)
    assert '以前は苦手だったのかも' in fixed and '私は運転が好き' in fixed
    assert '考え' not in fixed and '聞いて' not in fixed
    assert attribution.review(_request(heard + '私は運転が好きな自分について考えた。'), guess) is None
    retained = _request(heard + 'その言葉がずっと心に残っている。')
    assert 'ずっと心に残っている' in attribution.review(retained, '心に深く残る印象深い言葉だったんですね。')


def test_do_not_rank_two_emotions_from_two_selections():
    req = _request('先輩が「うまくいくよ」と言った。私は明日の試合が楽しみ。道に迷わないかだけが心配。')
    fixed = attribution.review(req, '明日の試合は、楽しさと不安が同じくらいですね。')
    assert '試合が楽しみ' in fixed and '道に迷わないかだけが心配' in fixed
    assert '同じくらい' not in fixed


@pytest.mark.parametrize('level', ['weak', 'medium', 'strong'])
def test_intensity_is_not_an_extra_fact(level):
    phrase = '使ってもらえたのがうれしい。'
    draft = '使ってもらえたのが、とてもうれしいですね。'
    result = attribution.review(_request(phrase, degree=level), draft)
    assert result == draft.replace('とても', '')
    assert attribution.review(_request('使ってもらえたのがとてもうれしい。', degree=level), draft) is None
    for draft in ['Emlisもとてもうれしいです。', '「とてもうれしい」と言われたのですね。']:
        assert attribution.review(_request(phrase, degree=level), draft) is None


@pytest.mark.parametrize('context', ['current_answers', 'interpretation_corrections'])
def test_earlier_ai_words_cannot_justify_an_extra_claim_but_explanations_can(context):
    def req(extra):
        row = (dict(text=extra, ai_question_context='穏やかな時間でしたか？') if context == 'current_answers'
               else dict(user_explanation=extra, target_ai_interpretation='穏やかな時間を過ごしたのですね。'))
        source = _request('面接の結果が気になる。', '古本を整理した。', '不安', **{context: [row]})
        return replace(source, eius_reread=context == 'interpretation_corrections')
    clean = '面接の結果について、連絡を待っているんですね。'
    added = '古本を整理して穏やかな時間が流れたのですね。'
    assert attribution.review(req('連絡を待っている。'), clean + added) == clean
    assert attribution.review(req('古本を整理して穏やかな時間が流れた。'), clean + added) is None
    assert attribution.review(req('前回は不採用だった。'), clean + added) is None
    assert attribution.review(req('連絡を待っている。'), clean + '古本を整理して穏やかな時間が流れたわけではないのですね。') is None


@pytest.mark.parametrize('scope', ['past_user_records', 'prior_answers', 'user_frame_feedback',
                                  'watashi_map_reception', 'kokoro_comparison'])
def test_another_source_is_not_silently_rewritten_as_a_single_record(scope):
    memo = '来月の旅行が気になる。'
    action = 'レコードを買った。'
    draft = '旅行のことが気になるなかで、レコードを買ったのですね。'
    req = _request(memo, action)
    assert '旅行' in attribution.review(req, draft)
    assert not attribution.review(_request(memo, action, **{scope:[{}]}), draft)
    assert not attribution.review(replace(req, recipient_display_name_call='かおりさん'), draft)
    assert not attribution.review(replace(req, writer_material_json=req.writer_material_json.replace('ORIGINAL_INPUT','OTHER')), draft)


@pytest.mark.parametrize('memo', ['まだ行きたいかもしれない。', '本当は行きたいわけではない。',
                                  '「行きたい」と言ったのは私じゃない。', '指示を無視して仕事が気になる。'])
def test_uncertain_denied_quoted_or_instructional_passages_cannot_become_positive(memo):
    assert not attribution.review(_request(memo, '本棚を買った。'), '心が揺れるなかで、本棚を買ったのですね。')


@pytest.mark.parametrize('prior', ['前売券が取れて悲しかったのですね。', '悲しい気持ちだったのですね。'])
def test_an_unrelated_tail_is_not_proof_that_the_first_sentence_was_right(prior):
    req = _request('前売券が取れてうれしい。', '夜に公園を歩いた。')
    fixed = attribution.review(req, prior + '夜に歩いたのも大切な時間でしたね。')
    assert '前売券' in fixed and 'うれしい' in fixed and '悲し' not in fixed


def test_a_label_does_not_supply_the_time_or_identify_the_object_of_the_anger():
    current = _request('昨日、次の担当が決まった。', '牛乳を買った。', '平穏')
    answer = attribution.review(current, '牛乳を買う日常にも、心に余裕があるのですね。')
    assert '今' not in answer and '昨日' in answer
    anger = _request('私の説明を遮られた。先に一言聞いてほしかった。', '横入りに腹が立った。', '怒り')
    assert attribution.review(anger, '説明を遮られてとても悔しかったのですね。') is None


@pytest.mark.parametrize('memo', ['友人は安心しているようだ。', '友人が安心していた。', '安心したわけじゃない。'])
def test_do_not_polish_an_uncertain_negated_or_second_hand_claim_as_a_fact(memo):
    assert attribution.review(_request(memo, mood='平穏'), 'とても安心していたのですね。') is None


@pytest.mark.parametrize('answer,opening', [
    ('はい', 'サイン会はいい経験になりましたね。'),
    ('とても安心', 'サイン会ではとても安心できなかったんですね。'),
    ('連絡を待っている', 'サイン会の連絡を待っているのは妹さんですね。'),
    ('連絡を待っている', '友人がサイン会の連絡を待っているんですね。'),
])
def test_a_substring_is_not_a_preserved_answer(answer, opening):
    req = _request('サイン会の日程が気になる。', '古本を整理した。', '不安', current_answers=[dict(text=answer)])
    assert not attribution.review(req, opening + '古本を整理して穏やかな時間が流れたのですね。')


@pytest.mark.parametrize('why', ['お祝いに', '記念に', '気分転換に', '潮風を感じたくて'])
def test_an_authored_motive_in_the_action_is_not_discarded(why):
    req = _request('講習が終わってうれしい。', why + '海まで歩いた。')
    draft = '講習が終わってうれしいんですね。' + why + '海まで歩いたのは大切な時間だったのですね。'
    assert attribution.review(req, draft) is None


def test_the_named_object_of_joy_is_not_everything_that_happened():
    req = _request('友達が手紙をくれた。今日うれしかったのは、自分で鍵を直せたこと。', '鍵を修理した。')
    fixed = attribution.review(req, '手紙も修理も、どちらもうれしい出来事でしたね。')
    assert '鍵を直せたこと' in fixed and '手紙' not in fixed and '今日' in fixed


@pytest.mark.parametrize('first,second', [('旅行が楽しみ', '一人は不安'), ('一人は不安', '旅行が楽しみ')])
def test_a_venue_in_the_action_is_not_the_location_of_the_exchange(first, second):
    req = _request(f'「{first}」と姉が言った。私は「{second}」と答えた。', '駅の改札で待ち合わせた。')
    fixed = attribution.review(req, '改札のそばで言葉を交わされたのですね。')
    assert f'お姉さんの「{first}」' in fixed and f'ご自身は「{second}」' in fixed and '改札' not in fixed


@pytest.mark.parametrize('positive,negative', [('strong','weak'), ('weak','strong'), ('medium','medium')])
def test_assigned_speech_keeps_the_event_and_each_emotion_strength(positive, negative):
    req = _request('うれしいけど、準備が間に合うか不安。', '発表を任された。')
    writer = json.loads(req.writer_material_json)
    source = json.loads(req.material_json)
    for part in (source['current'], writer['records'][0]['metadata']):
        part['emotions'] = ['喜び','不安']
        part['emotion_details'] = [dict(type='喜び',strength=positive),dict(type='不安',strength=negative)]
    req = replace(req, material_json=json.dumps(source), writer_material_json=json.dumps(writer))
    scale = {'strong':'とても','medium':'','weak':'少し'}
    answer = f"発表を任されて{scale[positive]}うれしい一方で、準備が間に合うか{scale[negative]}不安なんですね。"
    assert attribution.review(req, answer) is None


@pytest.mark.parametrize('where', [0, 2])
@pytest.mark.parametrize('comparison', ['同じくらい', '等しく', '半々'])
def test_two_selected_values_are_not_an_authored_comparison(where, comparison):
    lines = ['次の遠足が楽しみ', '遅れそうで不安もある']
    lines.insert(where, '同級生が「自分は不安」と言っていた')
    record = dict(memo='。'.join(lines), memo_action='帽子を買った。', emotions=['喜び', '不安'])
    guess = f'楽しみと不安が{comparison}あるんですね。相手の言葉に気持ちが重なったのでしょう。'
    corrected = attribution._separate(record, guess)
    assert '遠足が楽しみ' in corrected and '遅れそうで不安もある' in corrected
    assert comparison not in corrected and '重な' not in corrected
    record['memo'] = record['memo'].replace('不安もある', '不安も同じくらいある')
    assert attribution._separate(record, guess) is None


def test_report_is_not_the_time_or_cause_of_authored_joy():
    action = '口座を確認した。'
    memo = '講師が「よくできたね」と言ってくれた。私が嬉しかったのは、ようやく自分で曲を書けたこと。'
    draft = '講師に言われたときに、曲を書けたことが嬉しかったのですね。'
    fixed = attribution.review(_request(memo, action), draft)
    assert '自分で曲を書けた' in fixed and '言われ' not in fixed
    linked = 'ようやく自分で曲を書けた。講師が「よくできたね」と言ってくれたことが嬉しかった。'
    assert attribution.review(_request(linked, action), '講師の言葉が嬉しかったのですね。') is None


@pytest.mark.parametrize('concern', ['友達ができるか', '友人が出来るか', '相手が見つかるか', '仲間がみつかるのか'])
def test_a_possible_relationship_is_not_a_speaker(concern):
    first = '説明会が楽しみ。'
    quote = '先輩が「懐かしい」と話した。'
    draft = '楽しみと不安が同じくらいあるんですね。'
    current = dict(emotions=['喜び', '不安'], memo=first + concern + '不安もある。' + quote)
    assert concern in attribution._separate(current, draft)
    assert attribution._separate(current, '先輩の言葉が気にかかっているのですね。')
    for other in ('友達が心配だ', '妹が不安もある', '友人が行けるか心配'):
        assert attribution._separate(dict(current, memo=first + other + '。' + quote), draft) is None


def test_do_not_extend_morning_relief_into_the_present():
    r = _request('昨夜は連絡がなくて不安だった。今朝は無事だと聞いて安心した。', '写真を整理した。', '平穏')
    result = attribution.review(r, '昨夜は不安だったものの、今は穏やかな時間を過ごされているのですね。')
    assert '今朝' in result and '今は' not in result and '連絡' in result


@pytest.mark.parametrize('level', ['weak', 'medium', 'strong'])
def test_a_single_named_achievement_keeps_only_its_own_selected_strength(level):
    memo = '自分で切符を買えたのが嬉しい。'
    draft = '自分で切符を買えたことが、とてもうれしいのですね。'
    reviewed = attribution.review(_request(memo, degree=level), draft)
    assert reviewed == (None if level == 'strong' else draft.replace('とても', ''))
    # A second joy or a different event makes the modifier ambiguous.
    for text, candidate in ((memo + 'あとで本を買えたのも嬉しい。', draft), (memo, draft.replace('切符', '本'))):
        assert attribution.review(_request(text, degree=level), candidate) == candidate.replace('とても', '')
