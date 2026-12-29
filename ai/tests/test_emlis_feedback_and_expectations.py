"""The speaker of a compliment is not the source of a personal reservation."""
import pytest

from cocolon_meaning_experience_engine import purchase_outlook as buying
from cocolon_meaning_experience_engine import recognized_work as praise
from test_emlis_recognized_work import _entry
from test_emlis_receiving_news import _start, _continue, answer, run
from test_emlis_receiving_news import natural_questions as natural_questions, qdb as qdb


@pytest.mark.parametrize("plan,limit", [("free", 0), ("plus", 1), ("premium", 3)])
@pytest.mark.parametrize("memo,event,setting,answers,anchors", [
    ("嬉しかった。でも、自分ではまだ納得できていない。", "上司に資料を褒められた。", "仕事",
     ["図の配置です", "初めて読む人が迷わないようにしたかったです", "図を説明のすぐ下に置きたいです"],
     ["資料", "図の配置", "初めて読む人", "すぐ下"]),
    ("自分ではまだ納得できないけど、褒めてもらえて嬉しかった。", "先生から作文を褒められた。", "学習",
     ["最後の一文です", "読んだ人に考えてほしかった", "次は問いかけで終わりたい"],
     ["作文", "最後の一文", "読んだ人", "問いかけ"]),
    ("何度も描き直した図を褒めてもらえて嬉しかった。", "", "学習",
     ["矢印の向きです", "読む順番が伝わるようにしたかった", "次は色も工夫したい"],
     ["描き直した", "矢印", "読む順番", "色も工夫"]),
    ("何度も練習したから嬉しかった", "先生に「演奏が心に残った」と言われた。", "趣味",
     ["やさしい音で弾きたかった", "録音して何度も聞きました", "次はみんなの前で弾きたい"],
     ["演奏が心に残った", "やさしい音", "録音", "みんなの前"]),
])
def test_only_the_person_decides_what_needs_work(
    plan, limit, memo, event, setting, answers, anchors, natural_questions, qdb, monkeypatch
):
    user, key, svc, dto = _start(qdb, natural_questions, monkeypatch, plan, _entry(memo, event, setting))
    questions = []
    for n, value in enumerate(answers[:limit]):
        if n:
            dto = _continue(svc, user, dto)
        assert dto == run(svc.get(user, key)) and not dto["current_observation"]
        ask = dto["pending_question"]["text"]
        assert ask not in questions and ask.endswith("？")
        if n == 0 and "納得" in memo:
            assert "しっくり" in ask and "褒め" not in ask
        questions.append(ask)
        dto = run(answer(svc, user, dto, value, f"feedback-{n}"))
    assert dto == run(svc.get(user, key)) and dto["state"] == "COMPLETED"
    assert dto["issued_count"] == limit and not dto["can_continue"]
    body = dto["current_observation"]["text"]
    assert all((word in body) == (i <= limit) for i, word in enumerate(anchors))
    assert "とてもうれし" in body and ("納得" in body) == ("納得" in memo)
    assert not any(w in body for w in ("図の配置を褒め", "責任感", "指摘", "嫌われ", "訓練", "ということですね"))
    if plan == "free":
        assert body.count("。") <= 2


def test_a_named_aspect_is_not_asked_again_and_previous_answers_remain_bound():
    item = _entry("嬉しいけど、話す速さにはまだ納得できない", "先輩から発表を褒められた")
    scene = praise.experience(item["memo"], item["memo_action"])
    assert "話す速さ" in scene.prompt and "しっくり" not in scene.prompt
    responses = ["初めて聞く人にも伝わるようにしたかった", "次は間を取りたい"]
    rows = praise.matches(scene, responses)
    assert len(rows) == 2 and not praise.prompt(scene, rows)
    assert not praise.matches(scene, responses + ["違います"])
    assert not praise.prompt(scene, praise.matches(scene, ["まだ分かりません"]))
    assert not praise.receive(dict(current=item, current_answers=[dict(text=responses[0], ai_question_context="何ですか？")]), "")
    assert not praise.receive(dict(current=item, interpretation_corrections=["違う"]), "")


@pytest.mark.parametrize("name", ["母", "先生", "コーチ", "妹", "友達", "父", "上司"])
@pytest.mark.parametrize("ending", ["が発表したかった", "はもう一度試したい"])
def test_intentions_do_not_switch_owner(name, ending):
    scene = praise.experience("うれしいけど、まだ納得できていない", "先生に発表を褒められた")
    prefix = ["話す速さ"] if ending.endswith("たかった") else ["話す速さ", "ゆっくり話したかった"]
    assert not praise.matches(scene, prefix + [name + ending])


@pytest.mark.parametrize("memo", [
    "嬉しいけど、先生は納得していない", "私は納得しているけど友達は満足できない",
    "嬉しいけど、まだ納得できないかもしれない", "納得できないとは言っていない",
    "うれしかった。でも、まだ納得できない。訂正、納得した。", "嬉しくなかった",
])
def test_no_invented_reservation(memo):
    assert not praise.read(_entry(memo))


def test_context_order_and_prior_feedback():
    event = "先輩に発表を褒められた"
    old = _entry("嬉しいけど、話す速さにはまだ納得できない", event)
    current = _entry("嬉しいけど、説明の順番にはまだ納得できない", event)
    example = dict(current=current, past_user_records=[dict(original=old)])
    for categories in [["仕事", "人間関係"], ["人間関係", "仕事"]]:
        current["category"] = categories
        text = praise.receive(example, "話す速さを改善できてよかったですね。")
        assert "お仕事" in text and text.index("話す速さ") < text.index("説明の順番")
        assert "改善" not in text
    current["category"] = ["学習", "仕事"]
    text = praise.receive(example, "")
    assert "話す速さ" not in text and "お仕事" not in text and "勉強" not in text


@pytest.mark.parametrize("tool,concern,project,step", [
    ("ミシン", "まっすぐ縫えるか", "入園バッグを縫いたいです", "端切れで直線縫いを試したいです"),
    ("裁縫道具", "厚い布を縫えるか", "小物入れを縫ってみたい", "手縫いを試したい"),
    ("スケッチブック", "まっすぐ描けるか", "街の景色を描きたい", "まずは鉛筆で描きたい"),
    ("シャープペンシル", "まっすぐ描けるか", "祖母の家を描きたい", "まずは線を描きたい"),
    ("鉛筆", "細かいところまで描けるか", "庭の花を描きたい", "まずは茎を描きたい"),
    ("色鉛筆", "曲線をきれいに描けるか", "月を描きたい", "影を描きたい"),
    ("絵の具", "細かいところまで描けるか", "花を描いてみたい", "色を試したい"),
    ("ペンタブレット", "曲線をきれいに描けるか", "似顔絵を描きたいです", "線を描きたいです"),
])
def test_a_project_and_a_trial_have_not_happened(tool, concern, project, step):
    scene = buying.experience("楽しみだけど少し不安", f"{tool}を買った")
    item = buying.parse(scene.feeling, scene.subject)
    rows = buying.answers_for(item, [concern, project, step])
    assert len(rows) == 3 and not buying.prompt(scene, rows)
    name = project.split("を")[0]
    assert name in buying.prompt(scene, rows[:2])[1]
    assert not buying.prompt(scene, buying.answers_for(item, [concern, "まずは" + project]))
    body = buying._compose(item, rows, "趣味", "")
    assert name in body and concern in body and "少しの不安" in body
    assert "描いた" not in body and "縫った" not in body and "試したんですね" not in body
    for other in ("妹が" + project, "訂正" + project, "まだ決めていない", "作品を仕上げた"):
        assert not buying.answers_for(item, [concern, other])
    assert not buying.answers_for(item, [concern, project, "先輩が" + step])
    assert not buying.answers_for(item._replace(tool="ギター"), [concern, project])


def test_a_follow_up_requires_the_same_speaker_words_and_degree():
    example = _entry("何度も練習したから嬉しかった", "先生に「演奏が心に残った」と言われた", "趣味")
    scene = praise.experience(example["memo"], example["memo_action"])
    source = dict(current=example, current_answers=[
        dict(text="やさしい音で弾きたかった", ai_question_context=scene.prompt)])
    line = "先生に「演奏が心に残った」と言ってもらえたなんて、とてもうれしかったんですね。"
    assert line in praise.receive(source, line)
    for other in ("先輩", "母", "友達"):
        assert other not in praise.receive(source, line.replace("先生", other))
    assert "少し" not in praise.receive(source, line.replace("とても", "少し"))
    assert "届いた" not in praise.receive(source, line + "きっとやさしい音が届いたんですね。")


def test_diary_does_not_replace_the_personal_follow_up():
    from cocolon_meaning_experience_engine import spoken_words
    entry = _entry("嬉しかった", "何度も書き直した提案書を上司に褒めてもらえた。", "仕事")
    text = spoken_words.receive(dict(current=entry), "上司が直してくれたんですね。")
    assert "お仕事" in text and "何度も書き直した提案書" in text and "上司に" in text
    assert "直してくれた" not in text and "取り組んできた" in text
    assert text.count("。") == 2
