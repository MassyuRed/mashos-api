"""A single source setting anchors a named task only, not an invented purpose."""
import pytest
from cocolon_meaning_experience_engine.diary_tone import read_scene


def scene(action, note, mood='不安', strength='medium', labels=('仕事',)):
    return dict(memo=note, memo_action=action, category=list(labels),
                emotions=[mood], emotion_details=[dict(type=mood, strength=strength)])


@pytest.mark.parametrize('setting,topic', [('仕事', 'お仕事'), ('趣味', '趣味'), ('学習', '学習')])
@pytest.mark.parametrize('strength,scale', [('weak', '少し'), ('medium', ''), ('strong', 'とても')])
def test_keep_a_future_presentation_in_the_future(setting, topic, strength, scale):
    entry = scene('明後日、人前で発表することになりました。', 'ちゃんと話せるか不安。', strength=strength, labels=[setting])
    assert read_scene(entry, '不安ですね。') == f'明後日、人前で{topic}の発表をするときに、ちゃんと話せるか、{scale}心配なのですね。'


@pytest.mark.parametrize('setting,topic', [('仕事', 'お仕事'), ('趣味', '趣味'), ('学習', '勉強')])
def test_submission_and_relief_belong_to_one_scene(setting, topic):
    entry = scene('何度か見直した資料を今朝提出した。', '期限に間に合って安心した。', '平穏', labels=[setting])
    text = read_scene(entry, '安心されたのですね。')
    assert text.startswith(topic + 'で何度か見直した資料を、今朝提出できた')
    assert '期限に間に合って' in text
    assert read_scene(entry, '穏やかな気持ちなのですね。') == text


@pytest.mark.parametrize('change', [
    dict(category=['仕事', '趣味']), dict(category=['健康']), dict(memo_action='まだ資料を提出していない。'),
    dict(memo_action='姉が資料を提出した。'), dict(memo='間に合ったけれど、まだ安心していない。'),
    dict(emotions=['不安']), dict(memo_action='資料を提出したけれど、すぐ取り消した。'),
])
def test_no_setting_repair_for_other_actors_missing_or_mixed_evidence(change):
    entry = scene('資料を提出した。', '期限に間に合って安心した。', '平穏')
    assert not read_scene(dict(entry, **change), '安心されたのですね。')
