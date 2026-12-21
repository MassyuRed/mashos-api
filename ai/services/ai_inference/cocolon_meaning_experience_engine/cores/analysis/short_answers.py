"""A question can disambiguate an answer. Only the owner's words are evidence."""
import hashlib
import re

from .deferred_replies import _FINAL
from .ordinary_choice_evidence import _PLAN_CHANGE, _SELF_REFERENCE
from .paired_requests import _REASON, _REPLY, _SINGLE, _TASK, _known_reason, read_request_group

_PERSONAL_REPLY = re.compile(rf'{_SELF_REFERENCE}は、?(?P<task>{_TASK})(?:を|は)(?P<reply>{_REPLY})')
_UNBOUND_TASK = re.compile(r'(?:仮定|仮想|架空|訂正|例文|前者|後者|両方|片方)')
_BACKGROUND = re.compile(
    r'(?:(?:今日|昨日|その日)は、?)?(?:少し|とても|ちょっと)?'
    r'(?:緊張した|迷った|不安だった|安心した|ほっとした|予定(?:表)?を確認した|日程を確認した)。?')


_AMOUNT = r'(?:[1-9１-９][0-9０-９]?|[一二三四五六七八九]|[二三四五六七八九]?十[一二三四五六七八九]?)'
_DAY_HOURS = re.compile(r'(?:[1-9１-９]|[1１][0-9０-９]|[2２][0-4０-４]|[一二三四五六七八九]|十[一二三四五六七八九]?|二十[一二三四]?)')
_DURATION = rf'{_AMOUNT}(?:時間半?|分)'
_TIME_LIMIT = re.compile(rf'(?:{_DURATION}|{_AMOUNT}時間{_AMOUNT}分)(?:くらい|ぐらい)?(?:まで)?')
# The exact question supplies the context. Never turn a personal estimate
# into a statement about the time actually spent on a task.
_TIME_TOPICS = {
    'meal': ('食事の用意に時間をかけられないとき', '食事の支度に使える時間の目安'),
    'commute': ('いつもより早く家を出られたとき', '寄り道に使えそうな時間の目安'),
    'waiting': ('行列に並ぶか迷ったとき', '待てそうな時間の目安'),
    'move': ('体を動かす予定を立てるとき', 'ほかの用事に響かずに一度に体を動かせる時間の目安'),
    'tools': ('仕事や勉強の道具を共有するとき', 'ほかの人が待っているときに一度に使う時間の目安'),
    'quiet_time': ('家で一人で落ち着きたいとき', 'ほかの予定に響かずに確保できそうな時間の目安'),
    'messages': ('くつろいでいるときにメッセージが届いたら', '返信に使えそうな時間の目安'),
    'shift': ('いつもと違う日に出勤を頼まれたとき', '引き受ける場合に無理なく働けそうな時間の目安'),
    'leave_space': ('予定を入れない時間も残したいとき', '一日のうち用事に使いたい時間の目安'),
    'spare_time': ('空き時間に休む時間も残したいとき', '人のために使えそうな時間の目安'),
}
_LIMIT = re.compile(rf'(?:{_DURATION}(?:くらい|ぐらい)?(?:まで)?|(?:受付|発表|準備|後片付け|資料作り|資料の作成|会場の設営|設営|連絡|案内)(?:だけ|まで))')
_CRITERION = re.compile(r'(?:自分の)?(?:時間|予定|体力)に余裕がある(?:かどうか|こと)|'
                        r'(?:予定|都合|日程)が合う(?:かどうか|こと)|(?:自分の)?(?:予定|仕事|体調|空き時間|余裕)')


_REASON_ENDINGS = (
    ('ありませんでした', 'なかった'), ('ありました', 'あった'),
    ('足りませんでした', '足りなかった'), ('取れませんでした', '取れなかった'),
    ('取れました', '取れた'), ('合いませんでした', '合わなかった'), ('合いました', '合った'),
    ('空きました', '空いた'), ('入りました', '入った'),
    ('無かった', 'なかった'), ('なくて', 'なかった'), ('あって', 'あった'),
)


def _reason(text):
    # A bare fact is sufficient only in answer to a verified reason question.
    if not isinstance(text, str) or len(text) > 48:
        return
    text = re.sub(r'(?:から(?:です|だ)?|ため(?:です)?|ので|ことです|んです|のです|です)$', '',
                  text.removesuffix('。'))
    if _known_reason(text):
        return text
    # Only the wording in the explanation changes. The quote, the saved
    # answer and the owner check always use the complete original wording.
    for ending, plain in _REASON_ENDINGS:
        if text.endswith(ending):
            candidate = text.removesuffix(ending) + plain
            if _known_reason(candidate):
                return candidate


def reason_question_ids(owner, snapshot):
    # Theme answers are self-reports and do not reference another record.
    return [row['original']['id'] for row in snapshot['members']
            if (q := row.get('deep_insight')) and q.get('user_id') == owner
            and q.get('lane') == 'records' and _reason(row['original']['memo'])]


def verified_targets(owner, snapshot, material):
    """Join the two existing owner-scoped RPCs, rejecting stale IDs, versions and spans."""
    from ...deep_insight_question import _bind_anchor, _normal, _source, _text_key
    from ...emlis_thread_source import identity
    from .source_adapter import _time

    originals = {r['original']['id']: r['original'] for r in snapshot['members']
                 if 'deep_insight' not in r}
    answers = {r['original']['id']: r for r in snapshot['members'] if 'deep_insight' in r}
    current = {r['id']: r for r in material.get('records', ())}
    targets = {}
    for q in material.get('prior', ()):
        receipt = q.get('grounding_receipt')
        answer = answers.get(q.get('id'))
        if not answer or not isinstance(receipt, dict) or not _reason(answer['original']['memo']):
            continue
        issued = answer['deep_insight']
        if (issued.get('user_id') != owner or issued.get('lane') != 'records'
                or q.get('lane') != 'records' or q.get('theme') is not None
                or q.get('answer_text') != answer['original']['memo']
                or q.get('answered_at') != answer['original']['created_at']
                or q.get('question_text') != issued.get('question_text')
                or q.get('text_key') != _text_key(_normal(q['question_text']))
                or receipt.get('policy_version') != 'deep-insight.v2' or receipt.get('lane') != 'records'
                or receipt.get('focus') != 'REASON' or receipt.get('condition_key') is not None
                or q.get('question_key') != 'deep-insight-target-' + str(receipt.get('target_key'))):
            continue
        target = receipt.get('source_id')
        field = receipt.get('field')
        source, original = current.get(target), originals.get(target)
        if (not source or not original or field not in ('thought', 'action')
                or source.get('source_version') != receipt.get('source_version')
                or _time(source['created_at'], saved_utc=True) != _time(original['created_at'], saved_utc=True)
                or source.get('emlis_corrections') or source.get('emlis_answered_questions')):
            continue
        name, sibling = ('memo', 'memo_action') if field == 'thought' else ('memo_action', 'memo')
        text = original[name]
        start, end = receipt.get('start'), receipt.get('end')
        other = original.get(sibling)
        other_key = 'action' if field == 'thought' else 'thought'
        if (not text or source.get(field) != text or source.get(other_key) != other
                or type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text)
                or receipt.get('literal_sha256') != hashlib.sha256(text[start:end].encode()).hexdigest()):
            continue
        # The target key was issued for the entire ledger span, even when
        # only one clause appeared in the question. Rebuild it on the live row.
        reference = _source(source, field=field, text=text, recorded_at=source['created_at'])
        anchor = reference and _bind_anchor(reference, text[start:end])
        if not anchor or anchor.start != start or anchor.end != end:
            continue
        scope = (target, field, anchor.span_start, anchor.span_end)
        if q['question_key'] != identity('deep-insight-target', 'records', scope, 'REASON', None):
            continue
        if other:
            # Never use a second field as a source of unasked motives. Allow
            # only a neutral background or the exact request answered here.
            if not _BACKGROUND.fullmatch(other):
                event = _SINGLE.fullmatch(other.removesuffix('。')) if other_key == 'thought' else None
                decision = _PERSONAL_REPLY.fullmatch(text.removesuffix('。'))
                if not event or event['also'] or not decision or event['task'] != decision['task']:
                    continue
        targets[q['id']] = dict(source=target, path=name, start=start, end=end)
    return targets


def _decision(text, question, start, end):
    from ...deep_insight_decisions import delayed_replies, task_replies

    # Reuse the same speaker, timing, negation, correction and motive checks
    # as the question writer, and check the complete displayed wording.
    if len(text) > 240 or not 0 <= start < end <= len(text):
        return
    if (reply := _PERSONAL_REPLY.fullmatch(text.removesuffix('。'))) and reply[0] == text[start:end]:
        if _UNBOUND_TASK.match(reply['task']):
            return
        declined = reply['reply'].startswith('断')
        verb = '断る' if declined else '引き受ける'
        if question == f'「{reply[0]}」と書いていましたが、{verb}決め手になったのは何でしたか？':
            return '', reply['task'], '断った' if declined else '引き受けた'
        return
    if delayed := delayed_replies(text):
        last = delayed[-1]
        if (_UNBOUND_TASK.match(last.task) or last.reason or last.quote != text[start:end] or text.count(last.quote) != 1
                or not last.matches_later_question(question)):
            return
        action = '断った' if last.act.startswith('断') else '引き受けた'
        return last.requester, last.task, last.when + action
    matches = [r for r in task_replies(text) if not r.reason and r.question == question
               and r.quote == text[start:end] and text.count(r.quote) == 1]
    if len(matches) != 1:
        return
    item, = matches
    who = item.requester or read_request_group(text).who
    action = '断った' if item.act.startswith('断') else '引き受けた'
    time = {'翌日': '翌日に', 'その後': 'その後'}.get(item.when, '')
    return who, item.task, time + action


def _theme(theme, question, text):
    from ...deep_insight_theme import (
        THEME_DISPLAY_WORDING_CORRECTIONS, THEME_EDITING_FORMS, THEME_SCENES, THEME_SCENE_WORDING,
    )

    issued = question
    question = THEME_DISPLAY_WORDING_CORRECTIONS.get((theme, question), question)

    def matches(scene, angle='boundary'):
        key = theme, scene, angle
        return (key in THEME_EDITING_FORMS and question ==
                THEME_SCENE_WORDING.get(key, THEME_SCENES[theme][scene]) + '、' + THEME_EDITING_FORMS[key])

    value = text.removesuffix('。').removesuffix('です')
    if re.fullmatch(_AMOUNT, value):
        # A number by itself only takes a unit explicitly requested by
        # the original question. A display edit cannot supply that unit.
        if '何分' in issued:
            value += '分'
        elif '何時間' in issued and _DAY_HOURS.fullmatch(value):
            value += '時間'
        elif 'いくつ' in issued and (matches('week') or matches('short_day')):
            value += '件'
        elif '月に何回' in issued and matches('community'):
            value += '回'
        else:
            return
    if _TIME_LIMIT.fullmatch(value):
        for scene, (title, criterion) in _TIME_TOPICS.items():
            if matches(scene):
                return title, criterion, value
    if _LIMIT.fullmatch(value):
        if matches('collaboration'):
            return '共同作業の分担', '無理なく引き受けられそうな範囲', value
        if matches('favors'):
            return '人からの頼み事', '自分で無理なくできそうな範囲', value
    if matches('favors', 'priority') and _CRITERION.fullmatch(value):
        return '頼み事への返事', '引き受けるかどうかの決め手', value
    if matches('short_day') and re.fullmatch(rf'{_AMOUNT}(?:つ|件)(?:まで)?', value):
        return '自由な時間が少ない日', '一日に入れる予定の目安', value
    if matches('week') and re.fullmatch(rf'{_AMOUNT}(?:つ|件)(?:まで)?', value):
        return '一週間の予定を立てるとき', '一日に無理なくこなせそうな用事の目安', value
    if matches('community') and re.fullmatch(rf'(?:月に)?{_AMOUNT}回(?:くらい)?(?:まで)?', value):
        monthly = value if value.startswith('月に') else '月に' + value
        return '新しい集まりへの参加', '無理なく参加できそうな頻度', monthly


def add_answer_context(records, ordinals, questions, targets, fields):
    """The model may see only the matching field number and scope, never private IDs."""
    by_record = {f['record']: f for f in fields if f['source_role'] == 'USER_DEEP_INSIGHT_ANSWER'}
    for ref, question in questions.items():
        ordinal = ordinals.get(ref)
        answer = by_record.get(ordinal)
        if not answer or not answer.get('fragment_is_complete_field', True):
            continue
        row = records[ordinal - 1]
        if question.lane == 'theme' and _theme(question.theme, question.question_text, answer['text']):
            row['answer_theme'] = question.theme
        elif question.lane == 'records' and (link := targets.get(ref)) and _reason(answer['text']):
            source = ordinals.get(link['source'])
            found = [f for f in fields if f['record'] == source and f['source_role'] == 'ORIGINAL_INPUT'
                     and f['field_path'] == link['path'] and f.get('fragment_is_complete_field', True)]
            if len(found) == 1 and _decision(found[0]['text'], question.question_text, link['start'], link['end']):
                row['decision_source'] = dict(field=found[0]['field'], start=link['start'], end=link['end'])


def _reply_evidence(text, question, link, proof):
    from ...deep_insight_decisions import delayed_replies

    if not proof or any(mode != 'RECORDED' or not quote or quote not in text for mode, quote in proof):
        return
    selected = _decision(text, question, link['start'], link['end'])
    if not selected:
        return
    clauses = text.rstrip('。').split('。')
    when = ''
    if delayed := delayed_replies(text):
        last = delayed[-1]
        when = last.when
        # The PLAN sometimes repeats the request and the hold and misses
        # the last sentence. The separately verified issuing receipt above
        # names exactly that sentence. Require both earlier steps as well.
        if len(clauses) == 3 and clauses[-1] == last.quote:
            clauses = clauses[:-1]
    if all(any(clause in quote for _, quote in proof) for clause in clauses):
        return (*selected, when)


def structures(material, origins, occupied):
    from .semantic_admission import _primary_structure_text_key

    fields = {f['field']: f for f in material['fields'] if f.get('fragment_is_complete_field', True)}
    answers = {f['record']: f for f in fields.values() if f['source_role'] == 'USER_DEEP_INSIGHT_ANSWER'}

    def scene(field, label):
        return ([dict(field=field['field'], quote=field['text'])], label, field['text'])

    for row in material['records']:
        if 'decision_source' not in row and 'answer_theme' not in row:
            continue
        answer = answers.get(row['record'])
        if not answer or row['record'] in occupied:
            continue
        quotes = origins.get(answer['field'])
        # A PLAN may omit only the sentence-ending punctuation. Keep the
        # full saved original in the evidence, including its final stop.
        link = row.get('decision_source')
        reason = _reason(answer['text']) if link else None
        allowed = ('RECORDED', 'PERSON_JUDGMENT')
        if 'answer_theme' in row:
            # A desired limit can clarify a preference, never a past action.
            allowed += ('PERSON_WISH',)
        elif reason and quotes and len(quotes) == 1 and any(
                pattern.fullmatch(reason) for pattern in (_FINAL, _PLAN_CHANGE, _REASON)):
            # The model can label even a complete past scheduling fact as
            # a wish. Only the separately witnessed reply supplies the action.
            allowed += ('PERSON_WISH',)
        if not quotes or any(mode not in allowed
                             or quote not in (answer['text'], answer['text'].removesuffix('。'))
                             for mode, quote in quotes):
            continue
        question = row['deep_insight_question']
        if link:
            source = fields.get(link['field'])
            if not reason or not source or source['record'] in occupied or source['source_role'] != 'ORIGINAL_INPUT':
                continue
            selected = _reply_evidence(source['text'], question, link, origins.get(source['field']))
            if not selected:
                continue
            who, task, action, when = selected
            decision = f'{task}を{action}'
            title = f'{who}から頼まれた{task}' if who else f'{task}についての返事'
            verb = action.removesuffix('断った') + '断りました' if action.endswith('断った') else action[:-1] + 'ました'
            criterion, detail = f'{task}を{verb}。', f'決め手になったのは、{reason}ことです。'
            if when:
                title = f'{who}から頼まれた{task}を{action}とき'
                decision = f'{task}の返事を保留し、{action}'
                criterion = f'いったん返事を保留し、{when}、{task}を{verb.removeprefix(when)}。'
            scenes = [scene(answer, reason), scene(source, decision)]
            connection = ('CRITERION_EXPRESSION', '返事の決め手')
            scope = 'in_this_record'
        else:
            report = _theme(row['answer_theme'], question, answer['text'])
            if not report:
                continue
            title, criterion, value = report
            if criterion.endswith('な範囲') and re.match(_DURATION, value):
                criterion = criterion.removesuffix('な範囲') + f'なのは、{value}'
                label, detail = criterion, 'です。'
            else:
                label, detail = f'{criterion}は「{value}」', f'は「{value}」です。'
            scenes = [scene(answer, label)]
            connection, scope = None, 'self_report'
        if len(title) > 60 or any(len(label) > 80 for _, label, _ in scenes):
            continue
        yield dict(visible=dict(title=title, criterion=criterion, description=criterion + detail,
                               scope=scope, node_refs=[]), factor=_primary_structure_text_key(title),
                   scenes=scenes, connection=connection, comparison=False, paired_summary=True,
                   answer_context=True)
