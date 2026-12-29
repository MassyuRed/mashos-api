"""A change of date, an intended action and a judgment must stay distinct."""

import json

import pytest
import test_b05_diary_meeting as meeting
from piece_v2_submitted_note import saved_submitted_note
from test_b05_diary_meeting import _finish_saved_request, _request, _saved

consent = meeting.consent
saved_piece_db = meeting.saved_piece_db
saved_piece_visual_db = meeting.saved_piece_visual_db

_TIERS = ('free', 'plus', 'premium')
_SAVED = (
    '今朝は疲れていた。\n授業を休んだ。\nこれでよかったのかも。',
    '昨日は会議を休んだ。訂正、休んだのは今朝だった。それでよかったのかも。',
    '練習に行くつもりだった。結局、休んだ。これでよかったのかな？',
    '朝は掃除した。昼に洗濯した。夕方は散歩した。今日はこれでよし！',
    '朝からしんどい。仕事を休んだ。これでよかったのかな。まだ少し迷ってる。',
    '昨日は疲れてた。今朝はまだ眠かった。授業を休んだ。これでよかったのかもしれない。',
    '練習には行った。仕事も終わった。これでやっと眠れる。',
    '今日は疲れていたので、授業を休んだ。これでよかったのかな？',
    '今日は授業を休んだ。これでよかったのかな？まだ迷ってる。',
    '会議に出た。訂正、会議に出たのは昨日だ。これでよかったのかな。',
)
_CASES = (
    '今朝は疲れていた。授業を休んだ。これでよかったのかも。',
    '昨日はずっと眠かった。今日は練習を休んだ。これでよかったのかな？',
    '朝からしんどかった。仕事を早めに切り上げた。それでよかったと思う。',
    '今日は疲れた。だから誘いを断った。これでよかったのかな。',
    '昨日は迷っていた。今日は参加を見送った。これでよかったのかな。',
    '少し悩んだ。でも、今回は予約を取り消した。これでよかったんだ。',
    '昨夜は眠れなかった。今日は会議を欠席した。これでよかったと思いたい。',
    '仕事が終わった。疲れた。今日はこれでおしまい。',
    '朝から疲れていた。やっと宿題を終えた。これで休めそう。',
    '迷った。だけど、今回は断った。それでよかったと思う。',
    '宿題を終えた。洗濯もした。これでやっと休める！',
    '掃除した。洗濯した。今日はこれで十分。',
    '授業を休んだ。予約をキャンセルした。今日はこれでおしまい。',
    '仕事を終えた。報告書を送った。これでやっと眠れる。',
    '誘いを断るつもりだった。でも、結局引き受けた。これでよかったのかな。',
    '昨日、仕事を断った。いや、断ったのは一昨日だ。これでよかったのかな。',
    '今朝は授業を休んだ。正確には、休んだのは昨日だ。それでよかったと思う。',
    '朝に宿題を終えた。いや、終えたのは昼だ。これでようやく休める。',
    '手伝いを引き受けた。いや、引き受けたのは昨日だった。これでよかったのかな。',
    '会議に出た。訂正、出たのは昨日だった。これでよかったのかな。',
    '朝は出かけるつもりだった。結局、家に帰った。それでよかったと思いたい。',
    '練習に行こうと思っていた。だけど、結局行かなかった。これでよかったのかも。',
    '昨日は会議に出ようと思っていた。今日は会議を欠席した。これで良かったのかな？',
    '断ろうと思っていた。けど、引き受けた。これでよかったんだ。',
    '予約を変更する予定だった。でも、結局予約を取り消した。これで良かったと思う。',
    '昨日は参加するつもりだった。今日は参加を見送った。それでよかったのかな。',
    '夜は早く寝るつもりだった。けど、残業した。これでよかったのかな。',
    '今朝は迷った。でも休んだ。これでよかったんだ。おやすみ。',
    '仕事を終えた。掃除もした。疲れた。これでようやく一息つける。',
    '昨夜はあまり眠れなかった。少し迷った。今日は会社を休んだ。これでよかったのかな。',
    '今朝は疲れていた。授業を休んだ。今日はこれで十分。おやすみ。',
    '朝から眠い。仕事を切り上げた。これで休めるかな？',
    '朝は洗濯した。午後は掃除した。今日はこれで十分。続きは明日。',
    '授業を休んだ。これでよかったのかな。まだ迷っている。',
    '昨日は会議を休んだ。それでよかったのかな。今もわからない。',
    '宿題を終わらせた。これでやっと寝られる！おやすみ。',
    '今日は授業を休んだ。練習も休んだ。今日はこれで終わり。',
    '今朝は疲れていた。昨日の誘いを断った。これでよかったのかも。',
    '今日は朝から疲れていた。結局、残業を断った。これでよかったのかな。',
    '朝からしんどかったから、仕事を休んだ。これでよかったのかな。',
    '昨日は眠れなかったので、今日は練習を休んだ。それでいいと思う。',
    '朝は疲れてたから、誘いを断った。これでよかったのか、まだわからない。',
    '仕事を休むつもりだったけど、結局出た。これでよかったのかな。',
    '授業に出ようと思っていたけど、結局欠席した。それでよかったんだ。',
    'ずっと迷っていたけど、最後は断った。これでよかったのかな。',
    '少し悩んだけど今回は見送った。これでよかったと思う。',
    '朝から不安だった。参加を見送った。それでよかったのかな？今もわからない。',
    '朝は練習に出た。いや、出たのは昨日の朝だった。これでよかったのかな。',
    '今朝は迷っていた。とはいえ、参加を見送った。本当にこれでよかったのかな？',
    '昨日は授業を休んだ。これで本当によかったのかな。',
    '昨日は友人の誘いを断った。本当にそれでよかったんだろうか。',
    '今朝は体が重かった。結局仕事を休んだ。それでよかったんだと思う。',
    '寝不足だった。練習を休んだ。これでよかったのかも。',
    '昨日は会議を欠席した。これでよかったのか、まだ少し迷っている。',
    'ずっと誘いを断るつもりだった。今日は誘いを断った。やっぱりこれでよかった。',
    '掃除をした。洗濯もした。これでやっとひと息つける！',
    '今朝は気分が重かった。授業を欠席した。これでよかったんだろうか。',
    '朝は台所を片付けた。夕方は洗濯物を取り込んだ。今日はこれでよし。',
    '朝は仕事をした。夕方は家事をした。今日はこれでおしまい。',
    '家事を済ませた。これでやっと休めるかな？おやすみ。',
)


@pytest.mark.parametrize('tier', _TIERS)
@pytest.mark.parametrize('memo', _SAVED + _CASES)
def test_reflection_preserves_the_entire_memo(tier, memo):
    note = saved_submitted_note(_request(memo, None, tier).source)
    assert note is not None
    assert note.body_blocks == tuple(memo.splitlines())
    assert note.piece_text == '\n\n'.join(memo.splitlines())


@pytest.mark.parametrize('tier', _TIERS)
@pytest.mark.parametrize('memo', _SAVED)
@pytest.mark.parametrize('action', ('', '訂正、授業に出た。仕事は休まなかった。宛先は sample@example.invalid。'))
def test_reread_cannot_take_the_decision_or_revision_from_the_action_field(
        saved_piece_visual_db, monkeypatch, consent, tier, memo, action):
    db = saved_piece_visual_db
    state = _saved(db, monkeypatch, tier, memo, action)
    consent(state['owner'])

    def no_model(*args, **kwargs):
        pytest.fail('The complete reflection needs no new writing')

    monkeypatch.setattr('piece_model_source.application_piece_model_source', no_model)
    monkeypatch.setattr('piece_model_source.call_piece_model_source', no_model)
    result = _finish_saved_request(db, monkeypatch, state, fixed_image_format=True, expected_piece_author_calls=0)
    assert result['original']['memo'] == memo and result['original']['memo_action'] == action
    assert result['detail']['content_payload']['body_blocks'] == memo.splitlines()
    assert result['preview']['piece_text'] == result['detail']['piece_text'] == '\n\n'.join(memo.splitlines())
    assert result['preview']['safety_state'] == result['detail']['content_status'] == 'ready'
    assert result['preview']['visibility_scope'] == result['detail']['visibility_scope'] == 'private'
    for screen in ('preview', 'replay', 'save', 'detail'):
        assert 'sample@example.invalid' not in json.dumps(result[screen], ensure_ascii=False)
    assert result['source_unchanged'] and result['emlis_unchanged'] and result['quota_consumptions'] == 1


@pytest.mark.parametrize('memo', [
    '今朝は疲れていた。これでよかったのかも。',
    '昨日は断った。今日は引き受けた。これでよかったのかな。',
    '今日は授業を休んだ。練習も休んだ。これでよかったのかな。',
    '授業を休んだ。今日の会議を欠席した。いや、欠席したのは昨日だ。これでよかったのかな。',
    '仕事を断った。いや、断ろうと思っただけだ。これでよかったのかも。',
    '誘いを断った。いや、断るつもりだっただけ。これでよかったのかな。',
    '仕事を断った。いや、引き受けたのは昨日だ。これでよかったのかな。',
    '昨日は授業を休んだ。訂正、友達が休んだのは今朝だった。それでよかったのかも。',
    '授業を休んだ。訂正、休んだのは昨日だ。訂正、休んだのは今日だ。これでよかったのかな。',
    '昨日は仕事を休むつもりだった。今朝は迷っていた。これでよかったのかな。',
    '今朝は疲れていた。あれを断った。これでよかったのかも。',
    '今朝は疲れていた。友人は授業を休んだ。これでよかったのかも。',
    '昨日は疲れていた。母は仕事を休んだ。これでやっと休める。',
    '今朝は疲れていた。授業を休んだ？これでよかったのかも。',
    '朝は掃除した。友人は洗濯した。今日はこれで十分。',
    '今日は会議に出た。昨日の友人の本名は見本。これでやっと休める。',
    '昨日は疲れていた。今日は見本さんの誘いを断った。これでよかったのかな。',
    '今日は朝から眠い。仕事を休んだ。これでよかったのかな。誰にも言わないで。',
    '迷っていた。今日は参加を見送った。これでよかったのかな。連絡はsample@example.invalid。',
    '昨日は寝た。今日は授業を休んだ。これでようやく。',
    '練習に出た。訂正、会議に出たのは昨夜だ。これでよかったのかな。',
    '参加を見送った。いや、送ったのは先週だ。これでよかったのかな。',
    '今日は授業を休んだ？これでよかったのかな？まだ迷ってる。',
    '朝は眠かった？授業を休んだ。それでよかったと思う。',
    '昨日は悩んだけど、友人が仕事を断った。本当にこれでよかったのかな。',
    '昨日は断ったけど、今日は引き受けた。これでよかったのかな。',
    '今朝は手が重かったので、あの人に頼んだ。これでよかったのかも。',
    '迷っていたので、これでよかったと思う。',
    '少し悩んだので、断った。これでよかったのかな？今も。',
    '今日は仕事を休んだ。これでよかったのかな？今も見本さんが迷っている。',
])
def test_no_invented_antecedent_or_unchecked_sentence(memo):
    assert saved_submitted_note(_request(memo, None, 'free').source) is None
