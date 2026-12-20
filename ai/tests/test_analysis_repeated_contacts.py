"""Verify what separates conversations at the same time with the same person."""
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.timed_contacts import CONTACT_EDGE, comparison
from test_analysis_ordinary_structures import _recorded_pairs
from test_analysis_timed_contacts import _save


CALLS = (
    '昼休み、一度目に同僚に電話した。昼休み、二度目に同僚に電話した。'
    '昼休み、二度目に同僚に電話したのは、入館方法を聞きたかったからだ。'
    '昼休み、一度目に同僚に電話したのは、会議室の空きを確認したかったからだ。',
    '昼休み、同僚に電話した。昼休み、同僚に電話したのは、集合時刻を伝えたかったからだ。',
)
EMAIL = ('夜は、注文の個数を確認したかったので、叔母にメールを送った。',
         '夜は、届け先を伝えたかったので、叔母にメールを送った。')
FILES = (
    '午前、妹に案内図をメールで送った。午前、妹に乗車券をメールで送った。'
    '午前、妹に乗車券をメールで送ったのは、交通費を負担したかったからだ。'
    '午前、妹に案内図をメールで送ったのは、駅の出口を伝えたかったからだ。',
    '午後、妹に写真をメールで送った。午後、妹に写真をメールで送ったのは、景色を見せたかったからだ。',
)
DIRECT = ('朝、荷物の重さを確認したかったので、兄に電話した。朝、配送日を伝えたかったので、兄に電話した。',
          '夕方は、住所を聞きたかったので、兄に電話した。')


def _views(notes):
    saved = _save([(text, '') for text in notes])
    free, opening = map_projection_for_plan(saved, 'free')
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert all(n['explanation'] == n['title'] and n['context'] == [] for n in free['nodes'])
    assert brief.startswith(opening)
    assert [n['title'] for n in plus['nodes']] == [n['title'] for n in premium['nodes']]
    assert len({n['title'] for n in plus['nodes']}) == 2
    assert len(plus['edges']) == 1 and plus['edges'][0]['label'] == CONTACT_EDGE
    assert plus['edges'] == premium['edges'] and not any(n['context'] for n in plus['nodes'])
    assert map_projection_for_plan(json.loads(json.dumps(saved)), 'plus') == (plus, brief)
    assert map_projection_for_plan(json.loads(json.dumps(saved)), 'premium') == (premium, detail)
    return brief, detail, premium['nodes']


@pytest.mark.parametrize('pair', [
    CALLS,
    (CALLS[0].replace('一度目に同僚に電話した', '同僚に一度目の電話をかけた')
             .replace('二度目に同僚に電話した', '同僚に二度目の電話をかけた'), CALLS[1]),
])
def test_numbered_calls_survive_out_of_order_explanations(pair):
    brief, detail, nodes = _views(pair)
    assert brief.startswith('同僚に電話した理由\n')
    assert '会議室の空きを確認したかったので、同僚に一度目の電話をかけました。' in brief
    assert '入館方法を聞きたかったので、同僚に二度目の電話をかけました。' in brief
    assert '一度目の電話をかけたのは、会議室の空きを確認したかったからです。' in detail
    assert '二度目の電話をかけたのは、入館方法を聞きたかったからです。' in detail
    assert '別の記録では、集合時刻を伝えたくて、昼休みに同僚へ電話しました。' in detail
    assert nodes[0]['title'] == '昼休み、同僚への電話（一度目）／昼休み、同僚への電話（二度目）'
    assert nodes[0]['context'] == ['選んだ理由', '一度目は会議室の空きを確認したかった。二度目は入館方法を聞きたかった']
    assert nodes[1]['context'] == ['選んだ理由', '昼休みは集合時刻を伝えたかった']
    assert '三度目' not in str(nodes) + brief + detail


def test_identical_action_captions_use_the_stated_subject_without_assigning_an_order():
    brief, detail, nodes = _views(EMAIL)
    assert brief == ('叔母に連絡した理由\n夜は注文の個数を確認したかったので、叔母にメールを送りました。'
                     '別の記録では、届け先を伝えたかったので、夜に叔母へメールを送りました。')
    assert 'メールで叔母に確認したいことも、自分から伝えたいこともありました。' in detail
    assert [n['title'] for n in nodes] == ['夜、叔母にメールを送った（注文の個数）', '夜、叔母にメールを送った（届け先）']
    assert all(w not in brief + detail + str(nodes) for w in ['二通目', '二度目', '二回目', 'その後'])
    assert [n['context'][1] for n in nodes] == ['夜は注文の個数を確認したかった', '夜は届け先を伝えたかった']


def test_different_purposes_for_the_same_subject_do_not_invent_a_second_event():
    brief, detail, nodes = _views((EMAIL[0], EMAIL[1].replace('届け先', '注文の個数')))
    assert [n['title'] for n in nodes] == ['一方の記録／夜、叔母にメールを送った', 'もう一方の記録／夜、叔母にメールを送った']
    assert '別の記録' in brief and '別の記録' in detail


def test_each_delivery_keeps_the_sent_item_and_its_own_reason():
    brief, detail, nodes = _views(FILES)
    assert '駅の出口を伝えたかったので、妹に案内図をメールで送りました。' in brief
    assert '交通費を負担したかったので、妹に乗車券をメールで送りました。' in brief
    assert '妹に案内図をメールで送ったのは、駅の出口を伝えたかったからです。' in detail
    assert '妹に乗車券をメールで送ったのは、交通費を負担したかったからです。' in detail
    assert nodes[0]['title'] == '午前、妹に案内図をメールで送った／午前、妹に乗車券をメールで送った'
    assert '乗車券を送ったのは、交通費を負担したかったから' in nodes[0]['context'][1]
    assert '写真' not in str(nodes[0]) and '乗車券' not in str(nodes[1])


def test_two_reasons_written_directly_in_their_own_sentences_remain_attached():
    brief, detail, nodes = _views(DIRECT)
    assert '朝は荷物の重さを確認したかったので、兄に電話しました。' in brief
    assert '朝、兄に電話したのは、配送日を伝えたかったからです。' in detail
    assert nodes[0]['title'] == '朝、兄に電話した（荷物の重さ）／朝、兄に電話した（配送日）'
    assert nodes[0]['context'][1] == '荷物の重さを確認したかった。配送日を伝えたかった'
    assert not comparison([nodes[0]['explanation'].replace('配送日', '荷物の重さ'), nodes[1]['explanation']])


@pytest.mark.parametrize('note', [
    CALLS[0].replace('二度目', '1回目'), CALLS[0].replace('二度目', '１回目'),
    CALLS[0].replace('二度目', '最初'), CALLS[0].replace('二度目', '一度目'),
    CALLS[0].replace('二度目', '二通目'), CALLS[0].replace('二度目に同僚に電話したのは', '同僚に電話したのは'),
    CALLS[0].replace('二度目に同僚に電話したのは', '三度目に同僚に電話したのは'),
    CALLS[0].replace('二度目に同僚に電話したのは', '二度目に友人に電話したのは'),
    CALLS[0].replace('二度目に同僚に電話したのは', '二度目に同僚にメールを送ったのは'),
    CALLS[0].replace('二度目に同僚に電話したのは', '二度目に電話したのは'),
    CALLS[0].replace('入館方法', '姉が入館方法'), CALLS[0].replace('入館方法', 'たぶん入館方法'),
    CALLS[0].replace('二度目に同僚に電話した。', '二度目に同僚に電話する予定だ。'),
    CALLS[0] + '二度目は電話していません。', CALLS[0] + '実際にかけたのは先輩だ。',
    CALLS[0] + '二度目の理由は誤りです。', CALLS[0] + 'これは作り話です。',
    '「' + CALLS[0] + '」と聞いた。', '昼休み、同僚に電話した。' * 2 + CALLS[1],
])
def test_ambiguous_reported_or_retracted_actions_never_acquire_an_order(note):
    entries = _recorded_pairs(((note, ''), (CALLS[1], '')), 'timed_contacts')
    assert not any(e['connection'][1] == CONTACT_EDGE for e in entries)


@pytest.mark.parametrize('pair', [
    (FILES[0].replace('乗車券をメールで送ったのは', '写真をメールで送ったのは'), FILES[1]),
    (FILES[0].replace('乗車券をメールで送ったのは', 'メールを送ったのは'), FILES[1]),
    (FILES[0].replace('乗車券', '案内図'), FILES[1]),
    (DIRECT[0].replace('配送日', '荷物の重さ'), DIRECT[1]),
    (DIRECT[0] + '朝、兄に電話した。', DIRECT[1]),
    (DIRECT[0].replace('朝、', '朝の1回目は、'), DIRECT[1]),
])
def test_no_guessing_across_repeated_or_omitted_objects(pair):
    entries = _recorded_pairs([(s, '') for s in pair], 'timed_contacts')
    assert not any(e['connection'][1] == CONTACT_EDGE for e in entries)


TWICE = ('昼に母に二度電話した。二度目は、到着を伝えたかったからだ。一度目は、宿の住所を聞きたかったからだ。',
         '昼に母に電話した。昼に母に電話したのは、帰る時間を伝えたかったからだ。')


def test_explicit_count_can_bind_two_abbreviated_explanations_in_reverse_order():
    brief, detail, nodes = _views(TWICE)
    assert '宿の住所を聞きたかったので、母に一度目の電話をかけました。' in brief
    assert '母に二度目の電話をかけたのは、到着を伝えたかったからです。' in detail
    assert nodes[0]['context'] == ['選んだ理由', '一度目は宿の住所を聞きたかった。二度目は到着を伝えたかった']
    assert '帰る時間' not in str(nodes[0]) and '宿の住所' not in str(nodes[1])


def test_two_numbered_messages_are_not_confused_with_the_separate_record():
    notes = ('朝、妻に2通メールを送った。1通目は、金額を確認したかったからだ。2通目は、日程を知らせたかったからだ。',
             '夜、費用を伝えたかったので、妻にメールを送った。')
    brief, detail, nodes = _views(notes)
    assert '朝の1通目は金額を確認したかったので、妻にメールを送りました。' in brief
    assert '朝の2通目、妻にメールを送ったのは、日程を知らせたかったからです。' in detail
    assert '費用' not in str(nodes[0]) and '日程' not in str(nodes[1])


@pytest.mark.parametrize('before, after', [
    ('二度電話した', '何度か電話した'), ('二度電話した', '二度電話したい'),
    ('二度電話した', '二通電話した'), ('二度目は', '１回目は'),
    ('母に二度電話', '父が母に二度電話'), ('到着', '友人が到着'),
    ('到着', 'たぶん到着'), ('二度目は', 'もう一度後で電話した。二度目は'),
    ('二度目は、到着を伝えたかったからだ。', ''), ('二度目は', 'それは'),
])
def test_an_unverified_count_never_supplies_a_missing_recipient_or_action(before, after):
    entries = _recorded_pairs(((TWICE[0].replace(before, after), ''), (TWICE[1], '')), 'timed_contacts')
    assert not any(e['connection'][1] == CONTACT_EDGE for e in entries)
