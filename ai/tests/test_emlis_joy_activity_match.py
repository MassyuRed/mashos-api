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


@pytest.mark.parametrize('strength,degree', [('weak', '少し'), ('medium', ''), ('strong', 'とても')])
@pytest.mark.parametrize('ending', ['本当にうれしかったです。', '嬉しかったです。'])
def test_a_bare_first_person_ending_is_not_the_writers_or_emlis_explicit_joy(strength, degree, ending):
    memo = '工作室で誘うのを少しためらった。いつもどおり二人で灯籠を作れたことがうれしかった。'
    draft = '工作室で誘うのを少しためらってしまったのですね。それでも、いつも通り二人で灯籠を作ることができて、' + ending
    req = diary(memo, strength=strength)
    body = respectful_observation(draft, req, initial=True)
    assert 'いつもどおり二人で灯籠を作れた' in body and '工作室で誘うのを少しためらった' in body
    if degree:
        assert f'{degree}うれしかったんですね。' in body and '「二人で」' in body
    else:
        assert body.count('。') == 1 and '喜びが、Emlisにも伝わってきました' in body
    assert 'うれしかったです' not in body and '本当に' not in body
    assert respectful_observation(body, req, initial=True) == body


@pytest.mark.parametrize('emphasis', ['本当に', 'ほんとうに'])
def test_shared_activity_emphasis_belongs_to_the_writer_only_if_supported(emphasis):
    memo = '公民館で声をかけるのを迷った。普段通りふたりで笛を吹けたのが嬉しかった。'
    draft = f'普段通りふたりで笛を吹けたのが、{emphasis}嬉しかったんですね。'
    body = respectful_observation(draft, diary(memo), initial=True)
    assert 'ふたりで笛を吹けた' in body and emphasis not in body and 'Emlis' in body
    assert respectful_observation(draft, diary(memo, strength='strong'), initial=True) == draft
    faithful = draft.replace(emphasis, '')
    assert respectful_observation(faithful, diary(memo), initial=True) == faithful


def test_current_only_voice_repair_leaves_a_listener_or_previous_comparison_alone():
    memo = '工房で誘うのをためらった。いつもどおり二人で小皿を作れたことがうれしかった。'
    past = '工房で練習した。一人で小皿を作れたことがうれしかった。'
    activity = 'いつもどおり二人で小皿を作れた'
    for ending in ('と伺って、本当にうれしかったです。', 'と聞けて、うれしかったです。',
                   'と知って、うれしかったです。', 'ことを聞けて、うれしかったです。',
                   'ことを話してくださって、本当にうれしかったです。',
                   'と知って、Emlisも本当にうれしかったです。', 'ことがうれしかったんですね。'):
        assert respectful_observation(activity + ending, diary(memo), initial=True) == activity + ending
    comparison = '以前は一人で小皿を作れたことが、今回は' + activity + 'ことがうれしかったのですね。'
    assert respectful_observation(comparison, with_history(memo, past), initial=True) == comparison
    ambiguous = activity + 'ことが、本当にうれしかったです。'
    for req in (diary(memo, '友人から声をかけてもらった。'), diary(memo.replace('誘う', '母が誘う')),
                diary(memo.replace('うれしかった。', 'うれしかったと兄が言った。'))):
        assert respectful_observation(ambiguous, req, initial=True) == ambiguous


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
    assert '弟さんの「二人で山に登れた」という喜び' in body and 'ご自身の「その話を聞けた」という喜び' in body
    assert '大切な' not in body and 'とても' not in body


def test_hearing_a_plan_is_not_witnessing_the_activity():
    memo = '兄が二人で映画を観るのが楽しみだと話していた。私は台所でその話を聞いた。'
    draft = '台所でお兄さんが映画を観た様子を耳にしたのですね。'
    body = respectful_observation(draft, diary(memo), initial=True)
    assert '観るのが楽しみだ' in body and 'お兄さんのお話を台所で聞いた' in body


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
    assert feeling not in result and '楽しみだ' in result and 'お姉さんのお話を玄関で聞いた' in result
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


@pytest.mark.parametrize('strength', ['weak', 'medium', 'strong'])
def test_listeners_joy_is_grounded_in_hearing_and_only_it_has_a_strength(strength):
    own = 'そのお話を聞けたことが僕は嬉しかった'
    memo = f'初めて一人で会場に着けたことがうれしかったと兄が言っていた。{own}。'
    req = diary(memo, strength=strength)
    body = respectful_observation('お兄さんと同じくらい喜んでいらしたのですね。', req, initial=True)
    assert '初めて一人で会場に着けた' in body and 'お兄さん' in body
    assert 'そのお話を聞けた' in body and 'ご自身' in body and 'Emlis' in body
    assert '同じくらい' not in body and 'そう伺って、Emlisも笑顔' not in body
    assert 'とても' not in body.split('そのお話を聞けた')[0]
    assert ('とても' in body) == (strength == 'strong')
    if strength == 'weak':
        assert f'「{own}」' in body
    assert respectful_observation(body, req, initial=True) == body


@pytest.mark.parametrize('strength', ['weak', 'medium', 'strong'])
def test_hearing_alone_has_no_implied_reason_even_with_joy_selected(strength):
    memo = '一人で本を選ぶのが楽しみだと娘が言っていた。私は駅でその話を聞いた。'
    body = respectful_observation('その話を聞けたのがとてもうれしかったんですね。', diary(memo, strength=strength), initial=True)
    assert '娘さんのお話を駅で聞いた' in body
    assert '「一人で本を選ぶのが楽しみだ」という言葉に、Emlisは' in body
    assert all(x not in body for x in ('聞けた', 'うれし', 'とても', '選んだ', 'Emlisも'))


@pytest.mark.parametrize('draft,focus', [
    ('妹さんが二人で砂の城を作れたというお話を聞けたことが、とても嬉しかったのですね。', 'ご自身の「その話を聞けた」'),
    ('妹さんが二人で砂の城を作れたことを喜んでいて、同じくらいとてもうれしかったのですね。', 'ご自身はその話を聞けた'),
])
def test_keep_hearing_or_speaker_focus_without_ranking_the_joys(draft, focus):
    req = diary('妹が二人で砂の城を作れたことがうれしかったと話していた。その話を聞けたのが私はうれしかった。')
    body = respectful_observation(draft, req, initial=True)
    assert focus in body and '二人で砂の城を作れた' in body and 'Emlis' in body
    assert 'とても' not in body and '同じくらい' not in body and body.count('。') <= 2
    assert respectful_observation(body, req, initial=True) == body


@pytest.mark.parametrize('draft', [
    '弟さんたちが氷の彫刻を見られたことを、とても嬉しく感じていたのですね。その場にいなくても、喜んでいる様子が伝わってきたのは素敵なことだと思います。',
    '弟さんが氷の彫刻を見られて喜んでいたんですね。その場にはいなかったけど、喜んでいる様子が伝わったのですね。',
    '弟さんたちが二人で氷の彫刻を見られて喜んでいたんですね。ご自身はその場にはいなかったんですね。',
])
def test_absence_does_not_turn_one_report_into_two_peoples_feelings(draft):
    req = diary('弟が二人で氷の彫刻を見られたことがうれしかったと話していた。私はその場にはいなかった。')
    result = respectful_observation(draft, req, initial=True)
    assert 'その場にいなかった' in result and '弟さんが話していた' in result
    assert '弟さんたち' not in result and '感じ' not in result and '二人で氷の彫刻を見られた' in result


@pytest.mark.parametrize('action,claim', [
    ('誘う', 'ご自身から誘えたのですね。'),
    ('声をかける', '自分から声をかけたのですね。'),
    ('話しかける', '相手から話しかけてもらえたんですね。'),
])
@pytest.mark.parametrize('strength,degree', [('weak', '少し'), ('medium', ''), ('strong', 'とても')])
def test_an_activity_does_not_confirm_who_initiated_it(action, claim, strength, degree):
    memo = f'今朝は講堂で{action}のをためらった。普段どおりふたりで歌を歌えたのが嬉しかった。'
    req = diary(memo, strength=strength)
    result = respectful_observation(claim + '普段どおり歌えたことがうれしかったのですね。', req, initial=True)
    assert '今朝は講堂で' + action + 'のをためらった' in result
    assert '普段どおりふたりで歌を歌えた' in result and 'Emlis' in result
    assert claim not in result and 'からこそ' not in result and result.count('。') <= 2
    if degree:
        assert degree + 'うれしかった' in result
    assert respectful_observation(result, req, initial=True) == result


def test_keep_an_explicit_invitation_or_uncertainty_about_who_spoke():
    memo = '工作室で誘うのを少しためらった。いつもどおり二人で砂絵を作れたことがうれしかった。'
    draft = '自分から誘ったんですね。いつもどおり二人で砂絵を作れたことがうれしかったんですね。'
    req = diary(memo, 'そのあと私から誘った。')
    assert respectful_observation(draft, req, initial=True) == draft
    for preface in ('自分から誘ったかどうかはわかりませんが、', '自分から誘ったとは書いていませんね。'):
        qualified = preface + draft.partition('。')[2]
        assert respectful_observation(qualified, diary(memo), initial=True) == qualified
