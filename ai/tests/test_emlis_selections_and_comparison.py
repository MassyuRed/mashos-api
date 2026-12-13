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


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('joy,sad', [('strong', 'weak'), ('weak', 'strong')])
def test_meeting_then_parting_and_earlier_anticipation(natural_questions, qdb, monkeypatch, tier, joy, sad):
    from test_emlis_natural_reply_application import insert_past

    memo = '久しぶりに祖母に会えてうれしかった。駅で別れた後は寂しかった。'
    user, parent, _, _ = natural_questions(tier=tier, memo=memo)
    prior = insert_past(qdb, user, '明日、祖母に会えるのが楽しみ。')
    now, before = {'悲しみ': sad, '喜び': joy}, {'喜び': 'strong'}
    for record, action, feelings in ((parent, '帰りの電車で写真を見返した。', now), (prior, 'お土産を買った。', before)):
        assert 'code' not in qdb.query(
            "update public.emotions set memo_action=$2,category=array['人間関係'],emotions=$3,emotion_details=$4 where id=$1",
            [record, action, list(feelings),
             json.dumps([dict(type=k, strength=v) for k, v in feelings.items()])])
    calls = []
    owner = _replay(monkeypatch, '帰りに写真を見返したことで、温かい時間をもう一度心に留められたのですね。', calls)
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
    assert ('前日の記録では、おばあさんに会えるのをとても楽しみに' in text) == (tier != 'free')
    assert ('とてもうれしかった' if joy == 'strong' else '少しうれしかった') in text
    assert ('駅で別れた後は、少し寂しかった' if sad == 'weak' else '駅で別れた後は、とても寂しかった') in text
    assert 'おばあさん' in text and 'Emlis' in text
    assert not any(word in text for word in ['温かい時間', '心に留め', '選んで', '記録して'])
    available = False
    assert run(owner.get(user, parent))['current_observation']['text'] == text.replace('前日の記録', '前の記録')
    assert len(calls) == 1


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
