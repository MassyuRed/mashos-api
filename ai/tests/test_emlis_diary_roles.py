"""Compare an act and a reaction in the original current record only."""
from dataclasses import replace

import pytest

from cocolon_meaning_experience_engine.diary_roles import exchange, receive
from cocolon_meaning_experience_engine.diary_alignment import quoted_turn
from cocolon_meaning_experience_engine.diary_resonance import receive as final_reading
from test_emlis_diary_dialogue import entry


def actual(line):
    return exchange(line, source=True)


@pytest.mark.parametrize('a,b,c', [
    ('兄が姉から自転車を借りた', '姉が兄に自転車を貸した', '兄が姉に自転車を貸した'),
    ('娘が友達に傘を貸してもらった', '友達が娘に傘を貸してくれた', '娘さんが友達に傘を貸した'),
    ('私が先輩に辞書を渡した', '先輩が僕から辞書を受け取った', 'あなたが先輩から辞書をもらった'),
    ('母が父に花を贈った', '父が母から花をもらった', '母が父から花を受け取った'),
    ('兄が妹に荷物を預けた', '妹が兄から荷物を預かった', '兄が妹に荷物を預かった'),
    ('姉が弟に手順を教えた', '弟が姉に手順を教わった', '弟が姉に手順を教えた'),
])
def test_same_act_from_either_view_or_swapped(a, b, c):
    original = actual(a)
    assert original and actual(b) and actual(c)
    assert not original.contradicts(actual(b))
    assert original.contradicts(actual(c))
    assert actual(b).contradicts(actual(c))


@pytest.mark.parametrize('uncertain', [
    '兄が姉に傘を貸したい。', '兄が姉に傘を貸したらどうか。', '兄が姉に傘を貸したと思っていた。',
    '兄が姉に傘を貸したそうだ。', '兄が姉に傘を貸していない。', '兄が姉に傘を貸したかもしれない。',
    '兄が姉に傘を貸したとは言っていない。', '兄が姉に傘を貸したのではない。', '兄が姉に傘を貸したという話。',
    '兄が姉に「傘を貸したよ」と言った。', '兄が姉に「傘を貸してくれる？」と聞いた。',
    '兄が姉に「傘を貸してくれる？」と聞いた。妹が傘を借りた。',
    '兄が姉に「傘を貸してくれる？」と聞いた。翌日、父が本を借りた。',
    '兄が姉に傘を貸した。姉が兄に本を貸した。', '兄が姉に「貸した。', '兄が姉に「傘貸して？」と聞いた。父に借りた。',
])
def test_not_a_single_unambiguous_exchange(uncertain):
    assert not actual(uncertain)


def test_objects_need_to_match():
    assert not actual('兄が姉に本を貸した').contradicts(actual('兄が姉に傘を借りた'))


_EVENT = '駅で娘が友達に「ノートを貸してくれる？」って言えた。ノートを借りてすぐに写した。'
_MEMO = '昨日は話せなかったのに。次も会えるといいな。'
_WRONG = '娘さんが友達にノートを貸したんですね。'
_ECHO = '「貸してくれる？」と声をかけ、' + _WRONG


def test_speaker_and_recipient_and_hope_survive():
    req = entry(_MEMO, _EVENT, '喜び')
    for output in (final_reading(req, _WRONG), quoted_turn(req, _ECHO)):
        assert output and '娘さん' in output and 'ノートを借りた' in output
        assert '貸した' not in output and '会えるといいな' in output and '？' not in output


@pytest.mark.parametrize('other', [
    _ECHO + 'どう感じましたか。', _ECHO + 'どうでしたか？', '「貸してくれる？」', '「本を借りた？」と聞いたそうですね。',
])
def test_extra_question_or_other_object_does_not_open_recovery(other):
    assert not receive(entry(_MEMO, _EVENT, '喜び'), other, rejected=True)


def test_correction_and_mixed_sources_out_of_scope():
    req = entry(_MEMO, _EVENT, '喜び')
    assert receive(req, _WRONG)
    assert not receive(replace(req, eius_reread=True), _WRONG)
    assert not receive(replace(req, eius_record_ids=('r1',)), _WRONG)
    assert not receive(replace(req, writer_material_json=None), _WRONG)
    assert not receive(replace(req, material_json=entry('喜んだ。', _EVENT, '喜び').material_json), _WRONG)


def test_decision_is_deferred():
    req = entry('出たいけど予定を見てから決めたい。', '姉が私に「招待券、あげようか？」と尋ねた。明日返事をする。', '不安')
    result = receive(req, '招待券をもらったんですね。')
    assert result and '出たい' in result and '予定を見てから決めたい' in result and 'もらった' not in result


def test_fact_and_first_impression_cannot_be_swapped():
    req = entry('先生の声だと思ってたのが校長の声だったのには笑った。もう一回聞きたい。', '校内放送を聞いた。', '喜び')
    result = receive(req, '先生の声を校長の声だと思って笑ったのですね。')
    assert result and '「先生の声」だと思って' in result and '「校長の声」だった' in result
    assert not receive(req, '先生の声だと思っていたのが校長の声だったのですね。')


def test_thinking_is_not_telling_and_an_invitation_is_not_agreement():
    req = entry('毎回行くつもりはないんだよな。今度は家でゆっくりしたい。', '先生に「また来る？」と誘われた。', '平穏')
    result = receive(req, '行くつもりはないと先生に伝えられたんですね。')
    assert result and 'ゆっくりしたい' in result and '伝えられた' not in result
    assert not receive(req, '家でゆっくりしたいんですね。')


@pytest.mark.parametrize('action,feeling,source,draft,must,avoid', [
    ('弟に自転車を貸した。', '玄関がこんなに広いとは。しばらくあっちに置いてほしいな。',
     '喜び', '弟に自転車を借りたのですね。', '自転車を貸した', '自転車を借りた'),
    ('友人に椅子を貸した。', '部屋がこんなに広いとは。もう少し向こうに置いてほしいな。',
     '喜び', '友人に椅子を借りて新しい家具を置きたいのですね。', '向こうに置いてほしいな', '新しい家具'),
    ('「原稿、確かめてくれない？」と僕が先生に頼んだ。明日見てくれるって。', '締切前に頼めてよかった。これで発表に間に合いそう。',
     '平穏', '先生から頼まれ、発表に間に合うと確信したのですね。', '先生にお願いして', '確信'),
    ('姉に「これ、譲っていい？」と聞かれて、うんって答えた。', 'あとで裏のサインを思い出した。あれだけ取っておきたかったな。まだ家にあるかな。',
     '悲しみ', '返事をした瞬間に悲しかったんですね。', 'まだ家にあるかな', '瞬間'),
    ('「寝てた？」と姉から電話。', 'それで目が覚めたんだってば。せっかく眠れたところだったのに。',
     '怒り', '「寝てた？」と電話があったんですね。', '姉からの電話', '台無し'),
])
def test_report_and_factual_limit(action, feeling, source, draft, must, avoid):
    result = receive(entry(feeling, action, source), draft, rejected='？' in draft)
    assert result and must in result and avoid not in result


def test_inverted_request_does_not_mean_the_writer_will_receive():
    event = '「原稿、確かめてくれない？」と先生が僕に頼んだ。明日見ると答えた。'
    req = entry('締切前に頼めてよかった。これで発表に間に合いそう。', event, '平穏')
    assert not receive(req, '先生に頼んだことで確信につながったのですね。')


def test_asked_question_can_never_be_discarded_as_reported_speech():
    event = '「起きてる？」と兄から電話。'
    note = 'それで起きたんだってば。せっかく眠れたところだったのに。'
    draft = '「起きてる？」と電話を受けたのですね。誰からでしょうか。'
    assert not receive(entry(note, event, '怒り'), draft, rejected=True)


@pytest.mark.parametrize('continuation', [
    '貸したがっている。', '貸したことは一度もない。', '貸したと勘違いしていた。', '渡したいみたい。',
    '預けたつもりだった。', '借りたように見えた。', '貸したところを想像した。', '渡していいか尋ねた。',
    '貸した。というのは勘違いだった。', '借りてみたかった。', 'あげたい。', '渡してほしい。',
])
def test_past_form_inside_a_longer_expression_is_not_a_completed_transfer(continuation):
    event = '兄が弟に本を' + continuation
    assert not actual(event)
    req = entry('すごくほっとした。', event, '平穏')
    assert not receive(req, '聞かせてくださって、ありがとうございます。')


def test_counterparty_can_be_an_omitted_subject_after_the_request():
    prefix = '娘が友達に「傘を貸してくれる？」と聞けた。'
    memo = '前回は言えなかったのに。'
    generic = '聞かせてくださって、ありがとうございます。'
    assert not receive(entry(memo, prefix + '傘を貸してくれた。', '喜び'), generic)
    positive = receive(entry(memo, prefix + '傘を貸してもらった。', '喜び'), generic)
    assert positive and '娘さん' in positive and '傘を借りた' in positive


def test_gratitude_for_an_offer_is_neither_assent_nor_reconciliation():
    req = entry('前回は口論したのに、今日は普通に話しかけてくれた。それがありがたかった。',
                '「荷物を持とうか？」って先輩が言ってくれた。自分で運べるから断った。', '喜び')
    draft = '「荷物を持とうか？」と声をかけてくれたんですね。仲直りできたからでしょうか。'
    read = receive(req, draft, rejected=True)
    assert read and 'お断り' in read and 'ありがたかった' in read and '仲直り' not in read
    assert not receive(req, draft + 'もっと教えてください。', rejected=True)
    assert not receive(req, draft + 'どうですか？', rejected=True)
    assert not receive(req, draft.replace('持とう', '借りよう'), rejected=True)


def test_reported_answer_without_quotes_still_belongs_to_the_person_asked():
    event = '同僚に次の予定を聞かれた。知らないって答えた。'
    note = '私も聞こうと思ってたから笑った。二人で悩んだ時間まで楽しかった。'
    bad = '「知らない」と答えた同僚と笑ったのですね。'
    result = receive(entry(note, event, '喜び'), bad)
    assert result and '同僚に聞かれて「知らない」と答えた' in result
    for other in ('同僚に次の予定を聞いた。知らないって答えた。',
                  '同僚に次の予定を聞かれた。妹が知らないって答えた。'):
        assert not receive(entry(note, other, '喜び'), bad)
    assert not receive(entry(note, event, '喜び'), '同僚に聞かれて知らないと答えたんですね。')


def test_offer_is_not_reverse_request_or_acceptance():
    event = '父が私に買い物を手伝ってくれるって言ってくれた。返事はまだ。'
    note = '助かるけど、休みが減るので頼みづらい。'
    draft = '父から買い物の手伝いを頼まれたのですね。'
    result = receive(entry(note, event, '不安'), draft)
    assert result and '父から「買い物を手伝ってくれる」という申し出' in result and '頼みづらい' in result
    assert not receive(entry(note, event.replace('返事はまだ', '引き受けた'), '不安'), draft)
    assert not receive(entry(note, event.replace('父が私に', '私が父に'), '不安'), draft)
    assert not receive(entry(note, event, '不安'), 'お父さんの申し出をどうするか迷いますね。')


def test_teaching_error_is_not_an_eius_instruction():
    event = '私が弟に教えた順番が逆だった。'
    memo = '弟が教わった通りにやって怒られたりしないかな。早く訂正したい。'
    wrong = '弟が怒られないかもしれないという不安がありますね。'
    req = entry(memo, event, '不安')
    result = receive(req, wrong)
    assert result and '怒られたりしないかな' in result and '怒られないかも' not in result
    assert not receive(replace(req, eius_reread=True), wrong)
    assert not receive(entry(memo + '前の解釈を変えて。', event, '不安'), wrong)
    assert not receive(entry(memo, '弟が私に教えた順番が逆だった。', '不安'), wrong)


def test_completed_feedback_cannot_be_an_instruction_to_the_model():
    event = '私が後輩に教えた順序が逆だった。主任が私に教えてくれた。'
    memo = '後輩が教わった通りに動いて注意されたりしないかな。すぐ訂正したい。'
    bad = '注意されないことが心配なのですね。'
    assert receive(entry(memo, event, '不安'), bad)
    assert not receive(entry(memo, event.replace('教えてくれた', '教えて'), '不安'), bad)
    assert not receive(entry(memo, event + '教えて。', '不安'), bad)


@pytest.mark.parametrize('ending', [
    'と聞いた。友達が娘にノートを貸した。',
    'と聞いて、友達からノートを借りた。',
    'って頼んだ。娘は友達からノートを借りた。',
])
def test_confirmed_loan_matches_the_parties_in_the_second_clause(ending):
    event = '学校で娘が友達に「ノート借りてもいい？」' + ending
    note = '娘が声をかけられたのが嬉しかった。'
    result = receive(entry(note, event, '喜び'), '娘さんが友達にノートを貸そうとしたんですね。')
    assert result and '娘さんが友達からノートを借りた' in result and '声をかけられた' in result


@pytest.mark.parametrize('ending', [
    'と聞いた。弟が友達にノートを貸した。', 'と聞いた。娘が友達にノートを貸した。',
    'と聞いて、別の人からノートを借りた。', 'と聞いた。借りてない。',
    'と聞いた。友達は娘にノートを貸したい。', 'と聞いて、弟からノートを借りた。',
    'と聞いた。友達からノートを借りたらしい。', 'と聞いた。友達にノートを渡した。',
])
def test_second_act_cannot_be_assigned_to_the_wrong_parties(ending):
    from cocolon_meaning_experience_engine.diary_roles import _confirmed_loan
    assert not _confirmed_loan('学校で娘が友達に「ノート借りてもいい？」' + ending)
