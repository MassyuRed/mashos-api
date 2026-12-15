"""Test what the author took from a conversation, without assigning the listener a motive."""
import pytest

from cocolon_meaning_experience_engine.deep_insight_theme import (
    THEME_CLARIFIED_FORMS, THEME_DISPLAY_WORDING_CORRECTIONS, THEME_SCENES, _PREVIOUS_CONDITIONAL_BODIES,
)
from test_deep_insight_question_generation import ask, material, run, select_theme_angle, source, theme_run


@pytest.mark.parametrize('position', [
    ('人間関係', 'disagreement', 'change'),
    ('人間関係', 'disagreement', 'outcome'),
    ('人間関係', 'favors', 'priority'),
    ('人間関係', 'favors', 'boundary'),
    ('人間関係', 'personal_topic', 'priority'),
    ('人間関係', 'personal_topic', 'boundary'),
    ('人間関係', 'conflict_repair', 'cue'),
    ('人間関係', 'listening', 'outcome'),
    ('自分の価値観', 'recognition', 'change'),
    ('仕事・学び', 'notes', 'boundary'),
    ('仕事・学び', 'audience', 'change'),
    ('日々の過ごし方', 'quiet_time', 'priority'),
    ('日々の過ごし方', 'quiet_time', 'cue'),
    ('これからのこと', 'support', 'cue'),
])
def test_theme_keeps_the_answer_target_and_limits_history_edits_to_exact_prior_text(position):
    theme, scene, angle = position
    previous = _PREVIOUS_CONDITIONAL_BODIES[position]
    lead = THEME_SCENES[theme][scene] + '、'
    result, calls = theme_run(theme, previous, choose_theme=select_theme_angle(scene, angle))
    assert calls[-1][1]['answer_kind'] == angle and calls[-1][1]['body'] == THEME_CLARIFIED_FORMS[position]
    assert result.candidate.text == THEME_DISPLAY_WORDING_CORRECTIONS[theme, lead + previous]
    assert (theme, '例えば、' + lead + previous) not in THEME_DISPLAY_WORDING_CORRECTIONS


@pytest.mark.parametrize('statement', [
    '相手は助言を求めていないと思った',
    '私は相手がアドバイスを望んでいると思いました',
    '相手は話を聞いてほしいのだと思った',
    '相手がただ話を聞いてほしいんだと感じた',
])
def test_ask_about_the_basis_for_a_personal_impression_instead_of_assuming_the_other_persons_wishes(statement):
    rows = material(source(statement + '。', action='最後まで話を聞いた。'))
    result, calls = run(rows, ask(quote=statement), 'そうしたのはなぜですか？')
    assert result.candidate.text == f'「{statement}」と書いていましたが、そのとき、何を手がかりにそう思いましたか？'
    assert calls[-1][1]['citation'] == statement
    assert '相手の実際の希望' in calls[0][0]
    rejected, _ = run(rows, ask(quote=statement), 'そうしたのはなぜですか？',
                      reading={'verdict': 'reject', 'reason': 'already_answered'})
    assert rejected.candidate is None


@pytest.mark.parametrize('choice,body', [
    ('友人に悩みを打ち明けた', '悩みを打ち明けるきっかけは何でしたか？'),
    ('後輩の相談に乗った', '相談に乗ったのは、どんな理由からですか？'),
    ('友人の話を聞くだけにした', '話を聞くだけにしたのは、どんな理由からですか？'),
    ('同僚の話を最後まで聞いた', '最後まで話を聞いたのは、どんな理由からですか？'),
    ('友達の話にうなずいた', 'その話にうなずいたのは、どんな理由からですか？'),
    ('途中で話を遮ってしまった', '話を遮ったとき、どんな状況でしたか？'),
    ('相談を受けて、助言を控えた', '助言を控えたのは、どんな理由からですか？'),
    ('先に相手の気持ちを聞いた', '相手の気持ちを聞いたのは、どんな理由からですか？'),
    ('相談に乗ったけど、アドバイスはしなかった', 'アドバイスをしなかったのは、どんな理由からですか？'),
    ('後輩に助言した', '助言をしたのは、どんな理由からですか？'),
    ('助言をしたかったが、できなかった', 'どんな事情で助言ができなかったのですか？'),
    ('自分の意見を言わなかった', '自分の意見を言わなかったのは、どんな理由からですか？'),
    ('自分から手伝いを申し出た', '手伝いを申し出たきっかけは何でしたか？'),
    ('自分から受付を引き受けた', '自分から引き受けようと思ったきっかけは何でしたか？'),
    ('受付を引き受けたいと伝えた', '引き受けたいと伝えたのはどんな理由からですか？'),
    ('上司には一度断ったが、結局引き受けた', '最終的に引き受ける決め手になったのは何でしたか？'),
    ('行こうと思ったが、結局誘いを断った', '最終的に断る決め手になったのは何でしたか？'),
])
def test_reasons_distinguish_speaking_listening_and_holding_back(choice, body):
    rows = material(source('少し考えた。', action=choice + '。'))
    result, calls = run(rows, ask(source='r1.action', quote=choice), 'そうしたのはなぜですか？')
    assert result.candidate.text == f'「{choice}」と書いていましたが、{body}'
    assert calls[-1][1]['citation'] == choice and calls[-1][1]['body'] == body


@pytest.mark.parametrize('text,quote', [
    ('話を聞くことにした。相手が助言を望んでいないと思ったからです', '話を聞くことにした'),
    ('相手が助言を求めていないと思った。解決策を尋ねられなかったから', '相手が助言を求めていないと思った'),
    ('誘いを断った。理由は、次の日も早かったから', '誘いを断った'),
    ('受付を引き受けた。頼まれたから', '受付を引き受けた'),
    ('同僚から相談されたので、話を聞いた', '同僚から相談されたので、話を聞いた'),
    ('先輩は相手が助言を望んでいないと思った', '相手が助言を望んでいないと思った'),
    ('相手は助言を望んでいないと思ったと聞いた', '相手は助言を望んでいないと思った'),
    ('相手は助言を求めていないと思ったわけではない', '相手は助言を求めていないと思った'),
    ('先輩からアドバイスをもらった', '先輩からアドバイスをもらった'),
    ('後輩が私の話を聞いた', '後輩が私の話を聞いた'),
    ('昨日、同僚が友人の話を聞いた', '友人の話を聞いた'),
    ('友達が悩みを打ち明けてくれた', '友達が悩みを打ち明けてくれた'),
    ('先輩に話を聞いてもらった', '先輩に話を聞いてもらった'),
])
def test_leave_out_explained_choices_and_the_other_persons_perspective(text, quote):
    result, _ = run(material(source(text + '。')), ask(quote=quote), 'そうしたのはなぜですか？')
    assert result.candidate is None


def test_another_persons_reason_does_not_explain_why_the_author_declined():
    choice = '手伝いを断った'
    result, _ = run(material(source(choice + '。兄は翌朝も早かったから。')), ask(quote=choice))
    assert result.candidate and '断る決め手' in result.candidate.text
