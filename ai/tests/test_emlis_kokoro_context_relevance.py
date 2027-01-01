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
