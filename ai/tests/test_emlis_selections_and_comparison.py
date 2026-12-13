"""The earlier record can supply a selection, not the reason for a feeling."""
import json
from uuid import uuid4

import pytest

from cocolon_meaning_experience_engine.natural_reply import _receive_separate_selections
from test_emlis_combined_answer_reception import _replay
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_q2_application import run


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('joy,worry', [('strong', 'weak'), ('weak', 'strong')])
def test_mixed_degrees_in_the_reply_do_not_change_the_subjects(natural_questions, qdb, monkeypatch, tier, joy, worry):
    memo = '作品展に出せるのがうれしい。会場まで一人で運べるか心配。'
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    levels = {'喜び': joy, '不安': worry}
    assert 'code' not in qdb.query(
        'update public.emotions set memo_action=$2, category=$3, emotions=$4, emotion_details=$5 where id=$1',
        [parent, '台車の幅を測った。', ['趣味'], list(levels),
         json.dumps([dict(type=name, strength=degree) for name, degree in levels.items()])])
    calls, reads = [], []
    owner = _replay(monkeypatch, '台車の幅を測ったことで不安は消えたのですね。作品展への喜びが伝わります。', calls)
    available = True
    prior = str(uuid4())

    async def chart(user_id, before, *, current_record, source_id=None, **kwargs):
        assert user_id == user and current_record['id'] == parent and source_id in (None, prior)
        reads.append(source_id)
        if available:
            return dict(version='emlis.kokoro.comparison.v1', revision='c' * 64, source_id=prior,
                        same_day=False, previous={'不安': joy, '喜び': worry}, current=levels)

    owner.kokoro_comparison_source = chart
    result = run(owner.start(user, parent))
    assert result['state'] == 'COMPLETED' and run(owner.get(user, parent)) == result
    text = result['current_observation']['text']
    assert ('作品展に出せるのがとてもうれしい' if joy == 'strong' else '作品展に出せるのが少しうれしい') in text
    assert ('運べるか、少し心配' if joy == 'strong' else '運べるか、とても心配') in text
    assert '消えた' not in text and 'Emlis' in text
    assert bool(reads) == ('前日' in text) == (tier != 'free')
    if tier != 'free':
        assert ('不安が弱く、喜びが強く' if joy == 'strong' else '喜びが弱く、不安が強く') in text
    available = False
    revised = run(owner.get(user, parent))['current_observation']['text']
    assert '前日' not in revised and '運べるか' in revised and len(calls) == 1


def test_two_craft_selections_do_not_establish_a_day_or_a_change_in_outlook():
    current = dict(memo='陶芸教室で器を作りました。今回は白い土を選びました。少し安心しました。',
                   memo_action='替えの刃が店頭受取の対象だったので、私は削りべらを買いました。',
                   category=['趣味'], emotions=['平穏'], created_at='2026-12-01T09:00:00Z')
    previous = dict(current, memo='陶芸教室で器を作りました。前回は赤い土を選びました。',
                    created_at='2026-12-01T08:00:00Z')
    other = dict(previous, memo='', memo_action='替えの刃が店頭受取の対象ではなかったので、私は削りべらを買いませんでした。')
    draft = '昨日は赤い土を選んで、白い土を選んだことで気持ちが変わりましたね。'
    text = _receive_separate_selections(current, [dict(original=other), dict(original=previous)], draft)
    assert '前回は赤い土を、今回は白い土を選んだ' in text and '少し安心' in text
    assert '削りべらを買った' in text and '昨日' not in text and '変わ' not in text
    for invalid in [dict(previous, created_at=current['created_at']), dict(previous, memo_action=other['memo_action']),
                    dict(previous, memo='姉は赤い土を選びました。')]:
        assert _receive_separate_selections(current, [dict(original=invalid)], draft) is None
    assert _receive_separate_selections(current, [dict(original=previous)], '今回は白い土を選んだんですね。') is None


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo,action,earlier,draft,expected', [
    ('合唱の練習で一人で歌えたのがうれしい。でも、本番はまだ少し不安。', '帰りに楽譜をコピーした。',
     '明日の合唱の練習で、一人で歌うところを間違えないか心配。',
     '合唱の練習で一人で歌えたのが少しうれしかったのですね。本番への不安を解消するために楽譜をコピーしたのですね。',
     '合唱の練習で一人で歌えたのがとてもうれしいと聞いて、Emlisも一緒に喜んでいます。本番はまだ少し不安なのですね。'),
    ('次の審査は不安だけど、展示会に作品を出せたのが嬉しい。', '帰りに花を買った。',
     '展示会に作品を出せるか心配。', '作品を出せたことは少し嬉しくて、次の審査がとても不安なのですね。',
     '展示会に作品を出せたのがとても嬉しいと聞いて、Emlisも一緒に喜んでいます。次の審査は少し不安なのですね。'),
    ('試合に出られるのが楽しみ。怪我のことが心配。', '靴を磨いた。', '試合に出られるか心配。',
     '試合に出られるのが少し楽しみなのですね。怪我のことがとても心配なのですね。',
     '試合に出られるのがとても楽しみなのですね。怪我のことが少し心配というお気持ちも、Emlisに伝わりました。'),
], ids=['rehearsal', 'exhibition', 'match'])
def test_two_current_topics_and_only_the_comparable_past_feeling(
        natural_questions, qdb, monkeypatch, tier, memo, action, earlier, draft, expected):
    from test_emlis_natural_reply_application import insert_past

    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    prior = insert_past(qdb, user, earlier)
    now = {'不安': 'weak', '喜び': 'strong'}
    past = {'不安': 'strong'}
    for entry, deed, levels in ((parent, action, now), (prior, '', past)):
        assert 'code' not in qdb.query(
            'update public.emotions set memo_action=$2, category=$3, emotions=$4, emotion_details=$5 where id=$1',
            [entry, deed, ['趣味'], list(levels),
             json.dumps([dict(type=key, strength=value) for key, value in levels.items()])])
    calls = []
    owner = _replay(monkeypatch, draft, calls)
    available = True

    async def chart(user_id, before, *, current_record, source_id=None, **kwargs):
        assert tier != 'free' and user_id == user and current_record['id'] == parent and source_id in (None, prior)
        if available:
            return dict(version='emlis.kokoro.comparison.v1', revision='b' * 64, source_id=prior,
                        same_day=False, previous=past, current=now)

    owner.kokoro_comparison_source = chart
    result = run(owner.start(user, parent))
    assert result['state'] == 'COMPLETED' and run(owner.get(user, parent)) == result
    assert (earlier in json.dumps(calls[0], ensure_ascii=False)) == (tier != 'free')
    prefix = '前日の記録では不安が強かったのですね。' if tier != 'free' else ''
    if tier != 'free' and memo.startswith('合唱'):
        prefix = '前日の記録では、合唱の練習で一人で歌うところを間違えないか、とても心配だったのですね。今回は、'
    assert result['current_observation']['text'] == prefix + expected
    available = False
    # The actual earlier memo and the graph period have separate bindings.
    plain = prefix.replace('前日の記録', '前の記録') if '間違えないか' in prefix else ''
    assert run(owner.get(user, parent))['current_observation']['text'] == plain + expected
    assert len(calls) == 1


def test_named_subjects_need_the_writers_own_unqualified_feelings_and_a_conflict():
    from cocolon_meaning_experience_engine.natural_reply import receive_named_concern

    current = dict(memo='初めての一人旅が楽しみ。でも乗り換えが心配。', memo_action='時刻表を開いた。',
                   emotions=['不安', '喜び'], emotion_details=[dict(type='喜び', strength='weak'),
                                                       dict(type='不安', strength='strong')])
    bad = '時刻表を開いたことで心配はなくなったのですね。'
    received = receive_named_concern(current, bad)
    assert '一人旅が少し楽しみ' in received and '乗り換えがとても心配' in received
    assert receive_named_concern(current, received) is None
    for valid in ('乗り換えがとても心配なのですね。どうか迷わずに着けますように。',
                  '前日の記録では少し心配だったのですね。今回は乗り換えがとても心配なのですね。'):
        assert receive_named_concern(current, valid) is None
    for changed in [
        dict(memo='初めての一人旅が楽しみ。でも妹は心配。'),
        dict(memo='友人は初めての一人旅が楽しみ。でも乗り換えが心配。'),
        dict(memo='「初めての一人旅が楽しみ。でも乗り換えが心配」と聞いた。'),
        dict(memo_action='心配だったので時刻表を開いた。'),
        dict(memo_action='明日時刻表を開くつもり。'),
        dict(emotions=['不安', '悲しみ']),
    ]:
        assert receive_named_concern(dict(current, **changed), bad) is None
    compare = dict(previous={'不安': 'weak'}, current={'不安': 'strong', '喜び': 'weak'}, same_day=True)
    assert receive_named_concern(current, received, comparison=compare).startswith('同じ日の前の記録では少し不安だった')
    assert receive_named_concern(current, received, comparison=dict(compare, previous_day_id='other')) is None
    assert receive_named_concern(current, received, comparison=dict(compare, previous={'悲しみ': 'weak'})) is None


def test_prior_activity_does_not_resurface_after_a_correction_or_answer():
    from cocolon_meaning_experience_engine.natural_reply import receive_named_concern

    current = dict(memo='合唱の練習で一人で歌えたのがうれしい。本番が心配。', category='趣味',
                   created_at='2026-12-11T10:00:00Z', emotions=['喜び', '不安'],
                   emotion_details=[dict(type='喜び', strength='strong'), dict(type='不安', strength='weak')])
    prior = dict(category='趣味', created_at='2026-12-10T10:00:00Z', emotions=['不安'],
                 memo='明日の合唱の練習で一人で歌えるか心配。', memo_action='家で何度も歌った。')
    bad = '本番がとても心配なのですね。'
    received = receive_named_concern(current, bad)
    assert receive_named_concern(current, bad, records=[dict(original=prior)]).startswith('前の記録では')
    for record in [
        dict(original=prior, answers=[dict(text='伴奏のほうです。')]),
        dict(original=prior, interpretation_corrections=[dict(user_explanation='友人についてです。')]),
        dict(original=dict(prior, memo='明日の合唱の練習で一緒に歌えるか心配。')),
        dict(original=dict(prior, created_at=current['created_at'])),
    ]:
        assert receive_named_concern(current, bad, records=[record]) == received


def _mixed_anticipation(natural_questions, qdb, monkeypatch, tier, category, current, previous, draft):
    from test_emlis_natural_reply_application import insert_past

    memo, act, now = current
    prior_memo, prior_act, before = previous
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    prior = insert_past(qdb, user, prior_memo)
    for record, action, feelings in ((parent, act, now), (prior, prior_act, before)):
        assert 'code' not in qdb.query(
            'update public.emotions set memo_action=$2,category=$3,emotions=$4,emotion_details=$5 where id=$1',
            [record, action, [category], list(feelings),
             json.dumps([dict(type=k, strength=v) for k, v in feelings.items()])])
    calls = []
    owner = _replay(monkeypatch, draft, calls)
    available = True

    async def chart(user_id, before_time, *, current_record, source_id=None, **kwargs):
        assert tier != 'free' and user_id == user and current_record['id'] == parent and source_id in (None, prior)
        if available:
            return dict(version='emlis.kokoro.comparison.v1', revision='a' * 64, source_id=prior,
                        same_day=False, previous=before, current=now)

    owner.kokoro_comparison_source = chart
    result = run(owner.start(user, parent))
    assert result['state'] == 'COMPLETED' and result == run(owner.get(user, parent))
    text = result['current_observation']['text']
    available = False
    assert run(owner.get(user, parent))['current_observation']['text'] == text.replace('前日の記録', '前の記録')
    assert len(calls) == 1
    return text


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('worry,joy', [('strong', 'weak'), ('weak', 'strong')])
def test_earlier_concern_and_today_speaking_have_separate_degrees(
        natural_questions, qdb, monkeypatch, tier, worry, joy):
    text = _mixed_anticipation(
        natural_questions, qdb, monkeypatch, tier, '仕事',
        ('今日の会議で、自分の意見を伝えられてうれしかった。', '帰りに新しいノートを買った。', {'喜び': joy}),
        ('明日の会議で、自分の意見を伝えられるか不安。', 'ノートに話したいことを書いた。', {'不安': worry}),
        '意見が受け入れられた喜びが、新しいノートを買うという行動につながったのですね。')
    assert ('前日の記録では' in text) == (tier != 'free')
    assert ('不安' in text) == (tier != 'free')
    if tier != 'free':
        assert ('とても不安' if worry == 'strong' else '少し不安') in text
    assert ('とてもうれしかった' if joy == 'strong' else '少しうれしかった') in text
    assert '自分の意見を伝えられ' in text and '今日' in text and 'Emlis' in text
    assert not any(term in text for term in ('受け入れ', '明日', 'ノート', 'つながった', '自信', '安心'))


@pytest.mark.parametrize('memo,prior', [
    ('発表会で、最後までピアノを弾けて嬉しかったです。', '明日の発表会で最後までピアノを弾けるか不安です。'),
    ('朝の電車に間に合ったのがうれしい。', '朝の電車に間に合うか心配。'),
    ('きょうは一人で駅まで歩けてうれしかった。', '次は一人で駅まで歩けるかどうか不安。'),
])
def test_realized_ability_needs_the_writers_same_activity(memo, prior):
    from cocolon_meaning_experience_engine.observation_voice import receive_joy

    current = dict(memo=memo, category=['生活'], created_at='2026-12-10T00:00:00Z',
                   emotions=['喜び'], emotion_details=[dict(type='喜び', strength='strong')])
    past = dict(memo=prior, category=['生活'], created_at='2026-12-09T10:00:00Z',
                emotions=['不安'], emotion_details=[dict(type='不安', strength='weak')])
    draft = '不安が自信に変わったのですね。'
    plain = receive_joy(current, draft, [])
    assert 'とてもうれし' in plain and '自信' not in plain
    assert receive_joy(current, plain, []) is None
    assert receive_joy(current, draft, [dict(original=past)]).startswith('前の記録')
    for other in [dict(original=dict(past, memo='一人で公園まで歩けるか不安。')),
                  dict(original=dict(past, memo='妹が' + prior)),
                  dict(original=dict(past, category=['仕事'])),
                  dict(original=dict(past, created_at=current['created_at'])),
                  dict(original=past, answers=[dict(text='別の話です。')]),
                  dict(original=past, interpretation_corrections=[dict(user_explanation='友達の話です。')])]:
        assert receive_joy(current, draft, [other]) == plain
    assert receive_joy(current, draft, [dict(original=past)] * 2) == plain
    for changed in [dict(memo='兄は' + memo), dict(memo=f'「{memo}」と聞いた。'),
                    dict(memo_action='うれしかったのでノートを買った。'), dict(emotions=['平穏'])]:
        assert receive_joy(dict(current, **changed), draft, []) is None


def test_saying_something_does_not_establish_a_listeners_response_or_explain_a_purchase():
    from cocolon_meaning_experience_engine.observation_voice import receive_joy

    current = dict(memo='自分の意見を言えてうれしかったです。', memo_action='画材を買った。',
                   emotions=['喜び'], emotion_details=[dict(type='喜び', strength='medium')])
    opening = '自分の意見を言えたことがうれしかったのですね。'
    assert receive_joy(current, opening + 'Emlisも一緒に喜んでいます。', []) is None
    for addition in ('その意見が受け入れられてよかったですね。', 'その喜びから画材を買ったのですね。',
                     '喜びを形に残すために、画材を買いに行ったのですね。'):
        reply = receive_joy(current, opening + addition, [])
        assert '自分の意見を言えた' in reply and '画材' not in reply and '受け入れ' not in reply


@pytest.mark.parametrize('strength,draft,expected', [
    ('weak', 'うれしかった', '少しうれしかった'),
    ('medium', 'とてもうれしかった', '、うれしかった'),
    ('strong', '少しうれしかった', 'とてもうれしかった'),
])
def test_emlis_and_writer_do_not_share_the_same_strength(strength, draft, expected):
    from cocolon_meaning_experience_engine.observation_voice import receive_joy

    current = dict(memo='一人で駅まで歩けてうれしかった。', emotions=['喜び'],
                   emotion_details=[dict(type='喜び', strength=strength)])
    received = receive_joy(current, f'一人で駅まで歩けたことが{draft}のですね。Emlisもとてもうれしいです。', [])
    assert expected in received
    assert receive_joy(current, received, []) is None


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('joy,sad', [('strong', 'weak'), ('weak', 'strong')])
def test_meeting_then_parting_and_earlier_anticipation(natural_questions, qdb, monkeypatch, tier, joy, sad):
    text = _mixed_anticipation(
        natural_questions, qdb, monkeypatch, tier, '人間関係',
        ('久しぶりに祖母に会えてうれしかった。駅で別れた後は寂しかった。', '帰りの電車で写真を見返した。', {'悲しみ': sad, '喜び': joy}),
        ('明日、祖母に会えるのが楽しみ。', 'お土産を買った。', {'喜び': 'strong'}),
        '帰りに写真を見返したことで、温かい時間をもう一度心に留められたのですね。')
    assert ('前日の記録では、おばあさんに会えるのをとても楽しみに' in text) == (tier != 'free')
    assert ('とてもうれしかった' if joy == 'strong' else '少しうれしかった') in text
    assert ('駅で別れた後は、少し寂しかった' if sad == 'weak' else '駅で別れた後は、とても寂しかった') in text
    assert 'おばあさん' in text and 'Emlis' in text
    assert not any(word in text for word in ['温かい時間', '心に留め', '選んで', '記録して'])


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('worry,relief', [('strong', 'weak'), ('weak', 'strong')])
def test_anticipation_leaving_and_return_are_three_different_moments(
        natural_questions, qdb, monkeypatch, tier, worry, relief):
    text = _mixed_anticipation(
        natural_questions, qdb, monkeypatch, tier, '生活',
        ('久しぶりの運転。家を出る前は不安だったけど、無事に帰ってこられてほっとした。', '母を駅まで送った。',
         {'不安': worry, '平穏': relief}),
        ('明日、久しぶりに運転するのが不安。', '地図で駅までの道を確認した。', {'不安': relief}),
        'お母さんを駅まで送ったおかげで不安は消えたのですね。親思いの優しさが伝わってきました。')
    assert ('前日の記録では、久しぶりに運転するのが' in text) == (tier != 'free')
    assert 'お母さんを駅まで送った' in text and 'Emlis' in text
    present = text.split('家を出る前')[1]
    assert ('とても不安' if worry == 'strong' else '少し不安') in present
    assert ('心からほっとした' if relief == 'strong' else '少しほっとした') in present
    assert not any(word in text for word in ('地図', '親思い', '優しさ', '消えた', 'おかげ', '記録して'))


@pytest.mark.parametrize('memo,action,prior', [
    ('発表の前は不安でした。無事に終わって安心しました。', '資料をコピーした。', '明日の発表が心配。'),
    ('初めての試験。始まる前は心配だったけれど、何とか間に合ってほっとした。', '', '試験が不安。'),
    ('久々の演奏。始まるまでは不安だったけど、なんとか弾けてほっとした。', '水を飲んだ。', '久々に演奏することが不安。'),
])
def test_timed_relief_requires_an_unqualified_same_activity(memo, action, prior):
    from cocolon_meaning_experience_engine.observation_voice import receive_timed_relief

    current = dict(memo=memo, memo_action=action, category=['学習'], created_at='2026-12-10T00:00:00Z',
                   emotions=['平穏', '不安'], emotion_details=[dict(type='平穏', strength='weak'),
                                                          dict(type='不安', strength='strong')])
    earlier = dict(memo=prior, category=['学習'], created_at='2026-12-09T10:00:00Z', emotions=['不安'])
    draft = '不安を乗り越えて自信になったのですね。'
    plain = receive_timed_relief(current, draft, [])
    assert 'とても' in plain and '少し' in plain and '自信' not in plain
    assert receive_timed_relief(current, plain, []) is None
    assert receive_timed_relief(current, draft, [dict(original=earlier)]).startswith('前の記録')
    for other in [dict(original=dict(earlier, memo='明日の旅行が不安。')),
                  dict(original=earlier, answers=[dict(text='別のことです。')]),
                  dict(original=earlier, interpretation_corrections=[dict(user_explanation='妹の話です。')])]:
        assert receive_timed_relief(current, draft, [other]) == plain
    for changed in [dict(memo='妹は' + memo), dict(memo=f'「{memo}」と聞きました。'),
                    dict(memo_action='不安だったので資料を用意した。'), dict(emotions=['平穏'])]:
        assert receive_timed_relief(dict(current, **changed), draft, []) is None


def test_meeting_and_contact_keep_their_own_time_people_and_degrees():
    from cocolon_meaning_experience_engine.observation_voice import receive_visit

    current = dict(memo='父と話せて嬉しかったです。電話を切った後、少し悲しかったです。', memo_action='散歩をした。',
                   category=['人間関係'], created_at='2026-12-10T00:00:00Z', emotions=['喜び', '悲しみ'],
                   emotion_details=[dict(type='悲しみ', strength='weak'), dict(type='喜び', strength='strong')])
    prior = dict(category=['人間関係'], created_at='2026-12-09T01:00:00Z', emotions=['喜び'],
                 memo='明日は父と話せるのが楽しみ。')
    draft = 'お父さんと話せて少し嬉しかったのですね。電話を切った後は大きな悲しみに包まれたのですね。'
    received = receive_visit(current, draft, [])
    assert 'お父さんと話せたことがとてもうれしかった' in received and '電話を切った後は、少し悲しかった' in received
    assert receive_visit(current, received, []) is None
    for row in [dict(original=dict(prior, memo='母と話せるのが楽しみ。')),
                dict(original=dict(prior, memo='父に会えるのが楽しみ。')),
                dict(original=prior, interpretation_corrections=[dict(user_explanation='友人の話です。')]),
                dict(original=prior, answers=[dict(text='別の話です。')])]:
        assert receive_visit(current, draft, [row]) == received
    assert receive_visit(current, draft, [dict(original=prior)] * 2) == received
    assert receive_visit(current, draft, [dict(original=prior)]).startswith('前の記録')
    for changed in [dict(memo='妹は' + current['memo']), dict(memo_action='気分転換のために散歩をした。'),
                    dict(memo=f'「{current["memo"]}」と言われた。'), dict(emotions=['不安', '喜び'])]:
        assert receive_visit(dict(current, **changed), draft, []) is None
