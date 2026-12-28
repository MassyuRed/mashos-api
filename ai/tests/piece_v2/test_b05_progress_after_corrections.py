"""A report of what happened must still agree with the *last* reply."""
import pytest
import test_b05_answer_and_progress as progress
from cocolon_meaning_experience_engine.piece_consultation_episode import (
    saved_request_and_reply,
)
from piece_v2_contract import PieceContractError
from test_b05_task_outcomes import AFTER, BEFORE
from test_piece_later_replies import _make_piece, _request

consent = progress.consent
saved_piece_db = progress.saved_piece_db
saved_piece_visual_db = progress.saved_piece_visual_db


CASES = (
    ('先生から展示と片付けを頼まれた。',
     'どちらも引き受けた。展示は終わった。片付けはまだ途中だ。'),
    ('同僚から記録と配布を頼まれた。',
     '記録は引き受けた。配布は断った。記録は済ませた。'),
    ('姉から買い物と料理を頼まれた。',
     '料理は保留した。買い物は引き受けた。買い物はもう終わった。'),
    ('私は同僚から見積書の作成と確認を頼まれた。',
     'どちらも引き受けた。訂正、引き受けたのは作成だけで、確認は断った。作成は済ませた。'),
    ('私は友人から演奏と撮影を頼まれた。',
     '演奏は断った。撮影は引き受けた。訂正、演奏は断ったのではなく、引き受けた。撮影も演奏も終わった。'),
    ('私は友人から演奏と撮影を頼まれた。',
     '演奏は断った。撮影は引き受けた。訂正、断ったのは演奏ではなく撮影だった。演奏は引き受けた。演奏は終わった。'),
    ('私は同僚から会議の司会と記録を頼まれた。',
     '司会は引き受けた。記録は断った。訂正、記録は断ったのではなく、返事を保留した。司会は終わった。'),
    ('私は友人から演奏と撮影を頼まれた。',
     '演奏と撮影を引き受けた。どちらも終わった。'),
    ('母から洗濯と買い出しを頼まれた。',
     'どちらも引き受けた。訂正、引き受けたのは洗濯だけで、買い出しは断った。洗濯は済ませた。'),
    ('私は先輩から録音と文字起こしを頼まれた。',
     '同僚が「録音なら手伝える」と言った。どちらも引き受けた。訂正、引き受けたのは録音だけで、文字起こしは断った。録音はもう終わった。'),
    ('私は姉から掃除と洗濯を頼まれた。',
     'どちらも引き受けた。訂正、洗濯は引き受けたのではなく、断った。掃除は終わった。洗濯は姉が済ませた。'),
    ('私は上司から資料の作成と送信を頼まれた。',
     '作成と送信を引き受けた。作成は済ませたけれど、送信は明日に回した。'),
    ('同僚から議事録の作成と共有を頼まれた。',
     '作成は終わった。共有はまだしていない。'),
    ('私は同僚から議事録の作成と共有を頼まれました。',
     'どちらも引き受けました。作成は終わりました。共有はまだしていません。'),
    ('先輩から作品の展示と撤収を頼まれました。',
     '展示は完了しました。撤収はこれからです。'),
    ('母に掃除と洗濯を頼まれました。',
     'どちらも引き受けました。掃除はまだ途中です。洗濯は明日に回しました。'),
)


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('index', range(len(CASES)))
@pytest.mark.parametrize('diary', [False, True])
def test_both_fields_keep_the_answer_and_the_outcome(
        saved_piece_visual_db, monkeypatch, consent, tier, index, diary):
    memo, action = CASES[index]
    progress.test_reported_progress_round_trip(
        saved_piece_visual_db, monkeypatch, consent, tier, memo, action, None, diary)


@pytest.mark.parametrize('index,old,new', [
    (0, '片付けはまだ途中だ。', ''),
    (1, '記録は済ませた。', '配布は済ませた。'),
    (1, '記録は済ませた。', '記録は弟が済ませた。'),
    (2, '買い物はもう終わった。', '料理はもう終わった。'),
    (3, '作成は済ませた。', '確認は済ませた。'),
    (3, '作成は済ませた。', '作成は済ませたらしい。'),
    (4, '撮影も演奏も終わった。', '撮影は終わった。'),
    (4, '演奏は断ったのではなく、', '撮影は断ったのではなく、'),
    (5, '演奏は終わった。', '撮影は終わった。'),
    (6, '司会は終わった。', '記録も司会も終わった。'),
    (7, '演奏と撮影を', '演奏と演奏を'),
    (8, '洗濯は済ませた。', '弟が洗濯を済ませた。'),
    (9, '録音はもう終わった。', '録音は同僚が済ませた。'),
    (10, '洗濯は姉が', '洗濯は私が'),
    (11, '作成と送信を', '印刷と送信を'),
    (12, '共有はまだしていない。', '共有はしていないそうだ。'),
    (12, '作成は終わった。', '作成は弟が済ませた。'),
    (13, '共有はまだしていません。', '共有はまだしていませんか。'),
    (14, '撤収はこれからです。', ''),
])
def test_unresolved_or_conflicting_assignments_still_fail(index, old, new):
    memo, action = CASES[index]
    assert old in action
    assert not saved_request_and_reply(memo, action.replace(old, new))


@pytest.mark.parametrize('index,old,new', [
    (1, '配布は断った。', ''),
    (3, '訂正、引き受けたのは作成だけで、確認は断った。', ''),
    (5, '演奏は終わった。', '撮影は終わった。'),
    (7, '演奏と撮影を', '撮影と演奏を'),
    (9, '同僚が', '先輩が'),
    (10, '洗濯は姉が', '洗濯は私が'),
    (11, '送信は明日に回した。', '送信も済ませた。'),
    (13, '共有はまだしていません。', '共有も済ませました。'),
])
def test_model_must_keep_the_correction_speaker_and_progress(index, old, new):
    memo, action = CASES[index]
    req = _request(BEFORE + memo + AFTER, action, 'premium')
    assert old in action
    with pytest.raises(PieceContractError):
        _make_piece(req, {'memo_0': memo, 'memo_action_1': action.replace(old, new)})
