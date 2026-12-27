"""Keep the decision distinct from the two details checked beforehand."""
import pytest

from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from test_deep_insight_question_generation import ask, material, run, source, theme_run, select_theme_angle


@pytest.mark.parametrize('details', ['開始時刻と終了時刻', '集合場所と移動時間', '集合時間と場所', '会場と所要時間',
                                      '集合時刻と解散時刻', '移動時間と予定', '出発時刻と到着時刻'])
@pytest.mark.parametrize('reply,verb', [('引き受けた', '引き受ける'), ('断った', '断る')])
def test_preparation_does_not_establish_a_reason(details, reply, verb):
    quote = details + 'を確認してから' + reply
    record = '私は同僚から交流会の司会を頼まれた。' + quote + '。'
    result, calls = run(material(source(record)), ask(quote=reply), 'どんな理由からですか？')
    assert result.candidate.text == f'同僚から交流会の司会を頼まれ、{details}を確認したあと、{verb}決め手になったのは何でしたか？'
    assert calls[-1][1]['citation'] == quote
    assert calls[-1][1]['personal_decision']['判断の理由'] == []


@pytest.mark.parametrize('details', ['開始時刻と弟が終了時刻', '終了時刻と体調', '会場と友人の予定', '集合場所と断る理由'])
def test_other_speakers_and_unknown_checks_do_not_supply_a_candidate(details):
    text = '私は同僚から交流会の司会を頼まれた。' + details + 'を確認してから引き受けた。'
    _, calls = run(material(source(text)), ask(quote='引き受けた'), 'どんな理由からですか？')
    assert 'decision_candidate' not in calls[0][1]


_THEME = 'これからのこと'
_OLD = '長くて何日くらいの旅行なら、予定を組めそうですか？'
_INTRO = 'いつか行ってみたい場所への旅を考えるとき、'
_NEW = '予定を空けられそうなのは、長くて何日くらいですか？'


def test_travel_question_asks_for_one_limit():
    r, _ = theme_run(_THEME, _OLD, choose_theme=select_theme_angle('long_trip', 'boundary'))
    assert r.candidate.text == _INTRO + _NEW


@pytest.mark.parametrize('original,old,new,accepted', [
    ('一泊二日', '一泊二日', '日帰り', True), ('日帰り', '日帰り', '二泊三日', True),
    ('一泊二日', '二日', '日帰り', False), ('日帰り', '日帰り', '三泊二日', False),
    ('日帰り', '日帰り', '2', False), ('日帰り', '日帰り', '二泊', False),
    ('日帰り', '日帰り', '友達は三日', False), ('日帰り', '日帰り', '一泊二日でした', False),
])
def test_revision_replaces_only_the_current_trip_duration(original, old, new, accepted):
    for body in (_OLD, _NEW):
        answer = f'{original}。訂正、「{old}」ではなく「{new}」です。'
        result = short._theme(_THEME, _INTRO + body, answer)
        if accepted:
            assert result == ('いつか行ってみたい場所への旅行', '旅行に使えそうな日数の目安', new)
        else:
            assert result is None
