"""Owner-scoped rereads and limited reuse of the person's explanations.

Notes remain separate from observations. Only an explicit per-note choice
admits the author's explanation to a Piece, never the target or new reply.
"""
from __future__ import annotations

import asyncio
from dataclasses import replace
import json
import re

import httpx

from cocolon_meaning_experience_engine.emlis_thread_contracts import InterpretationCorrectionSource
from cocolon_meaning_experience_engine.interpretation_update import needs_explanation
from cocolon_meaning_experience_engine.natural_reply import prepare_natural_reply, validate_reply
from emlis_ai_safety_triage import build_emlis_safety_triage_decision
from emlis_thread_store import ThreadStoreError
from health_consent_guard import ConsentRequired, ConsentUnavailable, require_bound_consent
from supabase_client import sb_post_rpc
from user_text import has_user_text


async def _rpc(owner, action, *, map_note=False, **body):
    try:
        consent = await require_bound_consent(owner)
    except ConsentRequired:
        raise ThreadStoreError("health_consent_required", 403) from None
    except ConsentUnavailable:
        raise ThreadStoreError("health_consent_unavailable", 503) from None
    try:
        rpc = "emlis_map_update" if map_note else "emlis_interpretation_update"
        response = await sb_post_rpc(rpc, {
            "p_user_id": owner, "p_action": action, "p_body": body,
            "p_version": consent["version"], "p_revision": consent["revision"]}, timeout=8)
        result = response.json()
    except (httpx.HTTPError, ValueError):
        raise ThreadStoreError("eius_unavailable", 503) from None
    if not isinstance(result, dict):
        raise ThreadStoreError("eius_unavailable", 503)
    if result.get("error") == "paid" or result.get("code") == "42501":
        raise ThreadStoreError("eius_access_required", 403)
    if result.get("error") == "changed" or result.get("code") in ("23505", "40001"):
        raise ThreadStoreError("eius_changed", 409)
    if response.status_code != 200 or result.get("error"):
        raise ThreadStoreError("eius_unavailable", 503)
    return result


def _validate(text):
    if not isinstance(text, str) or not has_user_text(text) or "\x00" in text or len(text) > 2000:
        raise ThreadStoreError("eius_text_required", 422)


async def list_updates(owner, thread_id, cursor):
    values = await _rpc(owner, "list", thread_id=thread_id, cursor=cursor)
    items = values["items"]
    return {"items": items[:20], "next_cursor": items[19]["id"] if len(items) > 20 else None}


async def list_map_updates(owner, cursor):
    items = (await _rpc(owner, "list", map_note=True, cursor=cursor))["items"]
    return {"items": items[:20], "next_cursor": items[19]["id"] if len(items) > 20 else None}


async def change_map_update(owner, entry_id, *, action, expected_revision, explanation):
    # A bare disagreement is meaningful for the selected part of a map.
    if action == "edit":
        _validate(explanation)
    elif explanation is not None:
        raise ThreadStoreError("eius_unexpected_text", 422)
    result = await _rpc(owner, action, map_note=True, id=entry_id, expected_revision=expected_revision,
                        explanation=explanation)
    if result.get("ok") is not True:
        raise ThreadStoreError("eius_unavailable", 503)
    return {"ok": True}


async def change(owner, entry_id, *, action, expected_revision, explanation):
    if action == "edit":
        _validate(explanation)
        if needs_explanation(explanation):
            raise ThreadStoreError("eius_more_detail_required", 422)
    elif explanation is not None:
        raise ThreadStoreError("eius_unexpected_text", 422)
    return await _rpc(owner, action, id=entry_id, expected_revision=expected_revision,
                      explanation=explanation)


async def reread(service, owner, thread_id, *, target_event_id, target_text,
                 explanation, expected_revision, idempotency_key, include_in_piece=None, reread_id=None):
    from emlis_thread_service import _request

    service._require_write()
    if not service.eius_enabled:
        raise ThreadStoreError("eius_unavailable", 503)
    _validate(explanation)
    _validate(target_text)

    async def current_source():
        raw = await service.store.read(owner, thread_id=thread_id)
        if raw.get("tier") not in ("plus", "premium"):
            raise ThreadStoreError("eius_access_required", 403)
        snapshot = await service._hydrate(owner, raw)
        dto = service._dto(snapshot)
        current = dto.get("current_observation")
        if (not dto["can_correct"] or not current or dto["revision"] != expected_revision
                or current["event_id"] != target_event_id):
            raise ThreadStoreError("eius_changed", 409)
        text = current["text"]
        start = text.find(target_text)
        if start < 0 or text.find(target_text, start + 1) >= 0:
            raise ThreadStoreError("correction_target_must_be_unique_excerpt", 422)
        return snapshot

    snap = await current_source()
    binding = dict(thread_id=thread_id, target_event_id=target_event_id, expected_revision=expected_revision)
    if reread_id is not None and include_in_piece is not None:
        raise ThreadStoreError("eius_invalid_read_request", 422)
    extra = {}
    if reread_id is not None:
        extra["id"] = reread_id
    elif include_in_piece is not None:
        extra["include_in_piece"] = include_in_piece
    saved = await _rpc(owner, "reread" if reread_id is not None else "submit", **binding,
                       key=idempotency_key, target_text=target_text, explanation=explanation,
                       needs_detail=needs_explanation(explanation), **extra)
    row = saved["item"]
    if include_in_piece is not None and row.get("include_in_piece") is not include_in_piece:
        raise ThreadStoreError("eius_changed", 409)
    if include_in_piece is not None or not saved["acquired"]:
        return row

    # Ephemeral correction retains CMEE's source/answer and safety checks. It is
    # never appended to the event stream consumed by the Piece source adapter.
    reply_text = None
    try:
        request = _request(snap)
        control = request.emlis_thread
        correction = InterpretationCorrectionSource(
            row["id"], thread_id, snap["thread"]["data"]["original_source_ref"],
            target_event_id, target_text, explanation, row["created_at"])
        control = replace(control, interpretation_corrections=(*control.interpretation_corrections, correction))
        material, safety = prepare_natural_reply(replace(request, emlis_thread=control), current_only=True)
        if safety.normal_observation_allowed:
            material = replace(material, polite_observation=True, eius_reread=True)
            service._require_write()
            reply = await asyncio.wait_for(service.natural_reply_source(material), timeout=180)
            candidate = validate_reply(reply, material).text
            from emlis_current_map_explanations import receive_choice_purpose
            reading = receive_choice_purpose(json.loads(material.material_json), explanation, candidate)
            if reading != candidate:
                candidate = validate_reply(replace(reply, text=reading), material).text
            from cocolon_meaning_experience_engine.diary_attribution import review as check_attribution
            from cocolon_meaning_experience_engine.natural_reply import NaturalReplyError
            if (grounded := check_attribution(material, candidate)) and grounded.strip() not in (
                    target_text.strip(), explanation.strip()):
                try:
                    candidate = validate_reply(replace(reply, text=grounded), material).text
                except NaturalReplyError:
                    pass
            if candidate.strip() not in (target_text.strip(), explanation.strip()):
                reply_text = candidate
    except (ValueError, TimeoutError, httpx.HTTPError, RuntimeError):
        # The explanation was admitted. Distinguish generation failure from
        # a failed save, and never log the body or automatically call again.
        reply_text = None
    await current_source()
    service._require_write()
    if reread_id is not None:
        result = await _rpc(owner, "finish_reread", **binding, id=row["id"],
                            key=idempotency_key, reply_text=reply_text)
    else:
        result = await _rpc(owner, "finish", **binding, id=row["id"], reply_text=reply_text)
    return result["item"]


_ROLES = re.compile(r"後輩|先輩|上司|部下|同僚|新人|友達|友人|友だち|先生|生徒|母親|父親|兄弟|姉妹|家族|恋人|夫婦|子ども|息子|娘|同級生|部長|課長|(?<![一-龯])[父母兄弟姉妹夫妻](?![一-龯])")
_TERMS = re.compile(r"[一-龯々]{2,}|[ァ-ヶー]{3,}|[a-zA-Z0-9]{3,}")
_GENERIC = {"今日", "昨日", "明日", "今回", "今度", "自分", "仕事", "気持", "最近", "以前", "普通"}


_NAMES = re.compile(r"([A-Za-zＡ-Ｚａ-ｚ一-龥々ァ-ヶー]{1,10})(?:さん|くん|ちゃん|君|氏)(?:から|に|が|と|を|は|も)")
_ALIAS = {"友だち":"友達", "友人":"友達", "父親":"父", "母親":"母"}
_INTERACTION = re.compile(r"(手伝|頼まれ|頼ん|引き受け|断っ|誘わ|誘っ|相談|連絡|話し|話せ|伝え|教え|会っ|会え|聞い|練習|弾い|読ん|書い|確認|見直)")


def _people(text):
    roles = {_ALIAS.get(role, role) for role in _ROLES.findall(text)}
    names = {name for name in _NAMES.findall(text) if name not in roles}
    return roles, names


def _separate_people(today, previous):
    # A shared colleague cannot identify a different companion, nor does
    # the same role identify an unnamed person as a specific individual.
    return today != previous


_DIRECTION = (
    (re.compile(r"頼ん|頼みま|依頼し"), re.compile(r"頼まれ|依頼され")),
    (re.compile(r"誘っ|誘いま"), re.compile(r"誘わ|誘ってもら")),
)
_RECEIVED_HELP = re.compile(r"(?:て|で)(?:もら|貰|くれ|いただ|頂)")
_PARTICIPANT = re.compile(
    rf"(?P<who>{_ROLES.pattern}|[A-Za-zＡ-Ｚａ-ｚ一-龥々ァ-ヶー]{{1,10}}(?:さん|くん|ちゃん|君|氏))"
    r"(?P<case>から|に|へ|が|と|を|は)")
_NOUN = r"[一-龯々ァ-ヺーＡ-Ｚａ-ｚA-Za-z0-9０-９]{1,32}"
_ROLE_PREFIX = re.compile(rf"^(?:{_ROLES.pattern})の")
_TASK = re.compile(
    rf"(?P<object>{_NOUN}(?:の{_NOUN}){{0,4}})(?P<particle>を|について|に)"
    r"(?P<action>頼|依頼|相談|確認|見直|見せ|連絡|誘|参加|出席|申し込|応募|手伝|引き受け|断|選|買|見送|行[っきかく]|し(?=[たてまな]))")
_NEGATED_TASK = re.compile(
    r"(?:頼まれ?|誘われ?|断ら|買わ|選ば|見送ら|手伝わ|引き受け|見直さ|見せ|行か|申し込ま|し)(?:ない|なかった|ず)"
    r"|(?:頼んで|頼まれて|依頼して|依頼されて)(?:い?(?:ない|なかった)|いません)"
    r"|(?:頼み|頼まれ|誘い|誘われ|断り|買い|選び|見送り|手伝い|引き受け|見直し|見せ|行き|申し込み|し)ません"
    r"|(?:依頼|相談|確認|連絡|参加|出席|応募)(?:し|され)(?:ない|なかった|ず|ません)")
_PLANNED_TASK = re.compile(
    r"(?:頼む|頼もう|誘う|断る|買う|選ぶ|見送る|手伝う|引き受ける|見直す|見せる|行く|申し込む"
    r"|(?:依頼|相談|確認|連絡|参加|出席|応募)する)(?:予定|つもり|か(?:どうか)?[を、 ]?迷|かどうか|と思)")
_QUOTED_TASK = re.compile(r"「([^「」]*)」|『([^『』]*)』")


def _tasks(text):
    # Keep the noun modifying the task. "会議の資料の確認" and
    # "展示の資料の確認" can otherwise share every verb and most nouns.
    tasks = set()
    for match in _TASK.finditer(text):
        obj = _ROLE_PREFIX.sub("", match["object"])
        if _ROLES.fullmatch(obj):
            continue
        action = match["action"]
        # に can introduce a recipient or an adverb (e.g. 一緒に確認).
        # Only count a destination where the verb takes one.
        if match["particle"] == "に" and action not in {"参加", "出席", "応募", "申し込", "行っ", "行き", "行か", "行く"}:
            continue
        if action in {"頼", "依頼"}:
            action = "依頼"
        elif action in {"確認", "見直"}:
            action = "確認"
        elif action.startswith("行"):
            action = "行く"
        start = match.start("action")
        tasks.add((obj, action, bool(_NEGATED_TASK.match(text, start)), bool(_PLANNED_TASK.match(text, start))))
    return tasks


def _assigned_tasks(text):
    # Compare who handled each task, even when both records mention
    # exactly the same two people and exactly the same two activities.
    assigned = set()
    for part in re.split(r"[。！？\s]+|(?<![にへがとはを])、", text):
        actors = frozenset((_ALIAS.get(who, who), case) for who, case in _PARTICIPANT.findall(part))
        if actors:
            assigned.update((actors, task) for task in _tasks(part))
    return assigned


_ANSWER = (
    r"(?P<answer>断(?:った|りました)|引き受け(?:た|ました)|断(?:らなかった|りませんでした)"
    r"|引き受け(?:なかった|ませんでした))(?=[。！？!\s]|$)")
_JOB = r"[一-龯々ぁ-んァ-ヺーＡ-Ｚａ-ｚA-Za-z0-9０-９]{1,64}"
_REQUEST = re.compile(
    rf"(?P<who>{_NOUN}(?:さん|くん|ちゃん)?|友だち|子ども)(?:から|に)、?"
    rf"(?P<what>{_JOB})を(?:頼まれ|依頼され)")
_REQUEST_REPLY = re.compile(
    _REQUEST.pattern + r"(?:て、?|、|(?:た|ました)(?:。\s*|(?:ので|けど|けれども?|が)、?))"
    r"(?:(?:私|わたし|僕|ぼく|自分|俺)は、?)?" + _ANSWER)
_CANCEL_REQUEST = r"(?:取り消|取消|取り下げ|辞退|撤回|キャンセル)"
_NAMED_REPLY = re.compile(
    rf"(?:^|[。！？、\s])(?P<subject>{_JOB}?)"
    r"(?P<scope>(?:から)?の(?:依頼|お願い|頼み|方|ほう|分))?(?:だけ[はをも]?|[はをも])、?"
    rf"(?:{_ANSWER}|(?P<cancel>{_CANCEL_REQUEST}[^。！？!、\s]*))")


def _request_replies(text):
    # The same task may have been requested by two different people.
    # Compare each completed reply with its own requester, including
    # when the verb stands alone in an immediately following sentence.
    def reply(who, what, answer):
        return (_ALIAS.get(who, who), what, answer.startswith("断"), answer.endswith(("なかった", "ませんでした")))

    replies = [("direct", *reply(*match)) for match in _REQUEST_REPLY.findall(text)]
    # A later sentence may instead explicitly name the requester or
    # the job. Use this only to rule out a mismatch, never to fill in
    # a missing reply or infer that two requests were interchangeable.
    # Bare topics like "受付は" need an actual match in a written request.
    # "私は" in an adjacent answer is already handled above.
    named = {word for request in _REQUEST.findall(text) for word in request}
    for who, scope, answer, cancel in _NAMED_REPLY.findall(text):
        if not scope and who not in named:
            continue
        # Keep the whole cancellation clause. 辞退した and 辞退しなかった
        # share a stem, but give opposite answers to the same request.
        replies.append((cancel or "named", *reply(who, scope, answer)))
    return sorted(replies)


def _quoted_tasks(text):
    return {task for first, second in _QUOTED_TASK.findall(text) for task in _tasks(first or second)}


# A shared object does not establish that a message was sent. Compare
# handed-over items independently from other choices, before ranking by topic.
_TRANSFER = re.compile(
    r"(?<!見)(?P<verb>送信|送[っりらるれろ]|渡[しさすせそ]|提出|手渡[しさすせそ]|郵送|発送|"
    r"受け取[っりらるれろ]|受取[っりらるれろ]|受信|受領|届[いきかくけ])"
)
_COMPLETED_TRANSFER = re.compile(
    r"(?P<verb>送っ|送りまし|送信し(?:まし)?|渡し(?:まし)?|手渡し(?:まし)?|提出し(?:まし)?|"
    r"郵送し(?:まし)?|発送し(?:まし)?|受け?取っ|受け?取りまし|受信し(?:まし)?|受領し(?:まし)?|届い|届きまし)た"
    r"(?=$|[。．.！!\s])"
)
_TRANSFER_OBJECT = re.compile(rf"({_NOUN}(?:の{_NOUN}){{0,4}})を(?:{_NOUN}(?:さん)?(?:に|へ))?、?$")


# A later, verbless sentence may correct the object, recipient or even
# whether the action happened. Never attach a stored motive on that basis.
_DELIVERY_REPAIR = re.compile(
    r"^(?:いや[、,]|(?:違|ちが)(?:った|います|いました)|正確には|というより|そうじゃなく)|"
    r"(?:まだ|実際は|ただの|実際には|のに|は)?下書き(?:のまま|だ|で|に残|に入)|"
    r"未送信|未提出|送信エラー|宛先を間違|取消|キャンセル|撤回|人違い|ではなく|じゃなく|"
    r"(?:送り|出し|提出し|渡し|受け取り)忘れ")
# Separate a reason written in another sentence/field from a feeling
# after the handover, and from a participant marked with 〜から.
_DELIVERY_REASON = re.compile(
    r"理由(?:は|が|で)|頼まれて|言われて|仕方なく|やむを得ず|しかたなく|"
    r"(?:た|い|る|な|だ|す|ん|から)(?:から|ので|ため)(?:です|だ|でした|なんです)?$|"
    r"(?:たくて|たかった|たくなかった|たくなかったから|のため|のために)(?:ん?です|でした)?$")


def _transfers(record):
    """Return object, direction, participant and disposition, or defer if ambiguous."""
    # Spaces in the addressee, or before a reservation like つもり, are
    # not clause boundaries. Keep the two independently written fields apart.
    text = "。".join(re.sub(r"\s+", "", str(record.get(k) or "")) for k in ("memo", "memo_action"))
    if not _TRANSFER.search(text):
        return []
    if re.search(r'訂正|勘違い|取り消|やっぱり|実は|本当は|間違い|正しくは|言い直', text):
        return None
    actions = []
    for part in re.split(r"[。．.！!]+", text):
        verbs = list(_TRANSFER.finditer(part))
        if not verbs:
            if _DELIVERY_REPAIR.search(part) or _DELIVERY_REASON.search(part):
                return None
            continue
        match = _COMPLETED_TRANSFER.match(part, verbs[0].start())
        if _DELIVERY_REPAIR.search(part) or len(verbs) != 1 or not match or re.search(r"[「」『』“”]", part):
            return None
        prefix = part[:match.start()]
        obj = _TRANSFER_OBJECT.search(prefix)
        if not obj:
            return None
        # Keep the whole remaining addressee/subject, including names
        # and organizations outside our list of relationship terms.
        context = prefix[:obj.start()] + prefix[obj.start(1) + len(obj[1]) + 1:]
        participants = re.sub(r"^(?:今日|昨日|今回|前回)(?:は|も)、?", "", context)
        verb = match["verb"]
        if verb.startswith("受"):
            kind = "受取"
        elif verb.startswith("送"):
            kind = "送信"
        elif verb.startswith(("渡", "手渡")):
            kind = "手渡"
        else:
            kind = verb[:2] if not verb.startswith("届") else "到着"
        actions.append((obj[1], kind, participants))
    return actions


_PURCHASE = re.compile(r"を(?:買[いうえおわっ]|購入|返品|返却|売[るっりら]|手放)")
_BOUGHT = re.compile(r"を(?:(買った|買いました|購入した|購入しました)|買わなかった|買いませんでした|購入しなかった|購入しませんでした)$")


_FIRST_PERSON = r"(?:(?:私|わたし|僕|ぼく|自分|俺)[はが]、?)?"
_CAUSE = rf"(?P<reason>{_JOB})(?:ので|から|ため)、?"
_REASONED_REQUEST = re.compile(
    _REQUEST.pattern + r"(?:た|ました)。\s*" + _FIRST_PERSON + _CAUSE + _FIRST_PERSON + _ANSWER + r"。?")
_TASK_RESPONSE = re.compile(
    rf"(?:{_FIRST_PERSON}{_CAUSE})?" + _FIRST_PERSON + rf"(?P<what>{_JOB})を" + _ANSWER + r"。?")


def _single_reply(text):
    match = _REASONED_REQUEST.fullmatch(text) or _TASK_RESPONSE.fullmatch(text)
    if not match or re.search(r"[はがもを]|ではなく|じゃなく", match["what"]):
        return None
    reason = match["reason"] or ""
    if (any(p["case"] in ("は", "が") for p in _PARTICIPANT.finditer(reason))
            or re.search(r"ではなく|じゃなく|言った|と聞|らしい|(?:別の人|誰か)[はがも]", reason)):
        return None
    return match


def _conflicting_reply(record):
    """A single request can be contradicted in either original field."""
    from cocolon_meaning_experience_engine.choice_conflicts import choice_conflicts
    values = [str(record.get(k) or "") for k in ("memo", "memo_action")]
    replies = [match for text in values for match in _REQUEST_REPLY.finditer(text)]
    if not replies:
        # A reason may separate the request from the answer, or the
        # writer may name just the task. These matches can only veto
        # reuse, never establish who accepted or supply a missing reason.
        replies = [m for text in values if (m := _single_reply(text.strip()))]
    if len(replies) != 1:
        return False
    match, = replies
    # Preserve the polarity of the actual reply. A correction may
    # negate a refusal or contradict an earlier negative answer too.
    return any(choice_conflicts(text, match["answer"], target=match["what"]) for text in values)


def _purchase_scope(record):
    """Bind an earlier explanation to one confirmed choice, including its stated condition."""
    text = "。".join(re.sub(r"\s+", "", str(record.get(k) or "")) for k in ("memo", "memo_action"))
    if not _PURCHASE.search(text):
        return ()
    if re.search(r"[「」『』“”‘’\"？?]|訂正|勘違い|取り消|やっぱり|実は|本当は|間違い|言い直|正しくは|ではな(?:い|かった(?!ので|から))|じゃな|本当の理由|返品|返却|手放", text):
        return None
    choice = None
    for part in re.split(r"[。．.！!]+", text):
        if not part:
            continue
        event = _PURCHASE.search(part)
        if not event:
            # Another sentence may itself be an explanation or a reversal.
            if re.search(r"ため|から|ので|たくて|たかった|理由|やめ|撤回|つもり|していな|してません|嘘|取りやめ|キャンセル|売った|買わな|買ってな|買っていな|買いません|買えな|違いま|違った", part):
                return None
            continue
        completed = _BOUGHT.match(part, event.start())
        if not completed or choice is not None:
            return None
        # Drop only deictic time and the explicit first person. Keep any
        # other actor, recipient, object qualifier and condition intact.
        context = re.sub(r"^(?:今日|昨日|今回|前回)(?:は|も)、?", "", part[:event.start()])
        context = re.sub(r"^(?:私[はが]、?)", "", context)
        if not context or re.search(r"もし|ならば|つもり|はず|予定で|かもしれ", context):
            return None
        choice = context, bool(completed[1])
    if choice and choice[1]:
        from cocolon_meaning_experience_engine.choice_conflicts import choice_conflicts
        if (choice_conflicts(text, "買った") or choice_conflicts(text, "購入した")
                or re.search(r"(?:買っ|購入し)て(?:は)?(?:い?ません|い?な)|購入しませんでした", text)):
            return None
    return choice


# A season or a work schedule can be exactly what made the person choose
# the same activity for different reasons. Read only explicit modifiers,
# never the submission timestamp or a category inferred from the activity.
_SETTING = re.compile(
    r"(?:^|[。！？、\s]|(?:今回|前回|今日|昨日)[はも]?)"
    r"(?P<setting>出社する日|出勤する日|出社日|出勤日|在宅勤務の日|在宅勤務日|仕事[のが]ある日|仕事がない日|"
    r"平日|休みの日|休日|週末|[月火水木金土日]曜日|春|夏|秋|冬|晴れた日|晴れの日|雨の日|雨が降った日|雪の日|曇りの日)"
    r"(?=には|は|の|に|も|、|[。！？\s]|$)")
_PERIOD = re.compile(
    r"(?:^|[。！？、\s]|の|は|も)(早朝|朝|午前中?|昼休み|昼|午後|夕方|夜|寝る前|帰宅後|出勤前)"
    r"(?=には|は|に|も|、)")
_EQUIVALENT_SETTINGS = {
    "出社する日": "出勤日", "出勤する日": "出勤日", "出社日": "出勤日",
    "在宅勤務の日": "在宅勤務日", "休みの日": "休日", "仕事のある日": "仕事がある日",
    "晴れた日": "晴れの日", "雨が降った日": "雨の日",
}
# A task may be retracted without repeating its noun. A reason may be
# given in the other input field, after the decision it explains.
_AMENDMENT = re.compile(
    r"(?:^|[。！？\s])(?:いや[、,]|やっぱり違|そうじゃなく|正確には|訂正(?:です)?[、。:：]|違いました[。、])"
    r"|(?:実際には?|実際は|本当は)、?(?:(?:お願い|依頼)して|頼んで)い?(?:ない|なかった|ません)"
    rf"|(?:依頼|お願い|頼み|の方|のほう|の分)(?:だけ)?[をはも]?、?{_CANCEL_REQUEST}"
    r"|(?:では|じゃ)なく(?:て)?[、,]")
_SEPARATE_REASON = re.compile(
    r"(?:^|[。！？\s])(?:今回[はも]、?|今日[はも]、?)?"
    r"(?:理由は[^。！？\s]+|[^。！？、\s]{1,96}?(?:(?:た|い|る|だ|な|ん)(?:ため|から|ので)"
    r"(?:です|だ|なんです)?|たく(?:なく)?て|た(?:くな)?かった(?:んです|です)?|"
    r"(?:時間|余裕|都合|予定|用事)が(?:なかった|あった|重なった|入った)))"
    r"(?=$|[。！？\s])")


def _occasion(text):
    settings = frozenset(_EQUIVALENT_SETTINGS.get(day, day) for day in _SETTING.findall(text))
    return settings, frozenset(_PERIOD.findall(text))


# Only veto a comparison when both entries identify the same interaction.
# A reported conversation, regretted omission and stated wish are not
# evidence that the writer completed the action. Never infer a new fact.
_REPORT_CONTACT = re.compile(r"(?:と|って)(?:言|聞|話|教|伝)")
_CONTACT = re.compile(
    r"(?P<verb>言い返|伝え|話|聞|言|断|答え|教え|相談|連絡|返信|報告|電話|質問|返事|説明|確認|お願い)"
    r"(?:(?P<regret>(?:すれば|[えけせれ]ば|(?:し|っ|い)?ておけば|(?:し|っ|い)?たら)(?:良|よ)かった)"
    r"|(?P<wish>(?:し|い|き|り)?たかった)"
    r"|(?P<unwanted>(?:し|い|き|り)?たくなかった)"
    r"|(?P<absent>(?:でき|出来|られ|[しえけせれわかさら])?(?:なかった|ませんでした))"
    r"|(?P<passive>[わかさら]れ(?:た|ました))"
    r"|(?P<past>(?:っ|い|し)?た|(?:し|い|き|り)?ました))"
    rf"(?=$|[。．.!！、，\s]|んです|のに|けど|けれど|{_REPORT_CONTACT.pattern})")


def _contact_states(text):
    states = {}

    def collect(passage, quoted):
        for part in _CONTACT.finditer(passage):
            reported = quoted or bool(_REPORT_CONTACT.match(passage, part.end()))
            states.setdefault(part["verb"], set()).add((reported, part.lastgroup))

    # A sentence boundary inside a quote does not change the speaker.
    start = 0
    for quote in _QUOTED_TASK.finditer(text):
        collect(text[start:quote.start()], False)
        collect(quote[1] or quote[2] or "", True)
        start = quote.end()
    collect(text[start:], False)
    return states


def _different_event(today, previous, people, shared_activity):
    now, old = _contact_states(today), _contact_states(previous)
    if any(now[key] != old[key] for key in now.keys() & old.keys()):
        return True
    for sent, received in _DIRECTION:
        now = bool(sent.search(today)), bool(received.search(today))
        old = bool(sent.search(previous)), bool(received.search(previous))
        if any(now) and any(old) and now != old:
            return True
    if shared_activity and bool(_RECEIVED_HELP.search(today)) != bool(_RECEIVED_HELP.search(previous)):
        return True
    current, earlier = _tasks(today), _tasks(previous)
    if current and earlier and current != earlier:
        return True
    if _request_replies(today) != _request_replies(previous):
        return True
    if _quoted_tasks(today) != _quoted_tasks(previous):
        return True
    if sum(map(len, people)) == 1:
        # A coworker who checked the document and one we checked with
        # are not the same actor in this scene.
        now = {case for _, case in _PARTICIPANT.findall(today)}
        old = {case for _, case in _PARTICIPANT.findall(previous)}
        if now and old and ("が" in now) != ("が" in old):
            return True
    if sum(map(len, people)) > 1:
        # The same pair can exchange roles. Preserve the direction when
        # one person supplies something and another receives it.
        def participants(text):
            return {(_ALIAS.get(who, who), particle) for who, particle in _PARTICIPANT.findall(text)}
        if participants(today) != participants(previous):
            return True
        if current and earlier and _assigned_tasks(today) != _assigned_tasks(previous):
            return True
    return False


_INITIAL_REASON = re.compile(
    r"(?:^|[。！？\s])(?:今回|前回|今日|昨日)?(?:は、?)?"
    r"([^。！？、\s]{2,80}?[たいるなだすん])(?:ので(?!す)|から|(?<=た)ため、)、?[^。！？\s]+")
_FINAL_REASON = re.compile(r"のは、?([^。！？、\s]{2,80})から(?:です|だ|なんです)?(?=$|[。！？\s])")


def _stated_reasons(text):
    # An omitted subject is not positive evidence of who made a choice.
    # An explicitly different reason still rules out borrowing an older one.
    return set(_INITIAL_REASON.findall(text)) | set(_FINAL_REASON.findall(text))


def _distinct_choices(current, original, today, previous):
    # Use the map's reading of a stated decision, including its object,
    # condition and polarity. A new explicit reason takes precedence even
    # when the person made the same choice both times.
    if not any(link in today for link in ("ので", "から", "ため")):
        return False
    from emlis_watashi_map_context import _choice_key, _current_choice

    now = _current_choice(current)
    old = _current_choice(original) if now else None
    if old is not None:
        return _choice_key(now) != _choice_key(old)
    return bool(_stated_reasons(today) - _stated_reasons(previous))


def _undisputed_context(rows):
    # The private RPC returns a dispute only while it is the current
    # response to that observation. It may also return an earlier ready
    # explanation. Never send that explanation, or keep its guard live.
    # A previously saved explanation may itself be only a disagreement.
    # Do not turn it into evidence just because it predates this reading.
    rows = [dict(r, disputed=True, explanation=None)
            if not r.get("disputed") and needs_explanation(r["explanation"]) else r
            for r in rows]
    objections = {r["input_id"] for r in rows if r.get("disputed")}
    return [r for r in rows if r.get("disputed") or r["input_id"] not in objections]


def select_explanations(current, history, rows):
    """Rank only the already-admitted prior episodes. Never truncate a qualifier."""
    def scene(record):
        return " ".join(str(record.get(key) or "") for key in ("memo", "memo_action"))

    def terms(text):
        return {word for word in _TERMS.findall(text) if not _ROLES.fullmatch(word)} - _GENERIC

    text = scene(current)
    transfers = _transfers(current)
    purchase = _purchase_scope(current)
    conflicting = _conflicting_reply(current)
    occasion = _occasion(text)
    people, anchors = _people(text), terms(text)
    roles, names = people
    activities = set(_INTERACTION.findall(text))
    categories = set(current.get("category") or [])
    allowed = {r["input_id"]: r["original"] for r in history}
    chosen, ranked = [], []
    for row in _undisputed_context(rows):
        original = allowed.get(row["input_id"])
        if not original:
            continue
        if row.get("disputed"):
            # The writer is already reading this record. Keep its constraint
            # even for short entries with no shared nouns or named actors.
            # Neither the AI target nor a new motive goes into this marker.
            chosen.append(row)
            continue
        if conflicting or _conflicting_reply(original) or purchase is None or purchase != _purchase_scope(original):
            continue
        if transfers is None or transfers != _transfers(original):
            continue
        previous = scene(original)
        if occasion != _occasion(previous):
            continue
        if (text != previous and (_AMENDMENT.search(text) or _AMENDMENT.search(previous)
                or set(_SEPARATE_REASON.findall(text)) != set(_SEPARATE_REASON.findall(previous)))):
            continue
        past_people = _people(previous)
        past_roles, past_names = past_people
        if _separate_people(people, past_people):
            continue
        old_categories = set(original.get("category") or [])
        if categories and old_categories and categories.isdisjoint(old_categories):
            continue
        past_anchors = terms(previous)
        past_activities = set(_INTERACTION.findall(previous))
        shared = (anchors & past_anchors) - roles - past_roles - names - past_names
        same_activity = activities & past_activities
        if _different_event(text, previous, people, same_activity) or _distinct_choices(current, original, text, previous):
            continue
        # A shared verb such as 誘われた or 頼まれた cannot by itself
        # connect two different, explicitly written tasks or outings.
        subjects = anchors - roles - names - activities
        old_subjects = past_anchors - past_roles - past_names - past_activities
        if same_activity and subjects and old_subjects and subjects.isdisjoint(old_subjects):
            continue
        same_person = names & past_names
        same_role = roles & past_roles
        # "後輩" by itself must not transfer a reason from an unrelated
        # activity. Bare objections remain constraints on admitted history.
        if (not (same_activity or shared)
                and re.sub(r"\s+", "", previous) != re.sub(r"\s+", "", text)):
            continue
        score = len(shared) + 2 * len(same_role) + 3 * len(same_person)
        if score:
            score += len(same_activity)
        explanation = row["explanation"]
        from emlis_choice_reason import (different_named_choice, needs_choice_scope, opens_reply_edit,
                                         quoted_reply_revision, read_choice_reason)
        repairing = opens_reply_edit(original, explanation)
        if not score and not repairing:
            continue
        if not build_emlis_safety_triage_decision(current_input=explanation).normal_observation_allowed:
            continue
        # Leave the original intact in storage. The current map and later
        # observations must agree on which reason still belongs to this action.
        if repairing:
            revision = quoted_reply_revision(original, explanation, current=current)
            if not revision:
                continue
            # A short mixed-script task can have no two adjacent kanji.
            # Exact agreement of the complete task and answer is required.
            score = max(1, score)
            row = dict(row, explanation=revision[2])
        elif needs_choice_scope(explanation):
            from emlis_watashi_map_context import _current_choice
            choice = _current_choice(original)
            if not choice or not (scoped := read_choice_reason(choice, explanation)) or not scoped[0]:
                continue
            row = dict(row, explanation=scoped[1])
        elif different_named_choice(original, explanation):
            continue
        ranked.append((score, row))

    seen, remaining, slots = set(), 2000, 3
    for _, row in sorted(ranked, key=lambda pair: -pair[0]):
        value = row["explanation"]
        key = re.sub(r"\s+", "", value)
        if key in seen or len(value) > remaining:
            continue
        seen.add(key)
        chosen.append(row)
        remaining -= len(value)
        slots -= 1
        if slots == 0:
            break
    return chosen


async def read_context(owner, inputs):
    if not inputs:
        return []
    return _undisputed_context((await _rpc(owner, "context", inputs=inputs))["items"])


def guards(rows):
    return [[row["id"], row["revision"]] for row in rows]


def writer_inputs(material):
    history = json.loads(material.material_json).get("past_user_records", [])
    if material.meaning_profile is None:
        return history
    visible = {row["input_id"]: row for row in history}
    return [visible[key] for key in material.eius_record_ids if key in visible]


def attach(material, rows):
    numbers = {record["input_id"]: i for i, record in enumerate(writer_inputs(material), 2)}
    items = [{"record": numbers[row["input_id"]],
              **({"interpretation_disputed": True} if row.get("disputed") else
                 {"at": row["created_at"], "person_explanation": row["explanation"]})}
             for row in rows]
    return replace(material, eius_context_json=json.dumps(items, ensure_ascii=False, separators=(",", ":")))
