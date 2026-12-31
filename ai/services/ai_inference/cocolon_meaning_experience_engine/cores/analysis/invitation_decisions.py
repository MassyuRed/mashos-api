"""Compare actual replies, never an incoming invitation or attendance inferred from a reply."""
import json
import re

from .ordinary_choice_evidence import _INVITER, _INVITED_ACTIVITY, _INVITATION_SCHEDULE, _invitation_forms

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
_REPORTED = re.compile(
    rf'(?P<from>{_INVITER})(?:に|から)(?P<activity>[ぁ-んァ-ヶー一-龥々]{{1,16}})に'
    r'誘われ(?:て|たけど|たが|たので|たけれど)、(?:私は)?'
    r'(?P<reason>[^「」『』、。！？!?\n]{2,38}?)(?:から|ので|くて|ため)、?'
    r'「(?P<words>[^「」『』。！？!?\n]{1,20})」と'
    r'(?P<verb>答え|言っ|返し|返事を?し|返信し|伝え|断っ|言い|断り)(?P<ending>た|ました)。?')
_DECLINE = re.compile(r'(?:(?:ごめん(?:なさい)?|今回は|今日は|今度は)[、，]?){0,2}'
                      r'(?:行かない|行けない|行けません|やめとく|やめておく|見送ります|遠慮します|参加できません)(?:よ|ね)?')
_ACCEPT = re.compile(r'(?:私(?:も|は))?(?:行く|行きます|参加する|参加します|行こう|出席します)(?:よ|ね)?')
_REPORT_END = {'言っ': '言い', '断っ': '断り'}


def _quoted(text):
    match = _REPORTED.fullmatch(text)
    if (not match or re.search(rf'誘わ|断っ|誰|変更|訂正|つもり|代わり|と聞|と言|って言|(?:は|が)私に|(?:{_INVITER}|彼女?|あの人)(?:は|が)', match['reason'])
            or re.search(r'誘|が|は|を|って|から|たい|ない|たら|なら', match['activity'])):
        return
    no = bool(_DECLINE.fullmatch(match['words']))
    if ((match['verb'] in {'言っ', '断っ'} and match['ending'] != 'た')
            or (match['verb'] in {'言い', '断り'} and match['ending'] != 'ました')):
        return
    if not no and (not _ACCEPT.fullmatch(match['words']) or match['verb'].startswith('断')):
        return
    reply = '「' + match['words'] + '」と' + _REPORT_END.get(match['verb'], match['verb']) + 'ました'
    return match['activity'], no, reply, text[:match.start('words') - 1] + reply + '。', match['from']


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
