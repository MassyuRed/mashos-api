"""Compare whole stated activities, including words with mixed scripts."""
import pytest
from test_emlis_ordinary_scene import diary, respectful_observation, with_history


@pytest.mark.parametrize('venue,activity', [('講習室','折り鶴を作れた'), ('工房','湯のみを作れた'),
                                             ('書道室','大きな字を書けた'), ('庭園','寄せ植えを作れた')])
def test_complete_activity_and_independent_place(venue, activity):
    memo = f'{venue}で誘うのを少しためらった。いつもどおり二人で{activity}ことがうれしかった。'
    old = f'{venue}で練習した。一人で{activity}ことがうれしかった。'
    draft = 'いつもどおり二人で取り組めたことがうれしかったのですね。'
    body = respectful_observation(draft, with_history(memo, old), initial=True)
    assert '一人で' + activity in body and '二人で' + activity in body
    for other in (old.replace(venue, '別室'), old.replace('を', 'の見本を'), old.replace('一人で', '妹が一人で')):
        assert respectful_observation(draft, with_history(memo, other), initial=True) == draft


def test_specific_activity_missing_from_generic_draft():
    memo = '今日は工房で声をかけるのを少しためらった。いつもどおり二人で絵皿を作れたことがうれしかった。'
    draft = 'いつも通り二人で制作できてうれしかったのですね。'
    body = respectful_observation(draft, diary(memo), initial=True)
    assert '二人で絵皿を作れた' in body and 'ためらった' in body
    good = 'いつも通り二人で絵皿を作れたことがうれしかったんですね。'
    assert respectful_observation(good, diary(memo), initial=True) == good


def test_repeated_object_in_topic_is_not_the_actual_shared_result():
    memo = '今日は工房で声をかけるのを少しためらった。いつもどおり二人で絵皿を作れたことがうれしかった。'
    draft = '絵皿作りの中で、いつも通り二人で制作できてうれしかったのですね。'
    body = respectful_observation(draft, diary(memo), initial=True)
    assert '二人で絵皿を作れた' in body and 'ためらった' in body


def test_one_prior_occasion_does_not_show_a_period_until_yesterday():
    memo = '書道室で誘うのを迷った。いつも通り二人で大きな字を書けたことが嬉しかった。'
    old = '書道室で練習した。一人で大きな字を書けたことが嬉しかった。'
    draft = '昨日までの一人で大きな字を書けた喜びとはまた違った、二人で書けた喜びが伝わります。'
    body = respectful_observation(draft, with_history(memo, old), initial=True)
    assert '昨日まで' not in body and '以前は' in body and '二人で大きな字を書けた' in body


@pytest.mark.parametrize('draft', [
    '弟さんと喜びを分かち合えたのは大切な時間になりましたね。',
    '弟さんが山に登れたという報告をとても嬉しく感じたのですね。',
])
def test_two_explicit_joys_do_not_supply_intensity_or_value(draft):
    memo = '弟が二人で山に登れたことがうれしかったと話していた。その話を聞けたのが私はうれしかった。'
    body = respectful_observation(draft, diary(memo), initial=True)
    assert '弟さんは二人で山に登れた' in body and 'ご自身はその話を聞けた' in body
    assert '大切な' not in body and 'とても' not in body


def test_hearing_a_plan_is_not_witnessing_the_activity():
    memo = '兄が二人で映画を観るのが楽しみだと話していた。私は台所でその話を聞いた。'
    draft = '台所でお兄さんが映画を観た様子を耳にしたのですね。'
    body = respectful_observation(draft, diary(memo), initial=True)
    assert '観るのが楽しみだ' in body and '台所でその話を聞いた' in body


def test_wish_is_not_a_second_personal_goal():
    memo = '二人でいつもどおり合唱できたらうれしい。まだ出場は決まっていない。'
    draft = '二人で歌えたらうれしいのですね。出場が決まっていない中でも、調和を大切にしたいという願いを感じました。'
    body = respectful_observation(draft, diary(memo), initial=True)
    assert '出場はまだ決まっていない' in body and '調和' not in body


@pytest.mark.parametrize('draft', [
    '声をかけるときに感じたためらいがあったからこそ、いつも通りに二人で過ごせたことがうれしかったのですね。',
    '誘うときには少しためらいもあり、いつも通り二人で取り組めて嬉しかったのですね。',
])
def test_hesitation_is_not_proof_of_initiation_or_cause(draft):
    memo = '美術室で声をかけるのを少しためらった。いつも通り二人で切り絵を作れたことがうれしかった。'
    old = '美術室で練習した。一人で切り絵を作れたことがうれしかった。'
    result = respectful_observation(draft, with_history(memo, old), initial=True)
    assert 'からこそ' not in result and '誘うとき' not in result and '一人で切り絵' in result
    assert '声をかけるのを少しためらったあと' in result


@pytest.mark.parametrize('person', ['大切な人', '特別な方', '大事にしている相手'])
def test_two_participants_do_not_establish_a_relationship(person):
    memo = '二人でいつもどおり演奏できたらうれしい。まだ公演は決まっていない。'
    draft = f'公演はまだ決まっていないけれど、{person}と演奏できたらいいと願っているのですね。'
    body = respectful_observation(draft, diary(memo), initial=True)
    assert '公演はまだ決まっていない' in body and '二人でいつもどおり演奏できたら' in body and person not in body


@pytest.mark.parametrize('feeling', ['明るい気持ち', '前向きな気分', '楽しみな気持ち'])
def test_tentative_language_does_not_ground_the_listeners_emotion(feeling):
    memo = '姉が二人で芝居を観るのが楽しみだと言っていた。私は玄関でその話を聞いた。'
    reported = 'お姉さんが二人で芝居を観るのを楽しみにしていると玄関で聞いたのですね。'
    draft = reported + f'その言葉を聞いて、あなた自身もどこか{feeling}になったのかもしれません。'
    result = respectful_observation(draft, diary(memo), initial=True)
    assert feeling not in result and '楽しみだ' in result and '玄関でその話を聞いた' in result
    assert respectful_observation(reported, diary(memo), initial=True) == reported


@pytest.mark.parametrize('ending', [
    'その姿を思い浮かべて幸せな気持ちになったんですね。',
    '誰かの言葉を受け取れたことが、喜びとして伝わります。',
])
def test_another_sentence_cannot_supply_a_feeling_to_the_listener(ending):
    memo = '弟が二人で散歩できたことがうれしかったと話していた。私はその場にいなかった。'
    heard = '弟さんが二人で散歩できたことを喜んでいたんですね。'
    body = respectful_observation(heard + ending, diary(memo), initial=True)
    assert 'その場にいなかった' in body and ending not in body
    faithful = heard + 'ご自身はその場にいなかったのですね。'
    assert respectful_observation(faithful, diary(memo), initial=True) == faithful
