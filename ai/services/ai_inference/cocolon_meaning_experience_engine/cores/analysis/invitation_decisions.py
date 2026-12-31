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
_REPORTED = re.compile(
    rf'(?P<from>{_INVITER})(?:'
    rf'(?:に|から){_OCCASION}(?P<passive>{_ACTIVITY})[にへ]誘われ(?:て|たけど|たが|たので|たけれど)'
    rf'|が{_OCCASION}(?:{_FIRST_PERSON}を)?(?P<active>{_ACTIVITY})[にへ]誘ってくれ(?:て|たけど|たが|たので|たけれど)'
    rf'|から{_OCCASION}(?P<offer>{_ACTIVITY})のお?誘いが'
    rf'(?:来て|あって|来たけど|あったけど|(?:来た|あった)ので(?=、{_FIRST_PERSON}は「)))'
    rf'、(?P<self>{_FIRST_PERSON}は)?'
    r'(?:(?P<reason>[^「」『』、。！？!?\n]{2,38}?)(?:から|ので|くて|ため)、?)?'
    r'「(?P<words>(?:(?P<inside>[ぁ-んァ-ヶー一-龥々]{2,16}(?:[いだたるうむすくぐぶぬ]|な(?=ので)))(?:から|ので)、?)?'
    r'(?P<answer>[^「」『』。！？!?\n]{1,20}[！!]?))」と'
    r'(?P<verb>答え|言っ|返し|返事を?し|返信し|伝え|断っ|言い|断り)(?P<ending>た|ました)。?')
_DECLINE = re.compile(r'(?:(?:ごめん(?:なさい)?|今回は|今日は|今度は)[、，]?){0,2}'
                      r'(?:行かない|行けない|行けません|やめとく|やめておく|見送ります|見送る|パス(?:します|する)?|遠慮します|参加できません)(?:よ|ね)?')
_ACCEPT = re.compile(r'(?:私(?:も|は))?(?:行く|行きます|参加する|参加します|行こう|出席します)(?:よ|ね)?')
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
    if inside and (not match['self'] or re.search(r'から|ので|未定|保留|迷っ|かも|たぶん|多分|おそらく|場合', inside)):
        return
    reason = inside or match['reason']
    if (_OTHER_ACTOR.search(reason)
            or re.search(rf'誘わ|断っ|誰|変更|訂正|つもり|代わり|と聞|と言|って言|(?:は|が)私に|'
                         rf'(?:{_INVITER}|彼女?|あの人|さん|くん|ちゃん)(?:は|が|も)', reason)
            or re.search(r'誘|が|は|を|って|から|たい|ない|たら|なら|への|と一緒', activity)):
        return
    # With a named subject in the lead, a bare "said" may still be
    # that person's speech. Require a reply verb or an explicit speaker.
    if match['active'] and not match['self'] and match['verb'] in {'言っ', '言い', '伝え'}:
        return
    if match['active'] or match['offer'] or inside:
        # A second subject in the explanation makes an implicit reply ambiguous.
        condition = re.sub(r'^(?:今日|昨日|明日|翌日|当日|今週|今月|今回|今度)[はも]', '', reason)
        if inside:
            condition = re.sub(r'^その日[はも]', '', condition)
        if ('に' in activity or re.search(r'(?:家族|両親|仲間|みんな|皆|メンバー|チーム)$', match['from'])
                or re.search(r'なら|たら|れば|かもしれ|らしい|そうだ|って|だろう|[はが]行[くけき]', condition)
                or re.search(r'[はがも].+[がは]|^[一-龥々ァ-ヶー]+[はも]', condition)):
            return
    words = match['answer'].rstrip('！!')
    no = bool(_DECLINE.fullmatch(words))
    if ((match['verb'] in {'言っ', '断っ'} and match['ending'] != 'た')
            or (match['verb'] in {'言い', '断り'} and match['ending'] != 'ました')):
        return
    if not no and (not _accepts(words) or match['verb'].startswith('断')):
        return
    reply = '「' + match['words'] + '」と' + _REPORT_END.get(match['verb'], match['verb']) + 'ました'
    return activity, no, reply, text[:match.start('words') - 1] + reply + '。', match['from']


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
    return topic, '断' in (action['inv'] or ''), reply, text[:match.start('reply')] + reply + '。', ''


def comparison(prepared, nodes):
    from .semantic_admission import (SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, _primary_structure_origins,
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
    seen = {}
    for node, unit, field, quote in _primary_structure_origins(material, nodes).values():
        if (node['perspective'] != 'SELF' or node.get('node_kind') != 'CHOICE_OUTPUT'
                or unit['source_mode'] != 'RECORDED' or unit['unknowns']
                or len(node['units']) != 1 or len(unit['evidence']) != 1
                or field['source_role'] != 'ORIGINAL_INPUT' or field['field_path'] != 'memo'
                or not field.get('fragment_is_complete_field', True)):
            return []
        text = field['text']
        # A quoted reason alone is not evidence of the reply. Also require
        # the full sentence in this very node, checked against the input.
        whole = text.removesuffix('。')
        part = quote.removesuffix('。')
        if (sources.get(field['field']) != text or not part or quote not in text
                or (part != whole and (part not in whole.partition('、')[::2] or node['title'].removesuffix('。') != whole))):
            return []
        seen[field['field']] = _read(text)
    pair = [seen.get(f['field']) for f in fields]
    if (not all(pair) or pair[0][0] != pair[1][0] or pair[0][4] != pair[1][4]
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
