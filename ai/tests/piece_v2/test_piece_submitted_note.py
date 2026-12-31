"""A submitted memo is a whole unit, even with informal punctuation."""
from dataclasses import replace

import pytest
import test_b05_diary_meeting as meeting
from piece_v2_submitted_note import saved_submitted_note
from test_b05_diary_meeting import _finish_saved_request, _request, _saved

consent = meeting.consent
saved_piece_db = meeting.saved_piece_db
saved_piece_visual_db = meeting.saved_piece_visual_db

_BRIEF = ['窓を開けると涼しかった。', '昼間より夜の風が好きかも。', 'ただ、外の音は気になる']
_ESSAY = ['ホシアカリが公開した短編には、昔好きだった風景がいくつも描かれていて、また読み返したくなった。',
          '「いつか」には続きがある。', '「また」を楽しみに待ちたい。', 'しかし、今は静かに余韻を味わっていたい。']
_EDITED = [_ESSAY[0].replace('ホシアカリが公開した', '公開された'), _ESSAY[1] + _ESSAY[2], _ESSAY[3]]


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('lines,expected,status', [
    (_BRIEF, _BRIEF, 'ready'),
    (_ESSAY, _EDITED, 'adjusted'),
])
def test_whole_note_saved_and_read_back(saved_piece_visual_db, monkeypatch, consent,
                                        tier, lines, expected, status):
    db = saved_piece_visual_db
    action = '送付先は preview@example.invalid。'
    state = _saved(db, monkeypatch, tier, '\n'.join(lines), action)
    consent(state['owner'])

    def no_model(*args, **kwargs):
        pytest.fail('Submitted note must be composed locally')

    monkeypatch.setattr('piece_model_source.application_piece_model_source', no_model)
    monkeypatch.setattr('piece_model_source.call_piece_model_source', no_model)
    result = _finish_saved_request(db, monkeypatch, state, fixed_image_format=True, expected_piece_author_calls=0)
    assert result['preview']['safety_state'] == status
    assert result['detail']['content_payload']['body_blocks'] == expected
    assert result['preview']['piece_text'] == result['detail']['piece_text'] == '\n\n'.join(expected)
    assert result['detail']['visibility_scope'] == 'private'
    assert result['source_unchanged'] and result['emlis_unchanged'] and result['quota_consumptions'] == 1


def _note(memo):
    return saved_submitted_note(_request(memo, None, 'free').source)


@pytest.mark.parametrize('end', ('', '…', '‥', '〜', '、、', 'けど'))
@pytest.mark.parametrize('sep', ('\n', '\r\n', '\n\n', ''))
def test_preserve_author_ending_without_continuation(end, sep):
    memo = sep.join(_BRIEF) + end
    artifact = _note(memo)
    assert artifact is not None
    assert artifact.piece_text == ('\n\n'.join(_BRIEF) + end if sep else memo)


def test_reflow_neither_drops_lines_nor_fuses_words():
    lines = ('紺色', '夕映え', '月', '遠くの灯り', '朝が来るまで')
    artifact = _note('\n'.join(lines))
    assert len(artifact.body_blocks) == 3
    assert artifact.piece_text.split() == list(lines)


def test_quoted_concepts_remain_in_order_even_without_reflow():
    memo = '「進む」の意味を考えた。「待つ」を選ぶ日があってもいい。'
    assert _note(memo).piece_text == memo


@pytest.mark.parametrize('memo', [
    '色' * 421, '夏だ。' * 7 + '夜空', '「きっと明日は', 'やっと。\n」未対応',
    '連絡はtest@\nexample.invalidまで', '今日は。\n案内は０９０\n１２３４\n５６７８まで',
    '友達のサンプルさんに会えそう', 'これは見本ちゃんの話', '本名は星見ひかる', '名前は星見ひかる', '彼の学校は見本学園高等学校',
    '友人の三角晴代が合格した', '同級生の勤務先はサンプル企画', '銀行口座は架空銀行みほん支店 1234567',
    'Alex Placeholderに会えた', '同級生がうつ病と診断された', '同僚は横領していた',
    'ホシアカリが公開した曲をホシアカリと聴いた', '思い\u200b出', '   ', '…',
])
def test_note_plan_cannot_override_privacy_scope_or_output_limits(memo):
    assert _note(memo) is None


def test_memo_is_proved_from_the_exact_saved_original():
    memo = '\n'.join(_BRIEF)
    source = _request(memo, None, 'plus').source
    assert saved_submitted_note(source) is not None
    for change in ({'original_text': memo[:-1]}, {'source_role': 'supplemental'},
                   {'saved_original_json': None}, {'saved_input_id': 'other'}, {'owner_id': ''},
                   {'source_stage': 'refined_observation'}):
        assert saved_submitted_note(replace(source, **change)) is None
    assert saved_submitted_note(_request(memo, '別の欄', 'free').source) is None


@pytest.mark.parametrize('phrase', [
    'たくさん食べた', '住所は教えたくなかった', '友人の誕生日が楽しみ', '友達のアドバイスが嬉しかった',
    'うつ病についての本を読んだ', 'おばあちゃんが好き', '私はただちゃんと休みたい',
    '友人のケーキが好き', 'お疲れ様でした', '彼氏に会いたい', '明日からはちゃんと眠ろう',
])
def test_everyday_language_is_not_an_identifier(phrase):
    from piece_v2_submitted_note import private_note_details
    assert not private_note_details(phrase)


@pytest.mark.parametrize('memo', [
    '友人のミナが来た', '同僚が肝炎で入院した', '同僚が妊娠中だと知った',
    '三角晴代が訪ねてくれた', 'Ms. Violet arrived',
])
def test_protect_third_party_even_when_a_line_is_unpunctuated(memo):
    assert _note(memo + '。\n気持ちがまとまらない') is None


@pytest.mark.parametrize('lines', [
    _BRIEF, _ESSAY,
    ['やっと「今日は無理。', '明日ならできる」と言えた。', '少し肩の力が抜けた'],
    ['本当に"自分のため"にできてるのかな'], ['今日はお母さんと電話した'],
])
def test_rebuilt_body_requires_the_same_words_and_redactions(lines):
    import asyncio
    import hashlib

    from piece_v2_contract import canonical_json_bytes, canonical_sha256_hex
    from piece_v2_preview_service import PiecePreviewService
    from piece_v2_safety_review import review_prepared_original
    from test_b05b_piece_visual_change import Adapter, request

    adapter = Adapter('premium')
    saved = adapter.handoff.original
    row = dict(saved.original_payload(), memo='\n'.join(lines))
    saved = replace(saved, record_commitment='sha256:' + canonical_sha256_hex(row),
                    _original_json=canonical_json_bytes(row))
    adapter.handoff = replace(adapter.handoff, original=saved)
    service = PiecePreviewService(source_adapter=adapter)
    prepared = asyncio.run(service.prepare_original(None, request(adapter.handoff, 'short_essay')))
    expected = 'transformed' if lines == _ESSAY else 'ready'
    assert asyncio.run(review_prepared_original(prepared)) == expected
    for change in ('drop', 'add', 'replace'):
        value = prepared.artifact_payload()
        payload = value['content_payload']
        blocks = payload['body_blocks']
        if change == 'drop':
            blocks.pop()
        elif change == 'add':
            blocks[-1] += '。'
        else:
            blocks[0] = lines[0] if lines == _ESSAY else '昼間の方が好き。'
        value['piece_text'] = '\n\n'.join(blocks)
        value['piece_text_hash'] = hashlib.sha256(value['piece_text'].encode()).hexdigest()
        value['content_payload_hash'] = canonical_sha256_hex(payload)
        edited = replace(prepared, _artifact_json=canonical_json_bytes(value))
        assert asyncio.run(review_prepared_original(edited)) in ('ineligible', 'blocked')


# The expected words are written out independently of the layout algorithm.
_QUOTED_NOTES = (
    ('「また明日。\n無理しないでね」って言ってくれたのが、ずっと心に残ってる',
     ['「また明日。無理しないでね」って言ってくれたのが、ずっと心に残ってる']),
    ('やっと「今日は無理。\r\n明日ならできる」と言えた。\n少し肩の力が抜けた。',
     ['やっと「今日は無理。明日ならできる」と言えた。', '少し肩の力が抜けた。']),
    ('まだ迷っている。\n「『やってみたい』って気持ちを、\n大事にしたい」\n今はそう思う',
     ['まだ迷っている。', '「『やってみたい』って気持ちを、大事にしたい」', '今はそう思う']),
    ('本当に"自分のため"にできてるのかな', ['本当に"自分のため"にできてるのかな']),
    ('紙に"今すぐ決めなくてもいい"と書いた。気持ちが軽くなった。',
     ['紙に"今すぐ決めなくてもいい"と書いた。気持ちが軽くなった。']),
    ('今日はお母さんと電話した', ['今日はお母さんと電話した']),
    ('夕飯はお父さんの手料理だった。', ['夕飯はお父さんの手料理だった。']),
    ('お姉さんからの手紙がうれしかった。まだ返事は書けていない。',
     ['お姉さんからの手紙がうれしかった。まだ返事は書けていない。']),
    ('お兄さんが迎えに来てくれて、ほっとした', ['お兄さんが迎えに来てくれて、ほっとした']),
    ('お母さんが「もう遅いよ。\n明日でいいよ」って笑った。\n少し救われた。',
     ['お母さんが「もう遅いよ。明日でいいよ」って笑った。', '少し救われた。']),
    ('苦手なことが少し減った。\n（まだ全部を\n好きにはなれないけど）',
     ['苦手なことが少し減った。', '（まだ全部を　好きにはなれないけど）']),
    ('「今日こそ\n歩こう」と思った。\nやっぱり歩けなかった。',
     ['「今日こそ　歩こう」と思った。', 'やっぱり歩けなかった。']),
)
_ADVERB_NOTES = (
    '今日もちゃんとご飯を食べた', '明日もちゃんと起きたい', '昨日もちゃんと眠れた',
    '今度こそちゃんと気持ちを伝えたい', '自分の気持ちをもっとちゃんと聞きたい',
    '今ならちゃんと話せる気がする', '次はもう少しちゃんと準備したい',
    '今年こそちゃんと日記を続けたい', '昨日よりちゃんと眠れた',
)


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo,expected', [*_QUOTED_NOTES, *((memo, [memo]) for memo in _ADVERB_NOTES),
    *((memo, [memo]) for memo in (
        'お茶の席で会話が途切れた。その静けさが心地よかった。',
        '庭にまた枝が落ちてる。前にもここでつまずいた。片付けてほしいな。',
    ))])
def test_reread_preserves_quoted_and_ordinary_expressions(
        saved_piece_visual_db, monkeypatch, consent, tier, memo, expected):
    action = '別の場所で見本さんと会った。連絡先は sample@example.invalid。'
    db = saved_piece_visual_db
    state = _saved(db, monkeypatch, tier, memo, action)
    consent(state['owner'])

    def no_model(*args, **kwargs):
        pytest.fail('The complete original thought can be composed locally')

    monkeypatch.setattr('piece_model_source.application_piece_model_source', no_model)
    result = _finish_saved_request(db, monkeypatch, state, fixed_image_format=True, expected_piece_author_calls=0)
    assert result['original']['memo'] == memo and result['original']['memo_action'] == action
    assert result['preview']['safety_state'] == result['detail']['content_status'] == 'ready'
    assert result['detail']['visibility_scope'] == 'private'
    assert result['detail']['content_payload']['body_blocks'] == expected
    assert result['preview']['piece_text'] == result['detail']['piece_text'] == '\n\n'.join(expected)
    assert result['source_unchanged'] and result['emlis_unchanged'] and result['quota_consumptions'] == 1


@pytest.mark.parametrize('memo', [
    '「帰ろう。\n明日また来よう』', '「ひと息\n（ついて」みよう）', '本当に"大切なのかな',
    '「明日"こそ\nやろう」"', '「手紙を。\n見本さんに渡したよ」', '「ミ\nカさんと遊んだ」',
    '「連絡はsample@\nexample.invalidまで」', '本名は"星見ひかる"', '友達の「三角\n晴代」が来た',
    '名前は"みか"。', '名前は"さくら"だって。', '本名は「あお\nい」。',
    '「ここからは公\n開しないで」', '「誰にも\n言わないで」と言われた。',
    'お母さんが妊娠中だと聞いた。', 'お兄さんが肝炎で入院した', 'お母さんの勤務先は見本企画',
    'お母さんが「電話番号は０９０\n１２３４５６７８」と言った。', 'お父さんの本名は「三角晴代」',
    '今日はお母さんと見本さんに会った', '今日はお母さんと三角くんに会った', '架空お父さんに連絡した。',
    'お兄さんは犯罪者だ。', 'お姉さんが「また今度」と言った。\n連絡先はsample@example.invalid',
    'みかちゃんと話した', 'くみちゃんと遊んだ', '田中ちゃんと歩いた', '今日は友達の花ちゃんと昼食を食べた',
    '今日ももちゃんと公園に行った', 'ももちゃんと映画を見た', '友達のももちゃんと遊んだ',
    '今日もちゃんと見本ちゃんと話せた', '今度こそちゃんと友達の見本さんに言いたい',
])
def test_grouping_or_family_terms_never_excuse_an_unsafe_or_unbalanced_note(memo):
    assert _note(memo) is None


@pytest.mark.parametrize('memo', [
    'お母さんと三角晴代に会った。', '今日もちゃんと三角晴代に挨拶した。', '今日は"三角晴代"と話した。',
    '「『三角\n晴代』に会えた」と聞いた。', '「三角晴代が\n来たよ」と言われた。',
    '「三角晴代です。\nお久しぶり」と返事が来た。', 'お兄さんが「私は三角晴代です。\nよろしく」と言った。',
    'お母さんの会社は見本商事。', 'お母さんは"ミカ"と呼ばれている。',
    'お父さんのことを"山田太郎"と紹介した。', '今日はお母さんと友達の三角に会えた。',
    '「ミカ\nと会ったよ」と言われた。', '「友達のゆ\nいと話した」と聞いた。',
    '「『三角晴代』に\n連絡した」と言った。', '今日もちゃんと星見ひかるに連絡した。',
])
def test_reflow_does_not_publish_unlabelled_names(memo):
    assert _note(memo) is None


@pytest.mark.parametrize('memo', [
    '今日もちゃんと話せた。', '今度こそちゃんと友人に会いたい', 'お母さんと楽しく話した。',
    '今ならちゃんと素直に話せる気がする', '今日もちゃんと家族に電話した。',
    '今ならちゃんと「運動不足です」と言える。', 'お父さんの会社は休みだった。',
    '「自己紹介は、\n緊張する」って言っていた。', '「クリスマスが\n来たよ」って笑った。',
])
def test_ordinary_words_in_new_layouts_are_not_names(memo):
    assert _note(memo) is not None


@pytest.mark.parametrize('memo', [
    '三角晴代と明日どこ行こ。', '三角晴代と何しよっかな。', '三角\n晴代と明日どこ行こう？',
    '三角晴代 と 何しよう', '「星見あおい」と一緒に、何食べようかな！', '見本太郎と週末はどこへ行く？',
])
def test_joint_choices_keep_the_identifying_companion_out_of_the_visible_text(memo):
    from piece_v2_submitted_note import private_choice_companion, visible_private_detail
    assert private_choice_companion(memo)
    assert visible_private_detail(memo)
    assert _note(memo) is None


@pytest.mark.parametrize('memo', [
    '今日は何食べようかな。', '明日どこ行こ？', '家族と明日どこ行こう。', 'お母さんと何しようかな',
    '今日友達と何しよう？', 'クラスメイトと明日どこ行こ。', 'あしたは何しよっかな。', '友だちと何をしようかな。',
])
def test_joint_choice_without_a_name_keeps_its_existing_path(memo):
    from piece_v2_submitted_note import private_choice_companion
    assert not private_choice_companion(memo)


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo', ['三角晴代と明日どこ行こ。', '三角晴代と何しよっかな。'])
def test_alternate_literal_candidate_cannot_bypass_the_companion_check(tier, memo):
    import asyncio

    from piece_v2_contract import canonical_json_bytes, canonical_sha256_hex
    from piece_v2_preview_service import PiecePreviewService
    from piece_v2_safety_review import review_prepared_original
    from test_b05b_piece_visual_change import Adapter, request

    adapter = Adapter(tier)
    saved = adapter.handoff.original
    row = dict(saved.original_payload(), memo=memo, memo_action='')
    saved = replace(saved, record_commitment='sha256:' + canonical_sha256_hex(row),
                    _original_json=canonical_json_bytes(row))
    adapter.handoff = replace(adapter.handoff, original=saved)
    preview = PiecePreviewService(source_adapter=adapter)
    prepared = asyncio.run(preview.prepare_original(None, request(adapter.handoff)))
    assert prepared.artifact_payload()['piece_text'] == memo
    assert asyncio.run(review_prepared_original(prepared)) == 'blocked'


@pytest.mark.parametrize('memo', [
    '長い一日だった。あの沈黙が好き。',
    '言葉が途切れなかった。その沈黙が怖い。',
    '会話が途切れた。あの人が気になる。',
    '会話が途切れた。あの沈黙が好き。あの頃を思い出した。',
    '会話が途切れた。あの沈黙が怖い。佐藤はまだ話さない。',
    '公園で会話が途切れた。その沈黙が好き。太田さんもそう言った。',
    '散歩した。ここでつまずいた。',
    '公園に寄って駅に出た。ここで休んだ。',
    '公園に田中太郎がいた。ここでいつも会う。',
    '庭で少し休んだ。ここでミナに会った。',
    '庭に枝が落ちてる。前にもここでつまずいた。連絡先は test@example.invalid。',
])
def test_place_or_pause_does_not_identify_another_subject(memo):
    assert _note(memo) is None


@pytest.mark.parametrize('memo', [
    '公園で遊んだ。ここで凛と遊んだ。',
    '話が途切れた。あの沈黙が好きだ。あやかが笑った。',
    '本を読んだ。\n父に聞いた。\nその本を井上に貸した。\n読んでほしい。',
    '庭で待った。ここで結\n衣と会った。',
    '校門で\u3000ひ な が手を振った。',
    'その本を﨑山に貸した。',
    'カードをＲｉｎに手渡した。',
    'ここでシュウが迎えに来た。',
    '秀樹から返信があった。', '正子にだけは\n伝えられた。', 'シュンにも見せたい。',
    'いつか、果歩からノートを借りた。', '眠る前\n圭が助けてくれた。', '明日\n乃木にだけは話せる。',
    'レオが机を運んでくれた。', '卓に道を教わった。', 'エリが喜んだ。',
    '駅でほのかと待ち合わせた。', 'ノートを渡辺にそっと渡した。',
    '屋上で律が小さく手を振った。',
])
def test_unlabelled_participant_cannot_be_released(memo):
    from piece_v2_submitted_note import private_piece_disclosure
    from piece_public_read_service import _disclosable_posts

    assert _note(memo) is None
    assert private_piece_disclosure(memo)
    normal = {'body': '今日は友達と遊んだ。'}
    assert _disclosable_posts([{'body': memo}, normal]) == [normal]


@pytest.mark.parametrize('memo', [
    '公園で遊んだ。ここで犬と遊んだ。', '庭で休んだ。ここでみんなと会った。',
    'その本を課長に渡した。', '妹が手を振った。', '友だちが笑った。',
    'おばちゃんが笑った。', 'ここでまた同僚に相談できた。', '図書館から本を借りた。', '家族から電話があった。',
    'どこからもらった資料かな。', '姉にだけは話せる。', 'おばあちゃんの手紙。',
    'みなさんの気持ち。', '赤ちゃんが泣いた。', '店員さんに声をかけた。',
    'ふたりと会うとほっとする。', 'やっと会えた。', '週末に渡し船が動く。',
    '荷物を先に渡した。', '坂を下りたら膝が笑った。', '今朝は笑った。',
    'だれかと遊びたい。', 'ここでふと会った。', '家族と食事をした。',
    '私は父から洗濯と買い物を頼まれた。', '今日は同僚と遊んだ。', '朝に手渡した。', '図書館で友人と会った。',
])
def test_joint_activity_or_handoff_without_a_name_remains_visible(memo):
    from piece_v2_submitted_note import private_piece_disclosure
    from piece_public_read_service import _disclosable_posts

    assert not private_piece_disclosure(memo)
    assert _disclosable_posts([{'body': memo}]) == [{'body': memo}]


@pytest.mark.parametrize('tier, memo', [
    ('free', '公園で遊んだ。ここで凛と遊んだ。'),
    ('plus', '話が途切れた。あの沈黙が好きだ。あやかが笑った。'),
    ('premium', '本を読んだ。\n父に聞いた。\nその本を井上に貸した。\n読んでほしい。'),
    ('free', '菜々に自転車を直してもらった'),
    ('plus', '窓際が好きなのを覚えていてくれた。\nミズキが私の分も取ってくれた'),
    ('premium', '寒そうにしていたあきらに\nマフラーを巻いてあげた'),
    ('free', 'さおりの水筒を見たら\n朝の言い合いを思い出した'),
    ('plus', '帰ったら\n蓮が片付けを済ませてくれていた'),
])
def test_identifying_participant_stays_out_of_fallback_and_quota(
        saved_piece_visual_db, monkeypatch, consent, tier, memo):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE
    from piece_v2_contract import PieceContractError
    from test_b05_piece_model_saved_pipeline import _provider

    db = saved_piece_visual_db
    state = _saved(db, monkeypatch, tier, memo, '庭で休んだ。')
    consent(state['owner'])
    _provider(monkeypatch, state['case_id'], memo.splitlines(),
              realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    with pytest.raises(PieceContractError) as exc:
        _finish_saved_request(db, monkeypatch, state, fixed_image_format=True)
    assert str(exc.value) in ('PIECE_SAFETY_UNAVAILABLE', 'PIECE_SOURCE_NOT_ELIGIBLE')
    assert db.query('SELECT piece_id FROM public.piece_quota_consumptions WHERE owner_user_id=$1',
                    [state['owner']])['rows'] == []


@pytest.mark.parametrize('memo', [
    '広場で\n菜月を見かけて声をかけた。', '待ち合わせの店で、蒼も先に着いた。',
    '試合でツバサにやっと勝てた。', 'そう優斗に言われた。', 'けいこの紹介で始めた。',
])
def test_additional_participants(memo):
    from piece_v2_submitted_note import private_piece_disclosure
    assert private_piece_disclosure(memo)


@pytest.mark.parametrize('memo', [
    '窓から虹を見かけた。', '公園で猫を見かけて声をかけた。', '父の勧めで始めた。',
    '待ち合わせに遅れそう。電車がまだ着いてない。', '先輩に誘われた。', '誘惑に負けた。',
    '早く寝ようと思ったのに、眠気に勝った。', '姉にそう言われた。', '待ち合わせの時間に妹が着いた。',
    '試合に勝ったけれど、少し寂しい。', '大会の決勝に負けた。', '友達から映画に誘われた。', '試合で緊張に負けた。', '母から散歩に誘われた。', 'そう先生に尋ねられた。',
    '上司に仕事を頼まれた。', '家に荷物が到着した。', '新しい店を見つけた。',
])
def test_no_person_inferred_from_sighting_result_or_arrival(memo):
    from piece_v2_submitted_note import private_piece_disclosure
    assert not private_piece_disclosure(memo)


@pytest.mark.parametrize('memo', [
    '駅で直人に偶然会った。', '校門の前で\n涼に久々に会えた。',
    'ハルが編んだ帽子をもらった。', '教室で、薫が縫った服を見た。',
    'よしのが初めて跳び箱に成功。\n得意げに笑っていた。',
    '実家で\nユウが一輪車に成功\n照れてすぐ降りた。',
])
def test_named_encounter_maker_or_personal_achievement(memo):
    from piece_v2_submitted_note import private_piece_disclosure
    assert private_piece_disclosure(memo)
    assert _note(memo) is None


@pytest.mark.parametrize('memo', [
    '病院で看護師さんに会った。', '店員さんに会いに行く。', '著者が書いた本を読んだ。',
    '駅で駅員さんに会えた。', '山で鹿にばったり会った。', '森で鳥に偶然会った。',
    '公園で姪に偶然会った。', '駅で担任にばったり会った。', '久しぶりに会った。',
    'パン屋が焼いたパンの香り。', '家族が編んだ手袋。', 'お母さんに会いたい。',
    '印刷がやっと両面に成功した。', 'チームが初めて連覇に成功。みんな得意げだった。',
    '新しい機械がやっと試運転に成功。', '弟がやっと逆立ちに成功。褒めたら照れた。',
])
def test_encounter_or_result_without_a_named_actor(memo):
    from piece_v2_submitted_note import private_piece_disclosure
    assert not private_piece_disclosure(memo)


@pytest.mark.parametrize('memo', [
    '陽太が荷物を駅まで運んでくれた。', 'さきが笛を吹いてくれた。',
    '帰ってきたら　翔平が留守中に畑の水やりをしてくれた。',
    'お昼にソラから新居が決まったって返信が来た。',
    '直\n樹から\n犬が戻ったと連絡が来た。',
])
def test_local_sender_or_benefactor(memo):
    from piece_v2_submitted_note import private_piece_disclosure
    assert private_piece_disclosure(memo)
    assert _note(memo) is None


@pytest.mark.parametrize('memo', [
    '大雨が止んでくれた。', '時間が解決してくれた。', 'エアコンが動いてくれた。',
    '市役所から書類が届いたと連絡が来た。', '従姉妹が手紙を書いてくれた。',
    '天気が持ってくれた。', '雨が止んでくれた。', '薬が効いてくれた。',
    '駅員がホームまで案内してくれた。', '看護師が声をかけてくれた。', '同僚が助けてくれた。',
    '母が鍵を探してくれた。', '電車が待ってくれた。', '洗濯機が動いてくれた。',
    '会社から休みが決まったと連絡が来た。', 'クラスメイトが歌ってくれた。',
    '会場が変わったので、父が地図を送ってくれた。', '仕事が終わったら姉が迎えに来てくれた。',
    '準備が大変だったけど先生が手伝ってくれた。', '昼から降り続いていた雨が止んでくれた。',
    '朝から家族から仕事が終わったと連絡が来た。', '仕事が終わった。妹が弾いてくれた。',
])
def test_benefactive_requires_its_own_named_subject(memo):
    from piece_v2_submitted_note import private_piece_disclosure
    assert not private_piece_disclosure(memo)


@pytest.mark.parametrize('template,person,relationship', [
    ('券を忘れたら\n{}が予備の券をくれた', 'ナオキ', '友人'),
    ('帰ったら{}がコーヒーをくれた', 'Ｒｉｎ', '家族'),
    ('昨日は{}に自転車の鍵を探してもらった', '田中', '同僚'),
    ('昨日は{}に一緒に探してもらった', 'もえ', '先輩'),
    ('私が{}に靴ひもを結んであげた', '千秋', '弟'),
    ('駅で{}に代わりに受け取ってもらった', 'あずさ', '妹'),
    ('ほどけたところを\n{}に途中から直してもらった', '悠太', '友人'),
    ('{}に最初から説明してもらった', 'れいか', '上司'),
    ('閉店前に{}が後半から手伝ってくれた', 'ケント', '同僚'),
    ('{}に続きから読んであげた', '澄香', '妹'),
    ('途中から{}に手伝ってもらった', '真穂', '友人'),
    ('仕上げを{}に\n途中までやってもらった', 'りつこ', '姉'),
    ('{}に最後まで読んでもらった', '望美', '先生'),
    ('夕方に\n{}は一緒に財布を探してくれた', 'かずみ', '店員さん'),
    ('「大丈夫だよ」って\n{}から言われた', '夏帆', '同僚'),
    ('「お願いね」と{}に頼まれた', 'マサト', '部長'),
    ('{}の代わりに留守番をした', '裕太', '先輩'),
    ('{}と半分ずつにして\n大きい方を譲ってくれた', 'カレン', '友人'),
    ('試合を控えた{}のために\n夜まで練習に付き合った', 'はるか', 'いとこ'),
    ('寒そうにしていた{}に\n私の上着を掛けてあげた', '和\n也', '子犬'),
    ('起きたばかりの{}にりんごを切ってあげた', 'ゆうき', '弟'),
    ('{}が私の分も予約してくれた\n窓際が好きなのを覚えてくれていた', 'ユ リ', '友達'),
    ('{}が私の分も予約してくれた\n窓が好きなのを覚えてくれていた', 'ユ リ', '友達'),
    ('やっぱり{}が喜ぶ本がいいな。', 'ユウ', '祖父'),
    ('{}さんにお礼を伝えた。', '朝美', '駅員'),
    ('{}ちゃんの描いた絵を見た。', 'まい', 'お姉'),
    ('迎えに来た{}に\n預かった本を返した。', '真由', '母'),
    ('公園で{}と別れたあとに図書館に寄った。', 'なおこ', '姉'),
    ('買い物をしてたら\n{}から鍵が見つかったって電話\n明日は休みだ。', 'ちさと', '妹'),
    ('工房で{}に\n陶器の磨き方を教わった。', '洋介', '父'),
])
def test_benefactor_or_recipient_is_protected_across_layouts(template, person, relationship):
    from piece_public_read_service import _disclosable_posts
    from piece_v2_submitted_note import private_piece_disclosure
    for sep in ('\n', '　', ''):
        named = template.format(person).replace('\n', sep)
        anonymous = template.format(relationship).replace('\n', sep)
        assert private_piece_disclosure(named)
        assert not private_piece_disclosure(anonymous)
        assert _disclosable_posts([{'body': named}, {'body': anonymous}]) == [{'body': anonymous}]
        assert _note(named) is None


@pytest.mark.parametrize('memo', [
    '祖母が私の分も取ってくれた。通路側が好きなのを覚えてくれていた。',
    '外で震えていた子犬に上着を掛けてあげた。', '学校のために荷物を運んであげた。',
    '夜中に電球を替えてもらった。', '日陰に鉢を移してあげた。',
    'おじさんが道を教えてくれた。', 'さっきいとこに荷物を持ってもらった。',
    '駅員さんが道を教えてくれた。', 'みんなのために弁当を作ってあげた。',
    'ここでわたしに本を読んでくれた。', '先生のために準備を手伝った。',
    '撮影のために練習に付き合った。', '支度が終わったら弟に帽子をかぶせてあげた。',
    '黒板に字を書いてもらった。', '背中に絵を描いてもらった。', '屋根に旗を立ててもらった。',
    '落とした手帳\n同僚が拾ってくれた。', 'なくした傘友人が預かってくれた。',
    '午前中に途中から直してもらった。', '教室に最初から来てもらった。',
    '準備が途中から大変だったから手伝ってくれた。', '時間がないから直してもらった。',
    '「大丈夫」って以前から言われた。', '「すごい」って大勢から言われた。',
    '荷造りはまだ。仕事は一緒にやってくれた。', '家事は手伝ってくれた。',
    '弁当は私の分も作ってくれた。', '当番に途中から入ってもらった。',
    '旅行の代わりに店番をした。', '牛乳の代わりに豆乳を使った。',
    '牛乳と半分ずつにした。', '朝から先輩と半分ずつにした。',
    'どっちに座って将棋を教わったんだっけ。', '祖母に本の読み方を教わった。',
])
def test_a_benefactive_does_not_make_a_time_location_or_role_a_name(memo):
    from piece_v2_submitted_note import private_piece_disclosure
    assert not private_piece_disclosure(memo)


@pytest.mark.parametrize('separator', ['\n', '　', ' '])
def test_recheck_saved_spacing_before_a_sharing_partner(separator):
    from piece_v2_submitted_note import private_piece_disclosure
    memo = f'拾った貝殻{separator}ヒロと半分ずつにした\n大きい方を譲ってくれた。'
    assert private_piece_disclosure(memo)
    assert not private_piece_disclosure(memo.replace('ヒロ', '友人'))


@pytest.mark.parametrize('template,person,relationship', [
    ('食卓で\n{}のカップを見たら昨日の言い合いを思い出した', 'あやの', '姉'),
    ('帰りに\n{}の青い手袋を返した', '夏樹', '同期'),
    ('{}の楽譜に書き込みがあった', 'マサキ', '先生'),
    ('{}の日記帳をそっと閉じた', '澄', '妹'),
    ('昨日は\n{}が片付けを済ませてくれた', '渚', '妻'),
    ('{}がお茶をいれてくれた', '翼', '夫'),
    ('{}が財布を見つけてくれた', '恵', '店員'),
    ('{}は最後まで待ってくれた', '律', '友達'),
    ('ここで{}に頼るのは悔しい', 'ゆうと', '先輩'),
    ('ふと、{}の声が聞きたくなった。', 'ゆかり', '祖母'),
    ('重たい荷物を\n{}が部屋まで運んでくれた', '蒼', '父'),
    ('降り出した雨の中で\n{}が傘を差し出してくれた', '光', '先輩'),
    ('{}の緑色のサインペンを借りた', '涼香', '同級生'),
    ('{}の色あせたリュック\nあの頃は大きく見えたのに今は小さい', 'あずみ', '弟'),
    ('{}の古いジャケット\n私も同じものを着ていた', 'リョウ', '友人'),
])
def test_named_owner_or_helper_requires_personal_context(template, person, relationship):
    from piece_public_read_service import _disclosable_posts
    from piece_v2_submitted_note import private_piece_disclosure
    for sep in ('\n', '　', ''):
        named = template.format(person).replace('\n', sep)
        anonymous = template.format(relationship).replace('\n', sep)
        assert private_piece_disclosure(named)
        assert not private_piece_disclosure(anonymous)
        assert _note(named) is None
        assert _disclosable_posts([{'body': named}, {'body': anonymous}]) == [{'body': anonymous}]


@pytest.mark.parametrize('memo', [
    '陶器のカップを見て昨日のけんかを思い出した。', '青色の傘を返した。', '花柄の手帳を開いた。',
    '水玉の手袋を探しに行った。', '自転車の鍵を探していた。', 'この前のノートを読んだ。',
    '駅の傘を借りた。', '玄関の靴を探した。', '先輩のマグカップを見たら昨日のことを思い出した。',
    '空のコップを渡した。', '子どもの傘を届けた。', '祖父の日記を読んだ。',
    '家族の声が聞きたい。', '小鳥の声が聞きたい。', '虫の声が聞きたい。',
    '機械に頼るのは気が引ける。', '地図に頼るしかない。', 'おとうとに頼るのは嫌だ。',
    '風が洗濯物を乾かしてくれた。', '花がやっと咲いてくれた。', '薬が効いてくれた。',
    '雨が降ってくれた。', '娘が家事を済ませてくれた。', 'バスは最後まで待ってくれた。',
    '作業をしていたら\n君の声が聞きたくなった。', 'この前の手帳を開いた。',
    '雨を傘が防いでくれた。', '手袋を風が運んでくれた。', '洗濯物を母が畳んでくれた。',
    '冬用の古いジャケット。私も似たのを着ていた。', '水玉の青いバッグを返した。',
    '以前の写真を眺めた。あの頃は大きく見えたのに今は小さい。',
])
def test_ordinary_modifiers_and_natural_events_are_not_named_people(memo):
    from piece_v2_submitted_note import private_piece_disclosure
    assert not private_piece_disclosure(memo)
