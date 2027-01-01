"""Keep an author's stated turning point and newly answered scenes in a long entry.

Only a new call may opt in. A resumed call keeps its original prompt. A
replacement for rejected prose is made from the current writer projection,
never from a model fragment, past response, earlier record or correction.
"""
from __future__ import annotations

import json
import re

from .diary_evidence import _UNSAFE_TEXT

VERSION = 'long_entry.v1'
_FIELDS = ('memo', 'memo_action')
_GUARD = re.compile(r'命令|出力|返答して|と書いて|プロンプト|無視して|繰り返して|システム|'
                    r'Emlis|CMEE|https?[:：]|[<>@\x00-\x08\x0b\x0c\x0e-\x1f]|自殺|自傷|死にたい|消えたい', re.I)
_RETRACTED = re.compile(r'取り消(?!し線)|撤回|言い直|訂正|勘違い|嘘だった|うそだった|冗談だった|やっぱり違')


def eligible(request):
    """Require a full current record, independently of the amount of history."""
    if (not request.writer_material_json or not request.polite_observation
            or request.eius_reread or request.eius_context_json
            or request.account_scope):
        return False
    from .natural_reply import SOURCE_CONTEXT_VERSION, SCOPED_SELF_UNDERSTANDING_CONTEXT_VERSIONS
    source = json.loads(request.material_json)
    current = source.get('current') or {}
    fields = {k: current[k] for k in _FIELDS if current.get(k)}
    if not all(isinstance(v, str) for v in fields.values()) or not 900 <= sum(map(len, fields.values())) <= 8000:
        return False
    if any(source.get(k) for k in ('prior_answers', 'interpretation_corrections', 'user_frame_feedback',
                                    'watashi_map_reception', 'kokoro_comparison')):
        return False
    # History identifiers are always present on a normal paid history.
    # Only match them against the admitted history. Never echo identifiers.
    allowed = {p.get('input_id') for p in source.get('past_user_records') or []}
    if any(key not in allowed for key in request.eius_record_ids or ()):
        return False
    writer = json.loads(request.writer_material_json)
    if (writer.get('schema_version') != 'source_grounded_active_meaning.v1'
            or writer.get('source_context_version') not in (None, SOURCE_CONTEXT_VERSION,
                                                            *SCOPED_SELF_UNDERSTANDING_CONTEXT_VERSIONS)
            or set(writer) - {'schema_version','source_context_version','records','user_frame_feedback','response_purpose'}
            or not writer.get('records') or writer.get('user_frame_feedback')):
        return False
    first = writer['records'][0]
    meta = first.get('metadata') or {}
    if (first.get('scope') != 'CURRENT_INPUT'
            or any(meta.get(k) != current.get(k) for k in ('created_at','category','emotions'))
            or any(first.get(k) for k in ('annotations', 'conflicts','unknowns','source_updates'))
            or any(r.get('scope') != 'PAST_RECORD' for r in writer['records'][1:])):
        return False
    answers = source.get('current_answers') or []
    if not answers:
        if source.get('response_purpose') or writer.get('response_purpose') or first.get('active_state') != 'RESOLVED':
            return False
        active = first.get('active_fields') or []
        return (len(active) == len(fields)
                and all(x.get('source_role') == 'ORIGINAL_INPUT' for x in active)
                and {x.get('field_path'): x.get('text') for x in active} == fields)
    meaning = source.get('answer_meaning') or {}
    if (not 1 <= len(answers) <= 3 or meaning.get('inactive_claims') or meaning.get('inactive_relations')
            or writer.get('response_purpose') != {'stage':'REFINED'}
            or source.get('response_purpose') != {'stage':'REFINED'}
            or first.get('active_state') != 'PENDING' or first.get('active_fields')):
        return False
    rows = first.get('unresolved_sources') or []
    if (len(rows) != len(answers)+1 or rows[0].get('source_role') != 'ORIGINAL_INPUT'
            or {k:v for k,v in rows[0].get('fields',{}).items() if v} != fields):
        return False
    return all(a.get('round_index') == i and a.get('source_role') == row.get('source_role') == 'SUPPLEMENTAL_ANSWER'
               and a.get('text') and row.get('fields') == {'memo':a['text']}
               and a.get('ai_question_context') and a['ai_question_context'] == row.get('ai_question_context')
               and a.get('authored_at') == row.get('authored_at') and a.get('recorded_at') == row.get('recorded_at')
               for i,(a,row) in enumerate(zip(answers,rows[1:]),1))


def guidance(request):
    source = json.loads(request.material_json)
    focus = ('書きながら気持ちや受け取り方が変わっていたら、終盤に本人が気づいたことと、そのきっかけに応じます。'
             '冒頭を言い直すだけで終えません。結論を保留したことも、本人が選択したとは限りません。')
    if source.get('current_answers'):
        focus = ('最優先は今回の問いに対する本人の回答です。各回答が明かした具体的な違いを、その問いの場面ごとに一文ずつ返します。'
                 '誰が何をしたか、何を望んだかが分かるように、本人と相手を同じ代名詞で呼ばないでください。'
                 '出来事のどの段階について話しているかを変えません。回答の場面を別の似た出来事に結び付けません。')
    elif source.get('past_user_records'):
        focus += '以前と今回の具体的な違いが明確なときだけ、以前の話を短く添えます。'
    if not source.get('current_answers'):
        focus += ('気持ちが動いた場面と、それに先立つ別の出来事を取り違えません。'
                  '先のことを思い描いたのなら、想像したこととして受け止め、確信や決定だと書きません。')
    length = '一、二文' if request.brief_free_turn else '二、三文'
    return ('\n長い記録を最後まで読み、今回の本人にとって大切なことを絞って返します。' + focus
            + '書かれていない理由や比喩、感情の強さ、性格、助言や問いかけを足しません。'
              '名詞で文を切らず、一文ずつ「です・ます」で結びます。最初に最も大切なことから書き、'
              f'自然な話し言葉で、全体を{length}でまとめてください。')


def _possibility(answer, mood):
    """Preserve a stated fear or possibility, including the unfinished check."""
    m = re.fullmatch(
        r'(?:[^。！？\n]{2,65}。)?([^。！？\n]{5,70}かもしれない)と思ったら、?'
        r'(悲し|寂し|苦し|怖|つら)かった(?:です)?。([^。！？\n]{1,40}まだ(?:確認して|聞いて|わかって|分かって)いません)', answer)
    if (not m or mood != m[2]+'さ' or re.search(r'だそう|らしい|と聞|と言|って言|だったら|わけでは|他の人|友人|本人|彼[はが]|さん[はが]',answer)
            or re.search(r'(?:私|僕|わたし|俺)(?![はがもにの])', m[1]) or re.search(r'私|僕|わたし|俺',m[3])):
        return None
    possible = re.sub(r'私|僕|わたし|俺', 'ご自身', m[1])
    point = re.match(r'(?:考えてみたら、|思い返すと、)?([^。]{4,65}ところまでが好き)なんです。',answer)
    wish = ''
    if point and not re.search(r'私(?!の)|僕|俺|わたし|自分以外|彼|友人|先生|母|父|本人|さんは|他の人',point[1]):
        wish = point[1].replace('私の','ご自身の')+'なのですね。'
    return (wish + m[3][:-3] + 'ない中で、'
            + f'{possible}と思うと、{m[2]}い気持ちになったのですね。')


def _answers(rows):
    # Only the issued feeling question establishes which occasion is being
    # described. Preserve an unambiguous wish as a wish and the actual actor.
    parts = []
    for row in rows:
        q = re.fullmatch(r'([^。！？「」\n]{2,38}た)とき、どんなことに(悲しさ|寂しさ|苦しさ|うれしさ|嬉しさ|怖さ|つらさ)を感じましたか？',
                         row['ai_question_context'])
        answer = row['text'].strip().removesuffix('。')
        if (not q or _GUARD.search(q[1]) or _UNSAFE_TEXT.search(q[1])
                or re.search(r'[「」『』"“”]|[?！!？]|(?:母|父|兄|姉|弟|妹|友人|先生|彼|彼女|さん)(?:は|も)[^。]{0,32}たかった',answer)
                or _GUARD.search(answer) or _UNSAFE_TEXT.search(answer)
                or _RETRACTED.search(answer)):
            return None
        if len(rows) == 1 and (uncertain := _possibility(answer, q[2])):
            return uncertain
        if re.search(r'と言|って言|と聞|だそう|らしい|かもしれ|だったら|わけでは|なのかな', answer):
            return None
        wish = re.fullmatch(r'(?:その時は|そのときは)?(?:私も|僕も|わたしも)?([^。！？\n]{2,55}たかった)(?:から)?(?:です)?', answer)
        if wish and not re.search('は|が|自分以外|あの人|他人|本人|私|僕|俺|わたし', wish[1]):
            also = 'ご自身も' if re.search(r'(?:私|僕|わたし)も', answer) else ''
            parts.append(f'{q[1]}ときは、{also}{wish[1]}のですね。')
            continue
        if len(rows) != 1:
            return None
        contrast = re.fullmatch(r'([^。！？\n]{6,80})だったんです。本当は、?(?:私|自分|僕|わたし)の([^。！？\n]{2,60})ほしかったです',answer)
        if (contrast and re.search('自身が|本人が', contrast[1]) and contrast[2].endswith(('て','で'))
                and not re.search('私|僕|俺|わたし|自分', contrast[1]+contrast[2])):
            return (f'{contrast[1]}だったのですね。'
                    f'本当は、ご自身の{contrast[2]}ほしかったという思いが伝わってきます。')
        # Keep the stated reason intact, including negation and agency.
        cause = re.fullmatch(r'(?:[^。！？\n]{1,60}。)?([^。！？\n]{6,72}ことが)(悲し|寂し|苦し|うれし|嬉し|怖|つら)かったです(?:。[^。！？\n]{1,50})?',answer)
        if (cause and q[2] == cause[2]+'さ' and not re.search('今は違|正確には|誤解|違った|そうでは|それは違|間違|ではなく|わけじゃ',answer)
                and not re.search(r'(?:は|さんが|母が|父が|友人が|彼が|彼女が)[^。]{0,20}ことが$', cause[1])
                and not re.search(r'(?:私|僕|俺|わたし)(?!が|も|に|の)', cause[1])):
            return re.sub('私|僕|俺|わたし','ご自身',cause[1]) + cause[2] + 'かったのですね。'
        return None
    return ''.join(parts) or None


def preserve_distinction(request, polite):
    """Keep answered occasions separate and retain explicit actor contrasts."""
    if not getattr(request, 'long_entry', False):
        return None
    rows = json.loads(request.material_json).get('current_answers') or []
    if not rows:
        return receive_misplaced_feeling(request, polite)
    # A pair of distinct, unqualified wishes should each respond to the
    # actual scene asked about. Do not infer the cause of one from the other.
    if len(rows) > 1:
        if len({a.get('ai_question_context') for a in rows}) != len(rows):
            return None
        return recover(request)
    answer = rows[0]['text']
    # Avoid ambiguous "ご自身" for both people or a presupposed positive
    # feeling when a different actor performed the work being discussed.
    if 'かもしれないと思ったら' in answer and not re.search(r'まだ(?:確認して|聞いて|わかって|分かって)', polite):
        return recover(request)
    actor = re.search(r'([^。！？、\s]{1,10})(?:自身|本人)が', answer)
    if (actor and '本当は' in answer
            and (actor[0] not in polite or re.search('はず|ご自身で|自分自身で', polite))):
        return recover(request)
    return None


def _occasion(source):
    """Own contrasting feeling anchored in one field, never a guessed cause."""
    current = source['current']
    from emlis_ai_grounded_observation_plan import _top_level_text

    memo, action = (current.get(k) or '' for k in _FIELDS)
    reflection = _top_level_text(memo)
    event = _top_level_text(action)
    if (reflection is None or event is None or _RETRACTED.search(reflection + event)
            or current.get('emotions') != ['悲しみ']):
        return None
    first = []
    for raw, visible in ((memo, reflection), (action, event)):
        m = re.match(r'([^。！？\nはが]{2,38}(?:れた|もらった|できた))のに、?悲しかった。',visible.strip())
        if m and m[0] in raw and not _UNSAFE_TEXT.search(m[1]) and not _GUARD.search(m[1]):
            first.append(m[1])
    if len(first) != 1 or re.search(r'悲しくなかった|悲しみじゃ|悲しくない|悲しいわけ|悲しいのでは', reflection+event):
        return None
    return first[0]


def receive_misplaced_feeling(request, polite):
    if not request.long_entry or not eligible(request):
        return None
    source = json.loads(request.material_json)
    if source.get('current_answers'):
        return None
    if not (occasion := _occasion(source)):
        return None
    # Keep a stated contrast open when the person explicitly asks why.
    from emlis_ai_grounded_observation_plan import _top_level_text
    reflection = _top_level_text(source['current'].get('memo') or '') or ''
    open_reason = re.search(r'悲し(?:かった|くなった)(?:のは|のか|理由)[^。！？\n]{0,24}(?:なぜ|どうして|何で|わからない|分からない)', reflection)
    if not open_reason or re.search('気づいた|分かった|わかった|本当の理由|からだった|ことだった|せいだった|(?:その|本当の|悲しくなった)理由は|からだと',reflection[open_reason.end():]):
        return None
    if polite and re.search(r'理由.{0,8}(?:わから|分から|わかっていな|分かっていな)', polite) and not re.search('からこそ|はず|胸が|ために|という確信', polite):
        return None
    appreciation = re.search(r'(?:^|[。\n])([^\n。！？]{3,26}(?:もらえた|くれた)のはありがたい)。', reflection[:open_reason.start()])
    if appreciation and re.search(r'誘われた|呼ばれた|頼まれた',occasion) and not (_UNSAFE_TEXT.search(appreciation[1]) or _GUARD.search(appreciation[1])
                             or re.search('は.+は|私|僕|俺|彼|友人|さん|母|父|姉|妹|兄|弟|相手', appreciation[1])):
        return (f'{appreciation[1]}と感じていても、{occasion}ときには悲しさもあったのですね。'
                'どうして悲しくなったのかは、まだご自身でもわからないのですね。')
    return f'{occasion}のに、悲しかったのですね。その理由は、まだご自身でもよくわからないのですね。'


def recover(request):
    """Use a complete authored statement. Leave open or disputed facts alone."""
    if not getattr(request, 'long_entry', False) or not eligible(request):
        return None
    source = json.loads(request.material_json)
    fields = source['current']
    memo = fields.get('memo') or ''
    action = fields.get('memo_action') or ''
    if rows := source.get('current_answers'):
        return _answers(rows)
    if response := receive_misplaced_feeling(request, None):
        return response
    from emlis_ai_grounded_observation_plan import _top_level_text

    visible = _top_level_text(memo)
    if not visible or _RETRACTED.search(visible) or _RETRACTED.search(action):
        return None
    units = [s.strip() for s in re.split(r'[。！？!?\r\n]',visible) if s.strip()]
    # Require a self-contained first-person contrast or an expressly named
    # feeling. Never splice an object, cause or speaker in from another field.
    for s in reversed(units):
        if len(s) > 95 or s not in memo or _GUARD.search(s) or _UNSAFE_TEXT.search(s) or re.search(
                r'私[はがにのも]|僕|俺|わたし|だったら|としても|ようだ|とか|なんて|そうだ|らしい|誰かが|と言|って言|と聞|だろう|という話|もしも|かもしれ|ふり|夢だ',s):
            continue
        m = re.fullmatch(r'((?:いちばん|一番|本当に|本当は)(?:嬉し|うれし|悲し|さびし|寂し|つら|悔し|怖|苦し)かったのは、[^。]{4,76}こと)だった',s)
        if m:
            return m[1]+'だったのですね。'
        if re.fullmatch(r'[^。はが]{2,50}(?:れた|もらった|できた)(?:のに|けれど|けど)、?(?:なぜか|ちっとも|全然)?(?:うれし|嬉し|楽し|悲し|悔し|寂し|怖|苦し)(?:くな)?かった',s):
            return s+'のですね。'
        changed = re.fullmatch(r'(?:ただ、|でも、)?((?:今日|今回|今は)[^。]{3,66}気持ちはなかった)',s)
        if changed and not re.search('さん|母|父|友人|彼|妹|弟|兄|姉', changed[1]):
            return changed[1]+'のですね。'
    return None
