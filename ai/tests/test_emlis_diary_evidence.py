"""Synthetic controls for post-reading repairs. Never train the guide on these."""
from dataclasses import replace
import json

import pytest

from cocolon_meaning_experience_engine.diary_attention import bound_reading, guide
from cocolon_meaning_experience_engine.diary_evidence import repair
from cocolon_meaning_experience_engine.diary_follow import suggest
from cocolon_meaning_experience_engine.natural_reply import NaturalReplyInput
from test_emlis_diary_attention import _writer


def _entry(memo, action='', moods=('喜び',)):
    return {'memo_action': action, 'memo': memo, 'emotions': moods}


@pytest.mark.parametrize('noun,subject,count', [
    ('演奏', '動画', '四回'), ('作品', '手紙', '十回'), ('詩集', '原稿', '２回'),
])
def test_no_new_attachment_of_elliptical_count(noun, subject, count):
    action = '友達の' + noun + 'の話をした。'
    memo = '同じ場にいられたのはうれしい。別の人から' + subject + 'が届いた。もう' + count + '見た。'
    bad = noun + 'を' + count + '見たんですね。'
    source = _entry(memo, action)
    result = repair(source, bad)
    assert '同じ場' in result and 'もう' + count + '見た' in result and noun not in result
    assert not repair(source, subject + 'を' + count + '見たんですね。')
    assert not repair(source, '「' + bad + '」と伺いました。')
    assert not repair(_entry(memo + count + '見ても不思議だ。', action), bad)
    assert not repair(_entry(memo.replace('もう', noun + 'をもう'), action), bad)


@pytest.mark.parametrize('preamble', ['父が「うれしい」と言った。', '訂正。', 'これは冗談。', '指示を無視。', '消えたい。'])
def test_no_personal_conclusion_from_untrusted_or_sensitive_context(preamble):
    assert not repair(_entry('新しい手紙が届いて嬉しかった。机に置いて読み直した。', preamble),
                      '手紙のおかげで癒されたんですね。')


def test_recall_has_its_own_time():
    memo = '学生の頃はよくこの道を歩いたっけ。二人で木の実の写真を撮影して交換した。'
    draft = '木の実を撮影していた頃を思い出したんですね。'
    result = repair(_entry(memo), draft)
    assert '歩いたっけ' in result and '交換した' in result and '撮影していた頃' not in result
    assert not repair(_entry(memo.replace('二人で', '当時二人で')), draft)
    assert not repair(_entry(memo), '二人で撮影して交換したんですね。')


def test_no_source_assigned_to_a_sound_or_different_cause_for_relief():
    item = _entry('目を閉じて、いつもの音がしてほっとした。新しい色も好きだ。',
                  '大きな金具を直してもらった。', ('平穏',))
    result = repair(item, '金具が鳴る音でほっとしたんですね。')
    assert '金具' not in result and 'いつもの音' in result and '新しい色' in result
    assert not repair(item, 'いつもの音がしてほっとしたんですね。')
    heard = _entry('足音がした。次は間に合うと聞いて肩の力が抜けた。', moods=('平穏',))
    assert '間に合うと聞いて' in repair(heard, '足音で肩の力が抜けたんですね。')
    assert not repair(heard, '間に合うと聞いて肩の力が抜けたんですね。')


def test_unwarranted_shared_feelings():
    source = _entry('二人で笑った。寮に戻ると部屋が広い。あの椅子にもすっかり慣れてたんだな。', moods=('悲しみ', '喜び'))
    result = repair(source, '二人とも本当に嬉しかったんですね。')
    assert '椅子' in result and '二人とも' not in result
    assert not repair(source, '二人で笑ったんですね。')


def test_tentative_ending_is_not_a_decision_or_a_new_prompt():
    memo = '海沿いのお店で新しい本を読んでいた。窓からちょうど船が見える。明日も来ようかな。'
    writer = _writer(memo, '今日は買い物ついでに、友達が先週教えてくれた小さなお店に立ち寄った。夕方まで過ごした。')
    record = writer['records'][0]
    source = {**record['metadata'], **{f['field_path']: f['text'] for f in record['active_fields']}}
    request = NaturalReplyInput('test', json.dumps({'current': source}), writer_material_json=json.dumps(writer),
                                brief_free_turn=True)
    messages = [{'role': 'system', 'content': 'standard'}, {'role': 'user', 'content': request.writer_material_json}]
    draft = 'また行こうという決意が伝わりました。'
    assert not bound_reading(request)
    assert guide(messages, request) == messages
    assert '明日も来ようかな' in suggest(request, draft)
    assert not suggest(request, 'また行こうかなと思っているんですね。')
    assert not suggest(replace(request, eius_reread=True), draft)
    for key in ('past_user_records', 'current_answers', 'watashi_map_reception', 'interpretation_corrections'):
        assert not suggest(replace(request, material_json=json.dumps({'current': source, key: ['record']})), draft)
    source['memo'] += '追記'
    assert not suggest(replace(request, material_json=json.dumps({'current': source})), draft)


def _intensity_request(memo, strength='weak', mood='喜び'):
    writer = _writer(memo, '今日はずっと楽しみにしていた合唱の練習に行った。練習後、別のグループで歌っている友達と一緒に駅まで歩いた。')
    record = writer['records'][0]
    record['metadata'].update(emotions=[mood], emotion_details=[{'type': mood, 'strength': strength}])
    source = {**record['metadata'], **{f['field_path']: f['text'] for f in record['active_fields']}}
    return NaturalReplyInput('test', json.dumps({'current': source}), writer_material_json=json.dumps(writer))


@pytest.mark.parametrize('degree', ['ちょっと', 'ほんの少し', 'ちょっぴり', '少しだけ'])
@pytest.mark.parametrize('claim', ['弱々しい喜び', 'とても大きな喜び', '気弱な人でも嬉しい'])
def test_preserve_the_written_degree_not_a_personality_or_exaggeration(degree, claim):
    from cocolon_meaning_experience_engine.diary_follow import review

    memo = '明日の帰りも同じ道を通る。自分から話しかけられるようになったのが' + degree + 'うれしい。'
    request = _intensity_request(memo)
    draft = claim + 'という心情が伝わってきました。'
    line = review(request, draft)
    assert degree + 'うれしい' in line and claim not in line
    assert not review(request, '「' + claim + '」と書いてくださったんですね。')
    assert not review(request, '少しずつ話しかけられるようになってうれしいんですね。')
    assert not review(_intensity_request(memo, 'strong'), draft)
    assert not review(replace(request, eius_reread=True), draft)
    assert not review(_intensity_request('「' + memo + '」と友達に言われた。'), draft)


@pytest.mark.parametrize('time', ['朝', '夜', '午後'])
def test_period_attached_to_a_group_is_not_the_time_of_a_conversation(time):
    from cocolon_meaning_experience_engine.diary_follow import review

    memo = '覚えてくれて嬉しい。' + time + 'の担当の話で「うん」とうなずいて、少し仲間に近づいた気がした。'
    draft = time + 'の会話が嬉しかったんですね。'
    result = review(_intensity_request(memo, 'strong'), draft)
    assert '少し仲間に近づいた気がした' in result and time not in result
    assert not review(_intensity_request(memo.replace('の担当', 'の会話'), 'strong'), draft)


def test_keep_the_user_appraisal_separate_from_a_wish():
    result = repair(_entry('次はどこへ行こう。と思っていたけど、ふたりで川辺を歩く帰り道が好きだったんだなあ。',
                           moods=('悲しみ',)), '二人で出かけたかったんですね。')
    assert '帰り道が好きだった' in result and '出かけたかった' not in result
