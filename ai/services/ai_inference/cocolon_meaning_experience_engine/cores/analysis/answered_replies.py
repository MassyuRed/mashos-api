"""Keep a reply's authored reasons with the occasion the question names."""
import re

from ... import emlis_question as questions


def closed_without_detail(text):
    """An exact, standalone close supplies no wish or priority to the map."""
    return re.fullmatch(
        r'(?:今は)?(?:(?:まだ)?(?:よく)?(?:分|わ)か(?:りません|らない)|'
        r'(?:答え|言い|話し)たく(?:ない|ありません))(?:です)?',
        text.strip().rstrip('。．.')) is not None


def _daily_rows(scene, answers):
    # A negative answer to a follow-up belongs only to that question.
    # Keep the proved concern (and wish). Silence or an unrelated answer
    # cannot be read this way.
    if (len(answers) in (2, 3) and answers[-1].strip().rstrip('。．.') in
            ('特にありません', '特にないです', '特にない', 'ありません')):
        return questions.weighing_answers(scene, answers[:-1])
    return questions.weighing_answers(scene, answers)


def checked_reply(issued, answers, memo, action):
    from ...emlis_thread_contracts import EmlisClarificationV1, SupplementalAnswerSource

    if (type(issued) is not tuple or type(answers) is not tuple or not memo or type(action) is not str
            or any(type(q) is not EmlisClarificationV1 for q in issued)
            or any(type(a) is not SupplementalAnswerSource for a in answers)):
        return None
    scene = questions.pending_experience(memo, action)
    if not scene or not (scene.comparison == 'reply' or scene.daily_choice) or not 1 <= len(issued) == len(answers) <= 3:
        return None
    words = []
    for index, (question, answer) in enumerate(zip(issued, answers), 1):
        follow = (questions.schedule_prompt(scene, words, issued_prompt=question.prompt_private)
                  if words else ('', scene.prompt))
        if (not follow or question.prompt_private != follow[1]
                or question.decision.target_kind != 'PERSONAL_EXPERIENCE_REASON'
                or question.thread_id != issued[0].thread_id or question.thread_id != answer.thread_id
                or question.parent_request_id != 'emlis-' + question.thread_id
                or question.original_source_ref != issued[0].original_source_ref
                or question.original_source_ref != answer.original_source_ref
                or question.question_id != answer.question_id
                or answer.round_index != index):
            return None
        words.append(answer.answer_text_private)
    if scene.daily_choice:
        # Verify the full sequence above, including the closing turn. Only
        # earlier, positively identified concerns/wishes can prove a choice.
        if len(words) > 1 and closed_without_detail(words[-1]):
            if not questions.weighing_answers(scene, words[:-1]):
                return None
        elif not _daily_rows(scene, words):
            return None
        return (), [None] * len(words)
    reasons = questions.compared_reply_reasons(words)
    if not reasons:
        return None
    # A revision can replace either reason. Keep each surviving literal in
    # its own answer envelope, in the writer's original order of reasons.
    rows = questions.weighing_answers(scene, words)
    bounds = [None] * len(words)
    if len(words) > 1 and any(r.replaces is not None for r in rows):
        for row in rows[:2]:
            text = words[row.position]
            offset = len(text) - len(text.lstrip())
            bounds[row.position] = tuple(offset + x for x in row.words.span('reason'))
    return reasons, bounds


def _reading(memo, action, reasons, further=()):
    scene = questions.pending_experience(memo, action)
    event = questions._REPEAT_OCCASION.fullmatch(memo.strip().rstrip('。．.'))
    if not event or not scene or scene.comparison != 'reply':
        return None
    topic = (f"{event['who']}に頼まれた{event['task']}" if event['task']
             else f"{event['who']}からの{event['outing']}のお誘い")
    polite = {'引き受けた': '引き受けました', '断った': '断りました', '参加した': '参加しました', '行った': '行きました'}
    reason = 'し、'.join(reasons)
    past, now = scene.subject, scene.feeling
    criterion = f'前回は{polite[past]}が、今回は{polite[now]}。'
    description = criterion + f'今回{now}のは、{reason}からです。'
    label = f'前回は{past}。今回は{reason}ので、{now}'
    detail, context = description, [f'今回{now}理由', reason]
    if further:
        rows = questions.weighing_answers(scene, [reason + 'からです。', *further])
        if not rows:
            return
        for row in rows[len(reasons):]:
            words = row.words.groupdict()
            if intent := words.get('intent'):
                detail += f'今回は「{intent}」という思いもありました。'
                if len(reasons) == 1:
                    context.append(f'今回の希望は「{intent}」')
            elif shared := words.get('shared'):
                detail += f'返事は違っても、どちらのときも大切にしていたのは「{shared}」です。'
                context.append(f'前回も今回も大切にしたことは「{shared}」')
    return dict(title=topic + 'への返事', criterion=criterion, description=description,
                label=label, reason=reason, now=now, detail=detail, context=context)


def _polite_preparation(part):
    if part.endswith('ました'):
        return part
    if part.endswith(('開いた', 'ておいた', 'でおいた')):
        return part[:-2] + 'きました'
    if part.endswith('作った'):
        return part[:-2] + 'りました'
    if part.endswith('んだ'):
        return part[:-2] + 'みました'
    return part[:-1] + 'ました'


def _daily(memo, action, answers):
    scene = questions.pending_experience(memo, action)
    if not scene or not scene.daily_choice or not (rows := _daily_rows(scene, answers)):
        return
    concern = rows[0].words
    topic, mood = concern['topic'], concern['mood']
    degree = concern['degree'] or ''
    particle = '' if topic.endswith('か') and mood else 'が'
    concern_text = mood + 'です' if mood else '気になっています'
    criterion = f'{topic}{particle}{degree}{concern_text}。'
    context = [criterion[:-1]]
    title = scene.daily_status + 'とき'
    label = scene.daily_preparation
    description = criterion
    if label:
        parts = questions.daily_clauses(label)
        label = '。'.join(parts)
        description += ''.join(_polite_preparation(part) + '。' for part in parts)
    if len(rows) > 1:
        wish = rows[1].words['wish']
        # Some prompts ask for a wish under a stated condition.
        # Preserve that condition in both the paragraph and the diagram.
        condition = {'outing': '行く', 'attendance': '参加する', 'enrollment': '申し込む',
                     'decline': '断る', 'ask_help': '話を切り出す', 'offer_help': '声をかける'}.get(scene.daily_choice)
        if scene.task_difficulty:
            condition = scene.task_approach
        if condition:
            description += f'もし{condition}としたら、「{wish}」と思っています。'
            context.append(f'{condition}場合の希望は「{wish}」')
        else:
            description += f'「{wish}」と思っています。'
            context.append(f'希望は「{wish}」')
    if len(answers) == 2 and len(rows) == 1:
        description += '今のところ、特に希望はありません。'
        context.append('今のところ、希望は特になし')
    decision = scene.daily_decision or scene.task_timing or ('買うかどうか' if scene.daily_choice == 'purchase' else 'どちらにするか')
    if not scene.held_link and not label and len(rows) == 1:
        # One answered question can name a concern before any action.
        # Keep this tied to the original alternatives, not a general rule.
        description += f'{decision}はまだ決まっていません。'
        label = criterion[:-1]
        return dict(title=title, criterion=criterion, description=description, detail=description,
                    context=context, label=f'{label}。{decision}は未定')
    detail = description
    moment = ('進めるとき' if scene.task_difficulty else
              '声をかけるとき' if scene.daily_choice == 'offer_help' else '伝えるとき')
    if len(answers) == 3 and len(rows) == 2:
        occasion = moment + 'に' if scene.held_link else '今回の選択で'
        detail += occasion + '、特に優先したいことはありません。'
        context.append('今回は特に優先したいことはなし')
    elif len(rows) == 3:
        value = rows[2].words['value']
        if scene.multiple_checks and scene.daily_decision:
            decision = scene.followup_decision
        if scene.held_link:
            if value.endswith('たい'):
                detail += f'{moment}は「{value}」と考えています。'
                context.append(f'{moment}は「{value}」')
            else:
                detail += f'{moment}に大切にしたいのは「{value}」です。'
                context.append(f'大切にしたいのは「{value}」')
        elif value.endswith('たい'):
            detail += f'{decision}を決めるときは、「{value}」と考えています。'
            context.append(f'選ぶときは「{value}」')
        else:
            when = 'いつにするかを決めるとき' if scene.task_timing else '選ぶとき'
            if scene.daily_decision:
                when = f'{decision}を決めるとき'
            detail += f'{when}に大切にしたいのは「{value}」です。'
            context.append(f'大切にしたいのは「{value}」')
    return dict(title=title, criterion=criterion, description=description, detail=detail, context=context,
                label=(label or criterion[:-1]) + '。' + (scene.feeling if scene.held_link else f'{decision}は未定'))


def _complete_daily_field(text, matches):
    # A recorded choice and a preparation can be two separately quoted
    # sentences in the same field. Neither one alone proves the pair.
    literal = text.strip().rstrip('。．.')
    quotes = {q.strip().rstrip('。．.') for _, _, q in matches}
    if literal in quotes:
        return True
    parts = questions.daily_clauses(literal)
    return len(parts) == 2 and all(part.strip() in quotes for part in parts)


def _pending_qualifications(memo, action, originals, supplements, *, preview):
    # A preparation and an unresolved decision can share one input field.
    # Only the decision clause can remain open by itself, never the action.
    number = originals[0]['field']
    allowed = {(number, memo)}
    if not action:
        for clause in questions.daily_clauses(memo.rstrip('。')):
            if (scene := questions.pending_experience(clause, '')) and scene.daily_choice:
                allowed.update(((number, clause), (number, clause + '。')))
    if preview:
        # Give the model a chance to review a literal concern alongside
        # the choice. Approval still requires that answer to be settled.
        first = supplements[0]
        allowed.add((first['field'], first['text']))
    return allowed


def held_answer_guidance(material):
    """Account for each verified reply, including replies after the action field.

    Only advise the PLAN author. The model still has to select the original
    quotes and the regular evidence and qualification checks still apply.
    """
    fields = material['fields']
    if (len(material['records']) != 1 or not 2 <= len(fields) <= 5
            or any(f.get('fragment_is_complete_field') is False for f in fields)):
        return ''
    originals = [f for f in fields if f['source_role'] == 'ORIGINAL_INPUT']
    answers = [f for f in fields if f['source_role'] == 'SUPPLEMENTAL_ANSWER']
    if (fields != originals + answers or not 1 <= len(answers) <= 3
            or [f['field_path'] for f in originals] not in (['memo'], ['memo', 'memo_action'])):
        return ''
    memo = originals[0]['text']
    action = originals[1]['text'] if len(originals) == 2 else ''
    scene = questions.pending_experience(memo, action)
    alternative = bool(scene and scene.daily_choice and 'それとも' in memo)
    if not scene or not (scene.held_link or alternative) or not _daily_rows(scene, [a['text'] for a in answers]):
        return ''
    slots = '、'.join(f"n{i}のu1はfield {f['field']}" for i, f in enumerate(fields, 1))
    if alternative:
        return (' 本人は二つの選択肢で迷っています。どちらかに決めたとは読みません。'
                '両方の選択肢と迷いを含む原文、確認したこと、本人の回答は欄ごとに分けます。'
                '気がかり、希望、大切にしたいことは本人の回答がある範囲で各欄を一つずつ引用します。'
                f'{slots}。全部で{len(fields)}項目です。一つの欄に二文ある場合は両方を引用します。')
    if scene.task_difficulty:
        return (' 本人の取り組みたい気持ち、進めにくさ、準備、回答を別々に読みます。'
                '準備から作業の進み具合を決めません。もし取り組む場合の希望は、実際の行動にしません。'
                '気がかり、希望、大切にしたいことは本人の回答がある範囲で各欄を一つずつ引用します。'
                f'{slots}。全部で{len(fields)}項目です。一つの欄に二文ある場合は両方を引用します。')
    return (' 今回、本人はまだ伝えていません。伝えたいこととためらい、準備、本人の回答を区別します。'
            '気がかり・もし伝える場合の希望・大切にしたいことは、回答のある範囲で各欄を一つずつ引用します。'
            f'{slots}。全部で{len(fields)}項目です。一つの欄に二文ある場合は両方を引用します。')


def answered_structures(source, material, nodes, occupied, *, preview=False):
    from .semantic_admission import _primary_structure_origins, _primary_structure_text_key
    reasons = {s.record_ref: s.reply_reasons for s in source.frozen.sources
               if s.reply_reasons or s.pending_daily_choice}
    if not reasons:
        return
    origins = _primary_structure_origins(material, nodes)
    registered = {index: (ref, text) for index, text, ref, _ in source.fields}
    for number, member in enumerate(source.frozen.members, 1):
        current = reasons.get(member.saved_record_ref)
        if number in occupied or current is None:
            continue
        fields = [f for f in material['fields'] if f['record'] == number]
        if (len(fields) < 2 or any(not f.get('fragment_is_complete_field', True)
                or registered.get(f['field']) != (member.saved_record_ref, f['text']) for f in fields)):
            continue
        originals = [f for f in fields if f['source_role'] == 'ORIGINAL_INPUT']
        supplements = [f for f in fields if f['source_role'] == 'SUPPLEMENTAL_ANSWER']
        if (not supplements or fields != originals + supplements
                or [f['field_path'] for f in originals] not in (['memo'], ['memo', 'memo_action'])):
            continue
        memo = originals[0]['text']
        action = originals[1]['text'] if len(originals) == 2 else ''
        answers = [f['text'] for f in supplements]
        if any(sum(text.count(reason) for text in answers) != 1 for reason in current):
            continue
        further = [text for text in answers if not any(r in text for r in current)]
        reading = _reading(memo, action, current, further) if current else _daily(memo, action, answers)
        if not reading:
            continue
        # An excerpt may start at the current reply. The checked question
        # already binds both occasions. After restoring the selected quotes,
        # require this reply and every active reason, without any dispute.
        # Only the exact unresolved alternative is already represented by
        # this pending-choice node. A disputed answer or action still blocks it.
        allowed = (_pending_qualifications(memo, action, originals, supplements, preview=preview)
                   if not current else set())
        for field in fields:
            matches = [(n, u, q) for n, u, f, q in origins.values() if f['field'] == field['field']]
            modes = {'RECORDED', 'PERSON_JUDGMENT'}
            if field['text'] in further or (not current and field['field_path'] == 'memo'):
                modes.add('PERSON_WISH')
            if any(n['perspective'] != 'SELF' or u['source_mode'] not in modes
                   or any((item['source_field'], item['source_quote']) not in allowed for item in u['unknowns'])
                   for n, u, _ in matches):
                break
            if not current and not action and (len(answers) == 1 or
                                               len(questions.daily_clauses(memo.strip().rstrip('。．.'))) > 1):
                if not _complete_daily_field(field['text'], matches):
                    break
            if field['source_role'] == 'SUPPLEMENTAL_ANSWER':
                if field['text'] in further and not any(field['text'].strip().rstrip('。．.') in quote
                                                         for _, _, quote in matches):
                    break
                if any(reason in field['text'] and not any(reason in quote for _, _, quote in matches)
                       for reason in current):
                    break
            elif current and field['field_path'] == 'memo_action':
                if not any('今回は' + reading['now'] in quote for _, _, quote in matches):
                    break
        else:
            if not current and not any(f['record'] == number and f['source_role'] == 'ORIGINAL_INPUT'
                                       for _, _, f, _ in origins.values()):
                continue
            roots = tuple(dict(field=f['field'], quote=f['text']) for f in fields)
            visible = dict(scope='in_this_record', node_refs=[],
                           **{k: reading[k] for k in ('title', 'criterion', 'description')})
            # Rebuild the compact explanation with sentence boundaries.
            # The roots above retain the original punctuation and line breaks.
            literals = ([memo, action] if current or action
                        else list(questions.daily_clauses(memo.strip().rstrip('。．.'))))
            if action and not current:
                literals[1:] = questions.daily_clauses(action.strip().rstrip('。．.'))
            if current:
                literals.append(reading['reason'] + 'からです')
            literals.extend(further)
            words = ''.join(t.strip().rstrip('。．.').replace('．', '。').replace('.', '。') + '。' for t in literals if t)
            yield dict(visible=visible, scenes=[(roots, reading['label'], words)],
                       connection=None, comparison=False, answered_reply=True, pending_choice=not current,
                       factor=_primary_structure_text_key(reading['title']))
            occupied.add(number)


def verified_reply(axis, node):
    if (node['perspective'] != 'SELF' or node['context'] or node['unknowns'] or not node['evidence_badge_count']):
        return
    pieces = node['explanation'].split('。')
    if pieces[-1] or not 3 <= len(pieces) <= 7:
        return
    if node['node_kind'] == 'STATE_CONTEXT':
        # The compact view stores sentences in source order, whether the
        # preparation was written in a separate field or beside the question.
        reading = (_daily(pieces[0], '', pieces[1:-1])
                   or _daily('。'.join(pieces[:2]), '', pieces[2:-1])
                   or _daily(pieces[0], '。'.join(pieces[1:3]), pieces[3:-1]))
    elif node['node_kind'] == 'CHOICE_OUTPUT' and len(pieces) >= 5:
        reasons = questions.compared_reply_reasons([pieces[3]])
        if not reasons:
            return
        reading = _reading(pieces[0], '。'.join(pieces[1:3]), reasons, pieces[4:-1])
    else:
        return
    if not reading or any(reading[k] != axis.get(k) for k in ('title', 'criterion', 'description')):
        return
    if reading['label'] == node['title']:
        return reading
    # Older purchase maps with a recorded action or a follow-up answer
    # used a generic decision label. Keep the exact saved text readable.
    if (node['node_kind'] == 'STATE_CONTEXT' and len(pieces) >= 4
            and reading['label'].endswith('。買うかどうかは未定')
            and node['title'] == reading['label'].removesuffix('買うかどうかは未定') + 'どちらにするかは未定'):
        return dict(reading, label=node['title'])
