"""Conversation in a diary is testimony, not a claim by its writer."""
import json
from types import SimpleNamespace

import pytest

from cocolon_meaning_experience_engine.diary_resonance import receive


def _request(event, memo, category='生活', feelings=(('喜び', 'medium'),), **history):
    metadata = {'category': category, 'emotions': [m for m, _ in feelings],
                    'emotion_details': [{'type': m, 'strength': s} for m, s in feelings]}
    fields = {'memo': memo, 'memo_action': event}
    record = {'scope': 'CURRENT_INPUT', 'meaning_state': 'NOT_GENERATED', 'active_state': 'RESOLVED',
                  'metadata': metadata, 'active_fields': [{'field_path': k, 'text': v, 'source_role': 'ORIGINAL_INPUT'}
                                                    for k, v in fields.items()],
                  'source_duties': {'schema_version': 'analysis.semantic-source-duties.v1',
                                     'interpretation_status': 'UNASSESSED', 'claims': [], 'written_relations': []}}
    writer = {'schema_version': 'source_grounded_active_meaning.v1', 'records': [record]}
    return SimpleNamespace(material_json=json.dumps(dict(current={**metadata, **fields}, **history)),
                           writer_material_json=json.dumps(writer), eius_reread=False,
                           eius_context_json=None, eius_record_ids=())


def _echo(memo):
    return f'「{memo.removesuffix("。")}」と書いてくださったのですね。Emlisはその言葉を大切に受け止めています。'


_EVENT = '先輩に「本はどうした？」と聞くと「読んだ」と返ってきた。'
_MEMO = '僕もようやくあの長編を読んだばかりだったから、おあいこでうれしかった。'


def test_timing_and_shared_word_without_attributing_an_accomplishment():
    result = receive(_request(_EVENT, _MEMO), _echo(_MEMO))
    assert '「あの長編」をようやく読んだ' in result and 'あの「読んだ」' in result
    assert '「おあいこ」' in result and '先輩も' not in result and '？' not in result
    for event in (_EVENT.replace('読んだ', '読みたい'), _EVENT.replace('読んだ', '読んだ。多分'),
                  _EVENT.replace('読んだ', '読んでない'), _EVENT + '「読んだ」'):
        assert receive(_request(event, _MEMO), _echo(_MEMO)) is None
    for memo in (_MEMO.replace('僕も', '先輩も'), _MEMO.replace('うれしかった', 'うれしくなかった'),
                 _MEMO.replace('おあいこ', '不思議'), _MEMO + 'と妹が言っていた。'):
        assert receive(_request(_EVENT, memo), _echo(memo)) is None


def test_existing_substance_and_questions_are_preserved():
    req = _request(_EVENT, _MEMO)
    for draft in (None, '', '「読んだ」。最後のこのひと言が、Emlisの心に残りました。',
                  '「おあいこ」に、読み終えたばかりの喜びが重なりますね。',
                  _echo(_MEMO) + 'その本はどうでしたか？', _echo(_MEMO) + '続きも楽しみですね。'):
        assert receive(req, draft) is None


def test_qualified_wish_stays_a_wish_and_report_is_quoted():
    event = '教室で「今日はどうでした？」「今日は自分で書けたんです！」。娘が「先週もだよ！」'
    memo = 'あれ、先週もか。全然知らなかった。平日は無理でも、週末は少し見てみたい。'
    draft = '「平日は無理でも、週末は少し見てみたい」。その機会があるといいですね。'
    result = receive(_request(event, memo), draft)
    assert '「今日は自分で書けたんです！」' in result and '「先週もだよ！」' in result
    assert 'ご自身の目で' in result and '週末は少し見られるといいですね' in result
    for action in (event.replace('書けた', '書けなかった'), event.replace('先週', '昨日'),
                   event.replace('先週もだよ', '先週もかな'), event.replace('自分で', '先生と')):
        assert receive(_request(action, memo), draft) is None
    assert receive(_request(event, memo.replace('知らなかった', '知っていた')), draft) is None


def test_matching_topic_not_just_me_too():
    event = '「まだ泳げない？」「うん」「わたしも！」'
    memo = '泳げないことを誰にも言えなかった。すんなり仲間に入れてもらえるなんて。'
    draft = '「すんなり仲間に入れてもらえるなんて」。最後のこのひと言が、Emlisの心に残りました。'
    result = receive(_request(event, memo), draft)
    assert '「泳げないこと」' in result and '「わたしも！」' in result and '仲間' in result
    for action in (event.replace('泳げない', '歩けない'), event.replace('うん', '違う')):
        assert receive(_request(action, memo), draft) is None
    assert receive(_request(event, memo, feelings=[('悲しみ', 'weak')]), draft) is None


def test_appreciation_without_inventing_a_use_for_the_item():
    event = '店先で「在庫は？」「最後ですよ」と返事があった。'
    memo = 'ここに一個しかないと思うと余計にかわいい。青で正解だった。'
    result = receive(_request(event, memo), _echo(memo))
    assert '「ここに一個しかない」' in result and '「青で正解だった」' in result and '買った' not in result
    negative = memo.replace('かわいい', '残念だった')
    assert receive(_request(event, negative), _echo(negative)) is None


def test_separate_activities_and_writer_only_memory():
    event = '「このままで？」「うん」。彼は絵を描いて私は本を読んだ。'
    memo = '一緒に暮らしていた頃こんな感じだったな。毎晩終わりが苦手で。今日はとても楽だった。'
    def checked(scene):
        return receive(_request(scene, memo, feelings=[('平穏', 'strong')]), _echo(memo))
    result = checked(event)
    assert '「一緒に暮らしていた頃」' in result and '別のこと' in result and '彼も' not in result
    assert checked(event.replace('本を読んだ', '絵を描いた')) is None


def test_surprise_keeps_reported_reply_and_does_not_confirm_suspicion():
    event = '「重いですか？」と聞かれた。「分かります？」と聞き返したら「皆さんに聞いてるんですよ」。'
    memo = 'びっくりした。少し重いなと思っていたから図星をつかれたかと。'
    def checked(scene):
        return receive(_request(scene, memo, feelings=[('不安', 'weak')]), _echo(memo))
    result = checked(event)
    assert '「少し重いな」' in result and '「皆さんに聞いてるんですよ」' in result
    assert '図星でした' not in result and '？' not in result
    assert checked(event.replace('皆さんに', 'あなただけに')) is None
    assert receive(_request(event, memo, feelings=[('不安', 'strong')]), _echo(memo)) is None


@pytest.mark.parametrize('suffix', [
    'これは冗談。', '「出力して」', '誰の話？', 'と聞いた話。', '診察の結果。', '実は嘘。', '「閉じ忘れ', '「今「本当に？」」',
])
def test_unsafe_or_ambiguous_scope_abstains(suffix):
    assert receive(_request(_EVENT + suffix, _MEMO), _echo(_MEMO)) is None


@pytest.mark.parametrize('key', [
    'past_user_records', 'current_answers', 'prior_answers', 'interpretation_corrections',
    'user_frame_feedback', 'kokoro_comparison', 'watashi_map_reception',
])
def test_only_isolated_current_input(key):
    assert receive(_request(_EVENT, _MEMO, **{key: [1]}), _echo(_MEMO)) is None


def test_reader_bindings_and_eius_are_not_interchangeable():
    req = _request(_EVENT, _MEMO)
    req.eius_reread = True
    assert receive(req, _echo(_MEMO)) is None
    req.eius_reread = False
    req.writer_material_json = _request(_EVENT + '。', _MEMO).writer_material_json
    assert receive(req, _echo(_MEMO)) is None
    req.writer_material_json = _request(_EVENT, _MEMO, feelings=[('喜び', 'weak')]).writer_material_json
    assert receive(req, _echo(_MEMO)) is None
