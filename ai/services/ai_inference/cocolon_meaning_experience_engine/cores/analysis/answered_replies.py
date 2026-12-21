"""Keep a reply's authored reasons with the occasion the question names."""
from ... import emlis_question as questions


def checked_reply(issued, answers, memo, action):
    from ...emlis_thread_contracts import EmlisClarificationV1, SupplementalAnswerSource

    if (type(issued) is not tuple or type(answers) is not tuple or not memo or not action
            or any(type(q) is not EmlisClarificationV1 for q in issued)
            or any(type(a) is not SupplementalAnswerSource for a in answers)):
        return None
    scene = questions.pending_experience(memo, action)
    if not scene or scene.comparison != 'reply' or not 1 <= len(issued) == len(answers) <= 3:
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


def _reading(memo, action, reasons):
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
    return dict(title=topic + 'への返事', criterion=criterion, description=description,
                label=label, reason=reason, now=now)


def answered_structures(source, material, nodes, occupied):
    from .semantic_admission import _primary_structure_origins, _primary_structure_text_key
    reasons = {s.record_ref: s.reply_reasons for s in source.frozen.sources if s.reply_reasons}
    if not reasons:
        return
    origins = _primary_structure_origins(material, nodes)
    registered = {index: (ref, text) for index, text, ref, _ in source.fields}
    for number, member in enumerate(source.frozen.members, 1):
        current = reasons.get(member.saved_record_ref)
        if number in occupied or not current:
            continue
        fields = [f for f in material['fields'] if f['record'] == number]
        if (len(fields) < 3 or any(not f.get('fragment_is_complete_field', True)
                or registered.get(f['field']) != (member.saved_record_ref, f['text']) for f in fields)):
            continue
        if ([f['source_role'] for f in fields] != ['ORIGINAL_INPUT'] * 2 + ['SUPPLEMENTAL_ANSWER'] * (len(fields) - 2)
                or [f['field_path'] for f in fields[:2]] != ['memo', 'memo_action']):
            continue
        memo, action, *answers = [f['text'] for f in fields]
        reading = _reading(memo, action, current)
        if not reading or any(sum(text.count(reason) for text in answers) != 1 for reason in current):
            continue
        fields = fields[:2] + [f for f in fields[2:] if any(r in f['text'] for r in current)]
        # An excerpt may start at the current reply. The checked question
        # already binds both occasions. After restoring the selected quotes,
        # require this reply and every active reason, without any dispute.
        for field in fields:
            matches = [(n, u, q) for n, u, f, q in origins.values() if f['field'] == field['field']]
            if any(n['perspective'] != 'SELF' or u['unknowns']
                   or u['source_mode'] not in ('RECORDED', 'PERSON_JUDGMENT') for n, u, _ in matches):
                break
            if field['source_role'] == 'SUPPLEMENTAL_ANSWER':
                if any(reason in field['text'] and not any(reason in quote for _, _, quote in matches)
                       for reason in current):
                    break
            elif field['field_path'] == 'memo_action':
                if not any('今回は' + reading['now'] in quote for _, _, quote in matches):
                    break
        else:
            roots = tuple(dict(field=f['field'], quote=f['text']) for f in fields)
            visible = dict(scope='in_this_record', node_refs=[],
                           **{k: reading[k] for k in ('title', 'criterion', 'description')})
            words = '。'.join((memo.strip().rstrip('。．.'), action.strip().rstrip('。．.').replace('．', '。').replace('.', '。'),
                                reading['reason'] + 'からです。'))
            yield dict(visible=visible, scenes=[(roots, reading['label'], words)],
                       connection=None, comparison=False, answered_reply=True,
                       factor=_primary_structure_text_key(reading['title']))
            occupied.add(number)


def verified_reply(axis, node):
    if (node['node_kind'] != 'CHOICE_OUTPUT' or node['perspective'] != 'SELF'
            or node['context'] or node['unknowns'] or not node['evidence_badge_count']):
        return
    pieces = node['explanation'].split('。')
    if len(pieces) != 5 or pieces[-1]:
        return
    reasons = questions.compared_reply_reasons([pieces[3]])
    if reasons and (reading := _reading(pieces[0], '。'.join(pieces[1:3]), reasons)):
        if (reading['label'] == node['title'] and
                all(reading[k] == axis.get(k) for k in ('title', 'criterion', 'description'))):
            return reading
