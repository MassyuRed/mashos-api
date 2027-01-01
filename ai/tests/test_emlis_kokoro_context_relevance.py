"""Keep the two days and the optional graph paragraph separate."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json

import pytest

from cocolon_meaning_experience_engine import kokoro_history as reader
from cocolon_meaning_experience_engine.natural_reply import NaturalReply, QWEN_9B_NATURAL_ALIAS
import kokoro_weather_service as chart
from test_emlis_kokoro_repeated_concern import _pair
from test_emlis_natural_reply_application import _active_application_owner, insert_past, natural_case, qdb
from test_emlis_q2_application import run


_PREVIOUS = ('朝の通勤で各駅停車に乗った。隣のホームには急行が来ていた。',
             'ぎゅうぎゅうの車両で立っていくのはきつい。一本早く家を出て正解だった。')
_CURRENT = ('今朝も急行を見送って各駅停車に乗った。急行のほうも今日はがらがらだったけど。',
            '窓から見える川の桜をゆっくり眺めたかった。橋の手前の一本、ついに満開だ。')
_DRAFT = ('窓から見える桜が満開になったのを見つけられたのは、とても素敵な時間でしたね。\n\n'
          '昨日までは混雑する車両に揺られる大変さもありましたが、今日は一本早い各駅停車に乗ることで、'
          'ゆっくりと桜を眺めるゆとりが持てたようです。そんな穏やかな朝のひとときが、喜びとして伝わってきます。')
_PINNED = ('窓から見える桜が満開になったのを見つけられたのは、とても素敵な時間でしたね。\n\n'
           '前の記録には「一本早く家を出て正解だった」とありましたね。今日は各駅停車に乗ることで、'
           'ゆっくりと桜を眺めるゆとりが持てたようです。そんな穏やかな朝のひとときが、喜びとして伝わってきます。')


def _setup(current=_CURRENT, previous=_PREVIOUS, draft=_DRAFT, labels=('生活', '生活'),
           feelings=('喜び', '喜び'), amend=None):
    def edit(source, writer, comparison):
        old = source['past_user_records'][0]['original']
        for i, row in enumerate((source['current'], old)):
            event = (current, previous)[i][0]
            view = writer['records'][i]
            detail = dict(type=feelings[i], strength=('medium', 'weak')[i])
            meta = dict(category=[labels[i]], emotions=[feelings[i]], emotion_details=[detail])
            row.update(meta, memo_action=event)
            view['metadata'].update(meta)
            view['active_fields'].append(dict(field_path='memo_action', text=event, source_role='ORIGINAL_INPUT'))
            comparison[('current', 'previous')[i]] = {feelings[i]: detail['strength']}
        if amend:
            amend(source, writer, comparison)
    comparison, material, candidate = _pair(current[1], previous[1], change=edit)
    return comparison, material, replace(candidate, text=draft)


@pytest.mark.parametrize('tier', ['plus', 'premium'])
def test_one_weighed_reply_not_a_transferred_modifier_or_a_repeated_ending(
        natural_case, qdb, monkeypatch, tier):
    user, current_id, _, calls = natural_case
    qdb.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
    earlier_id = insert_past(qdb, user, _PREVIOUS[1])
    now = (datetime.now(chart.JST) - timedelta(days=1)).replace(hour=0, minute=5, second=0, microsecond=0)
    rows = []
    for i, (event, memo) in enumerate((_CURRENT, _PREVIOUS)):
        key = (current_id, earlier_id)[i]
        when = now - timedelta(minutes=10 * i)
        details = [dict(type='喜び', strength=('medium', 'weak')[i])]
        assert 'code' not in qdb.query(
            "update public.emotions set memo=$2,created_at=$3,emotions=array['喜び'],emotion_details=$4,"
            "memo_action=$5,category=array['生活'] where id=$1",
            [key, memo, when.astimezone(timezone.utc).replace(tzinfo=None).isoformat(), json.dumps(details), event])
        rows.append(dict(id=key, created_at=when.isoformat(), user_id=user, emotions=['喜び'],
                         emotion_details=details, is_secret=False))

    async def fetch(owner, *args, **kwargs):
        assert owner == user
        return [r for r in rows if not r["is_secret"]]

    async def provider(material):
        calls.append(material)
        return NaturalReply(_DRAFT, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    provider.model = QWEN_9B_NATURAL_ALIAS
    monkeypatch.setattr(chart, '_fetch_live_weather_rows', fetch)
    owner = _active_application_owner(monkeypatch, provider, 'paid', initial_follow=True)
    owner.natural_questions_enabled = False
    owner.watashi_map_source = None
    result = run(owner.start(user, current_id))
    assert result['current_observation']['text'] == _PINNED
    assert run(owner.get(user, current_id)) == result
    rows[1]['is_secret'] = True
    assert run(owner.get(user, current_id))['current_observation']['text'] == _PINNED
    assert 'code' not in qdb.query('delete from public.emotions where id=$1', [earlier_id])
    assert run(owner.get(user, current_id))['current_observation'] is None
    assert len(calls) == 1


@pytest.mark.parametrize('amend', [
    lambda s, w, c: s['past_user_records'][0].update(answers=['後で答えた。']),
    lambda s, w, c: s['past_user_records'][0].update(interpretation_corrections=['別件です。']),
    lambda s, w, c: w['records'][1].update(active_state='PENDING'),
    lambda s, w, c: w['records'][0]['active_fields'][0].update(text='異なる日記'),
    lambda s, w, c: w['records'][0].update(unknowns=['不明']),
    lambda s, w, c: s.update(current_answers=['前の話だけです。']),
])
def test_decline_on_disputed_or_unbound_sources(amend):
    graph, material, draft = _setup(amend=amend)
    assert reader.keep_past_qualifiers(material, draft) == draft
    assert not reader.omit_graph_coda(graph, material, draft)


def test_a_real_comparison_and_an_independent_history_source_do_not_conflict():
    graph, material, draft = _setup()
    assert reader.omit_graph_coda(graph, material, draft)
    assert reader.keep_past_qualifiers(material, draft).text == _PINNED
    assert not reader.omit_graph_coda(dict(graph, source_id='other'), material, draft)
    assert not reader.omit_graph_coda(dict(graph, previous_day_id='extra'), material, draft)
    assert not reader.omit_graph_coda(dict(graph, same_day=True), material, draft)
    assert not reader.omit_graph_coda(graph, material, replace(draft, text='今日はうれしかったのですね。'))
    assert reader.keep_past_qualifiers(replace(material, eius_context_json='補足'), draft) == draft


@pytest.mark.parametrize('prev,cur', [
    (_PREVIOUS, ('今日は一本早い各駅停車に乗った。', _CURRENT[1])),
    (_PREVIOUS, ('今朝は急行に乗った。', _CURRENT[1])),
    ((_PREVIOUS[0], '一本早く家を出たらいいのかな。'), _CURRENT),
    ((_PREVIOUS[0], '少し早く家を出た。'), _CURRENT),
    ((_PREVIOUS[0], '友人は「一本早く家を出る」と言っていた。'), _CURRENT),
])
def test_never_remove_a_supported_detail_or_borrow_a_different_activity(prev, cur):
    _, material, draft = _setup(cur, prev)
    assert reader.keep_past_qualifiers(material, draft) == draft


def test_a_different_event_or_speaker_does_not_need_the_same_label_noted_twice():
    for current, previous, labels, feeling in [
        (('市の住宅の抽選に落ちた。', '更新料が痛い。'), ('音楽室の抽選が外れた。', 'また会場を探すのか。'),
         ('生活', '趣味'), '悲しみ'),
        (('娘の学校の面談だった。', 'うまく話せただろうか。'), ('「面談で話せるかな」と友人がこぼした。', '私も気がかりだ。'),
         ('人間関係', '人間関係'), '不安'),
    ]:
        inputs = _setup(current, previous, '気がかりだったのですね。', labels, (feeling, feeling))
        assert reader.omit_graph_coda(*inputs)


def test_previous_uncertainty_is_not_necessarily_worry():
    current = ('資料館に寄ったら、絵が入口に飾ってあった。', 'あんなに大切にしてもらえるなんて！')
    past = ('資料館から展示したいと連絡が来た。', '本当に展示になるのかな。声をかけてもらえてうれしかった。')
    draft = '昨日までは展示になるかどうか不安なお気持ちもあったようですが、実際に絵を見てうれしかったのですね。'
    graph, material, candidate = _setup(current, past, draft)
    repaired = reader.keep_past_qualifiers(material, candidate)
    assert repaired.text == '前の記録には「本当に展示になるのかな」とありましたね。実際に絵を見てうれしかったのですね。'
    assert reader.omit_graph_coda(graph, material, repaired)
    for original in (past[1] + '不安だった。', '本当に展示になるのかな。ちょっと心配。', '本当に展示になるのかなと姉が言っていた。'):
        _, material, candidate = _setup(current, (past[0], original), draft)
        assert reader.keep_past_qualifiers(material, candidate) == candidate


def test_the_time_of_the_record_is_not_an_assertion_of_continuity():
    current = ('今日は来客があった。', 'レジは動かせた。')
    earlier = ('レジを教わった。', '列ができたら怖い。')
    text = '昨日までは、列ができるのが怖かったようですが、今日は手が動いたのですね。'
    for feeling, change in [('列ができるのが怖い。', True), ('列ができたらと思うと怖い。', True),
                            ('ずっと列ができるのが怖かった。', False)]:
        _, material, draft = _setup(current, (earlier[0], feeling), text, feelings=('不安', '不安'))
        assert reader.keep_past_qualifiers(material, draft).text == (
            text.replace('昨日までは', '前の記録では') if change else text)


def test_do_not_suppress_a_standalone_change_of_feeling_on_setting_alone():
    assert not reader.omit_graph_coda(*_setup(draft='今日は少し心配ですね。',
        labels=('仕事', '人間関係'), feelings=('不安', '平穏')))
    assert not reader.omit_graph_coda(*_setup(draft='昨日も今日も大変でしたね。'))


def test_two_authored_aims_preserve_the_distinction_without_surplus_inference():
    before = ('前田さんに窓口を任された。', '前に助けてもらったから、お返しがしたかった。恩を返せた気がする。')
    today = ('再び窓口を任された。', '今回は自分でも受付の業務をやってみたかった。うまくできてうれしい。')
    draft = ('受付の業務を自分一人でやり遂げたこと、本当にうれしいですね。\n\n'
             '前回はお返しに窓口を担当し、その積み重ねが今の手応えに結びついていますね。')
    graph, m, c = _setup(today, before, draft)
    actual = reader.keep_past_qualifiers(m, c)
    assert actual.text == ('前の記録には「前に助けてもらったから、お返しがしたかった」とありましたね。'
                           '今回は自分でも受付の業務をやってみたかったのですね。\n\nうまくできて、本当にうれしいですね。')
    assert reader.omit_graph_coda(graph, m, actual)
    for current, other, variant in [
        ((today[0], today[1].replace('自分でも', '自分一人で')), before, draft),
        ((today[0], today[1].replace('うまく', '前回のおかげで')), before, draft),
        (today, ('友達と話した。', before[1]), draft),
        (today, (before[0], 'お返しがしたかった。そう弟が言ってた。'), draft),
        (today, before, draft.split('その積み')[0] + '今回は自分で経験してみたかったのですね。'),
    ]:
        _, material, candidate = _setup(current, other, variant)
        assert reader.keep_past_qualifiers(material, candidate) == candidate


_PREVIOUS_INVITE = ('同僚たちに飲みに誘われた。もうくたくたで断って帰った。',
                    '座ったら立てなくなりそうだった。早く寝られると思うとほっとした。')
_REPEAT = ('仕事帰り、昨日と同じメンバーにまた飲みに誘われたけど、今日も断った。',
           '体はすっかり元気。今夜は一人でのんびりしたくて、まっすぐ帰れてほっとした。')
_MERGED = ('昨日も今日も、誘いを断って自分の時間を大切にできたことで、ほっとした気持ちで過ごせているのですね。'
           '体もすっかり元気になって、一人でのんびりすることを選べたことに、穏やかな充足感を感じているようです。')


def test_two_declines_same_feeling_different_reasons_across_fields():
    chart, m, c = _setup(_REPEAT, _PREVIOUS_INVITE, _MERGED, feelings=('平穏', '平穏'))
    reply = reader.declined_pair(m, c)
    assert reply.text == ('昨日はもうくたくたで、今夜は一人でのんびりしたくて、お誘いを断ったのですね。\n\n'
                          'まっすぐ帰れて、ほっとしたお気持ちが伝わってきます。')
    assert reader.omit_graph_coda(chart, m, reply)
    for current, past in [
        ((_REPEAT[0].replace('同じ', '別の'), _REPEAT[1]), _PREVIOUS_INVITE),
        ((_REPEAT[0].replace('飲み', '食事'), _REPEAT[1]), _PREVIOUS_INVITE),
        ((_REPEAT[0].replace('断った。', '断ろうと思った。'), _REPEAT[1]), _PREVIOUS_INVITE),
        ((_REPEAT[0], '今夜は一人でのんびりしたくて、まっすぐ帰れたらいいな。'), _PREVIOUS_INVITE),
        (_REPEAT, ('同僚たちに飲みに誘われた。もうくたくたで断って帰った。と兄が言った。', _PREVIOUS_INVITE[1])),
    ]:
        _, m, c = _setup(current, past, _MERGED, feelings=('平穏', '平穏'))
        assert not reader.declined_pair(m, c)


def test_distinct_participants_and_subjects_do_not_make_a_progression():
    before = ('事務所のコピー機の修理に来るはずの業者さん、連絡もなく二時間遅れてきた。', '待たされて腹が立った。')
    today = ('別の部署の長谷川さんが、私がまだ確認していない数字を「確認済み」で先方に出していた。',
             '私の名前まで載せるなら、一度は私に聞いてよ。腹が立って仕方なかった。')
    def omit(prior):
        return reader.omit_graph_coda(*_setup(today, prior, '名前まで載せられて、腹が立ちますね。',
                                               labels=('仕事', '仕事'), feelings=('怒り', '怒り')))
    assert omit(before)
    assert not omit((before[0].replace('業者', '長谷川'), before[1]))
    assert not omit((before[0], '数字の確認が進まず、腹が立った。'))


def test_other_speaker_does_not_resolve_yesterdays_uncertainty():
    before = ('夜、寝る前。', 'なんだか胸がざわざわする。何が気になってるのか、自分でも分からない。')
    today = ('朝、弟と台所で会った。「結果が気になって全然眠れなかった」って弟が言ってた。',
             '私は昨夜ぐっすり眠れた。今朝はいつもどおりの気分でパンを焼いた。')
    good = ('昨夜はぐっすり眠れて、今朝はいつもどおりの気分でパンを焼けたのですね。'
            '昨日の夜に感じていた胸のざわざわとは対照的に、平穏な朝を迎えられたことが伝わってきます。')
    guess = '弟さんの言葉を聞いて、少し状況が分かったような気持ちもあったかもしれませんね。'
    for source, expected in [(today, good), ((today[0], today[1] + '話を聞いて、少し状況が分かった。'), good + guess)]:
        chart, m, c = _setup(source, before, good + guess, feelings=('平穏', '不安'))
        repaired = reader.keep_past_qualifiers(m, c)
        assert repaired.text == expected
        assert reader.omit_graph_coda(chart, m, repaired)


def test_invite_with_separate_plans_or_location_only():
    old = ('先輩に映画に誘われた。予定があって断った。', '用事を済ませられて安心した。')
    today = ('昨日と同じ人に映画に誘われたけど、今日も断った。', '今日は家で絵を描きたくて、早く帰れて安心した。')
    graph, m, draft = _setup(today, old, '今日もお誘いを断ったのですね。', feelings=('平穏', '平穏'))
    answer = reader.declined_pair(m, draft)
    assert answer.text == ('昨日は予定があって、今日は家で絵を描きたくて、お誘いを断ったのですね。\n\n'
                           '早く帰れて、安心したお気持ちが伝わってきます。')
    assert reader.omit_graph_coda(graph, m, answer)
    _, m, draft = _setup(today, (old[0].replace('予定があって', 'ロビーで'), old[1]), _MERGED,
                         feelings=('平穏', '平穏'))
    assert reader.declined_pair(m, draft) is None


def test_guess_and_attached_advice_must_not_transfer_the_speakers_worry():
    before = ('夜、寝る前。', 'なんだか胸がざわざわする。何が気になってるのか、自分でも分からない。')
    action = '朝、弟と台所で会った。「結果が気になって全然眠れなかった」って弟が言ってた。'
    memo = '私は昨夜ぐっすり眠れた。今朝はいつもどおりの気分でパンを焼いた。'
    base = ('昨夜はぐっすり眠れて、今朝はいつもどおりの気分でパンを焼けたのですね。\n\n'
            '昨日の夜に感じていた胸のざわざわとは対照的に、今は平穏な気持ちで朝を迎えられていることが伝わってきます。')
    addition = ('弟さんの言葉を聞いて、少し状況が気にかかることもあるかもしれませんが、'
                'まずはご自身の穏やかな時間を過ごせていることを大切にしてくださいね。')
    for event, own, sentence, remove in [
        (action, memo, addition, True),
        (action.replace('弟', '先輩'), memo, addition.replace('弟さん', '先輩'), True),
        (action, memo + 'ただ、弟の結果も少し気にかかる。', addition, False),
        ('弟のことが心配だ。' + action, memo, addition, False),
        (action, memo, addition.replace('弟さん', '母さん'), False),
        (action, memo, '弟さんの言葉とは対照的な、穏やかな時間を過ごせて良かったです。', False),
        (action, memo, '弟さんの言葉を聞いて、いつもどおりに朝を迎えられたのですね。', False),
    ]:
        graph, m, c = _setup((event, own), before, base + sentence, feelings=('平穏', '不安'))
        actual = reader.keep_past_qualifiers(m, c)
        assert actual.text == (base if remove else base + sentence)
        assert reader.omit_graph_coda(graph, m, actual)

def test_a_different_happy_opening_cannot_make_the_two_wishes_causally_related():
    before = ('田辺さんから窓口を代わってほしいと言われて、いいですよと答えた。',
              'この前残業を手伝ってもらったから、少しでもお返しがしたかった。やっと返せた気がする。')
    today = ('今日も田辺さんに窓口を代わってくれないかと聞かれて、引き受けた。',
             '今回は自分でも一度、返品の手続きを最初からやってみたかった。ちゃんとできてうれしい。')
    text = ('仕事の場面で、返品の手続きを最初から自分で行うことができて、とても晴れやかな気持ちになれたのですね。\n\n'
            '昨日、田辺さんのお返しとして窓口を引き受けたことともつながっていて、'
            'そうした積み重ねが、今日のご自身の確かな手応えに結びついたように感じます。')
    graph, m, c = _setup(today, before, text)
    revised = reader.keep_past_qualifiers(m, c)
    assert revised.text == ('前の記録には「この前残業を手伝ってもらったから、少しでもお返しがしたかった」とありましたね。'
                            '今回は自分でも一度、返品の手続きを最初からやってみたかったのですね。\n\n'
                            'ちゃんとできて、うれしいですね。')
    assert reader.omit_graph_coda(graph, m, revised)
    other = replace(c, text=text.replace('返品の手続き', '受付の業務'))
    assert reader.keep_past_qualifiers(m, other) == other


@pytest.mark.parametrize('change,omit', [
    ('不安だった気持ちが、平穏な気持ちへと変わったのですね。', True),
    ('昨日のことを振り返って、不安に感じていた気持ちが、ほっとした平穏な気持ちに変わったことが伝わってきます。', True),
    ('平穏な気持ちが、不安な気持ちへと変わったのですね。', False),
    ('悲しみの気持ちが、平穏な気持ちへと変わったのですね。', False),
    ('不安だった気持ちが、平穏な気持ちへと変わったのでしょうか。', False),
    ('友人の不安だった気持ちが、平穏な気持ちへと変わったのですね。', False),
    ('昨日の弟の不安だった気持ちが、平穏な気持ちへと変わったのですね。', False),
    ('「不安だった気持ちが、平穏な気持ちへと変わったのですね。」', False),
])
def test_omit_only_an_already_received_change_in_the_verified_direction(change, omit):
    today = ('返事が来た。', '昨日は心配だったけど、ほっとした。')
    before = ('返事はまだ。', '不安だ。')
    graph, m, c = _setup(today, before, '昨日のことにほっとしたのですね。' + change, feelings=('平穏', '不安'))
    assert reader.omit_graph_coda(graph, m, c) is omit
    assert not reader.omit_graph_coda(dict(graph, source_id='independent'), m, c)


def test_echo_of_an_earlier_feeling_does_not_duplicate_a_kana():
    from cocolon_meaning_experience_engine.kokoro_history import _past_sound
    note = '胸がざわざわする。'
    line = '昨日の胸のざわざわわが、今は落ち着いたのですね。'
    assert _past_sound(line, note, note) == line.replace('ざわざわわ', 'ざわざわ')
    assert not _past_sound(line, note, note + 'ざわざわわ')
    assert not _past_sound(line, 'どきどきする。', note)
    assert not _past_sound('「' + line + '」', note, note)
    assert not _past_sound('昨日のそわそわした気持ちが伝わってきます。', 'そわそわした。', note)


def test_liking_the_result_does_not_mean_it_was_expected():
    current = ('この前の青い小鉢を初めて使った。', '自分で作った器で朝ごはんを食べられるのがこんなにうれしいとは。')
    old = ('陶芸教室で焼き上がった小鉢を受け取った。', '釉薬の見本よりずっと薄い青になった。これくらいの色、好きだなあ。')
    first = '陶芸教室で焼き上がった青い小鉢が、思い描いていた通りの色合いで手元に届いたのですね。'
    last = 'そのお気に入りの器で、いつもの朝ごはんをいただく時間が、とても幸せなひとときになったことが伝わってきます。'
    for memo in (old[1], '思い描いていた通りの青になった。'):
        _, material, candidate = _setup(current, (old[0], memo), first + '\n\n' + last)
        text = reader.keep_past_qualifiers(material, candidate).text
        assert ('思い描いていた通り' in text) == ('思い描いていた通り' in memo)
        if memo == old[1]:
            assert text.startswith('ご自身で作った器で、いつもの朝ごはん')
        assert reader.keep_past_qualifiers(replace(material, eius_reread=True), candidate) == candidate


def test_the_time_of_the_previous_photograph_is_unknown():
    current = ('橋でカメラを鞄から出してるうちにカワセミが川に飛び込んだ。', '今日は写真一枚もないけど、この目で見られたのがうれしい。')
    old = ('橋からカワセミを撮った。', '拡大したらくちばしの先までくっきり。やっと一枚撮れてうれしい。')
    draft = 'さきほどはくちばしの先までくっきり写った一枚が撮れて嬉しかったのですね。カメラを準備している間に、写真ではなくその目で見ることができたのですね。'
    _, material, candidate = _setup(current, old, draft)
    assert reader.keep_past_qualifiers(material, candidate).text == draft.replace('さきほど', '以前')
    _, material, candidate = _setup(current, (old[0], '先ほど' + old[1]), draft)
    assert reader.keep_past_qualifiers(material, candidate) == candidate


@pytest.mark.parametrize('degree,feeling', [
    ('ちょっと', 'うれしかった'), ('ずっと', 'さびしかった'),
    ('もっと', '悲しい'), ('やっと', '安心した'), ('ふと', '懐かしかった'),
])
def test_scene_boundary_never_splits_the_degree_word(degree, feeling):
    from emlis_thread_service import _split_degree_word
    assert _split_degree_word('姉が「また会おう」と言った。私はその言葉が' + degree + feeling + '。')
    assert not _split_degree_word('私はそのとき' + feeling + '。')
    assert not _split_degree_word('私は会えると' + feeling + '。')


@pytest.mark.parametrize('case', ['time', 'visit', 'shop'])
def test_a_previous_record_cannot_supply_the_object_of_today_s_joy(case):
    if case == 'time':
        today = ('夕食後、靴下を編み始めた。', '好きなことのできる時間があって、少し嬉しかった。まだ先の部分だけ。')
        before = ('編み物の道具を買った。', '手になじむ道具が見つかった。')
        draft = '靴下を編み始めたのですね。先ほど、道具を見つけた喜びが伝わります。'
        positive, negative = '時間があって、少し嬉しかった', '先ほど'
        details = [('喜び', 'weak')]
    elif case == 'visit':
        today = ('来週兄が来るので、焼菓子を分けておいた。', 'やっと思っていた味に近くなってうれしい。')
        before = ('焼菓子を作った。', '兄は喜ぶかな。')
        draft = '焼菓子が思っていた味に近くなって嬉しいのですね。来週お兄さんが喜んでいる様子を想像して、心が弾んでいるのですね。'
        positive, negative = '味に近くなって', '心が弾'
        details = [('喜び', 'strong')]
    else:
        today = ('駅で雑誌を買った。', '売店がまだ残っていてうれしかった。花屋がないのは少し寂しい。')
        before = ('散歩をした。', '新しい道を見つけた。')
        draft = '駅で雑誌を買えたことに喜びを感じたのですね。'
        positive, negative = '売店がまだ残っていて', '雑誌'
        details = [('喜び', 'medium'), ('悲しみ', 'weak')]

    def edit(source, writer, comparison):
        update = dict(emotions=[k for k, _ in details],
                      emotion_details=[dict(type=k, strength=v) for k, v in details])
        source['current'].update(update)
        writer['records'][0]['metadata'].update(update)

    _, material, candidate = _setup(today, before, draft, amend=edit)
    result = reader.keep_past_qualifiers(material, candidate)
    assert positive in result.text and negative not in result.text
    if case == 'shop':
        assert '少し寂しい' in result.text
    assert reader.keep_past_qualifiers(material, result) == result
    assert reader.keep_past_qualifiers(replace(material, eius_reread=True), candidate) == candidate
    writer = json.loads(material.writer_material_json)
    writer['records'][1]['active_state'] = 'PENDING'
    assert reader.keep_past_qualifiers(replace(material, writer_material_json=json.dumps(writer)), candidate) == candidate
