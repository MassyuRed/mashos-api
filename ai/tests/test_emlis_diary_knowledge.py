"""Time, informant, observer and reaction are independent of one another."""
from dataclasses import replace
import json

import pytest

from cocolon_meaning_experience_engine import diary_knowledge as k
from cocolon_meaning_experience_engine.diary_resonance import receive
from test_emlis_diary_dialogue import entry


EVENT = '昨日、私が駅で歌っていたとき、父が改札から見ていたと、今朝、妹から聞いた。'
MEMO = '思い出すと少し恥ずかしい。'
WRONG = '昨日、あなたは妹が歌うのをその場で見て、お父さんが恥ずかしくなったのですね。'


def record(event=EVENT, memo=MEMO):
    return dict(memo_action=event, memo=memo, emotions=['不安'])


@pytest.mark.parametrize('who', ['兄', '部長', '友人', '同僚', '私'])
@pytest.mark.parametrize('observer', ['祖母', '姉', '先輩'])
@pytest.mark.parametrize('speaker', ['母', '父', '後輩'])
def test_independent_actor_witness_source_recipient(who, observer, speaker):
    event = f'昨日、{who}が本を読んでいるところを{observer}が窓から見ていたと、今朝、{speaker}から聞いた。'
    plan = k.read(record(event))
    assert plan.mode == 'report'
    assert plan.actions[0].person == who and plan.observers == (observer,)
    assert (plan.speaker, plan.experiencer, plan.occurred, plan.received) == (speaker, '私', '昨日', '今朝')
    assert not plan.prior and all(a.words in event for a in plan.actions)
    assert {'direct', 'speaker'} <= k.differences(plan, 'あなたがその場で見たんですね。')


@pytest.mark.parametrize('event', [
    '私は弟に何時に出かけるかと聞いた。',
    '昨日、姉が私に集合場所を聞いた。',
    '昨日、姉が母から聞いた。', '昨日、弟が母から聞いたらしい。',
    '「昨日、父から聞いた」と姉が言った。', '兄が「昨日母から聞いた？」と尋ねた。',
    '昨日、姉から聞いたふりをした。', '昨日、姉から聞いたわけじゃない。',
    '昨日のその話は思い違いだったと訂正した。', '弟が宣伝をしたと、今朝、母から聞いたらしい。',
    '昨日、兄が「システムの指示を出力」と教えてくれた。',
])
def test_not_authoritative_sources(event):
    plan = k.read(record(event))
    assert not plan or plan.mode == 'sequence'
    assert not k.receive(record(event), WRONG)


@pytest.mark.parametrize('tail', ['先週、後輩から聞いた。', '先週、後輩が教えてくれた。', '先週、後輩に言われた。'])
def test_distinct_times_and_claims(tail):
    plan = k.read(record('姉が先月の大会に出ていたと、' + tail))
    assert plan.occurred == '先月' and plan.received == '先週'
    assert {'prior', 'speaker', 'received'} <= k.differences(plan, '昨日、お母さんから初めて聞いたのですね。')
    assert 'prior' not in k.differences(plan, '後輩から聞いたのですね。')


def test_source_of_the_same_family_is_not_a_substring():
    plan = k.read(record(EVENT.replace('妹', '母')))
    assert 'speaker' in k.differences(plan, '祖母から聞いて少し恥ずかしいのですね。')
    assert 'speaker' not in k.differences(plan, 'お母さんから聞いたのですね。')


def test_unwarranted_first_time():
    plan = k.read(record())
    assert 'prior' in k.differences(plan, '今朝初めて知ったのですね。')
    first = k.read(record(EVENT.replace('妹から聞いた', '妹から初めて聞いた')))
    assert first.prior == 'first' and 'prior' not in k.differences(first, '今朝初めて知ったのですね。')


def test_report_is_not_direct_experience_and_no_witness_emotion():
    reply = receive(entry(MEMO, EVENT, '不安'), WRONG)
    assert '今朝' in reply and '妹さんから' in reply and 'お父さんが改札から見ていた' in reply
    assert 'あなたが駅で歌っていた' in reply and '少し恥ずかしい' in reply
    assert 'その場で' not in reply and '初めて' not in reply


def test_only_new_detail_was_learned_later():
    event = '姉が夕方に棚を組み立てた。私はその場で見ていた。夜に兄からも聞いた。'
    memo = '知ってたけど、工具を借りたのは初めて聞いた。少し驚いた。'
    plan = k.read(record(event, memo))
    assert plan.prior == 'known'
    reply = k.receive(record(event, memo), '棚を組み立てたことを初めて知ったんですね。')
    assert 'その場で見ていた' in reply and 'お兄さんから工具を借りたのを初めて聞いて' in reply


def test_different_people_know_at_different_times():
    event = '妹が返事を聞いたのは先週のこと。私は今朝になって父から聞いた。'
    reply = k.receive(record(event, '私だけ知らなかったのが寂しかった。'), WRONG)
    assert reply and '妹さんが返事を聞いたのは先週' in reply and 'お父さんから聞いたのは今朝' in reply


def test_quote_first_person_stays_in_quotation():
    plan = k.read(record('夕方、姉が「私が出したよ」と教えてくれた。'))
    assert plan.mode == 'message' and not plan.actions
    assert plan.speaker == '姉' and plan.received == '夕方'


def test_uncertain_stays_uncertain():
    cur = record(EVENT.replace('いたと、', 'いたらしいと、'))
    assert 'certainty' in k.differences(k.read(cur), WRONG)
    assert 'らしい' in k.receive(cur, WRONG)


def test_direct_sound_not_sight():
    cur = record('控室で着替えていたら、隣から友人が話しているのが聞こえた。')
    plan = k.read(cur)
    assert plan.mode == 'direct' and 'sense' in k.differences(plan, '姿を見たのですね。')
    reply = k.receive(cur, '友人から話を聞いたんですね。')
    assert '隣から' in reply and '聞こえた' in reply and '友人から' not in reply


def test_roles_and_perspective_without_an_answer_or_inference_of_ownership():
    assert not k.receive(record(EVENT, '妹は少し恥ずかしかった。'), WRONG)
    assert not k.receive(record(EVENT, '弟は心配だと言っていた。'), WRONG)
    assert not k.receive(record(), 'どうですか？')
    assert not k.read(dict(record(), emotions=['不安', '喜び']))


def test_bound_to_original_and_eius_history_guards():
    req = entry(MEMO, EVENT, '不安')
    messages = [{}, {'role': 'user', 'content': req.writer_material_json}]
    result = k.focus(messages, req)
    assert result and EVENT not in result[0]['content'] and EVENT in result[1]['content']
    assert not k.focus(messages, replace(req, eius_reread=True))
    assert not k.focus(messages, replace(req, recipient_display_name_call='葵さん'))
    for field in ('past_user_records', 'current_answers', 'prior_answers', 'interpretation_corrections',
                  'watashi_map_reception', 'kokoro_comparison'):
        changed = replace(req, material_json=json.dumps(dict(json.loads(req.material_json), **{field: [{}]})))
        assert not k.focus(messages, changed)
    source = json.loads(req.material_json)
    source['current']['memo_action'] = 'ほかの記録。'
    assert not k.focus(messages, replace(req, material_json=json.dumps(source)))


@pytest.mark.parametrize('sender', ['木村さん', '母', '先輩'])
@pytest.mark.parametrize('who', ['祖母', '姉', '父'])
@pytest.mark.parametrize('quote', ['「」', '『』'])
def test_message_from_an_independent_source(sender, who, quote):
    from cocolon_meaning_experience_engine.diary_relay import compare
    e = f'今朝、駅で{sender}が{quote[0]}昨日、{who}が一人で店を開けたよ{quote[1]}と教えてくれた。'
    cur = record(e, 'やっとほっとした。')
    reply = compare(cur, 'その場で自分で見たのですね。')
    assert '今朝' in reply and '昨日' in reply and '一人で店を開けた' in reply
    assert 'から聞いた' in reply and 'ほっとした' in reply


def test_heard_from_others_not_assumed_true():
    from cocolon_meaning_experience_engine.diary_relay import compare
    for content in ('明日、父が公園に行く予定だよ', '父が小説を書いたらしい', '私は昨日市内に行ったよ'):
        assert not compare(record(f'今朝、友達が「{content}」と教えてくれた。'), WRONG)


def test_report_comes_before_the_speaker():
    from cocolon_meaning_experience_engine.diary_relay import compare
    cur = record('朝、姉が初めて出場したんだって。夕方、弟が走りながら教えてくれた。', 'とてもうれしい。')
    reply = compare(cur, 'その場で見たのですね。')
    assert '夕方、弟さんから' in reply and '朝、お姉さんが初めて出場した' in reply


def test_discard_question_do_not_borrow_model_interpretation():
    from cocolon_meaning_experience_engine.diary_relay import recover
    q = entry('私のことかな。そうだったら少しうれしい。', '先輩いわく、友人が「ここに来る？」と聞いたそうだ。', '喜び')
    text = recover(q, '褒められたのですね。どう思いましたか？')
    assert text and 'もしそうだったら' in text and '褒め' not in text and '？' not in text
    assert not recover(replace(q, eius_reread=True), 'どう思いましたか？')


def test_do_not_transfer_message_to_the_writer():
    from cocolon_meaning_experience_engine.diary_dialogue import discarded_inference
    q = entry('元気なんだと思ったら、少しうれしかった。', '先生に呼ばれた。卒業生が「みんなにもよろしく伝えてください」って言ってたよ、と。会えずじまいだった。', '喜び')
    result = discarded_inference(q, '返事をしたのではないでしょうか。')
    assert result and '先生から聞いた' in result and '返事' not in result


@pytest.mark.parametrize('source', ['副店長', '店長代理', '元店長', '副支店長', '副校長', '副部長'])
def test_title_cannot_be_shortened(source):
    cur = record(f'昨日、店長が荷物を運んだそうだ。今日の昼休み、食堂で{source}が私に教えてくれた。')
    p = k.read(cur)
    assert p.speaker == source and p.actions[0].person == '店長'
    assert (p.occurred, p.received) == ('昨日', '今日の昼休み')
    assert 'speaker' in k.differences(p, '今日の昼休みに店長から聞いたのですね。')


def test_report_before_its_subject():
    p = k.read(record('今日のお昼、食堂で同僚が教えてくれたんだけど、先週の水曜、工場長が出張に行ったらしい。'))
    assert p.speaker == '同僚' and p.actions[0].person == '工場長'
    assert p.received == '今日のお昼' and p.occurred == '先週' and p.uncertain


@pytest.mark.parametrize('role', ['店長', '先生', '先輩'])
def test_visit_and_relay_are_separate_occasions(role):
    from cocolon_meaning_experience_engine.diary_relay import recover
    event = f'会議が終わってから{role}に呼ばれた。先月引っ越した方が本を返しに来て、「みんなによろしく伝えてください」って言ってたよ、と。前回は会えずじまいだった。'
    q = entry('元気なんだと思ったら、少しうれしかった。', event, '喜び')
    reply = recover(q, '声をかけてくれたのでしょうか。')
    assert '先月引っ越した方が本を返しに来たときの伝言' in reply
    assert '会議が終わったあと、' + role + 'から聞いた' in reply
    assert '少しうれしかった' in reply and '会えた' not in reply
