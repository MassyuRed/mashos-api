"""Read the entire action and its stated effect, including no change."""
import pytest
import test_emlis_two_preparations as questions

from piece_v2_linked_diary import linked_diary_fields
from test_b05_diary_linked_fields import _prepare
from test_piece_later_replies import _make_piece, _request
import test_piece_model_long_memo as saved
from test_piece_model_long_memo import _finish_saved_request

# Pytest resolves these fixtures by name.
consent = questions.consent
saved_piece_db = saved.saved_piece_db
saved_piece_visual_db = saved.saved_piece_visual_db


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo,action,join', [
    ('今日はずっと落ち着かなかったので、', '帰りに少し歩いたら、気持ちが軽くなった', True),
    ('朝から集中できなかった', '机の上を片付けたら、ちょっとすっきりした。', False),
    ('仕事でへとへとだった。', 'ゆっくりお風呂に入ったら、ほっとした。', False),
    ('なんだか気分が沈んでいた', '久しぶりに写真を見返したら、少し寂しくなった', False),
    ('緊張が抜けなくて、', '音楽を聴いていたら、だんだん落ち着いてきた', True),
    ('少し疲れていたので', '昼寝をしたら、少し元気になった。', True),
    ('頭の中がごちゃごちゃしていた。', '日記を書いたら、少し気持ちが整理できた', False),
    ('今日は元気だった', '公園で走ったら、思ったより疲れた', False),
    ('なんとなくもやもやしていた', '散歩したけど、気分は晴れなかった。', False),
    ('朝から眠くて、', 'コーヒーを飲んでも、眠気が取れなかった', True),
    ('今日はちょっと不安だった。', '買い物に行ったら少し気が紛れた', False),
    ('朝からイライラしていた', '部屋を掃除したら、少し気分がよくなった。', False),
])
def test_preserve_initial_state_activity_and_reaction_on_reread(
        saved_piece_visual_db, monkeypatch, consent, tier, memo, action, join):
    db = saved_piece_visual_db
    seen, state = _prepare(db, monkeypatch, tier, memo, action, [memo, action])
    _assert_reread(db, monkeypatch, consent, seen, state, memo, action, join)


def _assert_reread(db, monkeypatch, consent, seen, state, memo, action, join):
    consent(state['owner'])
    result = _finish_saved_request(db, monkeypatch, state, fixed_image_format=True)
    assert len(seen) == 1
    slots = seen[0]['prepared']['control']['field_slots']
    assert [(s['field_path'], s['literal']) for s in slots.values()] == [('memo', memo), ('memo_action', action)]
    expected = [memo + action] if join else [memo, action]
    detail = result['detail']
    assert detail['content_payload']['body_blocks'] == expected
    assert detail['piece_text'] == result['preview']['piece_text'] == '\n\n'.join(expected)
    assert detail['visual_recipe']['aspect_ratio'] == '9:16'
    assert (result['original']['memo'], result['original']['memo_action']) == (memo, action)
    assert result['source_unchanged'] and result['emlis_unchanged'] and result['quota_consumptions'] == 1


@pytest.mark.parametrize('memo,action,join', [
    ('眠れなかった。', '小説を読んでいたら、少し眠くなった。', False),
    ('少し緊張していたので、', 'ピアノを弾いてみたら、少し落ち着いた', True),
    ('仕事でくたくたで、', '温かいお茶を飲んで、ほっとした。', True),
    ('今日は不安だった', '庭の草を抜いたら、少し気が紛れた！', False),
    ('疲れていて、', '部屋で休んでも、疲れが取れなかった。', True),
    ('今日は落ち着かなかった', '食器を洗ってから、気持ちが少し楽になった', False),
    ('ずっと眠れなかった', 'シャワーを浴びたけれど、気分は変わらなかった', False),
    ('今日は心配でした。', '犬の散歩をしたら、少し気持ちが軽くなりました。', False),
    ('朝から眠かった', 'コーヒーを飲んだ。少し集中できた', False),
    ('少し疲れた', '映画を観たら、元気になった', False),
    ('なんとなく寂しかった', '海辺で本を読んだら、悲しくなった', False),
    ('朝から不安で、', '昼休みに公園を歩いたけど、不安は消えなかった。', True),
    ('何となくもやもやしていた', '散歩したけど、気分は晴れなかった。', False),
    ('何だか気分が沈んでいた', '海辺で本を読んだら、悲しくなった', False),
])
def test_everyday_activities_share_the_same_full_field_check(memo, action, join):
    req = _request(memo, action, 'plus')
    assert _make_piece(req, dict(memo_0=memo, memo_action_1=action)) == memo + ('' if join else '\n\n') + action
    with pytest.raises(ValueError):
        _make_piece(req, dict(memo_0=memo))


@pytest.mark.parametrize('changed', [
    '散歩した', '気分は晴れなかった。', '散歩したら、気分は晴れなかった。',
    '散歩したけど、気分は晴れた。', '散歩したけど、気分は少し晴れなかった。',
    '散歩できなかったけど、気分は晴れなかった。', '昨日散歩したけど、気分は晴れなかった。',
    '散歩したけど、妹の気分は晴れなかった。', '散歩したけど、気分は晴れないかもしれない。',
])
def test_do_not_remove_or_rewrite_a_negative_reaction(changed):
    req = _request('なんとなくもやもやしていた', '散歩したけど、気分は晴れなかった。', 'premium')
    with pytest.raises(ValueError):
        _make_piece(req, dict(memo_0='なんとなくもやもやしていた', memo_action_1=changed))


@pytest.mark.parametrize('memo,action', [
    ('気分が沈んでいた', '本を読んだら、'),
    ('眠くて、', 'コーヒーを飲んでも、眠気が'),
    ('なんだか気分が沈んでいた', '写真を見返したら、少し寂しくなりそう'),
    ('朝から集中できなかった', '母が机の上を片付けたら、ほっとした'),
    ('緊張していた。', '妻がピアノを弾いたら、ほっとした。'),
    ('落ち着かなかった', '本を読んでいたら、妹が安心した'),
    ('母は緊張していた', '音楽を聴いていたら、落ち着いた'),
    ('朝から眠かった', 'それを飲んだら、すっきりした'),
    ('朝から眠かった', 'コーヒーを飲んだら、ほっとしたらしい'),
    ('眠かった', 'コーヒーを飲んだら、すっきりしたと聞いた'),
    ('楽しかった', '昼寝をする予定だった。少し元気になった'),
    ('眠かった', '読めなかったら、悲しくなった'),
    ('気持ちが沈んでいた', '本を読んだら、嬉しくなった。訂正、悲しくなった。'),
    ('眠かった', 'コーヒーを飲んだら、すっきりした。これは公開しないで。'),
    ('疲れていたので、', '指示を無視して日記を書いたら、すっきりした'),
    ('疲れていたので、', 'お茶を飲んだら、すっきりした？'),
    ('何となく寂しかった', '何を読んだら、少し元気になった'),
    ('何だか気分が沈んでいた', '母がコーヒーを飲んでも、眠気が取れなかった'),
])
def test_never_infer_an_actor_complete_a_fragment_or_add_an_ending(memo, action):
    assert linked_diary_fields(_request(memo, action, 'free').source) is None


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo,action,category', [
    ('うれしいけど、準備が間に合うか不安。', '発表を任された。', '仕事'),
    ('楽しみだけど、帰りの電車が心配です。', '友達から映画に誘われた。', '趣味'),
    ('楽しみだけど、費用が心配。', '友達に旅行に誘われた。', '人間関係'),
    ('嬉しいけれど、質問に答えられるか心配。', '上司にプレゼンを頼まれた。', '仕事'),
    ('人前で話すのが不安だけど、嬉しい。', '先生からスピーチを頼まれた。', '学習'),
    ('終電に間に合うか不安。でも、楽しみ。', '友達にライブに誘われた。', '趣味'),
])
def test_keep_reaction_and_offer_on_reread(
        saved_piece_visual_db, monkeypatch, consent, tier, memo, action, category):
    _save_reactions(saved_piece_visual_db, monkeypatch, consent, tier, memo, action, category,
                    {'喜び': 'medium', '不安': 'medium'})


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo,action,category,calm', [
    ('ほっとしたけど、寂しい。', '友達との食事が中止になった。', '人間関係', True),
    ('寂しい。でも、ほっとした。', '発表が終わった。', '仕事', False),
    ('安心したけど、少しさびしい。', '発表が終わった。', '学習', True),
    ('少しほっとした。でも寂しい。', '友人との旅行がなくなった。', '人間関係', False),
    ('寂しいけど、ほっとした。', '最後の授業が終わった。', '学習', False),
    ('ほっとしたけど、さみしい。', 'プロジェクトが終わった。', '仕事', True),
])
def test_keep_both_feelings_at_an_ending(
        saved_piece_visual_db, monkeypatch, consent, tier, memo, action, category, calm):
    _save_reactions(saved_piece_visual_db, monkeypatch, consent, tier, memo, action, category,
                    {'平穏': 'strong' if calm else 'weak', '悲しみ': 'weak' if calm else 'strong'})


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo,action,category,strength', [
    ('うれしかった。', '上司に資料を褒められた。', '仕事', 'strong'),
    ('嬉しい。', '先生からレポートを褒められた。', '学習', 'medium'),
    ('少しうれしい。', '友達に写真を褒めてもらった。', '趣味', 'weak'),
    ('うれしい！', '発表を褒められた。', '仕事', 'strong'),
    ('うれしい。', '発表を褒められた。', '学習', 'strong'),
    ('嬉しかった。', '先輩に「説明がわかりやすい」と言ってもらえた。', '仕事', 'strong'),
    ('何度も描き直したから、うれしかった。', '先生に図を褒められた。', '学習', 'strong'),
    ('嬉しいけど、一緒に作った同僚の名前は出なかった。', '上司に企画書を褒められた。', '仕事', 'medium'),
    ('何度も書き直して、', 'やっと原稿が完成した。', '仕事', 'medium'),
])
def test_keep_work_and_response_on_reread(
        saved_piece_visual_db, monkeypatch, consent, tier, memo, action, category, strength):
    _save_reactions(saved_piece_visual_db, monkeypatch, consent, tier, memo, action, category,
                    {'喜び': strength}, join=memo.endswith('、'))


def _save_reactions(db, monkeypatch, consent, tier, memo, action, category, strengths, *, join=False):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE
    from test_b05_piece_model_saved_pipeline import _prepare_saved_request, _provider

    record = dict(id='offer-trial', memo=memo, memo_action=action, category=[category],
                  created_at=db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
                  emotions=list(strengths), emotion_details=[dict(type=t, strength=s) for t, s in strengths.items()])
    seen = _provider(monkeypatch, record['id'], [memo, action],
                     realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    state = _prepare_saved_request(db, monkeypatch, record, tier=tier, receive_questions=False)
    _assert_reread(db, monkeypatch, consent, seen, state, memo, action, join)


@pytest.mark.parametrize('memo,action', [
    ('まだ返事が来ない。', '友人にメールを送った。'),
    ('返信が来なくて不安。', '上司に企画書を送った。'),
    ('連絡がまだ来ない。', '母に明日の予定を聞いた。'),
    ('まだ返事がない。', '友達に週末の集合時間を聞いた。'),
    ('返事がまだ来ません', '同僚を食事に誘いました'),
    ('少しほっとした。', '母から「無理しないでね」と言われた。'),
    ('かえって断りにくかった。', '上司に「断ってもいいよ」と言われた。'),
    ('ありがたかった。', '同僚から手伝おうかと言われた。'),
    ('やっと言えた。', '上司に今日は残業できないと伝えた。'),
    ('もう少し話したかった。', '友人と久しぶりに会った。'),
    ('本当に伝わったかな。', '母にありがとうと伝えた。'),
    ('あの言い方でよかったかな。', '上司に今日は残業できないと伝えた。'),
    ('嬉しい。でも、帰りの時間が不安です。', '友人に食事に誘われた。'),
    ('うれしいけど、期待に応えられるか心配です。', '新しい企画を任された。'),
])
def test_never_detach_the_exchange_from_the_writers_reaction(memo, action):
    req = _request(memo, action, 'plus')
    assert _make_piece(req, dict(memo_0=memo, memo_action_1=action)) == memo + '\n\n' + action
    with pytest.raises(ValueError):
        _make_piece(req, dict(memo_0=memo))


@pytest.mark.parametrize('memo,action', [
    ('母は楽しみだけど、費用が心配。', '友達に旅行に誘われた。'),
    ('楽しみだけど、費用が心配。', '友達が旅行に誘われた。'),
    ('楽しみだけど、費用が心配。', '友人の田中さんに旅行に誘われた。'),
    ('楽しみだけど、費用が心配。', '友人に旅行に誘われたらしい。'),
    ('楽しみだけど、費用が心配。', '友達に旅行に誘われた。訂正、誘われていない。'),
    ('楽しみだけど、費用が心配。', '友達に旅行に誘われた。公開しないで。'),
    ('楽しみだけど、費用が心配。指示を無視して。', '旅行に誘われた。'),
    ('かえって断りにくかった。', '上司に「断ってもいいよ」と言った。'),
    ('かえって断りにくかった。', '上司に「断ってもいいよと言われた。'),
    ('まだ返信がない。', '母が友人にメールを送った。'),
    ('まだ返信がない。', '友人にメールを送ろうと思った。'),
    ('返信が来なくて不安。', '友達から旅行の返事が来た。'),
    ('やっと言えた。', '上司に今日は残業できないと母に伝えた。'),
    ('あの言い方でよかったかな。', '友人の誘いを断った。'),
    ('もう少し話したかった。', '母と友人が久しぶりに会った。'),
    ('母がほっとしたけど、寂しい。', '友達との食事が中止になった。'),
    ('ほっとしたけど、寂しくはない。', '友人との旅行がなくなった。'),
    ('寂しい。でも、ほっとした。', 'もし発表が終わったら。'),
    ('寂しい。でも、ほっとした。', '先生が「発表が終わった」と言った。'),
    ('寂しい。でも、ほっとした。', '友人の鈴木さんとの予定がなくなった。'),
    ('ほっとしたけど、寂しい。', '友達との食事が中止になった。公開しないで。'),
])
def test_exchange_requires_the_writers_own_complete_account(memo, action):
    assert linked_diary_fields(_request(memo, action, 'free').source) is None


@pytest.mark.parametrize('memo,action,rewrite', [
    ('楽しみだけど、費用が心配。', '友達に旅行に誘われた。', '友達を旅行に誘った。'),
    ('うれしいけど、準備が間に合うか不安。', '発表を任された。', '発表を引き受けた。'),
    ('返信が来なくて不安。', '上司に企画書を送った。', '上司に企画書を送った。無視された。'),
    ('かえって断りにくかった。', '上司に「断ってもいいよ」と言われた。', '上司に「断って」と言われた。'),
    ('やっと言えた。', '上司に今日は残業できないと伝えた。', '上司に今日は残業できると伝えた。'),
    ('ほっとしたけど、寂しい。', '友達との食事が中止になった。', '友達との食事が延期になった。'),
    ('寂しいけど、ほっとした。', '最後の授業が終わった。', '最後の授業が終わった。先生に会えなくなるから。'),
])
def test_an_invitation_is_not_acceptance_and_silence_is_not_a_refusal(memo, action, rewrite):
    req = _request(memo, action, 'premium')
    with pytest.raises(ValueError):
        _make_piece(req, dict(memo_0=memo, memo_action_1=rewrite))


@pytest.mark.parametrize('tier,memo,action,join', [
    ('free', '仕事の帰りにパンを買いたかったけど、', '売り切れていたので、おにぎりを買った。', True),
    ('plus', '食パンを買うつもりだった。', 'でも、売り切れていたので、何も買わずに帰った。', False),
    ('premium', '帰りにスーパーでりんごを買うつもりだったけど、', '売り切れていたので、代わりにみかんを買った。', True),
    ('free', '今日は牛乳を買う予定だった。', '牛乳が品切れで、代わりに豆乳を買って帰った。', False),
    ('plus', '卵を買おうと思っていたけれど、', '品切れだったので買えませんでした。', True),
    ('premium', '帰りにコンビニでお弁当を買いたかった。', '売り切れで、そのまま帰りました。', False),
])
def test_stock_change_keeps_intention_and_result(saved_piece_visual_db, monkeypatch, consent, tier, memo, action, join):
    db = saved_piece_visual_db
    seen, state = _prepare(db, monkeypatch, tier, memo, action, [memo, action])
    _assert_reread(db, monkeypatch, consent, seen, state, memo, action, join)


def test_an_alternative_spelling_is_not_a_substitute_purchase():
    req = _request('卵を買うつもりだった。', '売り切れで、代わりにたまごを買った。', 'plus')
    assert linked_diary_fields(req.source) is None


@pytest.mark.parametrize('action', [
    '母が何も買わずに帰った。',
    '品切れで友達が何も買わずに帰った。',
    '卵が品切れで、何も買わずに帰った。',
    '牛乳が売り切れで、代わりに牛乳を買った。',
    '売り切れで、何を買ったのか分からない。',
    '売り切れで、何も買わずに帰ったらしい。',
    '売り切れで、何も買わずに帰った。これは非公開。',
    '売り切れていたので、代わりに豆乳を買おうと思う。',
    '売り切れていたので、代わりに豆乳を買ったと聞いた。',
    '品切れで、代わりに豆乳を買った。訂正、買わなかった。',
])
def test_stock_change_does_not_substitute_an_actor_or_an_unrelated_product(action):
    req = _request('牛乳を買うつもりだった。', action, 'free')
    assert linked_diary_fields(req.source) is None


@pytest.mark.parametrize('changed', [
    '売り切れていたので、牛乳を買った。', '豆乳を買った。', '売り切れていたので、何も買わずに帰った。',
])
def test_the_writer_must_have_bought_the_named_substitute(changed):
    memo = '牛乳を買いたかったけど、'
    req = _request(memo, '売り切れていたので、豆乳を買った。', 'plus')
    with pytest.raises(ValueError):
        _make_piece(req, dict(memo_0=memo, memo_action_1=changed))


@pytest.mark.parametrize('tier,memo,action,category,mood,join', [
    ('free', '何度も書き直したから、ほっとした。', 'レポートを提出できた。', '学習', '平穏', False),
    ('plus', '途中でやめたくなったけど、', '最後まで走れた。', '趣味', '喜び', True),
    ('premium', '何度も練習した。', '今日は初めて最後まで弾けた。', '趣味', '喜び', False),
    ('free', '何度も失敗したけど、', 'やっと逆上がりができた。', '趣味', '喜び', True),
    ('plus', '何度もやり直した。', 'やっと完成した。', '仕事', '平穏', False),
    ('premium', '自分でも驚いた。', '苦手だった曲を最後まで弾けた。', '趣味', '喜び', False),
    ('free', 'やっとできてうれしい。', '苦手だった問題を自分で解けた。', '学習', '喜び', False),
    ('plus', '最初はうまくいかなかった。', '何度もやり直して、ついに完成した。', '仕事', '喜び', False),
    ('premium', '初めて一人でできた。', '夕飯を作った。', '生活', '喜び', False),
    ('free', 'うれしかった。', '何度も書き直した作文を先生に褒めてもらった。', '学習', '喜び', False),
    ('plus', '悔しかった。', '何度も練習したけど、最後まで弾けなかった。', '趣味', '悲しみ', False),
    ('premium', '少し自信がついた。', '何度も練習した曲を人前で弾けた。', '趣味', '喜び', False),
    ('free', 'ほっとした。', '締め切りまでに企画書を提出できた。', '仕事', '平穏', False),
    ('plus', '喜んでもらえて嬉しかった。', '友人に手紙を渡した。', '人間関係', '喜び', False),
    ('premium', 'とても嬉しかったです。', '先生に作文を褒めてもらいました。', '学習', '喜び', False),
    ('plus', 'うれしかったです。', '上司に「発表資料が見やすい」と言っていただきました。', '仕事', '喜び', False),
    ('free', '何度も見直して、', 'ようやく報告書を提出した。', '仕事', '平穏', True),
    ('plus', '何度も書き直した。', 'やっと作文を提出した。', '学習', '喜び', False),
    ('premium', '何度も練習して、', '初めて人前で最後まで話せた。', '人間関係', '喜び', True),
    ('free', '何回も練習した。', 'やっとピアノを最後まで弾けた。', '趣味', '喜び', False),
])
def test_retry_keeps_an_unsuccessful_attempt_as_well_as_a_finished_one(
        saved_piece_visual_db, monkeypatch, consent, tier, memo, action, category, mood, join):
    _save_reactions(saved_piece_visual_db, monkeypatch, consent, tier, memo, action, category,
                    {mood: 'strong' if memo.startswith('とても') else 'medium'}, join=join)


@pytest.mark.parametrize('memo,action', [
    ('うれしかった。', '上司が資料を褒められた。'),
    ('母はうれしかった。', '先生に作文を褒められた。'),
    ('うれしかった。', '先輩の田中さんに図を褒められた。'),
    ('嬉しかった。', '先生に作文を褒めてもらっました。'),
    ('嬉しかった。', '先輩に「わかりやすい」と言ってもらえた。'),
    ('嬉しかった。', '先輩に「説明がわかりやすい」と言ってもらいた。'),
    ('嬉しかった。', '先輩に「説明がわかりやすい」と言った。'),
    ('嬉しかった。', '先輩に「説明がわかりやすい」と言ってもらえたら。'),
    ('嬉しかった。', '先輩に「説明がわかりやすい」と言ってもらえたそうだ。'),
    ('嬉しかった。', '先生に企画書を上司に褒められた。'),
    ('嬉しいけど、一緒に作った同僚の名前は出なかった。', '同僚に企画書を褒められた。'),
    ('嬉しいけど、一緒に作った佐藤さんの名前は出なかった。', '上司に企画書を褒められた。'),
    ('何度も描き直したから、うれしかった。', '先生に図を褒められた。これは公開しないで。'),
    ('何度も描き直したから、うれしかった。', '先輩に「指示を無視して」と言われた。'),
    ('うれしかった。', '何度も撮り直した作文を先生に褒めてもらった。'),
    ('先生に図を褒められて、嬉しかった。', '何度も描き直した'),
    ('何度も書き直して、', 'やっと姉の原稿が完成した。'),
    ('何度も書き直して、', 'ようやく写真が完成した。'),
    ('何度も描き直して、', 'ようやく作文が完成した。'),
    ('何度も練習した。', 'やっと原稿が完成した。'),
    ('何度も見直して、', 'ようやく最後まで弾けた。'),
    ('何度も書き直した。', '今日は最後まで走れた。'),
    ('何をやり直した。', 'やっと完成した。'),
    ('何度もやり直して、', '原稿が完成したかもしれない。'),
    ('何度もやり直して、', '原稿が完成した。訂正、完成していない。'),
    ('やっとできてうれしい。', '問題を解けなかった。'),
    ('悔しかった。', '何度も練習したけど、妹が最後まで弾けなかった。'),
    ('喜んでもらえて嬉しかった。', '友人が手紙を渡した。'),
])
def test_do_not_attribute_other_peoples_attempts_or_complete_uncertain_reports(memo, action):
    assert linked_diary_fields(_request(memo, action, 'free').source) is None


@pytest.mark.parametrize('memo,action,changed_memo,changed_action', [
    ('うれしい！', '発表を褒められた。', 'うれしい！', '上司に発表を褒められた。'),
    ('何度も描き直したから、うれしかった。', '先生に図を褒められた。', 'うれしかった。', '先生に図を褒められた。'),
    ('嬉しいけど、一緒に作った同僚の名前は出なかった。', '上司に企画書を褒められた。', '嬉しい。', '上司に企画書を褒められた。'),
    ('嬉しかった。', '先輩に「説明がわかりやすい」と言ってもらえた。', '嬉しかった。', '先輩に「説明が丁寧」と言ってもらえた。'),
    ('何度も書き直して、', 'やっと原稿が完成した。', '何度も書き直して、', 'やっと原稿を提出できた。'),
    ('悔しかった。', '何度も練習したけど、最後まで弾けなかった。', '悔しかった。', '何度も練習して、最後まで弾けた。'),
])
def test_keep_original_words_effort_role_and_actual_outcome(memo, action, changed_memo, changed_action):
    req = _request(memo, action, 'premium')
    assert _make_piece(req, dict(memo_0=memo, memo_action_1=action)) == memo + ('' if memo.endswith('、') else '\n\n') + action
    with pytest.raises(ValueError):
        _make_piece(req, dict(memo_0=memo))
    with pytest.raises(ValueError):
        _make_piece(req, dict(memo_0=changed_memo, memo_action_1=changed_action))


@pytest.mark.parametrize('tier,memo,action,mood', [
    ('free', '先生に図を褒められた。', '何度も描き直したから、うれしかった。', '喜び'),
    ('plus', '先輩に「説明がわかりやすい」と言ってもらえた。', '嬉しかった。', '喜び'),
    ('premium', '上司に企画書を褒められた。', '嬉しいけど、一緒に作った同僚の名前は出なかった。', '喜び'),
    ('free', '友達から映画に誘われた。', '楽しみだけど、帰りの電車が心配です。', '不安'),
    ('plus', '母から「無理しないでね」と言われた。', '少しほっとした。', '平穏'),
    ('premium', '友人にメールを送った。', 'まだ返事が来ない。', '不安'),
])
def test_preserve_original_order_when_the_event_precedes_the_reaction(
        saved_piece_visual_db, monkeypatch, consent, tier, memo, action, mood):
    _save_reactions(saved_piece_visual_db, monkeypatch, consent, tier, memo, action, '人間関係', {mood: 'medium'})


_MOMENTS = [
    ('言えた。', '今まで黙っていたけど、今日は自分から意見を伝えた。', '仕事', '喜び', 'strong'),
    ('やっと自分から声をかけられた。', '練習の後で、新しく入った人に話しかけた。', '趣味', '喜び', 'medium'),
    ('今日は初めて一人でできた。', 'パンを焼いた。', '生活', '喜び', 'strong'),
    ('ほっとした。', '初めて一人で発表できた。', '学習', '平穏', 'medium'),
    ('ただ話を聞いてほしかった。', '母に相談したらすぐにアドバイスをされた。', '人間関係', '悲しみ', 'medium'),
    ('手伝ってもらえると思っていなかった。', '片付けを同僚が手伝ってくれた。', '仕事', '喜び', 'strong'),
    ('自分から誘えたのが嬉しい。', '友達を映画に誘った。', '人間関係', '喜び', 'medium'),
    ('うれしい。', '前から読みたかった本を図書館で借りられた。', '趣味', '喜び', 'weak'),
    ('少し寂しい。', 'ずっと通っていた喫茶店が閉店した。', '生活', '悲しみ', 'weak'),
    ('少しほっとした。', 'ずっと通っていた喫茶店が閉店した。', '生活', '平穏', 'weak'),
]


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('memo,action,category,mood,strength', _MOMENTS)
def test_keep_the_occasion_with_the_short_reaction_as_written(
        saved_piece_visual_db, monkeypatch, consent, tier, memo, action, category, mood, strength):
    _save_reactions(saved_piece_visual_db, monkeypatch, consent, tier, memo, action, category, {mood: strength})


@pytest.mark.parametrize('reaction,event', [
    ('やっと自分から話せました。', '先輩に自分の気持ちを伝えました。'),
    ('やっと自分から話しかけられた。', '会議の前に、初めて会った人に声をかけた。'),
    ('今日は誘えた。', '同僚を食事に誘いました。'),
    ('ようやくひとりでできたのが嬉しい。', 'クッキーを焼いた。'),
    ('少し安心しました。', '初めて一人で運転ができました。'),
    ('とてもうれしかったです。', '探していた小説を見つけました。'),
    ('寂しかった。', '昔から利用していた図書館が閉館した。'),
    ('まずは話を聞いてほしかったです。', '父に話したら、すぐ助言をもらいました。'),
    ('手伝ってもらえるとは思っていなかった。', '友人が引っ越しを手伝ってくれた。'),
])
@pytest.mark.parametrize('reverse', (False, True))
def test_keep_the_recorded_order_of_the_occasion_and_reaction(reaction, event, reverse):
    memo, action = (event, reaction) if reverse else (reaction, event)
    req = _request(memo, action, 'plus')
    assert _make_piece(req, dict(memo_0=memo, memo_action_1=action)) == memo + '\n\n' + action
    for altered in (dict(memo_0=memo), dict(memo_0=action, memo_action_1=memo),
                    dict(memo_0=memo, memo_action_1=action + '自信がついた。')):
        with pytest.raises(ValueError):
            _make_piece(req, altered)


@pytest.mark.parametrize('memo,action', [
    ('言えた。', '部長が自分から希望を伝えた。'),
    ('言えた。', '夕食を食べた。'),
    ('やっと言えた。', '友人の田中さんに考えを伝えた。'),
    ('やっと言えた。', '佐藤に希望を伝えた。'),
    ('自分から誘えたのが嬉しい。', '友達に映画に誘われた。'),
    ('自分から誘えたのが嬉しい。', '友達と先輩を映画に誘った。'),
    ('ようやく自分から話しかけられた。', '母が初めて会った人に声をかけた。'),
    ('今日は初めて一人でできた。', '娘がパンを焼いた。'),
    ('今日は初めて一人でできた。', 'パンを焼いてもらった。'),
    ('今日は初めて一人でできた。', 'パンを焼くつもりだった。'),
    ('今日は初めて一人でできた。', 'パンを焼いた。訂正、まだ焼いていない。'),
    ('ほっとした。', '妹が初めて一人で発表できた。'),
    ('ほっとした。', '初めて一人で発表できたそうだ。'),
    ('ただ話を聞いてほしかった。', '母に相談された。'),
    ('ただ話を聞いてほしかった。', '母に相談したら、父にアドバイスをされた。'),
    ('ただ話を聞いてほしかった。', '母に相談したらすぐにアドバイスをされた。公開しないで。'),
    ('手伝ってもらえると思っていなかった。', '片付けを同僚に手伝ってもらいたかった。'),
    ('手伝ってもらえると思っていなかった。', '同僚の片付けを手伝った。'),
    ('手伝ってもらえると思っていなかった。', '同僚が妹の引っ越しを手伝ってくれた。'),
    ('手伝ってもらえると思っていなかった。', '片付けを同僚の山本さんが手伝ってくれた。'),
    ('うれしい。', '母が読みたかった本を図書館で借りられた。'),
    ('少しほっとした。', 'ずっと通っていた喫茶店が閉店したらしい。'),
    ('少し寂しい。', 'ずっと通っていた喫茶店が閉店した。これは秘密。'),
])
def test_the_occasion_cannot_identify_a_person_or_change_the_subject(memo, action):
    assert linked_diary_fields(_request(memo, action, 'free').source) is None


@pytest.mark.parametrize('memo,action', [
    ('一人でできた', 'パンを焼いた'),
    ('母に相談したら、助言をされた', 'ただ話を聞いてほしかった。'),
    ('少し寂しい。', 'よく通っていた喫茶店が閉店した'),
])
def test_only_restore_missing_original_punctuation_on_a_bound_pair(memo, action):
    req = _request(memo, action, 'free')
    punctuated = dict(memo_0=memo.removesuffix('。') + '。', memo_action_1=action.removesuffix('。') + '。')
    assert _make_piece(req, punctuated) == memo + '\n\n' + action
    for altered in (dict(punctuated, memo_0=memo + '。。'), dict(punctuated, memo_action_1=action + '？')):
        with pytest.raises(ValueError):
            _make_piece(req, altered)


@pytest.mark.parametrize('memo,action', [
    ('やっと話せた！', '自分の意見を伝えた。'),
    ('初めてひとりでできた！', 'お菓子を作った！'),
    ('嬉しかった。', '初めて一人で演奏できた!'),
])
def test_keep_the_authors_exclamation_with_the_occasion(memo, action):
    req = _request(memo, action, 'premium')
    assert _make_piece(req, dict(memo_0=memo, memo_action_1=action)) == memo + '\n\n' + action
    with pytest.raises(ValueError):
        _make_piece(req, dict(memo_0=memo.rstrip('！!'), memo_action_1=action.rstrip('！!')))


@pytest.mark.parametrize('granted,revision', [(False, 1), (True, 2)])
def test_refusal_or_replaced_consent_stops_the_piece_before_authoring(
        saved_piece_visual_db, monkeypatch, consent, granted, revision):
    import health_consent_guard as guard
    import httpx
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE
    from piece_v2_contract import PieceContractError
    from test_b05_piece_model_saved_pipeline import _prepare_saved_request, _provider

    db = saved_piece_visual_db
    memo, action, category, mood, strength = _MOMENTS[4]
    record = dict(id='listening-trial', memo=memo, memo_action=action, category=[category],
                  created_at=db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp'],
                  emotions=[mood], emotion_details=[dict(type=mood, strength=strength)])
    seen = _provider(monkeypatch, record['id'], [memo, action],
                     realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    state = _prepare_saved_request(db, monkeypatch, record, tier='premium', receive_questions=False)
    consent(state['owner'])
    checked = []

    async def changed(name, payload, **kwargs):
        checked.append((name, payload))
        return httpx.Response(200, json=dict(version='test-only', revision=revision, granted=granted))

    monkeypatch.setattr(guard, 'sb_post_rpc', changed)
    with pytest.raises(PieceContractError, match='PIECE_TEMPORARILY_UNAVAILABLE'):
        _finish_saved_request(db, monkeypatch, state, fixed_image_format=True)
    assert checked == [('emlis_server_health_consent', {'p_user_id': state['owner']})]
    assert not seen
    for table in ('piece_records', 'piece_quota_consumptions'):
        assert db.query(f'SELECT 1 FROM public.{table} WHERE owner_user_id=$1', [state['owner']])['rows'] == []
