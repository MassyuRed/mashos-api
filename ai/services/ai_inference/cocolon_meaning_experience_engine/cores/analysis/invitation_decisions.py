"""Compare actual replies, never an incoming invitation or attendance inferred from a reply."""
import json
import re

from .ordinary_choice_evidence import (_INVITER, _INVITED_ACTIVITY, _INVITATION_SCHEDULE,
                                       _OTHER_ACTOR, _invitation_forms)

_TOPIC = rf'(?:{_INVITED_ACTIVITY}|[一-龥々ァ-ヶー]{{1,10}}(?:会|展|教室|講座|大会))'
_REPLY = re.compile(
    rf'(?:(?P<topic>{_TOPIC})の)?(?P<inv>お?誘い(?:を(?:断った|断りました|お断りした|お断りしました)|に応じ(?:た|ました)))'
    rf'|(?P<activity>{_TOPIC})に(?P<answer>(?:参加|出席)すると(?:返事を?し|返信し|答え)(?:た|ました))')
_CONTEXT = re.compile(
    r'(?:(?:お?返事|返信|回答)(?:を|は))?(?:急かされた|せかされた|急がされた|'
    r'(?:(?:明日|翌日|週末|来週|月曜(?:日)?|金曜(?:日)?|日曜(?:日)?)まで)?待って(?:もらえた|くれた))|'
    r'(?:予定|都合|日程)(?:が|は)(?:合った|合わなかった|空いていた|空いていなかった)|'
    r'(?:先約|予定|用事|仕事|時間|余裕)が(?:あった|なかった)|'
    r'(?:朝|翌朝|明日|翌日|次の日)(?:は|が)(?:早い|早かった|休みな|仕事な|早番な|休みだ|仕事だ|早番だ|休みだった|仕事だった)')
_SENTENCE = re.compile(
    r'(?:今日は|昨日は|先週は|今週は|今回は|前回は|前は|この日は|その日は)?'
    r'(?:私は)?(?P<reason>[^、。！？\n]{2,33}?)(?P<link>ので|から|ため)、(?:私は)?'
    r'(?P<reply>[^、。！？\n]{3,42})。?')


# Direct speech is useful only as the person's answer. Keep the entire
# surrounding sentence, including tense, uncertainty and the actual reason.
# Align the inviter with the activity independently of the direction of
# the verb. Repetition belongs to this occasion, not to the activity name.
_OCCASION = r'(?:また|(?:今日|昨日|今朝|先週|今週|今月|今年|今度|今回)も)?'
_FIRST_PERSON = r'(?:私|僕|俺|わたし|ぼく)'
_ACTIVITY = r'[ぁ-んァ-ヶー一-龥々]{1,16}'
# A name qualifies the relationship, and must match in full across records.
# Do not map two named friends back to the generic label "friend".
_NAME = r'[一-龥々ァ-ヶー]{1,6}(?:さん|くん|ちゃん)?'
# Compare these descriptions literally. Two differently described relatives
# must not collapse to the same cousin, sibling or parent.
_RELATIVE = r'(?:[祖伯叔義][父母]|[従義][兄姉弟妹]|甥|姪)'
_NAMED_PERSON = rf'(?:友人|友達|友だち|同級生|同僚|先輩|後輩|親友|{_RELATIVE})の(?P<name>{_NAME})'
# Preserve the complete description. A person from work and one from the
# neighbourhood are not interchangeable, even for an identical invitation.
_AFFILIATED = r'(?:近所|お隣|職場|会社|学校|大学|部活|サークル|町内会|同じクラス|同じ部署|同じマンション)の(?:人|方)'
_PERSON = rf'(?:{_INVITER}|{_RELATIVE}|幼なじみ|幼馴染|{_AFFILIATED}|{_NAMED_PERSON})'
_SCENE_TIME = r'(?:帰り際|帰り道|仕事帰り|放課後|昼休み|休み時間|帰宅後|仕事の後|授業の後)(?:に、?|、)'
# Keep a complete invitation and the response adjacent. An independent
# sentence or a temporal clause needs its own explicit first-person subject.
_VERB_LINK = r'(?:て、|たけど、|たが、|たので、|たけれど、)'
_TIME_LINK = r'(?:た(?:とき|時)に?、|(?:た|ました)。[ \t　]*|、)'
# The final causal link is outside the captured reason. An initial
# time + から inside that reason can instead mark when a condition began.
_TIME_ORIGIN = re.compile(
    r'^(?:(?:(?:昨日|今日|明日|翌日|当日|その日)の)?(?:早朝|朝|午前中?|昼|午後|夕方|夜)|'
    r'今朝|昨夜|昨日|今日|明日|翌日|当日|その日|先週|今週|来週|先月|今月|来月|[月火水木金土日]曜日?)から')
_DAY_PART = r'(?:早朝|朝|午前中?|昼|午後|夕方|夜)'
_CALENDAR_TOPIC = re.compile(
    rf'^(?:{_DAY_PART}|(?:(?:(?:先週|今週|来週|再来週|今度|次)の)?(?:[月火水木金土日]曜日?|土日|週末|平日|祝日)'
    rf'|先週|来週|再来週|翌朝|今朝|今夜|明後日|明日|翌日|当日|その日)(?:の{_DAY_PART})?)[はも]')
# Limit additive も to complete predicates about what can be brought,
# purchased or taken along. A bare name + も行ける remains ambiguous.
_ADDITIVE_REASON = re.compile(
    r'(?:[一-龥々ァ-ヶー]{1,10}も(?:一緒に)?'
    r'(?:(?:連れて|持って)(?:いけ|行け|こられ|来られ)|持ち込め|持参でき|同伴でき|買え|購入でき)'
    r'|(?:(?:愛|飼い|子|仔)?(?:犬|猫)|ペット)も一緒に(?:いけ|行け|こられ|来られ))(?:る|ない|た|なかった)')
_REPORTED = re.compile(
    rf'(?P<scene>{_SCENE_TIME})?(?P<prefix>{_OCCASION}(?:同じ)?)(?P<from>{_PERSON}|{_NAME})(?:'
    rf'(?:(?:に|から){_OCCASION}(?P<passive>{_ACTIVITY})[にへ]誘われ'
    rf'|が{_OCCASION}(?:{_FIRST_PERSON}を)?(?P<active>{_ACTIVITY})[にへ]誘ってくれ)'
    rf'(?:{_VERB_LINK}|(?P<time>{_TIME_LINK}))'
    rf'|から{_OCCASION}(?P<offer>{_ACTIVITY})のお?誘いが'
    rf'(?:来て、|あって、|来たけど、|あったけど、|(?:来た|あった)ので、(?={_FIRST_PERSON}は「)'
    r'|(?P<offer_time>(?:来た|あった)(?:とき|時)、|(?:来た|あった|来ました|ありました)。[ \t　]*)))'
    rf'(?P<self>{_FIRST_PERSON}[はが]、?)?'
    r'(?:(?P<reason>[^「」『』、。！？!?\n]{2,38}?)(?P<link>から|ので|くて|ため)、?)?'
    r'「(?P<words>(?:(?P<inside>[ぁ-んァ-ヶー一-龥々]{2,16}(?:[いだたるうむすくぐぶぬ]|な(?=ので)))(?:から|ので)、?)?'
    r'(?P<answer>[^「」『』。！？!?\n]{1,20}[！!]?))」(?P<particle>と|って)'
    r'(?P<verb>答え|言っ|返し|返事を?し|返信し|伝え|断っ|言い|断り)(?P<ending>た|ました)。?')
_DECLINE = re.compile(r'(?:(?:ごめん(?:なさい)?|今回は|今日は|今度は)[、，]?){0,2}'
                      r'(?:行かない|行けない|行けません|やめとく|やめておく|見送ります|見送る|パス(?:します|する)?|遠慮します|'
                      r'(?:参加|出席)(?:できません|できない|しない|しません)|欠席(?:する|します))(?:よ|ね)?')
_ACCEPT = re.compile(r'(?:私(?:も|は))?(?:行く|行きます|参加する|参加します|行こう|出席します)(?:よ|ね)?')
# Requesting time to reply is itself a response, without accepting or
# declining. Require the writer's own explicit, completed request.
_WAIT_FOR_REPLY = re.compile(r'返事[はを](?:もう少し|少し|ちょっと)?待って(?:ください|ね)?')
_REPORT_END = {'言っ': '言い', '断っ': '断り'}
# A second clause must itself be a first-person offer to prepare something.
# An unrestricted tail could instead retract or qualify the first clause.
_PREPARATION = re.compile(
    rf'[一-龥々ァ-ヶー]{{1,10}}は{_FIRST_PERSON}が'
    r'(?:買っ|持っ|取っ|作っ|送っ|揃え|そろえ|調べ|確かめ|(?:用意|手配|準備|予約|確認|購入|確保)し)'
    r'(?:ておく|とく)(?:よ|ね)?')


def _accepts(words):
    reply, sep, extra = words.partition('、')
    if sep and (not _PREPARATION.fullmatch(extra)
                or re.search(r'辞退|撤回|変更|代替|中止|欠席|パス|キャンセル|未定|保留', extra)):
        return False
    return bool(_ACCEPT.fullmatch(reply))


def _quoted(text):
    match = _REPORTED.fullmatch(text)
    if not match:
        return
    activity = match['passive'] or match['active'] or match['offer']
    # A causal clause may be either spoken or narrated. For a spoken
    # reason require an explicit speaker, retaining the entire quotation.
    inside = match['inside']
    if bool(inside) == bool(match['reason']):
        return
    reason = inside or match['reason']
    waiting = (match['self'] and inside and match['verb'] not in ('言っ', '言い')
               and _WAIT_FOR_REPLY.fullmatch(match['answer'])
               and re.search(r'(?:出てい?ない|決まってい?ない|[分わ]からない|気になる|確認できてい?ない)$', inside))
    needs_subject = (inside or match['scene'] or match['time'] or match['offer_time'] or match['prefix']
                     or match['particle'] == 'って' or not re.fullmatch(_INVITER, match['from']))
    if needs_subject:
        if not match['self']:
            return
        # Strip the temporal prefix for ambiguity checks only. Check the
        # remaining clause for a new speaker, another cause or a hedge.
        reason = _TIME_ORIGIN.sub('', reason)
        if not reason:
            return
        if re.search(r'から|ので|未定|保留|迷っ|かも|たぶん|多分|おそらく|場合|仮に|撤回|取り消|'
                     r'誘い|誘っ|聞かれ|尋ねられ|頼まれ|代筆|代理|別件|別の話', reason):
            return
        # A place or time followed by から is not a stated reason.
        if match['link'] == 'から' and not re.search(r'[いだたるうむすくぐぶぬ]$', reason):
            return
    if (_OTHER_ACTOR.search(reason)
            or re.search(rf'誘わ|断っ|誰|変更|訂正|つもり|代わり|と聞|と言|って言|(?:は|が)私に|'
                         rf'(?:{_INVITER}|{_RELATIVE}|彼女?|あの人|さん|くん|ちゃん)(?:は|が|も)', reason)
            or re.search(r'誘|が|は|を|って|から|たい|ない|たら|なら|への|と一緒', activity)):
        return
    # With a named subject in the lead, a bare "said" may still be
    # that person's speech. Require a reply verb or an explicit speaker.
    if match['active'] and not match['self'] and match['verb'] in {'言っ', '言い', '伝え'}:
        return
    if match['active'] or match['offer'] or needs_subject:
        # A second subject in the explanation makes an implicit reply ambiguous.
        condition = re.sub(r'^(?:今日|昨日|明日|翌日|当日|今週|今月|今回|今度)[はも]', '', reason)
        if needs_subject:
            condition = re.sub(r'^その日[はも]', '', condition)
        if not match['self'] and 'って' in condition:
            return
        # A terminal ～ってみたい is a wish to try an action, not a
        # reported utterance. Leave any earlier quotative って in scope.
        condition = re.sub(r'(?<=[一-龥々ぁ-ん])ってみた(?:い|かった)$', '', condition)
        # The contraction of ～っていた still describes a past state.
        # Do not remove reported speech before it, e.g. ～って言ってた.
        condition = re.sub(r'ってた$', 'っていた', condition)
        # 決まっていない is a negative continuous form, not reported speech.
        # Keep the rest of the reason subject to the usual speaker checks.
        if waiting:
            condition = re.sub(r'決まってい?ない$', '未確定', condition)
        # A directly attributed answer can name a day or a time of day.
        # Only change the ambiguity check, never the quotation.
        if match['self'] and inside and (day := _CALENDAR_TOPIC.match(condition)):
            condition = condition[day.end():]
            # Removing a calendar topic must not hide an additional actor.
            if (not condition or _OTHER_ACTOR.search(condition)
                    or ('が' in condition and not re.fullmatch(r'[^はがも]+が(?:ある|ない|あった|なかった)', condition))):
                return
        # In these complete predicates neither も nor the って in
        # 持っていける introduces another speaker.
        additive = match['self'] and inside and _ADDITIVE_REASON.fullmatch(condition)
        if ('に' in activity or re.search(r'(?:家族|両親|仲間|みんな|皆|メンバー|チーム)$', match['from'])
                or re.search(r'なら|たら|れば|かもしれ|らしい|そうだ|だろう|[はが]行[くけき]', condition)
                or (not additive and re.search(r'って(?!る|いる|いた|きた)|[はがも].+[がは]|^[一-龥々ァ-ヶー]+[はも]', condition))):
            return
    words = match['answer'].rstrip('！!')
    if match['self']:
        words = re.sub(r'^(?:今回は|今日は|今度は|今週は|その日は)[、，]?', '', words)
    no = bool(_DECLINE.fullmatch(words))
    if match['self'] and not no:
        words = words.removeprefix('うん、')
    if ((match['verb'] in {'言っ', '断っ'} and match['ending'] != 'た')
            or (match['verb'] in {'言い', '断り'} and match['ending'] != 'ました')):
        return
    if no:
        decision = 'decline'
    elif match['verb'].startswith('断'):
        return
    elif _accepts(words):
        decision = 'accept'
    elif waiting:
        decision = 'defer'
    else:
        return
    reply = ('「' + match['words'] + '」' + match['particle']
             + _REPORT_END.get(match['verb'], match['verb']) + 'ました')
    return activity, decision, reply, text[:match.start('words') - 1] + reply + '。', match['from']


def _read(text):
    if '「' in text:
        return _quoted(text)
    match = _SENTENCE.fullmatch(text)
    if not match:
        return
    context = match['reason']
    if not (_CONTEXT.fullmatch(context) or _INVITATION_SCHEDULE.fullmatch(context)):
        return
    # 「休みなので」 and 「休みだから」 carry different copulas.
    if (context.endswith('な') and match['link'] != 'ので') or (context.endswith('だ') and match['link'] != 'から'):
        return
    action = _REPLY.fullmatch(match['reply'])
    if not action:
        return
    topic = action['topic'] or action['activity'] or ''
    forms = _invitation_forms(action['inv'] or action['answer'], topic)
    if not forms:
        return
    prefix = (topic + ('に' if action['answer'] else 'の')) if topic else ''
    reply = prefix + forms[1]
    decision = 'decline' if '断' in (action['inv'] or '') else 'accept'
    return topic, decision, reply, text[:match.start('reply')] + reply + '。', ''


def _same_inviter(first, second):
    # A short name alone needs its exact qualified counterpart. Two
    # different relationships, even with the same name, remain distinct.
    if first == second:
        return not first or bool(re.fullmatch(_PERSON, first))
    for qualified, short in ((first, second), (second, first)):
        named = re.fullmatch(_NAMED_PERSON, qualified)
        if (named and named['name'] == short and not re.fullmatch(_PERSON, short)
                and not re.fullmatch(rf'{_FIRST_PERSON}|彼女?|自分|本人|相手|代理|一同', short)):
            return True
    return False


def _witnessed(text, title, evidence):
    """Require both the invitation and reply in the very same choice node."""
    whole = text.removesuffix('。')
    title = title.removesuffix('。')
    parts = tuple(root['quote'].removesuffix('。') for root in evidence)
    if not all(parts) or any(root['quote'] not in text for root in evidence):
        return False
    if parts == (whole,):
        return True
    first, stop, second = whole.partition('。')
    if len(parts) == 1 and title == whole:
        # An exact spoken answer can be the model's single anchor, but
        # a fragment of the answer cannot establish what was decided.
        spoken = whole.partition('「')[2].partition('」')[0]
        if parts[0] == spoken or (not stop and parts[0] in whole.partition('、')[::2]):
            return True
    if not stop or '。' in second:
        return False
    sentences = first, second.lstrip(' \t　')
    if len(parts) == 2:
        if parts == sentences:
            return True
        # PLAN may quote the invitation and the entire spoken answer
        # separately. The first sentence must be the node title and the
        # untouched memo must supply the speaker and reporting verb.
        match = _REPORTED.fullmatch(text)
        return bool(match and title == first and match['self'] and match['inside']
                    and parts[0] in (first, first.removeprefix(match['scene'] or ''))
                    and parts[1] == match['words'])
    return parts[0] in sentences and (title == whole or {parts[0], title} == set(sentences))


def _explicit_reply(text, node):
    """A recorded position can include an actual reply in the writer's own words.

    Require verbatim coverage from both the admitted facts and their ordered
    sources. A title, paraphrase or an isolated quote cannot supply a speaker.
    """
    match = _REPORTED.fullmatch(text)
    if not (match and match['self'] and match['inside'] and match['verb'] not in ('言っ', '言い')):
        return False
    if node['title'].removesuffix('。') not in (text.partition('。')[0], text.removesuffix('。')):
        return False
    facts = []
    for unit in node['units']:
        fact = ''.join(root['quote'] for root in unit['evidence'])
        if not fact or unit.get('fact') != fact:
            return False
        facts.append(fact)
    return ''.join(facts) == text


def comparison(prepared, nodes):
    from .semantic_admission import (SEMANTIC_MAP_OCCURRENCE_V24_PROFILE,
        _primary_structure_text_key, _semantic_v14_visible_text)
    if (prepared.prompt_version != SEMANTIC_MAP_OCCURRENCE_V24_PROFILE
            or not prepared.recover_witnessed_structures or prepared.active_source_updates
            or prepared.map_correction_sources_json or prepared.complete_choice_source_json or len(nodes) != 2):
        return []
    material = json.loads(prepared.material_json)
    if (material.get('primary_structure_reading') != 'karen.v3' or material.get('history_stage')
            or len(material['records']) != 2 or len(material['fields']) != 2):
        return []
    fields = material['fields']
    if len({f['record'] for f in fields}) != 2:
        return []
    sources = {number: text for number, text, *_ in prepared.fields}
    originals = {field['field']: field for field in fields}
    seen = {}
    for node in nodes:
        if (node['perspective'] != 'SELF' or node.get('node_kind') not in ('CHOICE_OUTPUT', 'SELF_POSITION')
                or len(node['units']) not in (1, 2)):
            return []
        evidence = [root for unit in node['units'] for root in unit['evidence']]
        if (any(unit['source_mode'] != 'RECORDED' or unit['unknowns'] for unit in node['units'])
                or len(evidence) not in (1, 2) or len({root['field'] for root in evidence}) != 1):
            return []
        field = originals.get(evidence[0]['field'])
        if (not field or field['source_role'] != 'ORIGINAL_INPUT' or field['field_path'] != 'memo'
                or not field.get('fragment_is_complete_field', True)):
            return []
        text = field['text']
        if sources.get(field['field']) != text or not _witnessed(text, node['title'], evidence):
            return []
        if node['node_kind'] == 'SELF_POSITION' or len(node['units']) == 2:
            if not _explicit_reply(text, node):
                return []
        seen[field['field']] = _read(text)
    pair = [seen.get(f['field']) for f in fields]
    if (not all(pair) or pair[0][0] != pair[1][0] or not _same_inviter(pair[0][4], pair[1][4])
            or pair[0][1] == pair[1][1]):
        return []
    topic = pair[0][0]
    title = topic + 'についての二つの返事' if topic else '誘いへの二つの返事'
    first, second = [p[3] for p in pair]
    visible = dict(title=title, criterion=first, description=first + second,
                   scope='across_records', node_refs=[])
    _semantic_v14_visible_text(prepared, (title, visible['description']), [f['text'] for f in fields])
    scenes = [([dict(field=f['field'], quote=f['text'])], p[2], p[3])
              for f, p in zip(fields, pair, strict=True)]
    return [dict(visible=visible, scenes=scenes, connection=('CONTEXT_CONTRAST', '返事の違い'),
                 comparison=True, paired_summary=True, preserve_record_context=True, factor=_primary_structure_text_key(title))]
