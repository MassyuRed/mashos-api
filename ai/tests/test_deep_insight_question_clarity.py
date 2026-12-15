"""Exercise the actual DeepInsight writer, repair and read paths with synthetic model outputs."""
import pytest

from test_deep_insight_question_generation import ask, material, run, source, theme_run


@pytest.mark.parametrize("draft", [
    "あなたにはどんな意味として届きましたか？",
    "そのとき、ご自身にはどのような意味として伝わりましたか？",
    "あなたにとってどんな意味がありましたか？",
    "どんな意味でしたか？",
    "それは、どういう意味でしょうか？",
    "自分にとってどんな意味を持っていますか？",
])
def test_record_rewrites_the_question_about_a_specific_feeling_before_reading(draft):
    quote = "撮影会に誘われたのに少し寂しかった"
    original = material(source(quote + "。"))
    plan = ask(focus="MEANING", quote=quote, ask="撮影会に誘われたときに寂しさを感じたところ")
    repaired = "どんなところに少し寂しさを感じましたか？"
    result, calls = run(original, plan, draft, rewrite=repaired)
    assert result.disposition == "selected"
    assert result.candidate.text == f"「{quote}」と書いていましたが、{repaired}"
    assert len(calls) == 4
    assert calls[2][1]["ask"] == plan["ask"]
    assert calls[-1][1]["question"] == result.candidate.text

    # Never issue the unchanged vague question, even if the reader would accept it.
    refused, calls = run(original, plan, draft)
    assert refused.candidate is None and refused.rejection_stage == "writer"
    assert len(calls) == 3


@pytest.mark.parametrize("draft", [
    "家族と食卓を囲む時間には、あなたにとってどんな意味がありますか？",
    "毎週家族が集まることには、どのような意味がありましたか？",
])
def test_a_named_subject_can_still_be_explored_without_rewriting(draft):
    quote = "毎週家族が集まって夕食をとる"
    plan = ask(focus="MEANING", quote=quote, ask="毎週家族と食卓を囲む時間の意味")
    result, calls = run(material(source(quote + "。")), plan, draft)
    assert result.candidate.text.endswith(draft)
    assert len(calls) == 3 and calls[-1][1]["question"] == result.candidate.text


@pytest.mark.parametrize("draft", [
    "どんなときですか？", "どういうことですか？", "あなたにとってどんな意味がありますか？",
])
def test_theme_repair_retains_the_scene_and_asks_for_the_first_topic(draft):
    repaired = "最初にどんな話題を出しますか？"
    result, calls = theme_run("人間関係", draft, repair=repaired)
    assert result.candidate.text == f"初対面の人と話すとき、{repaired}"
    assert len(calls) == 3 and calls[-1][1]["body"] == repaired
    failed, calls = theme_run("人間関係", draft)
    assert failed.candidate is None and len(calls) == 2


@pytest.mark.parametrize("quote,expected", [
    ("陶芸教室の受付を引き受けられなかった", "そのとき、どんな事情で引き受けられなかったのですか？"),
    ("私は担当を断ることができませんでした", "そのとき、どんな事情で断ることができなかったのですか？"),
    ("会場で強い不安を感じた", "どんなことに不安を感じましたか？"),
    ("駅で寂しさを感じています", "どんなことに寂しさを感じていますか？"),
    ("職場で安心できませんでした", "そのとき、どんな事情で安心できなかったのですか？"),
    ("初めての演奏で緊張している", "どんなことに緊張していますか？"),
    ("初めての演奏で緊張しなかった", "緊張しなかったのは、どんな理由からですか？"),
    ("突然の変更に戸惑っていた", "どんな点に戸惑っていましたか？"),
    ("初めての応募で不安を感じていなかった", "不安を感じなかったのは、どんな理由からですか？"),
])
def test_record_state_is_not_a_deliberate_action(quote, expected):
    result, calls = run(material(source(quote + "。")), ask(quote=quote), "そうしたのはなぜですか？")
    assert result.candidate.text == f"「{quote}」と書いていましたが、{expected}"
    review = calls[-1][1]
    if "question" in review:
        assert review["question"] == result.candidate.text
    else:
        assert review["citation"] == quote and review["body"] == expected


@pytest.mark.parametrize("text", [
    "昨日祖母は会場で不安を感じた。",
    "先輩は本番の会場で安心できなかった。",
    "手違いがあったので、私は当番を引き受けられなかった。",
    "会場の変更を知って不安を感じた。",
    "会場で不安を感じた。時間がなかったからです。",
    "係の依頼を引き受けられなかった。時間がなかったからです。",
])
def test_record_state_does_not_borrow_the_speaker_or_repeat_the_reason(text):
    result, _ = run(material(source(text)), ask(quote=text.split("。")[0]), "そうしたのはなぜですか？")
    assert result.candidate is None


@pytest.mark.parametrize("quote,rest,expected", [
    ("演奏会に参加した", "いと思っていた", "そうしたいと思ったきっかけは何でしたか？"),
    ("演奏会に参加した", "くありませんでした", "そう感じたのは、どんな理由からですか？"),
    ("帰り道に責任を感じ", "ていなかった", "責任を感じなかったのは、どんな理由からですか？"),
    ("本番は楽しみにしていた", "", "どんなところを楽しみにしていましたか？"),
    ("新しい担当のことを心配していた", "", "どんな点を心配していましたか？"),
    ("新しい担当のことを心配しています", "", "どんな点を心配していますか？"),
    ("昼間に強い不安を感じていた", "", "どんなことに不安を感じていましたか？"),
    ("会場を予約できなかった", "", "そのとき、どんな事情で予約できなかったのですか？"),
    ("本音を言い出すことができなかった", "", "そのとき、どんな事情で言い出すことができなかったのですか？"),
    ("本番を楽しめなかった", "", "楽しめなかったのは、どんな理由からですか？"),
])
def test_record_restores_the_writers_wish_and_preserves_tense(quote, rest, expected):
    full = quote + rest
    result, _ = run(material(source(full + "。")), ask(quote=quote), "そうしたのはなぜですか？")
    assert result.candidate.text == f"「{full}」と書いていましたが、{expected}"
    assert result.candidate.receipt["end"] == len(full)


@pytest.mark.parametrize("quote,rest", [
    ("その日は参加したくなかった", "と姉は言った"),
    ("演奏会に参加した", "いと思っていたのは妹だ"),
    ("帰り道に責任を感じた", "のは姉だ"),
    ("仲間と走りたい", "とは言っていない"),
    ("私は姉に誘われた", ""),
    ("帰りに立ち寄れなくて残念だった", ""),
    ("迎えに来てくれてありがたかった", ""),
    ("昨日、駅前の様子が気になって", "強い不安を感じていた"),
    ("思うようにいかなくて悔しかった", ""),
])
def test_record_does_not_ask_a_recipients_motive_or_ignore_a_connected_reason(quote, rest):
    result, _ = run(material(source(quote + rest + "。")), ask(quote=quote), "そうしたのはなぜですか？")
    assert result.candidate is None


@pytest.mark.parametrize("quote,rest,expected", [
    ("発表会に参加する", "ことになった", "どんな経緯で、そうすることになったのですか？"),
    ("来月の講座に申し込む", "予定だ", "どんな経緯で、その予定になったのですか？"),
    ("来年も発表会に出るつもり", "", "そうしようと考えたきっかけは何でしたか？"),
    ("今日は友人にまだ連絡していない", "", "まだ連絡をしていないのは、どんな事情からですか？"),
    ("昨日、連絡するのを忘れた", "", "忘れてしまったとき、どんな状況でしたか？"),
    ("申し込みの締め切りに間に合わなかった", "", "どんな事情で間に合わなかったのですか？"),
    ("発表会に応募した", "", "応募したのは、どんな理由からですか？"),
    ("研修に参加できました", "", "参加できたのは、何がきっかけでしたか？"),
    ("水泳教室に申し込んだ", "", "申し込んだのは、どんな理由からですか？"),
    ("町内の集まりに行けなかった", "", "そのとき、どんな事情で行けなかったのですか？"),
    ("会議に出席できませんでした", "", "そのとき、どんな事情で出席できなかったのですか？"),
    ("写真展に応募できなかった", "", "そのとき、どんな事情で応募できなかったのですか？"),
])
def test_questions_about_arrangements_and_outcomes_keep_the_actual_predicate(quote, rest, expected):
    full = quote + rest
    result, calls = run(material(source(full + "。")), ask(quote=quote), "そうしたのはなぜですか？")
    assert result.candidate.text == f"「{full}」と書いていましたが、{expected}"
    assert result.candidate.receipt["end"] == len(full)
    assert calls[-1][1].get("body", calls[-1][1].get("question")) in (expected, result.candidate.text)


@pytest.mark.parametrize("quote,rest", [
    ("来月の発表会に出ることになった", "のは私の妹です。"),
    ("先週、同僚は講座に申し込んだ", "。"),
    ("昨日、友達は研修に参加できた", "。"),
    ("研修に参加した", "とは言っていない。"),
    ("発表会に応募した", "のは妹だ。"),
    ("先月は新しい仕事を任された", "。"),
    ("職場の上司に研修を薦められた", "。"),
    ("忙しくて申し込みに間に合わなかった", "。"),
    ("講演会に申し込んだ", "。時間に余裕があったからです。"),
    ("会議に出席できなかった", "。時間がなかったからです。"),
])
def test_recall_does_not_guess_anothers_reason_or_repeat_authored_explanation(quote, rest):
    result, _ = run(material(source(quote + rest)), ask(quote=quote), "そうしたのはなぜですか？")
    assert result.candidate is None


@pytest.mark.parametrize("quote,expected", [
    ("昨日は講演会を欠席した", "どんな事情で欠席したのですか？"),
    ("次の打ち合わせを延期した", "どんな事情で延期したのですか？"),
    ("講座の予約をキャンセルした", "どんな事情でキャンセルしたのですか？"),
    ("今日の会議に遅刻してしまった", "そのとき、どんな事情で遅れたのですか？"),
    ("学校の説明会に遅れた", "そのとき、どんな事情で遅れたのですか？"),
    ("夜の説明会を欠席せざるを得なかった", "どんな事情で欠席せざるを得なかったのですか？"),
    ("町内の水泳教室を予約した", "予約したのは、どんな理由からですか？"),
    ("写真講座を受講しました", "受講したのは、どんな理由からですか？"),
    ("写真講座を受講できなかった", "そのとき、どんな事情で受講できなかったのですか？"),
    ("水泳教室に通えなかった", "そのとき、どんな事情で通えなかったのですか？"),
    ("その日は休みを取れなかった", "そのとき、どんな事情で休みを取れなかったのですか？"),
    ("友人に返信できなかった", "そのとき、どんな事情で返信できなかったのですか？"),
])
def test_event_change_booking_and_inability_have_distinct_questions(quote, expected):
    result, _ = run(material(source(quote + "。")), ask(quote=quote), "そうしたのはなぜですか？")
    assert result.candidate.text == f"「{quote}」と書いていましたが、{expected}"


@pytest.mark.parametrize("quote,rest", [
    ("昨日、試合が中止になった", ""),
    ("仕事の説明会が延期になった", ""),
    ("コンサートが中止になってしまった", ""),
    ("担当の方に予定を変更された", ""),
    ("昨日は締め切りを延期してもらった", ""),
    ("先生に休むように言われた", ""),
    ("講座の抽選に落ちた", ""),
    ("研修に落選した", ""),
    ("応募したら当選した", ""),
    ("講座の抽選に当たった", ""),
    ("体調を崩して欠席した", ""),
    ("家族の都合で予約をキャンセルした", ""),
    ("講座を受講した", "のは妹だ"),
    ("会議に遅刻した", "。電車が止まっていたからです"),
])
def test_outside_result_or_known_reason_is_not_a_motive_for_the_writer(quote, rest):
    result, _ = run(material(source(quote + rest + "。")), ask(quote=quote), "そうしたのはなぜですか？")
    assert result.candidate is None


@pytest.mark.parametrize("quote,rest,expected", [
    ("何も言えずに終わった", "", "そのとき、どんな事情で何も言えなかったのですか？"),
    ("打ち合わせで何も言えず", "に終わりました", "そのとき、どんな事情で何も言えなかったのですか？"),
    ("予約しようと思っていた", "", "予約しようと考えたきっかけは何でしたか？"),
    ("講座を予約しよう", "と思っていました", "予約しようと考えたきっかけは何でしたか？"),
    ("面談の時間を間違えた", "", "時間を間違えたとき、どんな状況でしたか？"),
    ("待ち合わせの場所を間違え", "てしまった", "場所を間違えたとき、どんな状況でしたか？"),
    ("友達と会う約束を取り消した", "", "どんな事情で取り消したのですか？"),
    ("読書会を休んだ", "", "どんな事情で休んだのですか？"),
    ("応募を取りやめた", "", "どんな事情で取りやめたのですか？"),
    ("話し合いを先延ばしにした", "", "どんな事情で先延ばしにしたのですか？"),
    ("あのときは諦めた", "", "諦めるきっかけになったのは、どんなことでしたか？"),
    ("変更を頼んだ", "", "変更を頼んだのは、どんな理由からですか？"),
    ("休みを取らなかった", "", "どんな事情で休みを取らなかったのですか？"),
])
def test_intent_error_and_silence_keep_their_own_question(quote, rest, expected):
    text = quote + rest
    result, _ = run(material(source(text + "。")), ask(quote=quote), "そうしたのはなぜですか？")
    assert result.candidate.text == f"「{text}」と書いていましたが、{expected}"
    assert result.candidate.receipt["end"] == len(text)


@pytest.mark.parametrize("quote,rest", [
    ("誘ってもらえなかった", ""),
    ("集まりに誘って", "もらえませんでした"),
    ("誰も声をかけてくれなかった", ""),
    ("食事に誘われませんでした", ""),
    ("何も言えずに終わった", "のは姉です"),
    ("緊張して何も言えずに終わった", ""),
    ("予約しようと思っていた", "と友人が話した"),
    ("講座を予約しようと思っていた", "。早めに席を取りたかったからです"),
    ("面談の時間を間違えた", "のは同僚だった"),
    ("面談の時間を間違えた", "。手帳に違う時刻を書いたからです"),
    ("姉は読書会を休んだ", ""),
])
def test_absent_invitation_other_speaker_or_explained_action_has_no_reason_prompt(quote, rest):
    result, _ = run(material(source(quote + rest + "。")), ask(quote=quote), "そうしたのはなぜですか？")
    assert result.candidate is None


@pytest.mark.parametrize('quote,question', [
    ('来月の検定に申し込もうと思っていた', '申し込もうと考えたきっかけは何でしたか？'),
    ('試験の準備を始めた', '準備を始めたきっかけは何でしたか？'),
    ('休みを申請した', '申請したのは、どんな理由からですか？'),
    ('資格試験を受験しました', '受験したのは、どんな理由からですか？'),
    ('資格試験を受験しなかった', 'そのとき、どんな事情で受験しなかったのですか？'),
    ('資格試験を受験できなかった', 'そのとき、どんな事情で受験できなかったのですか？'),
    ('面接を受けた', '面接を受けたのは、どんな理由からですか？'),
    ('試験を受けませんでした', 'どんな事情で試験を受けなかったのですか？'),
    ('試験を受けられなかった', 'そのとき、どんな事情で試験を受けられなかったのですか？'),
    ('試験を受けるのをやめた', '試験を受けるのをやめたのは、どんな理由からですか？'),
    ('申し込みを見送った', 'どんな事情で見送りましたか？'),
    ('友達に相談した', '相談したのは、どんな理由からですか？'),
    ('友達には相談しなかった', 'そのとき、どんな事情で相談しなかったのですか？'),
    ('同僚に頼んだ', '頼んだのは、どんな理由からですか？'),
    ('先輩に手伝ってもらった', 'どんな経緯で手伝ってもらうことになったのですか？'),
    ('同僚に手伝ってほしいと伝えた', '手伝ってほしいと伝えたのは、どんな理由からですか？'),
    ('上司の提案を受け入れた', '提案を受け入れる決め手は何でしたか？'),
])
def test_reflection_keeps_the_stage_of_the_decision(quote, question):
    result, _ = run(material(source(quote + '。')), ask(quote=quote), 'そうしたのはなぜですか？')
    assert result.candidate.text == f'「{quote}」と書いていましたが、{question}'


@pytest.mark.parametrize('quote,rest', [
    ('資格試験に合格した', ''), ('資格試験に落ちた', ''), ('検定に不合格でした', ''),
    ('書類選考に落ち', 'てしまった'), ('仕事の面接に受かりました', ''),
    ('上司に申請を却下された', ''), ('申請が却下され', 'てしまいました'),
    ('先輩には相談を断られてしまった', ''), ('返事がまだ来ていない', ''),
    ('友人から返信が来ませんでした', ''), ('通知が届かなかった', ''),
    ('合格の連絡が届いた', ''), ('発表の順番が決まった', ''),
    ('先輩が手伝ってくれた', ''), ('同僚に注意された', ''),
    ('転職のために資格試験を受けた', ''), ('妹が試験を受けた', ''),
    ('休みを申請した', 'のは同僚です'), ('友達に相談した', '。一人では決められなかったからです'),
])
def test_external_outcome_or_replied_reason_is_not_a_personal_choice(quote, rest):
    result, _ = run(material(source(quote + rest + '。')), ask(quote=quote), 'そうしたのはなぜですか？')
    assert result.candidate is None


@pytest.mark.parametrize('quote,expected', [
    ('報告書を提出した', '提出したのは、どんな理由からですか？'),
    ('昨日、課題を提出しなかった', 'そのとき、どんな事情で提出しなかったのですか？'),
    ('課題を提出できなかった', 'そのとき、どんな事情で提出できなかったのですか？'),
    ('申込書を提出しようと思っていた', '提出しようと考えたきっかけは何でしたか？'),
    ('締め切りを過ぎてしまった', '締め切りを過ぎたとき、どんな状況でしたか？'),
    ('資料を送り直した', '送り直したのは、どんな理由からですか？'),
    ('会議の前に資料を共有した', '共有したのは、どんな理由からですか？'),
    ('友達に電話できなかった', 'そのとき、どんな事情で電話できなかったのですか？'),
    ('久しぶりに家族に電話をかけた', '電話をかけたきっかけは何でしたか？'),
    ('友人に返信した', '返信したのは、どんな理由からですか？'),
    ('すぐに返事をした', '返事をしたのは、どんな理由からですか？'),
    ('昨日は返事をしなかった', 'そのとき、どんな事情で返事をしなかったのですか？'),
    ('その場で返事をするのをやめた', '返事をするのをやめたのは、どんな理由からですか？'),
    ('昨日、写真を送らなかった', 'どんな事情で写真を送らなかったのですか？'),
    ('合格の知らせを友人に伝えた', '知らせを伝えたのは、どんな理由からですか？'),
])
def test_reflection_names_the_document_or_communication_action(quote, expected):
    result, _ = run(material(source(quote + '。')), ask(quote=quote), 'そうしたのはなぜですか？')
    assert result.candidate.text == f'「{quote}」と書いていましたが、{expected}'


@pytest.mark.parametrize('quote,rest', [
    ('課題を提出した', 'ら先生が褒めてくれた'), ('報告書が差し戻された', ''),
    ('上司に報告書の修正を求められた', ''), ('修正をお願いされた', ''),
    ('申請書が受け付けられた', ''), ('先輩の許可が出た', ''),
    ('提出期限が延びた', ''), ('週末の予定が変わった', ''), ('急に仕事が入った', ''),
    ('友人から電話がかかってきた', ''), ('先輩から連絡があった', ''),
    ('上司から返事がなかった', ''), ('誘いのメールが届いた', ''),
    ('同僚が報告書を提出した', ''), ('家族が心配だったので連絡した', ''),
])
def test_third_party_events_or_known_reasons_do_not_require_motives(quote, rest):
    result, _ = run(material(source(quote + rest + '。')), ask(quote=quote), 'そうしたのはなぜですか？')
    assert result.candidate is None


@pytest.mark.parametrize('quote,expected', [
    ('返信したかったけれど、できなかった', 'どんな事情で返信ができなかったのですか？'),
    ('友人に返信するつもりだった', '返信しようと考えたきっかけは何でしたか？'),
    ('返信するつもりはなかった', '返信するつもりがなかったのは、どんな理由からですか？'),
    ('兄に電話しようとした', '電話しようとしたきっかけは何でしたか？'),
    ('友人への返信を後回しにした', '返信を後回しにしたのは、どんな理由からですか？'),
    ('返事を急いでしまった', '返事を急いだのは、どんな理由からですか？'),
    ('返事を待った', '返事を待ったのは、どんな理由からですか？'),
    ('返事を待ってもらいました', 'どんな事情で返事を待ってもらったのですか？'),
    ('先輩に連絡を入れた', '連絡を入れたきっかけは何でしたか？'),
    ('兄に電話をかけなかった', 'どんな事情で電話をかけなかったのですか？'),
    ('友人を食事に誘った', '誘ったきっかけは何でしたか？'),
    ('同僚を勉強会に誘わなかった', 'どんな事情で誘わなかったのですか？'),
    ('友達を食事に誘えなかった', 'そのとき、どんな事情で誘えなかったのですか？'),
    ('映画の誘いを一度断った', '一度断ったのは、どんな理由からですか？'),
    ('飲み会の誘いに応じた', '誘いに応じる決め手は何でしたか？'),
    ('講習を受けた', '講習を受けたのは、どんな理由からですか？'),
    ('講習を受けませんでした', 'どんな事情で講習を受けなかったのですか？'),
    ('講習を受けられなかった', 'そのとき、どんな事情で講習を受けられなかったのですか？'),
    ('講習を受けるのをやめた', '講習を受けるのをやめたのは、どんな理由からですか？'),
    ('説明会に行かなかった', 'どんな事情で説明会に行かなかったのですか？'),
])
def test_reflection_separates_actions_intentions_and_obstacles(quote, expected):
    result, _ = run(material(source(quote + '。')), ask(quote=quote), 'そうしたのはなぜですか？')
    assert result.candidate.text == f'「{quote}」と書いていましたが、{expected}'


@pytest.mark.parametrize('quote', [
    '友人からメールをもらった', '先輩から返事が返ってきた', 'その日のうちに返事をもらえなかった',
    '妹から折り返しの電話があった', '先生に返事を急かされた', '返信を求められた', '友達の誘いを受けた',
    '同僚は連絡を入れなかった', '友人が返信するつもりだった', '予定が合わなかったので誘いを断った',
])
def test_incoming_messages_and_others_plans_do_not_prompt_for_the_writers_motive(quote):
    result, _ = run(material(source(quote + '。')), ask(quote=quote), 'そうしたのはなぜですか？')
    assert result.candidate is None


@pytest.mark.parametrize('quote,expected', [
    ('上司に相談するつもりだった', '相談しようと考えたきっかけは何でしたか？'),
    ('上司に相談するつもりはなかった', '相談するつもりがなかったのは、どんな理由からですか？'),
    ('上司に相談しようとした', '相談しようとしたきっかけは何でしたか？'),
    ('上司に相談したかったけど、できなかった', 'どんな事情で相談ができなかったのですか？'),
    ('上司に相談するのをやめた', '相談するのをやめたのは、どんな理由からですか？'),
    ('上司にまだ相談していない', 'まだ相談をしていないのは、どんな事情からですか？'),
    ('上司に相談するのを迷った', '相談するかどうか、どんな点で迷いましたか？'),
    ('先生に質問をしようと思っていた', '質問しようと考えたきっかけは何でしたか？'),
    ('先生に質問した', '質問したのは、どんな理由からですか？'),
    ('先生に質問しなかった', 'そのとき、どんな事情で質問しなかったのですか？'),
    ('先生に質問を返した', '質問を返したのは、どんな理由からですか？'),
    ('先生の質問に答えた', '質問に答えたのは、どんな理由からですか？'),
    ('質問に答えなかった', 'どんな事情で質問に答えなかったのですか？'),
    ('質問に答えられなかった', 'そのとき、どんな事情で答えられなかったのですか？'),
    ('友人に声をかけた', '声をかけたきっかけは何でしたか？'),
    ('友人に声をかけなかった', 'どんな事情で声をかけなかったのですか？'),
    ('後輩に手伝ってほしいと頼んだ', '手伝ってほしいと頼んだのは、どんな理由からですか？'),
    ('上司に報告した', '報告したのは、どんな理由からですか？'),
    ('上司に報告できなかった', 'そのとき、どんな事情で報告できなかったのですか？'),
])
def test_question_keeps_the_writers_own_communication_stage(quote, expected):
    result, _ = run(material(source(quote + '。')), ask(quote=quote), 'そうしたのはなぜですか？')
    assert result.candidate.text == f'「{quote}」と書いていましたが、{expected}'


@pytest.mark.parametrize('quote', [
    '上司から相談された', '後輩から相談を受けた', '上司に相談を持ちかけられた',
    '先生から質問があった', '先生から質問を受けた', '先生から質問が来た', '先生から質問が届いた',
    '友人に声をかけられた', '友人に声をかけてもらった', '友人が先生に声をかけた',
    '上司から報告があった', '上司から報告を受けた', '上司から報告をもらった', '上司に報告を求められた',
    '友人が上司に相談した', '父が先生に質問した',
])
def test_do_not_ask_for_the_writers_motive_when_the_other_person_initiated_contact(quote):
    result, _ = run(material(source(quote + '。')), ask(quote=quote), 'そうしたのはなぜですか？')
    assert result.candidate is None
