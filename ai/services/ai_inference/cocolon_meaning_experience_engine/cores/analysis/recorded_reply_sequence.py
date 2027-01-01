"""Compare completed answers independently of the reason for waiting.

Admit only complete, original, single-voice passages. Keep the two stages
separate even when no causal reading of either stage is licensed.
"""
from collections import defaultdict
import re


_REQUEST = re.compile(
    r'(?P<who>[一-龥々ぁ-んァ-ヶー]{1,14}?)(?:に|から)、?(?:また)?'
    r'(?P<task>[一-龥々ぁ-んァ-ヶー0-9０-９]{2,28}?)を'
    r'(?P<kind>頼まれた|依頼された|手伝ってくれと頼まれた|'
    r'代わってほしいと(?:言われた|電話があった|連絡があった))')
_HELD = re.compile(
    r'(?:返事[をは]?(?:(?:ひとまず|いったん|一旦)?保留(?:した)?|明日にした|あとにした|明日にすると伝えた)'
    r'|(?:すぐに?は?)?返事[がを]?(?:できなかった|しなかった)'
    r'|(?:返事は|返事を)?(?:明日|翌日)まで保留した|(?:明日まで)?(?:返事[をは])?(?:一日)?待ってもらった|即答できなかった'
    r'|(?:明日|翌日)返事をすると伝えた|お?返事は翌日に|一晩考えることにしました|一晩考えさせてもらった|明日返事しますと(?:伝えた|答えた))$')
_REPLY = re.compile(r'(引き受けた|断った|引き受けました|お引き受けしました|断りました|お断りしました|断りの(?:メール|返事|連絡)を(?:送った|した))$')
# Keep the implied actor of the request. Do not move across a reported
# speaker, a conditional answer, an intervening decision or a correction.
_CHANGE = re.compile(
    r'[「」『』“”"！？!?：:（）\n]|と言|と話|そうだ|らしい|という|代わりに|本当は|実は|別の依頼|他の依頼|もう一つ|'
    r'誰か|他の人|別の人|その人|かもしれない|とのこと|と伝え|に代わって|他の|別の頼み|別件|と頼|の代わり|代わって|頼みを|'
    r'断っ|断り|引き受け|頼まれ|返事|承諾|保留|即答|[はが]、?$')
_SELF = re.compile(r'^(?:私|僕|俺|自分)(?:は|が)、?')


# Normalize only the request boundary. A quotation is admissible only as
# the other person's request; a reported answer is never a personal action.
_ASK = re.compile(
    r'(?P<who>[一-龥々ぁ-んァ-ヶー]{1,14}?)(?:から|に)、?'
    r'「(?P<task>[一-龥々ぁ-んァ-ヶー0-9０-９]{2,28})をしてくれない[？?]」と'
    r'(?:電話があった|連絡があった|頼まれた|聞かれた)')
_INVITATION = re.compile(
    r'(?P<who>[一-龥々ぁ-んァ-ヶー]{1,14}?)(?:から|に)、?'
    r'(?P<task>[^「」、。]{2,28}を[一-龥々ぁ-ん]{1,12})(?:んで|て)くれないかと'
    r'(?:お?話がありました|頼まれました|聞かれました)')
_INVERTED = re.compile(
    r'(?P<task>[^「」、。]{2,28}を[一-龥々ぁ-ん]{1,12})(?:む|る)よう、?'
    r'(?P<who>[一-龥々ぁ-んァ-ヶー]{1,14}?)(?:から|に)頼まれました')


_VERBAL = re.compile(
    r'(?P<who>[一-龥々ァ-ヶーぁ-ん]{1,14}?)(?:から|に)、?(?:次の|今度の)?'
    r'(?P<task>[一-龥々ァ-ヶーぁ-ん]{2,26})を'
    r'(?P<verb>描いて|書いて|作って|撮って|読んで|運んで|まとめて|届けて|教えて|手伝って)'
    r'ほしいと(?:のこと|連絡があった|言われた|頼まれた|電話があった)')


def _request(text):
    text = re.sub(r'^(?:昨日|[月火水木金土日]曜(?:日)?)(?:は、?|、)', '', _SELF.sub('', text))
    text = re.sub('^また、?', '', text)
    if match := _VERBAL.fullmatch(text):
        return match['who'], match['task'], match['verb']
    if match := _ASK.fullmatch(text):
        task = re.sub(r'^([月火水木金土日]曜(?:日)?)に', r'\1の', match['task'])
        return match['who'], task, '頼まれた'
    if match := _REQUEST.fullmatch(text):
        return match.groups()
    # Compare a complete named occasion, object and action. Never infer
    # the missing verb from the other record or from the object alone.
    direct = _INVITATION.fullmatch(text)
    match = direct or _INVERTED.fullmatch(text)
    if not match:
        return
    task = re.sub('^(?:次|今度)の', '', match['task'])
    if not re.fullmatch(r'[一-龥々ァ-ヶー]{2,10}で[一-龥々ァ-ヶー]{1,12}を(?:一[冊曲件枚本部])?'
                        r'(?:読|編|見せ|教え|届け|まとめ|調べ)', task):
        return
    verb = 'む' if task.endswith(('読', '編')) else 'る'
    ending = verb if not direct else ('んで' if verb == 'む' else 'て')
    if match['task'] + ending not in text:
        return
    return match['who'], task + verb, '動作'


# Only identify clause boundaries and possible changes of speaker. The
# intervening circumstances are *not* classified into a list of reasons.
_JOIN = re.compile(r'(?:ので|ため|って|いて|して|きて|みて|くて|なく|れず|らず|られず|ず|'
                   r'知って|知り|分かり|わかり|聞き|思い|なり|痛み|思うと|不安で|心配で|気味で|'
                   r'重なり|決まり|やめて|見て|けて|めて|せて|べて|合わず|でいて|で)$')
# Do not treat an unrecognised subject as the owner. Time expressions,
# schedules and states can be topics but cannot themselves give a reply.
_NON_AGENT = re.compile(
    r'(?:予定|予約|日程|都合|先約|用事|仕事|約束|時間|休み|希望|期限|締め切り|'
    r'日|朝|夜|週末|週|月|年|時|昼間|午前|午後|夕方|[ヶか]月|開始|終了|開演|開店|閉店|開催|話|'
    r'こと|の|自信|体調|気持ち|余裕|方法|本|声|頭|喉|膝|腰|気|試験|模試)$')


def _same_voice(clause, task):
    if not clause or len(clause) > 72 or _CHANGE.search(clause):
        return False
    fragments = clause.split('、')
    if len(fragments) > 2 or not all(_JOIN.search(f) for f in fragments):
        return False
    for i, fragment in enumerate(fragments):
        if not i and len(fragments) == 2 and _SELF.match(fragments[1]):
            # The author is explicitly re-established after an embedded fact.
            continue
        # Only a fully embedded proposition can name another actor. The
        # perceiver and the person who answered must still be the writer.
        if re.fullmatch(r'[^はがも]{1,14}(?:が[^はがも]+てくれることになったので|'
                        r'も[^はがも]+(?:る|う|た|ない)と聞いて)', fragment):
            continue
        bound = re.sub(r'^(?:私|僕|俺|自分)も', '', _SELF.sub('', fragment))
        bound = bound.replace('子ども', '子供').replace('でも', 'で').replace('ても', 'て')
        nouns = re.findall(r'([^、はがも]+)[はがも]', bound)
        # A thing named in the request can itself be the topic of a
        # passive reported fact. Never admit it as the subject of a choice.
        if (len(nouns) == 1 and len(nouns[0]) >= 1 and nouns[0] in task
                and re.fullmatch(r'[^はがも]+は[^はがも]+(?:てある|である|になっている|にある)と(?:知って|聞いて)', fragment)):
            continue
        if not all(_NON_AGENT.search(noun) for noun in nouns):
            return False
    return True


def _read(text):
    if len(text) > 120 or re.search(r'[『』“”"！!：:（）\n]|訂正|と聞いた|と聞きました|そうです|人づて', text):
        return
    parts = text.removesuffix('。').split('。')
    if len(parts) != 3:
        return
    request, waiting, later = parts
    event = _request(request)
    when = re.match(r'^(?:翌日|次の日|翌朝)(?:(?:には|に|は|も)、?|、)|^今日(?:になって)?、', later)
    if not event or not when or (later.startswith('今日') and not request.startswith('昨日')):
        return
    who, task, kind = event
    if (re.search(r'は|が|の話|だった|から|私に|[をと]$', who)
            or kind != '動作' and (
                re.search(r'は|が|に|から|頼|返事|断っ|引き受け', task)
                or 'を' in task and not re.fullmatch(r'[^を]+を[^を]+(?:係|当番|役|仕事|作業)', task))):
        return
    waiting = _SELF.sub('', waiting).removeprefix('その日は')
    answer = _SELF.sub('', later[when.end():])
    hold, action = _HELD.search(waiting), _REPLY.search(answer)
    if not hold or not action:
        return
    before = waiting[:hold.start()].rstrip('、')
    context = answer[:action.start()].rstrip('、')
    if context.endswith('を'):
        if not context.endswith('、' + task.split('の')[-1] + 'を'):
            return
        context = context.rsplit('、', 1)[0]
    context = context.removesuffix('、今回は')
    before = before.removesuffix('その日は').rstrip('、').removesuffix('、いったん')
    if (before and not _same_voice(before, task)) or not _same_voice(context, task):
        return
    kind_key = '交代' if kind.startswith('代わって') else kind
    return (who, task, kind_key), '引き受け' in action[0], later


def reply_comparisons(material, occupied):
    from .semantic_admission import _primary_structure_text_key

    groups, fields = defaultdict(list), defaultdict(list)
    for field in material['fields']:
        fields[field['record']].append(field)
    for number, sources in fields.items():
        if number in occupied or len(sources) != 1:
            continue
        source, = sources
        if (source['source_role'] != 'ORIGINAL_INPUT' or source['field_path'] not in ('memo', 'memo_action')
                or not source.get('fragment_is_complete_field', True)):
            continue
        value = _read(source['text'])
        if value:
            key, accepted, later = value
            groups[key].append((source, accepted, later))
    for (_, task, kind), pair in groups.items():
        if len(pair) != 2 or pair[0][1] == pair[1][1]:
            continue
        topic = task + {'交代': 'の交代', '手伝ってくれと頼まれた': 'の手伝い'}.get(kind, '')
        title = f'{topic}を頼まれたときの返事'
        if kind == '動作':
            title = f'{task}よう頼まれたときの返事'
        if kind.endswith(('て', 'で')):
            title = f'{task}を{kind}ほしいと頼まれたときの返事'
        criterion = '二度ともその場では答えず、翌日に返事をしています。'
        scenes, details = [], []
        for source, accepted, later in pair:
            reply = '引き受けた' if accepted else '断った'
            scenes.append(([dict(field=source['field'], quote=source['text'])], '翌日に' + reply, source['text']))
            details.append(f'「{later}」')
        visible = dict(scope='across_records', title=title, criterion=criterion,
                       description=criterion + f'{details[0]}という記録と、{details[1]}という記録がありました。')
        yield dict(factor=_primary_structure_text_key(title), visible=visible, scenes=scenes,
                   connection=('CONTEXT_CONTRAST', '同じ依頼への翌日の返事'), comparison=True)