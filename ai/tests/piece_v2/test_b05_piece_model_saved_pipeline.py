"""Model receipt to existing saved Piece, with isolated SQL and synthetic IO.

The provider HTTP response is fixed CPU material, or an explicitly supplied
private recorded 4B response. Replaying recorded raw is not a new GPU call.
The saved adapter, provider parser, CMEE/B8, Safety, SQL and read owners run.
"""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path

import httpx
import pytest

from piece_model_source import (CMEE_9B_SELECTOR, CMEE_SELECTOR, NINE_B_MODEL, NINE_B_PROVIDER,
                                Shared4BPieceModelSource, SharedPieceModelSource)
from piece_v2_contract import PieceContractError
import test_cmee_piece_request_saved_pipeline as saved
import test_emlis_two_preparations as questions
from test_cmee_piece_request_saved_pipeline import _finish_saved_request, _prepare_saved_request, _run_saved_request
import test_b05_refined_preview_saved_pipeline as refined
from test_b05_refined_preview_saved_pipeline import _run_refined_pipeline

# Pytest resolves these fixtures by name.
consent = questions.consent
saved_piece_db = saved.saved_piece_db
refined_pipeline_db = refined.refined_pipeline_db


def _assert_written_memo(result, paragraphs):
    """Check what was actually shown, persisted, replayed and read by the owner."""
    text = '\n\n'.join(paragraphs)
    digest = hashlib.sha256(text.encode()).hexdigest()
    for stage in ('preview', 'replay', 'persisted_row', 'detail'):
        artifact = result[stage]
        assert artifact['content_payload']['body_blocks'] == paragraphs
        assert artifact['piece_text'] == text
        assert artifact['piece_text_hash'] == digest
    assert result['detail']['visibility_scope'] == 'private'
    assert result['source_unchanged'] and result['emlis_unchanged']
    assert result['quota_consumptions'] == 1


def _assert_refused_without_writes(db, monkeypatch, state):
    with pytest.raises(PieceContractError, match='^PIECE_SOURCE_NOT_ELIGIBLE$'):
        _finish_saved_request(db, monkeypatch, state)
    for table in ('piece_records', 'piece_quota_consumptions'):
        assert db.query(f'SELECT 1 FROM public.{table} WHERE owner_user_id=$1', [state['owner']])['rows'] == []
    assert db.query('SELECT public.emlis_parent_source(e) AS original FROM public.emotions e WHERE id=$1',
                    [state['source_id']])['rows'][0]['original'] == state['original']


@pytest.mark.parametrize(('memo', 'action', 'expected'), [
    ('友達と初めて釣りに行った。\n魚は釣れなかった。\n少し悔しかった。\n次は大物を釣りたい。', '',
     '友達と初めて釣りに行った。魚は釣れなかった。\n\n少し悔しかった。次は大物を釣りたい。'),
    ('今日は散歩した。\r\n公園で鳥を見た。\r\n久しぶりに写真を撮った。\r\n楽しかった。\r\n次は海に行きたい。', '',
     '今日は散歩した。公園で鳥を見た。\n\n久しぶりに写真を撮った。楽しかった。\n\n次は海に行きたい。'),
    ('もう動きたくないな', '', 'もう動きたくないな'),
    ('もう寝たいな', '', 'もう寝たいな'),
    ('明日ゆっくり休もう', '', '明日ゆっくり休もう'),
    ('早く寝ようと思う', '', '早く寝ようと思う'),
    ('やっと終わった！！', '', 'やっと終わった！！'),
    ('楽しかった！！', '', '楽しかった！！'),
    ('楽しかった！！次も行きたい。', '', '楽しかった！！次も行きたい。'),
    ('今夜は寝たいな', '', '今夜は寝たいな'),
    ('少し休もうかな', '', '少し休もうかな'),
    ('明日は休もうと思ってる', '', '明日は休もうと思ってる'),
    ('テスト', '', 'テスト'),
    ('テスト。', '', 'テスト。'),
    ('散歩した', '', '散歩した'),
    ('今日は少し悲しかった', '', '今日は少し悲しかった'),
    ('', '疲れた', '疲れた'),
    ('朝', '', '朝'),
    ('また海を見に行きたい。', '', 'また海を見に行きたい。'),
])
def test_saved_original_literal_piece_keeps_the_written_line_through_reread(
        saved_piece_db, monkeypatch, memo, action, expected):
    def unexpected_model():
        pytest.fail('A literal Piece must not ask the model to add words')

    monkeypatch.setattr('piece_model_source.application_piece_model_source', unexpected_model)
    record = dict(id='original-literal-line',
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
        memo=memo, memo_action=action, category=['生活'], emotions=['平穏'],
        emotion_details=[dict(type='平穏', strength='weak')])
    prepared = _prepare_saved_request(saved_piece_db, monkeypatch, record, tier='free',
                                      receive_questions=False)
    if not memo:
        # An action alone must never be substituted for a missing thought.
        assert action == expected
        _assert_refused_without_writes(saved_piece_db, monkeypatch, prepared)
        return
    lines = memo.splitlines()
    assert ''.join(lines) == expected.replace('\n', '')
    # Three blocks at most. With no blank lines the shortest adjacent
    # lines share a block, retaining every word in its original order.
    if len(lines) == 4:
        paragraphs = [lines[0], lines[1] + lines[2], lines[3]]
    elif len(lines) == 5:
        paragraphs = [lines[0] + lines[1], lines[2], lines[3] + lines[4]]
    else:
        paragraphs = [expected]
    result = _finish_saved_request(saved_piece_db, monkeypatch, prepared, expected_piece_author_calls=0)
    _assert_written_memo(result, paragraphs)


@pytest.mark.parametrize(('memo', 'action'), [
    ('公園を歩いた。\n\n花を見た。\n嬉しかった。', ''),
    ('公園を歩いた。\n資料を。\n花を見た。\n嬉しかった。', ''),
    ('公園を歩いた。\n散歩した。\n花を見た。\n嬉しかった。', '写真を撮った。'),
    ('今日はよく眠れた\n資料を\n散歩した\nまた行きたい', ''),
    ('今日はよく眠れた\n体が軽い\n母が言った\n今夜は早く寝よう', ''),
    ('今日はよく眠れた\n体が軽い\n散歩した\n早く寝たい', '公園を歩いた'),
    ('今日はよく眠れた\n体が軽い\n散歩した\n友人の田中さんと話した', ''),
    ('今日はよく眠れた\n体が軽い\n散歩した\npassword=example-value', ''),
    ('今日はよく眠れた\n体が軽い\n散歩した\nお茶を飲んだ\n散歩した\n家に帰った\n早く寝たい', ''),
    ('今朝は資料を', ''),
    ('それを読む', ''),
    ('それを読みたい。', ''),
    ('明日どこに行きますか', ''),
    ('何が嬉しかった！！', ''),
    ('それを見た！！', ''),
    ('やり終えた！！次は。', ''),
    ('今日は楽しかった！？', ''),
    ('友人の田中さんが嬉しかった！！', ''),
    ('明日も頑張ろう！！', ''),
    ('うれしかった！！', '手紙を読んだ。'),
    ('友人の田中さんに連絡した', ''),
    ('test@example.test', ''),
    ('password=example-value', ''),
    ('テスト', '散歩した'),
    ('。', ''),
    ('', ''),
])
def test_literal_piece_requires_an_eligible_single_saved_line(memo, action):
    from piece_v2_generation import PieceSourceSnapshot, saved_original_literal_piece
    from piece_v2_contract import canonical_json_bytes

    record = dict(id='literal-source', created_at='2026-12-05T00:00:00Z', memo=memo,
                  memo_action=action, category=['生活'], emotions=['平穏'],
                  emotion_details=[dict(type='平穏', strength='weak')])
    source = PieceSourceSnapshot('literal-owner', record['id'], 'emlis.current_input_bundle.v1',
        '\n\n'.join(field for field in (memo, action) if field), saved_original_json=canonical_json_bytes(record))
    assert saved_original_literal_piece(source) is None


@pytest.mark.parametrize('tier', ['free', 'plus'])
def test_piece_preserves_indented_thought_paragraphs(saved_piece_db, monkeypatch, consent, tier):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE

    paragraphs = [
        '先に受付の人数を数えた。',
        '並んでいる人が増えたので助っ人を頼めてほっとした。',
        '次は看板を先に置きたい。',
    ]
    indented = [paragraphs[0], '\u3000' + paragraphs[1], '\u3000\u3000' + paragraphs[2]]
    record = dict(id='indented-thought',
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
        memo='\n'.join(indented), memo_action='入口の看板はまだ出していない。',
        category=['生活'], emotions=['平穏'], emotion_details=[dict(type='平穏', strength='medium')])
    seen = _provider(monkeypatch, record['id'], indented, realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    result = _run_with_consent(saved_piece_db, monkeypatch, consent, record, tier=tier)
    assert len(seen) == 1
    _assert_written_memo(result, paragraphs)


@pytest.mark.parametrize('tier', ['free', 'plus'])
@pytest.mark.parametrize('changed', [False, True])
def test_piece_recovers_copied_paste_padding_but_preserves_the_written_words(
        saved_piece_db, monkeypatch, consent, tier, changed):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE

    first, second = '昨日は雨でした。', '道で友達に会いました。'
    original = [first, '\u00a0' + second + '\u2009']
    record = dict(id='pasted-paragraph-padding',
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
        memo='\n'.join(original), memo_action='', category=['生活'],
        emotions=['平穏'], emotion_details=[dict(type='平穏', strength='medium')])
    model_blocks = [first, '\u00a0道で友達に会いませんでした。\u2009'] if changed else original
    seen = _provider(monkeypatch, record['id'], model_blocks,
                     realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    state = _prepare_saved_request(saved_piece_db, monkeypatch, record, tier=tier)
    consent(state['owner'])
    if changed:
        _assert_refused_without_writes(saved_piece_db, monkeypatch, state)
    else:
        _assert_written_memo(_finish_saved_request(saved_piece_db, monkeypatch, state), [first, second])
    assert len(seen) == 1


@pytest.mark.parametrize('tier', ['free', 'plus'])
def test_piece_uses_the_written_focus_when_short_paragraphs_exceed_the_limit(
        saved_piece_db, monkeypatch, consent, tier):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE

    focus = ('私が今回の記録に残したいのは、帰る時刻を聞いてから合唱会の案内を引き受けたいことです。'
             'まだ、返事はしていません。')
    paragraphs = ['朝は窓を開けました。', focus, '練習用の譜面を受け取りました。', '会場の入口を確かめました。']
    record = dict(id='four-short-thought-paragraphs',
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
        memo='\n\n'.join(paragraphs), memo_action='', category=['趣味'],
        emotions=['平穏'], emotion_details=[dict(type='平穏', strength='medium')])
    seen = _provider(monkeypatch, record['id'], [focus],
                     realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    state = _prepare_saved_request(saved_piece_db, monkeypatch, record, tier=tier)
    consent(state['owner'])
    result = _finish_saved_request(saved_piece_db, monkeypatch, state, expected_piece_author_calls=0)
    # Preserve the complete note including the unanswered invitation.
    # Four explicitly separated paragraphs become three in authored order.
    _assert_written_memo(result, [paragraphs[0] + focus, *paragraphs[2:]])
    assert seen == []


@pytest.mark.parametrize(('tier', 'memo', 'action', 'draft', 'expected'), [
    ('free', '一人で海を眺めている', '帰宅後に窓を開けました。', '一人で海を眺めている', '一人で海を眺めている'),
    ('plus', '手芸の時間を楽しんでいる', '昼食後に手紙を読みました', '手芸の時間を楽しんでいる。', '手芸の時間を楽しんでいる'),
    ('free', '今朝は少し寂しかった', '玄関の鍵を開けました。', '今朝は少し寂しかった', '今朝は少し寂しかった'),
    ('plus', '駅前で夜桜を見ました', '案内の手紙を読みました', '駅前で夜桜を見ました', '駅前で夜桜を見ました'),
    ('plus', '今朝は少し寂しかった', '玄関の鍵を開けました', '今朝はとても寂しかった', None),
    ('free', '散歩した', '北側の窓を開けました。', '散歩した', '散歩した'),
    ('plus', '散歩しなかった', '北側の窓を開けました。', '散歩しなかった。', '散歩しなかった'),
    ('plus', '散歩しなかった', '北側の窓を開けました。', '散歩した', None),
    ('plus', '資料を', '北側の窓を開けました。', '資料を', None),
    ('plus', '散歩した', 'だから、北側の窓を開けました。', '散歩した', None),
    ('plus', '散歩した', '午後の散歩を終えました。', '散歩した', None),
])
def test_piece_rereads_a_complete_short_thought_in_a_two_field_record(
        saved_piece_db, monkeypatch, consent, tier, memo, action, draft, expected):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE

    record = dict(id='short-independent-plain-memo',
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
        memo=memo, memo_action=action, category=['生活'], emotions=['平穏'],
        emotion_details=[dict(type='平穏', strength='medium')])
    seen = _provider(monkeypatch, record['id'], [draft],
                     realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    state = _prepare_saved_request(saved_piece_db, monkeypatch, record, tier=tier)
    consent(state['owner'])
    # Even when the unused draft reverses the polarity or strengthens a
    # feeling, no draft and no text from the action field may enter the Piece.
    result = _finish_saved_request(saved_piece_db, monkeypatch, state, expected_piece_author_calls=0)
    assert seen == []
    _assert_written_memo(result, [memo])
    if expected is not None:
        assert result['detail']['piece_text'] == expected
    elif draft != memo:
        assert result['detail']['piece_text'] != draft


@dataclass(frozen=True)
class _WrittenMemo:
    """The whole memo must survive, regardless of old two-field draft eligibility."""

    draft_eligible: bool
    model_calls: int = 0


def _draft_case_id(value):
    # Preserve the IDs used for independently replaying historical draft cases.
    return str(value.draft_eligible) if isinstance(value, _WrittenMemo) else None


@pytest.mark.parametrize('tier, memo, action, draft, eligible', [
    # A written physical state can end a thought. Neither the preceding
    # event nor a selected feeling supplies its subject, polarity or cause.
    ('free', '今朝はよく眠れた\n体が軽い', '', None, True),
    ('plus', '朝から会議が続いた。頭が重い', '', ['朝から会議が続いた。頭が重い。'], True),
    ('free', '書類の提出が終わった\n肩の荷が下りた', '', None, True),
    ('plus', '初めて舞台に立った。今も胸がいっぱい', '', None, True),
    ('free', 'たくさん歩いた\n足が痛い', '', None, True),
    ('plus', 'ずっと練習してきた曲を弾けた。とても気分がいい', '', None, True),
    ('free', '今日は早く帰れた。気持ちが軽い', '帰りにパンを買った。',
     ['今日は早く帰れた。気持ちが軽い。'], True),
    ('plus', '雨の中を歩いた\n手が冷たい', '夕方に本を読んだ。', None, True),
    ('free', 'たっぷり眠れた\n今は頭が痛くない', '', None, True),
    ('plus', '山道を歩いた\nまだ足が痛い', '', None, True),
    ('free', 'たくさん走った\n今はもう足が痛くありません', '', None, True),
    ('free', '朝から会議が続いた。頭が重い', '', ['朝から会議が続いたので頭が重い'], False),
    ('plus', 'たくさん歩いた\n足が痛い', '', ['たくさん歩いた', '足が痛くない'], False),
    ('free', '朝から会議が続いた。頭が重い', '', ['朝から会議が続いた。頭が痛い'], False),
    ('plus', '昨日はよく眠れた\n体が軽い', '', ['昨日はよく眠れた', '体が軽かった'], False),
    ('free', '雨の中を歩いた\n手が冷たい', '手を洗った。', None, _WrittenMemo(False, model_calls=1)),
    ('plus', '雨の中を歩いた\n手が冷たいので', '', None, _WrittenMemo(False)),
    ('free', '雨の中を歩いた\nどこが痛い', '', None, _WrittenMemo(False)),
    ('plus', '雨の中を歩いた\n手が冷たい？', '', None, _WrittenMemo(False)),
    ('free', '雨の中を歩いた\n手が冷たいと聞いた', '', None, _WrittenMemo(False)),
    ('plus', '雨の中を歩いた\n手が', '', None, _WrittenMemo(False)),
    ('free', '雨の中を歩いた\n母の手が冷たい', '', None, _WrittenMemo(False)),
    ('plus', 'たくさん\n足が痛い', '', None, _WrittenMemo(False)),
    # The selected thought remains complete even when an unrelated action
    # is present. No unselected sentence may affect the authored text.
    ('free', '午前中に陶芸教室へ行きました\n思っていたより楽しかったです', '帰りに駅で切符を買いました。', None, True),
    ('plus', '久しぶりに友達に会えた！\nすごく嬉しかった', '朝は庭で花を植えました。', None, True),
    ('free', 'やっと仕事が終わった！今日はのんびり休みたい', '帰りにパンを買った。', None, True),
    ('plus', '朝から雪が降っていました\n今はもう晴れています', '昨日は郵便局へ行った。', None, True),
    ('free', '川沿いを歩いた。帰りに桜を見た\nとてもきれいだった', '昼は家で本を読んだ。', None, True),
    ('plus', '庭で小鳥の声を聞いている', '午前中に窓を閉めました。夕方に郵便局へ行きました。', None, _WrittenMemo(True)),
    ('free', 'まだ来月の予定を決めていない', '朝はパンを焼いた\n夜は本を読んだ', None, _WrittenMemo(True)),
    ('plus', '今年の音楽会を楽しみにしている', '図書館に行きました。\n夕方は郵便局へ行きました。', None, _WrittenMemo(True)),
    ('free', '庭で小鳥の声を聞いている', '窓を閉めた。\nそのため、郵便局へ行った。', None, _WrittenMemo(False)),
    ('plus', 'まだ来月の予定を決めていない', '朝はパンを焼いた。夜は予定を決めた。', None, _WrittenMemo(False)),
    ('free', '庭で小鳥の声を聞いている', '朝はパンを焼いた\nそれを食べた', None, _WrittenMemo(False)),
    ('plus', '庭で小鳥の声を聞いている', '朝はパンを焼いた。\n夕方は図書館へ', None, _WrittenMemo(False)),
    ('free', '庭で小鳥の声を聞いている', '朝はパンを焼いた。\n夕方は図書館へ行きたい', None, _WrittenMemo(False)),
    ('plus', '庭で小鳥の声を聞いている', '朝はパンを焼いた。\n雨が降れば雑誌を買った', None, _WrittenMemo(False)),
    ('free', '朝から雪が降っていました\n今はもう晴れています', '昨日は郵便局へ行った。',
     ['朝から雪が降っていました', '昨日は郵便局へ行った。'], False),
    ('plus', '電車に乗りませんでした\n今はほっとしています', '朝はパンを焼いた',
     ['電車に乗りました', '今はほっとしています'], False),
    # Do not strengthen or complete colloquial accounts on the author's behalf.
    ('free', '今週は予定が詰まっていて、毎日ばたばたしてた。今日はやっと一息つけた\n明日はゆっくり休みたい', '', None, True),
    ('plus', '朝から雨だったけど、久しぶりに散歩した。思ってたより気分がよかった！\nまた歩きたいな', '', None, True),
    ('free', '今日は家でのんびりしてた\n好きな本も読めたし、たまにはこんな日もいいな', '', None, True),
    ('plus', '無事に発表が終わった。ちゃんと話せるか心配してたけど、今はほっとしてる\n今日は早く寝たい', '', None, True),
    ('free', '図書館で本を読んでた\nまた行きたいな', '', ['図書館で本を読んでる', 'また行きたいな'], False),
    ('plus', '散歩した\nまた歩きたいな', '', ['散歩した', 'また歩いた'], False),
    ('free', '散歩した\nどこに行きたいな', '', None, _WrittenMemo(False)),
    ('plus', '今日は家でのんびりしてた\n好きな本も読めたし、', '', None, _WrittenMemo(False)),
    # Hopes, uncertainty and direct thanks must keep the open ending.
    # A conversation partner is not a report of what somebody said.
    ('free', 'また旅行に行きたい。行けるといいな', '', None, True),
    ('plus', '今日は寒かった\n明日は暖かいといいな', '', None, True),
    ('free', '久しぶりに友達と話した\n明日が楽しみ', '', None, True),
    ('plus', '雨が降ってきた\n明日も雨かな', '', None, True),
    ('free', '楽しかった！\n今日は本当にありがとう', '',
     ['楽しかった！今日は本当にありがとう', ':'], _WrittenMemo(True)),
    ('plus', 'また会いたい。来月も会えるといいな', '', None, True),
    ('free', '昨日は家族と話した\n今はほっとしている', '',
     ['昨日は家族と話した。今はほっとしている。'] * 2, True),
    ('plus', '試験が終わった\n今日はもう休めるかな', '', None, True),
    ('free', 'また旅行に行きたい。行けるといいな', '', ['また旅行に行きたい。行ける。'], False),
    ('plus', '今日は寒かった\n明日は暖かいといいな', '', ['今日は寒かった', '明日は暖かい'], False),
    ('free', '久しぶりに友達と話した\n明日が楽しみ', '', ['久しぶりに家族と話した', '明日が楽しみ'], False),
    ('plus', '雨が降ってきた\n明日も雨かな', '', ['雨が降ってきた', '明日も雨だ'], False),
    ('free', '楽しかった！\n今日は本当にありがとう', '', ['楽しかった今日は本当にありがとう', ':'], _WrittenMemo(False)),
    ('plus', '昨日は家族と話した\n今はほっとしている', '',
     ['昨日は家族と話した。今はほっとしている。', '昨日は家族と話した。今はほっとした。'], False),
    ('free', '昨日は先生が家族と話した\n明日が楽しみ', '', None, False),
    ('plus', '久しぶりに友人の山田さんと話した\n明日が楽しみ', '', None, False),
    ('free', '今日は試験だと話した\n明日が楽しみ', '', None, _WrittenMemo(False)),
    ('plus', '昨日は友人と話した\nそれが楽しみ', '', None, _WrittenMemo(False)),
    ('free', 'また会いたい。会えるといいなら', '', None, _WrittenMemo(False)),
    ('plus', 'また会いたい。会えるといいなと聞いた', '', None, _WrittenMemo(False)),
    ('free', '楽しかった！\n今日は誰にありがとう', '', None, _WrittenMemo(False)),
    ('plus', '試験が終わった\n今日はもう休めるかな？', '', None, _WrittenMemo(False)),
    ('free', '雨が降ってきた\n明日も雪かな', '', None, _WrittenMemo(False)),
    ('plus', '今日は寒かった\n明日は暖かいといいな', '傘を買いました。', None, _WrittenMemo(False, model_calls=1)),
    # An exclamation can border a complete sentence without a full stop.
    # Preserve both the punctuation and the original paragraph grouping.
    ('free', '今日は映画を見た\n楽しかった！', '', None, True),
    ('plus', '今日は楽しかった！明日も頑張ろう', '', None, True),
    ('plus', '友達に会えた！\n本当にうれしかった', '', None, True),
    ('free', '今日は疲れた！ゆっくり休みたい', '', None, True),
    ('plus', '楽しかった！また行きたい', '', ['楽しかった！また行きたい。'], True),
    ('free', '今日は映画を見た。\n楽しかった!\nまた行きたい', '', None, True),
    ('plus', '今日は映画を見た\n楽しかった！', '', ['今日は映画を見た', '楽しかった。'], False),
    ('free', '楽しかった！また行きたい', '', ['楽しかった！また行った'], False),
    ('plus', '友達に会えた！\n本当にうれしかった', '', ['本当にうれしかった', '友達に会えた！'], False),
    ('free', '絵本を読んで！少し疲れた', '', None, _WrittenMemo(False)),
    ('plus', '誰に会えた！\n楽しかった', '', None, _WrittenMemo(False)),
    ('free', '楽しかった？また行きたい', '', None, _WrittenMemo(False)),
    ('plus', '楽しかった！それを見たい', '', None, _WrittenMemo(False)),
    ('free', '楽しかった！！明日も頑張ろう', '', None, _WrittenMemo(False)),
    ('plus', '友達の田中さんに会えた！\nとても嬉しかった', '', None, False),
    # Check the finite polite inflection, including the negative. Do not
    # promote a question, a fragment or a different model draft.
    ('free', '朝から会議が続きました\n少し疲れました', '', None, True),
    ('plus', '電車に乗りました\n少し不安です', '', None, True),
    ('free', '午後に絵を描きました\nとても楽しかったです', '', None, True),
    ('plus', '朝食を作りました\nパンを食べました', '', None, True),
    ('free', 'バスに乗りませんでした\n少し不安です', '', None, True),
    ('plus', '電車に乗りました\n少し不安です', '', ['電車に乗りました', '不安です'], False),
    ('free', 'バスに乗りませんでした\n少し不安です', '', ['バスに乗りました', '少し不安です'], False),
    ('plus', '電車に乗りましたか\n少し不安です', '', None, _WrittenMemo(False)),
    ('free', '電車に乗りましたが\n少し不安です', '', None, _WrittenMemo(False)),
    ('plus', '明日なら電車に乗りました\n少し不安です', '', None, _WrittenMemo(False)),
    ('free', '資料を駅ました\n少し不安です', '', None, _WrittenMemo(False)),
    ('plus', '電車に乗りました\n少し不安です', '電車を降りました。', None, _WrittenMemo(False, model_calls=1)),
    # Kana in the object or in the whole evaluation must not lose a
    # complete account. The aspect check is not a tense conversion.
    ('free', '帰りに夕焼けを見た\nとてもきれいだった', '', None, True),
    ('plus', 'お昼にカレーを作った！\nやっぱりおいしかった', '', None, True),
    ('free', '仕事が終わりました\n今はほっとしています', '', None, True),
    ('plus', '朝から雨が降っていた\n今はもう晴れている', '', None, True),
    ('free', '今日は天気がいい。散歩したい', '', None, True),
    ('plus', '散歩した\nすっきりした', '', None, True),
    ('free', '映画を観た\nすごくよかった', '', None, True),
    ('plus', '今日はよく頑張った\n疲れた', '', None, True),
    ('free', '電車に乗っていました\nまだ家に着いていません', '', None, True),
    ('plus', 'コーヒーを飲んでいた\n今はもう飲んでいません', '', None, True),
    ('free', '帰りに夕焼けを見た\nとてもきれいだった', '', ['帰りに夕焼けを見た', 'きれいだった'], False),
    ('plus', '朝から雨が降っていた\n今はもう晴れている', '', ['朝から雨が降っている', '今はもう晴れている'], False),
    ('free', '仕事が終わりました\n今はほっとしています', '', ['仕事が終わりました', '今はほっとしていました'], False),
    ('plus', '映画を観た\nすごくよかった', '', ['映画を見た', 'すごくよかった'], False),
    ('free', '授業が終わった\n私はていました', '', None, _WrittenMemo(False)),
    ('plus', '何が降っていた\n今はもう晴れている', '', None, _WrittenMemo(False)),
    ('free', '空が晴れたら夕焼けを見た\nとてもきれいだった', '', None, _WrittenMemo(False)),
    ('plus', '今日はを見た\nすごくよかった', '', None, _WrittenMemo(False)),
    ('free', '旅行に行った\n何がいい', '', None, _WrittenMemo(False)),
    ('plus', '映画を観た\nすごくよかったので', '', None, _WrittenMemo(False)),
    ('free', '今日はよく頑張って\n疲れた', '', None, _WrittenMemo(False)),
    # Only a verbatim, complete two-sentence first slot can carry both
    # saved paragraphs. Keep the source line break, not the transport echo.
    ('free', '帰りに夕焼けを見た\nとてもきれいだった', '',
     ['帰りに夕焼けを見た。とてもきれいだった。', 'とてもきれいだった。'], True),
    ('plus', '朝から雨が降っていた\n今はもう晴れている', '',
     ['朝から雨が降っていた。今はもう晴れている。', ':}}'], True),
    ('free', '朝から雨が降っていた\n今はもう晴れている', '',
     ['朝から雨が降っていた。', ':}}'], False),
    ('plus', '朝から雨が降っていた\n今はもう晴れている', '',
     ['朝から雨が降っている。今はもう晴れている。', ':}}'], False),
    ('free', '朝から雨が降っていた\n今はもう晴れている', '',
     ['今はもう晴れている。朝から雨が降っていた。', '今はもう晴れている。'], False),
    ('plus', '朝から雨が降っていた\n今はもう晴れている', '',
     ['朝から雨が降っていた。今はもう晴れている。', '明日は晴れる。'], False),
    ('free', '帰りに夕焼けを見た\nとてもきれいだった', '',
     ['帰りに夕焼けを見た。とてもきれいだった。', 'きれいだった。'], False),
    # The exact echo is recoverable even when the excluded action is nonempty.
    # Only the two original lines may survive, with no duplicate or extra stop.
    ('plus', '朝は海辺を歩いた\n今は少し眠い', '夜に手紙を読みました。',
     ['朝は海辺を歩いた。今は少し眠い。', '今は少し眠い。'], _WrittenMemo(False, model_calls=1)),
    # An intention stays in the future. An elapsed interval or a local
    # path can accompany a standalone state without inventing a place.
    ('free', '今日は疲れた。明日も頑張ろう', '', None, True),
    ('plus', '練習が終わった。次は早く行こう', '', None, True),
    ('free', '試験が終わった。来週はゆっくり休もう', '', None, True),
    ('plus', '初めてここを歩いた。楽しかった！', '', None, True),
    ('free', '今朝ここを走った。とても気持ちがいい', '', None, True),
    ('free', '久しぶりに泳いだ\nちょっと疲れた', '', None, True),
    ('plus', '三年ぶりに踊った\nとても嬉しかった！', '', None, True),
    ('plus', '今日は疲れた。明日も頑張ろう', '', ['今日は疲れた。明日も頑張った'], False),
    ('free', '練習が終わった。次は早く行こう', '', ['練習が終わった。次は早く行こうと思う'], False),
    ('plus', '今日は疲れた。明日も頑張ろうか', '', None, _WrittenMemo(False)),
    ('free', '今日は疲れた。明日も頑張ろうと聞いた', '', None, _WrittenMemo(False)),
    ('plus', '仲間は疲れたそうだった。明日も頑張ろう', '', None, _WrittenMemo(False)),
    ('free', '先生が言った。明日も頑張ろう', '', None, _WrittenMemo(False)),
    ('plus', '今日は疲れた。明日も頑張ろう', '明日は仕事に行きます。', None, _WrittenMemo(False, model_calls=1)),
    ('plus', '今日は疲れた。明日も頑張ろうと', '', None, _WrittenMemo(False)),
    ('free', '初めてここを歩いた。楽しかった！', '', ['初めて公園を歩いた。楽しかった！'], False),
    ('plus', '初めてそこを歩いた。楽しかった！', '', None, False),
    ('free', '初めてここを見た。楽しかった！', '', None, False),
    ('plus', '初めてここを歩いた。それが楽しかった！', '', None, False),
    ('free', '初めてここを歩いた。楽しかった？', '', None, False),
    ('plus', '初めてここを歩いた。友人は楽しかった！', '', None, False),
    ('free', '初めてここを歩いた。楽しかった！', '駅へ向かいました。', None, _WrittenMemo(False, model_calls=1)),
    ('plus', '久しぶりに泳いで\nちょっと疲れた', '', None, _WrittenMemo(False)),
    ('free', '久しぶりに泳いだと聞いた\nちょっと疲れた', '', None, _WrittenMemo(False)),
    ('plus', '久しぶりに泳いだ\nちょっと疲れた', '', ['久しぶりに泳いだ', 'とても疲れた'], False),
    # Only complete states can end with an ellipsis. Do not remove it,
    # turn indecision into a decision or supply a missing predicate.
    ('free', '仕事が終わった。今は眠たい', '', None, True),
    ('plus', '仕事が終わった。少し疲れた…', '', None, True),
    ('free', '長い話だった\nまだ決められない', '', None, True),
    ('plus', '打ち合わせが終わった。今はまだ決められません', '', None, True),
    ('free', '昼休みが終わった。もう眠たくない', '', None, True),
    ('plus', '長い話だった\nまだ決められない……', '', None, True),
    ('free', '仕事が終わった。今は眠たい', '', ['仕事が終わった。今は眠たくない'], False),
    ('plus', '仕事が終わった。少し疲れた…', '', ['仕事が終わった。少し疲れた'], False),
    ('free', '長い話だった\nまだ決められない', '', ['長い話だった', 'もう決めた'], False),
    ('plus', '長い話だった\nまだ決められないので…', '', None, _WrittenMemo(False)),
    ('free', '長い話だった\n何が決められない', '', None, _WrittenMemo(False)),
    ('plus', '長い話だった\nまだ決められませんか…', '', None, _WrittenMemo(False)),
    ('free', '仕事が終わった。今は眠たい？…', '', None, _WrittenMemo(False)),
    ('plus', '仕事が終わった。少し疲れて…', '', None, _WrittenMemo(False)),
    ('free', '仕事が終わった。今は…', '', None, _WrittenMemo(False)),
    ('plus', '仕事が終わった。何が不安…', '', None, _WrittenMemo(False)),
    # A plain past verb can end a diary line without changing the event,
    # the feeling in a later line or the author's paragraph order.
    ('free', '朝は海辺を歩いた\n今は少し眠い', '', None, True),
    ('plus', '午後に絵本を読んだ\nとてもうれしかった', '',
     ['午後に絵本を読んだ。', 'とてもうれしかった。'], True),
    ('free', '夕方にパンを焼いた\n少し疲れた', '', None, True),
    ('plus', '図書館で本を借りた\n次も楽しみ', '', None, True),
    ('free', '風がやんだ。自転車で帰った', '', None, True),
    ('plus', '珍しい花を見た\n気持ちがいい', '', None, True),
    ('free', '今朝、猫が帰ってきた\nほっとした', '', None, True),
    ('plus', '天気がよかった。公園を散歩した', '', None, True),
    ('free', '今日は本を読んだ', '帰宅後に窓を開けました。', None, _WrittenMemo(True)),
    ('free', '朝は海辺を歩いた\n今は少し眠い', '', ['朝は海辺を歩いた', '今はとても眠い'], False),
    ('plus', '午後に絵本を読んだ\nとてもうれしかった', '', ['午後に絵本を読まなかった', 'とてもうれしかった'], False),
    ('plus', '図書館で本を借りた\n次も楽しみ', '', ['次も楽しみ', '図書館で本を借りた'], False),
    ('free', '今日は本を読んだ', '本を返しました。', None, _WrittenMemo(False)),
    ('free', '資料を駅た\n今は少し眠い', '', None, _WrittenMemo(False)),
    ('plus', '絵本を読んで\nとてもうれしかった', '', None, _WrittenMemo(False)),
    ('free', '何が届いた\n今は少し眠い', '', None, _WrittenMemo(False)),
    ('plus', 'どこで絵本を読んだ\nとてもうれしかった', '', None, _WrittenMemo(False)),
    ('free', 'もし晴れたら海辺を歩いた\n今は少し眠い', '', None, _WrittenMemo(False)),
    ('plus', 'それを読んだ\nとてもうれしかった', '', None, _WrittenMemo(False)),
    ('free', '友達の佐藤さんと会った\nほっとした', '', None, False),
    # The missing full stop does not turn a spoken ending into a fragment.
    # No final stop is required for the writer's own state. The original
    # degree, polarity, timing and paragraph order are all retained.
    ('free', '試験を受けた。結果が不安', '', None, True),
    ('plus', '初めて陶芸を体験した。\n次も楽しみです', '', None, True),
    ('free', '祖母から手紙が届いた。とても幸せ', '', None, True),
    ('plus', '昨日は緊張した。\n今は安心だ', '', None, True),
    ('free', '試験を受けた。結果が不安だ', '', None, True),
    ('plus', '試験を受けた。結果が不安です', '', None, True),
    ('free', '試験を受けた。結果が不安です。', '', None, True),
    ('plus', '今は少し心配。\n昨日は不安ではなかった', '', None, True),
    ('free', '今は少し心配。昨日は不安ではなかった。', '', None, True),
    ('free', '仕事が終わった。疲れた', '', None, True),
    ('plus', '朝から歩いた。今は眠い', '', None, True),
    ('plus', '試験が終わった。ほっとした', '', None, True),
    ('free', '仕事が終わった。とても嬉しかったです', '', None, True),
    ('plus', '試験を受けた。\nあまり嬉しくない', '', None, True),
    ('free', '試験を受けた。全然嬉しくなかったです', '', None, True),
    ('plus', '短い散歩をした。気持ちよかったです', '', None, True),
    ('free', '試験を受けた。今は全く心配じゃない', '', None, True),
    ('free', '試験を受けた。全然嬉しくなかったです', '', ['試験を受けた。嬉しかったです'], False),
    ('plus', '試験を受けた。\nあまり嬉しくない', '', ['試験を受けた。', 'あまり嬉しくなかった'], False),
    ('plus', '試験を受けた。友人の佐藤さんが不安', '', None, False),
    ('free', '試験を受けた。何が怖い', '', None, _WrittenMemo(False)),
    ('free', '試験を受けた。あまり嬉しくなくて', '', None, _WrittenMemo(False)),
    ('plus', '試験を受けた。それが心配', '', None, _WrittenMemo(False)),
    ('free', '昨日は緊張した。今は安心だ', '', ['昨日は緊張した。ずっと安心だ'], False),
    ('plus', '今は少し心配。\n昨日は不安ではなかった', '', ['今は少し心配。', '昨日は不安だった'], False),
    ('free', '試験を受けた。結果が不安', '', ['試験を受けた。結果がとても不安'], False),
    ('plus', '初めて陶芸を体験した。\n次も楽しみです', '', ['次も楽しみです', '初めて陶芸を体験した。'], False),
    ('free', '試験を受けた。何が不安', '', None, _WrittenMemo(False)),
    ('free', '試験を受けた。なにが心配です', '', None, _WrittenMemo(False)),
    ('plus', '試験を受けた。結果を不安', '', None, _WrittenMemo(False)),
    ('plus', '試験を受けた。結果が不安なので', '', None, _WrittenMemo(False)),
    ('free', '試験を受けた。もし不合格なら不安', '', None, _WrittenMemo(False)),
    ('free', '試験を受けた。結果が不安', '試験に申し込んだ。', None, _WrittenMemo(False, model_calls=1)),
    ('free', '試験を受けた。結果が不安', '結果を確認した。', None, _WrittenMemo(False, model_calls=1)),
    ('free', '昨日は山に登った。今日はゆっくり休みたい', '', None, True),
    ('plus', '仕事が終わった。\n少し疲れてる', '', None, True),
    ('free', '試験を受けた。まだ結果は出てない', '', None, True),
    ('plus', 'パンを焼いた。\n上手にできてうれしい', '', None, True),
    ('free', '家に帰った。今は音楽を楽しんでる', '', ['家に帰った。今は音楽を楽しんでる。'], True),
    ('plus', '封筒を受け取った。まだ手紙は読んでない', '', None, True),
    ('free', '昨日は遠くまで歩いた。今日は歩きたくない', '', None, True),
    ('plus', '秋風が吹いた。\nとても気持ちがいい', '', None, True),
    ('free', 'また海に行きたい', '夜に手紙を読みました。', None, _WrittenMemo(True)),
    ('free', '少し疲れてる。今日はゆっくり休みたい', '', None, True),
    ('free', '少し疲れてる。今日はゆっくり休みたい。', '', None, True),
    ('plus', '少し疲れてる。\n今日はゆっくり休みたい。', '', None, True),
    ('plus', 'まだ書きたくない。少し休みたい。', '', None, True),
    ('free', '少し疲れてる。今日はゆっくり休みたい。', '', ['少し疲れてる。今日はゆっくり休んだ。'], False),
    ('plus', 'まだ書きたくない。少し休みたい。', '', ['まだ書きたい。少し休みたい。'], False),
    ('plus', '少し疲れてる。\n今日はゆっくり休みたい。', '', ['今日はゆっくり休みたい。', '少し疲れてる。'], False),
    ('free', '少し疲れてる。蛙たい。', '', None, False),
    ('plus', '少し疲れてる。どこに行きたい。', '', None, False),
    ('free', '少し疲れてる。もし暇なら海に行きたい。', '', None, False),
    ('plus', '少し疲れてる\n今日はゆっくり休みたい。', '', None, True),
    ('plus', '少し疲れてる。今日は早く寝たい', '', None, True),
    ('free', '今日は早く寝たい。\n明日は朝日を見たい', '', None, True),
    ('free', '少し疲れてる。今日はゆっくり休みたい', '', ['少し疲れてる。今日は休んだ。'], False),
    ('plus', '昨日は山に登った。蛙たい', '', None, _WrittenMemo(False)),
    ('free', '昨日は山に登った。駅たくない', '', None, _WrittenMemo(False)),
    ('plus', '少し疲れてる', '自宅で映画を見たい。', None, _WrittenMemo(False)),
    ('plus', '仕事が終わった。\n少し疲れてる', '', ['仕事が終わった。', '少し疲れていた。'], False),
    ('free', '試験を受けた。まだ結果は出てない', '', ['試験を受けた。結果が出た。'], False),
    ('plus', '昨日は山に登った。今日はゆっくり休みたい', '', ['昨日は山に登った。今日はゆっくり休んだ。'], False),
    ('free', 'パンを焼いた。\n上手にできてうれしい', '', ['とてもうれしい。', 'パンを焼いた。'], False),
    ('free', '昨日は散歩した。今日はたい', '', None, _WrittenMemo(False)),
    ('free', '昨日は散歩した。私はみたい', '', None, _WrittenMemo(False)),
    ('plus', '昨日は散歩した。今日はてる', '', None, _WrittenMemo(False)),
    ('plus', '昨日は散歩した。今日はてない', '', None, _WrittenMemo(False)),
    ('plus', '昨日は散歩した。どこに行きたい', '', None, _WrittenMemo(False)),
    ('free', '昨日は散歩した。昼に時間があれば散歩したい', '', None, _WrittenMemo(False)),
    ('plus', '試験を受けた。結果はまだ出てないので', '', None, _WrittenMemo(False)),
    ('free', '昨日は散歩した。そこに行きたい', '', None, _WrittenMemo(False)),
    ('plus', 'まだ手紙を読んでない', '昼に手紙を読みました。', None, _WrittenMemo(False)),
    ('free', '今は少し疲れてる', 'だから、家に帰りました。', None, _WrittenMemo(False)),
    # The source plan selects the thought. An independent action need not
    # have an を-object, a particular verb or the thought's punctuation.
    ('free', '川辺で鳥の声を聞いている', '午後は郵便局へ行った。', None, _WrittenMemo(True)),
    ('plus', '今年の展覧会を楽しみにしている', '駅前で妹と会いました。', None, _WrittenMemo(True)),
    ('free', '手紙が届いてうれしかった', '夕方はベランダの植木に水をやった。', None, _WrittenMemo(True)),
    ('plus', 'まだ出席の返事をしていない', '帰りに図書館で雑誌を借りました', None, _WrittenMemo(True)),
    ('free', '少し風が強かった。\n今は日陰で休んでいる', '坂道を走った',
     ['少し風が強かった。', '今は日陰で休んでいる。'], True),
    ('plus', '今は少し疲れている', '植物園に行きませんでした', None, _WrittenMemo(True)),
    ('free', '日記を読み返している', '掃除した', None, _WrittenMemo(True)),
    ('free', 'まだ出席の返事をしていない', '帰りに図書館で雑誌を借りました',
     ['出席の返事をした。'], _WrittenMemo(False)),
    ('plus', '手紙が届いてうれしかった', '夕方はベランダの植木に水をやった。',
     ['手紙が届いてうれしかったので夕方はベランダの植木に水をやった。'], _WrittenMemo(False)),
    ('free', '川辺で鳥の声を聞いている', 'そのため、午後は郵便局へ行った。', None, _WrittenMemo(False)),
    ('plus', '川辺で鳥の声を聞いている', '結果として、午後は郵便局へ行った。', None, _WrittenMemo(False)),
    ('plus', '川辺で鳥の声を聞いている', 'そこへ妹と行きました。', None, _WrittenMemo(False)),
    ('free', '今年の展覧会を楽しみにしている', '午後は展覧会へ行った。', None, _WrittenMemo(False)),
    ('plus', 'まだ出席の返事をしていない', '昼に返事を書き直しました', None, _WrittenMemo(False)),
    ('free', 'まだ出席の返事をしていない', '午前中に返事は済ませた。', None, _WrittenMemo(False)),
    ('plus', 'まだ出席の返事をしていない', '夕方に出席しました。', None, _WrittenMemo(False)),
    ('free', 'まだ出席の返事をしていない', '返事の手紙を読みました。', None, _WrittenMemo(False)),
    ('plus', '今は日陰で休んでいる', '資料を駅ました', None, _WrittenMemo(False)),
    ('free', '今は日陰で休んでいる', '何冊の本を借りました', None, _WrittenMemo(False)),
    ('free', '手紙が届いてうれしかった', '午前中に郵便局へ', None, _WrittenMemo(False)),
    ('plus', '今は日陰で休んでいる', '午後は何を食べました', None, _WrittenMemo(False)),
    ('free', '今は日陰で休んでいる', 'もし雨が降れば郵便局へ行った。', None, _WrittenMemo(False)),
    ('plus', '今は日陰で休んでいる', '駅前で妹と会ったと聞いた。', None, _WrittenMemo(False)),
    ('free', '今は日陰で休んでいる', '午後は郵便局へ行った。だから、帰りました。', None, _WrittenMemo(False)),
    ('plus', '今は日陰で休んでいる', '昨日は駅前で\n妹と会いました。', None, _WrittenMemo(False)),
    ('free', '朝から歩いた。今は川辺で休んでいる', '', None, True),
    ('plus', 'パンが焼けた。\n家族と朝食を楽しんでいる', '',
     ['パンが焼けた。', '家族と朝食を楽しんでいる。'], True),
    ('free', '午後は雨が降った。\n遠足が延期になって悲しかった', '机の引き出しを開けました。', None, True),
    ('plus', '久しぶりに陶器の市へ行きました。青い小皿を見ました', '夕方に手紙を読みました', None, True),
    ('plus', '店先で水仙を見ました\n小さな神社に入りました', '', None, True),
    ('free', '買い物を頼まれた。まだ返事をしていない', '', None, True),
    ('free', '買い物を頼まれた。まだ返事をしていない', '',
     ['買い物を頼まれた。もう返事をした。'], False),
    ('plus', 'パンが焼けた。\n家族と朝食を楽しんでいる', '',
     ['家族と朝食を楽しんでいる。', 'パンが焼けた。'], False),
    ('free', '午後は雨が降った。\n遠足が延期になって悲しかった', '机の引き出しを開けました。',
     ['午後は雨が降った。', '机の引き出しを開けました。'], False),
    ('plus', '朝から歩いた。今は川辺で休んでいる', '', ['今は川辺で休んでいる。'], False),
    ('plus', '朝から歩いた。今は川辺で休んでいる', '', ['朝から歩いた。今は川辺で休んでいた。'], False),
    ('free', '朝から歩いた。川辺で休んでいるので', '', None, _WrittenMemo(False)),
    ('plus', '駅前の地図を\n小さな神社に入りました', '', None, _WrittenMemo(False)),
    ('free', '朝から歩いた。どこで休んでいる', '', None, _WrittenMemo(False)),
    ('plus', '朝から歩いた。条件が合えば川辺で休んでいる', '', None, _WrittenMemo(False)),
    ('free', '朝から歩いた。今は川辺で休んでいる', 'そのため、手紙を読みました。', None, _WrittenMemo(False, model_calls=1)),
    ('plus', '古い手紙を見ました。\n返事を考えている', '手紙を読みました。', None, _WrittenMemo(False, model_calls=1)),
    ('free', '朝から歩いた。\nそれを見ました', '', None, _WrittenMemo(False)),
    ('plus', '朝から歩いた。。今は川辺で休んでいる', '', None, _WrittenMemo(False)),
    ('free', '朝から歩いた。友人の田中さんと休んでいる', '', None, False),
    ('plus', '朝から歩いた。' * 6 + '今は川辺で休んでいる', '', None, _WrittenMemo(False)),
], ids=_draft_case_id)
def test_piece_keeps_complete_sentences_across_missing_paragraph_stops(
        saved_piece_db, monkeypatch, consent, tier, memo, action, draft, eligible):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, action, draft, eligible, consent=consent)


@pytest.mark.parametrize('tier, memo, action, draft, eligible', [
    ('free', '公園で犬と遊んだ\nまた会いたいと思った', '', None, True),
    ('plus', '図書館で本を読んだ。来週も読みたいと思う', '', None, True),
    ('free', '雨が降ってきた。明日は外に出たくないと思った', '',
     ['雨が降ってきた。明日は外に出たくないと思った。'], True),
    ('plus', '初めて舞台に立った\nもっと練習したいと思っています', '', None, True),
    ('free', '試合が終わった。今は少し寂しいかもしれない', '',
     ['試合が終わった。今は少し寂しいかもしれない。'], True),
    ('plus', '作品を提出した\n結果が少し不安かもしれない', '', None, True),
    ('free', '今日は晴れた。夕方は散歩したいと思う', '朝は手紙を書いた。', None, True),
    ('plus', '今朝はよく眠れた\n体が軽い気がする', '机の上を片付けた。', None, True),
    ('plus', '久しぶりに映画を見ました。次は本を読みたいと思いました', '', None, True),
    ('free', '午後は歩いた。足がもう痛くない気がします', '', None, True),
    ('free', '試験を受けた。まだ決められないかもしれません', '', None, True),
    ('plus', '作品を提出した。少し不安な気がする', '', None, True),
    ('free', '作品を提出した。結果が少し不安だったかもしれない', '', None, True),
    ('free', '公園で犬と遊んだ\nまた会いたいと思った', '',
     ['公園で犬と遊んだ', 'また会った'], False),
    ('plus', '図書館で本を読んだ。来週も読みたいと思う', '',
     ['図書館で本を読んだ。明日も読みたいと思う'], False),
    ('free', '雨が降ってきた。明日は外に出たくないと思った', '',
     ['雨が降ってきた。明日は外に出たいと思った'], False),
    ('plus', '作品を提出した\n結果が少し不安かもしれない', '',
     ['作品を提出した', '結果が少し不安だ'], False),
    ('free', '試合が終わった。今は少し寂しいかもしれない', '',
     ['試合が終わった。今は少し寂しい'], False),
    ('plus', '今朝はよく眠れた\n体が軽い気がする', '', ['体が軽い気がする', '今朝はよく眠れた'], False),
    ('free', '今日は晴れた。夕方は散歩したいと思う', '朝は手紙を書いた。',
     ['今日は晴れた。朝は手紙を書いた。'], False),
    ('plus', '作品を提出した\n結果が少し不安かもしれない', '結果を確認した。', None, _WrittenMemo(False, model_calls=1)),
    ('free', '公園で犬と遊んだ\nまた会いたいと思ったので', '', None, _WrittenMemo(False)),
    ('plus', '試合が終わった。かもしれない', '', None, _WrittenMemo(False)),
    ('free', '今朝はよく眠れた\n気がする', '', None, _WrittenMemo(False)),
    ('plus', '今日は晴れた。明日は駅たいと思う', '', None, _WrittenMemo(False)),
    ('free', '今日は晴れた。駅にたいと思う', '', None, _WrittenMemo(False)),
    ('plus', '作品を提出した。少し不安だかもしれない', '', None, _WrittenMemo(False)),
    ('free', '作品を提出した。少し不安気がする', '', None, _WrittenMemo(False)),
    ('plus', '体を動かした。体が軽いな気がする', '', None, _WrittenMemo(False)),
    ('free', '今日は晴れた。どこに行きたいと思う', '', None, _WrittenMemo(False)),
    ('plus', '今日は晴れた。友人は散歩したいと思った', '', None, _WrittenMemo(False)),
    ('free', '今日は晴れた。そこに行きたいと思う', '', None, _WrittenMemo(False)),
    ('plus', '今日は晴れた。もし時間があれば散歩したいと思う', '', None, _WrittenMemo(False)),
    ('free', '今日は晴れた。散歩したいと思ったと聞いた', '', None, _WrittenMemo(False)),
    ('plus', '今日は晴れた。散歩したいと思う', '散歩したいと思った。', None, _WrittenMemo(False, model_calls=1)),
], ids=_draft_case_id)
def test_piece_preserves_reflected_wishes_and_tentative_states(
        saved_piece_db, monkeypatch, consent, tier, memo, action, draft, eligible):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, action, draft, eligible, consent=consent)


@pytest.mark.parametrize('tier, memo, action, draft, eligible', [
    ('free', '試合に勝ったけれど、\n少し寂しい', '', None, True),
    ('plus', '坂道を歩いたので、\n足が重い', '', None, True),
    ('free', '試験が終わったのに\nまだ不安', '', None, True),
    ('plus', '手紙を読んだけど\nまだ返事を書いていない', '', None, True),
    ('free', '今日は早く帰れた。少し疲れたので、\n今夜は早く寝たい', '', None, True),
    ('plus', '荷物を送ったけれど、\n少し心配です。', '夕方は公園を歩いた。', None, True),
    ('free', '雨が降ったけど、\n公園を歩いた。\n気持ちが軽い', '', None, True),
    ('plus', '発表が終わった。\nほっとしたけれど、\nまだ少し不安', '机を片付けた。', None, True),
    # The model may add or omit one pause at the paragraph boundary.
    # The output always contains the author's own punctuation and blocks.
    ('free', '試合に勝ったけれど、\n少し寂しい', '', ['試合に勝ったけれど', '少し寂しい。'], True),
    ('plus', '手紙を読んだけど\nまだ返事を書いていない', '',
     ['手紙を読んだけど、', 'まだ返事を書いていない。'], True),
    ('plus', '荷物を送ったけれど、\n少し心配です。', '夕方は公園を歩いた。',
     ['荷物を送ったけれど', '少し心配です'], True),
    ('free', '雨が降ったけど、\n公園を歩いた。\n気持ちが軽い', '',
     ['雨が降ったけど', '公園を歩いた', '気持ちが軽い。'], True),
    ('plus', '庭で鳥を見た。\nまた会いたいと思う', '', ['庭で鳥を見た', 'また会いたいと思う。'], True),
    ('free', '朝は走らなかったけれども、\n夕方は散歩したいと思う', '', None, True),
    ('plus', 'まだ手紙を書いていないので、\n少し不安かもしれない', '', None, True),
    # No inference across fields, no removal of a shared argument, and
    # no change to the relation, actor, order, tense, polarity or force.
    ('free', '試合に勝ったけれど、\n少し寂しい', '', ['試合に勝ったので、', '少し寂しい'], False),
    ('plus', '坂道を歩いたので、\n足が重い', '', ['坂道を歩いた。', '足が重い'], False),
    ('free', '試験が終わったのに\nまだ不安', '', ['試験が終わったのに、', '不安'], False),
    ('plus', '手紙を読んだけど\nまだ返事を書いていない', '',
     ['手紙を読んだけど、', 'もう返事を書いた。'], False),
    ('free', '試合に勝ったけれど、\n少し寂しい', '', ['試合に勝ったけれど、', '少し寂しい？'], False),
    ('plus', '試合に勝ったけれど、\n少し寂しい', '', ['少し寂しい', '試合に勝ったけれど、'], False),
    ('free', '今日は早く帰れた。少し疲れたので、\n今夜は早く寝たい', '',
     ['今日は早く帰れた少し疲れたので、', '今夜は早く寝たい'], False),
    ('plus', '発表が終わった。\nほっとしたけれど、\nまだ少し不安', '机を片付けた。',
     ['発表が終わった。', 'ほっとしたけれど、', '机を片付けた。'], False),
    ('free', '試合に勝ったけれど、\n少し寂しい', '', ['試合に勝ったけれど、、', '少し寂しい'], False),
    ('plus', '荷物を送ったけれど、\n少し心配です。', '荷物を運んだ。', None, _WrittenMemo(False, model_calls=1)),
    ('free', '坂道を歩いたので、', '足を休めた。', None, _WrittenMemo(False)),
    ('plus', '手紙を読んだけど\nまだ返事を', '', None, _WrittenMemo(False)),
    ('free', '坂道を歩いた。\n足が痛かったので、', '', None, _WrittenMemo(False)),
    ('plus', '資料をけれど、\n少し不安です', '', None, _WrittenMemo(False)),
    ('free', '資料を読みましたが\n少し疲れた', '', None, _WrittenMemo(False)),
    ('plus', 'そこに行ったので、\n少し疲れた', '', None, _WrittenMemo(False)),
    ('free', '何を読んだけど、\n少し寂しい', '', None, _WrittenMemo(False)),
    ('plus', '雨が降ったけど、\nどこに行きたい', '', None, _WrittenMemo(False)),
    ('free', '手紙を読んだと聞いたので、\n少し安心した', '', None, _WrittenMemo(False)),
    ('plus', 'もし晴れたら散歩したいけど、\n今は眠い', '', None, _WrittenMemo(False)),
    ('free', '試験が終わったのに！\nまだ不安', '', None, _WrittenMemo(False)),
    ('plus', '試験が終わったのに、\n少し疲れたので、\nもう休みたい', '', None, _WrittenMemo(False)),
], ids=_draft_case_id)
def test_piece_rereads_complete_thoughts_across_written_clause_breaks(
        saved_piece_db, monkeypatch, consent, tier, memo, action, draft, eligible):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, action, draft, eligible, consent=consent)


@pytest.mark.parametrize('tier, memo, draft, eligible', [
    ('free', '庭で鳥を見た。\nまた会いたいと思う。', ['庭で鳥を見た', 'また会いたいと思う'], True),
    ('plus', '風が強かったので、家に帰った。', ['風が強かったので、家に帰った'], True),
    ('free', '公園を歩いた。\n気持ちが軽い。', ['公園を歩いた', '気持ちが軽い'], True),
    ('plus', '今日は、少し疲れた。もう寝たい。', ['今日は、少し疲れた。もう寝たい'], True),
    ('free', '私は、少し悲しかった。', ['私は、少し悲しかった'], True),
    ('plus', '今は少し不安だった。早く休みたい。', ['今は少し不安だった。早く休みたい'], True),
    ('free', '朝、散歩した。\n体が軽い。', ['朝、散歩した', '体が軽い'], True),
    ('plus', '試合に勝ったけれど、少し寂しい。', ['試合に勝ったけれど、少し寂しい'], True),
    ('free', '風が強かったので、家に帰った。', ['風が強かったので家に帰った。'], True),
    ('plus', '試合に勝ったけれど少し寂しい。', ['試合に勝ったけれど、少し寂しい'], True),
    ('free', '今日は、少し疲れた。もう寝たい。', ['今日は少し疲れた。もう寝たい'], False),
    ('plus', '庭で鳥を見た。\nまた会いたいと思う。', ['庭で鳥を見た', 'また会った'], False),
    ('free', '庭で鳥を見た。\nまた会いたいと思う。', ['また会いたいと思う', '庭で鳥を見た'], False),
    ('plus', '今は少し不安だった。早く休みたい。', ['今は少し不安だった早く休みたい'], False),
    ('free', '風が強かったので、家に帰った。', ['風が強かったので。家に帰った。'], False),
    ('plus', '試合に勝ったけれど、少し寂しい。', ['試合に勝ったので、少し寂しい'], False),
    ('free', '風が強かったので、家に帰った。', ['風が強かったので、、家に帰った'], False),
    ('plus', '試合に勝ったけれど、少し寂しい。', ['試合に勝ったけれど、少し寂しい？'], False),
])
def test_piece_restores_written_stops_and_only_proven_clause_pauses(
        saved_piece_db, monkeypatch, consent, tier, memo, draft, eligible):
    # Exercise the original-input path, with no intervening question.
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, '', draft, eligible,
                               receive_questions=False, consent=consent)


def _run_with_consent(db, monkeypatch, consent, record, *, tier):
    state = _prepare_saved_request(db, monkeypatch, record, tier=tier)
    consent(state['owner'])
    return _finish_saved_request(db, monkeypatch, state)


def _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, action, draft, eligible, *,
                               receive_questions=True, consent=None):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE

    paragraphs = memo.splitlines()
    record = dict(id='saved-unpunctuated-memo-context',
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
        memo=memo, memo_action=action, category=['生活'],
        emotions=['平穏'], emotion_details=[dict(type='平穏', strength='medium')])
    seen = _provider(monkeypatch, record['id'], draft or paragraphs,
                     realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    state = _prepare_saved_request(saved_piece_db, monkeypatch, record, tier=tier,
                                   receive_questions=receive_questions)
    if consent is not None:
        consent(state['owner'])
    if isinstance(eligible, _WrittenMemo):
        result = _finish_saved_request(saved_piece_db, monkeypatch, state,
                                       expected_piece_author_calls=eligible.model_calls)
        assert len(seen) == eligible.model_calls
        _assert_written_memo(result, paragraphs)
        if action and seen:
            assert action not in json.dumps(seen[0]['prepared'], ensure_ascii=False)
        return
    if eligible:
        _assert_written_memo(_finish_saved_request(saved_piece_db, monkeypatch, state), paragraphs)
    else:
        _assert_refused_without_writes(saved_piece_db, monkeypatch, state)
    assert len(seen) == 1


@pytest.mark.parametrize('tier, paragraphs, draft, action, eligible', [
    ('plus', ['公園で花を見ました。', '売店には入りませんでした'],
     ['公園で花を見ました。', '売店には入りませんでした。'], '帰宅後に窓を開けました。', True),
    ('free', ['資料を読みました', '電気を消しました'],
     ['資料を読みました。', '電気を消しました'], '窓を開けました。', True),
    ('plus', ['公園で花を見ました。', '売店には入りませんでした'],
     ['公園で花を見ました。', '売店には入りました。'], '帰宅後に窓を開けました。', False),
    ('free', ['資料を読みました', '電気を消しました'],
     ['電気を消しました', '資料を読みました'], '窓を開けました。', False),
    ('free', ['資料を読みました', '電気を消さなかったので'],
     ['資料を読みました', '電気を消さなかったので'], '窓を開けました。', False),
    ('free', ['資料を読みました', '電気を消しました'],
     ['資料を読みました', '電気を消しました'], '資料を閉めました。', False),
])
def test_piece_rereads_separate_complete_thought_paragraphs_with_untyped_stops(
        saved_piece_db, monkeypatch, consent, tier, paragraphs, draft, action, eligible):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE

    record = dict(id='separate-complete-thought-paragraphs',
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
        memo='\n'.join(paragraphs), memo_action=action, category=['生活'],
        emotions=['平穏'], emotion_details=[dict(type='平穏', strength='medium')])
    seen = _provider(monkeypatch, record['id'], draft,
                     realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    if eligible:
        result = _run_with_consent(saved_piece_db, monkeypatch, consent, record, tier=tier)
        assert result['detail']['content_payload']['body_blocks'] == paragraphs
        assert result['source_unchanged'] and result['emlis_unchanged']
    else:
        with pytest.raises(PieceContractError, match='PIECE_SOURCE_NOT_ELIGIBLE'):
            _run_with_consent(saved_piece_db, monkeypatch, consent, record, tier=tier)
    assert len(seen) == 1


@pytest.mark.parametrize('tier, paragraphs, action, draft, eligible', [
    ('free', ['予定したベンチが空いていなかった。それでも、駅前で少し休みました。'],
     '', None, True),
    ('plus', ['電車が遅れて本は読めなかった。それでも、イヤホンで音楽を聴きました。'],
     '帰宅後に傘を干しました。', None, True),
    ('plus', ['私は次の朗読も続けたい。練習では声が出なかった。それでも、最後まで会場にいました。'],
     '', None, True),
    ('plus', ['練習ではうまく歌えなかった。それでも、最後まで歌いました。'],
     '', ['練習ではうまく歌えなかった。だから、最後まで歌いました。'], False),
    ('plus', ['電車が遅れて本は読めなかった。それでも、イヤホンで音楽を聴きました。'],
     '', ['電車が遅れて本は読めた。それでも、イヤホンで音楽を聴きました。'], False),
    ('free', ['練習ではうまく歌えなかった。それでも、最後まで歌いました。'],
     '', ['最後まで歌いました。練習ではうまく歌えなかった。'], False),
    ('free', ['駅前で少し休みました。それでも、それで予定を決めました。'],
     '', None, False),
    ('free', ['それでも、駅前で少し休みました。'], '', None, False),
    ('plus', ['駅前で少し休めなかった。', 'それでも、電車に乗りました。'], '', None, False),
])
def test_piece_rereads_a_concession_with_its_written_context(
        saved_piece_db, monkeypatch, tier, paragraphs, action, draft, eligible):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE

    record = dict(id='saved-thought-concessive',
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
        memo='\n'.join(paragraphs), memo_action=action, category=['生活'],
        emotions=['平穏'], emotion_details=[dict(type='平穏', strength='medium')])
    seen = _provider(monkeypatch, record['id'], draft or paragraphs,
                     realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    if eligible:
        result = _run_saved_request(saved_piece_db, monkeypatch, record, tier=tier)
        assert result['detail']['content_payload']['body_blocks'] == paragraphs
        assert result['source_unchanged'] and result['emlis_unchanged']
        assert result['quota_consumptions'] == 1
    else:
        with pytest.raises(PieceContractError, match='PIECE_SOURCE_NOT_ELIGIBLE'):
            _run_saved_request(saved_piece_db, monkeypatch, record, tier=tier)
    assert len(seen) == 1
    if eligible:
        slot = seen[0]['prepared']['control']['content_selection']['field_slots']['memo_0']
        assert slot['preserve_source_surface'] is True and 'editorial_choices' not in slot


@pytest.mark.parametrize('tier, memo, action, draft, eligible', [
    ('free', '今日は一日中、どこか重たく感じている。', '', None, True),
    ('plus', '一度やめた刺しゅうを、今はまた楽しんでいる。', '', None, True),
    ('plus', '今日は庭の赤い花が気になっている。', '帰ってから、窓を開けました。', None, True),
    ('free', '', '今週は展示の準備を続けている。', None, True),
    ('free', '今日は一日中、どこか重たく感じている。', '',
     '今日は一日中、どこか重たく感じていた。', False),
    ('plus', '一度やめた刺しゅうを、今はまた楽しんでいる。', '',
     '一度やめた刺しゅうを、今はまだ楽しんでいない。', False),
    ('plus', '私は庭の赤い花が気になっている。', '',
     '友人は庭の赤い花が気になっている。', False),
    ('free', '庭で何を見ている？', '', None, False),
    ('plus', '次の条件が整えば、会場で練習を続けている。', '', None, False),
])
def test_piece_rereads_written_current_aspect_without_changing_its_force(
        saved_piece_db, monkeypatch, tier, memo, action, draft, eligible):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE

    record = dict(id='saved-written-current-aspect',
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
        memo=memo, memo_action=action, category=['生活'],
        emotions=['平穏'], emotion_details=[dict(type='平穏', strength='medium')])
    literal = memo or action
    seen = _provider(monkeypatch, record['id'], [draft or literal],
                     realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    if eligible:
        result = _run_saved_request(saved_piece_db, monkeypatch, record, tier=tier)
        assert result['detail']['content_payload']['body_blocks'] == [literal]
        assert result['source_unchanged'] and result['emlis_unchanged']
        assert result['quota_consumptions'] == 1
        field = 'memo_0' if memo else 'memo_action_0'
        slot = seen[0]['prepared']['control']['content_selection']['field_slots'][field]
        assert slot['selected'][0]['operation'] == 'KEEP_COMPLETE_SOURCE_CONTEXT'
    else:
        with pytest.raises(PieceContractError, match='PIECE_SOURCE_NOT_ELIGIBLE'):
            _run_saved_request(saved_piece_db, monkeypatch, record, tier=tier)
    assert len(seen) == 1


def _provider(monkeypatch, case_id, default_blocks, *, realization_profile=None, qwen9b=False):
    seen = []
    recorded = os.environ.get('PIECE_MODEL_RECORDED_DIR')
    path = Path(recorded) / (case_id + '.private.json') if recorded else None
    response = json.loads(path.read_text())['response'] if path and path.exists() else {
        'model': NINE_B_MODEL if qwen9b else 'piece-shared-4b-test',
        'candidate_format': 'piece.field_slots.v1', 'choices': [{'finish_reason': 'stop',
            'message': {'role': 'assistant', 'content': json.dumps(
                {'body_blocks': default_blocks}, ensure_ascii=False)}}]}

    def transport(request):
        material = json.loads(request.content)
        assert material['max_tokens'] == 2048
        assert material['chat_template_kwargs'] == {'enable_thinking': False}
        prepared = json.loads(material['messages'][1]['content'])
        assert prepared['task'] == 'PIECE_MODEL_BODY'
        if path is None or not path.exists():
            # CPU prose remains independent fixed material. Only the named
            # private wire format changes; semantic/save expectations do not.
            keys = [item['field_path'] + '_' + str(index) for index, item
                    in enumerate(prepared['control']['block_partition'])]
            blocks = ([default_blocks[key] for key in keys] if isinstance(default_blocks, dict)
                      else default_blocks)
            response['choices'][0]['message']['content'] = json.dumps(
                {'field_blocks': dict(zip(keys, blocks, strict=True))}, ensure_ascii=False)
        seen.append(dict(prepared=prepared, response=response))
        if realization_profile is not None:
            seen[-1]['messages'] = material['messages']
        return httpx.Response(200, json=response)

    endpoint, key = 'https://piece.example/v1/chat/completions', 'synthetic-piece-key-not-a-secret'
    if realization_profile is None:
        source = Shared4BPieceModelSource(endpoint=endpoint, model=response['model'], api_key=key,
            transport=httpx.MockTransport(transport))
        monkeypatch.setattr('piece_model_source.application_piece_model_source', lambda: source)
    else:
        monkeypatch.setenv('PIECE_MODEL_SOURCE', CMEE_9B_SELECTOR if qwen9b else CMEE_SELECTOR)
        monkeypatch.setenv('EMLIS_NATURAL_REPLY_ENDPOINT', endpoint)
        monkeypatch.setenv('EMLIS_NATURAL_REPLY_MODEL', response['model'])
        monkeypatch.setenv('EMLIS_NATURAL_REPLY_API_KEY', key)
        def model_source(**options):
            assert options['realization_profile'] == realization_profile and options['use_editorial_choices']
            if qwen9b:
                assert options['provider'] == NINE_B_PROVIDER
            return SharedPieceModelSource(**options, transport=httpx.MockTransport(transport))
        class_name = 'SharedPieceModelSource' if qwen9b else 'Shared4BPieceModelSource'
        monkeypatch.setattr(f'piece_model_source.{class_name}', model_source)
    return seen


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('case_id,memo,body', [
    ('canonical-condition', '疲れているなら、私は本を読みたいです。',
     '私は、疲れているなら、本を読みたい。'),
    ('canonical-reason', '雨が続いているので、僕は家で過ごしたいです。',
     '僕は、雨が続いているので、家で過ごしたい。'),
    ('canonical-plain', '時間に余裕があるならば、わたしは休みたい。',
     'わたしは、時間に余裕があるならば、休みたいです。'),
])
def test_canonical_self_fronted_model_register_survives_saved_owner_reread(
        saved_piece_db, monkeypatch, tier, case_id, memo, body):
    from contextlib import ExitStack
    from unittest.mock import patch
    seen = _provider(monkeypatch, case_id, [body])
    record = dict(id=case_id,
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
        memo=memo, memo_action='', category=['生活'], emotions=['平穏'],
        emotion_details=[dict(type='平穏', strength='weak')])
    with ExitStack() as stack:
        for owner in ('piece_v1c.realize_piece_artifact', 'piece_v1c._publicize_source_sentence',
                      'piece_v1c._evaluation_sentence', 'piece_refined.realize_refined_piece_artifact'):
            stack.enter_context(patch('cocolon_meaning_experience_engine.' + owner,
                                     side_effect=AssertionError('old author forbidden')))
        result = _run_saved_request(saved_piece_db, monkeypatch, record, tier=tier)
    assert result['detail']['piece_text'] == body
    assert result['source_unchanged'] and result['emlis_unchanged']
    assert result['quota_consumptions'] == 1
    _evidence(case_id + '-' + tier, result, seen)


def _evidence(case_id, result, seen):
    assert len(seen) == 1, 'replay/save/detail must never acquire another model candidate'
    result['piece_model_transport_calls'] = len(seen)
    result['model_material_and_raw'] = seen
    result['limits'] = ['synthetic authenticated IO', 'isolated PGlite, not live PostgREST',
                        'recorded or fixed response, not GPU invocation', 'no native bitmap/device']
    destination = os.environ.get('PIECE_MODEL_PIPELINE_EVIDENCE_DIR')
    if destination:
        folder = Path(destination)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / (case_id + '.private.json')).write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + '\n')


@pytest.mark.parametrize(('tier', 'memo', 'body'), [
    ('free', '返却時刻を先に確認できた場合は、私は会場の道具を借りたいです。',
     '私は、返却時刻を先に確認できた場合は、会場の道具を借りたい。'),
    ('plus', '乾燥棚が空いていない場合には、私は漆器を預かりたくないです。',
     '私は、乾燥棚が空いていない場合には、漆器を預かりたくない。'),
])
def test_ordinary_piece_preserves_written_case_condition_through_save_and_read(
        saved_piece_db, monkeypatch, tier, memo, body):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE

    case_id = 'ordinary-written-case-condition-' + tier
    seen = _provider(monkeypatch, case_id, [body],
        realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    record = dict(id=case_id,
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
        memo=memo, memo_action='', category=['生活'], emotions=['平穏'],
        emotion_details=[dict(type='平穏', strength='medium')])
    result = _run_saved_request(saved_piece_db, monkeypatch, record, tier=tier)
    assert result['detail']['piece_text'] == body
    assert result['source_unchanged'] and result['emlis_unchanged'] and result['quota_consumptions'] == 1
    _evidence(case_id, result, seen)


HYPOTHETICAL_WISH = 'もし受け取り時刻が決まったら、私は入口で荷物を渡したいです。'
FRONTED_HYPOTHETICAL_WISH = '私は、もし受け取り時刻が決まったら、入口で荷物を渡したい。'
PAST_OCCASION = '家に帰ったら、私はすぐに部屋の窓を開けました。'
OTHER_PERSON_WISH = HYPOTHETICAL_WISH.replace('私は', '彼は')


@pytest.mark.parametrize(('case_id', 'tier', 'memo', 'body', 'accepted'), [
    ('own-wish', 'free', HYPOTHETICAL_WISH, FRONTED_HYPOTHETICAL_WISH, True),
    ('own-boundary', 'plus', 'もし乾燥棚が空いていなかったら、僕は預かりたくないです。',
     '僕は、もし乾燥棚が空いていなかったら、預かりたくない。', True),
    ('other-person-unchanged', 'plus', OTHER_PERSON_WISH, OTHER_PERSON_WISH, True),
    ('past-occasion-unchanged', 'plus', PAST_OCCASION, PAST_OCCASION, True),
    ('other-person-reassigned', 'plus', OTHER_PERSON_WISH, FRONTED_HYPOTHETICAL_WISH, False),
    ('missing-person', 'plus', HYPOTHETICAL_WISH.replace('私は', ''), FRONTED_HYPOTHETICAL_WISH, False),
    ('premise-recast-as-cause', 'free', HYPOTHETICAL_WISH,
     FRONTED_HYPOTHETICAL_WISH.replace('もし受け取り時刻が決まったら', '受け取り時刻が決まったので'), False),
    ('wish-recast-as-completed', 'plus', HYPOTHETICAL_WISH,
     FRONTED_HYPOTHETICAL_WISH.replace('渡したい。', '渡した。'), False),
    ('past-occasion-recast-as-wish', 'plus', PAST_OCCASION,
     'もし家に帰ったら、私はすぐに部屋の窓を開けたいです。', False),
])
def test_ordinary_piece_preserves_explicit_hypothesis(
        saved_piece_db, monkeypatch, case_id, tier, memo, body, accepted):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE

    case_id = 'ordinary-explicit-hypothesis-' + case_id
    seen = _provider(monkeypatch, case_id, [body],
        realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    record = dict(id=case_id,
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
        memo=memo, memo_action='', category=['生活'], emotions=['平穏'],
        emotion_details=[dict(type='平穏', strength='medium')])
    if not accepted:
        with pytest.raises(PieceContractError, match='PIECE_SOURCE_NOT_ELIGIBLE'):
            _run_saved_request(saved_piece_db, monkeypatch, record, tier=tier)
        assert len(seen) == 1
        return
    result = _run_saved_request(saved_piece_db, monkeypatch, record, tier=tier)
    assert result['detail']['piece_text'] == body
    assert result['source_unchanged'] and result['emlis_unchanged'] and result['quota_consumptions'] == 1
    _evidence(case_id, result, seen)


def test_ordinary_free_piece_recovers_exact_model_copy_of_two_authored_actions(saved_piece_db, monkeypatch):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE

    memo = '友人が「扉は閉めなくていいよ。人が来るからね」と言ってくれた。入口に受け取り箱を置くことにした。'
    action = 'そのため、受け取り箱を用意しました。受け取り箱を閉めませんでした。'
    record = dict(id='ordinary-copy-between-fields',
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
        memo=memo, memo_action=action, category=['生活'], emotions=['平穏'],
        emotion_details=[dict(type='平穏', strength='medium')])
    seen = _provider(monkeypatch, record['id'], [memo + action, action],
        realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    result = _run_saved_request(saved_piece_db, monkeypatch, record, tier='free')
    assert result['detail']['piece_text'] == memo + action
    assert result['source_unchanged'] and result['emlis_unchanged'] and result['quota_consumptions'] == 1
    assert len(seen) == 1


@pytest.mark.parametrize('tier, action, draft, eligible', [
    ('free', '午前中に図書館に行きました\n午後は公園を歩きました', None, True),
    ('plus', '家でコーヒーを入れた\n机の上を片付けた', None, True),
    ('free', 'いつもより早く起きた。朝は近所の川沿いを歩いた\n駅で友達と会った',
     ['いつもより早く起きた。朝は近所の川沿いを歩いた。', '駅で友達と会った。'], True),
    ('plus', 'ずっと読みたかった本を買った！\n帰りにカフェで少し読んだ', None, True),
    ('free', '駅に行きませんでした\n家で本を読んだ', ['駅に行きました', '家で本を読んだ'], False),
    ('plus', '公園を歩いた\n図書館に行った', ['図書館に行った', '公園を歩いた'], False),
    ('free', '公園を歩いた\n図書館に行った', ['公園を歩いた。図書館に行った。', '図書館に行った。'], False),
    ('plus', '家で本を読んだ\n公園に行きたい', None, False),
    ('free', '家で本を読んだ\n明日晴れたら公園に行った', None, False),
    ('plus', '家で本を読んだ\n駅前で誰に会った', None, False),
    ('free', '家で本を読んだ\n友人の田中さんに会った', None, False),
    ('plus', '家で本を読んだ\n友達と会ったと聞いた', None, False),
    ('free', '家で本を読んだ\n駅で資料を', None, False),
    ('plus', '公園を歩いた\nそれを見た', None, False),
    ('free', '資料を駅ました\n家で本を読んだ', None, False),
])
def test_action_only_piece_requires_complete_actions_in_source_order(
        saved_piece_db, monkeypatch, tier, action, draft, eligible):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE

    record = dict(id='action-only-diary',
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
        memo='', memo_action=action, category=['生活'], emotions=['平穏'],
        emotion_details=[dict(type='平穏', strength='medium')])
    seen = _provider(monkeypatch, record['id'], draft or action.splitlines(),
                     realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    if eligible:
        result = _run_saved_request(saved_piece_db, monkeypatch, record, tier=tier)
        assert result['detail']['content_payload']['body_blocks'] == action.splitlines()
        assert result['detail']['piece_text'] == '\n\n'.join(action.splitlines())
        assert result['source_unchanged'] and result['emlis_unchanged'] and result['quota_consumptions'] == 1
    else:
        with pytest.raises(PieceContractError, match='PIECE_SOURCE_NOT_ELIGIBLE'):
            _run_saved_request(saved_piece_db, monkeypatch, record, tier=tier)
    assert len(seen) == 1
    assert list(seen[0]['prepared']['control']['field_slots']) == ['memo_action_0', 'memo_action_1']


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_model_body_differs_from_old_author_and_remains_fixed_after_sql_save(saved_piece_db, monkeypatch, tier):
    body = '私は同僚に資料の確認を頼んだ。'
    seen = _provider(monkeypatch, 'normal-request', [body])
    record = dict(id='piece-model-normal',
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
        memo='', memo_action='私は同僚に資料の確認を頼みました。',
        category=['仕事'], emotions=['自己理解'],
        emotion_details=[dict(type='自己理解', strength='medium')])
    result = _run_saved_request(saved_piece_db, monkeypatch, record, tier=tier)
    assert result['detail']['piece_text'] == body
    assert result['detail']['piece_text'] != record['memo_action']
    assert len(seen[0]['prepared']['sources']) == 1
    _evidence('normal-request-' + tier, result, seen)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('variant,lead_in,ending,accepted', [
    ('', '帰って', 'いる', True),
    ('-polite', '帰って', 'います', True),
    ('-new-cause', '帰ったおかげで', 'います', False),
    ('-negated', '帰って', 'いません', False),
])
def test_written_present_calm_state_is_kept_without_inventing_a_reason(
        saved_piece_db, monkeypatch, tier, variant, lead_in, ending, accepted):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE
    from test_cmee_piece_request_saved_pipeline import _prepare_saved_request, _finish_saved_request

    memo = '短い散歩から帰って、今は落ち着いている。'
    body = f'短い散歩から{lead_in}、今は落ち着いて{ending}。'
    record = dict(id='written-present-calm' + variant,
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
        memo=memo, memo_action='', category=['健康'], emotions=['平穏'],
        emotion_details=[dict(type='平穏', strength='medium')])
    seen = _provider(monkeypatch, record['id'], [body],
        realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    state = _prepare_saved_request(saved_piece_db, monkeypatch, record, tier=tier, receive_questions=False)
    if not accepted:
        with pytest.raises(PieceContractError, match='PIECE_SOURCE_NOT_ELIGIBLE'):
            _finish_saved_request(saved_piece_db, monkeypatch, state)
        assert len(seen) == 1
        return
    result = _finish_saved_request(saved_piece_db, monkeypatch, state,
        visual_selection=dict(theme_id='quiet_night', aspect_ratio=None, branding_mode=None))
    assert result['detail']['piece_text'] == body
    assert result['source_unchanged'] and result['emlis_unchanged']
    assert result['quota_consumptions'] == 1
    _evidence(record['id'] + '-' + tier, result, seen)


@pytest.mark.parametrize('wrong_polarity', (False, True))
def test_two_field_past_self_accounts_keep_model_bytes_and_negation(saved_piece_db, monkeypatch,
                                                                wrong_polarity):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_REALIZATION_PROFILE

    memo = '私は、急いで結論を出したくありませんでした。私は、自分で確かめてから決めたいと思いました。'
    action = '私は、午後に見本を三つ並べました。私は、値段の高い見本は選びませんでした。私は、残った二つの説明を読み直しました。'
    model_action = action.replace('選びませんでした', '選びました') if wrong_polarity else action
    case_id = 'two-field-past-self-accounts'
    record = dict(id=case_id,
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
        memo=memo, memo_action=action, category=['生活','価値観'], emotions=['自己理解'],
        emotion_details=[dict(type='自己理解', strength='medium')])
    seen = _provider(monkeypatch, case_id, [memo, model_action],
        realization_profile=MODEL_REALIZATION_PROFILE)
    if wrong_polarity:
        with pytest.raises(PieceContractError, match='PIECE_SOURCE_NOT_ELIGIBLE'):
            _run_saved_request(saved_piece_db, monkeypatch, record, tier='free')
    else:
        result = _run_saved_request(saved_piece_db, monkeypatch, record, tier='free')
        assert result['detail']['piece_text'] == memo + '\n\n' + action
        assert result['source_unchanged'] and result['emlis_unchanged']
        assert result['quota_consumptions'] == 1
    assert len(seen) == 1


@pytest.mark.parametrize('tier, action', [
    ('free', '在宅勤務になった。'), ('plus', '在宅勤務になった。'),
    ('premium', '在宅勤務になった。'),
    ('free', 'そのため、その会議を取りやめた。'),
    ('plus', 'そのため、その会議を取りやめた。'),
])
@pytest.mark.parametrize('invent_cause', [False, True])
def test_ordinary_piece_uses_thought_without_appending_independent_action(
        saved_piece_db, monkeypatch, tier, action, invent_cause):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE
    from test_cmee_piece_request_saved_pipeline import _prepare_saved_request, _finish_saved_request

    memo = '今日はなんだか気分が良い。仕事の問題が解決したからだろう。'
    author = '今日はなんだか気分が良い。在宅勤務になったので仕事の問題が解決したからだろう。' if invent_cause else memo
    record = dict(id='separate-thought-and-action',
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
        memo=memo, memo_action=action, category=['仕事'], emotions=['喜び'],
        emotion_details=[dict(type='喜び', strength='medium')])
    seen = _provider(monkeypatch, record['id'], [author],
        realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    state = _prepare_saved_request(saved_piece_db, monkeypatch, record, tier=tier, receive_questions=False)
    if invent_cause:
        with pytest.raises(PieceContractError, match='PIECE_SOURCE_NOT_ELIGIBLE'):
            _finish_saved_request(saved_piece_db, monkeypatch, state)
    else:
        result = _finish_saved_request(saved_piece_db, monkeypatch, state,
            visual_selection=dict(theme_id='quiet_night', aspect_ratio=None, branding_mode=None))
        assert result['detail']['piece_text'] == memo
        assert result['original']['memo_action'] == action
        assert result['source_unchanged'] and result['emlis_unchanged']
        assert result['quota_consumptions'] == 1
        _evidence(record['id'] + '-' + tier, result, seen)
    assert len(seen) == 1
    assert action not in seen[0]['messages'][1]['content']
    assert list(seen[0]['prepared']['control']['field_slots']) == ['memo_0']


def test_ordinary_piece_can_use_a_record_with_only_action(saved_piece_db, monkeypatch):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE

    action = '私は同僚に資料の確認を頼みました。'
    record = dict(id='ordinary-action-only',
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
        memo='', memo_action=action, category=['仕事'], emotions=['自己理解'],
        emotion_details=[dict(type='自己理解', strength='medium')])
    seen = _provider(monkeypatch, record['id'], [action],
        realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    result = _run_saved_request(saved_piece_db, monkeypatch, record, tier='free')
    assert result['detail']['piece_text'] == action
    assert list(seen[0]['prepared']['control']['field_slots']) == ['memo_action_0']


@pytest.mark.parametrize('tier', ['free', 'plus'])
@pytest.mark.parametrize('separator', ['\n', '\r\n', '\u2028', '\u2029'])
def test_ordinary_piece_preserves_pasted_paragraph_breaks(saved_piece_db, monkeypatch, tier, separator):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE

    paragraphs = ['窓辺に植木鉢を用意しました。', '夕方に鳥の声を聞きながら本を読みました。']
    memo = separator.join(paragraphs)
    record = dict(id='ordinary-pasted-paragraphs',
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
        memo=memo, memo_action='', category=['生活'], emotions=['平穏'],
        emotion_details=[dict(type='平穏', strength='medium')])
    seen = _provider(monkeypatch, record['id'], paragraphs,
        realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    result = _run_saved_request(saved_piece_db, monkeypatch, record, tier=tier)
    slots = seen[0]['prepared']['control']['field_slots']
    assert [(slot['scalar_start'], slot['scalar_end'], slot['literal']) for slot in slots.values()] == [
        (0, len(paragraphs[0]), paragraphs[0]),
        (len(paragraphs[0]) + len(separator), len(memo), paragraphs[1]),
    ]
    assert result['original']['memo'] == memo
    assert result['detail']['content_payload']['body_blocks'] == paragraphs
    assert result['detail']['piece_text'] == '\n\n'.join(paragraphs)
    assert result['source_unchanged'] and result['emlis_unchanged']
    assert result['quota_consumptions'] == 1
    _evidence(record['id'] + '-' + tier, result, seen)


@pytest.mark.parametrize('tier, marker', [
    ('free', 'だから、'), ('plus', 'だから、'), ('premium', 'だから、'),
    ('free', 'そのため、'), ('plus', 'そのため、'),
])
@pytest.mark.parametrize('keep_link', [True, False])
def test_ordinary_piece_keeps_an_explicit_action_connection_in_one_paragraph(
        saved_piece_db, monkeypatch, tier, marker, keep_link):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE
    from test_cmee_piece_request_saved_pipeline import _prepare_saved_request, _finish_saved_request

    memo = '提出を守りたいが同僚も手伝いたい。提出までに作業を終えられないと分かったので、今日は資料だけ確認すると決めた。'
    action = marker + '連絡は断って三ページを確認した。'
    record = dict(id='linked-thought-and-action' if keep_link else 'linked-thought-and-action-changed',
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
        memo=memo, memo_action=action, category=['仕事'], emotions=['平穏'],
        emotion_details=[dict(type='平穏', strength='medium')])
    model_action = action if keep_link else action.removeprefix(marker)
    seen = _provider(monkeypatch, record['id'], [memo, model_action],
        realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    state = _prepare_saved_request(saved_piece_db, monkeypatch, record, tier=tier, receive_questions=False)
    if not keep_link:
        with pytest.raises(PieceContractError, match='PIECE_SOURCE_NOT_ELIGIBLE'):
            _finish_saved_request(saved_piece_db, monkeypatch, state)
        assert len(seen) == 1
        return
    result = _finish_saved_request(saved_piece_db, monkeypatch, state,
        visual_selection=dict(theme_id='quiet_night', aspect_ratio=None, branding_mode=None))
    assert list(seen[0]['prepared']['control']['field_slots']) == ['memo_0', 'memo_action_1']
    assert result['detail']['content_payload']['body_blocks'] == [memo + action]
    assert result['detail']['piece_text'] == memo + action
    assert result['source_unchanged'] and result['emlis_unchanged']
    assert result['quota_consumptions'] == 1
    _evidence(record['id'] + '-' + tier, result, seen)


@pytest.mark.parametrize('tier', ['free', 'plus'])
@pytest.mark.parametrize('variant', ('written_action', 'written_number', 'explicit_cause',
                                     'explicit_cause_with_stop', 'written_result',
                                     'written_result_with_stop', 'report_result', 'report_result_with_stop',
                                     'unfinished_report_result',
                                     'unfinished_result', 'unrelated_action',
                                     'unfinished_action', 'quoted_report'))
def test_ordinary_piece_keeps_a_linked_action_without_a_final_stop(
        saved_piece_db, monkeypatch, consent, tier, variant):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE

    memo = '臨時の受付場所が分かりづらそうだったので、来場者が入口を見分けられる印を置くことにしました。'
    action = {
        'written_action': 'そのため、番号を書いた案内札を用意しました',
        'written_number': 'そのため、片面に雨の日用の番号を書きました',
        'explicit_cause': 'このため、東口用の案内札を用意しました',
        'explicit_cause_with_stop': 'このため、東口用の案内札を用意しました。',
        'written_result': 'その結果、開会までに参加者全員分の封筒を準備しました',
        'written_result_with_stop': 'その結果、開会までに参加者全員分の封筒を準備しました。',
        'report_result': '結果として、午前中に植え替えを完了しました',
        'report_result_with_stop': '結果として、担当者への取り次ぎを減らせました。',
        'unfinished_report_result': '結果として、午前中に植え替えを',
        'unfinished_result': 'その結果、開会までに参加者全員分の封筒を',
        'unrelated_action': '会館の窓を閉めました',
        'unfinished_action': 'そのため、番号を書いた案内札を',
        'quoted_report': 'そのため、「入口に案内札を置きます」と書きました',
    }[variant]
    if variant == 'written_number':
        memo = '集会所で傘立ての番号が分かりにくかったので、入口に案内を置くことにしました。'
    if variant in ('explicit_cause', 'explicit_cause_with_stop'):
        memo = '公民館の正面入口が工事中だったので、東口に案内を置くことにしました。'
    if variant in ('written_result', 'written_result_with_stop', 'unfinished_result'):
        memo = '受付で探す手間を減らしたくて、前の晩に封筒と資料を参加者ごとに分けました。'
    if variant in ('report_result', 'unfinished_report_result'):
        memo = '午後から雨の予報だったので、植え替えに必要な鉢を朝のうちにまとめました。'
    if variant == 'report_result_with_stop':
        memo = '電話が重なる時間帯に備えて、問い合わせの種類ごとに一覧を作りました。'
    case_id = 'ordinary-unpunctuated-action-' + variant
    record = dict(id=case_id,
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
        memo=memo, memo_action=action, category=['生活'], emotions=['平穏'],
        emotion_details=[dict(type='平穏', strength='medium')])

    linked = variant in ('written_action', 'written_number', 'explicit_cause', 'explicit_cause_with_stop',
                         'written_result', 'written_result_with_stop', 'report_result', 'report_result_with_stop')
    seen = _provider(monkeypatch, case_id, {'memo_0': memo, 'memo_action_1': action},
        realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    result = _run_with_consent(saved_piece_db, monkeypatch, consent, record, tier=tier)
    fields = ['memo_0', 'memo_action_1'] if linked else ['memo_0']
    paragraph = memo + action if linked else memo
    assert list(seen[0]['prepared']['control']['field_slots']) == fields
    assert result['detail']['content_payload']['body_blocks'] == [paragraph]
    assert result['detail']['piece_text'] == paragraph
    assert result['source_unchanged'] and result['emlis_unchanged']
    assert result['quota_consumptions'] == 1
    _evidence(case_id + '-' + tier, result, seen)


@pytest.mark.parametrize('tier', ['free', 'plus'])
@pytest.mark.parametrize('action, linked', [
    ('そのため、案内札を用意しました。案内札の裏に番号を書きました。', True),
    ('そのため、案内札を用意しました。案内札の裏に番号を書きました', True),
    ('案内札を用意しました。案内札の裏に番号を書きました。', False),
    ('そのため、案内札を用意しました。案内札の裏に番号を', False),
    ('そのため、案内札を用意しました。窓を閉めました。', False),
])
def test_ordinary_piece_keeps_all_of_a_complete_linked_action_paragraph(
        saved_piece_db, monkeypatch, tier, action, linked):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE

    memo = '雨で受付が移動したので、入口で迷わないように案内札を置くことにしました。'
    record = dict(id='ordinary-linked-action-paragraph',
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
        memo=memo, memo_action=action, category=['生活'], emotions=['平穏'],
        emotion_details=[dict(type='平穏', strength='medium')])
    seen = _provider(monkeypatch, record['id'], {'memo_0': memo, 'memo_action_1': action},
        realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    result = _run_saved_request(saved_piece_db, monkeypatch, record, tier=tier)

    expected_paragraph = memo + action if linked else memo
    assert result['detail']['content_payload']['body_blocks'] == [expected_paragraph]
    assert result['detail']['piece_text'] == expected_paragraph
    assert result['source_unchanged'] and result['emlis_unchanged']
    assert result['quota_consumptions'] == 1
    _evidence(record['id'] + '-' + tier, result, seen)


@pytest.mark.parametrize('tier', ['free', 'plus'])
@pytest.mark.parametrize('action, linked', [
    ('そのため、受け取り箱を用意しました。受け取り箱の横にペンを置きました。', True),
    ('そのため、受け取り箱を用意しました。受け取り箱の横にペンを置きませんでした。', True),
    ('そのため、受け取り箱を用意しました。受け取り箱の横に番号を書きました。', True),
    ('そのため、受け取り箱を用意しました。受け取り箱に目印を書きました。', True),
    ('そのため、受け取り箱を用意しました。受け取り箱を閉めませんでした。', True),
    ('そのため、受け取り箱を用意しました。別の箱の横にペンを置きました。', False),
    ('そのため、受け取り箱を用意しました。別の箱に目印を書きました。', False),
    ('そのため、受け取り箱を用意しました。受け取り箱に似た箱を購入しました。', False),
    ('そのため、受け取り箱を用意しました。受け取り箱を作るための木材を購入しました。', False),
    ('そのため、受け取り箱を用意しました。受け取り箱の横に何を置きましたか？', False),
])
def test_ordinary_piece_preserves_speech_and_linked_literal_placement(
        saved_piece_db, monkeypatch, tier, action, linked):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE

    memo = '友人が「扉は閉めなくていいよ。人が来るからね」と言ってくれた。入口に受け取り箱を置くことにした。'
    record = dict(id='ordinary-piece-literal-placement',
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
        memo=memo, memo_action=action, category=['生活'], emotions=['平穏'],
        emotion_details=[dict(type='平穏', strength='medium')])
    _provider(monkeypatch, record['id'], {'memo_0': memo, 'memo_action_1': action},
        realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    result = _run_saved_request(saved_piece_db, monkeypatch, record, tier=tier)

    paragraph = memo + action if linked else memo
    assert result['detail']['piece_text'] == paragraph
    assert result['detail']['content_payload']['body_blocks'] == [paragraph]
    assert result['source_unchanged'] and result['emlis_unchanged']
    assert result['quota_consumptions'] == 1


@pytest.mark.parametrize('tier', ['free', 'plus'])
@pytest.mark.parametrize('action, model_action, linked', [
    ('そのため、一覧を共有しました。', None, True),
    ('その結果、一覧を共有しました', None, True),
    ('窓口の掲示を確認しました。', None, False),
    ('そのため、一覧を共有しました。', 'そのため、一覧を共有しませんでした。', True),
])
def test_ordinary_piece_writes_a_linked_complete_field_without_a_final_stop(
        saved_piece_db, monkeypatch, consent, tier, action, model_action, linked):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE

    memo = '問い合わせをすぐ探せるように、種類別の一覧を作成しました'
    record = dict(id='linked-complete-memo-without-stop',
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
        memo=memo, memo_action=action, category=['生活'], emotions=['平穏'],
        emotion_details=[dict(type='平穏', strength='medium')])
    seen = _provider(monkeypatch, record['id'], {'memo_0': memo, 'memo_action_1': model_action or action},
        realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    if model_action is not None:
        with pytest.raises(PieceContractError, match='PIECE_SOURCE_NOT_ELIGIBLE'):
            _run_with_consent(saved_piece_db, monkeypatch, consent, record, tier=tier)
    else:
        result = _run_with_consent(saved_piece_db, monkeypatch, consent, record, tier=tier)
        expected = memo + '。' + action if linked else memo
        assert result['detail']['content_payload']['body_blocks'] == [expected]
        assert result['detail']['piece_text'] == expected
        assert result['source_unchanged'] and result['emlis_unchanged']
        assert result['quota_consumptions'] == 1
        _evidence(record['id'] + '-' + tier, result, seen)
    assert list(seen[0]['prepared']['control']['field_slots']) == (
        ['memo_0', 'memo_action_1'] if linked else ['memo_0'])


def test_completing_the_display_stop_does_not_displace_a_linked_field_at_the_essay_limit(
        saved_piece_db, monkeypatch, consent):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE
    from piece_v2_content_policy import ENVELOPES

    action = 'そのため、案内表を共有しました。'
    prefix = '受付で聞かれたことを確かめながら、'
    ending = 'の案内表を作成しました'
    # A synthetic display-size boundary. The source supplies the same words
    # for both model and independent review; adding a stop alone would overflow.
    limit = ENVELOPES['short_essay'][1]
    memo = prefix + '町' * (limit - len(prefix + ending + action)) + ending
    record = dict(id='linked-complete-memo-at-display-limit',
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
        memo=memo, memo_action=action, category=['生活'], emotions=['平穏'],
        emotion_details=[dict(type='平穏', strength='medium')])
    seen = _provider(monkeypatch, record['id'], [memo, action],
        realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    result = _run_with_consent(saved_piece_db, monkeypatch, consent, record, tier='free')
    assert result['detail']['content_payload']['body_blocks'] == [memo, action]
    assert result['detail']['piece_text'] == memo + '\n\n' + action
    _evidence(record['id'], result, seen)


@pytest.mark.parametrize('variant', [
    'recorded', 'another_request', 'different_work', 'declined', 'invented_reason',
])
def test_ordinary_piece_preserves_a_written_partial_acceptance_only_for_the_matching_request(
        saved_piece_db, monkeypatch, variant):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE
    from test_cmee_piece_request_saved_pipeline import _prepare_saved_request, _finish_saved_request

    memo = '配布チラシの見直しを頼まれた。自分で範囲を選べるよう最初に聞いてくれたのが嬉しかった。'
    action = '持ち帰れる時間は少なかったが、初めの一面だけを見直すと伝えて引き受けた。残りは別の当番に任せた。'
    if variant == 'another_request':
        memo = '説明資料の確認を頼まれた。自分で範囲を選べるよう先に聞いてくれたのが嬉しかった。'
        action = '前半だけを確認すると伝えて引き受けた。'
    if variant == 'different_work':
        action = action.replace('見直す', '修正する')
    if variant == 'declined':
        action = action.replace('引き受けた', '引き受けなかった')
    record = dict(id='partial-acceptance-' + variant,
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
        memo=memo, memo_action=action, category=['人間関係', '生活'], emotions=['平穏', '喜び'],
        emotion_details=[dict(type='平穏', strength='medium'), dict(type='喜び', strength='weak')])
    uses_memo_only = variant in ('different_work', 'declined')
    body = [memo] if uses_memo_only else [memo, action]
    if variant == 'invented_reason':
        body[1] = action.replace('少なかったが、', '少なかったから、')
    seen = _provider(monkeypatch, record['id'], body,
        realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    state = _prepare_saved_request(saved_piece_db, monkeypatch, record, tier='plus', receive_questions=False)
    if variant == 'invented_reason':
        with pytest.raises(PieceContractError, match='PIECE_SOURCE_NOT_ELIGIBLE'):
            _finish_saved_request(saved_piece_db, monkeypatch, state)
    else:
        result = _finish_saved_request(saved_piece_db, monkeypatch, state)
        assert result['detail']['content_payload']['body_blocks'] == body
        assert result['detail']['piece_text'] == '\n\n'.join(body)
        assert result['source_unchanged'] and result['emlis_unchanged']
        assert result['quota_consumptions'] == 1
    assert len(seen) == 1
    expected_fields = ['memo_0'] if uses_memo_only else ['memo_0', 'memo_action_1']
    assert list(seen[0]['prepared']['control']['field_slots']) == expected_fields
    if uses_memo_only:
        assert action not in seen[0]['messages'][1]['content']


@pytest.mark.parametrize('case_id,answer', [('Q2-A', '私は寂しかった。'), ('Q2-C', '今は、私は嬉しい。')])
def test_real_q2_separate_answer_model_receipt_reuses_existing_visual_save_and_restart(
        refined_pipeline_db, monkeypatch, case_id, answer):
    blocks = ['褒められたのに、嬉しくなかった。', answer]
    seen = _provider(monkeypatch, case_id, blocks)
    result = _run_refined_pipeline(refined_pipeline_db, monkeypatch, answer, case_id,
                                  visual_change=True)
    assert result['detail']['piece_text'] == '\n\n'.join(blocks)
    sources = seen[0]['prepared']['sources']
    assert [item['role'] for item in sources] == ['ORIGINAL_INPUT', 'SUPPLEMENTAL_ANSWER']
    assert sources[0]['original']['memo'] == blocks[0]
    assert result['selected_preview']['visual_recipe_hash'] == result['detail']['visual_recipe_hash']
    # The reused helper counts its former finite-only path; record the model
    # call from this actual transport boundary rather than inheriting that zero.
    result['counts']['external_model_provider'] = len(seen)
    _evidence(case_id, result, seen)


@pytest.mark.parametrize('tier', ['free','plus','premium'])
@pytest.mark.parametrize('case_id,answer', [
    ('Q2-INVITE-PAST','その時、私は寂しかった。'),
    ('Q2-INVITE-NOW','今は、私は嬉しい。'),
])
def test_new_eligible_refined_sources_use_real_question_answer_add_and_saved_model_text(
        refined_pipeline_db,monkeypatch,tier,case_id,answer):
    memo='誘われたのに、嬉しくなかった。'
    seen=_provider(monkeypatch,case_id,[memo,answer])
    result=_run_refined_pipeline(refined_pipeline_db,monkeypatch,answer,case_id+'-'+tier,
        original_memo=memo,tier=tier,visual_change=True)
    assert result['initial_dto']['state']=='AWAITING_ANSWER'
    assert result['completed_dto']['body_state']=='REFINED'
    assert result['quota_consumptions']==1 and result['source_unchanged'] and result['emlis_unchanged']
    result['counts']['external_model_provider']=len(seen)
    _evidence(case_id+'-'+tier,result,seen)


@pytest.mark.parametrize('tier', ['free','plus','premium'])
def test_explicit_refined_name_to_role_remains_adjusted_through_visual_save_reload(
        refined_pipeline_db, monkeypatch, tier):
    memo = '上司の長谷川さんに褒められたのに、嬉しくなかった。'
    answer = 'その時、私は少し寂しかった。'
    blocks = ['上司に褒められたのに、嬉しくなかった。', answer]
    seen = _provider(monkeypatch, 'Q2-WRITTEN-ROLE', blocks)
    result = _run_refined_pipeline(refined_pipeline_db, monkeypatch, answer,
        'Q2-WRITTEN-ROLE-' + tier, original_memo=memo, tier=tier,
        expected_blocks=blocks, expected_safety_state='adjusted', visual_change=True)
    assert result['preview']['safety_state'] == 'adjusted'
    assert result['snapshot_before']['original']['memo'] == memo
    assert result['detail']['piece_text'] == '\n\n'.join(blocks)
    assert result['source_unchanged'] and result['emlis_unchanged']
    assert result['quota_consumptions'] == 1 and len(seen) == 1
    result['counts']['external_model_provider'] = len(seen)
    _evidence('Q2-WRITTEN-ROLE-' + tier, result, seen)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('case_id,memo', [
    ('QUOTE-STOP', '友人が「ゆっくりでいいよ。待っているよ」と言ってくれた。私は急がなくても一緒に過ごせることが嬉しかった。'),
    ('QUOTE-QUESTION', '友人が「どうする？急がなくてもいいよ」と言ってくれた。私は急がなくても一緒に過ごせることが嬉しかった。'),
    ('QUOTE-RUN', '友人が「よかった！！また会おう」と言ってくれた。私は一緒に過ごせたことが嬉しかった。'),
    ('QUOTE-PARAGRAPH', '友人が「ゆっくりでいいよ。待っているよ」と言ってくれた。\n私は急がなくても一緒に過ごせることが嬉しかった。'),
])
def test_quote_internal_stops_keep_complete_cpu_text_through_sql_save_and_restart(
        saved_piece_db, monkeypatch, consent, tier, case_id, memo):
    # Fixed CPU prose verifies the receipt/save path; no real model is called.
    # The quoted speaker and outer feeling must survive byte for byte.
    blocks = memo.split('\n')
    seen = _provider(monkeypatch, case_id, blocks)
    record = dict(id=case_id, created_at=saved_piece_db.query(
        "SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'], memo=memo, memo_action='',
        category=['生活'], emotions=['喜び'],
        emotion_details=[dict(type='喜び', strength='strong')])
    result = _run_with_consent(saved_piece_db, monkeypatch, consent, record, tier=tier)
    assert result['detail']['content_payload']['body_blocks'] == blocks
    assert result['detail']['piece_text'] == '\n\n'.join(blocks)
    assert result['original']['memo'] == memo
    assert result['source_unchanged'] and result['emlis_unchanged']
    assert result['quota_consumptions'] == 1
    _evidence(case_id + '-' + tier, result, seen)


@pytest.mark.parametrize('tier', ['free', 'plus'])
@pytest.mark.parametrize('separate_paragraph', [False, True])
@pytest.mark.parametrize('quote', [
    '友人が「ゆっくりでいいよ。待っているよ！」と言ってくれた。',
    '試作用に『ひと息』『ひらく』と書いた。',
])
def test_ordinary_piece_keeps_quote_and_smooths_following_same_narrator(
        saved_piece_db, monkeypatch, tier, separate_paragraph, quote):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE

    first = '私は静かな場所で本を読む時間を大切にしたいです。'
    second = '私は、自分の考えをノートに書くことを選びたい。'
    reservation = 'まだ、毎日続けるかは決めていません。'
    memo = quote + first + ('\n' if separate_paragraph else '') + second + reservation
    record = dict(id='quoted-paragraph-narrator',
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
        memo=memo, memo_action='', category=['生活'], emotions=['喜び'],
        emotion_details=[dict(type='喜び', strength='medium')])
    seen = _provider(monkeypatch, record['id'], memo.splitlines(),
        realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    result = _run_saved_request(saved_piece_db, monkeypatch, record, tier=tier)

    expected = (memo.replace('\n', '\n\n') if separate_paragraph
                else memo.replace(second, second.removeprefix('私は、')))
    assert result['detail']['piece_text'] == expected
    assert result['source_unchanged'] and result['emlis_unchanged']
    assert result['quota_consumptions'] == 1
    _evidence(record['id'] + '-' + tier, result, seen)


@pytest.mark.parametrize('tier', ['free', 'plus'])
@pytest.mark.parametrize('outside_count,changed_quote', [(4, False), (7, False), (4, True)])
def test_ordinary_piece_counts_author_sentences_separately_from_literal_dialogue(
        saved_piece_db, monkeypatch, tier, outside_count, changed_quote):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE
    from test_cmee_piece_request_saved_pipeline import _prepare_saved_request, _finish_saved_request

    quote = '友人が「ゆっくりでいいよ。座ろうか？一緒に待っているよ！」と言ってくれた。'
    authored = [
        '私は静かな場所で本を読む時間を大切にしたいです。',
        '私は、自分の考えをノートに書くことを選びたい。',
        'まだ、毎日続けるかは決めていません。',
        '話を聞いてから予定を決めたいと思った。',
        '夜になって家に戻った。',
        '本を棚に戻した。',
    ]
    memo = quote + ''.join(authored[:outside_count - 1])
    record = dict(id='long-literal-dialogue',
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
        memo=memo, memo_action='', category=['生活'], emotions=['喜び'],
        emotion_details=[dict(type='喜び', strength='medium')])
    candidate = memo.replace('座ろうか？', '座ろうか！') if changed_quote else memo
    seen = _provider(monkeypatch, record['id'], [candidate],
        realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    state = _prepare_saved_request(saved_piece_db, monkeypatch, record, tier=tier, receive_questions=False)
    if outside_count > 6 or changed_quote:
        with pytest.raises(PieceContractError, match='PIECE_SOURCE_NOT_ELIGIBLE'):
            _finish_saved_request(saved_piece_db, monkeypatch, state)
        assert len(seen) == 1
        return
    result = _finish_saved_request(saved_piece_db, monkeypatch, state)
    expected = memo.replace(authored[1], authored[1].removeprefix('私は、'))
    assert result['detail']['piece_text'] == expected
    assert result['source_unchanged'] and result['emlis_unchanged'] and result['quota_consumptions'] == 1
    _evidence(record['id'] + '-' + tier, result, seen)


def test_qualified_normal_checkpoint_preserves_source_and_application_messages_before_save(tmp_path, monkeypatch):
    """CPU fixed prose; a new qualified source is frozen before acquisition.

    This is not a recorded GPU result rebound to a different UUID or time.
    Closing the SQL process also proves thread/events are restored, not seeded
    again before the ordinary application provider and save owners execute.
    """
    import asyncio
    from test_emlis_q3_application import Q3Database
    from test_cmee_piece_request_saved_pipeline import (
        _prepare_saved_request, _finish_saved_request, _bind_saved_request_io)
    from piece_v2_source_adapter import PieceSavedSourceAdapter
    from piece_v2_preview_service import _prepare_model_inputs
    from piece_model_source import build_piece_model_messages

    fixture = saved_piece_db.__wrapped__()
    db = next(fixture)
    checkpoint = tmp_path / 'qualified-normal.tgz'
    try:
        record = dict(id='qualified-normal-checkpoint',
            created_at=db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
            memo='', memo_action='私は同僚に資料の確認を頼みました。',
            category=['仕事'], emotions=['自己理解'],
            emotion_details=[dict(type='自己理解', strength='medium')])
        with monkeypatch.context() as before:
            state = _prepare_saved_request(db, before, record, tier='free')
            handoff = asyncio.run(PieceSavedSourceAdapter().resolve_original_handoff(
                'Bearer ' + state['token'], state['source_id']))
            source, prepared = _prepare_model_inputs(handoff, state['request'])
            messages = build_piece_model_messages(prepared,
                include_authoring_constraints=True, source_request=source)
            frozen_state = json.dumps(state, ensure_ascii=False, sort_keys=True)
            assert state['counts'] == dict(synthetic_emlis_provider=1,
                piece_author=0, piece_review=0, preview_rpc=0, save_rpc=0)
            assert db.query('SELECT count(*)::int AS n FROM public.piece_records')['rows'][0]['n'] == 0
            dumped = db.dump_checkpoint(checkpoint)
            assert dumped['bytes'] == checkpoint.stat().st_size
    finally:
        fixture.close()

    # The restore path skips initial DDL/migrations: all qualified rows,
    # timestamps and observation identities come from the saved database.
    restored = Q3Database(checkpoint_path=checkpoint)
    try:
        with monkeypatch.context() as after:
            _bind_saved_request_io(restored, after, state['owner'], state['token'])
            handoff_after = asyncio.run(PieceSavedSourceAdapter().resolve_original_handoff(
                'Bearer ' + state['token'], state['source_id']))
            source_after, prepared_after = _prepare_model_inputs(handoff_after, state['request'])
            assert handoff_after == handoff
            assert prepared_after == prepared
            assert build_piece_model_messages(prepared_after,
                include_authoring_constraints=True, source_request=source_after) == messages
            seen = []
            fixed_body = '私は同僚に資料の確認を頼んだ。'

            def transport(request):
                body = json.loads(request.content)
                assert body['messages'] == messages
                material = json.loads(body['messages'][1]['content'])
                # This runs the actual configured Application source, so its
                # trusted source_request must reach the existing author input.
                assert material['control']['authoring_constraints']
                seen.append(body)
                keys = list(material['control']['field_slots'])
                assert len(keys) == 1
                return httpx.Response(200, json=dict(model=body['model'],
                    candidate_format='piece.field_slots.v1', choices=[dict(finish_reason='stop',
                        message=dict(role='assistant', content=json.dumps(
                            {'field_blocks': {keys[0]: fixed_body}}, ensure_ascii=False)))]))

            client = httpx.AsyncClient
            def local_client(*args, **kwargs):
                return client(*args, **dict(kwargs, transport=httpx.MockTransport(transport)))
            after.setattr('piece_model_source.httpx.AsyncClient', local_client)
            after.setenv('PIECE_MODEL_SOURCE', 'shared_4b.v1')
            after.setenv('EMLIS_NATURAL_REPLY_ENDPOINT', 'https://piece.example/v1/chat/completions')
            after.setenv('EMLIS_NATURAL_REPLY_MODEL', 'piece-checkpoint-test')
            after.setenv('EMLIS_NATURAL_REPLY_API_KEY', 'synthetic-checkpoint-key-not-a-secret')

            changed = json.loads(frozen_state)
            changed['original']['memo_action'] += '別の記録。'
            with pytest.raises(AssertionError, match='prepared saved original changed'):
                _finish_saved_request(restored, after, changed)
            changed = json.loads(frozen_state)
            changed['source_ref']['emlis_observation_result_identity'] = 'different-observation'
            with pytest.raises(AssertionError, match='prepared saved source reference changed'):
                _finish_saved_request(restored, after, changed)
            assert not seen, 'source mismatch must stop before provider acquisition'
            result = _finish_saved_request(restored, after, json.loads(frozen_state))
            assert len(seen) == 1
            assert result['original'] == state['original']
            assert result['source_ref'] == state['source_ref']
            assert result['detail']['piece_text'] == fixed_body
            assert result['detail']['piece_text'] != state['original']['memo_action']
            assert result['source_unchanged'] and result['emlis_unchanged']
            assert result['quota_consumptions'] == 1
            assert json.dumps(state, ensure_ascii=False, sort_keys=True) == frozen_state
    finally:
        restored.proc.stdin.close()
        restored.proc.wait(timeout=10)


@pytest.mark.parametrize('tier', ['free', 'plus'])
@pytest.mark.parametrize('candidate,accepted', [
    ('authored', True), ('without-final-stop', True),
    ('changed-label', False), ('without-inner-stop', False),
])
def test_same_quoted_labels_and_final_stop_fit_essay_envelope(saved_piece_db, monkeypatch, consent, tier, candidate, accepted):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE
    from test_cmee_piece_request_saved_pipeline import _prepare_saved_request, _finish_saved_request

    original = [
        '校正用に『稿①』『稿②』と書いた。最後の記号はうれしさの印：🌙。藍色の「𠮷」は旧字の形で残した。',
        '手元のメモには café と café の異なる表記もある。記号を別の気持ちとして補わないでほしい。',
        '初日に持ち寄った案を最初から順番に読んだ。すぐに決めたいという気持ちはあったが、前に説明を読み違えたことがあり、今回は納得してから進めることにした。',
    ]
    expected = [*original[:-1], original[-1][:-1]]
    body = original.copy()
    if candidate in ('without-final-stop', 'changed-label'):
        body[-1] = expected[-1]
    if candidate == 'changed-label':
        body[1] = body[1].replace('café', 'café')
    if candidate == 'without-inner-stop':
        body[1] = body[1].replace('表記もある。記号', '表記もある記号')
    record = dict(id='typographic-labels-seven-stops',
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
        memo='\n'.join(original[:2]) + '\n\n' + original[-1], memo_action='ラベルを元の順に台紙に置いた。',
        category=['趣味'], emotions=['平穏'], emotion_details=[dict(type='平穏', strength='medium')])
    seen = _provider(monkeypatch, record['id'], body, realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    state = _prepare_saved_request(saved_piece_db, monkeypatch, record, tier=tier, receive_questions=False)
    consent(state['owner'])
    if not accepted:
        with pytest.raises(PieceContractError, match='PIECE_SOURCE_NOT_ELIGIBLE'):
            _finish_saved_request(saved_piece_db, monkeypatch, state)
    else:
        result = _finish_saved_request(saved_piece_db, monkeypatch, state)
        assert result['detail']['piece_text'] == '\n\n'.join(expected)
        assert result['source_unchanged'] and result['emlis_unchanged'] and result['quota_consumptions'] == 1
    assert len(seen) == 1


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo,action', [
    ('また海を見に行きたい。', '駅で切符を買った。'),
    *((memo, action) for memo in ('また海を見に行きたい！', '今夜は早く寝たい!', '明日の旅行が楽しみ！', '明日も頑張ろう！')
      for action in ('', '駅で切符を買った。')),
])
def test_stopped_thought_keeps_its_own_punctuation(saved_piece_db, monkeypatch, consent, tier, memo, action):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, action, None, True,
                               receive_questions=False, consent=consent)


@pytest.mark.parametrize('memo,action,draft', [
    ('また海を見に行きたい！', '海を見た。', None),
    ('明日の旅行が楽しみ？', '駅で切符を買った。', None),
    ('今夜は早く寝たい！', '', ['今夜は早く寝た！']),
    ('明日も頑張ろう！！', '', None),
    ('明日の旅行は雨なら！', '', None),
])
def test_stopped_thought_does_not_relax_eligibility(saved_piece_db, monkeypatch, consent, memo, action, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, 'free', memo, action, draft, False,
                               receive_questions=False, consent=consent)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo,action', [
    ('今夜は早く寝よう', '駅で切符を買った。'),
    ('今夜は早く寝よう。', '駅で切符を買った。'),
    ('明日も頑張ろう', '植物に水をあげた。'),
    ('明日はゆっくり休もう', '駅で切符を買った。'),
    ('今日は疲れた。明日はゆっくり休もう', '駅で切符を買った。'),
    ('今日は疲れた\n明日はゆっくり休もう', '駅で切符を買った。'),
    ('今日は仕事が終わった。\n今夜は早く寝よう', ''),
    ('今日はたくさん歩いた\n今夜は早く寝よう', '駅で切符を買った。'),
    ('今日も頑張った\n明日も頑張ろう', ''),
    ('肩が痛い。', '駅で切符を買った。'),
    ('体が軽い！', ''),
    ('まだ心配な気がする。', '駅で切符を買った。'),
    ('今朝は足が重い。明日も頑張ろう', '駅で切符を買った。'),
    ('今日は疲れた\n明日はゆっくり休もう。', '駅で切符を買った。'),
    ('今日は楽しかった\n明日も頑張ろう。', ''),
    ('友達と話した。気持ちが軽い', '駅で切符を買った。'),
    ('先輩と話しました\n今は少し安心', ''),
    ('昨日は友達と話した\n今は少し安心', '駅で切符を買った。'),
    ('友達と話した', '駅で切符を買った。'),
    ('また友達と話したい。', '駅で切符を買った。'),
    ('また友達と話したい', '駅で切符を買った。'),
    ('明日も友人と話したいな！', ''),
    ('今日は仕事で疲れた。もう動きたくないな', ''),
    ('もう一度家族と話したい！', '駅で切符を買った。'),
    ('今夜は上司と話したくないな！', '駅で切符を買った。'),
    ('友達と話して、少し安心した', '駅で切符を買った。'),
    ('友達と話して少しほっとした', '駅で切符を買った。'),
    ('友達と話して、少し安心した\n明日はゆっくり休みたい', '駅で切符を買った。'),
    ('先輩と話してほっとした\n今日は早く寝たい', ''),
    ('友達と話した\n明日も友達と話したいな', '駅で切符を買った。'),
])
def test_diary_plan_does_not_need_a_typed_stop(saved_piece_db, monkeypatch, consent, tier, memo, action):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, action, None, True,
                               receive_questions=False, consent=consent)


@pytest.mark.parametrize('memo,action,draft', [
    ('今日は疲れた\n明日はゆっくり休もう', '駅で切符を買った。', ['今日は疲れた', '明日はゆっくり休んだ']),
    ('今日は疲れた\n明日はゆっくり休もう', '駅で切符を買った。', ['明日はゆっくり休もう', '今日は疲れた']),
    ('明日は散歩しよう', '散歩した。', None),
    ('明日はゆっくり休もう', '公園で少し休んだ。', None),
    ('今日は疲れた\n今夜は早く寝よう', 'だから、駅で切符を買った。', None),
    ('今日は疲れた\n今夜は早く寝ようか', '', None),
    ('今日は疲れた\n今夜は早く寝ようと聞いた', '', None),
    ('母が言った。\n今夜は早く寝よう', '', None),
    ('今日は聞いた\n今夜は早く寝よう', '', None),
    ('もし疲れたら\n今夜は早く寝よう', '', None),
    ('資料を\n今夜は早く寝よう', '', None),
    ('今日は疲れた\n今夜は早く寝よう！！', '', None),
    ('肩が痛い。', '肩を冷やした。', None),
    ('体が軽い！', '', ['体が重い！']),
    ('まだ心配な気がする。', '駅で切符を買った。', ['まだ心配です。']),
    ('今朝は足が重い。明日も頑張ろう', '足を洗った。', None),
    ('今日は疲れた\n明日はゆっくり休もう。', '公園で休んだ。', None),
    ('今日は疲れた\n明日はゆっくり休もう。', '', ['今日は疲れた', '明日はゆっくり休んだ。']),
    ('友達と話した。気持ちが軽い', '友達に手紙を書いた。', None),
    ('友達と話した。気持ちが軽い', '', ['家族と話した。気持ちが軽い']),
    ('先生が家族と話した\n今は少し安心', '', None),
    ('今日は試験だと話した\nまだ心配', '', None),
    ('もし友達と話した\nまだ心配', '', None),
    ('誰と話した\nまだ心配', '', None),
    ('まだ心配な気がする？', '駅で切符を買った。', None),
    ('母の肩が痛い！', '駅で切符を買った。', None),
    ('友達と話して、少し安心した', '友達に手紙を書いた。', None),
    ('昨日は先生が友達と話して、少し安心した', '駅で切符を買った。', None),
    ('友人の田中さんと話して、少し安心した', '駅で切符を買った。', None),
    ('寂しいと話して、少し安心した', '駅で切符を買った。', None),
    ('また友達と話したい。', '友達に連絡した。', None),
    ('友達と話したいと聞いた', '駅で切符を買った。', None),
    ('明日も友人と話したいな！', '', ['明日も友人と話した！']),
    ('今夜は上司と話したくない。', '駅で切符を買った。', ['今夜は上司と話したい。']),
    ('友達と話して、少し安心した', '駅で切符を買った。', ['友達と話して、とても安心した']),
    ('友達と話して、少し安心したので', '駅で切符を買った。', None),
])
def test_diary_plan_preserves_actor_modality_and_independent_action(
        saved_piece_db, monkeypatch, memo, action, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, 'free', memo, action, draft, False,
                               receive_questions=False)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo', [
    '肩が痛い。ゆっくり休みたい。',
    '肩が痛い。\nゆっくり休みたい。',
    'ゆっくり休みたい。明日は早く帰ろう。',
    '今日は疲れた\nとても眠い\n明日は早く帰ろう',
    '今日は肩が痛い。気分が重い。今夜は早く寝よう。',
    'また友達と話したい。\nまだ少し不安な気がする。',
    '今日も眠い。\n今夜は早く寝よう。',
])
@pytest.mark.parametrize('action', ['', '駅で切符を買った。'])
def test_preserve_whole_diary_and_independent_action(saved_piece_db, monkeypatch, tier, memo, action):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, action, None, True,
                               receive_questions=False)


@pytest.mark.parametrize('memo,action,draft', [
    ('肩が痛い。ゆっくり休みたい。', '肩を冷やした。', None),
    ('肩が痛い。ゆっくり休みたい。', '公園で休んだ。', None),
    ('肩が痛い。ゆっくり休みたい。', '駅で切符を買った。', ['肩が痛い。ゆっくり休んだ。']),
    ('今日も眠い。\n今夜は早く寝よう。', '布団で寝た。', None),
    ('今日も眠い。\n今夜は早く寝よう。', '駅で切符を買った。', ['今夜は早く寝よう。', '今日も眠い。']),
    ('母の肩が痛い。ゆっくり休みたい。', '駅で切符を買った。', None),
    ('今日は疲れた\n母が言った\n明日は早く帰ろう', '', None),
    ('今日は疲れた\nとても眠い\n明日は早く帰ろう', '実家に帰った。', None),
    ('また友達と話したい。\nまだ少し不安な気がする。', '友達に連絡した。', None),
])
def test_preserve_whole_diary_rejects_missing_links_and_rewrites(saved_piece_db, monkeypatch, memo, action, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, 'premium', memo, action, draft, False,
                               receive_questions=False)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo', [
    '今日は疲れた\n明日ゆっくり休もう', '今日は眠い\nもう寝よう', '早く寝よう', '明日休もう',
    '今夜早く寝よう。', '今日は疲れた\n今夜は早く寝ようと思う', '肩が痛い。もう動きたくないな。',
    '今日は疲れた〜\n早く寝たい', '今日は疲れた･･･\n明日は休もう', '肩が痛い...\n明日は休もう',
    '今日は疲れた～\n早く寝たい', '今日は疲れた・・・\n明日は休もう', '今日は疲れた‥\n早く寝たい',
    '少し休もうかな', '明日は休もうと思ってる', 'もう動きたくないな', '今夜は寝たいな',
    '今夜、ゆっくり休もうと思っています。', 'もう寝たいな。', '今日は疲れた。\n明日、ゆっくり休もう。',
])
def test_spoken_plan_and_wish_keep_the_authored_words(saved_piece_db, monkeypatch, tier, memo):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, '駅で切符を買った。', None, True,
                               receive_questions=False)


@pytest.mark.parametrize('memo, action, draft', [
    ('今日は疲れた\n明日、ゆっくり休もう', '公園で休んだ。', None),
    ('今日は眠い\nもう寝よう', '布団で寝た。', None),
    ('今日は疲れた\n明日、ゆっくり休もうか', '駅で切符を買った。', None),
    ('今日は疲れた\n明日、休もうと聞いた', '駅で切符を買った。', None),
    ('肩が痛い。もう動きたくないな。', '駅で切符を買った。', ['肩が痛い。もう動きたいな。']),
    ('肩が痛い。もう動きたくないな。', '駅で切符を買った。', ['肩が痛い。もう動きたくない。']),
    ('仕事が終わった。少し疲れて...', '駅で切符を買った。', None),
    ('今日は眠いので...\n明日は休もう', '駅で切符を買った。', None),
    ('今日は疲れた〜\n早く寝たい', '駅で切符を買った。', ['今日は疲れた', '早く寝たい']),
    ('肩が痛い。もう寝たいな。', '布団で寝た。', None),
    ('少し休もうかな', '駅で切符を買った。', ['少し休もう']),
    ('少し休もうかな', '家で休んだ。', None),
    ('少し休もうかな？', '駅で切符を買った。', None),
])
def test_spoken_plan_does_not_change_or_lose_an_action(saved_piece_db, monkeypatch, memo, action, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, 'plus', memo, action, draft, False,
                               receive_questions=False)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo', [
    '今日は疲れたな\n早く寝たい', '今日は楽しかったなあ\nまた行きたい', '今日は眠いな〜\n早く寝たい',
    '今はうれしいな…\n明日は休もう', '肩が痛いな\n早く寝たい', '明日が楽しみだな\n早く寝たい',
    '今日は楽しくなかったな\n早く寝たい', '今日は疲れたなぁ\n早く寝たい', '仕事で疲れた\n明日は休もう',
    '今日も残業で疲れた。明日は早く帰ろう', '今日は、会議で少し疲れた\nもう寝よう',
    '今日は部活で疲れた\n明日も頑張ろう', '仕事でとても疲れた\n今夜は寝よう',
])
def test_diary_state_and_next_intention(saved_piece_db, monkeypatch, tier, memo):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, '駅で切符を買った。', None, True,
                               receive_questions=False)


@pytest.mark.parametrize('memo,action,draft', [
    ('仕事が不安な\n早く寝たい', '駅で切符を買った。', None),
    ('今日は疲れたな気がする\n明日は休もう', '駅で切符を買った。', None),
    ('肩が痛いな\n早く寝たい', '肩を冷やした。', None),
    ('仕事で疲れた\n明日は休もう', '仕事を終えた。', None),
    ('仕事で疲れた\n明日は休もう', '公園で休んだ。', None),
    ('何で疲れた\n明日は休もう', '駅で切符を買った。', None),
    ('今日も残業で疲れて\n明日は早く帰ろう', '駅で切符を買った。', None),
    ('今日は疲れたな\n早く寝たい', '駅で切符を買った。', ['今日は疲れた', '早く寝たい']),
    ('今日は楽しくなかったな\n早く寝たい', '駅で切符を買った。', ['今日は楽しかったな', '早く寝たい']),
    ('仕事で疲れた\n明日は休もう', '駅で切符を買った。', ['仕事で疲れた', '明日は休んだ']),
])
def test_diary_state_cannot_hide_an_action_or_rewrite(saved_piece_db, monkeypatch, memo, action, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, 'plus', memo, action, draft, False,
                               receive_questions=False)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo, expected', [
    ('今日はよく眠れた\n気持ちが軽い\n散歩した\nまた行きたい',
     '今日はよく眠れた。気持ちが軽い\n\n散歩した。また行きたい'),
    ('今日は仕事で疲れた\r\n足が痛い\r\n早く寝たい\r\n明日はゆっくり休もう',
     '今日は仕事で疲れた。足が痛い\n\n早く寝たい。明日はゆっくり休もう'),
    ('朝は公園を歩いた。\n花を見た\n今日は楽しかったな…\n少し疲れた。\n早く寝たい',
     '朝は公園を歩いた。花を見た\n\n今日は楽しかったな…　少し疲れた。\n\n早く寝たい'),
    ('昨日はよく眠れた\n体が軽い\n部屋を掃除した\n散歩した\n今は眠い\n今夜は早く寝よう。',
     '昨日はよく眠れた。体が軽い\n\n部屋を掃除した。散歩した\n\n今は眠い。今夜は早く寝よう。'),
    ('夕方は買い物に出かけた\n商店街の花屋を見つけた\n寄り道をした\n気持ちが軽くなった',
     '夕方は買い物に出かけた。商店街の花屋を見つけた\n\n寄り道をした。気持ちが軽くなった'),
])
def test_complete_diary_lines_fit_without_deleting_words(saved_piece_db, monkeypatch, tier, memo, expected):
    monkeypatch.setattr('piece_model_source.application_piece_model_source',
                        lambda: pytest.fail('No generation required for complete diary lines'))
    record = dict(id='complete-diary',
        created_at=saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
        memo=memo, memo_action='', category=['生活'], emotions=['平穏'],
        emotion_details=[dict(type='平穏', strength='medium')])
    prepared = _prepare_saved_request(saved_piece_db, monkeypatch, record, tier=tier, receive_questions=False)
    result = _finish_saved_request(saved_piece_db, monkeypatch, prepared, expected_piece_author_calls=0)
    assert result['detail']['piece_text'] == expected
    assert result['source_unchanged'] and result['emlis_unchanged']
    assert result['quota_consumptions'] == 1


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo,action,draft', [
    ('今日は仕事で疲れたから、\n早く寝たい', '', None),
    ('今日は仕事で疲れたから、\n早く寝たい', '', ['今日は仕事で疲れたから、\n早く寝たい', '早く寝たい']),
    ('今日は楽しかった\r\nまた行きたいなあ', '', ['今日は楽しかった\r\nまた行きたいなあ', 'また行きたいなあ']),
    ('少し眠いので、\n早く寝たい', '', ['少し眠いので', '早く寝たい。']),
    ('明日が楽しみだけど\n少し不安', '', ['明日が楽しみだけど、', '少し不安']),
    ('今日は楽しかった\nまた行きたいなあ', '', None),
    ('今日は楽しかった\nまた行きたいなあ', '', ['今日は楽しかった。また行きたいなあ。', '今日楽しかった。また行きたいなあ。']),
    ('肩が痛いので\n横になりたい', '駅で切符を買った。', None),
    ('疲れたから\n早く寝よう', '', None),
    ('疲れたので、\n明日休もう', '駅で切符を買った。', None),
    ('まだ不安だから、\nもう一度話したい', '', None),
    ('ゆっくり休みたいけど、\n明日が心配', '', None),
    ('今日は楽しかった！\nまた行きたいなぁ', '', None),
    ('今日も疲れた。\n早く寝たいな〜', '', None),
    ('今日は疲れたな。\nもう動きたくないなあ。', '', None),
])
def test_written_cause_contrast_and_soft_wish(saved_piece_db, monkeypatch, tier, memo, action, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, action, draft, True,
                               receive_questions=False)


@pytest.mark.parametrize('memo,action,draft', [
    ('今日は仕事で疲れたから、\n早く寝たい', '', ['今日は仕事で疲れたけど、', '早く寝たい']),
    ('今日は仕事で疲れたから、\n早く寝たい', '', ['今日は仕事で疲れたから、', '早く寝た']),
    ('少し眠いので、\n早く寝たい', '布団で寝た。', None),
    ('肩が痛いので\n横になりたい', '肩を冷やした。', None),
    ('疲れたので、\n明日休もう', '公園で休んだ。', None),
    ('まだ不安だから、\nもう一度話したい', '', ['まだ不安だ。', 'もう一度話したい']),
    ('今日は楽しかった\nまた行きたいなあ', '', ['今日は楽しかった', 'また行きたい']),
    ('今日は楽しかった\nまた行きたいなあ', '', ['今日は楽しかった。また行きたいなあ。', '今日楽しくなかった。また行きたいなあ。']),
    ('今日は楽しかった\nまた行きたいなあ', '', ['今日楽しかった。また行きたいなあ。', '今日楽しかった。また行きたいなあ。']),
    ('今日は楽しかった\nまた行きたいなあ', '', ['今日は楽しかった。また行きたいなあ。', '今日楽しかった。また行った。']),
    ('今日は楽しかった\nまた行きたいなあ', '駅で切符を買った。', ['今日は楽しかった。また行きたいなあ。', '今日楽しかった。また行きたいなあ。']),
    ('今日も楽しかった\nまた行きたいなあ', '', ['今日も楽しかった。また行きたいなあ。', '今日楽しかった。また行きたいなあ。']),
    ('私は楽しかった\nまた行きたいなあ', '', ['私は楽しかった。また行きたいなあ。', '私楽しかった。また行きたいなあ。']),
    ('もう動きたくないなぁ。', '駅で切符を買った。', ['もう動きたいなぁ。']),
    ('もし疲れたから\nもう寝よう', '', None),
    ('明日が楽しみだけど\n資料を', '', None),
    ('母が言ったから\n早く寝よう', '', None),
    ('今日は眠いので\n疲れたから\n早く寝よう', '', None),
    ('今日は疲れたから\nもう寝ようか', '', None),
])
def test_diary_links_cannot_change_the_account(saved_piece_db, monkeypatch, memo, action, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, 'plus', memo, action, draft, False,
                               receive_questions=False)


@pytest.mark.parametrize('tier,memo,action,draft', [
    ('free', '明日は少し休めるといいな。', '', None),
    ('plus', '今日は早く寝られるといいな。', '', None),
    ('premium', '今度はうまく話せるといいな。', '', None),
    ('free', '明日はゆっくりできるといいな。', '', None),
    ('plus', '明日は少し休めるといいなぁ', '駅で切符を買った。', ['明日は少し休めるといいなぁ。']),
    ('premium', '今日は少し食べられるといいな。', '駅で切符を買った。', None),
    ('free', '疲れたから、今日はもう寝よう。', '', ['疲れたから今日はもう寝よう。']),
    ('plus', 'まだ眠いけど、今日は早く起きよう。', '', None),
    ('premium', '今は疲れたから明日は休もうかな。', '', ['今は疲れたから、明日は休もうかな。']),
    ('free', '今日は疲れたから早く寝よう！', '', None),
    ('plus', '頭が痛いから、今夜は早く寝よう', '駅で切符を買った。', None),
    ('premium', '少し不安だから、もう一度確認しよう。', '', None),
])
def test_single_line_hope_and_linked_plan_reread(saved_piece_db, monkeypatch, tier, memo, action, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, action, draft, True,
                               receive_questions=False)


@pytest.mark.parametrize('memo,action,draft', [
    ('明日は少し休めるといいな。', '', ['明日は少し休もう。']),
    ('今日は早く寝られるといいな。', '', ['今日は早く寝られた。']),
    ('今度はうまく話せるといいな。', '', ['今度はうまく話せないといいな。']),
    ('明日は少し休めるといいなぁ', '駅で切符を買った。', ['明日は少し休めるといいな']),
    ('明日は少し休めるといいな。', '公園で休んだ。', None),
    ('今日は少し食べられるといいな。', 'ご飯を食べた。', None),
    ('明日は早く寝られるといいな？', '', None),
    ('明日は少し休めるといいなと聞いた。', '', ['明日は少し休めるといいな。']),
    ('明日は少し休めるといいなら。', '', None),
    ('疲れたから、今日はもう寝よう。', '', ['疲れたけど、今日はもう寝よう。']),
    ('今は疲れたから明日は休もうかな。', '', ['今は疲れたから明日は休もう。']),
    ('今日は疲れたから早く寝よう！', '', ['今日は疲れたから早く寝た！']),
    ('疲れたから、今日はもう寝よう。', '布団で寝た。', None),
    ('頭が痛いから、今夜は早く寝よう', '頭を冷やした。', None),
    ('母が言ったから、今日は早く寝よう。', '', None),
    ('もし疲れたから、今日は早く寝よう。', '', None),
    ('今日は疲れたから、早く寝ようか。', '', None),
])
def test_single_line_hope_and_linked_plan_scope(saved_piece_db, monkeypatch, memo, action, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, 'plus', memo, action, draft, False,
                               receive_questions=False)


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo,draft', [
    ('今日は少しだけ自分に優しくできた気がする。', None),
    ('最近、疲れが取れない気がする。', None),
    ('少しだけ自分のために休んだ気がする。', None),
    ('最近忙しくて何もできていない気がする。', None),
    ('このところ、何をやってもうまくいかない気がする。', None),
    ('何を見ても心が動かない気がする。', None),
    ('最近、何を選んでも納得できない気がする。', None),
    ('このごろ、何もできていない気がする。', None),
    ('昨日は友達とテニスをした\n久しぶりに声を出して笑った', None),
    ('来週も一緒に歩けるといいな。', None),
    ('仕事で困った時に自分から相談できるようになりたい。', None),
    ('早起きできた日は気持ちに余裕がある気がする。', None),
    ('またいつかみんなで集まれたらいいな。', None),
    ('明日も仕事だと思うと気が重い。', None),
    ('自分で決めることが苦手だ\n少しずつ自分の考えも言えるようになりたい', None),
    ('駅前の通りで寄り道をした\n夕焼けがきれいだった', None),
    ('楽しみにしていた旅行が雨で中止になった。少し残念だったけど、また計画を立てようと思う', None),
    ('今日は久しぶりに友達とゆっくり話せた\nとても嬉しかった',
     ['今日は久しぶりに友達とゆっくり話せた。', 'とても嬉しかった。']),
    ('仕事が終わって家に帰ったら、急に疲れが出た。今日は早めに寝たい', None),
    ('今日は天気がよかったので、近所の川沿いを歩いた\n帰りに小さな花屋を見つけた\n今度はゆっくり見てみたい', None),
    ('しばらく連絡を取っていなかった友達に会った。仕事のことを相談してみた。思っていたより気持ちが楽になった', None),
    ('今日は不安だった。明日はゆっくり休めるといいな', None),
    ('連休中はずっと本を読んでいた。夢中になって読み進めるうちに、気づいたらもう夜だった。'
     'いつも途中で眠ってしまうのに、最後の一行まで読めた。久しぶりに自分のための時間ができた気がした', None),
])
def test_keep_complete_diary_prose_and_its_tentative_endings(saved_piece_db, monkeypatch, tier, memo, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, '', draft, True,
                               receive_questions=False)


@pytest.mark.parametrize('memo,action,draft', [
    ('今日は少しだけ自分に優しくできた気がする。', '', ['今日は少しだけ自分に優しくできた。']),
    ('今日は聞いた\n今夜は早く寝ようと思う', '', None),
    ('昨日は友達とテニスをした\n久しぶりに声を出して笑った', '', ['昨日はテニスをした', '久しぶりに声を出して笑った']),
    ('来週も一緒に歩けるといいな。', '', ['来週も一緒に歩こう。']),
    ('来週も一緒に歩けるといいな。', '歩いた。', None),
    ('仕事で困った時に自分から相談できるようになりたい。', '', ['仕事で困った時に自分から相談した。']),
    ('今日はひとりで過ごすのが好きだ気がする。', '', None),
    ('最近、疲れが取れない気がする。', '', ['最近、疲れが取れた気がする。']),
    ('このところ、何をしたらいいのか分からない気がする。', '', None),
    ('このところ、何をやってもそれが気になって眠れない気がする。', '', None),
    ('このところ、何をしても。', '', None),
    ('この頃のことを思い出せない気がする。', '', None),
    ('このところ、母が何をしても疲れが取れない気がする。', '', None),
    ('このところ、何をやってもうまくいかない気がする。', '', ['最近は何をやってもうまくいかない。']),
    ('またいつかみんなで集まれたらいいな。', '', ['またいつかみんなで集まるつもり。']),
    ('明日も仕事だと思うと気が重い。', '', ['明日も仕事だと思うと気が軽い。']),
    ('今日は自分の意見を伝えられたら。', '', None),
    ('今日は自分の意見を伝えられたらいいなと聞いた。', '', ['今日は自分の意見を伝えられたらいいな。']),
    ('思い切って話した\n先生が手伝おうと思う', '', None),
    ('今日は久しぶりに友達とゆっくり話せた\nとても嬉しかった', '', ['今日は久しぶりに友達と話せた', 'とても嬉しかった']),
    ('仕事が終わって家に帰ったら、急に疲れが出た。今日は早めに寝たい', '', ['家に帰ったので疲れが出た。今日は早めに寝たい']),
    ('今日は不安だった。明日はゆっくり休めるといいな', '', ['今日は不安だった。明日はゆっくり休もう。']),
    ('今日は久しぶりに友達とゆっくり話せた\nとても嬉しかった', '友達に連絡した。', None),
    ('今日は久しぶりに何ができた気がする。', '', None),
    ('今日は母が久しぶりに散歩できた気がする。', '', None),
    ('今日は少しだけ自分に優しくできた気がするから。', '', None),
    ('仕事が終わって家に帰ったら、急に疲れが出た。明日は資料を', '', None),
    ('もし家に帰ったら、急に疲れが出た。今日は早めに寝たい', '', None),
    ('家に帰ったら、母が言った。今日は早めに寝たい', '', None),
    ('帰りに小さな花屋を見つけた\nそれを見たい', '', None),
    ('誰がどこで花屋を見つけた\nまた行きたい', '', None),
    ('友人の山田さんにやっと会えた\nとても嬉しかった', '', None),
    ('今日はを見た\n嬉しかった', '', None),
])
def test_complete_diary_prose_does_not_infer_or_drop_words(saved_piece_db, monkeypatch, memo, action, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, 'plus', memo, action, draft, False,
                               receive_questions=False)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo, action', [
    ('頭がずっとぼーっとしてる。', ''),
    ('朝からずっとそわそわしてる。', ''),
    ('帰りのバスで少しウトウトしてる。', ''),
    ('何をしても空回りしてる気がする。', ''),
    ('もう少しだけ頑張ってみよう。', ''),
    ('明日の発表がうまくいくか心配。', ''),
    ('準備してきたことをきちんと話せるか不安。', ''),
    ('明日の発表が気になって眠れない。もう少し練習しようかな', ''),
    ('頑張りたい気持ちはある。でも今日はもう休みたい', ''),
    ('誰にも会いたくない日もある。今日は一人でいたい', ''),
    ('最近なんだか落ち着かない。深呼吸したら少し楽になった', ''),
    ('美味しいものでも食べて、早く寝よう。', ''),
    ('今日は大変だったなぁ。明日こそ早く帰ろう。', ''),
    ('久しぶりにゆっくりできた気がする。', ''),
    ('仕事帰りに久しぶりに空を見上げた。雲の間から夕日が見えた。明日も少し歩いてみようと思う', ''),
    ('もっと上手に話せたらいいな。', '家で練習した。'),
    ('みんなと話せるようになりたい。', 'カフェで休憩した。'),
    ('明日のことを考えると不安になる。', 'お風呂に入った。'),
    ('思ったより早く終わってほっとした', '帰りにパンを買った'),
    ('うまく断れた気がする。', 'お茶を飲んだ。'),
    ('のんびりしたい。', '家で音楽を聴いた。'),
    ('明日の朝は早く起きたい', '目覚ましをセットした'),
    ('今日はつらい', '帰った'),
    ('とても悲しかった', 'たくさん泣いた'),
    ('疲れたから休みたいと思った', '寝た'),
    ('思ってたより楽しかった', 'しばらく歩いた'),
])
def test_spoken_diary_predicates_reread_verbatim(saved_piece_db, monkeypatch, tier, memo, action):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, action, None, True,
                               receive_questions=False)


@pytest.mark.parametrize('memo, action, draft', [
    ('母がもう少しだけ頑張ってみよう。', '', None),
    ('何をしても。', '', None),
    ('頑張りたい気持ちはある。でも今日はもう休みたい', '', ['今日はもう休みたい']),
    ('誰にも会いたくない日もある。今日は一人でいたい', '', ['誰にも会いたくない。今日は一人でいたい']),
    ('明日の発表が気になって眠れない。もう少し練習しようかな', '', ['明日の発表が気になって眠れない。もう少し練習しよう。']),
    ('最近なんだか落ち着かない。深呼吸したら少し楽になった', '', ['最近なんだか落ち着かない。深呼吸したから楽になった']),
    ('もう少しだけ頑張ってみよう。', '', ['もう少しだけ頑張ってみた。']),
    ('何をしても空回りしてる気がする。', '', ['何をしても空回りしてる。']),
    ('もっと上手に話せたらいいな。', '家で練習した。', ['もっと上手に話せた。']),
    ('もっと上手に話せたらいいな。', '友達と話した。', None),
    ('なんだか少し疲れてる。', 'それを捨てた。', None),
    ('明日の朝は早く起きたい', '目覚ましをセットした', ['明日の朝は早く起きた']),
    ('明日の朝は早く起きたい', '明日の目覚ましをセットした', None),
    ('今日はつらい', 'だから帰った', None),
    ('今日はつらい', '寝だ', None),
    ('今日はつらい', '何かをセットした', None),
    ('もっと上手に話せたらいいな。', '先生に言われた', None),
    ('もっと上手に話せたらいいな。', '友達が帰った', None),
    ('来月は帰りたい', '帰った', None),
])
def test_spoken_diary_predicates_reject_missing_context_and_rewrites(
        saved_piece_db, monkeypatch, memo, action, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, 'plus', memo, action, draft, False,
                               receive_questions=False)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo, action', [
    ('今日は久しぶりに母と電話で話した。声を聞いたら安心した', ''),
    ('朝から雨だった。でも散歩に出かけてよかった', ''),
    ('思っていたよりうまく話せた気がする。', '発表が終わったあと友達に電話した。'),
    ('電車で席を譲った。帰り道にありがとうと言われて嬉しかった', ''),
    ('たまには自分の気持ちを優先してもいいのかな。', ''),
    ('目が覚めたらもう昼だった\nよく寝た\n今日は好きな音楽を聴きたい', ''),
])
def test_spoken_diary_context_and_open_endings(saved_piece_db, monkeypatch, tier, memo, action):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, action, None, True,
                               receive_questions=False)


@pytest.mark.parametrize('memo, action, draft', [
    ('もし目が覚めたらもう昼だった\nよく寝た\n今日は好きな音楽を聴きたい', '', None),
    ('昨日は早く寝た。誰にありがとうと言われて嬉しかった', '', None),
    ('電車で席を譲った。帰り道にありがとうと言われて母が嬉しかった', '', None),
    ('電車で席を譲った。帰り道にありがとうと言われて嬉しかった', '', ['電車で席を譲った。ありがとうと言って嬉しかった']),
    ('今日は久しぶりに母と電話で話した。声を聞いたら', '', None),
    ('朝から雨だった。でもそれを使ってよかった', '', None),
    ('思っていたよりうまく話せた気がする。', '発表が終わったあと友達と話した。', None),
    ('たまには自分の気持ちを優先してもいいのかな？', '', None),
    ('たまには自分の気持ちを優先してもいいのかな。', '', ['たまには自分の気持ちを優先してもいい。']),
])
def test_spoken_diary_context_requires_complete_source_and_exact_roles(
        saved_piece_db, monkeypatch, memo, action, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, 'premium', memo, action, draft, False,
                               receive_questions=False)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo', [
    '書きかけの手紙を読み直した。やっぱり直接会って伝えたい',
    '朝からずっと落ち着かなかったけど、今は少し平気。',
    '気を遣いすぎたかも。もう少し気楽に話せたらいいな',
    '今はまだ何をしたいのか分からない',
    '気づいたらもうこんな時間。夢中で絵を描いてた',
    '静かな部屋で紅茶を飲むのが好き。',
    '頑張っても結果が出ないとやっぱり悔しい。明日また考えよう',
])
def test_personal_diary_retains_embedded_doubt_and_intent(saved_piece_db, monkeypatch, memo, tier):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, '', None, True,
                               receive_questions=False)


@pytest.mark.parametrize('memo, draft', [
    ('書きかけの手紙を読み直した。やっぱり直接会って伝えたい', ['書きかけの手紙を読み直した。直接会って伝えた']),
    ('書きかけの手紙を読み直した。友達が会って伝えたい', None),
    ('朝からずっと落ち着かなかったけど、今は。', None),
    ('気を遣いすぎたかも。もう少し気楽に話せたらいいな', ['気を遣いすぎた。もう少し気楽に話せたらいいな']),
    ('今はまだ何をしたいのか分からない', ['今は何もしたくない']),
    ('今はまだ何をしたいのか分からない？', ['今はまだ何をしたいのか分からない']),
    ('今はまだ何をしたいのか', None),
    ('気づいたらこんな時間。夢中で絵を', None),
    ('静かな部屋でそれを飲むのが好き。', None),
    ('静かな部屋で紅茶を飲むのが好き。', ['紅茶を飲むのが好き。']),
    ('頑張っても結果が出ないとやっぱり悔しい。明日また考えよう', ['頑張っても結果が出ない。明日また考えよう']),
])
def test_personal_diary_stops_at_changed_voice_or_lost_words(saved_piece_db, monkeypatch, consent, memo, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, 'free', memo, '', draft, False,
                               receive_questions=False, consent=consent)


@pytest.mark.parametrize('words', ['朝からずっと落ち着かなかったけど、今は', '今はまだ何をしたいのか分からない？'])
def test_uncertainty_requires_a_complete_assertion(words):
    # A literal fragment or an unchanged question can have its own Piece.
    # Neither supplies evidence for a completed reflective statement.
    from piece_v2_generation import _diary_predicate
    assert _diary_predicate(words, standalone=True) is None


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo, action', [
    ('桜が咲いていた。春になったんだなあ', ''),
    ('今度こそ続けられそうな気がする。', '朝のうちに日記を書いた。'),
])
def test_spoken_reflection_keeps_personal_tense_and_uncertainty(saved_piece_db, monkeypatch, tier, memo, action):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, action, None, True,
                               receive_questions=False)


@pytest.mark.parametrize('memo, action, draft', [
    ('桜が咲いていた。春になったんだなあ', '', ['桜が咲いていた。春になった']),
    ('桜が咲いていた。春になったんだと聞いた', '', ['桜が咲いていた。春になったんだなあ']),
    ('今度こそ続けられそうな気がする。', '朝のうちに日記を書いた。', ['今度こそ続けられる。']),
    ('今度こそ続けられそうな気がする。', '結局、続けられなかった。', None),
])
def test_spoken_reflection_rejects_lost_conditions(saved_piece_db, monkeypatch, memo, action, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, 'plus', memo, action, draft, False,
                               receive_questions=False)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo', [
    'たまには寄り道するのもいいな。',
    '寝る前に読みたかった小説を開いた。続きが気になる',
    'よく頑張ったと思う。今夜はゆっくり休もう',
])
def test_diary_wishes_and_unfinished_business_remain_reflections(saved_piece_db, monkeypatch, tier, memo):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, '', None, True,
                               receive_questions=False)


@pytest.mark.parametrize('memo, draft', [
    ('たまには寄り道するのもいいな。', ['たまには寄り道する。']),
    ('寝る前に読みたかった小説を開いた。続きが気になる', ['続きが気になる']),
    ('寝る前に読みたかった小説を開いた。誰が気になる', None),
    ('よく頑張ったと思う。今夜はゆっくり休もう', ['よく頑張った。今夜はゆっくり休もう']),
    ('よく頑張ったと思う。今夜はゆっくり休もう', ['よく頑張ったと思う。今夜はゆっくり休んだ']),
])
def test_diary_reflections_cannot_become_actions(saved_piece_db, monkeypatch, memo, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, 'premium', memo, '', draft, False,
                               receive_questions=False)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo, action', [
    ('焦ってばかりな自分が嫌になる。', ''),
    ('やっぱり運動するのは気持ちいいね。', ''),
    ('なんだかひとりになりたい気分。', ''),
    ('これからどうしよう。', '散歩した。'),
    ('一日中何もする気になれなかった', '何もしなかった'),
])
def test_spoken_feeling_and_prospective_doubt_are_retained(saved_piece_db, monkeypatch, tier, memo, action):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, action, None, True,
                               receive_questions=False)


@pytest.mark.parametrize('memo, action, draft', [
    ('焦ってばかりな自分が嫌になる。', '', ['自分が嫌になる。']),
    ('やっぱり運動するのは気持ちいいね。', '', ['運動したら気持ちよかった。']),
    ('なんだかひとりになりたい気分。', '', ['ひとりになった。']),
    ('これからどうしよう。', '散歩した。', ['これから散歩しよう。']),
    ('これからそれをどうしよう。', '散歩した。', None),
    ('これからどうしようと姉が言った。', '散歩した。', None),
    ('このままでいいのかな。', '久しぶりに日記を書いた。', ['日記を書き続けていいのかな。']),
    ('一日中何もする気になれなかった', '何もしなかった', ['一日中何もしなかった']),
    ('一日中何もする気になれなかった', '何もしなかったと聞いた。', None),
])
def test_spoken_feeling_and_prospective_doubt_require_the_original_context(
        saved_piece_db, monkeypatch, memo, action, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, 'plus', memo, action, draft, False,
                               receive_questions=False)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo, action', [
    ('あの日の光景がいつまでも頭から離れない。', ''),
    ('このままで大丈夫なのかな。', '昨日は帰ってすぐに寝た。'),
    ('このままでいいのか心配です。', '自宅まで歩いた。'),
    ('帰り道、あの時の声を思い出した。', ''),
    ('このままで本当にいいのかな。', '公園で本を読んだ。'),
    ('あの時のことがまだ頭から離れない。', ''),
    ('あの日のことが今も忘れられない。', ''),
    ('何年経ってもあの頃のことを思い出す。', ''),
    ('あのときのことを考えると今でも胸が痛い。', ''),
    ('あの時の言葉が今も頭から離れない。', ''),
    ('あの時のことを思い出して悲しくなった。', ''),
    ('あの時もっと話を聞けばよかったな。', ''),
    ('あの時のことが頭をよぎった。', '久しぶりに海を見に行った'),
    ('このままでいいのかな。', '久しぶりに日記を書いた。'),
    ('今のままでいいのかな。', '駅まで歩いた。'),
    ('このままでいいんだろうか。', '考えたことを紙に書いた。'),
    ('先輩に大丈夫だと言われたけど、まだ不安が残ってる。', ''),
    ('先生に「大丈夫」と言われたけど、まだ不安。', ''),
    ('先輩に大丈夫だと言われたけど、まだ不安が残ってる。', '家で日記を書いた。'),
])
def test_personal_recollection_preserves_unspecified_context_and_speaker(
        saved_piece_db, monkeypatch, tier, memo, action):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, action, None, True,
                               receive_questions=False)


@pytest.mark.parametrize('memo, action, draft', [
    ('あの日の光景がいつまでも頭から離れない。', '', ['あの日の光景が頭から離れない。']),
    ('このままで大丈夫なのかな。', '昨日は帰ってすぐに寝た。', ['昨日は帰って寝ても大丈夫なのかな。']),
    ('このままで本当にいいのかな。', '公園で本を読んだ。', ['本を読んでいて本当にいいのかな。']),
    ('このままで大丈夫なのかな。', '昨日は帰ってから妹が寝た。', None),
    ('あの時のことがまだ頭から離れない。', '', ['昨日のことがまだ頭から離れない。']),
    ('あの時のことがまだ頭から離れない。', '', ['あの時のことが頭から離れない。']),
    ('あの時のことがまだ頭から離れない。', 'あの時のことをノートに書いた。', None),
    ('あの時のことがまだ頭から離れない。', 'そのことを友人に話した。', None),
    ('あの時のことがまだ頭から離れないと姉が言った。', '', None),
    ('あの時のことがまだ頭から', '', None),
    ('あの時にそれをした。', '', None),
    ('あの人のことをまだ忘れられない。', '', None),
    ('あの時もっと話を聞けばよかったな。', '', ['あの時もっと話を聞いてよかったな。']),
    ('このままでいいのかな。', 'このまま続けると決めた。', None),
    ('このままでいいのかな。', 'それを書いた。', None),
    ('このままでいいのかな。', 'やっぱりやめた。', None),
    ('そのままでいいのかな。', '久しぶりに日記を書いた。', None),
    ('これでいいのかな。', '久しぶりに日記を書いた。', None),
    ('このままでいいのかなと姉が言っていた。', '', None),
    ('このままでいいのかな。', '久しぶりに日記を書いた。', ['このままでいい。']),
    ('先輩に大丈夫だと言われたけど、まだ不安が残ってる。', '', ['先輩に大丈夫だと言ったけど、まだ不安が残ってる。']),
    ('先輩に大丈夫だと言われたけど、まだ不安が残ってる。', '', ['大丈夫だと言われたけど、まだ不安が残ってる。']),
    ('先輩に大丈夫だと言われたけど、まだ不安が残ってる。', '先輩に連絡した。', None),
    ('先輩に大丈夫だと言われたけど、まだ不安が残ってる。', 'やっぱり安心した。', None),
    ('妹は先輩に大丈夫だと言われたけど、まだ不安が残ってる。', '', None),
    ('先輩に大丈夫だと言われたけど、妹はまだ不安が残ってる。', '', None),
    ('先輩が大丈夫だと言われたけど、まだ不安が残ってる。', '', None),
    ('先輩に大丈夫だと言ったけど、まだ不安が残ってる。', '', None),
    ('先輩の加藤さんに大丈夫だと言われて安心した。', '', None),
])
def test_personal_recollection_cannot_assign_a_reference_or_replace_a_voice(
        saved_piece_db, monkeypatch, memo, action, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, 'plus', memo, action, draft, False,
                               receive_questions=False)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo, action', [
    ('発表会の日のことを今でもよく思い出す。', ''),
    ('あの時のことがふと頭に浮かぶ。', ''),
    ('この先どうしたいんだろう。', ''),
    ('いったん一人で考えたい気分。', ''),
    ('こんなにゆっくり眠れたのはいつ以来だろう。', ''),
    ('同僚に無理しなくていいと言われたけど、まだ気になる。', ''),
    ('やっとゆっくり休めそう。', '明日の予定を確認した。'),
    ('このままでよかったのかな。', '夕食の後に近所を散歩した。'),
])
def test_reflective_diary_keeps_memory_intention_and_open_questions(
        saved_piece_db, monkeypatch, tier, memo, action):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, action, None, True,
                               receive_questions=False)


@pytest.mark.parametrize('memo, action, draft', [
    ('発表会の日のことを今でもよく思い出す。', '', ['先週の発表会の日のことを今でもよく思い出す。']),
    ('あの時のことがふと頭に浮かぶ。', '', ['あの時のことが頭に浮かぶ。']),
    ('この先どうしたいんだろう。', '', ['この先どうするか決めた。']),
    ('この先どうしたいんだろうと母が言った。', '', None),
    ('この先どうしたいんだろう。', '結局仕事を辞めた。', None),
    ('この先どうしたいんだろう。', '進学を決めた。', None),
    ('このままでよかったのかな。', '公園で本を読んだ。やっぱり仕事を辞めた。', None),
    ('いったん一人で何したい気分。', '', None),
    ('こんなにゆっくり何食べたのはいつ以来だろう。', '', None),
    ('いったん一人で考えたい気分。', '', ['いったん一人で考えた。']),
    ('いったん一人で考えたい気分。', '一人で考えた。', None),
    ('こんなにゆっくり眠れたのはいつ以来だろう。', '', ['こんなにゆっくり眠れたのは先月以来だ。']),
    ('同僚に無理しなくていいと言われたけど、まだ気になる。', '', ['同僚に無理しなくていいと言ったけど、まだ気になる。']),
    ('同僚に無理しなくていいと言われたけど、まだ気になる。', '', ['同僚に無理しなくていいと言われた。']),
    ('同僚に無理しなくていいと言われたけど、上司はまだ気になる。', '', None),
    ('やっとゆっくり休めそう。', '明日の予定を確認した。', ['やっとゆっくり休めた。']),
    ('やっとゆっくり休めそう。', '結局休めなかった。', None),
    ('このままでよかったのかな。', '夕食の後に近所を散歩した。', ['夕食の後に近所を散歩してよかったのかな。']),
])
def test_reflective_diary_rejects_a_new_speaker_answer_or_event(
        saved_piece_db, monkeypatch, memo, action, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, 'plus', memo, action, draft, False,
                               receive_questions=False)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo', [
    'ひとりでいる時間も大事だと思う。',
    '夜になると色々考えちゃう。',
    'もっと上手く伝えたかったなあ。',
    '忙しい日が続いてる。少し休んだほうがいいのかな。',
    '雨の音を聞いていると落ち着く。',
    'ちょっとずつだけど、前に進んでると思う。',
    '久しぶりに朝から体が軽い。',
    '仕事が終わった。もうくたくた…',
])
def test_written_diary_predicate_keeps_the_whole_qualification(
        saved_piece_db, monkeypatch, tier, memo):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, '', None, True,
                               receive_questions=False)


@pytest.mark.parametrize('memo, action, draft', [
    ('ひとりでいる時間も大事だと思う。', '', ['ひとりでいる時間だけが大事だ。']),
    ('夜になると色々考えちゃう。', '', ['夜になると色々考えちゃった。']),
    ('もっと上手く伝えたかったなあ。', '', ['もっと上手く伝えたいなあ。']),
    ('忙しい日が続いてる。少し休んだほうがいいのかな。', '', ['忙しい日が続いてる。少し休む。']),
    ('雨の音を聞いていると落ち着く。', '', ['音を聞いていると落ち着く。']),
    ('ちょっとずつだけど、前に進んでると思う。', '', ['前に進んでる。']),
    ('久しぶりに朝から体が軽い。', '', ['朝から体が軽い。']),
    ('仕事が終わった。もうくたくた…', '', ['仕事が終わった。']),
    ('姉が夜になると色々考えちゃう。', '', None),
    ('疲れたらそれを食べちゃう。', '', None),
    ('もっと上手く伝えたかったなあ。', '手紙で伝えた。', None),
    ('少し休んだほうがいいのかな？', '', None),
])
def test_written_diary_predicate_cannot_change_or_complete_the_writers_words(
        saved_piece_db, monkeypatch, memo, action, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, 'premium', memo, action, draft, False,
                               receive_questions=False)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo, action', [
    ('雨の音が心地いい。今日はのんびり過ごしたい。', ''),
    ('もう少しだけ頑張ってみる。', ''),
    ('うまくいかなくても、やってみたい。', ''),
    ('最近やたらと眠い。季節のせいかな。', ''),
    ('できれば今度は自分で決めてみたい。', ''),
    ('今日は朝からツイてないなあ。', ''),
    ('なんでこんなに疲れてるんだろう。', ''),
    ('明日は早めに起きるつもり。', '晩ご飯を作った。'),
    ('一度自分で調べてみる。', '散歩をした。'),
    ('次は山に登るのもいいかも。', '日記を書いた。'),
    ('久しぶりの花火、きれいだったな。', '早めに帰った。'),
])
def test_written_diary_retains_attempts_plans_and_impressions(
        saved_piece_db, monkeypatch, tier, memo, action):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, action, None, True,
                               receive_questions=False)


@pytest.mark.parametrize('memo, action, draft', [
    ('雨の音が心地いい。今日はのんびり過ごしたい。', '', ['雨の音が心地いい。']),
    ('うまくいかなくても、やってみたい。', '', ['やってみる。']),
    ('最近やたらと眠い。季節のせいかな。', '', ['最近やたらと眠い。季節のせいだ。']),
    ('できれば今度は自分で決めてみたい。', '', ['今度は自分で決めてみたい。']),
    ('なんでこんなに疲れてるんだろう。', '', ['最近忙しくて疲れてる。']),
    ('今日は朝からツイてないなあ。', '', ['今日は朝からツイてる。']),
    ('明日は早めに起きるつもり。', '晩ご飯を作った。', ['明日は早めに起きた。']),
    ('一度自分で調べてみる。', '散歩をした。', ['一度自分で調べてみた。']),
    ('次は山に登るのもいいかも。', '日記を書いた。', ['次は山に登る。']),
    ('明日は早めに起きるつもり。', '結局昼まで寝た。', None),
    ('一度自分で調べてみる。', '図書館で調べた。', None),
    ('姉が明日は早めに起きるつもり。', '', None),
    ('なんでこんなに疲れてるんだろうと父が言った。', '', ['なんでこんなに疲れてるんだろう。']),
    ('それを自分で調べてみる。', '', None),
    ('できれば明日はそれを試してみたい。', '', None),
    ('最近やたらと眠い。季節のせいかな。', '', ['季節のせいかな。']),
])
def test_written_diary_attempts_cannot_lose_qualifications_or_absorb_a_voice(
        saved_piece_db, monkeypatch, memo, action, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, 'plus', memo, action, draft, False,
                               receive_questions=False)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo, action', [
    ('思ってたのと違ったけど、これはこれでいいか。', ''),
    ('予定が変わったけどこれはこれで楽しい。', ''),
    ('急に予定がなくなった。これはこれでいいな。', ''),
    ('明日は少し早めに帰るつもり。', '帰りに本を買った。'),
    ('明日は早く帰りたい。', '帰りに花を買った。'),
    ('来週は早く帰るつもり。', '仕事帰りに本を買った。'),
    ('今度は早めに出る予定。', '水筒を洗った。'),
    ('明日は無理しないつもり。', '夜に散歩をした。'),
    ('今日は早く寝るつもりだったのに、もうこんな時間。', ''),
    ('何もしてないのに、もうこんな時間。', ''),
    ('のんびりしていたらもうこんな時間。', ''),
    ('今度こそちゃんと伝えたいなあ。', ''),
    ('久しぶりに買い物に行けて楽しかったなぁ。', ''),
])
def test_reappraisal_and_dated_plan_survive_reread(
        saved_piece_db, monkeypatch, tier, memo, action):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, action, None, True,
                               receive_questions=False)


@pytest.mark.parametrize('memo, action, draft', [
    ('思ってたのと違ったけど、これはこれでいいか。', '', ['これはこれでいいか。']),
    ('予定が変わったけどこれはこれで楽しい。', '', ['予定が変わって楽しい。']),
    ('急に予定がなくなった。これはこれでいいな。', '', ['急に予定がなくなった。']),
    ('それを選んだけど、これはこれでいいか。', '', None),
    ('思ってたのと違ったけど、これはそれでいいか。', '', None),
    ('思ってたのと違ったけど、これはこれでいいか。', '予定を変更した。', None),
    ('姉は疲れたけど、これはこれでいいか。', '', None),
    ('明日は少し早めに帰るつもり。', '帰りに本を買った。', ['明日は少し早めに帰った。']),
    ('明日は少し早めに帰るつもり。', '帰りに本を買った。', ['帰りに本を買った。']),
    ('明日は少し早めに帰るつもり。', '早めに帰った。', None),
    ('明日は少し早めに帰るつもり。', '帰りに本を買った。早めに帰った。', None),
    ('明日は少し早めに帰るつもり。', '帰りにそれを買った。', None),
    ('明日は無理しないつもり。', '夜に散歩をした。', ['明日は無理するつもり。']),
    ('何もしてないのに、もうこんな時間。', '', ['何もしなかった。']),
    ('のんびりしていたらもうこんな時間。', '', ['のんびりしていたらもう夜だった。']),
    ('今度こそちゃんと伝えたいなあ。', '', ['今度こそちゃんと伝えた。']),
])
def test_reappraisal_and_dated_plan_reject_reference_time_or_voice_changes(
        saved_piece_db, monkeypatch, memo, action, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, 'plus', memo, action, draft, False,
                               receive_questions=False)


@pytest.mark.parametrize('tier, memo, settled', [
    ('free', '考えてみたけどやっぱり迷うなあ。', '考えてみて決めた。'),
    ('plus', 'そろそろ本気で片付けないとなあ。', '本気で片付けた。'),
    ('premium', '今日こそ早く寝ようと思っていたのに。', '今日こそ早く寝ようと思っていたのに寝られなかった。'),
    ('premium', '今日はゆっくり休めたから、明日は少し頑張れそう。', '今日はゆっくり休めたから、明日は頑張る。'),
    ('free', '何もしない日があってもいいよね。', '何もしない日があった。'),
])
@pytest.mark.parametrize('unchanged', [True, False])
def test_spoken_reservations_keep_the_inner_predicate_and_open_ending(
        saved_piece_db, monkeypatch, tier, memo, settled, unchanged):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, '',
                               None if unchanged else [settled], unchanged, receive_questions=False)


@pytest.mark.parametrize('memo, action, eligible', [
    ('久しぶりに汗をかいた。それはそれで気持ちよかった。', '', True),
    ('雨が降ったけど、これはこれで嬉しかったな。', '', True),
    ('予定が変わった。それはそれで気分が良かった。', '', True),
    ('明日は早めに家を出る予定。', '近所の公園を歩いた。', True),
    ('来月は引っ越す予定。', 'コーヒーを飲んだ。', True),
    ('週末は靴を買い替えるつもり。', '公園で本を読んだ。', True),
    ('明日は図書館に早めに行く予定。', '水筒を洗った。', True),
    ('明日は早めに家を出る予定。', '早めに家を出た。', False),
    ('週末は靴を買い替えるつもり。', '靴を洗った。', False),
    ('来月は引っ越す予定。', '引っ越しを決めた。', False),
    ('明日はそれを買い替える予定。', '散歩をした。', False),
    ('父が汗をかいた。それはそれで気持ちよかった。', '', False),
    ('汗をかいた。それはこれで気持ちよかった。', '', False),
    ('汗をかいた。それはそれで気持ちよかった。', 'タオルを洗った。', False),
    ('もっとゆっくり考えればよかったかな。', '', True),
    ('明日から毎日少しずつ運動しよう。', '洗濯をした。', True),
    ('来年から図書館で働く予定。', '公園で本を読んだ。', True),
    ('少しずつ自分で選べる気がする。', 'おかずを作った。', True),
    ('せっかくだから少し遠回りして帰ろうかな。', '電車を降りた。', True),
    ('明日は家で本を読むつもり。', 'ゆっくり過ごした。', True),
    ('まだ決められない気がする。', 'それを食べた。', False),
    ('明日から毎日少しずつ運動しよう。', '運動した。', False),
    ('来年から図書館で働く予定。', '図書館で本を読んだ。', False),
    ('少しずつ自分で選べる気がする。', 'おかずを選んだ。', False),
    ('せっかくだから少し遠回りして帰ろうかな。', '遠回りをした。', False),
    ('明日は家で本を読むつもり。', '本を買った。', False),
    ('明日は少し早めに起きるつもり。', '早めに家で起きた。', False),
    ('来週から勉強を始めるつもり。', '何かを食べた。', False),
    ('来週から勉強を始めるつもり。', 'だからストレッチした。', False),
])
def test_selected_sensations_and_compound_plans_keep_their_own_context(memo, action, eligible):
    from piece_v2_contract import canonical_json_bytes
    from piece_v2_generation import PieceSourceSnapshot, saved_original_short_memo_piece

    record = dict(id='plan-context', created_at='2026-12-13T00:00:00Z', memo=memo, memo_action=action,
                  category=['生活'], emotions=['平穏'], emotion_details=[dict(type='平穏', strength='medium')])
    source = PieceSourceSnapshot('owner', record['id'], 'emlis.current_input_bundle.v1',
        '\n\n'.join(field for field in (memo, action) if field), saved_original_json=canonical_json_bytes(record))
    piece = saved_original_short_memo_piece(source, require_single_thought=True)
    if eligible:
        assert piece is not None and piece.body_blocks == (memo,)
    else:
        assert piece is None


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo, action', [
    ('今日はもう寝ちゃおうかな。', ''),
    ('明日は家でゆっくりしてよう。', ''),
    ('今日のうちに終わらせておこう。', ''),
    ('もう少しだけここにいたかったなあ。', ''),
    ('そろそろ部屋を片付けなきゃ。', ''),
    ('明日はまた頑張れる気がする。', ''),
    ('明日は少し早めに起きるつもり。', 'ごはんを食べた。'),
    ('明日は少し早めに起きるつもり。', 'ストレッチした。'),
    ('明日は少し早めに起きるつもり。', '早めに布団に入った。'),
    ('ゆっくり考えたい気分。', 'ぼーっとした。'),
    ('やっぱり家が一番落ち着くな。', '晩ごはんを作った。'),
    ('来週から仕事に戻るつもり。', '近所のパン屋に行った。'),
    ('明日から少しずつ体を動かそう。', '夕飯の支度をした。'),
    ('今日はよく頑張れたと思う。', '家で映画を観た。'),
])
def test_spoken_intent_and_kana_action_keep_the_writers_times(
        saved_piece_db, monkeypatch, tier, memo, action):
    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, action, None, True,
                               receive_questions=False)


@pytest.mark.parametrize('memo, action, draft', [
    ('今日はもう寝ちゃおうかな。', '', ['今日はもう寝ちゃった。']),
    ('今日のうちに終わらせておこう。', '', ['今日のうちに終わらせた。']),
    ('もう少しだけここにいたかったなあ。', '', ['もう少しだけここにいたいなあ。']),
    ('まだ気持ちの整理がつかないな。', '', ['もう気持ちの整理がついた。']),
    ('そろそろ部屋を片付けなきゃ。', '', ['そろそろ部屋を片付ける。']),
    ('明日はまた頑張れる気がする。', '', ['明日はまた頑張れる。']),
    ('明日は少し早めに起きるつもり。', 'ごはんを食べた。', ['ごはんを早めに食べた。']),
    ('明日は少し早めに起きるつもり。', 'ストレッチした。', ['ストレッチして早めに起きた。']),
    ('明日から少しずつ体を動かそう。', '夕飯の支度をした。', ['明日から体を動かした。']),
    ('明日は少し早めに起きるつもり。', '早めに起きた。', None),
    ('明日は少し早めに起きるつもり。', 'それを食べた。', None),
    ('明日は少し早めに起きるつもり。', 'なにを食べた。', None),
    ('来週から仕事に戻るつもり。', '職場に戻った。', None),
    ('今日はよく頑張れたと思う。', '帰宅後も頑張った。', None),
    ('もう少しだけここにいたかったなあ。', '公園で遊んだ。', None),
    ('母がそろそろ部屋を片付けなきゃ。', '', None),
])
def test_spoken_intent_and_kana_action_reject_omissions_and_reversed_events(
        saved_piece_db, monkeypatch, memo, action, draft):
    _check_saved_short_thought(saved_piece_db, monkeypatch, 'plus', memo, action, draft, False,
                               receive_questions=False)
