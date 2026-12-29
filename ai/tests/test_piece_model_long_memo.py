"""Keep one authored thought from a long saved record through normal admission."""
import asyncio
from dataclasses import replace
import json

import httpx
import pytest
import test_cmee_piece_request_saved_pipeline as pipeline
import test_emlis_two_preparations as questions

from cocolon_meaning_experience_engine.piece_semantic_admission import (
    PIECE_FIELD_SLOTS_FORMAT, PieceModelInputV1, piece_model_source_plan,
    prepare_piece_model_request, receive_piece_model_candidate,
)
from cocolon_meaning_experience_engine.piece_source import validate_piece_saved_fields
from cocolon_meaning_experience_engine.piece_v1c import (
    MODEL_MEMO_SELECTION_PROFILE, PieceGenerationRequest,
)
from piece_model_source import build_piece_model_messages
from piece_v2_contract import PieceContractError, canonical_json_bytes
from piece_v2_generation import PieceSourceSnapshot, generate_piece_candidate
from piece_v2_preview_service import PiecePreviewService, _model_source_request
from piece_v2_safety_review import review_prepared_original
from piece_v2_source_adapter import PieceSavedHandoff, _saved_original
from test_cmee_piece_request_saved_pipeline import (
    _finish_saved_request, _prepare_saved_request,
)

consent = questions.consent
saved_piece_db = pipeline.saved_piece_db


FOCUS = ('返してもらえる時刻を確かめた後に貸すと返事をし、予定より少し前に実際に返ってきました。'
         '祖母から受け継いだことだけで返事を決めたわけではありません。'
         '自分の次の約束に使える時間が分かったことを、貸した理由として残しました。')
WRITTEN_CHOICE = ('私が今日の記録に残したいのは、仕事の後に返してもらえる日を先に確かめてから本を貸したことです。'
                  '前から知っている相手だから貸したわけではありません。')
OTHER_THOUGHTS = ('私は散歩の時間を大切にしたい。', '私は手書きの地図が好きです。')
SECOND_WRITTEN_CHOICE = 'わたしが記録に残しておきたいのは、渡す前にページ数を確かめたことです。'
WRITTEN_WISH = ('私が記録に残したいのは、会の終了時刻を先に確かめてから案内の係を引き受けたいことです。'
                '案内の係を引き受けたわけではありません。')
WRITTEN_REFUSAL_WISH = '僕が今回の記録に残したいのは、返却日を決めるまでは工具を貸したくないことです。'
WRITTEN_OPEN_CHOICE = ('わたしが今回の記録に残しておきたいことは、翌月も集まりに参加するかはまだ決めていないことです。'
                       '前の会では、帰る時間だけ先に確かめました。')
WRITTEN_PLAN = ('私が今日の記録に残したいのは、帰る時間が分かれば次の会で受付を引き受けるつもりでいることです。'
                '前の会では時間を聞いただけです。')
WRITTEN_NEGATIVE_PLAN = ('私が今回の記録に残しておきたいのは、返却日が決まるまでは本を貸さないつもりだということです。'
                         '返却日をまだ聞いていません。')
WRITTEN_SCHEDULE = ('私が今日の記録に残したいのは、閉館時刻を先に確認できれば秋の展示の当番を引き受ける予定でいることです。'
                    '春の展示では当番を引き受けました。')
WRITTEN_NEGATIVE_SCHEDULE = ('私は前の会で本を貸しました。'
                             'わたしが今回の記録に残しておきたいのは、受け取り場所が決まるまでは本を貸さない予定でいることです。')
WRITTEN_READING_SCHEDULE = ('私が今回の記録に残したいのは、時刻が決まれば読み聞かせ会で入口の案内を引き受ける予定だということです。'
                            '前の会では開場時刻を聞いただけです。')
WRITTEN_RETURN_SCHEDULE = ('私が今回の記録に残したいのは、返却日が決まるまでは古い地図を貸さない予定だということです。'
                           '今日は、まとめて置いてある箱だけ確認しました。')
WRITTEN_CONDITIONAL_CHOICE = '私が今回の記録に残したいのは、時刻が分かれば入口の案内を引き受けるということです。'
WRITTEN_CONDITIONAL_REFUSAL = 'わたしが今回の記録に残したいのは、返却日が決まるまで古い地図は貸さないということです。'
WRITTEN_SIGN_WISH = ('私が今回の記録に残したいのは雨がやめば朝市で看板を描きたいことです。'
                     'まだ材料を買ったわけではありません。')
WRITTEN_LABEL_SCHEDULE = ('試作用に「後から開ける」と書きました。'
                          '私が今回の記録に残したいのは、風が止めば竹細工の実演を引き受ける予定だということです。'
                          '会場係から当日の集合場所はまだ聞いていません。')
WRITTEN_CORNER_LABEL_SCHEDULE = WRITTEN_LABEL_SCHEDULE.replace('「後から開ける」', '『後から開ける』')
WRITTEN_TOGETHER = (
    '私が今回の記録に残したいのは、開場時刻が分かれば入口の案内を引き受ける予定だということです。'
    'わたしが今回の記録に残しておきたいのは、片付けの係を引き受けるかどうかはまだ決めていないことです。')
OTHER_WRITER_QUOTE = '友人の日記を読みました。『\n' + SECOND_WRITTEN_CHOICE + '\n』'
WESTERN_TITLE = '図書館で “川沿いの地図” を見かけました。'
WESTERN_WRITER_QUOTE = '友人の日記を読みました。"\n' + SECOND_WRITTEN_CHOICE + '\n"'
DAY_AT_HOME = '今日一番心に残ったのは、息子が自分でお弁当を作ったことです。'
DAY_WITH_FAMILY = '私が今日一番嬉しかったのは、兄と一緒にパンを焼けたことです。'
DAY_IN_GARDEN = '今日いちばん印象に残ったのは、祖母と畑でトマトを収穫したことだった。'
DAY_OUT = '今日はたくさん歩いた。今日一番心に残ったのは、友人が駅まで迎えに来てくれたことです。'
BACKGROUND = '展示の写真を机に置きました。\n' * 45
ACTION = '会で頼まれた資料を机に置きました。\n' * 39
LESSON = '私は自分のペースで練習したかったので、来月から個人レッスンを受けることにした。'
FABRIC = 'わたしは材料を無駄にしたくなかったから、余った布で巾着を作ることにした。'
EXHIBIT = '細かい模様をじっくり見たかったので、私はもう一度染め物の展示を見に行くことにしました。'
FAMILY = '僕は弟と過ごす時間を増やしたかった。だから、日曜は弟と公園でキャッチボールをすることにした。'
PHONE = '私は孫の声が聞きたかった。そこで、今夜は孫に電話することにしました。'
WALK = '私は午前中に仕事を終わらせたかったので、朝の散歩を短くすることに決めた。まだ試してはいない。'
PROFILE = MODEL_MEMO_SELECTION_PROFILE


def saved_request(*, focus=FOCUS, tier='free'):
    memo = BACKGROUND + focus + '\u2029' + BACKGROUND.rstrip()
    original = dict(id='record', created_at='2026-12-03T01:00:00Z', memo=memo,
                    memo_action=ACTION, category=[], emotions=['平穏'],
                    emotion_details=[dict(type='平穏', strength='medium')])
    source = PieceSourceSnapshot('owner', 'record', 'emlis.current_input_bundle.v1',
        memo + '\n\n' + ACTION, saved_original_json=canonical_json_bytes(original))
    return PieceGenerationRequest('piece-offline-candidate', source, source.owner_id,
        source.saved_input_id, source.source_version, tier)


@pytest.mark.parametrize('tier', ['free', 'plus'])
@pytest.mark.parametrize(('written', 'selected', 'tampered', 'sentence_count'), [
    (DAY_AT_HOME, DAY_AT_HOME, DAY_AT_HOME.replace('息子が', '私が'), 1),
    (DAY_IN_GARDEN, DAY_IN_GARDEN, DAY_IN_GARDEN.replace('収穫した', '収穫しなかった'), 1),
    (DAY_OUT, DAY_OUT, DAY_OUT.split('。')[1] + '。', 2),
    (DAY_WITH_FAMILY, DAY_WITH_FAMILY, DAY_WITH_FAMILY.replace('今日', '昨日'), 1),
    (FOCUS, FOCUS, FOCUS.replace('実際に返ってきました', '実際には返ってきませんでした'), 3),
    ('\n'.join((OTHER_THOUGHTS[0], WRITTEN_CHOICE, OTHER_THOUGHTS[1])), WRITTEN_CHOICE,
     WRITTEN_CHOICE.replace('本を貸した', '本を貸さなかった'), 2),
    (FOCUS + '\n' + WRITTEN_CHOICE, WRITTEN_CHOICE,
     WRITTEN_CHOICE.replace('本を貸した', '本を貸さなかった'), 2),
    ('図書館で『月明かりの庭』を見かけました。\n' + WRITTEN_CHOICE, WRITTEN_CHOICE,
     WRITTEN_CHOICE.replace('本を貸した', '本を貸さなかった'), 2),
    (OTHER_WRITER_QUOTE + '\n' + WRITTEN_CHOICE, WRITTEN_CHOICE,
     WRITTEN_CHOICE.replace('本を貸した', '本を貸さなかった'), 2),
    pytest.param(WESTERN_TITLE + '\n' + WRITTEN_CHOICE, WRITTEN_CHOICE,
                 WRITTEN_CHOICE.replace('本を貸した', '本を貸さなかった'), 2, id='outside-western-title'),
    pytest.param(WESTERN_WRITER_QUOTE + '\n' + WRITTEN_CHOICE, WRITTEN_CHOICE,
                 WRITTEN_CHOICE.replace('本を貸した', '本を貸さなかった'), 2, id='outside-western-quote'),
    pytest.param(FOCUS + '\n' + WRITTEN_WISH, WRITTEN_WISH,
                 WRITTEN_WISH.replace('引き受けたいこと', '引き受けたこと'), 2, id='later-wish'),
    pytest.param(FOCUS + '\n' + WRITTEN_SIGN_WISH, WRITTEN_SIGN_WISH,
                 WRITTEN_SIGN_WISH.replace('描きたいこと', '描いたこと'), 2, id='later-wish-without-pause'),
    pytest.param(FOCUS + '\n' + WRITTEN_REFUSAL_WISH, WRITTEN_REFUSAL_WISH,
                 WRITTEN_REFUSAL_WISH.replace('貸したくない', '貸したい'), 1, id='later-negative-wish'),
    pytest.param(FOCUS + '\n' + WRITTEN_OPEN_CHOICE, WRITTEN_OPEN_CHOICE,
                 WRITTEN_OPEN_CHOICE.replace('決めていない', '決めた'), 2, id='later-open-choice'),
    pytest.param(FOCUS + '\n' + WRITTEN_PLAN, WRITTEN_PLAN,
                 WRITTEN_PLAN.replace('引き受けるつもりでいる', '引き受けた'), 2, id='conditional-plan'),
    pytest.param(FOCUS + '\n' + WRITTEN_NEGATIVE_PLAN, WRITTEN_NEGATIVE_PLAN,
                 WRITTEN_NEGATIVE_PLAN.replace('貸さないつもりだという', '貸さなかった'),
                 2, id='conditional-negative-plan'),
    pytest.param(FOCUS + '\n' + WRITTEN_SCHEDULE, WRITTEN_SCHEDULE,
                 WRITTEN_SCHEDULE.replace('引き受ける予定でいる', '引き受けた'),
                 2, id='conditional-schedule'),
    pytest.param(FOCUS + '\n' + WRITTEN_NEGATIVE_SCHEDULE, WRITTEN_NEGATIVE_SCHEDULE,
                 WRITTEN_NEGATIVE_SCHEDULE.replace('貸さない予定でいる', '貸す予定でいる'),
                 2, id='conditional-negative-schedule'),
    pytest.param(FOCUS + '\n' + WRITTEN_READING_SCHEDULE, WRITTEN_READING_SCHEDULE,
                 WRITTEN_READING_SCHEDULE.replace('引き受ける予定だという', '引き受けた'),
                 2, id='reading-schedule-stated'),
    pytest.param(FOCUS + '\n' + WRITTEN_RETURN_SCHEDULE, WRITTEN_RETURN_SCHEDULE,
                 WRITTEN_RETURN_SCHEDULE.replace('貸さない予定だという', '貸す予定だという'),
                 2, id='return-schedule-stated'),
    pytest.param(FOCUS + '\n' + WRITTEN_LABEL_SCHEDULE, WRITTEN_LABEL_SCHEDULE,
                 WRITTEN_LABEL_SCHEDULE.replace('引き受ける予定だという', '引き受けた'),
                 3, id='schedule-with-written-label'),
    pytest.param(FOCUS + '\n' + WRITTEN_TOGETHER, WRITTEN_TOGETHER,
                 WRITTEN_TOGETHER.replace('かどうかはまだ決めていない', 'ことを決めた'),
                 2, id='two-choices-in-one-paragraph'),
    pytest.param(WRITTEN_OPEN_CHOICE.replace('かはまだ', 'かどうか、まだ'),
                 WRITTEN_OPEN_CHOICE.replace('かはまだ', 'かどうか、まだ'),
                 WRITTEN_OPEN_CHOICE.replace('かはまだ決めていない', 'ことを決めた'),
                 2, id='open-choice-with-pause'),
])
def test_long_saved_memo_preserves_source_and_admits_only_the_selected_focus(
        tier, written, selected, tampered, sentence_count):
    request = saved_request(focus=written, tier=tier)
    prepared = prepare_piece_model_request(request, realization_profile=PROFILE)
    meaning, _ = piece_model_source_plan(request, realization_profile=PROFILE)
    full_record = json.loads(request.source.saved_original_json)
    assert prepared.payload()['sources'][0]['original'] == full_record
    assert meaning.envelope.raw_utf8.decode('utf-8') == request.source.original_text
    assert meaning.saved_snapshot == request.source
    start = full_record['memo'].index(selected)
    assert meaning.long_memo_span == (start, start + len(selected))
    with pytest.raises(PieceContractError, match='PIECE_CONTENT_UNAVAILABLE'):
        validate_piece_saved_fields(replace(meaning, long_memo_span=(0, len(selected))))
    for node, evidence in zip(meaning.graph.nodes, meaning.evidence, strict=True):
        assert evidence.field_path == 'memo'
        assert full_record['memo'][evidence.scalar_start:evidence.scalar_end] == node.value
        assert meaning.envelope.raw_utf8[evidence.utf8_start:evidence.utf8_end].decode() == node.value

    wire_json = build_piece_model_messages(prepared, include_authoring_constraints=True,
        source_request=request)[1]['content']
    control = json.loads(wire_json)['control']
    assert control['field_slots']['memo_0']['literal'] == selected
    assert '展示の写真' not in wire_json and '会で頼まれた資料' not in wire_json
    assert all(thought not in wire_json for thought in OTHER_THOUGHTS)
    if selected == WRITTEN_CHOICE:
        assert '自分の次の約束' not in wire_json
        assert '月明かりの庭' not in wire_json and 'ページ数を確かめた' not in wire_json
        assert '川沿いの地図' not in wire_json
    assert len(control['content_selection']['field_slots']['memo_0']['selected']) == sentence_count

    def candidate_input(body, material=prepared):
        receipt = receive_piece_model_candidate(material,
            raw_output=json.dumps({'field_blocks': {'memo_0': body}}, ensure_ascii=False),
            finish_reason='stop', candidate_format=PIECE_FIELD_SLOTS_FORMAT,
            realization_profile=PROFILE)
        return PieceModelInputV1(material, receipt)

    def generate(body):
        return generate_piece_candidate(request.source, authenticated_owner_id='owner', tier=tier,
            model_candidate=candidate_input(body))

    assert generate(selected)['piece_text'] == selected
    with pytest.raises(PieceContractError, match='PIECE_CONTENT_UNAVAILABLE'):
        generate(tampered)

    saved = _saved_original('owner', 'record', full_record, tier)
    handoff = PieceSavedHandoff(saved, 'synthetic-thread', 1, b'{}')
    # Preview preparation uses the current thought-only projection. A
    # candidate prepared with the action field cannot be replayed after it.
    value = dict(requested_format=None, visual_selection=dict(theme_id=None, aspect_ratio=None, branding_mode=None))
    projected = _model_source_request(handoff, value)
    assert projected.source.original_text == full_record['memo']
    assert json.loads(projected.source.saved_original_json)['memo_action'] is None
    assert saved.original_payload()['memo_action'] == ACTION
    with pytest.raises(PieceContractError, match='PIECE_SOURCE_NOT_ELIGIBLE'):
        PiecePreviewService._assemble_original(handoff, value, candidate_input(selected))
    material = prepare_piece_model_request(projected, realization_profile=PROFILE)
    preview = PiecePreviewService._assemble_original(handoff, value, candidate_input(selected, material))
    assert preview.artifact_payload()['piece_text'] == selected
    assert asyncio.run(review_prepared_original(preview)) == 'ready'


@pytest.fixture(scope='module')
def saved_piece_visual_db(saved_piece_db):
    from piece_v2.test_piece_saved_appearance import migrate

    migrate(saved_piece_db, '20261202213723_piece_v2_tall_free_image.sql')
    return saved_piece_db


@pytest.mark.parametrize('tier,focus,outside,fixed_image_format', [
    pytest.param('free', LESSON, '今日は音楽教室に行った。', True, id='self-motivated-lesson'),
    pytest.param('plus', PHONE, '昼は家で本を読んだ。', True, id='self-motivated-call'),
    pytest.param('premium', FAMILY, '朝は電車で出かけた。', True, id='self-motivated-family'),
    pytest.param('free', DAY_AT_HOME, '早朝に近所を散歩した。', True, id='free-lunch-highlight'),
    pytest.param('plus', DAY_IN_GARDEN, '夕方は台所で食器を洗った。', True, id='plus-garden-highlight'),
    pytest.param('premium', DAY_OUT, '朝は天気がよかった。', True, id='premium-station-highlight'),
    pytest.param('plus', WRITTEN_CHOICE, DAY_AT_HOME, True, id='explicit-request-still-wins'),
    pytest.param('free', WRITTEN_WISH, FOCUS, False, id='free-wish'),
    pytest.param('plus', WRITTEN_OPEN_CHOICE, FOCUS, False, id='plus-open-choice'),
    pytest.param('plus', WRITTEN_OPEN_CHOICE, WESTERN_WRITER_QUOTE, True, id='plus-outside-western-quote'),
    pytest.param('premium', WRITTEN_WISH, WESTERN_TITLE, True, id='premium-outside-western-title'),
    pytest.param('free', WRITTEN_PLAN, FOCUS, True, id='free-conditional-plan'),
    pytest.param('plus', WRITTEN_NEGATIVE_PLAN, FOCUS, True, id='plus-conditional-negative-plan'),
    pytest.param('premium', WRITTEN_PLAN, FOCUS, True, id='premium-conditional-plan'),
    pytest.param('free', WRITTEN_SCHEDULE, FOCUS, True, id='free-conditional-schedule'),
    pytest.param('plus', WRITTEN_NEGATIVE_SCHEDULE, FOCUS, True, id='plus-conditional-negative-schedule'),
    pytest.param('premium', WRITTEN_SCHEDULE, FOCUS, True, id='premium-conditional-schedule'),
    pytest.param('free', WRITTEN_READING_SCHEDULE, FOCUS, True, id='free-reading-schedule-stated'),
    pytest.param('plus', WRITTEN_RETURN_SCHEDULE, FOCUS, True, id='plus-return-schedule-stated'),
    pytest.param('premium', WRITTEN_READING_SCHEDULE, FOCUS, True, id='premium-reading-schedule-stated'),
    pytest.param('free', WRITTEN_LABEL_SCHEDULE, FOCUS, True, id='free-schedule-with-written-label'),
    pytest.param('plus', WRITTEN_CORNER_LABEL_SCHEDULE, FOCUS, True, id='plus-schedule-with-written-label'),
    pytest.param('premium', WRITTEN_LABEL_SCHEDULE, FOCUS, True, id='premium-schedule-with-written-label'),
    pytest.param('free', WRITTEN_TOGETHER, FOCUS, True, id='free-two-choices-in-one-paragraph'),
    pytest.param('plus', WRITTEN_TOGETHER, FOCUS, True, id='plus-two-choices-in-one-paragraph'),
    pytest.param('premium', WRITTEN_TOGETHER, FOCUS, True, id='premium-two-choices-in-one-paragraph'),
    pytest.param('free', WRITTEN_CONDITIONAL_REFUSAL, FOCUS, True, id='free-plain-conditional-refusal'),
    pytest.param('plus', WRITTEN_CONDITIONAL_CHOICE, FOCUS, True, id='plus-plain-conditional-choice'),
    pytest.param('premium', WRITTEN_CONDITIONAL_REFUSAL, FOCUS, True, id='premium-plain-conditional-refusal'),
    pytest.param('plus', '今回の記録に残したいのは、風が止めば竹細工の実演を引き受ける予定だということです。',
                 '最初に会場の紙を何枚か片づけました。', True, id='plus-conditional-plan-with-implicit-author'),
    pytest.param('premium', '私が今回の記録に残しておきたいのは、駅の改札前で受け取れるまでは篠笛を貸さないつもりだ、ということです。',
                 FOCUS, True, id='premium-conditional-boundary-with-a-pause'),
    pytest.param('plus', FOCUS, '今回の記録に残したいのは、風が止めば竹細工の実演を引き受ける予定だということです。',
                 True, id='plus-conditional-plan-keeps-existing-draft-focus'),
    *[pytest.param(tier, WRITTEN_SIGN_WISH, FOCUS, True, id=tier + '-unpunctuated-focus-marker')
      for tier in ('free', 'plus', 'premium')],
    pytest.param('free', '私が今回の記録に残したいのは、閉館前なら残りの鍵を預かりたくはないことです。',
                 FOCUS, True, id='free-emphasized-refusal'),
    pytest.param('plus', '私が今日の記録に残したいのは、展示には古い額を使うかどうか、まだ迷っていることです。',
                 FOCUS, True, id='plus-undecided-use'),
    pytest.param('premium', '私が今回の記録に残しておきたいのは、来月は入口で初参加の方を案内したいと思っていることです。',
                 FOCUS, True, id='premium-wish-not-a-plan'),
    pytest.param('premium', '私が今回の記録に残したいのは、雨の日に工具を貸すかどうか考えていることです。',
                 FOCUS, True, id='premium-considering-a-loan'),
])
def test_long_piece_uses_the_authored_choice_through_preview_save_and_reread(
        saved_piece_visual_db, monkeypatch, tier, focus, outside, fixed_image_format, consent):
    import piece_model_source as model

    seen = []

    def receive(request):
        payload = json.loads(request.content)
        wire = json.loads(payload['messages'][1]['content'])
        literal = wire['control']['field_slots']['memo_0']['literal']
        seen.append(literal)
        return httpx.Response(200, json=dict(model=payload['model'], candidate_format=PIECE_FIELD_SLOTS_FORMAT,
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=json.dumps(
                dict(field_blocks=dict(memo_0=literal)), ensure_ascii=False)))]))

    source_type = model.SharedPieceModelSource
    monkeypatch.setattr(model, 'SharedPieceModelSource',
        lambda **kwargs: source_type(**kwargs, transport=httpx.MockTransport(receive)))
    for key, value in dict(PIECE_MODEL_SOURCE=model.CMEE_9B_SELECTOR,
        EMLIS_NATURAL_REPLY_ENDPOINT='https://synthetic-piece.invalid/v1/chat/completions',
        EMLIS_NATURAL_REPLY_MODEL=model.NINE_B_MODEL,
        EMLIS_NATURAL_REPLY_API_KEY='synthetic-existing-piece-key-32').items():
        monkeypatch.setenv(key, value)

    record = json.loads(saved_request(focus=outside + '\n' + focus, tier=tier).source.saved_original_json)
    record['category'] = ['生活']
    record['created_at'] = saved_piece_visual_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp']
    state = _prepare_saved_request(saved_piece_visual_db, monkeypatch, record, tier=tier)
    consent(state['owner'])
    result = _finish_saved_request(saved_piece_visual_db, monkeypatch, state, fixed_image_format=fixed_image_format)
    assert seen == [focus]
    assert result['detail']['piece_text'] == focus
    assert result['detail']['content_payload']['body_blocks'] == [focus]
    assert result['detail']['visual_recipe']['aspect_ratio'] == ('9:16' if fixed_image_format else '4:5')
    assert result['source_unchanged'] and result['emlis_unchanged'] and result['quota_consumptions'] == 1


@pytest.mark.parametrize('focus', [
    FOCUS + '\n私は散歩の時間を大切にしたい。',
    '\n'.join((FOCUS, WRITTEN_CHOICE, SECOND_WRITTEN_CHOICE)),
    '相手が話しました。「\n' + FOCUS + '\n」',
    '友人の日記を読みました。今回の記録に残したいのは、竹細工の実演を引き受ける予定だということです。',
    ('今回の記録に残したいのは、それを引き受けたことです。\n'
     '今回の記録に残したいのは、風が止めば竹細工の実演を引き受ける予定だということです。'),
    FOCUS + '確認しました。' * 4,
])
def test_long_saved_memo_does_not_guess_between_or_truncate_focuses(focus):
    with pytest.raises(ValueError, match='piece_model_block_partition'):
        prepare_piece_model_request(saved_request(focus=focus), realization_profile=PROFILE)


@pytest.mark.parametrize('unclear', [
    WRITTEN_CHOICE + '\n' + SECOND_WRITTEN_CHOICE,
    WRITTEN_CHOICE + '\n' + WRITTEN_OPEN_CHOICE,
    WRITTEN_TOGETHER.replace('。わたしが', '。\nわたしが'),
    WRITTEN_CHOICE + '\n' + WRITTEN_PLAN,
    WRITTEN_PLAN + '\n' + WRITTEN_NEGATIVE_PLAN,
    WRITTEN_CHOICE + '\n' + WRITTEN_SCHEDULE,
    '友人の日記にこうありました。「\n' + WRITTEN_NEGATIVE_SCHEDULE + '\n」',
    '私が今回の記録に残したいのは、翌月の会の予定のことです。',
    '友人の日記にこうありました。『\n' + WRITTEN_PLAN + '\n』',
    '友人の日記を読みました。『' + WRITTEN_LABEL_SCHEDULE + '』',
    '友人の日記を読みました。『\n' + WRITTEN_LABEL_SCHEDULE + '\n』',
    '友人の日記にこうありました。「\n' + WRITTEN_CHOICE + '\n」',
    '友人の日記にこうありました。『\n' + WRITTEN_CHOICE + '\n』',
    '開いたままの引用です。『\n' + WRITTEN_CHOICE,
    '友人の日記にこうありました。"\n' + WRITTEN_CHOICE + '\n"',
    '開いたままの引用です。“\n' + WRITTEN_CHOICE,
    '混ざった引用です。"\n' + WRITTEN_CHOICE + '\n”',
    '交差した引用です。"「\n' + WRITTEN_CHOICE + '\n"」',
    '友人には“未定”と伝えました。' + WRITTEN_CHOICE,
    r'曖昧な引用です。\"' + '\n' + WRITTEN_CHOICE + '\n"',
    '私が今日の記録に残したいのは、　それだったことです。',
    '私が今回の記録に残したいことは、それを引き受けたいことです。',
    WRITTEN_CHOICE + '日付を確認しました。' * 5,
])
def test_long_saved_memo_requires_one_complete_choice_in_the_writers_own_words(unclear):
    written = '\n'.join((OTHER_THOUGHTS[0], unclear, OTHER_THOUGHTS[1]))
    with pytest.raises(ValueError, match='piece_model_block_partition'):
        prepare_piece_model_request(saved_request(focus=written), realization_profile=PROFILE)


@pytest.mark.parametrize('other', [FOCUS, WRITTEN_CHOICE])
@pytest.mark.parametrize('opening, subject', [
    ('は', 'あのことです。'), ('は、　', 'それだったことです。'),
    ('は　， ', '月末の貯金のことです。'),
    ('は、', 'それだったのかな？'), ('は', 'あのこと'),
])
def test_another_paragraph_cannot_replace_an_unresolved_explicit_choice(other, opening, subject):
    focus = other + '\n' + '僕が今回の記録に残したいの' + opening + subject
    with pytest.raises(ValueError, match='piece_model_block_partition'):
        prepare_piece_model_request(saved_request(focus=focus), realization_profile=PROFILE)


@pytest.mark.parametrize('ambiguous', [
    DAY_AT_HOME + '\n' + DAY_WITH_FAMILY,
    DAY_AT_HOME + DAY_AT_HOME,
    '今日一番心に残ったのは、それを選んだことです。',
    '今日一番嬉しかったのは、これまでのことです。',
    '今日一番楽しかったのは、あのことだった。',
    '今日一番心に残ったのは、まだ分からない。\n' + DAY_OUT,
    '友人の言葉です。「\n' + DAY_IN_GARDEN + '\n」',
    '母が' + DAY_AT_HOME,
    '私の話ではない。\n' + DAY_AT_HOME,
    '妹の日記を読んだ。\n' + DAY_IN_GARDEN,
    DAY_AT_HOME + '\n前の話は取り消します。',
    DAY_AT_HOME + '\n実際には一緒に作っていました。',
    DAY_AT_HOME + '\n今のは友人の話です。',
    'もしもの話。\n' + DAY_AT_HOME,
    DAY_OUT + '\n次の日に気付いたが、これは夢の話だった。',
    '今日一番心に残ったのは、先輩と演奏できたことですか？',
    '私が記録に残したいのは、それです。\n' + DAY_WITH_FAMILY,
])
def test_highlight_never_substitutes_for_an_unresolved_or_reported_choice(ambiguous):
    from cocolon_meaning_experience_engine.piece_source import long_piece_memo_span

    assert long_piece_memo_span(BACKGROUND + ambiguous + '\n帰宅後に食事をした。') is None


@pytest.mark.parametrize('original,alternate', [
    (LESSON, LESSON.replace('来月', '今月')),
    (EXHIBIT, EXHIBIT.replace('もう一度', '初めて')),
    (FABRIC, FABRIC.replace('したくなかった', 'したかった')),
    (FAMILY, FAMILY.replace('弟と公園', '兄と公園')),
    (PHONE, PHONE.replace('電話することにしました', '電話しました')),
    (WALK, WALK.split('。')[0] + '。'),
])
def test_decision_keeps_its_reason_and_limits(original, alternate):
    test_long_saved_memo_preserves_source_and_admits_only_the_selected_focus(
        'premium', original, original, alternate, original.count('。'))


@pytest.mark.parametrize('written,action', [
    (LESSON + '\n' + EXHIBIT, ''),
    (LESSON + '\n前の決定は白紙に戻した。', ''),
    (LESSON + '\n行くのをやめました。', ''),
    (LESSON, '予定を変更した。'),
    (LESSON, '結局レッスンを受けなかった。'),
    (LESSON, '取り消しました。'),
    (LESSON, 'それでも、一度だけ見学に行った。'),
    (LESSON, '姉の話を書いた。'),
    ('先輩の発言です。\n' + LESSON, ''),
    ('例えば次のように書く。\n' + FAMILY, ''),
    ('母が言った。「' + FAMILY + '」', ''),
    ('仮の話。\n' + EXHIBIT, ''),
    ('私が記録に残したいのは、それです。\n' + LESSON, ''),
    (LESSON.replace('私は', '妹は'), ''),
    (LESSON.replace('来月から', '母は来月から'), ''),
    (LESSON.replace('来月から個人レッスン', 'それ'), ''),
    (PHONE.replace('。そこで、', '。\nそこで、'), ''),
    (PHONE.replace('そこで、今夜は', 'そこで今夜は'), ''),
    (FAMILY.replace('だから、', ''), ''),
    (FAMILY.replace('だから、', 'たぶん、'), ''),
])
def test_decision_does_not_absorb_a_report_correction_or_other_choice(written, action):
    from cocolon_meaning_experience_engine.piece_source import long_piece_memo_span

    assert long_piece_memo_span(BACKGROUND + written, action=action) is None


def test_existing_authored_focus_precedes_a_separate_decision():
    from cocolon_meaning_experience_engine.piece_source import long_piece_memo_span

    for focus in (DAY_AT_HOME, WRITTEN_CHOICE, FOCUS):
        memo = BACKGROUND + LESSON + '\r\n' + focus
        assert long_piece_memo_span(memo) == (memo.index(focus), len(memo))
