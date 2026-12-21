"""Keep a reply's authored reasons with the occasion the question names."""
from ... import emlis_question as questions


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
        follow = questions.schedule_prompt(scene, words) if words else ('', scene.prompt)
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
        if not questions.weighing_answers(scene, words):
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


def _daily(memo, action, answers):
    scene = questions.pending_experience(memo, action)
    if not scene or not scene.daily_choice or not (rows := questions.weighing_answers(scene, answers)):
        return
    concern = rows[0].words
    topic, mood = concern['topic'], concern['mood']
    criterion = f'{topic}が{mood}です。' if mood else f'{topic}が気になっています。'
    context = [criterion[:-1]]
    title = scene.subject + 'で' + scene.feeling + 'とき'
    label = action.strip().rstrip('。．.')
    description = criterion
    if label:
        if label.endswith('ました'):
            past = label
        elif label.endswith('んだ'):
            past = label[:-2] + 'みました'
        else:
            past = label[:-1] + 'ました'
        description += past + '。'
    if len(rows) > 1:
        wish = rows[1].words['wish']
        description += f'「{wish}」と思っています。'
        context.append(f'希望は「{wish}」')
    if not label and len(rows) == 1:
        # One answered question can name a concern before any action.
        # Keep this tied to the original alternatives, not a general rule.
        decision = '買うかどうか' if scene.daily_choice == 'purchase' else 'どちらにするか'
        description += f'{decision}はまだ決まっていません。'
        label = criterion[:-1]
        return dict(title=title, criterion=criterion, description=description, detail=description,
                    context=context, label=f'{label}。{decision}は未定')
    detail = description
    if len(rows) == 3:
        value = rows[2].words['value']
        if value.endswith('たい'):
            detail += f'どちらにするかを決めるときは、「{value}」と考えています。'
            context.append(f'選ぶときは「{value}」')
        else:
            detail += f'選ぶときに大切にしたいのは「{value}」です。'
            context.append(f'大切にしたいのは「{value}」')
    return dict(title=title, criterion=criterion, description=description, detail=detail, context=context,
                label=(label or criterion[:-1]) + '。どちらにするかは未定')


def answered_structures(source, material, nodes, occupied):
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
        undecided = [dict(source_field=originals[0]['field'], source_quote=memo)] if not current else []
        for field in fields:
            matches = [(n, u, q) for n, u, f, q in origins.values() if f['field'] == field['field']]
            modes = {'RECORDED', 'PERSON_JUDGMENT'}
            if field['text'] in further or (not current and field['field_path'] == 'memo'):
                modes.add('PERSON_WISH')
            if any(n['perspective'] != 'SELF' or u['source_mode'] not in modes
                   or (u['unknowns'] and u['unknowns'] != undecided) for n, u, _ in matches):
                break
            if not current and not action and len(answers) == 1:
                # With just two fields, both the question's scene and the
                # complete reply must be present in the selected evidence.
                if not any(field['text'].strip().rstrip('。．.') == quote.strip().rstrip('。．.')
                           for _, _, quote in matches):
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
            literals = [memo, action]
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
        reading = (_daily(pieces[0], pieces[1], pieces[2:-1])
                   or _daily(pieces[0], '', pieces[1:-1]))
    elif node['node_kind'] == 'CHOICE_OUTPUT' and len(pieces) >= 5:
        reasons = questions.compared_reply_reasons([pieces[3]])
        if not reasons:
            return
        reading = _reading(pieces[0], '。'.join(pieces[1:3]), reasons, pieces[4:-1])
    else:
        return
    if (reading and reading['label'] == node['title']
            and all(reading[k] == axis.get(k) for k in ('title', 'criterion', 'description'))):
        return reading
