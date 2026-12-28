"""Disabled B8 entry and original-snapshot grammar admission.

CMEE owns Piece source meaning, intent, ArtifactPlan and canonical text.
This module retains the existing caller shape; it does not retrieve saved inputs,
authenticate callers, create records, consume quota or enable a public route.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import re
from piece_v2_content_policy import unavailable, validate_source_meaning_preservation
from cocolon_meaning_experience_engine.piece_source import (
    SAVED_PIECE_PARAGRAPH_BREAK, _PLAIN_EVALUATION_MODAL, _ROLE,
)


@dataclass(frozen=True, repr=False)
class PieceSourceSnapshot:
    owner_id: str
    saved_input_id: str
    source_version: str
    original_text: str
    source_role: str = 'original'
    source_stage: str = 'normal_observation'
    # Optional complete saved-record projection, never a public payload. The
    # source builder verifies original_text against both written fields and
    # binds all metadata to the same immutable record before generation.
    saved_original_json: bytes | None = None


# This is a grammar operation, not a table of input sentences or generated
# closures. Only these unambiguously transitive predicates admit を insertion.
# Past copulas and quoted/nested focal clauses are deliberately not admitted.
# The negative ongoing state is the same source-written valuing predicate,
# not the distinct wish 大切にしたくない. Existing finite inflection, source
# binding and authorship preserve its negation/time; no intent is inferred.
_PREDICATES = ('大切にしたい', '大切にしている', '大切にしていない', '大切にしたくない',
               '望んでいる', '望んでいない', '選びたい', '選びたくない')


def _transitive_predicate_forms() -> tuple[tuple[str, ...], tuple[str, ...], frozenset[str]]:
    """Share finite forms of the existing predicates, not a new lexicon.

    The third set contains only plain bases licensed before a finite
    modal. A past member of that set can also modify the focal nominal;
    polite finite predicates cannot. All writers retain source wording.
    """
    predicates = list(_PREDICATES)
    past_predicates = []
    modal_predicates = set(_PREDICATES)
    for predicate in _PREDICATES:
        if predicate.endswith(('たい', 'たくない')):
            predicates.append(predicate + 'です')
            past = predicate[:-1] + 'かった'
            past_predicates.extend((past, past + 'です'))
            modal_predicates.add(past)
        elif predicate.endswith('いない'):
            stem = predicate[:-len('いない')]
            predicates.append(stem + 'いません')
            past_predicates.extend((stem + 'いなかった', stem + 'いませんでした'))
            modal_predicates.add(stem + 'いなかった')
        elif predicate.endswith('いる'):
            stem = predicate[:-len('いる')]
            predicates.append(stem + 'います')
            past_predicates.extend((stem + 'いた', stem + 'いました'))
            modal_predicates.add(stem + 'いた')
    return tuple(predicates), tuple(past_predicates), frozenset(modal_predicates)

# Bind the already-supported first-person spellings as source material. The
# writer and reference-linked continuity must use this same captured author.
# Past belongs to the embedded predicate, not the final copula or a word
# inside its object. Reuse the direct construction's plain past forms; neither
# polite relative predicates nor stacked modals gain admission here.
# The existing plain modal owner qualifies the WHOLE predicate, just as in
# the direct word order. Keep its literal wording inside the predicate span
# for the unchanged author and uncertainty/format checks; never infer a vow.
_FINITE_PREDICATES, _PAST_PREDICATES, _PLAIN_PREDICATES = _transitive_predicate_forms()
# One written comma after the explicit author's が is a clause pause,
# not part of the predicate or an inferred subject. Keep capture spans
# in the untouched source for the existing resolver and writer. Multiple
# separators, whitespace and missing/other authors gain no admission.
# After のは and its optional comma, a horizontal pause is a separator,
# not part of the object. The new gap arm cannot stop inside whitespace or
# consume another comma; the existing no-gap parse remains available.
_FOCUS = re.compile(r'^(?P<speaker>私|わたし|僕|ぼく|俺|おれ)が[、，,]?(?P<predicate>(?:(?:'
                    + '|'.join(map(re.escape, _PREDICATES)) + r')|(?P<past_predicate>'
                    + '|'.join(re.escape(p) for p in _PAST_PREDICATES if p in _PLAIN_PREDICATES)
                    + r'))(?P<modal>' + _PLAIN_EVALUATION_MODAL
                    + r')?)のは[、，,]?(?:[ \t\u3000]+(?![ \t\u3000、，,]))?'
                    r'(?P<object>.+?)(?:です|だ)[。！!]$')
_UNCERTAIN = re.compile(r'かもしれ|分から|わから|迷って|迷い|まだ決め|とは限ら|たぶん|おそらく')
_DEICTIC = re.compile(r'^(?:これ|それ|あれ|ここ|そこ|あそこ)(?:は|が|を|に|で|も)')
_NESTED = re.compile(r'[「」『』"“”]|(?:[がは]私)|(?:と(?:彼|彼女|上司|友人))')


# A final polite past action needs a written object and a supported predicate.
# Keep the established verbal-noun form and admit these exact lexical stems
# with the same affirmative or negative ending. No generic kana stem rule.
_OMITTED_ACCOUNT_OBJECT = re.compile(r'[一-龥々ァ-ヴ][一-龥々ァ-ヴーぁ-ん]{0,24}\Z')
_OMITTED_ACCOUNT_PREDICATE = re.compile(r'[一-龥々]{2,}し(?:ませんでした|ました)')
_ACCOUNT_LEXICAL_STEMS = r'(?:送り|読み|開け|終え|(?P<guarded_stem>始め|受け取り|閉め|書き|置き))'
_OMITTED_LEXICAL_PREDICATE = re.compile(_ACCOUNT_LEXICAL_STEMS + r'(?:ませんでした|ました)')
# An explicit declarative stop can also delimit the already-written polite
# nonpast forms of these same stems. Omitted stops retain the past-only
# grammar above; no kana stem, lexical entry or inferred time is introduced.
_PUNCTUATED_NONPAST_ACCOUNT_PREDICATE = re.compile(r'[一-龥々]{2,}し(?:ません|ます)')
_PUNCTUATED_NONPAST_LEXICAL_PREDICATE = re.compile(_ACCOUNT_LEXICAL_STEMS + r'(?:ません|ます)')
# These source-written clause operators have no kana-following boundary in
# the new account arm. A missing pause cannot make an unsupported condition
# or report into an unqualified account. Ambiguous source strings stay out.
_EXPLICIT_ACCOUNT_SCOPE = re.compile(
    r'ならば?|たら|れば|[えけげせてねべめ]ば|'
    r'(?P<report>(?:と|って)(?:言|い[ういわえっ]))')


def _has_unread_explicit_account_scope(sentence: str) -> bool:
    # 迷って owns its internal って; it is not reported speech, even when
    # followed by いた/いった. Check only finite report operators outside
    # already-written uncertainty words, never every と/って in the text.
    markers = tuple(_UNCERTAIN.finditer(sentence))
    return any(not (scope['report'] is not None and any(
        marker.start() <= scope.start() < marker.end() for marker in markers))
        for scope in _EXPLICIT_ACCOUNT_SCOPE.finditer(sentence))


def _unproved_explicit_account_object(obj: str) -> bool:
    # The final と of the existing nominalizer こと is a word boundary,
    # not a stranded case particle. No actor/name or nominal-word list is used.
    return bool(re.search(r'(?:[はがもにへでを]|(?<!こ)と)[、，, \t\u3000]*\Z', obj))
# Only an explicit calendar word and particle can intervene between を and
# the finite lexical predicate. The original wording remains the KEEP node.
_OMITTED_LEXICAL_TIME = re.compile(
    r'(?:今日|昨日|一昨日|おととい|今朝|昨夜|先日)(?:は|に)[、，,]?[ \t\u3000]*')
# Keep the added action/time arm out of quantified questions and conditional
# prefixes, without reclassifying the previously supported sentence shapes.
_OMITTED_NEW_PREFIX_GUARD = re.compile(
    r'(?:何の|なにの)(?![一-龥々ァ-ヴぁ-ん]{1,16}も(?:ない|無い))|'
    r'いくつの|(?:何|なん)(?:件|枚|冊|通|個)の|'
    r'[えけげせてねべめ]ば(?=[、，,\s一-龥々ァ-ヴ])')
_OMITTED_LEXICAL_SCOPE = re.compile(
    r'(?:^|[、，,\s])(?:もし|仮に|たとえ)|'
    r'(?:ならば?|たら|れば)(?=[、，,\s一-龥々ァ-ヴ])|'
    r'場合(?:[、，,\s]|は|には|でも)|'
    r'(?:と|って)(?:言われ|言った|言って|言いました|聞いた|聞いて|聞きました|'
    r'伝えた|伝えて|伝えました|話した|話して|話しました|書いた|書いて|書きました)')
# Reject common written question cues even without a question mark. Read a
# complete cue, not the interior of ほとんどの or an indefinite construction
# such as どこにも / どうしても. For newly excluded particles, require an
# overt non-hiragana boundary after も; もらった / もぐった / もって must
# not masquerade as that particle. Ambiguous hiragana continuations retain
# refusal. The existing いつも exclusion is unchanged; 誰/だれ uses the same
# bounded も/でも boundary. None supplies a predicate or sentence ending.
_OMITTED_ACCOUNT_QUESTION = re.compile(
    r'何を|なにを|ど(?:れ|ちら|なた)(?!も|か|でも)|(?<!ほ)(?<!ほとん)どの|'
    r'どう(?:いう|やって(?!も(?=[^ぁ-ん]|\Z))|して(?!も(?=[^ぁ-ん]|\Z))|いった)|'
    r'どこ(?:で(?!も)|に(?!(?:も|でも)(?=[^ぁ-ん]|\Z))|の|へ|から|まで(?!も)|を|が|は|と)|'
    r'(?<![こそあど])いつ(?!も|か|でも|までも)|(?:なぜ|何故)(?!か)|'
    r'何時(?:に|の|まで(?!も)|から|頃|ごろ)|'
    r'(?:誰|だれ)(?:が|の|を|に|と|から|まで|へ|で)(?!(?:も|でも)(?=[^ぁ-ん]|\Z))')


def _is_unpunctuated_account(text: str, *, allow_nonpast: bool = False) -> bool:
    obj, particle, predicate = text.rpartition('を')
    # A horizontal pause after the written object particle does not change
    # the finite predicate. Inspect this view only: the source, KEEP writer
    # and evidence spans retain every separator. Do not cross a line break.
    predicate = predicate.lstrip(' \t\u3000')
    clause = text.lstrip()
    # A pause before を is outside the written nominal object. Keep the
    # exact object/source for every other guard and all evidence coordinates.
    object_end = obj.rstrip(' \t\u3000')
    # The same pause cannot hide the existing 何を / なにを question cue.
    question_clause = object_end + particle + predicate if object_end != obj else clause
    if (not particle or not _OMITTED_ACCOUNT_OBJECT.search(object_end[-25:])
            or clause.startswith('もし') or _OMITTED_ACCOUNT_QUESTION.search(question_clause)):
        return False
    if _OMITTED_ACCOUNT_PREDICATE.fullmatch(predicate):
        return True
    # In the new explicit nonpast arm, a trailing topic/subject particle
    # cannot serve as the missing を-object. Ambiguous nominal endings stay
    # unadmitted here; this is not a general noun/particle parser. The old
    # omitted-stop/past grammar is unchanged.
    unproved_nonpast_object = _unproved_explicit_account_object(obj)
    nonpast_suru = allow_nonpast and _PUNCTUATED_NONPAST_ACCOUNT_PREDICATE.fullmatch(predicate)
    if nonpast_suru:
        from piece_v2_expression import _DEPENDENT_START
        return not (unproved_nonpast_object
                    or _OMITTED_NEW_PREFIX_GUARD.search(obj)
                    or _DEPENDENT_START.search(clause) or _OMITTED_LEXICAL_SCOPE.search(clause)
                    or _has_unread_explicit_account_scope(clause))
    time = _OMITTED_LEXICAL_TIME.match(predicate)
    if time:
        predicate = predicate[time.end():]
    lexical = _OMITTED_LEXICAL_PREDICATE.fullmatch(predicate)
    nonpast = (_PUNCTUATED_NONPAST_LEXICAL_PREDICATE.fullmatch(predicate)
               if allow_nonpast else None)
    lexical = lexical or nonpast
    if lexical is None:
        return False
    if nonpast and (unproved_nonpast_object or _has_unread_explicit_account_scope(clause)):
        return False
    if (time or lexical['guarded_stem'] or nonpast) and _OMITTED_NEW_PREFIX_GUARD.search(obj):
        return False
    from piece_v2_expression import _DEPENDENT_START
    return not (_DEPENDENT_START.search(clause) or _OMITTED_LEXICAL_SCOPE.search(clause))


# A quoted written label is an object in the author's sentence. Keep its
# literal bytes. It provides no reported speaker, feeling, or permission to
# extend the existing discourse grammar.
_WRITTEN_LABEL = r'(?:「[^「」『』\r\n。！？!?]{1,32}」|『[^「」『』\r\n。！？!?]{1,32}』)'
_WRITTEN_LABEL_CONTEXT = re.compile(
    r'(?:(?:(?:校正|印刷|印字|練習|試作)用に|(?:校正|試作|表記|案|見本)の(?:一覧|欄)に)'
    + f'(?:{_WRITTEN_LABEL}){{1,3}}'
    + r'(?:と書(?:いた|きました)|を(?:並べ(?:た|ました)|写(?:した|しました)))'
    + f'|(?:[ぁ-んァ-ン一-龯]{{1,8}}の)?{_WRITTEN_LABEL}'
    + r'は(?:旧字|異体字|元の文字)の形で残(?:した|しました))[。！？!?]')


def _contains_only_written_label_quotes(text: str, paragraph_break: re.Pattern) -> bool:
    from emlis_ai_grounded_sentence_surface import _body_sentence_spans
    for line in paragraph_break.split(text):
        for start, end in _body_sentence_spans(line):
            sentence = line[start:end]
            if (any(character in sentence for character in '「」『』"“”')
                    and not _WRITTEN_LABEL_CONTEXT.fullmatch(sentence)):
                return False
    return True


def _is_unpunctuated_open_focus(text: str) -> bool:
    from cocolon_meaning_experience_engine.emlis_question import _OPEN_SELF_UNDERSTANDING

    return _OPEN_SELF_UNDERSTANDING.fullmatch(text.lstrip(' \t\u3000')) is not None


def _sentences(text: str, *, allow_unpunctuated_account: bool = False,
               bound_complete_clause: bool = False, linked_action_marker: str = '',
               saved_paragraphs: bool = False, allow_written_labels: bool = False,
               unpunctuated_open_focus: str | None = None, request_memo: str = '',
               request_action: str = '', saved_field_break: int | None = None) -> list[str]:
    # Written labels in saved originals retain their exact spelling. Other
    # quotations continue through the strict delimiter reader. Neither path
    # infers a speaker or turns a quotation into an authored assertion.
    paragraph_break = SAVED_PIECE_PARAGRAPH_BREAK if saved_paragraphs else re.compile(r'[\r\n]')
    quote_spans = ()
    has_quotes = any(c in text for c in '「」『』"“”')
    written_labels = (allow_written_labels and has_quotes
                      and _contains_only_written_label_quotes(text, paragraph_break))
    if has_quotes and not written_labels:
        from emlis_ai_grounded_sentence_surface import _body_primary_quote_spans
        spans, balanced = _body_primary_quote_spans(text)
        if (not balanced or not spans
                or (len(spans) != 1 and not (saved_paragraphs and allow_written_labels and 2 <= len(spans) <= 6))
                or text.count('「') != len(spans) or text.count('」') != len(spans)
                or any(c in text for c in '『』"“”')):
            raise unavailable('quoted_discourse_not_yet_supported')
        for start, end in spans:
            quoted = text[start:end]
            quote_tail = paragraph_break.split(text[end + 1:], maxsplit=1)[0].rstrip()
            if (not quoted.strip() or paragraph_break.search(quoted)
                    or not quote_tail or quote_tail[-1] not in '。！？!?'):
                raise unavailable('quoted_discourse_not_yet_supported')
        quote_spans = spans
    lines = paragraph_break.split(text)
    nonempty = [line.strip() for line in lines if line.strip()]
    pieces = []
    for line in nonempty:
        if quote_spans and '「' in line:
            from emlis_ai_grounded_sentence_surface import _body_sentence_spans
            complete, cursor = [], 0
            for _, end in _body_sentence_spans(line):
                # The shared witness trims horizontal gaps. Retain them in
                # this coverage view just as the existing regex did; the
                # final lstrip below owns the sentence separator treatment.
                complete.append(line[cursor:end])
                cursor = end
            # Preserve the existing one-stop outer sentence grammar. Runs
            # inside the quotation are opaque literal source text, while an
            # outer run or unfinished outer clause gains no new admission.
            if any(not p.endswith(tuple('。！？!?')) or len(p) < 2
                   or p[-2] in '。！？!?' for p in complete):
                raise unavailable('complete_sentence_required')
        else:
            complete = re.findall(r'[^。！？!?]+[。！？!?]', line)
        if line[-1] not in '。！？!?':
            tail = re.split(r'[。！？!?]', line)[-1]
            marker = linked_action_marker if tail == line == nonempty[-1] else ''
            open_focus = (unpunctuated_open_focus is not None
                          and tail.lstrip(' \t\u3000') == unpunctuated_open_focus)
            if not ((bound_complete_clause and len(nonempty) == 1 and tail == line)
                    or open_focus
                    or (allow_unpunctuated_account and _is_unpunctuated_account(tail.removeprefix(marker)))):
                raise unavailable('source_line_mid_sentence')
            complete.append(tail)
        if ''.join(complete) != line:
            raise unavailable('complete_sentence_required')
        pieces.extend(complete)
    # This is the source limit. The generated Piece still has its own cap.
    if not pieces or len(pieces) > 10 or (len(pieces) > 8 and (written_labels or '訂正。' not in text)):
        raise unavailable('complete_sentence_required')
    if len(pieces) > 6 and not written_labels:
        from cocolon_meaning_experience_engine.piece_consultation_episode import corrected_sequence
        if not (saved_paragraphs and allow_written_labels and corrected_sequence(pieces)):
            raise unavailable('complete_sentence_required')
    # Horizontal separators belong to the gap between sentences, not to the
    # next sentence's speaker or reference. Keep sentence-internal whitespace
    # and punctuation verbatim; never normalize the original source. CMEE
    # locates these exact substrings in the raw text, preserving scalar/UTF-8
    # evidence coordinates and the original newline barriers for the writer.
    pieces = [piece.lstrip(' \t\u3000') for piece in pieces]
    if any(len(piece) == 1 for piece in pieces):
        raise unavailable('complete_sentence_required')
    if len(quote_spans) > 1:
        from cocolon_meaning_experience_engine.piece_consultation_episode import (
            _dialogue, _request_series, split_decision,
        )
        # A pair of written reasons belongs to an identified reply, never
        # to a quoted speaker. Validate the same source across a field break.
        context = [s + '。' for s in request_memo[:-1].split('。')] if request_memo.endswith('。') else []
        # Two quoted turns in the memo can be followed by the writer's
        # own decision in the action field. Never supply a missing end.
        # Both quotes must belong to one invitation and its explicit
        # reply. Bind the same two fields during individual and joint reads.
        from piece_v2_linked_diary import _invitation_and_reply
        pair = (request_memo, text) if request_memo else ()
        if saved_field_break is not None and text[saved_field_break:saved_field_break + 2] == '\n\n':
            pair = (text[:saved_field_break], text[saved_field_break + 2:])
        # Validate both source fields together when reading the memo,
        # its continuation, or the complete saved text.
        if request_action:
            pair = (text, request_action)
        linked = (saved_paragraphs and allow_written_labels and pair
                  and (split_decision(*pair) or not request_action and _invitation_and_reply(*pair)))
        if not (linked or _dialogue(pieces) or _request_series(context + pieces)):
            raise unavailable('quoted_discourse_not_yet_supported')
    return pieces


def generate_piece_candidate(source: PieceSourceSnapshot, *, authenticated_owner_id: str,
                             tier: str = 'free', requested_format: str | None = None,
                             model_candidate=None, layout_fit_max_characters: int | None = None) -> dict:
    """Existing disabled B8 entry, now consuming CMEE's Piece artifact directly.

    Owner equality is a binding check, NOT authentication. B5 must still obtain
    the immutable saved source; no API, DB, quota or native route is enabled.
    """
    from cocolon_meaning_experience_engine.engine import MeaningExperienceEngine
    from cocolon_meaning_experience_engine.piece_source import build_piece_source_meaning
    from cocolon_meaning_experience_engine.piece_v1c import (
        PieceGenerationRequest, PieceEngineOutcome, PieceArtifact, MODEL_MEMO_SELECTION_PROFILE,
        compile_piece_artifact_plan, realize_piece_artifact,
    )
    from cocolon_meaning_experience_engine.contracts import EngineStatus
    from cocolon_meaning_experience_engine.piece_refined import (
        PieceRefinedSourceSnapshot, PieceCorrectedSourceSnapshot, build_refined_meaning, _plans,
        realize_refined_piece_artifact, validate_refined_preservation,
    )
    from cocolon_meaning_experience_engine.piece_deep_insight import PieceDeepInsightSourceSnapshot
    refined = type(source) in (PieceRefinedSourceSnapshot, PieceCorrectedSourceSnapshot)
    deep_insight = type(source) is PieceDeepInsightSourceSnapshot
    if type(source) is not PieceSourceSnapshot and not (refined or deep_insight):
        raise unavailable('source_type')
    if deep_insight and model_candidate is None:
        raise unavailable('piece_deep_insight_model_required')
    original = source.original if refined or deep_insight else source
    if type(original) is not PieceSourceSnapshot:
        raise unavailable('source_type')
    request = PieceGenerationRequest(
        request_id='piece-offline-candidate', source=source,
        expected_owner_id=authenticated_owner_id,
        expected_saved_input_id=original.saved_input_id,
        expected_source_version=original.source_version,
        tier=tier, requested_format=requested_format,
        layout_fit_max_characters=layout_fit_max_characters)
    outcome = (MeaningExperienceEngine().generate(request, semantic_input=model_candidate)
               if model_candidate is not None else MeaningExperienceEngine().generate(request))
    if not isinstance(outcome, PieceEngineOutcome):
        raise unavailable('piece_engine_outcome_type')
    if (outcome.status != EngineStatus.GENERATED or outcome.artifact is None
            or outcome.artifact_plan is None or outcome.source_meaning is None):
        if (type(source) is PieceSourceSnapshot and model_candidate is not None
                and layout_fit_max_characters is None and requested_format in (None, 'short_essay')
                and (outcome.reason_codes == ('source_line_mid_sentence',)
                     or outcome.reason_codes == ('complete_sentence_required',)
                     or outcome.reason_codes == ('expression_meaning_not_admitted',)
                     or (outcome.reason_codes == ('unresolved_reference',)
                         and (_SHORT_MEMO_LOCAL_MOTION.match(source.original_text.strip())
                              or _dated_negative_impression(source.original_text.strip())
                              or _personal_reflection_source(source)
                              or _verbatim_reflection(source.original_text.removesuffix('。'))
                              or _written_continuation_source(source)
                              or _DIARY_UNSPOKEN_STATE.fullmatch(source.original_text.removesuffix('。'))
                              or _recalled_and_current_state(source.original_text)
                              or _state_concession(source.original_text))))
                and model_candidate.prepared.payload()['control'].get('realization_profile') == MODEL_MEMO_SELECTION_PROFILE):
            from cocolon_meaning_experience_engine.piece_semantic_admission import validate_piece_model_input
            blocks = validate_piece_model_input(request, model_candidate)
            if outcome.reason_codes in (('complete_sentence_required',), ('source_line_mid_sentence',)):
                # A list can be one sentence. Reprove it from the full saved
                # field; no other source error or proposed edit is waived.
                diary = _saved_complete_diary(source, source.original_text.strip(), parallel_only=True)
                if diary is not None:
                    original = tuple(s for s in source.original_text.splitlines() if s.strip())
                    if blocks not in (original, diary.body_blocks):
                        raise unavailable('piece_model_source_mismatch')
                    return diary.as_candidate()
            if len(blocks) in (2, 3):
                from piece_v2_linked_diary import saved_diary_continuation
                continuation = saved_diary_continuation(source)
                if continuation is not None:
                    if blocks != tuple(line for line in source.original_text.splitlines() if line):
                        raise unavailable('piece_model_source_mismatch')
                    return continuation.as_candidate()
            if outcome.reason_codes == ('complete_sentence_required',):
                raise unavailable('complete_sentence_required')
            fallback = saved_original_short_memo_piece(
                source, require_single_thought=outcome.reason_codes == ('expression_meaning_not_admitted',),
                verbatim_blocks=blocks)
            if fallback is not None and _matches_written_memo(model_candidate, blocks, fallback.body_blocks):
                return fallback.as_candidate()
        raise unavailable(outcome.reason_codes[0] if outcome.reason_codes else 'piece_content_unavailable')
    # A GENERATED result is not authority to attach another input's text to
    # this request. Rebind the returned meaning to the complete original,
    # including saved fields/metadata, using the existing CMEE source owner.
    # Hash consistency inside an artifact cannot prove that source relation.
    if model_candidate is not None:
        import json
        from cocolon_meaning_experience_engine.piece_semantic_admission import piece_model_source_plan
        profile = json.loads(model_candidate.receipt.metadata_json).get('realization_profile')
        expected_meaning, expected_plan = piece_model_source_plan(request, realization_profile=profile)
    else:
        expected_meaning = build_refined_meaning(request) if refined else build_piece_source_meaning(
            source, expected_owner_id=authenticated_owner_id,
            expected_saved_input_id=original.saved_input_id,
            expected_source_version=original.source_version)
        expected_plan = _plans(expected_meaning) if refined else compile_piece_artifact_plan(expected_meaning)
    if (type(outcome.source_meaning) is not type(expected_meaning)
            or outcome.source_meaning != expected_meaning):
        raise unavailable('piece_engine_source_binding')
    if (type(outcome.artifact_plan) is not type(expected_plan)
            or outcome.artifact_plan != expected_plan):
        raise unavailable('piece_engine_plan_binding')
    if model_candidate is not None:
        from cocolon_meaning_experience_engine.piece_semantic_admission import validate_piece_model_input
        from piece_v2_content_policy import validate_piece_model_preservation
        try:
            blocks = validate_piece_model_input(request, model_candidate)
        except (ValueError, TypeError, KeyError, AttributeError, UnicodeError, RecursionError):
            raise unavailable('piece_engine_receipt_binding') from None
        # The actual model bytes, rather than a finite-author replay, are the
        # canonical body. Rehashed substitutions must still match the bound
        # receipt and pass complete independent source/body preservation.
        if profile is not None:
            from cocolon_meaning_experience_engine.piece_v1c import (
                realize_piece_model_artifact, PieceModelRealizedArtifact)
            expected_artifact = realize_piece_model_artifact(expected_meaning, expected_plan,
                body_blocks=blocks, tier=tier, requested_format=requested_format,
                realization_profile=profile)
            if type(outcome.artifact) is not PieceModelRealizedArtifact or outcome.artifact != expected_artifact:
                raise unavailable('piece_engine_artifact_binding')
            return outcome.artifact.as_candidate()
        if (type(outcome.artifact) is not PieceArtifact
                or outcome.artifact.body_blocks != blocks):
            raise unavailable('piece_engine_artifact_binding')
        validate_piece_model_preservation(expected_meaning, expected_plan, outcome.artifact)
        return outcome.artifact.as_candidate()
    # Reuse the sole author, not a second set of text templates. This catches
    # source/plan/result substitutions at the engine-to-B8 seam; it is NOT an
    # independent semantic review of that author or complete PCE-4 safety.
    # Run only during candidate generation, never on save/export/retrieval.
    realize = realize_refined_piece_artifact if refined else realize_piece_artifact
    expected_artifact = realize(
        expected_meaning, expected_plan, tier=tier,
        requested_format=requested_format)
    if (type(outcome.artifact) is not type(expected_artifact)
            or outcome.artifact != expected_artifact):
        raise unavailable('piece_engine_artifact_binding')
    # S7 checks the supplied body against source arguments independently of
    # the author replay above. A matching faulty author cannot certify itself.
    # This finite grammar review does not issue a public safety status.
    validate = validate_refined_preservation if refined else validate_source_meaning_preservation
    validate(expected_meaning, expected_plan, outcome.artifact)
    return outcome.artifact.as_candidate()


# A line may end at a written contrast or cause. Only a complete predicate can
# precede this boundary. Never infer a link from a comma or a line break.
_SHORT_MEMO_CONNECTIVE = re.compile(
    r'(?:(?:(?<=[いた])|(?<=[いん]だ)|(?<=[てで]いる))(?:けれども?|けど|のに|ので|から)'
    r'|(?<=だ)(?:から|けれども?|けど))')
_SHORT_MEMO_JOIN = re.compile(_SHORT_MEMO_CONNECTIVE.pattern + r'、?\Z')


def _matches_written_paragraph(draft, written):
    """Only the independently checked source can supply the saved punctuation."""
    if draft == written:
        return True
    if _SHORT_MEMO_JOIN.search(written):
        return draft.removesuffix('、') == written.removesuffix('、')
    draft, written = draft.removesuffix('。'), written.removesuffix('。')
    if draft == written:
        return True
    # Inside a sentence require two complete clauses and the same explicit
    # relation. No generic punctuation stripping or sentence resegmentation.
    link = _SHORT_MEMO_CONNECTIVE.search(written)
    if not link:
        return False
    before = written[:link.start()]
    after = written[link.end():].removeprefix('、')
    if (re.search(r'[、，,。！？!?]', before + after)
            or not _short_memo_written_argument(before, thought=True, memo_only=True)
            or not (_short_memo_written_argument(after, thought=True, memo_only=True)
                    or _diary_plan_after(before, after))):
        return False
    return draft in (written[:link.end()] + after, written[:link.end()] + '、' + after)


def _echo_without_time_particle(first, whole, echo):
    """A duplicate may omit は after a time word before a complete state."""
    time, particle, state = first.removesuffix('。').partition('は')
    return bool(particle and time in ('今日', '昨日', '今朝', '今夜', '今', '最近')
                and re.fullmatch(_SHORT_MEMO_STATE_PREDICATE, state)
                and echo == time + whole[len(time) + 1:])


def _matches_written_memo(candidate, blocks, paragraphs):
    """Compare an already rebound model receipt with a complete saved memo."""
    if len(blocks) != len(paragraphs):
        return False
    if all(_matches_written_paragraph(draft, written)
           for draft, written in zip(blocks, paragraphs, strict=True)):
        return True
    # The model sometimes writes both paragraphs in the first slot.
    # Require all words in order and an explicit sentence boundary.
    # The second slot may only repeat the same words (with an optional
    # time particle) or contain leaked JSON delimiters. Keep both of the
    # original paragraphs, including the author's own particle.
    if len(blocks) != 2 or any(re.search(r'[。！!](?!\Z)|[？?{}:]', part) for part in paragraphs):
        return False
    first, second = paragraphs
    boundary = '' if first.endswith(('。', '！', '!')) else '。'
    # The repeated final line may have gained or lost its full stop,
    # independently in each slot. Never strip a sentence boundary.
    stem = second.removesuffix('。')
    endings = (second,) if second.endswith(('！', '!')) else (stem, stem + '。')
    if (_SHORT_MEMO_JOIN.search(first) or first == second
            or not any(blocks[0] == first + boundary + end for end in endings)
            or (blocks[1] not in (*endings, blocks[0], ':', ':}}')
                and not _echo_without_time_particle(first, blocks[0], blocks[1]))):
        return False
    import json
    from cocolon_meaning_experience_engine.piece_semantic_admission import PIECE_FIELD_SLOTS_FORMAT
    from cocolon_meaning_experience_engine.preparation_sources import piece_model_field_slots

    material = candidate.prepared.payload()
    if (json.loads(candidate.receipt.metadata_json).get('candidate_format') != PIECE_FIELD_SLOTS_FORMAT
            or len(material['sources']) != 1 or material['control'].get('original_memo_only')
            or material['sources'][0]['original']['memo_action']):
        return False
    slots = piece_model_field_slots(material)
    return (tuple(slots) == ('memo_0', 'memo_1')
            and tuple(slot['literal'] for slot in slots.values()) == paragraphs)


def _diary_blocks(lines, breaks, *, max_blocks=3):
    """Preserve written stanza breaks when they fit in the three visible blocks."""
    if not breaks:
        # Start a fresh block before a past/prospect pair rather than
        # splitting it in half to balance the line count.
        breaks = []
        start = 0
        while start + 2 < len(lines):
            pair = [s.removesuffix('。') for s in lines[start + 1:start + 3]]
            start += 1 if _DIARY_OUTLOOK_PAST.fullmatch(pair[0]) and _diary_outlook_comparison(pair) else 2
            breaks.append(start)
    # Keep complete groups together. If there are too many, combine the
    # shortest neighbours first, never skipping or reordering a line.
    boundaries = [0, *breaks, len(lines)]
    while len(boundaries) > max_blocks + 1:
        del boundaries[min(range(1, len(boundaries) - 1),
                           key=lambda i: boundaries[i + 1] - boundaries[i - 1])]
    for start, stop in zip(boundaries, boundaries[1:]):
        block = lines[start]
        for line in lines[start + 1:stop]:
            separator = ('' if block.endswith(('。', '！', '!')) else
                         '　' if block.endswith(('…', '‥', '〜', '～', '.', '・', '･')) else '。')
            block += separator + line
        yield block


def _retained_diary_context(lines, index):
    """Additional context only for an intact, single-field diary in written order."""
    line = lines[index].removesuffix('。')
    if not index and re.fullmatch(r'おはよう(?:ございます)?|こんにちは|こんばんは', line):
        return True
    if re.fullmatch(r'(?:今朝|今日|昨日|明日|あした|明後日|今週|来週)は(?:お?休み|休日|休暇|仕事|当番|出勤|夜勤|非番)', line):
        return True
    if re.fullmatch(r'(?:外|空|辺り|あたり|部屋|窓の外)(?:は|が)(?:まだ|もう|少し)?(?:暗|明る|寒|暑|涼し|暖か)(?:い|かった)', line):
        return True
    # A named conversation partner is not the subject of a quotation.
    if re.fullmatch(r'(?:母|父|姉|妹|兄|弟|祖母|祖父|両親)と話し(?:た|ました)', line):
        return True
    # The と in もっと modifies the wish and does not introduce reported speech.
    if line.startswith('もっと') and _DIARY_PAST_WISH_END.search(line):
        return bool(_short_memo_written_argument(line[3:], thought=True, memo_only=True))
    if not index or _DIARY_OTHER_VOICE.search(lines[index - 1] + line):
        return False
    # A closing evaluation may point back to the author's own decision.
    # Keep it with that decision and, at most, one intervening reaction.
    if index == len(lines) - 1 and re.fullmatch(r'これで(?:よ|良)かった(?:です)?', line):
        decision = re.compile(r'(?:でも、)?自分で(?:決めた|選んだ)。')
        return bool(decision.fullmatch(lines[index - 1]) or (
            index > 1 and decision.fullmatch(lines[index - 2])
            and (_SHORT_MEMO_STATE.fullmatch(lines[index - 1].removesuffix('。'))
                 or re.fullmatch(r'(?:すっきり|スッキリ|安心|ほっと)した。', lines[index - 1]))))
    if index == len(lines) - 1 and re.fullmatch(r'[一-龥々ァ-ヴー]{2,12}に行こうかな', line):
        return True
    previous = lines[index - 1]
    if not previous.endswith(('。', '！', '!')):
        return False
    if line.startswith('それでも'):
        return _state_concession(previous + lines[index])
    if line.startswith('でも、'):
        tail = line[3:]
        return bool((_DIARY_PAST.search(tail) or tail.endswith('かった'))
                    and _short_memo_written_argument(lines[index][3:], thought=True, memo_only=True))
    return False


def _independent_diary_lines(lines):
    for i, line in enumerate(lines):
        if (_short_memo_written_argument(line, thought=True, memo_only=True)
                or _diary_predicate(line, previous=lines[i - 1] if i else '')):
            continue
        if _retained_diary_context(lines, i):
            continue
        # A plan must follow the author's own context, not a speaker's
        # reported words. A final wish preceding it can stand alone.
        ending = re.sub(r'[！!]\Z', '', line)
        if _SHORT_MEMO_INTENTION.fullmatch(ending.removesuffix('。')):
            if i != len(lines) - 1:
                return False
            previous = lines[i - 1].removesuffix('。')
            if not (_diary_plan_after(previous, ending) or _SHORT_MEMO_PLAIN_END.search(previous)):
                return False
        elif not _complete_single_thought(line):
            return False
    return True


def _saved_complete_diary(source, text, *, parallel_only=False):
    """Group complete diary lines and keep a related outcome in its own block."""
    from cocolon_meaning_experience_engine.piece_source import (
        _role_bindings, _saved_field_bounds, _selected_feeling_bindings,
        _WRITTEN_MEMO_CHOICE_START, long_piece_memo_span,
    )
    from cocolon_meaning_experience_engine.piece_v1c import PieceArtifact
    from piece_v2_content_policy import ENVELOPES, check_existing_detectors, validate_candidate_text
    from piece_v2_contract import PieceContractError
    from piece_v2_linked_diary import linked_diary_fields

    if not parallel_only and text.count('\n') < 3:
        # Two complete lines of a single memo can already express the
        # writer's state and a possible later reaction. Reuse the exact
        # short-memo checks and keep the original boundary, even without
        # a final stop. Never join the premise to an inferred outcome.
        blocks = tuple(line.strip() for line in SAVED_PIECE_PARAGRAPH_BREAK.split(text) if line.strip())
        if not _state_and_anticipated_reaction(blocks):
            return None
        artifact = saved_original_short_memo_piece(source, verbatim_blocks=blocks)
        return artifact if artifact and artifact.body_blocks == blocks else None
    if parallel_only and text.count('。') + text.count('\n') + 1 <= ENVELOPES['short_essay'][2]:
        return None
    try:
        _, parts, fields = _saved_field_bounds(source)
        memo = parts[0].strip()
        action = parts[1] if len(fields) == 2 else ''
        if (fields[0][0] != 'memo' or _WRITTEN_MEMO_CHOICE_START.search(text)
                or long_piece_memo_span(memo) is not None or _role_bindings(text)):
            return None
        lines, breaks = [], []
        for line in re.split(r'\r?\n', memo):
            if not line.strip(' \t　'):
                if lines and (not breaks or breaks[-1] != len(lines)):
                    breaks.append(len(lines))
            else:
                lines.append(line)
        if (not parallel_only and len(lines) < (3 if action else 4)) or any(line != line.strip() for line in lines):
            return None
        units = tuple(unit for line in lines for unit in re.split(r'(?<=[。！!])(?!$)', line))
        outcome = ()
        paragraphs = None
        if len(units) > ENVELOPES['short_essay'][2]:
            if action or memo != parts[0].strip('\r\n') or len(memo) > ENVELOPES['short_essay'][1]:
                return None
            paragraphs = (_parallel_diary_blocks(lines, breaks)
                          or _parallel_diary_blocks(lines, breaks, include_actions=True))
            if not paragraphs:
                return None
        elif parallel_only:
            return None
        elif action:
            # Keep a verified second field in its own final block. Otherwise
            # require the same independent event proof as for shorter diaries.
            if pair := linked_diary_fields(source, grouped=True):
                outcome = (pair[1].rstrip('\r\n'),)
            elif not (len(lines) >= 4 and memo == parts[0] and all(u.endswith(('。', '！', '!')) for u in units)
                      and (_verbatim_diary_lines(units, separate_action=True)
                           or _dated_diary_beside_routine(memo, action))
                      and _separate_diary_action(source, memo, action, tuple(u[:-1] for u in units))):
                return None
        elif not _verbatim_diary_lines(units) and not _independent_diary_lines(lines):
            return None
        _selected_feeling_bindings(source, (), ())
        check_existing_detectors(source.original_text)
        if paragraphs is None:
            paragraphs = tuple(_diary_blocks(lines, breaks, max_blocks=3 - len(outcome))) + outcome
        rendered = '\n\n'.join(paragraphs)
        artifact = PieceArtifact(paragraphs, rendered, hashlib.sha256(rendered.encode()).hexdigest(),
                                 'short_essay', ('short_essay',))
        validate_candidate_text(artifact.content_payload())
        return artifact
    except PieceContractError:
        return None


def saved_original_literal_piece(source: PieceSourceSnapshot):
    """Retain a standalone saved line whose wording does not support editing."""
    from cocolon_meaning_experience_engine.piece_source import (
        _role_bindings, _saved_field_bounds, _selected_feeling_bindings,
        build_piece_source_meaning,
    )
    from cocolon_meaning_experience_engine.piece_v1c import PieceArtifact, compile_piece_artifact_plan
    from piece_v2_content_policy import ENVELOPES, check_existing_detectors, validate_candidate_text
    from piece_v2_contract import PieceContractError
    from piece_v2_expression import _DEPENDENT_START

    if type(source) is not PieceSourceSnapshot or source.saved_original_json is None:
        return None
    text = source.original_text.strip()
    if '\n' in text:
        if text.count('\n') == 2 and '\n\n' in text and text.endswith('。'):
            from piece_v2_linked_diary import saved_wish_and_matching_outcome
            pair = saved_wish_and_matching_outcome(source)
            if pair is not None:
                return pair
        return _saved_complete_diary(source, text)
    word = text[:-1] if text.endswith('。') else text
    from piece_v2_expression import _REFERENCE
    short_label = len(word) < ENVELOPES['quote'][0] and word.isalnum()
    # A written wish remains a wish with or without its final full stop.
    literal_wish = (text.endswith('。') and word.isalnum()
                    and re.search(r'[一-龥々][ぁ-ん]{0,6}たい(?:です)?\Z', word)
                    and not _REFERENCE.search(word) and not _has_unread_explicit_account_scope(word)
                    and not _OMITTED_LEXICAL_SCOPE.search(word))
    emphasized = ('!' in text or '！' in text) and _emphatic_diary_line(text)
    undecided = re.fullmatch(r'(?:(?:今|今のところ)は[、,]?)?まだ[、,]?(?:決め|決まっ)て(?:いません|い?ない)', word)
    if (not text or (not (short_label or literal_wish or emphasized or undecided) and re.search(r'[。！？!?]', text))
            or not any(character.isalpha() for character in text)
            or any(character in text for character in '\r\n「」『』"“”')
            or _DEICTIC.search(text) or _DEPENDENT_START.search(text)
            or _OMITTED_ACCOUNT_QUESTION.search(text)
            or re.search(r'(?:[をへ]|(?:ます|です|ました)(?:か|が)|(?:から|ので|けれど))\Z', text)):
        return None
    try:
        meaning = build_piece_source_meaning(source, expected_owner_id=source.owner_id,
            expected_saved_input_id=source.saved_input_id, expected_source_version=source.source_version)
        compile_piece_artifact_plan(meaning)
        return None
    except PieceContractError as error:
        if error.detail not in ('source_line_mid_sentence', 'complete_sentence_required',
                                'expression_meaning_not_admitted'):
            return None
    try:
        # Only one original field can be used. Identity/commitment validation
        # still belongs to the saved source adapter and the issuance fence.
        _, _, fields = _saved_field_bounds(source)
        if len(fields) != 1 or _role_bindings(text):
            return None
        _selected_feeling_bindings(source, (), ())
        check_existing_detectors(source.original_text)
        artifact = PieceArtifact((text,), text, hashlib.sha256(text.encode()).hexdigest(),
                                 'short_essay', ('short_essay',))
        validate_candidate_text(artifact.content_payload())
    except PieceContractError:
        return None
    return artifact


_SHORT_MEMO_PAST_ACTION = re.compile(r'(?P<activity>[一-龥々]{2,8})し(?:た|なかった|ました|ませんでした)\Z')
# Require the written case argument and a complete polite past form. A
# paragraph break may delimit these readings without a typed full stop.
_SHORT_MEMO_PAST_WITH_ARGUMENT = re.compile(
    r'(?P<argument>[一-龥々ぁ-んァ-ヴー]{1,24}?)(?:を(?:見|消し)|には?入り)(?:ました|ませんでした)\Z')
# A line break can also end a plain past account. Require an overt case
# argument and an inflected stem, not just a final た or だ. Keep the noun
# for comparison with the action field; this never licenses a rewrite.
_SHORT_MEMO_PAST_VERB = (
    r'(?:[一-龥々]{1,8}(?:[いっしえけげせぜてねべめれきぎり]た|[いん]だ|'
    r'わった|ってきた)|[見寝来着居出煮得]た)\Z')
_SHORT_MEMO_PLAIN_PAST = re.compile(
    r'(?P<argument>[一-龥々ァ-ヴー]{1,24})[をにへとでが][ \t　]*' + _SHORT_MEMO_PAST_VERB)
# A polite past verb can close a line just as its plain form can. A bare
# noun plus ました is insufficient. A complete predicate is never sufficient
# by itself to omit an adjacent field.
_SHORT_MEMO_POLITE_PAST = re.compile(
    r'(?P<argument>[一-龥々ァ-ヴー]{1,24})[をにへとでが][ \t　]*'
    r'(?:[一-龥々]{1,8}(?:[いきぎしじちにびみりえけげせぜてねべめれ]|わり|ってき)|[見寝来着居出煮得])'
    r'(?:ました|ませんでした)\Z')
_SHORT_MEMO_TIME_PAST = re.compile(
    r'(?:(?:今日|昨日|今朝|今夜|先日)(?:は|も)[、，,]?[ \t　]*(?:よく|たくさん|たっぷり|いっぱい)?'
    r'|(?:たくさん|たっぷり|いっぱい))'
    + _SHORT_MEMO_PAST_VERB)
# A diary paragraph can end in a present feeling, a wish (including its
# negative) or a contracted aspect. This only admits literal retention.
# Require a stem so that a stranded particle or a bare たい cannot finish it.
_SHORT_FEELING_STEM = r'(?:嬉|うれ|楽|たの|寂|さみ|さび|悲|かな|悔|くや|苦|くる)し'
_SHORT_MEMO_PLAIN_END = re.compile(
    rf'(?:{_SHORT_FEELING_STEM}い|'
    r'気(?:持ち|分)が?(?:いい|良い|よい|悪い)|'
    r'(?:[見寝来着居出煮得]|[一-龥々][ぁ-ん]{0,5}[いきぎしじちにびみりえけげせぜてでねべめれ])(?:たい|たくない)'
    r')(?:です)?\Z')
_SHORT_MEMO_CONTRACTION = re.compile(r'(?:て|んで)(?P<ending>る|ない)\Z')
_SHORT_MEMO_ASPECT = re.compile(
    r'(?<![はがもをにへと])(?:て|んで)(?P<ending>た|いた|います|いました|いません(?:でした)?)\Z')
_SHORT_MEMO_BARE_END = re.compile(
    r'[はがもをにへと](?:[てで]?みたい|(?:て|んで)(?:る|ない))(?:です)?\Z')
# In a diary a state can stand alone without a copula or final stop. Match
# the whole statement, not a suffix on an unfinished object or a question.
# A trailing ellipsis follows an already complete state. It remains part of
# the original text, as does any negation or inability to decide. This is
# limited to retaining written thoughts, never evidence of an action.
_SHORT_MEMO_DEGREE = r'(?:少し|ちょっと|とても|すごく|かなり|本当に|まだ|もう|なんだか|とっても|あまり|全然|全く){0,2}'
_SHORT_MEMO_NOMINAL_STATE = r'(?:不安|心配|安心|幸せ|楽しみ|残念|憂鬱|平気|満足|不満)'
# A soft な follows a complete plain predicate. Bare nouns followed
# by な may still be waiting for the noun they qualify.
_DIARY_STATE_END = (r'(?:(?<=[いただ])(?<!ました)(?<!でした)(?<!いっぱい)な[あぁ]?)?'
                    r'(?:…{1,2}|[〜～‥]|\.{2,3}|・{2,3}|･{2,3})?')
_DIARY_SETTING = r'(?:(?!何)[一-龥々ァ-ヴー]{1,24}で)?'
_SHORT_MEMO_STATE_PREDICATE = _SHORT_MEMO_DEGREE + (
    rf'(?:{_SHORT_MEMO_NOMINAL_STATE}'
    r'(?:だ|です|だった|でした|(?:では|じゃ)な(?:い|かった)(?:です)?)?'
    rf'|(?:{_SHORT_FEELING_STEM}|気(?:持ち|分)が?[よ良悪]|眠た?|怖|こわ|つら|辛|しんど)'
    r'(?:い|かった|くない|くなかった)(?:です)?'
    r'|気(?:持ち|分)が?いい(?:です)?'
    r'|決められ(?:ない(?:です)?|ません)'
    r'|(?:疲れ|ほっとし)(?:た|ました))' + _DIARY_STATE_END)
_SHORT_MEMO_STATE = re.compile(
    r'(?!.*(?:何|なに|なん)(?:が|は))'
    r'(?:(?:[一-龥々ァ-ヴーぁ-ん]{1,32}[はがも]|今|今日|昨日|今朝|今夜|最近)[、，,]?[ \t　]*)?'
    + _DIARY_SETTING + _SHORT_MEMO_STATE_PREDICATE)

# A described sensation is a complete thought. Keep its subject and
# inflection exactly as written, without treating it as the cause of an
# action or inferring an emotion from a physical reaction.
_SHORT_MEMO_SENSATION = re.compile(
    r'(?:(?:今日|昨日|今朝|今夜|最近|今)(?:は|も)?[、，,]?[ \t　]*)?(?:まだ|もう|ずっと)?'
    r'(?P<subject>体|身体|からだ|頭|胸|手|足|肩|腰|腕|背中|目|心|気分|気持ち)[はがも]'
    + _SHORT_MEMO_DEGREE +
    r'(?:(?:軽|重|痛|冷た|熱|温か|暖か|だる|かゆ|痒|苦し|つら|辛|重た)'
    r'(?:(?:い|かった|くない|くなかった)(?:です)?|くありません(?:でした)?)'
    r'|いっぱい(?:だ|です|だった|でした)?)' + _DIARY_STATE_END)

# A written evaluation can close the complete diary even if the predicate
# is entirely in kana. No adjective, intensifier or target is inferred.
_SHORT_MEMO_IMPRESSION = re.compile(
    r'(?:(?:今日|昨日|今朝|今夜|今)(?:は|も)?[、，,]?[ \t　]*)?'
    r'(?:[一-龥々ァ-ヴー]{1,24}が)?(?:やっぱり|やはり)?' + _SHORT_MEMO_DEGREE +
    r'(?:(?:きれい|綺麗)(?:だ|です|だった|でした)'
    r'|(?:いい|(?:よ|良|おいし|美味し)(?:かった|くない|くなかった)|(?:良|おいし|美味し)い)(?:です)?'
    r'|(?:すっきり|びっくり|がっかり|ほっと)し(?:た|ました))')

# Keep an intention in the author's own words. Its stem can rule out
# dropping a related action, but never establishes a completed action.
_SHORT_MEMO_PLAN_EVENT = r'[一-龥々ァ-ヴー]{1,24}が(?:終わった|始まった|済んだ)'
_SHORT_MEMO_PLAN_CONTEXT = re.compile(
    rf'(?:{_SHORT_MEMO_PLAN_EVENT}|'
    r'(?:(?:今日|昨日|今朝|今夜|今)(?:は|も)?[、，,]?[ \t　]*)?' + _DIARY_SETTING + _SHORT_MEMO_STATE_PREDICATE + r')')
_PLAN_WHEN = r'(?:今日|今夜|明日|来週|来月|次|今度)(?:は|も)?[、，,]?[ \t　]*'
_PLAN_HOW = r'(?:早く|少し|もう少し|もう一度|もう|また|ゆっくり)'
_PLAN_VERB = (r'(?:[一-龥々]{1,8}[おこごとのぼもろ]う|[一-龥々]{2,8}しよう|'
              r'[一-龥々][けげせてねべめれ]よう|起きよう|[見寝来着居出煮得]よう)')
_PLAN_THOUGHT = r'と思(?:う|った|います|いました|って(?:る|た|い(?:る|た|ます|ました)))'
_SHORT_MEMO_INTENTION = re.compile(
    rf'(?:{_PLAN_WHEN}{_PLAN_HOW}?|{_PLAN_HOW})'
    r'(?=(?P<stem>[一-龥々]{1,8}))' + _PLAN_VERB + rf'(?:かな|{_PLAN_THOUGHT})?')
_SHORT_MEMO_INTERVAL = r'(?:久し|[0-9０-９一二三四五六七八九十]{1,3}(?:年|か月|週間|日))ぶりに[、，,]?[ \t　]*'
_SHORT_MEMO_INTERVAL_PAST = re.compile(_SHORT_MEMO_INTERVAL + _SHORT_MEMO_PAST_VERB)
_SHORT_MEMO_RECENT = r'(?:昨日|今日|今朝|昨夜|先日)(?:は|も)[、，,]?[ \t　]*'
_SHORT_MEMO_NEXT = r'(?:今日|今夜|明日|来週|来月|次|今度)(?:は|も)[、，,]?[ \t　]*'
# These are endings of a complete written thought, never evidence that a
# wish was acted on or that a tentative state was settled. Bind a finite
# inner predicate before the modal and keep the whole original sentence.
_SHORT_MEMO_THOUGHT_TOPIC = (
    r'(?:(?:私|わたし|僕|ぼく|俺|おれ|今|朝|昼|夕方|夜|最近)(?:は|も)[、，,]?[ \t　]*|'
    rf'{_SHORT_MEMO_RECENT}|{_SHORT_MEMO_NEXT})?')
_SHORT_MEMO_REFLECTED_WISH = re.compile(
    _SHORT_MEMO_THOUGHT_TOPIC + r'(?:また|もう一度|もう|もっと|少し|ゆっくり|早く)?'
    r'(?:(?P<argument>[一-龥々ァ-ヴー]{1,24})[をにへでと])?'
    r'(?:[見寝来着居出煮得]|[一-龥々]{1,8}[いきぎしじちびみりえけげせぜてねべめれ])'
    r'(?:たい|たくない)と思(?:う|った|います|いました|ってい(?:る|た|ます|ました))')
_SHORT_MEMO_TENTATIVE_END = re.compile(
    r'(?:かもしれ(?:ない|ません)|(?P<impression>な?気が(?:する|した|します|しました)))\Z')
_SHORT_MEMO_TENTATIVE_STATE = re.compile(
    _SHORT_MEMO_THOUGHT_TOPIC + r'(?:' + _SHORT_MEMO_STATE_PREDICATE
    + r'|(?P<argument>[一-龥々ァ-ヴー]{1,24})が' + _SHORT_MEMO_DEGREE + r'(?:不安|心配|楽しみ)(?:だった)?)')
_SHORT_MEMO_NOMINAL_END = re.compile(rf'(?:{_SHORT_MEMO_NOMINAL_STATE}|いっぱい)\Z')


def _qualified_short_thought(line):
    wish = _SHORT_MEMO_REFLECTED_WISH.fullmatch(line)
    if wish:
        return wish['argument'] or line
    ending = _SHORT_MEMO_TENTATIVE_END.search(line)
    if not ending:
        return None
    inner = line[:ending.start()]
    # A bare nominal takes な before 気がする. Neither modal can complete
    # a polite ending, an extra copula or an interrupted predicate.
    if inner.endswith(('だ', 'です', 'ます', 'ました', 'でした', 'ません', '…', '‥', '〜', '～', '.', '・', '･', 'な', 'あ', 'ぁ')):
        return None
    if (ending['impression']
            and ending['impression'].startswith('な') != bool(_SHORT_MEMO_NOMINAL_END.search(inner))):
        return None
    sensation = _SHORT_MEMO_SENSATION.fullmatch(inner)
    if sensation:
        return sensation['subject']
    state = _SHORT_MEMO_TENTATIVE_STATE.fullmatch(inner)
    if state:
        return state['argument'] or line
    return None


# Distinguish a written conversation partner from a report of what
# someone said. Only an unnamed relationship, optionally preceded by a time, identifies the partner.
_SHORT_MEMO_CONVERSATION = re.compile(
    rf'(?:{_SHORT_MEMO_RECENT}|{_SHORT_MEMO_INTERVAL})?(?P<partner>{_ROLE}|友達|友だち|家族)と話し'
    rf'(?:た|ました|て[、，,]?[ \t　]*(?:{_SHORT_MEMO_STATE_PREDICATE}|{_SHORT_MEMO_DEGREE}安心し(?:た|ました)))')
_SHORT_MEMO_CONVERSATION_WISH = re.compile(
    rf'(?:{_SHORT_MEMO_NEXT})?(?:また|もう一度|もっと)?(?P<partner>{_ROLE}|友達|友だち|家族)と話し(?:たい|たくない)(?:な|です)?')
_SHORT_MEMO_POTENTIAL = r'[一-龥々]{1,8}(?:[えけげせてねべめれ]る|られる|できる)'
_SHORT_MEMO_HOPE = re.compile(
    rf'(?:{_SHORT_MEMO_NEXT})?(?:また|もう一度)?'
    rf'(?:{_SHORT_MEMO_POTENTIAL}|[一-龥々]{{1,8}}[かさしつなまやらわ]?い)と(?:いい|良い)な')
# A standalone hope needs its own predicate. Keep the verb stem when
# checking whether the action field describes that very activity.
_SHORT_MEMO_POTENTIAL_HOPE = re.compile(
    rf'(?:{_PLAN_WHEN})?(?:(?:{_PLAN_HOW}|うまく|もっと|ぐっすり|ちゃんと)?'
    rf'(?=(?P<stem>[一-龥々]{{1,8}}))(?:{_SHORT_MEMO_POTENTIAL}|[一-龥々]{{1,8}}[きけげせてねべめれ]られる|'
    r'[一-龥々]{2,8}[いきぎしみり]できる)'
    r'|(?:ゆっくり|のんびり)できる)'
    r'と(?:いい|良い)な[あぁ]?(?:…{1,2}|[〜～‥])?')
_SHORT_MEMO_WONDER = re.compile(
    rf'{_SHORT_MEMO_NEXT}(?:(?:もう|また)?{_SHORT_MEMO_POTENTIAL}|(?P<topic>(?!何)[一-龥々ァ-ヴー]{{1,16}}))かな')
_SHORT_MEMO_THANKS = re.compile(rf'(?:{_SHORT_MEMO_RECENT})?(?:本当に|どうも)?ありがとう(?:ございます|ございました)?')
_SHORT_MEMO_LOCAL_MOTION = re.compile(
    r'(?:初めて|久しぶりに|今日|昨日|今朝|先日)[、，,]?[ \t　]*ここを(?:歩いた|走った|通った|散歩した)。')


def _complete_short_diary_pair(sentences, arguments):
    if len(sentences) != 2:
        return False
    first, last = sentences
    context = first.removesuffix('。')
    # Keep the author's open ending. No decision, answer, or addressee
    # can be supplied. A repeated nominal must already occur as a topic.
    if arguments[0]:
        if _SHORT_MEMO_THANKS.fullmatch(last):
            return bool(_SHORT_MEMO_STATE.fullmatch(context))
        if _SHORT_MEMO_HOPE.fullmatch(last):
            return bool(_SHORT_MEMO_PLAIN_END.search(context) or context.endswith('かった'))
        wonder = _SHORT_MEMO_WONDER.fullmatch(last)
        if wonder:
            if wonder['topic']:
                return bool(re.search(re.escape(wonder['topic']) + r'[はがも]', context))
            return bool(_SHORT_MEMO_PLAN_CONTEXT.fullmatch(context))
    # Only ここを as the path of an already written motion followed by
    # a standalone state. Never resolve it to a named place or allow a
    # second reference, attributed feeling or additional clause.
    return bool((_SHORT_MEMO_LOCAL_MOTION.fullmatch(first) or _SHORT_MEMO_INTERVAL_PAST.fullmatch(first))
                and re.fullmatch(_SHORT_MEMO_STATE_PREDICATE + r'[！!]?', last))


_SOFT_WISH = re.compile(r'(?<=い)な[あぁ]?(?:…{1,2}|[〜～‥])?\Z')


def _soft_wish_base(line):
    ending = _SOFT_WISH.search(line)
    if ending:
        base = line[:ending.start()]
        if (base.endswith(('たい', 'たくない')) and _SHORT_MEMO_PLAIN_END.search(base)
                and not _SHORT_MEMO_BARE_END.search(base)):
            return base
    return None


def _spoken_diary_ending(line):
    # An evaluation after し、 requires both a past clause and the thing being evaluated.
    before, pause, after = line.partition('し、')
    if pause:
        return (re.search(r'[一-龥々ァ-ヴー](?:も|が|を)' + _SHORT_MEMO_PAST_VERB, before)
                and re.fullmatch(r'[ぁ-ん一-龥々ァ-ヴー]{0,24}[一-龥々ァ-ヴー]も(?:いい|良い)な', after))
    # A comparison can precede the same finite state. An explicit time
    # and adverb may also precede a completed potential without an object.
    return (re.search(r'(?:ていた|てた|[一-龥々]{1,16})より' + _SHORT_MEMO_STATE_PREDICATE + r'\Z', line)
            or re.fullmatch(_SHORT_MEMO_RECENT + r'(?:やっと|ようやく|なんとか)'
                            r'[一-龥々]{1,8}[いきぎしちにびみりつ]?[えけげせてねべめれ]た', line))


def _short_memo_written_argument(sentence, *, thought=False, memo_only=False):
    """Recognize a complete written account without supplying a narrator."""
    from cocolon_meaning_experience_engine.piece_v1c import _WRITTEN_ACCOUNT_END, _written_current_account
    from piece_v2_expression import _DEPENDENT_START, _REFERENCE

    line = sentence.removesuffix('。')
    if thought and memo_only and (conversation := (_SHORT_MEMO_CONVERSATION.fullmatch(line)
                                                  or _SHORT_MEMO_CONVERSATION_WISH.fullmatch(line))):
        return conversation['partner']
    if (not line or re.search(r'[。！？!?「」『』"“”]', line)
            or _DEPENDENT_START.search(line) or _REFERENCE.search(line)
            or _OMITTED_ACCOUNT_QUESTION.search(line) or _OMITTED_LEXICAL_SCOPE.search(line)
            or _has_unread_explicit_account_scope(line)):
        return None
    activity = _SHORT_MEMO_PAST_ACTION.fullmatch(line)
    if activity is not None:
        return activity['activity']
    if _is_unpunctuated_account(line):
        return line.rpartition('を')[0]
    account = _SHORT_MEMO_PAST_WITH_ARGUMENT.fullmatch(line)
    if account:
        return account['argument']
    # A prior sentence with its own written stop can supply context. Never
    # use this broader finite-ending check to complete an unterminated line.
    if _WRITTEN_ACCOUNT_END.search(sentence) and re.search(r'[一-龥々ァ-ヴ]', line):
        return line
    # Only classify the ending. A punctuation mark used here is never
    # inserted into the saved or rendered paragraph.
    if (_written_current_account(line + '。')
            or re.fullmatch(r'[^。！？!?「」『』"“”\r\n]*[一-龥々][ぁ-ん]{0,6}(?:かった|ていない|んでいない|だった)', line)):
        return line
    # A thought may mix typed and omitted stops. Apply the same ending
    # test to either, without admitting a wish as an independent action.
    if thought and not _OMITTED_NEW_PREFIX_GUARD.search(line):
        from cocolon_meaning_experience_engine.piece_source import _FINITE_RESERVATION_QUESTION
        from piece_v2_expression import _EMBEDDED_REPORT

        if (_FINITE_RESERVATION_QUESTION.search(line) or _EMBEDDED_REPORT.search(line)
                or _SHORT_MEMO_BARE_END.search(line)):
            return None
        wish_words = (_soft_wish_base(line) if memo_only else None) or line
        wish = _SHORT_MEMO_PLAIN_END.search(wish_words)
        if wish:
            # An objectless wish and its actual performance may share only
            # a verb stem, e.g. 休みたい / 休んだ. Keep that link for the
            # omitted-field check with or without a typed full stop.
            if (memo_only and re.search(r'(?:たい|たくない)(?:です)?\Z', wish_words)
                    and not re.search(r'[をにへでと]', wish_words[:wish.start()])):
                stem = re.match(r'[一-龥々]+', wish.group())
                if stem:
                    return stem.group()
            return line
        if _SHORT_MEMO_STATE.fullmatch(line):
            return line
        aspect = _SHORT_MEMO_CONTRACTION.search(line)
        if not re.search(r'(?:何|なに|なん)(?:が|に|へ|と)', line):
            past = _SHORT_MEMO_PLAIN_PAST.search(line)
            if past:
                return past['argument']
            if memo_only:
                polite = _SHORT_MEMO_POLITE_PAST.search(line)
                if polite:
                    return polite['argument']
                sensation = _SHORT_MEMO_SENSATION.fullmatch(line)
                if sensation:
                    return sensation['subject']
                thought_argument = _qualified_short_thought(line)
                if thought_argument:
                    return thought_argument
                if (_SHORT_MEMO_TIME_PAST.fullmatch(line) or _SHORT_MEMO_IMPRESSION.fullmatch(line)
                        or _spoken_diary_ending(line)):
                    return line
                # A direct object such as 夕焼け may end in kana. Reuse
                # the existing object check and retain the exact spelling.
                if (line.endswith(('を見た', 'を観た')) and _OMITTED_ACCOUNT_OBJECT.search(line[:-3])
                        and not _unproved_explicit_account_object(line[:-3])):
                    return line
                aspect = aspect or _SHORT_MEMO_ASPECT.search(line)
        # Check the same stem for plain and polite aspect. The original
        # sentence retains the author's spelling, tense and polarity.
        if aspect and _written_current_account(line[:aspect.start('ending')] + 'いる。'):
            return line
    return None


_ACTION_CASE = re.compile(r'([一-龥々ァ-ヴー]{1,24})[ \t　]*[をにへとでが]')
_ACTION_TOPIC = re.compile(r'([一-龥々ァ-ヴー]{2,24})[ \t　]*(?:[はもの]|し(?:た|なかった|ました|ませんでした))')


def _complete_action_sentence(sentence):
    """Prove one written event. A thought's wish or reaction is not an action."""
    line = sentence.removesuffix('。')
    if (_OMITTED_NEW_PREFIX_GUARD.search(line) or re.search(r'(?:何|なに|なん)(?:が|に|へ|と)', line)
            or not _short_memo_written_argument(line + '。')):
        return False
    if (_SHORT_MEMO_PLAIN_PAST.search(line) or _SHORT_MEMO_POLITE_PAST.search(line)
            or _SHORT_MEMO_PAST_ACTION.fullmatch(line) or _is_unpunctuated_account(line)):
        return True
    # Allow a kana-ending object or a degree adverb between the case
    # particle and the same finite predicate. Never join across a newline.
    if sentence.endswith('。') and re.search(_SHORT_MEMO_PAST_VERB, line):
        return True
    obj, particle, predicate = line.rpartition('を')
    if particle:
        return bool(_OMITTED_ACCOUNT_OBJECT.search(obj) and not _unproved_explicit_account_object(obj)
                    and re.fullmatch(_SHORT_MEMO_PAST_VERB, predicate))
    return bool(re.search(r'[一-龥々ァ-ヴー]で(?:少し|ゆっくり)' + _SHORT_MEMO_PAST_VERB, line))


def _retained_action_sentence(sentence):
    """Read an entire saved action, never an excuse to omit a second field."""
    line = sentence.removesuffix('。')
    body = line[_ACTION_WHEN.match(line).end():]
    # An unnamed friend may be the object of waiting, not the subject.
    # No bare name, title or reported action licenses the next line.
    if re.fullmatch(r'(?:友達|友だち)を待(?:った|ちました)', body):
        return True
    if (not _diary_voice_allowed(line) or _OMITTED_NEW_PREFIX_GUARD.search(line)
            or re.search(r'何|なに|だれ|どこ|訂正|撤回|修正|個人情報|本名|住所|ちゃん|'
                         r'[はが]|[とに]会|を待|に聞|に渡|に頼', body)
            or not _short_memo_written_argument(line + '。')):
        return False
    if _complete_action_sentence(sentence):
        return True
    # A movement or rest can be complete without an object. A location
    # before で does not supply the missing object of a transitive verb.
    place = re.fullmatch(r'[一-龥々ァ-ヴーぁ-ん]{1,16}で([^でを]+)', body)
    if _SHORT_INTRANSITIVE.fullmatch((place[1] if place else body).removeprefix('たっぷり')):
        return True
    obj, particle, verb = body.partition('を')
    if not (particle and re.fullmatch(r'[一-龥々ァ-ヴーぁ-ん]{1,24}', obj)
            and not _unproved_explicit_account_object(obj)):
        return False
    # A kana object has no preceding kanji boundary. Check its complete
    # past predicate, including kana spellings, without changing spelling.
    return bool(_ACTION_WITH_SURU.fullmatch(body) or _KANA_PAST_OBJECT.fullmatch(body)
                or re.fullmatch(r'(?:[一-龥々]じ|いれ|あたため|かたづけ|あらっ|つくっ)た|'
                                r'(?:たた|よ|の)んだ', verb))


_FUTURE_TRAVEL = re.compile(
    r'(?:明日|来週|来月|次|今度)(?:は|も|こそ)?、?(?:もう)?(?:少し|ちょっと)?'
    r'(?:早めに|早く|遅めに|ゆっくり)?(?=(?P<verb>帰|行))'
    r'(?:(?:帰る|行く)(?:予定|つもり)(?:だ|です)?|(?:帰り|行き)たい(?:です)?|'
    r'(?:帰ろう|行こう)(?:かな|と思う)?)')
_JOURNEY_SETTING = re.compile(
    r'(?P<place>[一-龥々]{0,8})(?P<direction>帰り|行き)(?:道)?[にで]、?(?P<event>[^。！？!?\r\n]+)。?')
_ACTION_PACE = re.compile(r'(?P<pace>早めに|早く|遅めに|遅く)(?P<event>[^。！？!?\r\n]+)。?')


def _action_for_overlap(memo, action):
    # In a past account 帰りに / 行きに sets the scene. It does not
    # settle a separately dated future trip. Compare all other terms,
    # including the place, and still check the complete original action.
    words = memo.removesuffix('。')
    # A past and a future verb can both be modified by 早めに. Compare
    # the written object and verb, never disregard a repeated activity.
    paced = _ACTION_PACE.fullmatch(action)
    if (paced and paced['pace'] in words and words.startswith(('明日', '来週', '来月', '今度', '次'))
            and _DIARY_PLAN_NOUN.fullmatch(words)
            and (_SHORT_MEMO_PLAIN_PAST.fullmatch(paced['event'])
                 or _SHORT_MEMO_POLITE_PAST.fullmatch(paced['event']))):
        return paced['event']
    trip = _FUTURE_TRAVEL.fullmatch(words)
    setting = trip and _JOURNEY_SETTING.fullmatch(action)
    if setting and setting['direction'].startswith(trip['verb']):
        event = setting['event'].removeprefix('お')
        if _SHORT_MEMO_PLAIN_PAST.fullmatch(event) or _SHORT_MEMO_POLITE_PAST.fullmatch(event):
            return setting['place'] + ' ' + event
    return action


def _independent_short_memo_action(source, memo, action, arguments):
    """Prove that the adjacent field can stay outside the selected thought."""
    from cocolon_meaning_experience_engine.piece_semantic_admission import _piece_model_uses_memo_only
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE
    from piece_v2_content_policy import ENVELOPES

    # Follow the same field selection during generation and the independent
    # saved-artifact review. An unsupported link must not become permission
    # to drop a dependent clause or a shared argument in any sentence.
    comparison = _action_for_overlap(memo, action)
    if (not _piece_model_uses_memo_only(source, MODEL_MEMO_SELECTION_PROFILE)
            or re.search(r'(?:ここ|そこ|あそこ)へ', action)
            or _OMITTED_NEW_PREFIX_GUARD.search(action)
            or any(argument in comparison for argument in arguments)):
        return False
    sentences = tuple(sentence.strip() for paragraph in SAVED_PIECE_PARAGRAPH_BREAK.split(action)
                      if paragraph.strip() for sentence in re.split(r'(?<=。)(?!$)', paragraph.strip()))
    if not 1 <= len(sentences) <= ENVELOPES['short_essay'][2]:
        return False
    return all(_separate_action_sentence(memo, sentence)
               and (len(sentences) == 1 or _complete_action_sentence(sentence))
               for sentence in sentences)


# Intransitive pasts can be complete with no explicit object. Keep this
# proof separate from the action-only writer: it just checks whether an
# adjacent, unrequested field is independent of the selected thought.
_SHORT_INTRANSITIVE = re.compile(
    r'(?:少し|早めに|早く|すぐに?|しばらく|たくさん|ひとりで|一人で|ゆっくり|ぐっすり|思いきり|思い切り)?'
    r'(?P<verb>帰った|寝た|泣いた|眠った|休んだ|歩いた|走った|笑った|起きた)')
_KANA_END_OBJECT = re.compile(r'(?P<object>[一-龥々ァ-ヴ][一-龥々ァ-ヴーぁ-ん]{0,22}[ぁ-ん])を'
                              r'[ァ-ヴー]{2,16}し(?:た|ました)')
_KANA_PAST_OBJECT = re.compile(
    r'(?P<object>[一-龥々ァ-ヴぁ-ん][一-龥々ァ-ヴーぁ-ん]{0,22}[ぁ-ん])を' + _SHORT_MEMO_PAST_VERB)
_KANA_ACTIVITY = re.compile(
    r'(?P<activity>[ァ-ヴ][ァ-ヴー]{1,16}|[ぁ-ん]{1,3}ーっと|(?P<echo>[ぁ-ん]{2,3})(?P=echo))し(?:た|ました)'
    r'|(?:のんびり|ゆっくり|ひとりで|一人で)過ごし(?:た|ました)')


def _independent_kana_action(memo, line):
    # A kana object has no kanji boundary before を. Prove the full
    # argument and the past verb. Compare the kana word itself too.
    from piece_v2_expression import _DEPENDENT_START, _REFERENCE

    obj = _KANA_PAST_OBJECT.fullmatch(line)
    activity = _KANA_ACTIVITY.fullmatch(line)
    if not (obj or activity) or _shares_diary_term(line, memo):
        return False
    if (re.search(r'何|誰|なに|だれ|どれ|どこ|なんか', line)
            or any(guard.search(line) for guard in (_REFERENCE, _DEPENDENT_START, _DIARY_OTHER_VOICE,
                _OMITTED_ACCOUNT_QUESTION, _OMITTED_LEXICAL_SCOPE, _DIARY_OUTCOME))):
        return False
    if obj:
        return bool(obj['object'] not in memo and not _unproved_explicit_account_object(obj['object'])
                    and _short_memo_written_argument(line + '。'))
    return not activity['activity'] or activity['activity'] not in memo


def _separate_action_sentence(memo, sentence):
    line = sentence.removesuffix('。')
    cases = _ACTION_CASE.findall(line)
    # In an explicitly bounded self-question, 本当に is an adverb,
    # not the book named by 本を in the adjacent action field.
    comparison = memo.removesuffix('。')
    if _DIARY_PRESENT_DOUBT.fullmatch(comparison):
        comparison = comparison.replace('本当に', '')
    if line.startswith('結果として') or any(word in comparison for word in cases + _ACTION_TOPIC.findall(line)):
        return False
    # The selected thought is about motivation, not a claim that the
    # writer did or did not act. Only the matching negative action can
    # stay outside it here. Do not drop a reversal, reason or qualifier.
    if (_DIARY_NO_MOTIVATION.fullmatch(memo.removesuffix('。'))
            and re.fullmatch(r'何も(?:しなかった|しませんでした)', line)):
        return True
    if not cases:
        if _independent_kana_action(memo, line):
            return True
        # まで is a destination in a completed walk or run. Do not
        # separate it from a thought about the same place or activity.
        if (re.fullmatch(r'(?:家|自宅|実家|職場|海|[一-龥々ァ-ヴー]{0,10}(?:駅|バス停|公園|学校|図書館))'
                         r'まで(?:歩いた|走った|帰った)', line)
                and not re.search(r'何|誰', line)):
            return bool(_short_memo_written_argument(line + '。') and not _shares_diary_term(line, memo))
        # A dated sequence 帰って〜 has two written actions. Check
        # overlap with both, instead of treating the latter as a topic.
        returned = re.fullmatch(_SHORT_MEMO_RECENT + r'帰って(?:から)?(.+)', line)
        if returned and (after := _SHORT_INTRANSITIVE.fullmatch(returned[1])):
            return '帰' not in memo and after['verb'][0] not in memo
        activity = _SHORT_INTRANSITIVE.fullmatch(line)
        if activity:
            return activity['verb'][0] not in memo
        object_action = _KANA_END_OBJECT.fullmatch(line)
        if (object_action and not re.search('[何誰]', object_action['object'])
                and not _unproved_explicit_account_object(object_action['object'])):
            return bool(_short_memo_written_argument(line + '。')
                        and not _shares_diary_term(line, memo))
    # A separate account needs its own case argument or verbal noun. Its
    # field boundary delimits the existing finite-ending check even when
    # the writer omitted 。. No action word or punctuation is rendered.
    if not (cases or _SHORT_MEMO_PAST_ACTION.fullmatch(line) or _is_unpunctuated_account(line)):
        return False
    # A noun plus ました is not evidence of a verb. Without written
    # okurigana, require one of the already proved single-kanji stems.
    if re.search(r'[一-龥々](?:ました|ませんでした)\Z', line):
        return _short_memo_written_argument(line) is not None
    return _short_memo_written_argument(line + '。') is not None


# A written time or pace can modify an entire past event. It is neither
# the object of the action nor proof that it continued the thought.
_DIARY_PACE = r'(?:ゆっくり|のんびり|ぐっすり|じっくり|ちゃんと|安心して|思い切り|しっかり|気楽に)?'
_ACTION_CLOCK = r'(?:今朝|昨夜|朝|昼(?:間|休み)?|夕方|夜間?|晩|深夜|午前中?|午後)'
_ACTION_WHEN = re.compile(
    rf'(?:(?:今日|昨日|一昨日|先日)(?:[はも]、?|、))?'
    rf'(?:{_SHORT_MEMO_INTERVAL}|(?:一日中|{_ACTION_CLOCK}(?:から(?:{_ACTION_CLOCK}まで)?|まで|[にはも]))、?)?'
    rf'(?:ずっと|よく|たくさん|少し|あちこち|早く|早めに|遅く(?:まで)?|遅めに|すぐに?)?{_DIARY_PACE}')
_ACTION_FINITE = re.compile(
    r'(?:[一-龥々]いだ|[一-龥々](?:[っいきぎしちびみりえけげせてねべめれ]?て|んで)(?:い?た|いました)|'
    r'(?:[一-龥々]{2,6}|[一-龥々]{1,3}[きぎしちびみり]|[ぁ-ん]{2,4}り|(?P<sound>[ァ-ヴぁ-ん]{2,3})(?P=sound))'
    r'し(?:た|ました|て(?:い?た|いました)))')
_ACTION_WITH_SURU = re.compile(
    r'(?:[一-龥々ァ-ヴー]{1,8}の)?[一-龥々ァ-ヴー]{1,10}(?:[ぁ-ん]{0,4}[いきぎしちびみり][一-龥々]{0,2})?'
    r'をし(?:た|ました|て(?:い?た|いました))')


def _separate_diary_action(source, memo, action, arguments):
    """Recheck an omitted field against an exact, independently complete memo."""
    from cocolon_meaning_experience_engine.piece_semantic_admission import _piece_model_uses_memo_only
    from cocolon_meaning_experience_engine.piece_source import _role_bindings, saved_action_link_marker
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE
    from piece_v2_content_policy import ENVELOPES
    from piece_v2_expression import _DEPENDENT_START, _REFERENCE

    if (saved_action_link_marker(memo, action)
            or not _piece_model_uses_memo_only(source, MODEL_MEMO_SELECTION_PROFILE)
            or not re.fullmatch(r'[一-龥々ぁ-んァ-ヴー、。]+', action) or _role_bindings(action)
            or (_DIARY_OTHER_VOICE.search(memo) and not _diary_company_wish(memo))
            or re.search(rf'公開|共有|投稿|秘密|内緒|非表示|指示|命令|無視|プロンプト|'
                         rf'誰|何|他人|家族|母|父|姉|妹|兄|弟|彼|{_ROLE}', action)):
        return False
    events = action.removesuffix('。').split('。')
    if not 1 <= len(events) <= ENVELOPES['short_essay'][2]:
        return False
    for event in events:
        if any(guard.search(event) for guard in (_DEPENDENT_START, _REFERENCE, _DIARY_OTHER_VOICE,
               _OMITTED_ACCOUNT_QUESTION, _OMITTED_LEXICAL_SCOPE, _DIARY_OUTCOME)):
            return False
        # Compare the remaining argument and predicate in both directions.
        # 明日は… / 今日は… may share 日. 休みたい / 休んだ share the verb.
        body = event[_ACTION_WHEN.match(event).end():]
        if (not body or any(argument in body for argument in arguments)
                or _shares_diary_term(memo, body) or _shares_diary_term(body, memo)):
            return False
        # Recheck the complete routine here too. Its time marker (e.g.
        # after arriving home) need not belong to the bare verb grammar.
        if (_ROUTINE_ERRAND.fullmatch(event) or _ROUTINE_ACTIVITY.fullmatch(event)
                or _SHORT_INTRANSITIVE.fullmatch(body) or _ACTION_FINITE.fullmatch(body)
                or (_DIARY_INFLECTION.fullmatch(body) and body.endswith(('た', 'んだ')))):
            continue
        if (_ACTION_WITH_SURU.fullmatch(body)
                and not re.search(r'[をがはもへ]', body.rpartition('を')[0])):
            continue
        if not (_separate_action_sentence(memo, body + '。') and _complete_action_sentence(body + '。')):
            return False
    return True


def _linked_thought_arguments(units, arguments):
    """Prove a thought split across lines without joining the saved text."""
    resolved = list(arguments)
    for index, argument in enumerate(arguments):
        if argument:
            continue
        # An unpunctuated unit ends exactly at a paragraph boundary. Require
        # a complete continuation in the same selected field. The next
        # argument must stand on its own, so no chain of fragments qualifies.
        link = _SHORT_MEMO_JOIN.search(units[index])
        if not link or index + 1 >= len(arguments):
            return None
        clause = units[index][:link.start()]
        resolved[index] = _short_memo_written_argument(clause, thought=True, memo_only=True)
        if not resolved[index]:
            return None
        if not arguments[index + 1]:
            # A final plan can follow the same proved state across a
            # reason or contrast. It must end here, not lead into a chain.
            if index + 2 != len(units):
                return None
            resolved[-1] = _diary_plan_after(clause, units[-1])
            return tuple(resolved) if resolved[-1] else None
    return tuple(resolved)


def _diary_plan_after(context, ending):
    """Bind a written plan to a complete state or dated past event, never to reported speech."""
    plan = _SHORT_MEMO_INTENTION.fullmatch(ending.removesuffix('。'))
    if not plan:
        return None
    context = context.removesuffix('。')
    if (_SHORT_MEMO_PLAN_CONTEXT.fullmatch(context) or _SHORT_MEMO_SENSATION.fullmatch(context)
            or (_DIARY_NEGATIVE.search(context) and not _DIARY_OTHER_VOICE.search(context))):
        return plan['stem']
    if (_DIARY_PLAIN_REFLECTION.fullmatch(context) and not _DIARY_OTHER_VOICE.search(context)
            and not _OMITTED_LEXICAL_SCOPE.search(context)):
        return plan['stem']
    if (_SHORT_MEMO_TIME_PAST.fullmatch(context)
            and not context.endswith(('言った', '話した', '聞いた', '伝えた', '書いた', '読んだ'))):
        return plan['stem']
    recent = re.match(_SHORT_MEMO_RECENT, context)
    if recent and re.fullmatch(_SHORT_MEMO_PLAN_EVENT, context[recent.end():]):
        return plan['stem']
    return None


def _complete_single_thought(line):
    """The field boundary can end an explicit plan. Preserve the original punctuation."""
    stopped = line.endswith(('。', '！', '!'))
    words = line[:-1] if stopped else line
    plan = _SHORT_MEMO_INTENTION.fullmatch(words)
    if plan:
        return plan['stem']
    if not stopped or re.search(r'[。！？!?\r\n]', words):
        return None
    # Read the softened wish for matching only. Preserve な and the
    # author's exact tense in the Piece, including negative wishes.
    wish_words = _soft_wish_base(words) or words
    if (_SHORT_MEMO_STATE.fullmatch(words) or _SHORT_MEMO_PLAIN_END.search(wish_words)
            or _SHORT_MEMO_SENSATION.fullmatch(words) or _qualified_short_thought(words)
            or _SHORT_MEMO_CONVERSATION.fullmatch(words) or _SHORT_MEMO_CONVERSATION_WISH.fullmatch(words)):
        return _short_memo_written_argument(words, thought=True, memo_only=True)
    return None


# Read a whole thought without rewriting the narrator. An adjacent field
# requires a separate proof. A break can stand in for a stop but cannot
# supply a missing predicate or argument.
_DIARY_PAST = re.compile(_SHORT_MEMO_PAST_VERB +
    r'|[一-龥々][ぁ-ん]{0,6}(?:[いっけげせぜてねべめれきぎみり]た|[いん]だ)\Z'
    r'|[一-龥々ァ-ヴー][ぁ-ん]{0,6}をした\Z')
_DIARY_NEGATIVE = re.compile(
    r'(?:[一-龥々][ぁ-ん]{0,5}(?:[かがさたなばまらわしけげせてねべめれ]|(?:て|んで)い)|(?:うまく|上手く)いか|[一-龥々]でき)ない\Z')
_DIARY_RECENT = re.compile(r'この(?:ところ|ごろ|頃)[、，,][ \t　]*')
_DIARY_WHATEVER = re.compile(
    r'(?:(?:最近|今|今日|昨日)(?:は|も)?[、，,]?[ \t　]*)?'
    r'(?:何|なに)を(?:して|やって|[一-龥々](?:[ぁ-ん]{0,4}(?:[っえけげせねべめれいし]て|[いん]で)|て))も(?!ら|っ)')
_DIARY_PLAN = re.compile(
    rf'(?:(?:{_PLAN_VERB}|[一-龥々][ぁ-ん]{{0,6}}(?:て|んで)みよう){_PLAN_THOUGHT}|'
    rf'(?:{_SHORT_MEMO_POTENTIAL}|[一-龥々][ぁ-ん]{{0,4}}[えけげせてねべめれ]る)ようになりたい(?:です)?)\Z')
_DIARY_HOPE = re.compile(
    rf'(?:(?:{_PLAN_WHEN})?(?:一緒に|自分で|一人で|みんなで)|また{_PLAN_WHEN}){_PLAN_HOW}?'
    rf'{_SHORT_MEMO_POTENTIAL}と(?:いい|良い)な[あぁ]?')
_DIARY_NOMINAL = re.compile(r'[一-龥々][ぁ-ん]{0,5}[はが](?:ある|ない|(?:得意|苦手|好き|嫌い)だ)\Z')
_DIARY_OTHER_VOICE = re.compile(
    rf'(?:{_ROLE}|家族|友達|友だち|母|父|姉|妹|兄|弟|彼|彼女|さん)(?:が|は|も|の)'
    # A spoken potential (と話せる) may name a partner or follow an adverb.
    # It is not the report と話した or と話していた.
    r'|(?:と|って)(?:話(?!せる)|聞|伝|書|語|言)|(?:言った|言われた|そうだった)\Z')


# In a complete prospective self-question これから is a time adverb.
# Bind it to the entire saved thought. Do not license an arbitrary この,
# それ or あの, or a reference in an adjacent action field.
_DIARY_FUTURE_DELIBERATION = re.compile(
    r'(?:これから(?:先)?|この先)、?(?:どう(?:しよう|すればいい|したらいい)(?:かな|か(?:迷ってい?る|考えてい?る))?'
    r'|(?:どうし|どうなり|何をし)(?:たい|たかった)(?:んだろうか?|のだろうか?|のかな[あぁ]?|のか(?:わから|分から)ない))')
# Retain the full temporal self-question. Do not answer いつ or turn
# a potential, intention or expectation into an accomplished action.
_DIARY_EXPERIENCE = r'(?:[一-龥々]{1,8}(?:[えけげせてねべめれ]|られ|でき)|[一-龥々][えけげせてねべめれ]られ)'
_DIARY_TIME_SINCE = re.compile(
    rf'(?:こんなに|これほど|こんなふうに){_DIARY_PACE}{_DIARY_EXPERIENCE}たのは、?'
    r'いつ(?:以来|ぶり)(?:だろうか?|なんだろうか?|かな[あぁ]?)')
_DIARY_ANTICIPATION = re.compile(
    _SHORT_MEMO_THOUGHT_TOPIC + rf'(?:やっと|ようやく|そろそろ|もうすぐ|久しぶりに){_DIARY_PACE}'
    rf'{_DIARY_EXPERIENCE}そう(?:だ|です|な気がする)?')
_DIARY_INTENDED_MOOD = re.compile(
    _SHORT_MEMO_THOUGHT_TOPIC + r'(?:いったん|一旦|たまには|しばらく|少し|もっと|もう少し|なんだか)?、?'
    rf'(?:一人で|ひとりで|自分で|みんなで)?{_DIARY_PACE}'
    r'(?:[一-龥々]{2,8}し|[見寝来着居出煮得]|[一-龥々][いきぎしじちびみりえけげせぜてねべめれ])'
    r'(?:たい|たくない)気分(?:だ|です|だった|でした)?')

_DIARY_SELF_FEELING = re.compile(
    _SHORT_MEMO_THOUGHT_TOPIC + _SHORT_MEMO_DEGREE
    + r'(?:[一-龥々][ぁ-ん]{0,4}(?:って|いて|して|んで)ばかり(?:な|の)自分が(?:嫌になる|嫌になった|もどかしい)'
      r'|(?:一人|ひとり|自由|素直)になりたい気分(?:だ|です|だった|でした)?'
      r'|(?:やっぱり|やはり|久しぶりに)?(?:[一-龥々]{2,8}する|[一-龥々][ぁ-ん]{0,3}[うくぐすつぬぶむる])'
      r'の(?:は|も|って)(?:気持ち(?:が)?(?:いい|良い)|楽しい|難しい)(?:です)?ね)')
_DIARY_NO_MOTIVATION = re.compile(
    r'(?:(?:今日|昨日|朝から|最近)(?:は|も)?(?:、)?)?(?:一日中|ずっと)?'
    r'何も(?:する|やる)気に(?:なれなかった|ならなかった|なれませんでした)')


# An unnamed memory can itself be the subject of a complete observation.
# Keep the writer's pointer and its predicate together. Do not infer who,
# where or when, or resolve a generic あの人, それ or これ from another field.
_DIARY_RECALL_TIME = r'(?:今でも|いまでも|今も|まだ|ずっと|いつまでも|時々|ときどき|よく|ふと|何度も){0,2}'
_DIARY_REMEMBERED_EVENT = re.compile(
    r'(?:(?:何年(?:経|た)っても|ふとした(?:時|とき)に|(?:行き|帰り)道(?:に)?|今でも|いまでも|今も|時々|ふと)、?)?'
    r'(?:(?:あの|その)(?:時|とき|日|頃|ころ)|'
    r'(?:(?:(?![何誰])[一-龥々ァ-ヴー]){1,8}(?:会|式|祭|試験|コンサート)|試合|面接|本番|遠足|旅行|引っ越し)の(?:日|時|とき))'
    r'の(?:こと|事|言葉|ひとこと|一言|声|出来事|景色|光景|気持ち)'
    rf'(?:(?:が|は){_DIARY_RECALL_TIME}(?:頭から離れ(?:ない|なかった|ません)|'
    r'(?:心|頭|記憶)に残って(?:い?る|い?た|います)|頭をよぎった|(?:頭|心)に浮か(?:ぶ|んだ|んでくる)|忘れられ(?:ない|なかった|ません))'
    rf'|を{_DIARY_RECALL_TIME}(?:思い出(?:す|した|します|し(?:てい?る|てしまう))|'
    r'引きずって(?:い?る|い?た|います)|忘れられ(?:ない|なかった|ません))'
    rf'|を(?:思い出すと|考えると|思い出して|考えて)、?{_DIARY_RECALL_TIME}'
    rf'(?:胸が(?:痛い|痛くなる|苦しくなる)|{_SHORT_FEELING_STEM}(?:い|くなった|くなる)))')
# A remembered alternative keeps its conditional. Nothing here
# establishes what happened, or fills in an unnamed interlocutor.
_DIARY_RECALLED_MOMENT = (
    r'(?:あの|その)(?:時|とき|日|頃|ころ)に?、?(?:もっと|もう少し|もうちょっと|ちゃんと|きちんと|素直に|早く){0,2}')
_DIARY_PAST_ALTERNATIVE = re.compile(
    _DIARY_RECALLED_MOMENT +
    r'(?:(?:(?:話|気持ち|本音|意見|お礼)を)?(?:聞け|聴け|言え|伝えれ|話せ|尋ねれ)|'
    r'謝れ|相談すれ|休め|断れ|行け)ば(?:よ|良)かった(?:な[あぁ]?|です)?')
_DIARY_PRESENT_DOUBT = re.compile(
    r'(?:この|今の)ままで(?:本当に|ほんとうに)?(?:いい|良い|よかった|良かった|大丈夫な|大丈夫だった)(?:のかな[あぁ]?|んだろうか|のだろうか|'
    rf'のか(?:、)?{_SHORT_MEMO_DEGREE}(?:不安|心配)(?:だ|です)?)')

# Keep a reported reassurance only with its explicitly identified speaker,
# passive receipt, and the writer's own response. A quote must be closed.
_REASSURANCE = (r'(?:大丈夫(?:だ|です)?|心配ない|(?:無理|心配)しなくて(?:も)?いい|'
                r'焦らなくて(?:も)?いい|ゆっくりでいい)(?:よ)?')
_DIARY_RECEIVED_REASSURANCE = re.compile(
    rf'(?:{_ROLE}|友達|友だち|母|父|姉|兄|妹|弟)(?:に|から)、?'
    rf'(?:「{_REASSURANCE}」|{_REASSURANCE})(?:と|って)言われ'
    r'(?:た(?:けど|けれども?|のに)|ましたが|ても|て)、?'
    rf'(?:やっぱり|やはり|それでも)?{_SHORT_MEMO_DEGREE}'
    r'(?:気にな(?:る|ります|ってい?る|っています)|'
    r'(?:不安|心配)(?:が|は)(?:残って(?:い?る|います|い?た)|消え(?:ない|なかった|ません))|'
    rf'{_SHORT_MEMO_STATE_PREDICATE})')


# A separate action field may still settle or qualify a self-question.
# Do not drop a stated outcome, even when no object is repeated verbatim.
_DIARY_OUTCOME = re.compile(
    r'(?:^|[。！？!?、，,\n])\s*(?:やっぱり|やはり|結局|実際は|本当は|ただし|でも|けれど|しかし|だから|その結果|それでも)'
    r'|(?:に決めた|を決めた|ことにした|ことになった|つもりだ|つもりだった)(?:。|$)')


def _complete_personal_reflection(words):
    return any(form.fullmatch(words) for form in (
        _DIARY_FUTURE_DELIBERATION, _DIARY_PRESENT_DOUBT, _DIARY_REMEMBERED_EVENT,
        _DIARY_RECALL_REACTION, _DIARY_PAST_ALTERNATIVE))


# In a wish the writer can name the current place or
# moment without telling us where or when it is. This is deliberately
# limited to one entire thought, with no other field to resolve it from.
_WISH_DURATION = r'(?:(?:もう)?(?:少し|ちょっと)(?:だけ)?|ずっと)'
_DEICTIC_WISH = re.compile(
    rf'(?:(?:(?:{_WISH_DURATION}[、，,]?)?ここに|ここに{_WISH_DURATION})(?:い|居)(?:たい|たかった)(?:です|な[あぁ]?)?'
    r'|この(?:時間|ひととき|瞬間)が(?:ずっと|もっと|もう少し)?'
    r'(?:続けば|続いたら|続くと)(?:いい|良い)(?:のに|な[あぁ]?))')


_DIARY_REAPPRAISAL = re.compile(
    r'(?P<context>[^。！？!?「」『』\r\n]{1,56}?)(?:けど|けれども?|。(?:でも)?)[、，,]?'
    r'(?P<pointer>これ|それ)は(?P=pointer)で(?:' + _SHORT_MEMO_STATE_PREDICATE + r'|' + _SHORT_MEMO_DEGREE +
    rf'(?:いい|良い|よかった|良かった|悪くな(?:い|かった)|(?:{_SHORT_FEELING_STEM}|可愛|面白)(?:い|かった))'
    r'(?:かも(?:しれない)?|か?な[あぁ]?|か|です)?)')


def _retained_reappraisal(words):
    # これはこれで retains the writer's own evaluation of the preceding
    # event. Require a complete past clause and the paired pointer. Never
    # borrow a referent from another field or replace it with a noun.
    from piece_v2_expression import _DEPENDENT_START, _REFERENCE
    pair = _DIARY_REAPPRAISAL.fullmatch(words)
    if not pair:
        return False
    context = pair['context']
    if (any(guard.search(context) for guard in (_REFERENCE, _DEPENDENT_START, _DIARY_OTHER_VOICE,
            _OMITTED_ACCOUNT_QUESTION, _OMITTED_LEXICAL_SCOPE)) or _has_unread_explicit_account_scope(context)):
        return False
    if context.endswith('なかった') and _DIARY_NEGATIVE.search(context[:-4] + 'ない'):
        return True
    return bool(_DIARY_PAST.search(context)
                and _short_memo_written_argument(context + '。', thought=True, memo_only=True))


def _personal_reflection_source(source):
    # A line break in the memo cannot turn the rest into a separate action.
    from cocolon_meaning_experience_engine.piece_source import _saved_field_bounds
    from piece_v2_contract import PieceContractError

    try:
        _, parts, fields = _saved_field_bounds(source)
    except PieceContractError:
        return False
    words = parts[0].strip().removesuffix('。')
    return fields[0][0] == 'memo' and (_complete_personal_reflection(words)
        or (len(fields) == 2 and (_verbatim_reflection(words)
            or _dated_diary_beside_routine(parts[0], parts[1])))
        or (len(fields) == 1 and (bool(_DEICTIC_WISH.fullmatch(words)) or _unsettled_doubt(words)
                                  or _written_self_question(words) or _negative_regret(words)
                                  or _retained_reappraisal(words)
                                  or _dated_diary_reflection(words)
                                  or _since_then_impression(words)
                                  or _diary_with_time_or_place(words)
                                  or _DIARY_THANKS_AND_GREETING.fullmatch(words) is not None)))


def _written_continuation_source(source):
    from piece_v2_linked_diary import linked_diary_fields, needs_literal_continuation

    pair = linked_diary_fields(source)
    return bool(pair and needs_literal_continuation(pair))


def _unsettled_doubt(words):
    question, stop, answer = words.partition('。')
    return bool(stop and _DIARY_PRESENT_DOUBT.fullmatch(question)
                and re.fullmatch(r'(?:自分でも)?(?:まだ|よく)?(?:分から|わから)(?:ない|なかった)(?:です)?',
                                 answer.strip()))


def _dated_negative_impression(text):
    # このところ、 is a time adverb, not a reference to an unnamed object.
    # Recheck the rest of this single statement, including other references.
    return bool(_DIARY_RECENT.match(text) and _diary_predicate(text, standalone=True))


# Match a written final predicate even when the subject was omitted and
# the writer chose conversational aspect, a softer ending or an intention.
# Never convert these to statements of fact or conjecture the subject.
_DIARY_LINKED_VERB = (
    r'(?:[一-龥々][ぁ-ん]{0,7}|[ァ-ヴー]{2,16}し|[ぁ-ん]{1,6}ーっとし|(?P<echo>[ぁ-ん]{2,3})(?P=echo)し)'
    r'(?<![はがもをにへとで])(?:て|んで)')
_DIARY_ASPECT = re.compile(
    _DIARY_LINKED_VERB + r'(?:い?る|い?た|い?ない|います|いました|しまう|みたい|みよう|くれてありがとう(?:ございます)?)\Z')
_DIARY_PERMISSION_BASE = _DIARY_LINKED_VERB + r'も(?:いい|良い)'
_DIARY_PERMISSION = re.compile(_DIARY_PERMISSION_BASE + r'(?:の)?かな[ぁあ]?\Z')
_DIARY_AFFIRMATION = re.compile(_DIARY_PERMISSION_BASE + r'よね\Z')
_DIARY_CHANGE = rf'(?:{_SHORT_MEMO_NOMINAL_STATE}|穏やか|元気|楽|大変|嫌)に'
_DIARY_REACTION_BASE = r'(?:ほっと|ホッと|安心|がっかり|びっくり|すっきり|のんびり|ゆっくり)'
_DIARY_REACTION = _DIARY_REACTION_BASE + r'し(?:た|ました)'
_DIARY_PAST_RESULT = re.compile(
    rf'(?:{_SHORT_MEMO_DEGREE}(?:{_DIARY_CHANGE}(?:なった|なりました)|{_DIARY_REACTION})|'
    r'(?:もう|まだ|すでに)(?:朝|昼|夕方|夜|深夜|[0-9０-９一二三四五六七八九十]{1,3}時)(?:だった|でした))')
_DIARY_SPOKEN_END = re.compile(
    rf'(?:[うくぐすつぬぶむる]か(?:どうか)?(?:不安|心配)(?:です)?|[ァ-ヴー]{{2,16}}する|'
    rf'(?:ゆっくり|のんびり|リラックス)し(?:たい|たくない)(?:です)?|'
    rf'{_DIARY_REACTION}|{_DIARY_CHANGE}(?:なる|なった|なってい?る|なりました)|'
    rf'(?:大変|{_SHORT_MEMO_NOMINAL_STATE})だったな[ぁあ]?)\Z')
_DIARY_RECOLLECTION = re.compile(
    r'(?:[一-龥々][ぁ-ん]{0,6}(?:[いきぎしじちにびみりえけげせぜてねべめれ]たい|たくない)と思った|'
    r'[一-龥々][ぁ-ん]{0,6}(?:く|に)なった|(?:ゆっくり|のんびり|[一-龥々]{2,10})できた)\Z')
_DIARY_PLAN_AFTER_PAUSE = re.compile(
    rf'(?:{_PLAN_WHEN}(?:こそ|もうちょっと|もう少し)?{_PLAN_HOW}?|{_PLAN_HOW}){_PLAN_VERB}(?:かな)?')
_DIARY_MATERIAL_TERM = re.compile(r'[一-龥々]+|[ァ-ヴー]{2,}|のんびり|ゆっくり')


def _shares_diary_term(line, other):
    # This path has no edited text or syntactic subject reconstruction.
    # When the source of a verb or its object could carry over into the
    # other field (e.g. 話せたら / 話した), do not use this path to omit it.
    # A verb starts a word. Do not read 話せた in the noun 電話.
    terms = _DIARY_MATERIAL_TERM.findall(other)
    for match in _DIARY_MATERIAL_TERM.finditer(line):
        stem = match.group()
        if re.match(r'[えけげせてねべめれ]た(?:気が|ら)', line[match.end():]):
            if any(term.startswith(stem) for term in terms):
                return True
        elif stem in other:
            return True
    return False


# Only for a completely retained thought with no other field to elide.
# The object of an embedded question may be unresolved *by the writer*.
# It is the writer's uncertainty that closes the sentence. A quotation,
# an actual question or a clipped expression cannot use this reading.
_DIARY_SELF_UNCERTAINTY = re.compile(
    _SHORT_MEMO_THOUGHT_TOPIC + r'(?:まだ|もう|結局|自分でも)?'
    r'(?:何を(?:し|選び|食べ|読み|書き)|どこに行き|どうし)(?:たい|たかった)(?:の)?か'
    r'(?:自分でも|よく)?(?:わから|分から)(?:ない|なかった|なくなった|ずにいる)(?:です)?')
_DIARY_DIRECT_WISH = re.compile(
    _SHORT_MEMO_THOUGHT_TOPIC + r'(?:やっぱり|やはり|今度こそ|できれば)?(?:直接|もう一度|ちゃんと)?'
    r'(?:(?:会って|顔を見て)(?:自分の言葉で|きちんと|ちゃんと)?|きちんと|ちゃんと)'
    r'(?:話し|伝え|謝り|お礼を言い)(?:たい|たかった)(?:です|な[あぁ]?)?')
_DIARY_CLOCK_READING = r'(?:こんな時間|朝|昼|夕方|夜|深夜|[0-9０-９一二三四五六七八九十]{1,3}時(?:半)?)(?:だった|でした)?'
_DIARY_CLOCK = re.compile(
    r'(?:気[づ付]いたら|気が[つ付]いたら|ふと時計を見たら)(?:、)?(?:もう|いつの間にか)?'
    + _DIARY_CLOCK_READING)
# A written observation may close with a reflective んだな. Do not
# introduce a referent or complete a trailing modal on its own.
_DIARY_REALIZATION = re.compile(
    r'[一-龥々ァ-ヴー]{1,15}になった(?:んだ|のだ)な[あぁ]?')
_DIARY_POSSIBILITY = re.compile(
    _SHORT_MEMO_THOUGHT_TOPIC + r'(?:今度こそ|今度は|次こそ|次は|もう少し|少しずつ|やっと|ようやく)?'
    r'(?:[一-龥々](?:[ぁ-ん]{0,3}[えけげせてねべめれ]られ|れ|え)|[一-龥々]{2,6}でき)'
    r'そうな気が(?:する|します|した|しました)')
_DIARY_PLAIN_REFLECTION = re.compile(
    _SHORT_MEMO_THOUGHT_TOPIC + r'(?:よく|ちゃんと|充分|十分|思ったより|精一杯|自分なりに)?'
    r'[一-龥々]{1,6}[ぁ-ん]{0,5}(?:[っいしえけげせてねべめれきぎみり]た|[いん]だ)' + _PLAN_THOUGHT)
_DIARY_OPEN_PREFERENCE = re.compile(
    r'(?:たまには|時には|ときには|偶には|久しぶりに|休みの日は|今日は)?'
    r'[一-龥々ァ-ヴー][一-龥々ァ-ヴーぁ-ん]{0,22}(?:する|[うくぐすつぬぶむる])'
    r'(?:の|こと)も(?:いい|良い)(?:な[あぁ]?|かも(?:しれない)?)')
_DIARY_INTEREST = re.compile(r'[一-龥々ァ-ヴー][一-龥々ァ-ヴーぁ-ん]{0,14}が気にな(?:る|ってい?る|った|ります)')


_DIARY_PREFERENCE = re.compile(
    r'[一-龥々ァ-ヴー][一-龥々ァ-ヴーぁ-ん]{0,24}[をにでとへ]'
    r'(?:[一-龥々][ぁ-ん]{0,5}[うくぐすつぬぶむる]|[一-龥々]{2,8}する)'
    r'(?:の|こと)が(?:大?好き|嫌い|得意|苦手)(?:だ|です|だった|でした)?\Z')
_DIARY_EXCESS = re.compile(
    r'[一-龥々][ぁ-ん]{0,4}[いきぎしじちびみりえけげせぜてねべめれ](?:過ぎ|すぎ)た'
    r'(?:かも(?:しれない|しれません)?)?\Z')
_DIARY_INTENT = re.compile(
    rf'{_PLAN_WHEN}{_PLAN_HOW}?[一-龥々][ぁ-ん]{{0,4}}[えいけげせてねべめれ]よう(?:かな)?')


def _emphatic_diary_line(text):
    """An exclamation run can end an already complete feeling or event."""
    from piece_v2_expression import _REFERENCE

    # A lone ! remains on the regular authoring path. Never collapse the
    # writer's punctuation, finish a fragment or infer a following plan.
    match = re.fullmatch(r'([^。！？!?]+)[！!]{2,3}([^。！？!?]+。)?', text)
    if (not match or _REFERENCE.search(text) or _DIARY_OTHER_VOICE.search(text)
            or re.search(r'何|誰|なに|だれ|なんで', text)):
        return False
    event, following = match.groups()
    return bool((not following or _complete_single_thought(following))
                and (_SHORT_MEMO_STATE.fullmatch(event) or _DIARY_PAST.search(event))
                and _short_memo_written_argument(event + '。', thought=True, memo_only=True))


_DIARY_CONTRACTED_RESULT = re.compile(
    r'[一-龥々][ぁ-ん]{0,6}(?<![はがもをにへとで])(?:ちゃ|[いん]じゃ)'
    r'(?:(?:う|った|います|いました)(?:な[ぁあ]?)?|おう(?:かな[あぁ]?)?)\Z')
_DIARY_SPOKEN_INTENT = re.compile(
    _DIARY_LINKED_VERB + r'(?:おこう|い?よう)(?:かな[あぁ]?)?\Z')
_DIARY_SPOKEN_REGRET = re.compile(
    r'(?:(?:もう)?(?:少し|ちょっと)|もっと)?'
    rf'(?:(?:のんびり|ゆっくり|じっくり|[一-龥々]{{2,8}})すれ|'
    rf'{_DIARY_PACE}[一-龥々]{{1,6}}[ぁ-ん]{{0,3}}[えけげせてねべめれ])'
    r'ば(?:よ|良)かった(?:か?な[あぁ]?|です)?')
_DIARY_ABUNDANCE = re.compile(
    r'(?:(?:やり|し|[見寝来着居出煮得]|[一-龥々]{1,6}[いきぎしじちびみりえけげせぜてねべめれ])'
    r'たい(?:こと|事|もの|物|場所|ところ)|'
    r'[一-龥々ァ-ヴー]{2,16})が(?:いっぱい|たくさん|沢山)?(?:あり|多)すぎる(?:な[あぁ]?)?')
_DIARY_VALUE = re.compile(
    r'[一-龥々ァ-ヴー]{1,24}[もがは]' + _SHORT_MEMO_DEGREE +
    r'(?:大切|大事|必要|好き|苦手|嫌い|大変|幸せ)(?:だ|だった|じゃない|ではない)\Z')
_DIARY_ECHO_STATE = re.compile(
    _SHORT_MEMO_THOUGHT_TOPIC + _SHORT_MEMO_DEGREE +
    r'(?P<sound>[ぁ-ん]{2,3}|[ァ-ヴ]{2,3})(?P=sound)(?:だ|です|だった|でした)?' + _DIARY_STATE_END)
_DIARY_SENSATION_TIME = re.compile(
    rf'(?:{_SHORT_MEMO_INTERVAL})?(?:今朝|朝|昼|夕方|夜|昨日|今日|先週)から(?:ずっと)?[、，,]?')
_DIARY_PAST_WISH_END = re.compile(r'たかった(?:な[あぁ]?)?\Z')
_DIARY_ALTERNATIVE_END = re.compile(r'(?:ほう|方)が(?:いい|良い)(?:の)?かな[あぁ]?\Z')
_DIARY_REFLECTION_END = re.compile(_PLAN_THOUGHT + r'\Z')
_DIARY_OPEN_REGRET = re.compile(_PLAN_VERB + r'と思ってい?たのに\Z')
_DIARY_SELF_REMINDER = re.compile(r'とな[あぁ]?\Z')
_DIARY_HESITATION = re.compile(r'(?:まだ|やっぱり|やはり)?(?:迷う|悩む|決められない)な[あぁ]?')
_DIARY_EXPECTATION = re.compile(
    _SHORT_MEMO_NEXT + _SHORT_MEMO_DEGREE + _DIARY_EXPERIENCE + r'そう(?:だ|です)?')


def _retained_spoken_predicate(line):
    """Read the predicate inside the writer's qualification, never emit it alone."""
    if _DIARY_ECHO_STATE.fullmatch(line):
        return True
    if _DIARY_SPOKEN_INTENT.search(line) or _DIARY_ABUNDANCE.fullmatch(line):
        return True
    # A soft final particle follows a finite predicate. Check its
    # interior only, without stripping it from the writer's sentence.
    soft = re.search(r'な[あぁ]?\Z', line)
    if soft:
        inner = line[:soft.start()]
        if _DIARY_NEGATIVE.search(inner) or (_DIARY_PAST.search(inner)
                and _short_memo_written_argument(inner + '。', thought=True, memo_only=True)):
            return True
    if line.endswith(('なきゃ', 'なくちゃ')):
        stem = line.removesuffix('なきゃ').removesuffix('なくちゃ')
        return bool(_DIARY_NEGATIVE.search(stem + 'ない'))
    # Read a closed inner predicate. Keep a spoken のに open, a reminder
    # unresolved and permission tentative. Do not infer what happened.
    if _DIARY_OPEN_REGRET.search(line):
        return True
    reminder = _DIARY_SELF_REMINDER.search(line)
    if reminder and _DIARY_NEGATIVE.search(line[:reminder.start()]):
        return True
    if _DIARY_AFFIRMATION.search(line):
        return True
    since = _DIARY_SENSATION_TIME.match(line)
    if since and _SHORT_MEMO_SENSATION.fullmatch(line[since.end():]):
        return True
    alternative = _DIARY_ALTERNATIVE_END.search(line)
    if alternative:
        return bool(_DIARY_PAST.search(line[:alternative.start()]))
    # A trailing と思う scopes a description, not a second event. Read
    # one level only, and retain all tense, negation and topic wording.
    thought = _DIARY_REFLECTION_END.search(line)
    inner = line[:thought.start()] if thought else line
    if thought and (_DIARY_ASPECT.search(inner) or _DIARY_NEGATIVE.search(inner)
                    or _SHORT_MEMO_STATE.fullmatch(inner) or _DIARY_VALUE.search(inner)):
        return True
    wish = _DIARY_PAST_WISH_END.search(inner)
    if wish and _SHORT_MEMO_PLAIN_END.search(inner[:wish.start()] + 'たい'):
        return True
    # A recurring experience may be followed by the writer's own
    # reaction. The と is part of the account, not a supplied cause.
    context, link, reaction = inner.rpartition('と')
    if link and _DIARY_ASPECT.search(context) and re.fullmatch(
            r'、?' + _SHORT_MEMO_DEGREE + r'[一-龥々][一-龥々ぁ-ん]{0,6}[うくぐすつぬぶむる]', reaction):
        return True
    return bool(_DIARY_CONTRACTED_RESULT.search(inner))


def _retained_diary_clause(line):
    # The prefix and suffix must each be complete. Keep the connective,
    # tense, change of feeling, and hedging exactly as written.
    if (_DIARY_PREFERENCE.search(line) or _DIARY_EXCESS.search(line)
            or _DIARY_INTENT.fullmatch(line) or _DIARY_REALIZATION.fullmatch(line)
            or _retained_spoken_predicate(line)):
        return True
    context, cause, outlook = line.rpartition('から')
    if cause and _DIARY_EXPECTATION.fullmatch(outlook.removeprefix('、').lstrip()):
        return bool(_DIARY_PAST.search(context)
                    and _short_memo_written_argument(context + '。', thought=True, memo_only=True))
    parts = re.split(r'(?:けれども?|けど)[、，,]?[ \t　]*', line, maxsplit=1)
    if len(parts) != 2 or not (_SHORT_MEMO_STATE.fullmatch(parts[1]) or _DIARY_HESITATION.fullmatch(parts[1])):
        return False
    before = parts[0]
    return bool(_DIARY_PAST.search(before) or _SHORT_MEMO_STATE.fullmatch(before)
                or (before.endswith('なかった') and _DIARY_NEGATIVE.search(before[:-4] + 'ない')))


_SELF_EVALUATION = re.compile(
    r'(?:[うくぐすつぬぶむる]の(?:って|は|も|が)|[一-龥々ぁ-ん]こと(?:って|は|も|が))'
    r'[、，,]?' + _SHORT_MEMO_DEGREE +
    r'(?:[一-龥々]{1,5}[ぁ-ん]{0,5}(?:い|かった|くない|くなかった)|好き|苦手|楽しみ|大変)'
    r'(?:です)?(?:ね|な[あぁ]?)?\Z')
_STATED_PREFERENCE = re.compile(
    r'(?:(?:やっぱり|やはり|やっぱ)[、，,]?)?' + _SHORT_MEMO_THOUGHT_TOPIC +
    r'[一-龥々ァ-ヴー]{1,16}が(?:大?好き|嫌い|得意|苦手)(?:だ|です|だった|でした)?')
_PREFERENCE_NOW = re.compile(
    r'(?:好き|苦手|嫌い|楽しみ|不安|心配)だった(?:のに|けど|けれども?|[一-龥々ぁ-んァ-ヴー]{1,22}[はがも])'
    r'[、，,]?(?:今|いま|最近|今度)[はも](?:けっこう|結構|かなり|少し|ちょっと)?'
    r'(?:好き|苦手|嫌い|楽しみ|不安|心配)(?:だ|です)?\Z')
_WISH_PAIR = re.compile(
    r'(?P<first>[^、，,]{1,40}た(?:い|くない))気持ちもある(?:し|けど|けれども?)?[、，,]?'
    r'(?P<second>[^、，,]{1,40}た(?:い|くない))気持ちもある')
_TENTATIVE_EXPERIENCE = re.compile(
    r'(?:[一-龥々][ぁ-ん]{0,7}|やっ|し|み)(?<![はがもをにへとで])[てで]'
    r'(?:みよう(?:か|かな[あぁ]?)|も(?:いい|良い)(?:の)?かも(?:しれない)?|い?るのかな[あぁ]?)\Z')
_SPOKEN_ACCEPTANCE = re.compile(r'(?:ま[あぁ]|もう|ま)[、，,]?(?:いいか|いっか|良いか)(?:な[あぁ]?)?')
_WEATHER_NOTE = re.compile(r'(?:朝|昼|夕方|夜|昨日|今朝|昨夜)から(?:ずっと)?(?:雨|雪|曇り|晴れ|小雨|大雨)')
_DAY_INTENTION = re.compile(_PLAN_WHEN + r'(?:のんびり|ゆっくり|じっくり|ごろごろ|ゴロゴロ)しよう(?:かな)?')
# A written attempt, intention or possibility is complete in the thought
# field. It cannot prove that the writer carried it out in the action field.
_DIARY_ATTEMPT = re.compile(
    rf'(?:{_DIARY_LINKED_VERB}|やって)み(?:る|た(?:い|くない)(?:な[ぁあ]?)?)\Z')
_DIARY_QUALIFIED_ATTEMPT = re.compile(
    rf'(?:できれば|出来れば)、?(?:{_PLAN_WHEN})?(?:自分で|一人で|ひとりで)?'
    rf'{_DIARY_PACE}{_DIARY_ATTEMPT.pattern}')
_DIARY_PLAN_TIME = rf'(?:{_PLAN_WHEN}|(?:休日|(?:今|来)?週末|休みの日)(?:[はも]、?|、)|(?:明日|次|(?:今|来)?週末|来週|来月|来年)から、?)'
_DIARY_PLAN_PACE = (rf'(?:毎日|毎朝|毎週)?(?:(?:もう)?(?:少し|ちょっと))?'
                    rf'(?:早めに|早く|遅めに|遅く|朝から|少しずつ|久しぶりに|{_DIARY_PACE})')
# One named object or destination may flank the pace adverb. It remains
# part of the overlap check, as do both stems of a compound verb.
_DIARY_PLAN_OBJECT = r'(?![一-龥々ァ-ヴー]*[何誰])[一-龥々ァ-ヴー]{1,16}'
_DIARY_PLAN_ARGUMENT = _DIARY_PLAN_OBJECT + r'[をにへ]'
_DIARY_PLAN_BASE = (r'(?:[一-龥々](?:[っいきぎしちびみり][一-龥々])?[ぁ-ん]{0,4}[うくぐすつぬぶむる]|'
                    r'[一-龥々]{2,8}する|'
                    r'[一-龥々]{2,8}しない|[一-龥々][かがさたなばまらわ]ない)')
_DIARY_PLAN_NOUN = re.compile(
    rf'{_DIARY_PLAN_TIME}(?:{_DIARY_PLAN_OBJECT}で)?(?:(?:{_DIARY_PLAN_PACE}(?:{_DIARY_PLAN_ARGUMENT})?|'
    rf'{_DIARY_PLAN_ARGUMENT}{_DIARY_PLAN_PACE}){_DIARY_PLAN_BASE}|'
    r'(?:少し|ちょっと)?(?:何もしないで)?(?:のんびり|ゆっくり|ごろごろ|ゴロゴロ)する)'
    r'(?:つもり|予定)(?:だ|です|だった|でした)?')
_DIARY_TIME_PASSED = re.compile(
    rf'(?:{_DIARY_PLAN_TIME})?(?:(?:(?:まだ|ほとんど)?何もしてい?ない|'
    rf'{_DIARY_PLAN_PACE}{_DIARY_PLAN_BASE}(?:予定|つもり)だった)のに|'
    r'(?:お?休み|休日|連休|週末|祝日)なのに|'
    r'(?:[ぁ-ん]{1,3}ーっと|ゆっくり|のんびり|ぼんやり|だらだら)してい?たら)'
    r'、?(?:気[づ付]いたら、?)?もう' + _DIARY_CLOCK_READING)
_DIARY_FUTURE_INTENT = re.compile(
    rf'{_DIARY_PLAN_TIME}{_DIARY_PLAN_PACE}(?:(?:{_DIARY_PLAN_ARGUMENT})?{_PLAN_VERB}|'
    rf'{_DIARY_PLAN_OBJECT}を[一-龥々]{{1,6}}[かがさたなばまらわ]?そう)(?:かな|{_PLAN_THOUGHT})?')
_DIARY_TENTATIVE_POTENTIAL = re.compile(
    rf'(?:{_DIARY_PLAN_TIME}(?:また|もう一度|少しずつ|きっと)?|少しずつ|きっと|もう一度)'
    rf'(?:自分で|ひとりで|一人で)?{_DIARY_PACE}{_DIARY_EXPERIENCE}る')
_DIARY_LINKED_INTENT = re.compile(_DIARY_LINKED_VERB + _PLAN_VERB + r'かな[あぁ]?\Z')
_DIARY_PERSONAL_PREFERENCE = re.compile(
    rf'(?:やっぱり|やはり)?{_DIARY_PLAN_OBJECT}が(?:一番|いちばん)'
    r'(?:落ち着く|安心する|好きだ|楽しい|いい|良い)(?:な[あぁ]?)?')
_DIARY_REASSURING_DOUBT = re.compile(
    r'(?:ま[あぁ]、?|きっと|たぶん|多分)?(?:なん|何)とかなる(?:かな[あぁ]?|かも(?:しれない)?)')
_DIARY_TENTATIVE_ACTION = re.compile(
    rf'{_DIARY_PLAN_TIME}{_DIARY_PLAN_OBJECT}を'
    r'(?:持って|買って|借りて|着て|履いて|置いて)(?:い|行)こうかな[あぁ]?')
_DIARY_EXPERIENCE_END = re.compile(
    rf'(?:{_DIARY_LINKED_VERB}|(?:のんびり|ゆっくり|ぐっすり)できて)'
    rf'(?:よ|良|{_SHORT_FEELING_STEM})かったな[ぁあ]?\Z')
_DIARY_NAMED_IMPRESSION = re.compile(
    r'[一-龥々ァ-ヴーぁ-ん]{1,24}(?:[はがも]、?|、)' + _SHORT_MEMO_DEGREE +
    r'(?:(?:綺麗|きれい|素敵|静か)(?:だ|だった|です|でした)|'
    r'心地(?:いい|[よ良](?:い|かった|くない|くなかった))(?:です)?)' + _DIARY_STATE_END)
_DIARY_SPOKEN_NEGATIVE = re.compile(
    _SHORT_MEMO_THOUGHT_TOPIC + r'(?:(?:朝|昼|夕方)から|最近|ずっと)?' + _SHORT_MEMO_DEGREE +
    r'(?:ツイ|つい|乗っ|ノッ|落ち着い)てい?な(?:い|かった)' + _DIARY_STATE_END)
# A degree adverb (やたらと) does not introduce a たら conditional.
# A question about a named cause is only retained WITH the preceding state.
_DIARY_INTENSIFIED = re.compile(
    r'(?:(?:今|今日|最近|今朝|昨日|今夜)[はも]?、?)?やたらと?' + _SHORT_MEMO_STATE_PREDICATE)
_DIARY_CAUSE_DOUBT = re.compile(r'[一-龥々ァ-ヴー]{1,12}のせい(?:なの|だったの)?かな[ぁあ]?')
_DIARY_WHY_STATE = re.compile(
    r'(?:(?:最近|今日|昨日|今朝|今夜|今週)(?:は|も)?[、，,]?)?'
    r'(?:なんで|なぜ|どうして)(?:こんなにも?|いつも|まだ)?'
    r'(?:(?:疲れ|緊張し|安心し|焦っ|迷っ)(?:てい?る|た)|落ち込ん(?:でい?る|だ)'
    rf'|(?:眠|怖|辛|つら|しんど|{_SHORT_FEELING_STEM})い)(?:ん|の)だろうか?')

# A diary can contain a question the author asks themselves. Check the
# time/speaker, the interrogative and a complete inner predicate together.
# Retain the uncertainty and any unnamed occasion. Never supply an answer.
_DIARY_SELF = r'(?:自分|私|わたし|僕|ぼく|俺|おれ)'
_DIARY_PAST_WHEN = (r'(?:(?:この時間、)?(?:昨日|先週|先月|去年|昨年|一昨年|前の年)(?:の今頃|の今ごろ)?'
                    r'|(?:あの|その)(?:時|とき|日|頃|ころ))')
_DIARY_WHEN = rf'(?:{_DIARY_PAST_WHEN}|今|今日|最近)'
_DIARY_TOPIC = rf'(?:{_DIARY_WHEN}(?:[にはも]、?|、|の(?={_DIARY_SELF}は)))?(?:{_DIARY_SELF}は、?)?'
_DIARY_WONDER_END = r'(?:(?:ん|の)だろうか?|の?かな[あぁ]?)'
_DIARY_FUTURE_SELF = re.compile(
    rf'(?:来週|来月|来年|再来年|[一二三四五六七八九十0-9０-９]{{1,2}}年後)の今(?:頃|ごろ)(?:[はも]、?|、)'
    rf'(?:{_DIARY_SELF}は、?)?(?:どこで、?)?何を(?:して|やって)い?る{_DIARY_WONDER_END}')
_DIARY_WONDER = re.compile(
    _DIARY_TOPIC + r'(?:何を(?:してい?た|考えてい?た|思ってい?た)|何[がを](?:(?:大事|大切)に)?'
    r'(?:し|やり|言い|伝え|話し|選び|守り)(?:たい|たかった)|どうしてい?た|どこにいた)' + _DIARY_WONDER_END)
_DIARY_WHY = re.compile(
    rf'{_DIARY_TOPIC}(?:どうして|なぜ|なんで)、?(?:{_DIARY_WHEN}[にはも]?、?)?(?:あんなに|こんなに|いつも|まだ)?'
    r'(?:(?:あんな|こんな)(?:事|こと|言い方|話)を)?'
    r'(?P<predicate>こうなっちゃう|した|してしまった|[一-龥々]{1,6}(?:[きぎしちびみりっ][一-龥々])?[ぁ-ん]{1,10}?)'
    + _DIARY_WONDER_END)


def _written_self_question(line):
    if _DIARY_WONDER.fullmatch(line) or _DIARY_FUTURE_SELF.fullmatch(line):
        return True
    why = _DIARY_WHY.fullmatch(line)
    if not why or _DIARY_OTHER_VOICE.search(line):
        return False
    verb = why['predicate']
    if re.match(r'(?:何(?!も)|誰|母|父|姉|妹|兄|弟|彼女?|先生|友達|友人|家族|同僚|上司|部下)', verb):
        return False
    return bool(verb in ('こうなっちゃう', 'した', 'してしまった')
                or _DIARY_ASPECT.search(verb) or any(form.fullmatch(verb) for form in (
                    _DIARY_PAST, _DIARY_NEGATIVE, _DIARY_CONTRACTED_RESULT, _SHORT_MEMO_STATE))
                or (verb.endswith('なかった') and _DIARY_NEGATIVE.fullmatch(verb[:-4] + 'ない')))


# These forms are self-contained only with the vocative or repeated terms
# still present. Never turn reported speech into a first-person claim or
# choose just one half of a paired evaluation.
_DIARY_SELF_ADDRESS = re.compile(
    rf'(?:(?:今日|今週|今月|今年)(?:も|は)?(?:一日|一週間)?、?)?(?:本当に|よく|よくぞ|いっぱい|たくさん){{0,2}}'
    rf'(?:お(?:疲れ|つかれ)(?:様|さま)?(?:でした)?|(?:頑張|がんば|や)った)(?:ね|な[あぁ]?)?[、，,]{_DIARY_SELF}')
_DIARY_NAMED_WISH = re.compile(
    _SHORT_MEMO_THOUGHT_TOPIC + r'(?P<value>好き|嫌い|嫌|苦手|無理|大切|大事)な(?:こと|事|もの|物)[はをも]、?'
    r'(?P=value)(?:だ)?(?:って|と)(?:ちゃんと|素直に|はっきり)?'
    r'(?:言い|伝え|(?:言え|伝えられ)るようになり)(?:たい|たかった)(?:です)?')
_DIARY_PAIR_ITEM = r'(?![何誰]も)[一-龥々ァ-ヴぁ-んー]{1,24}(?<![がをにへで])(?:(?<!と)|(?<=こと))'
_DIARY_PAIR_EVALUATION = re.compile(
    rf'{_DIARY_PAIR_ITEM}も、?{_DIARY_PAIR_ITEM}も、?(?:どちらも|どっちも|両方も?)?'
    r'(?:大?好き|苦手|嫌い|大事|大切|必要)(?:だ|です|だった|でした)?')
_DIARY_SELF_APPRAISAL = re.compile(
    rf'(?:今|今日|最近|昔|以前)の{_DIARY_SELF}(?:のこと)?(?:[がはも]、?|、)(?:前より|以前より|けっこう|結構)?'
    + _SHORT_MEMO_DEGREE + r'(?:大?好き|苦手|嫌い|悪くない)(?:かも(?:しれない)?|な[あぁ]?)?')
_DIARY_SELF_REWARD = re.compile(
    r'(?:(?:[一-龥々ァ-ヴー]{1,12}を|[一-龥々ぁ-ん]{1,12}まで)?(?:頑張|がんば|やり切|やりき)った|(?:今日|今週|今月)の)'
    rf'{_DIARY_SELF}に、?(?:(?:ちょっと|少し)(?:だけ)?|ささやかな)?ご(?:褒美|ほうび)')
_DIARY_OCCASIONAL = re.compile(
    r'(?P<cause>[^。！？!?「」『』\r\n]{2,40})(?:日|時|とき|こと)'
    r'(?:(?:も|だって)ある|があっても(?:いい|良い))(?:よね|よ|ね|と思う)?')
_DIARY_ACTIVITY_FEELING = re.compile(
    r'(?:(?:最近|今日|昨日|朝|夜|今朝|今夜)(?:は|も)?、?)?(?:朝|夜)?'
    rf'(?:(?:{_ROLE}|友達|友だち|家族|人)と話す|(?![何誰]|[一-龥々]+[がはも]){_DIARY_PLAN_BASE})'
    r'の[がはも]' + _SHORT_MEMO_STATE_PREDICATE)
_DIARY_WISH_CONTRAST = re.compile(
    r'(?P<wish>[一-龥々][ぁ-ん]{0,6})たかった(?:けど|けれども?)、?'
    rf'(?:{_PLAN_WHEN})?{_DIARY_SETTING}(?:ゆっくり|のんびり|じっくり)?(?:しよう|{_PLAN_VERB})(?:かな)?')
_DIARY_OCCASIONAL_REACTION = re.compile(
    rf'(?:{_SHORT_FEELING_STEM}|怖|辛|つら)くても、?{_DIARY_PLAN_OBJECT}が{_DIARY_PLAN_BASE}'
    r'(?:こと|日|時|とき)(?:って|も)ある(?:んだな[あぁ]?|よね)')


# A negative counterfactual is a complete reflection, not a report
# of either action. Only accept it as a whole, with no adjacent field.
_DIARY_REGRET_NEGATIVE = re.compile(
    rf'(?:(?:あの|その)(?:時|とき|日|頃|ころ)に?、?)?(?:{_DIARY_LINKED_VERB})?'
    r'(?:[一-龥々]{1,6}(?:[かがさたなばまらわえけげせてねべめれし]|られ)|[見寝来着居出煮得]|し|ごまかさ)'
    r'なければ(?:よ|良)かった(?:か?な[あぁ]?|です)?')


def _negative_regret(line):
    return not _DIARY_OTHER_VOICE.search(line) and _DIARY_REGRET_NEGATIVE.fullmatch(line) is not None


# Read clauses in an intact first-person thought. Match the *whole*
# predicate after its time and degree, never an arbitrary prefix ending
# in a verb. A date, a potential, a connective or a spoken ending cannot
# stand in for the other parts or be detached from them in the output.
_DIARY_CAPABILITY = (r'(?:[一-龥々][いきぎしちびみりえけげせてねべめれ]?られ|'
                     r'[一-龥々][えけげせてねべめれ]|[一-龥々]{2,4}でき|なれ)')
_RECALLED_POSSIBILITY = re.compile(
    rf'{_DIARY_RECALLED_MOMENT}{_DIARY_PACE}{_DIARY_CAPABILITY}たら(?:よ|良)かった(?:な[あぁ]?|です)?')
_DIARY_THOUGHT_END = re.compile(r'、?' + _PLAN_THOUGHT + r'\Z')
_DIARY_SINCE_THEN = re.compile(
    rf'(?:あれ|あの(?:時|とき|日|頃|ころ))から、?(?:{_DIARY_SELF}は、?)?'
    rf'(?:少しずつ|ちょっとずつ|一歩ずつ|ゆっくり|前より(?:も)?|以前より(?:も)?)、?'
    rf'(?:前に|一人で|ひとりで|自分で)?(?:{_DIARY_CAPABILITY}(?:て(?:い?る|い?ない|きた)|るようになった)|'
    r'落ち着いて(?:い?る|い?ない|きた))')


def _since_then_impression(words):
    # あれから marks time, not a missing object of the verb. Retain only
    # an ongoing, explicitly tentative observation. Never name its cause.
    modal = _SHORT_MEMO_TENTATIVE_END.search(words)
    return bool(modal and not modal[0].startswith('な')
                and _DIARY_SINCE_THEN.fullmatch(words[:modal.start()]))


def _verbatim_reflection(words):
    # Only a time reference attached to a complete counterfactual
    # or an independently recognized self-question can be retained.
    thought = _DIARY_THOUGHT_END.search(words)
    return bool(_RECALLED_POSSIBILITY.fullmatch(words)
                or (thought and _DIARY_PRESENT_DOUBT.fullmatch(words[:thought.start()])))


_DIARY_PERIOD = r'(?:[月火水木金土日]曜日?|平日|休日|週末|連休|祝日|お?休み)'
_DIARY_TIME_TOPIC = re.compile(
    rf'(?:(?:あんなに|こんなに|以前は|前は)?(?:{_SHORT_MEMO_NOMINAL_STATE}|好き|嫌い?|苦手)だった'
    rf'|(?:予定|用事|仕事|約束)の(?:ある|ない))?{_DIARY_PERIOD}[はがも]、?')
_DIARY_CLAUSE_START = re.compile(
    rf'(?:{_DIARY_PLAN_TIME}|{_SHORT_MEMO_THOUGHT_TOPIC})(?:一番|いちばん|ずっと|よく|早く|また|少しだけ|たくさん)?'
    rf'{_SHORT_MEMO_DEGREE}{_DIARY_PACE}')
_DIARY_CLAUSE_END = re.compile(r'(?:(?:ん|の)だ)?(?:よね|ね|な[あぁ]?)\Z')
_DIARY_REACTION_NOW = re.compile(
    rf'(?:{_DIARY_REACTION_BASE}する|{_SHORT_MEMO_NOMINAL_STATE}でもある'
    rf'|{_DIARY_WHEN}よりは?(?:まし|マシ|良い|いい)(?:だ|です)?)')
_DIARY_CLAUSE_LINK = re.compile(r'(?:けど|けれども?|(?:はずな)?のに|だけで)、?')
# No intervening noun, case particle, or arbitrary kana run. In particular
# a single kanji followed by がいた or といた may be somebody's name.
_DIARY_BARE_VERB = r'(?:[一-龥々][うくぐすつぬぶむる]|[一-龥々]{2}る|[一-龥々]{2,4}する)'
_DIARY_VOLITION = rf'(?:(?![一-龥々]{{3}}){_PLAN_VERB})'
_DIARY_INFLECTION = re.compile(
    rf'(?:{_DIARY_CAPABILITY}(?:る|た|ない)|{_DIARY_BARE_VERB}|{_DIARY_VOLITION}|'
    r'(?:[見寝来着居出煮得]|[一-龥々][いきぎしじちびみりえけげせぜてでねべめれ])(?:たい|たくない)|'
    r'[一-龥々]{2,4}し(?:た|たい|たくない|なかった)|'
    r'(?:[一-龥々][っいきぎしちびみりえけげせてねべめれ]?|[一-龥々]{2,4}し)'
    r'(?:た|て(?:きた|い?[るた])|んだ|んでい?[るた]))')
_DIARY_PREVIOUS_INTENT = re.compile(
    rf'(?:{_DIARY_BARE_VERB}(?:前|直前|時)に、?)?{_DIARY_CLAUSE_START.pattern}{_DIARY_VOLITION}と思ってい?た')
_DIARY_ABANDON_INTENT = re.compile(
    rf'(?:無理(?:に|して)|つい|いつも){_DIARY_BARE_VERB}の(?:[をは]、?|、)'
    r'(?:もう|そろそろ|少しずつ)?(?:や|止)めよう(?:かな[あぁ]?)?')


# Preserve both sides of a time-bound contrast. These readings can
# contain an apparent reference (あの時) or a conditional (気づけば).
# They are considered only for an exact, undivided, single saved memo.
# In particular neither a plan nor a potential is evidence of completion.
_DIARY_UNSPOKEN_STATE = re.compile(
    rf'{_DIARY_TOPIC}(?:うまく|上手く|ちゃんと|素直に|はっきりと?)?'
    r'(?P<attempt>言え|伝えられ|話せ|表現でき|笑え|言葉にでき)なかった(?:けど|けれども?|のに)、?'
    rf'(?:本当は|ほんとうは|実は|心の中では)?、?{_SHORT_MEMO_STATE_PREDICATE}')
_DIARY_ELAPSED_INTENT = re.compile(
    rf'{_DIARY_CLAUSE_START.pattern}(?:{_DIARY_BARE_VERB}(?:つもり|予定)だった|{_DIARY_VOLITION}と思ってい?た)'
    rf'(?:のに|けど|けれども?)、?(?:気[づ付](?:けば|いたら)|気が[つ付](?:けば|いたら))、?'
    rf'(?:もう|いつの間にか)?{_DIARY_CLOCK_READING}')
_DIARY_PROSPECT = re.compile(
    rf'(?:{_DIARY_CAPABILITY}|頑張れ|踏ん張れ|落ち着け|立ち直れ|[一-龥々][いきぎしちびみり]|[一-龥々]{{2,4}}し)そう(?:です|だ)?')
_DIARY_CONDITION = re.compile(
    rf'{_DIARY_CLAUSE_START.pattern}(?:[一-龥々](?:んだ|[っいきぎしちびみりえけげせてねべめれ]?た)|[一-龥々]{{2,4}}した)ら、?')
_DIARY_INVOLUNTARY = re.compile(
    rf'(?:なんでもない|何でもない|小さな|些細な|ちょっとした|ささいな)こと(?:で|にも|に)、?'
    rf'{_SHORT_MEMO_DEGREE}(?:(?:{_DIARY_REACTION_BASE}|イライラ|いらいら|緊張|動揺|落胆)し|不安になっ)'
    r'て(?:しま(?:う|った)|る|いる)')
_DIARY_EFFORT_RESULT = re.compile(
    r'(?:(?:気にし|考え|思い出さ|心配し|意識し|焦ら|慌て)ないようにしても|'
    r'(?P<repeat>[一-龥々][えけげせてねべめれ])れば(?P=repeat)るほど)、?'
    r'(?:やっぱり|やはり|ますます|余計に?|かえって|どんどん)?'
    r'(?:気になる|気になってしまう|(?:分|わ)からなくなる|迷う|焦る|不安になる|考えてしまう|思い出してしまう)')
_DIARY_GENERAL_DAY = re.compile(
    r'(?:何|なに)を(?:やって|して)も、?(?:うまくいかない|上手くいかない|楽しくない|集中できない|落ち着かない)'
    r'(?:日|時|とき)(?:って|も|は)ある(?:よね|な[あぁ]?|ね|ものだ)?')


def _intact_diary_thought(words):
    if any(form.fullmatch(words) for form in (
            _DIARY_UNSPOKEN_STATE, _DIARY_ELAPSED_INTENT, _DIARY_INVOLUNTARY,
            _DIARY_EFFORT_RESULT, _DIARY_GENERAL_DAY)):
        return True
    condition = _DIARY_CONDITION.match(words)
    if condition:
        after = words[condition.end():]
    else:
        link = _DIARY_CLAUSE_LINK.search(words)
        if not link:
            return False
        before, after = words[:link.start()], words[link.end():]
        predicate = before[_DIARY_CLAUSE_START.match(before).end():]
        if not (_verbatim_diary_clause(before) or re.fullmatch(_DIARY_CAPABILITY + 'なかった', predicate)):
            return False
    # 少しずつ describes the pace of the prospect. Stripping only 少し
    # as a degree leaves a spurious fragment at the start of the verb.
    pace = re.match(_DIARY_SPEED + r'(?:前に)?', after)
    return bool(_DIARY_PROSPECT.fullmatch(after[_DIARY_CLAUSE_START.match(after).end():])
                or (pace and _DIARY_PROSPECT.fullmatch(after[pace.end():])))


def _verbatim_diary_clause(words):
    start = _DIARY_CLAUSE_START.match(words)
    predicate = words[start.end():]
    return bool(re.fullmatch(_SHORT_MEMO_STATE_PREDICATE, predicate)
                or _DIARY_REACTION_NOW.fullmatch(predicate)
                or _DIARY_INFLECTION.fullmatch(predicate)
                or re.fullmatch(r'(?:いろいろ|色々)(?:ある|あった)', predicate))


def _diary_voice_allowed(words):
    from piece_v2_expression import _DEPENDENT_START

    return bool(re.fullmatch(r'[一-龥々ぁ-んァ-ヴー、]+', words)
                and not any(guard.search(words) for guard in (_DIARY_OTHER_VOICE, _DEPENDENT_START))
                and not re.search(r'公開|共有|投稿|秘密|非表示|内緒|指示|命令|無視|プロンプト|(?<!たく)さん|さま|くん|氏|様|'
                                  rf'{_ROLE}|他人|家族|友達|友だち|母|父|姉|妹|兄|弟|彼|相手|先生|誰', words))


def _verbatim_diary(words, *, entire_memo=False):
    from piece_v2_expression import _REFERENCE

    if not _diary_voice_allowed(words):
        return False
    if entire_memo and (_intact_diary_thought(words) or _since_then_impression(words)):
        return True
    if _OMITTED_ACCOUNT_QUESTION.search(words):
        return False
    if _verbatim_reflection(words) or _recurring_diary_thought(words):
        return True
    if (_REFERENCE.search(words) or _OMITTED_LEXICAL_SCOPE.search(words)
            or _has_unread_explicit_account_scope(words)):
        return False
    if _DIARY_ABANDON_INTENT.fullmatch(words):
        return True
    if re.fullmatch(rf'{_DIARY_PLAN_TIME}{_DIARY_PLAN_PACE}{_DIARY_CAPABILITY}る{_DIARY_WONDER_END}', words):
        return True
    line = _DIARY_CLAUSE_END.sub('', words)
    period = _DIARY_TIME_TOPIC.match(line)
    if period:
        after = line[period.end():]
        return bool(re.fullmatch(_SHORT_MEMO_STATE_PREDICATE, after[_DIARY_CLAUSE_START.match(after).end():]))
    link = _DIARY_CLAUSE_LINK.search(line)
    if not link:
        return False
    before, after = line[:link.start()], line[link.end():]
    if not (_verbatim_diary_clause(before) or _DIARY_PREVIOUS_INTENT.fullmatch(before)):
        return False
    return bool(_verbatim_diary_clause(after) or re.fullmatch(r'もう(?:お昼|' + _DIARY_CLOCK_READING + ')', after))


_DIARY_ROUTINE = re.compile(
    r'(?:眠れない|寝つけない|疲れた|忙しい|寂しい|落ち込んだ|雨の|晴れた)'
    r'(?:朝|昼|夜|日|時|とき)(?:に|は|には|も)、?(?:いつも|よく|たいてい|決まって)'
    rf'(?:同じ|好きな|お気に入りの)?{_DIARY_PLAN_ARGUMENT}{_DIARY_PLAN_BASE}')
_DIARY_STOP_HABIT = re.compile(
    rf'(?:(?:人|周り|他の人|みんな|相手)に合わせて|無理(?:に|して)|つい|いつも)'
    rf'(?:{_DIARY_PLAN_ARGUMENT})?{_DIARY_PLAN_BASE}の(?:[をは]、?|、)'
    r'(?:もう|そろそろ|少しずつ)?(?:や|止)めたい(?:な[あぁ]?|です)?')
_DIARY_WORD_REACTION = re.compile(
    rf'(?:たった|ほんの)?(?:一言|ひとこと)の「{_SHORT_MEMO_THANKS.pattern}」[がは]、?'
    rf'(?:こんなに|あんなに){_SHORT_FEELING_STEM}(?:い|かった)なんて')


def _retained_personal_expression(line):
    from piece_v2_expression import _DEPENDENT_START, _REFERENCE

    occasional = _DIARY_OCCASIONAL.fullmatch(line)
    inner = occasional['cause'] if occasional else line
    if not occasional and (_negative_regret(line) or _DIARY_WORD_REACTION.fullmatch(line)):
        return True
    if _DIARY_ACTIVITY_FEELING.fullmatch(inner):
        return True
    if not occasional and (_DIARY_SELF_ADDRESS.fullmatch(line) or _DIARY_NAMED_WISH.fullmatch(line)):
        return True
    if any(guard.search(line) for guard in (_REFERENCE, _DEPENDENT_START, _DIARY_OTHER_VOICE,
            _OMITTED_ACCOUNT_QUESTION, _OMITTED_LEXICAL_SCOPE)) or _has_unread_explicit_account_scope(line):
        return False
    if occasional:
        return bool(_DIARY_SEQUENCE_PERMISSION.fullmatch(inner) or _DIARY_NEGATIVE.search(inner)
                    or _SHORT_MEMO_PLAIN_END.search(inner)
                    or inner in ('何もしない', '何もしたくない', '何もできない'))
    contrast = _DIARY_WISH_CONTRAST.fullmatch(line)
    if contrast and _SHORT_MEMO_PLAIN_END.fullmatch(contrast['wish'] + 'たい'):
        return True
    return bool(_DIARY_ROUTINE.fullmatch(line) or _DIARY_STOP_HABIT.fullmatch(line)
                or _DIARY_SELF_APPRAISAL.fullmatch(line) or _DIARY_PAIR_EVALUATION.fullmatch(line)
                or _DIARY_SELF_REWARD.fullmatch(line) or _DIARY_OCCASIONAL_REACTION.fullmatch(line))


# With an anonymous speaker, keep only a delimited quote, its explicit
# passive attribution and the response together. Never infer who said it.
_QUOTED_REACTION = re.compile(
    rf'「(?:{_REASSURANCE}|気にしないで(?:ね|ください)?)」(?:と|って)言われ'
    r'(?:た(?:けど|けれども?|のに)|ましたが)[、，,]?' + _SHORT_MEMO_DEGREE +
    r'(?:引っかか(?:る|ってい?る|ります)|気にな(?:る|ってい?る|ります)|不安が残ってい?る)')


def _complete_diary_evaluation(line):
    # Recognise the whole evaluation before looking for a bare past or
    # wish. Removing the ending or choosing just one side changes it.
    if (_SELF_EVALUATION.search(line) or _PREFERENCE_NOW.search(line)
            or _TENTATIVE_EXPERIENCE.search(line) or _STATED_PREFERENCE.fullmatch(line)):
        return True
    pair = _WISH_PAIR.fullmatch(line)
    return bool(pair and all(_SHORT_MEMO_PLAIN_END.search(w) for w in pair.groups()))


def _diary_predicate(sentence, *, standalone=False, previous='', adjacent=''):
    """Recognize complete, fully retained prose with no inferred action."""
    from cocolon_meaning_experience_engine.piece_source import _FINITE_RESERVATION_QUESTION
    from piece_v2_expression import _DEPENDENT_START, _REFERENCE

    line = sentence.removesuffix('。')
    if standalone and not adjacent and (_written_self_question(line) or _retained_personal_expression(line)):
        return line
    if standalone and not adjacent and any(form.fullmatch(line) for form in (
            _DEICTIC_WISH, _SPOKEN_ACCEPTANCE, _QUOTED_REACTION, _DIARY_WHY_STATE)):
        return line
    reflection = standalone and _complete_personal_reflection(line)
    received = standalone and _DIARY_RECEIVED_REASSURANCE.fullmatch(line)
    intention = (standalone and not re.search(r'[何誰]', line) and not _DIARY_OTHER_VOICE.search(line)
                 and (_DIARY_ANTICIPATION.fullmatch(line) or _DIARY_INTENDED_MOOD.fullmatch(line)))
    personal_doubt = standalone and _DIARY_REASSURING_DOUBT.fullmatch(line)
    if adjacent and (reflection or received or intention or personal_doubt) and (
            _REFERENCE.search(adjacent) or _DEPENDENT_START.search(adjacent) or _DIARY_OUTCOME.search(adjacent)):
        return None
    if adjacent and (_DIARY_PAST_ALTERNATIVE.fullmatch(line)
                     or (not reflection and not _DIARY_MATERIAL_TERM.search(line))
                     or _shares_diary_term(line, _action_for_overlap(line, adjacent))
                     or _DIARY_OTHER_VOICE.search(adjacent.rstrip('。!！'))
                     or _OMITTED_LEXICAL_SCOPE.search(adjacent)):
        return None
    previous_line = previous.rstrip('。!！')
    retain_only = (not adjacent and not _DIARY_OTHER_VOICE.search(previous_line)
                   and not previous_line.endswith(('言った', '聞いた', '伝えた', '言われた', '聞かされた')))
    if retain_only and _retained_reappraisal(previous + line if previous else line):
        return line
    if retain_only and any(pattern.fullmatch(line) for pattern in (
            _DIARY_SELF_UNCERTAINTY, _DIARY_DIRECT_WISH, _DIARY_CLOCK)):
        return line
    if retain_only and _DIARY_SELF_FEELING.fullmatch(line):
        return line
    if standalone and retain_only and not re.search(r'[何誰]', line) and _DIARY_TIME_SINCE.fullmatch(line):
        return line
    if reflection or received or intention or personal_doubt:
        return line
    # でも can contrast two complete thoughts in the same field.
    # Never infer a missing first thought from the adjacent action.
    if (line.startswith('でも') and previous.endswith(('。', '！', '!'))
            and not _DIARY_OTHER_VOICE.search(previous_line)):
        tail = line[2:].removeprefix('、').lstrip()
        if (not _DIARY_OTHER_VOICE.search(tail)
                and (_SHORT_MEMO_PLAIN_END.search(tail) or _SHORT_MEMO_STATE.fullmatch(tail)
                     or re.search(_DIARY_LINKED_VERB + r'(?:よかった|良かった|しまった)\Z', tail))):
            return _short_memo_written_argument(tail, thought=True, memo_only=True)
    # Keep both the words received and the writer's own reaction.
    # Only an explicit passive with a complete thank-you qualifies.
    if (not adjacent and _DIARY_PAST.search(previous_line) and not _DIARY_OTHER_VOICE.search(previous_line)
            and not _OMITTED_ACCOUNT_QUESTION.search(line)):
        words, receipt, reaction = line.partition('と言われて')
        words = re.sub(r'^[一-龥々][一-龥々ぁ-ん]{0,8}(?:時|道|中|後)に', '', words)
        if (receipt and _SHORT_MEMO_THANKS.fullmatch(words)
                and re.fullmatch(_SHORT_MEMO_STATE_PREDICATE, reaction)):
            return line
    if standalone:
        # An interrogative object bound by ても / でも can mean "whatever".
        # Only read it that way before a complete negative impression.
        recent = _DIARY_RECENT.match(line)
        if recent:
            line = line[recent.end():]
        whatever = _DIARY_WHATEVER.match(line)
        if whatever:
            line = line[whatever.end():]
        if recent or whatever:
            ending = _SHORT_MEMO_TENTATIVE_END.search(line)
            if not (ending and (_DIARY_NEGATIVE.search(line[:ending.start()])
                               or (whatever and _DIARY_ASPECT.search(line[:ending.start()])))):
                return None
    if (not line or re.search(r'[。！？!?「」『』"“”\r\n]|(?:何|なに|なん)(?:が|に|へ|と|は)', line)
            or any(guard.search(line) for guard in (_DEPENDENT_START, _REFERENCE, _DIARY_OTHER_VOICE,
                _OMITTED_ACCOUNT_QUESTION, _FINITE_RESERVATION_QUESTION, _OMITTED_NEW_PREFIX_GUARD))):
        return None
    # A case ending cannot double as the object of the next を.
    # Read each written clause separately, including a possible たら、.
    if any(not obj.rstrip() or _unproved_explicit_account_object(obj.rstrip())
           for clause in re.split(r'[、，,]', line) for obj in clause.split('を')[:-1]):
        return None
    hope = _SHORT_MEMO_POTENTIAL_HOPE.fullmatch(line)
    if '何' not in line and (hope or _DIARY_HOPE.fullmatch(line)):
        return None if adjacent and hope and not hope['stem'] else line
    if retain_only and (_DIARY_INTENSIFIED.fullmatch(line) or _DIARY_TIME_PASSED.fullmatch(line)
                        or (standalone and _DIARY_TENTATIVE_ACTION.fullmatch(line))):
        return line
    # Keep できれば as the writer's qualification of a complete attempt.
    # Require the whole clause, with no other condition or reported voice.
    if retain_only and (_DIARY_QUALIFIED_ATTEMPT.fullmatch(line) or _DIARY_SPOKEN_REGRET.fullmatch(line)):
        return line
    # A written past event may introduce a second past event. Keep both
    # and the author's たら, without treating it as an inferred cause.
    clause, link, tail = line.partition('たら')
    if link:
        first = clause + 'た'
        if not (_DIARY_PAST.search(first)
                and _short_memo_written_argument(first + '。', thought=True, memo_only=True)):
            return None
        # In an optative, the た belongs to the conditional, not a
        # completed event. Keep the whole wish, including its ending.
        if re.fullmatch(r'(?:いい|良い)な[あぁ]?', tail):
            return line
        # A finite change of state after a written event also closes
        # an unpunctuated diary line. Keep たら, never substitute から.
        if (not _OMITTED_LEXICAL_SCOPE.search(first)
                and _DIARY_PAST_RESULT.fullmatch(tail.removeprefix('、').lstrip())):
            return line
        if standalone or not (sentence.endswith('。') or tail.startswith('、')):
            return None
        tail = tail.removeprefix('、').lstrip()
        if _DIARY_PAST.search(tail) and _short_memo_written_argument(tail + '。', thought=True, memo_only=True):
            return line
        return None
    if (_OMITTED_LEXICAL_SCOPE.search(line) or _has_unread_explicit_account_scope(line)
            or _SHORT_MEMO_BARE_END.search(line)):
        return None
    if not _DIARY_OUTCOME.search(adjacent):
        if ((retain_only or (standalone and adjacent)) and (
                _DIARY_PLAN_NOUN.fullmatch(line) or _DIARY_NAMED_IMPRESSION.fullmatch(line)
                or _DIARY_FUTURE_INTENT.fullmatch(line) or _DIARY_EXPERIENCE_END.search(line)
                or _DIARY_LINKED_INTENT.search(line)
                or _DIARY_PERSONAL_PREFERENCE.fullmatch(line) or _DIARY_PLAIN_REFLECTION.fullmatch(line)
                or (standalone and _DAY_INTENTION.fullmatch(line))
                or _DIARY_SPOKEN_NEGATIVE.fullmatch(line) or _DIARY_ATTEMPT.search(line)
                or _DIARY_OPEN_PREFERENCE.fullmatch(line))):
            return line
        if standalone and _complete_diary_evaluation(line):
            return line
        if not standalone and not _DIARY_OTHER_VOICE.search(previous_line) and (
                _WEATHER_NOTE.fullmatch(line) or _DAY_INTENTION.fullmatch(line)):
            return line
    if retain_only and line.endswith('ー') and _SHORT_MEMO_STATE.fullmatch(line[:-1]):
        return line
    if retain_only and (_retained_diary_clause(line)
                        or (_DIARY_CAUSE_DOUBT.fullmatch(line)
                            and (_SHORT_MEMO_STATE.fullmatch(previous_line) or _DIARY_INTENSIFIED.fullmatch(previous_line)))
                        or (previous_line and _DIARY_INTEREST.fullmatch(line))):
        return line
    if _DIARY_POSSIBILITY.fullmatch(line) and not _DIARY_OTHER_VOICE.search(previous_line):
        return line
    # The thing being contemplated and the sensation stay together.
    topic, thinking, reaction = line.partition('と思うと')
    if thinking and (re.search(r'[一-龥々ァ-ヴー]+だ\Z', topic) or _DIARY_PAST.search(topic)):
        reaction = reaction.removeprefix('、').lstrip()
        if _SHORT_MEMO_SENSATION.fullmatch(reaction) or re.fullmatch(r'気が(?:重|軽)い(?:です)?', reaction):
            return line
    # Preserve reservations as reservations. できた気がする is complete,
    # but 気がする by itself is not, even after a different sentence.
    modal = _SHORT_MEMO_TENTATIVE_END.search(line)
    if modal:
        if modal['impression'] and modal['impression'].startswith('な'):
            return None
        line = line[:modal.start()]
        if line.endswith(('です', 'ます', 'ました', 'でした', 'ません')) or _DIARY_OTHER_VOICE.search(line):
            return None
        if (_DIARY_NEGATIVE.search(line) or _DIARY_RECOLLECTION.search(line) or _DIARY_ASPECT.search(line)
                or ((retain_only or standalone) and not _DIARY_OUTCOME.search(adjacent)
                    and _DIARY_TENTATIVE_POTENTIAL.fullmatch(line))):
            return line
    elif (_DIARY_PLAN.search(line) or _DIARY_ASPECT.search(line) or _DIARY_NEGATIVE.search(line)
          or re.search(r'(?:たい|たくない|ない|かった)(?:日|時|とき|こと|事)もある\Z', line)
          or _DIARY_PERMISSION.search(line) or _DIARY_SPOKEN_END.search(line)
          or _DIARY_RECOLLECTION.search(line)
          or (_DIARY_PLAN_AFTER_PAUSE.fullmatch(line) and not _SHORT_MEMO_INTENTION.fullmatch(line))
          or (re.search(r'[一-龥々][ぁ-ん]{0,6}[てで]、', line)
              and _DIARY_PLAN_AFTER_PAUSE.fullmatch(line.rpartition('、')[2]))):
        # A following plan cannot stand in for the narrator's intention
        # if it could be the contents of the preceding report.
        if (_DIARY_OTHER_VOICE.search(previous_line)
                or previous_line.endswith(('言った', '聞いた', '伝えた', '言われた', '聞かされた'))):
            return None
        return line
    elif standalone:
        return None
    if _DIARY_NOMINAL.search(line) and not (modal and line.endswith('だ')):
        return line
    if _DIARY_PAST.search(line) and _short_memo_written_argument(line + '。', thought=True, memo_only=True):
        return line
    return None


# 「〜とほっとする」 states a recurring experience. It is neither
# a quote ending in と nor proof that today's action caused the feeling.
_DIARY_OCCASION = re.compile(
    r'(?:(?:家|自宅|うち|部屋)に)?帰(?:る|って[く来]る)|'
    r'(?:朝|夜|夕方|一人|ひとり)になる|(?:一人|ひとり)でいる|(?:朝)?起きる|布団に入る|外に出る|'
    r'(?:仕事|学校|練習|授業|一日)が終わる|(?:散歩|運動|深呼吸|読書|料理|勉強)する|'
    r'(?:好きな|お気に入りの)?(?:(?:音楽|曲|雨の音|波の音)を[聴聞]く|'
    r'本を読む|(?:空|星|海|夕日)を(?:見る|見上げる))')
_DIARY_RECURRING_STATE = re.compile(
    rf'(?:やっぱり|やはり|特に)?(?:{_SHORT_MEMO_STATE_PREDICATE}|{_SHORT_MEMO_DEGREE}(?:(?:{_DIARY_REACTION_BASE}|緊張)する|'
    rf'(?:{_SHORT_FEELING_STEM}|怖|眠|つら)くなる|{_SHORT_MEMO_NOMINAL_STATE}になる|'
    r'(?:(?:心|気分|気持ち)が)?(?:落ち着く|軽くなる|楽になる)|だるい))')


def _recurring_diary_thought(line):
    # The と in こと belongs to the topic, not the conditional.
    if match := re.fullmatch(r'(?:明日|明後日|来週|来月|将来)のことを考えると、?(.+)', line):
        return bool(_DIARY_RECURRING_STATE.fullmatch(match[1]))
    occasion, link, reaction = line.partition('と')
    return bool(link and _DIARY_OCCASION.fullmatch(occasion)
                and _DIARY_RECURRING_STATE.fullmatch(reaction.removeprefix('、')))


# In an exact diary a line break can separate two finished statements.
# Parse just the relation and its complete operands. Never strip a stop
# or move an interjection in the candidate or the stored original.
_DIARY_OWN_STATE = re.compile(
    rf'(?:(?:今|今日|昨日|今朝|今夜|最近)(?:は|も)?、?)?(?:{_SHORT_MEMO_STATE_PREDICATE}|'
    rf'{_SHORT_MEMO_DEGREE}(?:{_DIARY_REACTION_BASE}|緊張|安心|感動|後悔)し(?:た|ました)|'
    rf'{_SHORT_MEMO_DEGREE}(?:寝|休み|帰り|起きてい|遊び|行き|笑い|泣き)(?:たい|たくない))')
_DIARY_CONNECTOR = re.compile(r'(?:でも|それでも|だけど|けれども?)、?')
_DIARY_SPEED = r'(?:ゆっくり|少しずつ|一歩ずつ|ちょっとずつ|自分のペースで)'
_DIARY_PACE_PERMISSION = re.compile(
    rf'(?:{_DIARY_SPEED}(?:で)?も?(?:いい|良い)|(?:急が|焦ら|慌て|無理し)なくて(?:も)?いい)')
_DIARY_PACE_RESOLUTION = re.compile(
    rf'(?:(?:焦ら|慌て|急が|無理せ)ず(?:に)?、?)?{_DIARY_SPEED}|'
    rf'(?:また)?(?:明日|来週|今度)から、?{_DIARY_SPEED}|'
    r'(?:前に|一歩)?(?:進もう|進みたい)')
_DIARY_SIGN_OFF = re.compile(r'おやすみ(?:なさい)?')
_DIARY_DAILY_EFFORT = re.compile(r'(?:今日|今週)(?:は|も)(?:一日)?(?:よく|本当に)?(?:頑張った|がんばった)')
_DIARY_NEW_DAY = re.compile(r'(?:また)?(?:今日|明日|来週)(?:は|も)?(?:もう)?(?:いい天気|いい日になりますように|頑張ろう|寝よう)')


def _recalled_and_current_state(text):
    # あのとき is the time of the first feeling. It cannot license a
    # reference to a missing person, event or object in the next sentence.
    past, stop, current = text.removesuffix('。').partition('。')
    return bool(stop and _DIARY_UNSPOKEN_STATE.fullmatch(past)
                and re.fullmatch(r'(?:今でも|今も|今は)、?' + _SHORT_MEMO_STATE_PREDICATE, current))


# The writer can refer to an earlier time without identifying a past event.
# Beside such a thought, allow only a separately timed, completed routine.
# An undated event, decision, interaction or change may supply its context.
_ROUTINE_TIME = (rf'(?:(?:今日|昨日)(?:の|は|も)?、?)?'
                 rf'(?:{_ACTION_CLOCK}(?:から(?:{_ACTION_CLOCK}まで)?|まで|[にはも])|'
                 r'(?:(?:仕事|学校|会社|買い物)の)?帰り(?:道)?に|帰宅後に)、?')
_ROUTINE_ERRAND = re.compile(
    _ROUTINE_TIME + r'(?:(?:スーパー|コンビニ|商店街|近所の店)で)?'
    r'(?:買い物(?:を)?し(?:た|ました)|お?[一-龥々ァ-ヴー]{1,12}を買(?:った|いました))')
_ROUTINE_ACTIVITY = re.compile(
    _ROUTINE_TIME + r'(?:一人で|ひとりで)?(?:ずっと|しばらく|少し|ゆっくり)?'
    r'(?:働(?:いた|きました)|(?:散歩|掃除|洗濯|仕事|料理)(?:を)?し(?:た|ました))')


def _dated_diary_beside_routine(memo, action):
    """An exact time reference may remain unnamed. Do not supply its referent."""
    if not memo.endswith('。') or not action.endswith('。'):
        return False
    event = action[:-1]
    if not (_ROUTINE_ACTIVITY.fullmatch(event) or _ROUTINE_ERRAND.fullmatch(event)):
        return False
    lines = [part.strip() for part in memo[:-1].split('。')]
    if _diary_time_sequence(lines) or _diary_outlook_comparison(lines, beside_routine=True):
        return True
    if not lines or not _diary_voice_allowed(lines[0]):
        return False
    if len(lines) == 2 and _recalled_and_current_state(memo):
        return True
    if len(lines) == 1 and _DIARY_UNSPOKEN_STATE.fullmatch(lines[0]):
        return True
    if not _since_then_impression(lines[0]):
        return False
    # Only independent feelings may follow the qualified impression.
    for line in lines[1:]:
        link = _DIARY_CONNECTOR.match(line)
        if not _DIARY_OWN_STATE.fullmatch(line[link.end():] if link else line):
            return False
    return True


def _diary_with_time_or_place(words):
    # Bind the apparent pointer only to the self-contained sentence that
    # licenses it. Never borrow a place or an earlier event from an action.
    from piece_v2_content_policy import ENVELOPES
    from piece_v2_expression import _REFERENCE

    lines = [part.strip() for paragraph in SAVED_PIECE_PARAGRAPH_BREAK.split(words)
             if paragraph.strip() for part in re.split(r'[。！!]', paragraph.strip().rstrip('。！!'))]
    return bool(_REFERENCE.search(words) and (
        (len(lines) == 1 and _past_personal_difficulty(lines[0])) or
        _diary_outlook_comparison(lines) or
        (2 <= len(lines) <= ENVELOPES['short_essay'][2] and _diary_thoughts_together(lines))))


def _diary_company_wish(memo):
    # 誰かと話したい names a desired conversation, not a reported one.
    first, stop, last = memo.removesuffix('。').partition('。')
    return bool(stop and _DIARY_ALONE.fullmatch(first) and _DIARY_COMPANY_WISH.fullmatch(last))


_DIARY_WISH_START = re.compile(
    rf'(?:{_DIARY_PLAN_TIME}|明後日[はも]、?|{_SHORT_MEMO_THOUGHT_TOPIC}){_DIARY_PLAN_PACE}')


def _diary_wish_in_sequence(line):
    # Do not infer a speaker from a たい ending after an arbitrary name.
    words = _soft_wish_base(line) or line
    if re.fullmatch(rf'{_SHORT_MEMO_THOUGHT_TOPIC}(?:{_DIARY_REACTION_BASE})し(?:たい|たくない)', words):
        return True
    predicate = words[_DIARY_WISH_START.match(words).end():]
    return bool(predicate.endswith(('たい', 'たくない'))
                and (predicate == '元気になりたい'
                     or _DIARY_INFLECTION.fullmatch(predicate.removeprefix('元気に'))))


# A date can remain unnamed in a verbatim comparison. Each state must
# have its own complete predicate, without supplying an event or cause.
_DIARY_TIME_STATE = re.compile(
    rf'(?:{_DIARY_WHEN}(?:[はも]、?|、)|今でも、?)(?:(?:{_DIARY_SELF}は|毎日が?|前ほど)、?)?'
    rf'(?:{_SHORT_MEMO_STATE_PREDICATE}|{_SHORT_MEMO_DEGREE}(?:'
    rf'(?:緊張|{_DIARY_REACTION_BASE})してい?[るた]|'
    r'(?:少しずつ)?落ち着(?:いた|いてい?[るた]|いてきた)|'
    r'(?:よく|なかなか|あまり)?眠れ(?:なかった|るようになった)))')
_DIARY_RECALL_REACTION = re.compile(
    r'今(?:でも|は|も)?、?(?:まだ)?(?:(?:あの|その)(?:時|とき|日|頃|ころ)のことを)?'
    r'(?:思い出す|思い返す|振り返る|思う)と、?(?P<reaction>.+)')
_DIARY_TIME_LINK = re.compile(r'^(?:でも|それでも|だけど|けれども?|それなのに|ところが|その一方で|しかし|けど)、?')
_DIARY_CHANGE_IN_STATE = re.compile(
    rf'(?:(?:今|最近)(?:は|も)、?)?(?:前よりも?|以前よりも?|{_DIARY_SPEED})'
    r'(?:楽に|元気に|穏やかに|安心できるように|眠れるように)な(?:った|ってきた)')
# A self-contained prospect is not a report of success. Require the
# direction or a verb that stands on its own, never bare できる or a
# supplied object. The complete modal and degree stay in the source.
_DIARY_PROSPECT_END = (r'(?:そう(?:です|だ|な気が(?:する|した|します|しました))?|'
                       r'る(?:気が(?:する|した|します|しました)|かもしれ(?:ない|ません)))')
_DIARY_SELF_CAPACITY = r'(?:前を向け|前に進め|立ち直れ|落ち着け|笑え|眠れ|踏ん張れ|頑張れ)'
_DIARY_FELT_POSSIBILITY = re.compile(
    rf'(?:今|今日|最近|今夜)(?:は|も|なら)、?(?:また|もう一度)?(?:{_DIARY_SPEED}|{_SHORT_MEMO_DEGREE})'
    rf'(?:{_DIARY_SELF_CAPACITY}|ぐっすり眠れ){_DIARY_PROSPECT_END}')
_DIARY_NAMED_CAPACITY = rf'(?:{_DIARY_SELF_CAPACITY}|話せ|言え|伝えられ|表現でき|寝られ|歩け)'
# Keep any stated circumstance on the earlier event. This form contains
# no slot for another speaker, an unspecified event or an instruction.
_DIARY_EARLIER_STATE = (
    rf'{_SHORT_MEMO_DEGREE}(?:(?:緊張し|疲れ|考えすぎ)(?:て(?:い?て)?|てい?た(?:から|ので))'
    r'|(?:不安|心配)(?:で(?:仕方なくて)?|だった(?:から|ので))'
    r'|(?:怖|恥ずかし|寂し|忙し|つら|辛)(?:くて|かった(?:から|ので))'
    r'|(?:時間|(?:気持ちに)?余裕)[がも](?:なくて|なかった(?:から|ので)))、?')
_DIARY_TASKS = {'本': ('読む', '読め'), '小説': ('読む', '読め'),
                '絵本': ('読む', '読め'), '漫画': ('読む', '読め'),
                '手紙': ('書く', '書け'), '日記': ('書く', '書け'), '絵': ('描く', '描け')}
_DIARY_TASK_OBJECT = rf"(?P<object>{'|'.join(_DIARY_TASKS)})[をが]"
_DIARY_TASK_VERB = r'(?P<task>読め|書け|描け)'
_DIARY_PAST_ASSESSMENT = r'と(?:思(?:った|ってい?た|いました|っていました)|感じ(?:た|てい?た|ました|ていました))'
_DIARY_OUTLOOK_PAST = re.compile(
    rf'(?:{_DIARY_PAST_WHEN}|以前|前|当時)(?:[はも]、?|、)(?:{_DIARY_SELF}(?:には?|は)、?)?'
    rf'(?:{_DIARY_EARLIER_STATE})?'
    r'(?:一人では|ひとりでは|なかなか|どうしても|うまく|上手く|素直に|心から)?'
    rf'(?:{_DIARY_TASK_OBJECT}(?:{_DIARY_TASK_VERB}(?:なかった|ませんでした)|'
    rf'(?P<activity>読む|書く|描く)(?:時間が(?:なかった|ありませんでした)|'
    rf'(?:の|こと)は(?:無理だ|難しい){_DIARY_PAST_ASSESSMENT}))|'
    rf'(?P<attempt>{_DIARY_NAMED_CAPACITY})(?:なかった|ませんでした)|'
    rf'(?:無理だ|難しい|できない|(?P<expectation>{_DIARY_NAMED_CAPACITY})ない)'
    rf'{_DIARY_PAST_ASSESSMENT})')
_DIARY_OUTLOOK_NOW = re.compile(
    rf'(?:今|いま|今日|最近|今夜|次|今度)(?:は|なら)、?(?:{_DIARY_SELF}(?:にも|は)、?)?'
    rf'(?:一人でも|ひとりでも|また|もう一度)?(?:{_DIARY_SPEED}|{_SHORT_MEMO_DEGREE})'
    rf'(?:(?:{_DIARY_TASK_OBJECT})?{_DIARY_TASK_VERB}|'
    rf'(?:うまく|上手く|素直に|心から|ぐっすり)?(?P<verb>でき|{_DIARY_NAMED_CAPACITY})){_DIARY_PROSPECT_END}')
_DIARY_CURRENT_REACTION = re.compile(
    rf'{_SHORT_MEMO_DEGREE}(?:(?:緊張|{_DIARY_REACTION_BASE})してい?[るた]|楽しみにしてい?[るた])')
# A continuing state can accompany activities without being another
# completed event. Keep time, aspect, register and negation verbatim.
_DIARY_STATE_ASPECT = r'て(?:い?[るた]|い?な(?:い|かった)(?:です)?|います|いました|いません(?:でした)?)'
_DIARY_RETAINED_STATE = re.compile(
    rf'(?:(?:今|今日|昨日|今朝|今夜|最近)(?:は|も)?、?)?{_SHORT_MEMO_DEGREE}'
    rf'(?:(?:疲れ|落ち着い|(?:緊張|心配|{_DIARY_REACTION_BASE})し){_DIARY_STATE_ASPECT}'
    rf'|(?:疲れ|疲労|緊張|不安|眠気)[がは]{_SHORT_MEMO_DEGREE}'
    rf'残(?:っ{_DIARY_STATE_ASPECT}|る|った|らな(?:い|かった)|りま(?:す|した|せん(?:でした)?))'
    rf'|(?:疲れ|疲労)[がは]{_SHORT_MEMO_DEGREE}取れ(?:{_DIARY_STATE_ASPECT}|た|な(?:い|かった)))'
    + _DIARY_STATE_END)
_DIARY_LATER_STATE = re.compile(
    rf'(?:また)?(?:明日|明後日|来週|来月)が(?:{_SHORT_MEMO_STATE_PREDICATE}|待ち遠しい)')
_DIARY_NEXT_STEP = re.compile(
    rf'(?:{_PLAN_WHEN})?(?:早めに|のんびり|ゆっくり|また)'
    rf'(?:(?:過ごし|寝|休み|挑戦し)たい|{_PLAN_VERB})')
_DIARY_OCCASIONAL_STATE = re.compile(
    rf'(?:時々|ときどき|たまに|たまには|時には)?{_SHORT_MEMO_DEGREE}'
    rf'(?:{_SHORT_FEELING_STEM}い|不安な|心配な|怖い|つらい)(?:日|時|とき)[もが]あった')


def _diary_outlook_comparison(lines, *, beside_routine=False, required_object=None):
    """Keep a past doubt and a tentative capacity together, as written."""
    from piece_v2_content_policy import ENVELOPES

    # A matched outcome occupies one of the essay's sentence positions.
    if not lines or len(lines) + int(required_object is not None) > ENVELOPES['short_essay'][2]:
        return False
    pair = re.split(r'(?:けど|けれども?|のに|(?<=でした)が)、?', lines[0])
    if len(pair) == 2:
        past, prospect = pair
        reactions = lines[1:]
    elif len(lines) >= 2:
        past, prospect, *reactions = lines
        prospect = _DIARY_TIME_LINK.sub('', prospect, count=1)
    else:
        return False
    before = _DIARY_OUTLOOK_PAST.fullmatch(past)
    after = _DIARY_OUTLOOK_NOW.fullmatch(prospect)
    if not (before and after and _diary_voice_allowed(past) and _diary_voice_allowed(prospect)):
        return False
    if required_object is not None and before['object'] != required_object:
        return False
    if before['object']:
        # A generic できる may refer back to the single task named in
        # this thought. An action in another field cannot supply it.
        activity, verb = _DIARY_TASKS[before['object']]
        if (after['object'] not in (None, before['object'])
                or (after['task'] != verb and after['verb'] != 'でき')
                or (before['task'], before['activity']) not in ((verb, None), (None, activity))):
            return False
    else:
        # Only a stated earlier assessment of possibility can pair with
        # generic できる. A separate action might supply its missing object.
        verb = before['attempt'] or before['expectation']
        if (verb or 'でき') != after['verb'] or (not verb and beside_routine):
            return False
    # Mixed feelings do not cancel each other. Prove each closing clause
    # independently and retain them all, including contrasts and polarity.
    for reaction in reactions:
        closing = _DIARY_TIME_LINK.sub('', reaction, count=1)
        if not (_diary_voice_allowed(closing) and _DIARY_OWN_STATE.fullmatch(closing)):
            return False
    return True


def _diary_after_recollection(clause):
    # These are the writer's own complete statements. Keep the future
    # marker or wish, never converting it to an action already taken.
    return any(pattern.fullmatch(clause) for pattern in (
        _DIARY_CHANGE_IN_STATE, _DIARY_CURRENT_REACTION, _DIARY_OCCASIONAL_STATE,
        _DIARY_LATER_STATE, _DIARY_NEXT_STEP))


def _diary_time_sequence(lines):
    """Check each temporal expression against its own complete sentence.

    A named time is not a license to guess a missing object later in the
    diary. Preserve the writer's order, uncertainty and every contrast.
    """
    from piece_v2_expression import _REFERENCE

    if len(lines) < 2:
        return False
    timed = linked = False
    for index, line in enumerate(lines):
        if index == len(lines) - 1 and (_DIARY_SIGN_OFF.fullmatch(line) or _DIARY_NEW_DAY.fullmatch(line)):
            continue
        link = _DIARY_TIME_LINK.match(line) if index else None
        clause = line[link.end():] if link else line
        if not _diary_voice_allowed(clause):
            return False
        # A genuine sentence link (その一方で, それでも) refers to the
        # preceding, already parsed thought. It cannot supply an object.
        linked |= bool(link and _REFERENCE.search(link[0]))
        # A present reaction to looking back is neither a second past
        # event nor a missing object. Keep the dated memory alongside it.
        if timed and (recall := _DIARY_RECALL_REACTION.fullmatch(clause)):
            if not _DIARY_RECURRING_STATE.fullmatch(recall['reaction']):
                return False
            continue
        if timed and _DIARY_FELT_POSSIBILITY.fullmatch(clause):
            continue
        if _REFERENCE.search(clause):
            if not (_DIARY_UNSPOKEN_STATE.fullmatch(clause) or _since_then_impression(clause)
                    or _DIARY_TIME_STATE.fullmatch(clause)):
                return False
            timed = True
        elif timed and re.fullmatch(
                r'(?:今は|今も|まだ)、?(?:うまく|上手く|素直に|ちゃんと)?'
                r'(?:話せ|伝えられ|言え|表現でき)ない', clause):
            continue
        elif index and re.fullmatch(
                r'(?:今|今度|次)なら、?(?:うまく|素直に|ちゃんと)?'
                r'(?:話せ|伝えられ|言え|表現でき)るかもしれ(?:ない|ません)', clause):
            # Leave the possible conversation hypothetical, next to the
            # writer's own account of what was previously left unsaid.
            previous = _DIARY_UNSPOKEN_STATE.fullmatch(lines[index - 1])
            if not previous or previous['attempt'] == '笑え':
                return False
        elif not (_DIARY_OWN_STATE.fullmatch(clause) or _SHORT_MEMO_INTENTION.fullmatch(clause)
                  or _diary_wish_in_sequence(clause)
                  or _DIARY_TIME_STATE.fullmatch(clause)
                  or _recurring_diary_thought(clause)
                  or _diary_after_recollection(clause)):
            return False
    return timed or linked


# Here a time in one sentence does not establish the subject of the next.
# Bind non-person subjects and the writer's activity separately. A name
# followed by が, a reported instruction or a bare 読んだ is not an event
# we can attach to a neighbouring reflection.
_DIARY_ACTIVITY_TOPIC = r'(?:仕事|勉強|作業|会議|授業|練習|予定|試合|発表|面接|試験|旅行)'
_DIARY_UPCOMING_STATE = re.compile(
    rf'(?:明日|来週|来月|今日|週末)の{_DIARY_ACTIVITY_TOPIC}[がはも]、?{_SHORT_MEMO_STATE_PREDICATE}')
_DIARY_EVENT = re.compile(
    rf'(?:{_ROUTINE_TIME}|{_SHORT_MEMO_RECENT}|{_SHORT_MEMO_INTERVAL})?'
    rf'(?:(?:雨|雪|風|{_DIARY_ACTIVITY_TOPIC})[がはも]、?'
    r'(?:ずっと|また|早く|なかなか|思うように|予定より|少し)?'
    r'(?:降|吹|や|止|始ま|終わ|進|長引|続|延び|遅れ|早ま|うまくい)[ぁ-ん]{1,10}|'
    rf'(?:{_DIARY_SELF}[はが]、?)?{_DIARY_PLAN_PACE}'
    r'(?:(?:部屋|家|机|台所|洗濯物|荷物)を(?:片[付づ]け|掃除し|整理し)[ぁ-ん]{1,8}|'
    r'(?:(?:公園|外|近所|川沿い|海辺|街|道)を|(?:駅|学校|家|会社)まで)(?:歩|走|散歩し)[ぁ-ん]{1,8}|'
    r'(?:散歩|掃除|洗濯|仕事|料理|運動|読書|勉強|練習|買い物)を?し[ぁ-ん]{1,8}|'
    r'(?:本|小説|絵本|漫画|パン|お弁当|お菓子|食材|野菜|牛乳|飲み物|コーヒー)を買[ぁ-ん]{1,8}))')


def _past_personal_difficulty(line):
    """Keep a dated inability without supplying what the writer wanted to say or do."""
    earlier = _DIARY_OUTLOOK_PAST.fullmatch(line)
    # The attempt branch requires the writer's own complete negative
    # predicate. A bare assessment like 無理だと思った does not qualify.
    return bool(earlier and earlier['attempt'] and _diary_voice_allowed(line))


def _mixed_diary_sequence(lines, *, beside_schedule=False):
    """Keep a comparison local to its own sentences inside a complete diary."""
    from piece_v2_content_policy import ENVELOPES
    from piece_v2_expression import _REFERENCE

    if not lines or len(lines) > ENVELOPES['short_essay'][2] or (len(lines) == 1 and not beside_schedule):
        return False
    index = 0
    event = reflection = personal = False
    while index < len(lines):
        line = lines[index]
        # A new topic cannot supply a missing object or complete a thought
        # several sentences later. Match only a self-contained comparison
        # or the immediately adjacent past and prospect.
        if _diary_outlook_comparison([line], beside_routine=True):
            personal = True
            index += 1
            continue
        if index + 1 < len(lines) and _diary_outlook_comparison(lines[index:index + 2], beside_routine=True):
            personal = True
            index += 2
            continue
        clause = _DIARY_TIME_LINK.sub('', line, count=1) if index else line
        index += 1
        if not _diary_voice_allowed(clause):
            return False
        if _past_personal_difficulty(clause):
            # A present prospect must already have matched the same
            # verb in the adjacent pair above. Never detach a mismatch.
            if index < len(lines) and _DIARY_OUTLOOK_NOW.fullmatch(_DIARY_TIME_LINK.sub('', lines[index], count=1)):
                return False
            personal = True
            continue
        if _REFERENCE.search(clause):
            if not (_DIARY_TIME_STATE.fullmatch(clause) or _DIARY_UNSPOKEN_STATE.fullmatch(clause)
                    or _since_then_impression(clause)):
                return False
            reflection = True
            continue
        # Moving a plan (or wondering about moving it) is a complete
        # thought, never proof the writer carried out that activity.
        if _DIARY_RESCHEDULE.fullmatch(clause):
            personal = True
            continue
        if (_DIARY_OWN_STATE.fullmatch(clause) or _DIARY_TIME_STATE.fullmatch(clause)
                or (beside_schedule and (_SHORT_MEMO_SENSATION.fullmatch(clause)
                                         or _diary_activity_context(clause)))
                or _DIARY_RETAINED_STATE.fullmatch(clause)
                or _DIARY_UPCOMING_STATE.fullmatch(clause) or _recurring_diary_thought(clause)
                or _diary_after_recollection(clause)
                or (beside_schedule and _diary_wish_in_sequence(clause.removesuffix('です')))):
            # A contrast can start a new line even without a full stop.
            reflection |= clause != line
            continue
        if (_DIARY_WEATHER.fullmatch(clause) or _ROUTINE_ACTIVITY.fullmatch(clause)
                or _completed_diary_action(clause)):
            event = True
            continue
        # A separate activity is not an outcome inferred for the previous thought.
        if not (_DIARY_EVENT.fullmatch(clause) and _DIARY_PAST.search(clause)
                and _diary_predicate(clause + '。')
                and _short_memo_written_argument(clause + '。', thought=True, memo_only=True)):
            return False
        event = True
    # A difficulty or comparison can accompany feelings alone. No
    # additional completed activity is needed to establish its meaning.
    return beside_schedule or personal or (event and reflection)


# Only nominal lists with their own explicit time on every item. Do
# not join a date to a time of day or treat two names as a schedule.
_DIARY_TIMES = {
    word: (group, order)
    for group, times in enumerate((
        ('一昨日', '昨日', '今日', '明日', '明後日'),
        ('早朝', '朝', '午前中', '昼', '午後', '夕方', '夜', '深夜'),
        ('月曜日', '火曜日', '水曜日', '木曜日', '金曜日', '土曜日', '日曜日'),
    ))
    for order, word in enumerate(times)
}
_DIARY_TIMES['午前'] = _DIARY_TIMES['午前中']
_DIARY_TIMES.update({day[:-1]: slot for day, slot in _DIARY_TIMES.items() if day.endswith('曜日')})
_DIARY_SCHEDULE_ITEM = re.compile(
    rf"({'|'.join(_DIARY_TIMES)})は(?:{_DIARY_ACTIVITY_TOPIC}|"
    r'お?休み|休日|休暇|当番|勤務|出勤|夜勤|非番|通院|通学|通勤|研修|部活|'
    r'雨|雪|晴れ|曇り|小雨|大雨|快晴|'
    r'散歩|掃除|洗濯|料理|読書|運動|買い物|買い出し|片[付づ]け|昼寝|休憩)')


_DIARY_CHORE = r'(?:掃除|洗濯|散歩|仕事|料理|運動|読書|勉強|練習|買い物|昼寝|休憩)'
_DIARY_DAYPART = r'(?:早朝|朝|午前中?|昼|午後|夕方|夜|深夜)'
_DIARY_DATE = r'(?:今日|明日|明後日|今週|来週|今月|来月|(?:今|来)?週末|(?:今週の|来週の)?[月火水木金土日]曜(?:日)?)'
_DIARY_SLOT = rf'(?:{_DIARY_DATE}(?:の{_DIARY_DAYPART})?|今夜|{_DIARY_DAYPART})'
# A work or school day has its own order. Neither a commute nor a
# lunch break establishes the hour of a neighbouring activity.
_DIARY_ROUTINE_TIMES = {
    word: (group, order) for group, order, words in (
        ('work', 0, ('出勤前', '出社前', '仕事前', '始業前')),
        ('work', 1, ('出勤後', '出社後', '始業後')),
        ('school', 0, ('登校前', '授業前')), ('school', 1, ('登校後',)),
        (None, 2, ('昼休み',)),
        ('work', 3, ('仕事帰り', '仕事の帰り', '会社帰り', '会社の帰り', '退勤後', '仕事の後')),
        ('school', 3, ('学校帰り', '学校の帰り', '放課後', '授業後')),
        (None, 4, ('帰宅後',)),
    ) for word in words
}
_DIARY_DAY_STATUS = re.compile(
    rf'{_DIARY_SLOT}[はも]、?(?:{_DIARY_DAYPART}(?:だけ|まで))?(?:お?休み|休日|休暇|有休|有給休暇|仕事|出勤|夜勤|非番)'
    r'(?:だ|です|だった|でした|ではなかった|ではありませんでした)')
_DIARY_RETURN = re.compile(r'(?:帰り(?:道)?に|(?:家|自宅)に(?:帰って|着いて)から|帰宅してから)、?')
_DIARY_APPOINTMENT = r'(?:会議|打ち合わせ|打合せ|面談|研修|授業|講義|練習|説明会)'


def _diary_activity_context(clause):
    """Retain a separate scene or state without assigning its actor or joining it."""
    if _DIARY_DAY_STATUS.fullmatch(clause) or _DIARY_MEAL_DESCRIPTION.fullmatch(clause):
        return True
    # Keep a closing wish distinct from both a plan and a past action.
    if re.fullmatch(rf'(?:{_DIARY_PLAN_TIME})?(?:よく眠り|{_DIARY_PACE}過ごし)(?:たい|たくない)(?:です)?', clause):
        return True
    if degree := re.match(r'(?:少し|ちょっと)だけ', clause):
        return bool(_DIARY_OWN_STATE.fullmatch(clause[degree.end():]))
    if back := _DIARY_RETURN.match(clause):
        stop = _diary_list_action(clause[back.end():])
        return bool(stop and not stop.actor and stop.time is None)
    return False


# Both the activity and its new slot must be explicit. Never join its
# predicate to a preceding event, even when the past register matches.
_DIARY_RESCHEDULE = re.compile(
    rf'(?:{_DIARY_SLOT}の)?(?:{_DIARY_CHORE}|{_DIARY_ACTIVITY_TOPIC}|{_DIARY_APPOINTMENT}|'
    r'映画|外出|買い出し|食事|通院|受診|検診|片[付づ]け|ランニング|ジョギング)'
    rf'(?:の予定)?(?:[はを]、?(?:やっぱり|やはり|結局)?{_DIARY_SLOT}に'
    r'(?:(?:変更|延期)?し(?:た|ました|なかった|ませんでした|よう(?:かな)?)|'
    r'(?:変更|延期)?することにし(?:た|ました)|'
    r'(?:回|移|延ば|ずら)(?:し(?:た|ました|ておいた|ておきました|ませんでした)|さなかった)|'
    r'変え(?:た|ました|なかった|ませんでした))|'
    rf'[がは]、?{_DIARY_SLOT}に(?:変更|延期)(?:にな(?:った|りました|らなかった|りませんでした)|され(?:た|ました)))')

# A different person may only enter a list with a complete, explicitly
# attributed action. Keep the subject and particle exactly where written.
_DIARY_ACTOR = rf'(?:{_DIARY_SELF}|母|父|姉|妹|兄|弟|祖母|祖父|両親|夫|妻|息子|娘|子ども|子供|友達|友だち|{_ROLE})'
_DIARY_DESTINATION = (r'(?:(?:近く|近所|駅前|駅|町|地元|いつも)の)?(?:公園|学校|会社|職場|駅|本屋|書店|図書館|美術館|博物館|映画館|スーパー|商店街|'
                      r'カフェ|喫茶店|海|山|パン屋|花屋|薬局|銀行|郵便局|コンビニ|市場|体育館|ジム|'
                      r'売店|商店|八百屋|クリーニング店|病院|動物病院|歯医者|クリニック|バス停)')
_DIARY_ACTION_PLACE = rf'(?:{_DIARY_DESTINATION}|庭|ベランダ|屋上|家|自宅|部屋|玄関|居間|洗面所|浴室|台所|キッチン|教室|練習室|スタジオ|畑|川沿い|海辺)'
_DIARY_VEHICLE = r'(?:バス|電車|列車|地下鉄|新幹線|タクシー|飛行機|船)'
_DIARY_TRANSPORT = rf'(?:{_DIARY_VEHICLE}|車|自転車|徒歩)'
_DIARY_WORK_ITEM = r'(?:資料|書類|会議の資料|議事録|報告書|見積書|請求書|企画書|原稿|メモ|予定表)'
_DIARY_MEAL_TIME = r'(?:(?:朝|昼|晩|夕)?(?:ご飯|ごはん)|(?:朝|昼|夕|晩)[飯食])'
_DIARY_FOOD = (r'(?:お?弁当|スープ|カレー|パン|食パン|トースト|サンドイッチ|おにぎり|パスタ|うどん|そば|ラーメン|'
               r'卵焼き|玉子焼き|目玉焼き|お?味噌汁|お?みそ汁|サラダ|炒飯|チャーハン|煮物|おかず)')
_DIARY_MEAL = rf'(?:{_DIARY_MEAL_TIME}|{_DIARY_FOOD})'
_DIARY_DRINK = r'(?:(?:熱い|温かい|あたたかい|冷たい|ぬるい|濃い|薄い)?(?:コーヒー|お茶|紅茶|緑茶|麦茶))'
_DIARY_BOOK = r'(?:本|小説|絵本|漫画|雑誌|文庫本|図鑑)'
_DIARY_BOOK_COUNT = r'(?:(?:[1-9１-９][0-9０-９]?|[一二三四五六七八九]|[二三四五六七八九]?十[一二三四五六七八九]?)冊)?'
_DIARY_PET = r'(?:犬|猫|いぬ|ねこ|イヌ|ネコ|ペット)'
_DIARY_DELIVERY = r'(?:荷物|小包|郵便物|手紙|封筒|はがき|葉書|書類)'
_DIARY_MEAL_DESCRIPTION = re.compile(
    rf'(?:{_DIARY_DATE}の)?{_DIARY_MEAL_TIME}[はも]、?{_DIARY_FOOD}(?:だ|です|だった|でした)')
_DIARY_PAST_ACTION = re.compile(
    rf'(?:(?P<actor>{_DIARY_ACTOR})[はが]、?)?'
    rf"(?:(?P<time>{_DIARY_DAYPART}|{'|'.join(_DIARY_ROUTINE_TIMES)})(?:は|に|から)、?"
    rf'(?:(?P<after>{_DIARY_ACTOR})[はが]、?)?)?'
    rf'(?:(?P<place>{_DIARY_ACTION_PLACE}|(?P<transport>{_DIARY_TRANSPORT}))で、?)?'
    r'(?:ゆっくり|少し|一人で|ひとりで|しばらく)?'
    rf'(?:(?:(?:{_DIARY_CHORE}|犬の散歩|宿題|復習|予習|残業)(?:を|は|だけ)?し|'
    rf'(?:部屋|家|机|台所|玄関|庭|洗濯物|荷物|洗面所|お?風呂|浴室|(?:{_DIARY_PET}の)?トイレ|キッチン|リビング)を(?:片[付づ]け|掃除し|整理し)|'
    r'(?:床|机|窓|テーブル|鏡|食器)を拭|(?:ゴミ|ごみ|資源ごみ)を出|'
    rf'(?P<trip>{_DIARY_DESTINATION}[にへ](?:行|出かけ|向か|寄)|(?:家|自宅)[にへ](?:帰|戻)|'
    rf'(?:{_DIARY_DESTINATION}|家|自宅)まで(?:行|歩|走|散歩し))|'
    rf'(?P<attend>{_DIARY_APPOINTMENT}に出)|'
    rf'(?:(?:次|始発|最終)の)?{_DIARY_VEHICLE}(?:に乗|を待)|'
    rf'{_DIARY_DELIVERY}を送|(?:{_DIARY_DELIVERY}|コート|上着|スーツ|シャツ|制服|洋服)を受け取|'
    r'(?:病院|動物病院|歯医者|クリニック|学校|会社|職場)に電話し|'
    rf'{_DIARY_WORK_ITEM}を(?:作|まとめ|確認し|整理し|作成し|印刷し|提出し|送|見直|仕上げ)|'
    r'(?:天気予報|天気|予定|時刻表|スケジュール)を確認し|'
    r'(?:メール|連絡|メッセージ)を(?:確認し|送|返)|(?:メール|メッセージ)に(?:返信し|返事をし)|'
    r'(?:花|野菜|苗|植物|ハーブ)を(?:育て|植え)|(?:花|野菜|苗|植物)に水を(?:や|あげ)|'
    rf'{_DIARY_PET}に(?:ご飯|ごはん|餌|えさ|エサ|おやつ|水)を(?:や|あげ)|'
    r'(?:(?:庭|畑|花壇)の)?(?:雑草|草)を抜|(?:靴|革靴|歯|鏡|窓)を磨|'
    r'(?:お?風呂|湯船|温泉)に入|シャワーを浴び|'
    r'(?:食器|お?皿|洗濯物|野菜|靴|炊飯器|水筒|鍋|フライパン|コップ|茶碗|お弁当箱)を洗|(?:洗濯物|布団|タオル)を(?:干|畳|たた|取り込)|'
    r'(?:(?:炊飯器|土鍋|鍋)で)?(?:ご飯|ごはん|お?米|玄米|白米)を炊|'
    r'(?:パン|食パン|トースト|お菓子|クッキー|ケーキ|魚|肉|野菜)を焼|'
    rf'(?:{_DIARY_MEAL}|お菓子|曲)を作|(?:音楽|曲|ラジオ)を(?:聴|聞)|'
    r'(?:ギター|ピアノ|バイオリン|ベース)を弾|(?:歌|曲)を歌|(?:写真|動画)を撮|'
    rf'(?:映画|動画|ドラマ|テレビ)を[見観]|{_DIARY_BOOK}を{_DIARY_BOOK_COUNT}(?:借り|返|読|買)|'
    r'(?:公園|外|近所|川沿い|海辺|街|道)を(?:歩|走|散歩し)|'
    r'新聞を読|(?:日記|手紙|小説|詩|原稿|物語|記事)(?:の続き)?を書|(?:絵|漫画|イラスト)(?:の続き)?を描|'
    rf'(?:{_DIARY_FOOD}|{_DIARY_DRINK}|新聞|花|苗|お菓子|食材|野菜|果物|りんご|リンゴ|みかん|バナナ|牛乳|飲み物|水|マスク|日用品)を買|'
    rf'{_DIARY_DRINK}を(?:いれ|淹れ|入れ)|(?:{_DIARY_DRINK}|水|牛乳)を飲|{_DIARY_MEAL}を食べ)'
    # Accept only the exact ending listed for this stem below.
    r'(?P<ending>[ぁ-ん]{1,8})'
    rf'|{_DIARY_CHORE}[をは](?P<deferred>見送った|見送りました|控えた|控えました|やめた|やめました)'
    rf'|{_DIARY_CHORE}[がは]?(?P<unable>できなかった|できませんでした))')
# Plain past, connective/polite stem, negative past and potential negative.
_DIARY_ACTION_ENDINGS = {
    stem: endings for stems, endings in (
        ('し', ('た', '', '', None)), ('けべ見観りてえげめれび', ('た', '', '', 'られ')),
        ('歩書描焼弾拭聴聞磨抜炊', ('いた', 'き', 'か', 'け')), ('行', ('った', 'き', 'か', 'け')),
        ('走作撮や寄送帰戻乗取入', ('った', 'り', 'ら', 'れ')), ('買洗歌か', ('った', 'い', 'わ', 'え')),
        ('待', ('った', 'ち', 'た', 'て')),
        ('読飲畳た込', ('んだ', 'み', 'ま', 'め')), ('干返出直', ('した', 'し', 'さ', 'せ')),
    ) for stem in stems
}


@dataclass(frozen=True)
class _DiaryAction:
    time: str | None
    polite: bool
    connective: str | None
    actor: str | None
    performed: bool
    place: str | None
    trip: bool = False


def _diary_list_action(unit):
    match = _DIARY_PAST_ACTION.fullmatch(unit)
    if (not match or (match['actor'] and match['after'])
            or (match['transport'] and not match['trip'])):
        return None
    actor = match['actor'] or match['after']
    time = match['time']
    polite = unit.endswith(('ました', 'ませんでした'))
    if match['unable']:
        return _DiaryAction(time, polite, None, actor, False, match['place'])
    if match['deferred']:
        root = unit[:match.start('deferred')]
        verb = '見送り' if match['deferred'].startswith('見送') else match['deferred'][:2]
        return _DiaryAction(time, polite, root + verb, actor, False, match['place'])
    stem = unit[:match.start('ending')]
    # 会議に出る and ゴミを出す share 出 but not its conjugation.
    plain, suffix, negative, potential = (('た', '', '', 'られ') if match['attend']
                                         else _DIARY_ACTION_ENDINGS[stem[-1]])
    if match['ending'] in (plain, suffix + 'ました'):
        # The one-mora 見 / 観 / 出 needs て to read naturally before a pause.
        connective = stem + ('て' if match['attend'] or stem.endswith(('見', '観')) else suffix)
        return _DiaryAction(time, polite, connective, actor, True, match['place'], bool(match['trip']))
    if (match['ending'] in (negative + 'なかった', suffix + 'ませんでした')
            or potential and match['ending'] in (potential + 'なかった', potential + 'ませんでした')):
        # Never turn a negative or inability into an affirmative connective.
        return _DiaryAction(time, polite, None, actor, False, match['place'])
    return None


def _completed_diary_action(unit):
    # Only the writer's original completed actions can be used as context
    # for a wish in one field and its outcome in the other.
    action = _diary_list_action(unit)
    if (action and not action.actor and not action.place and action.performed
            and action.time not in _DIARY_ROUTINE_TIMES):
        return _DIARY_TIMES[action.time][1] if action.time else None, action.polite, action.connective
    return None


def _diary_list_actions(units):
    actions = [_diary_list_action(unit) for unit in units]
    # Do not silently return to the writer after a different actor. A new
    # explicit subject is required before an unmarked action or feeling.
    other = False
    writer = None
    for action in actions:
        if not action or not action.actor:
            if other:
                return None
            continue
        other = not re.fullmatch(_DIARY_SELF, action.actor)
        if not other:
            if writer and writer != action.actor:
                return None
            writer = action.actor
    if other and not writer:
        return None
    return actions


def _verbatim_activity_diary(lines):
    # Shorter accounts do not need compression. Admit only whole, unchanged
    # actions plus the existing verified diary context around them.
    actions = _diary_list_actions(lines)
    if (not actions or sum(a is not None for a in actions) < 2
            or not any(a and (a.actor or not a.performed) for a in actions)):
        return False
    start = 0
    for index, action in enumerate(actions):
        if action or _DIARY_SCHEDULE_ITEM.fullmatch(lines[index]):
            if start < index and not _mixed_diary_sequence(lines[start:index], beside_schedule=True):
                return False
            start = index + 1
    return start == len(lines) or _mixed_diary_sequence(lines[start:], beside_schedule=True)


def _diary_action_order(before, after):
    """Positive for an ordered pair, None when the two must stay separate."""
    if not before or not after:
        return 1 if before == after else None
    if before in _DIARY_TIMES and after in _DIARY_TIMES:
        return _DIARY_TIMES[after][1] - _DIARY_TIMES[before][1]
    if before in _DIARY_ROUTINE_TIMES and after in _DIARY_ROUTINE_TIMES:
        group, start = _DIARY_ROUTINE_TIMES[before]
        other, finish = _DIARY_ROUTINE_TIMES[after]
        return None if group and other and group != other else finish - start
    # 帰宅後 explicitly starts a new scene. Do not infer when the
    # person returned, or assign a clock time to a shift or school day.
    return 1 if after == '帰宅後' else None


def _parallel_diary_blocks(lines, breaks, *, include_actions=False):
    """Join adjacent time labels or fully specified past activities."""
    from piece_v2_content_policy import ENVELOPES

    units = [re.split(r'(?<=。)(?!$)', line) for line in lines]
    if include_actions:
        activities = _diary_list_actions(unit.removesuffix('。') for row in units for unit in row)
        if activities is None:
            return None
        actions = iter(activities)
    visible = []
    boundaries = []
    previous = None
    previous_action = None
    consecutive = 0
    surrounding = []
    joined = False
    sentence_count = 0
    for index, row in enumerate(units):
        # Keep the author's paragraph breaks. For longer line-by-line
        # diaries an empty line still marks a hard boundary between lists.
        if index in breaks:
            boundaries.append(len(visible))
        if index in breaks or len(lines) <= 3:
            previous = None
            previous_action = None
        # A final line without a stop is still a sentence. Count every
        # written unit before rendering, including unpunctuated lines.
        for written in row:
            unit = written.removesuffix('。')
            label = _DIARY_SCHEDULE_ITEM.fullmatch(unit)
            action = next(actions) if include_actions else None
            # Only an explicit trip can anchor "on the way back". Keep
            # that phrase intact, and end the group at the return event.
            if not action and previous_action and (back := re.match(r'帰り(?:道)?に、?', unit)):
                trip = previous_action[0]
                stop = _diary_list_action(unit[back.end():])
                if (trip.trip and trip.performed and trip.connective.endswith(('行き', '出かけ'))
                        and not trip.actor and trip.time is None
                        and stop and not stop.actor and stop.time is None):
                    action = _DiaryAction(None, stop.polite, None, None, stop.performed, stop.place)
            if label or action:
                if surrounding and not _mixed_diary_sequence(surrounding, beside_schedule=True):
                    return None
                surrounding = []
                current = _DIARY_TIMES[label[1]] if label else None
            else:
                surrounding.append(unit)
                current = None
            connect = False
            if previous_action and action:
                prior, prior_unit = previous_action
                order = _diary_action_order(prior.time, action.time)
                if order is not None and order <= 0:
                    return None
                # Limit each group to three. Do not extend a time marker
                # over an undated event, or give an earlier verb a new date.
                # Split repeated explicit subjects after an initial pair.
                connect = (consecutive < 3 and prior.connective is not None and prior.polite == action.polite
                           and order is not None and prior_unit != unit
                           and (prior.actor is None) == (action.actor is None)
                           and ((prior.place is None) == (action.place is None)
                                or action.time == '帰宅後' or (prior.trip and action.trip and action.time is not None))
                           and (consecutive == 1 or not prior.actor or prior.actor != action.actor))
                # A first-person topic can lead into the next timed activity.
                # Keep the time on the second clause. Never extend a setting,
                # an earlier subject or an unfulfilled action across the pause.
                if (not connect and consecutive == 1 and prior.actor and not action.actor
                        and prior_unit.startswith(prior.actor + 'は') and prior.actor != '自分'
                        and re.fullmatch(_DIARY_SELF, prior.actor)
                        and not prior.time and not prior.place and action.time
                        and prior.performed and action.performed and prior.polite == action.polite):
                    connect = True
            if connect:
                visible[-1] = visible[-1].removesuffix('。')[:-len(prior_unit)] + prior.connective + '、' + written
                joined = True
            elif previous and current and previous[0] == current[0]:
                if previous[1] >= current[1]:
                    return None
                visible[-1] = visible[-1].removesuffix('。') + '、' + written
                joined = True
            else:
                sentence_count += 1
                if sentence_count > ENVELOPES['short_essay'][2]:
                    return None
                if len(lines) <= 3 and len(visible) > index:
                    visible[-1] += written
                else:
                    visible.append(written)
            previous = current
            previous_action = (action, unit) if action else None
            consecutive = consecutive + 1 if connect else 1
    if not joined or (surrounding and not _mixed_diary_sequence(surrounding, beside_schedule=True)):
        return None
    return tuple(visible) if len(visible) <= 3 else tuple(_diary_blocks(visible, boundaries))


def _diary_thoughts_together(lines, *, separate_action=False):
    """Only for an unchanged, complete memo. Each field keeps its own voice."""
    from piece_v2_expression import _REFERENCE

    if not separate_action and (_diary_time_sequence(lines) or _mixed_diary_sequence(lines)):
        return True
    if len(lines) == 2:
        # Only an adjacent, complete first-person recollection can supply
        # the referent for a closing self-appraisal. Keep both lines verbatim.
        if (not separate_action and _diary_voice_allowed(lines[0])
                and (_DIARY_UNSPOKEN_STATE.fullmatch(lines[0]) or _since_then_impression(lines[0]))
                and re.fullmatch(r'(?:そんな|こんな)自分(?:は|も|が)(?:好き|嫌いじゃない|嫌いではない)(?:です)?', lines[1])):
            return True
        if not separate_action and _recalled_and_current_state('。'.join(lines)):
            return True
        if _DIARY_EFFORT_RESULT.fullmatch(lines[0]) and re.fullmatch(r'(?:なぜ|どうして|なんで)だろう', lines[1]):
            return True
    compound = False
    for i, line in enumerate(lines):
        if _REFERENCE.search(line):
            if not separate_action and (_since_then_impression(line) or _DEICTIC_WISH.fullmatch(line)):
                compound = True
                continue
            return False
        if i and i == len(lines) - 1 and _DIARY_SIGN_OFF.fullmatch(line):
            continue
        if not separate_action and i and re.fullmatch(
                rf'(?:明日|来週|次)(?:は|も)、?(?:きっと|たぶん|多分){_REASSURANCE}', line):
            continue
        link = _DIARY_CONNECTOR.match(line)
        if (link and i and (_DIARY_OWN_STATE.fullmatch(lines[i - 1])
                            or (not separate_action and _recurring_diary_thought(lines[i - 1])))
                and _DIARY_OWN_STATE.fullmatch(line[link.end():])):
            continue
        if _verbatim_diary(line, entire_memo=True):
            compound = True
            continue
        # A separate present state, wish, intention or prospect must
        # stand on its own. Do not carry a subject across the boundary.
        stem = line[_DIARY_CLAUSE_START.match(line).end():]
        if not (_diary_voice_allowed(line) and (
                _DIARY_OWN_STATE.fullmatch(line) or _SHORT_MEMO_INTENTION.fullmatch(line)
                or _DIARY_PROSPECT.fullmatch(stem)
                or _diary_wish_in_sequence(line)
                or (not separate_action and _SHORT_INTRANSITIVE.fullmatch(line.removeprefix('いっぱい')))
                or (stem.endswith(('たい', 'たくない')) and _DIARY_INFLECTION.fullmatch(stem)))):
            return False
    return compound


# Both parts of a conditional must be present. Limit this reading to
# complete authored words; it cannot supply a person, event or emotion.
_DIARY_QUIET_STATE = re.compile(
    rf'(?:(?:今のところ|今|いま|まだ)(?:は|も)?、?)?(?:あん?まり|特には?|ほとんど|{_SHORT_MEMO_DEGREE})'
    r'(?:(?:(?:何|なに)も)?(?:考え|感じ)てい?ない|落ち着いてい?る|ぼ[ーう]っとしてい?る|'
    r'そわそわしてい?る|緊張してい?る|実感が?ない)'
    r'(?:かも(?:しれない)?|気がする|です)?')
_DIARY_EXPECTED_REACTION = re.compile(
    r'(?:(?:きっと|たぶん|多分|もしかしたら|また)、?)?'
    r'(?:(?:(?:[二三四五六七八九2-9２-９]人|ふたり|みんな)[にと])?'
    r'(?:会[えっ]たら|顔を合わせたら|会うと)|'
    r'(?:結果|返事)(?:が来たら|を見たら)|(?:本番|当日)になったら|'
    r'(?:発表|面接|試験|練習)(?:が始まったら|が終わったら))、?'
    r'(?:また|すぐに?|思わず|少し|きっと)?'
    r'(?:(?:気持ち|感情|思い)[がは]?(?:(?:あふれ|溢れ)(?:る|そう)|爆発(?:する|しそう))|'
    r'泣(?:きそう|いちゃう|いてしまう)|笑(?:いそう|っちゃう|ってしまう)|'
    r'涙が出(?:る|そう)|(?:緊張|ほっと|安心|ドキドキ)(?:する|しそう|しない))'
    r'(?:かも(?:しれない)?|気がする|と思う|な[あぁ]?)?')


def _state_and_anticipated_reaction(units):
    if len(units) != 2:
        return False
    first, second = (re.sub(r'[。！!]\Z', '', line) for line in units)
    return bool((_DIARY_QUIET_STATE.fullmatch(first) or _DIARY_OWN_STATE.fullmatch(first)
                 or _DIARY_RETAINED_STATE.fullmatch(first))
                and _DIARY_EXPECTED_REACTION.fullmatch(second))


def _verbatim_diary_lines(units, *, separate_action=False):
    """Resolve line-to-line contrasts, self-encouragement and diary greetings."""
    lines = [unit[:-1] if unit.endswith(('。', '！', '!')) else unit for unit in units]
    if separate_action:
        return len(lines) >= 2 and _diary_thoughts_together(lines, separate_action=True)
    if _state_and_anticipated_reaction(units):
        return True
    if _diary_outlook_comparison(lines):
        return True
    if len(lines) == 1:
        return bool(_past_personal_difficulty(lines[0])
                    or (_DIARY_PACE_RESOLUTION.fullmatch(lines[0]) and '、' in lines[0]))
    if _diary_thoughts_together(lines) or _verbatim_activity_diary(lines):
        return True
    if not 2 <= len(lines) <= 3:
        return False
    first, second = lines[:2]
    link = _DIARY_CONNECTOR.match(second)
    if link and _DIARY_OWN_STATE.fullmatch(first):
        rest = second[link.end():]
        if (_DIARY_OWN_STATE.fullmatch(rest) or
                (link[0].startswith('それでも') and _state_concession(first + '。' + second + '。'))):
            return len(lines) == 2 or bool(_DIARY_NEXT_INTENT.fullmatch(lines[2]))
    if len(lines) == 3:
        return bool(_DIARY_OWN_STATE.fullmatch(first)
                    and _SHORT_MEMO_INTENTION.fullmatch(second) and _DIARY_SIGN_OFF.fullmatch(lines[2]))
    if (_DIARY_OWN_STATE.fullmatch(first)
            and re.fullmatch(r'そろそろ' + _PLAN_VERB + r'(?:かな[あぁ]?)?', second)):
        return True
    if _DIARY_PACE_PERMISSION.fullmatch(first) or _DIARY_CALM_INTENT.fullmatch(first):
        return bool(_DIARY_PACE_PERMISSION.fullmatch(second) or _DIARY_PACE_RESOLUTION.fullmatch(second)
                    or _DIARY_CALM_INTENT.fullmatch(second))
    if _DIARY_PACE_RESOLUTION.fullmatch(first) and re.fullmatch(_DIARY_SPEED, second):
        return True
    if _DIARY_SIGN_OFF.fullmatch(second):
        return any(form.fullmatch(first) for form in (
            _DIARY_OWN_STATE, _DIARY_DAY_END, _DIARY_DAILY_EFFORT, _DIARY_NEW_DAY, _SHORT_MEMO_THANKS))
    if (re.fullmatch(r'今日[はも]、?もう(?:いい|良い)かな[あぁ]?', first)
            and re.fullmatch(r'(?:また)?明日(?:は|も)?、?(?:また)?(?:頑張ろう|がんばろう|やってみよう)', second)):
        return True
    if _DIARY_SIGN_OFF.fullmatch(first) or re.fullmatch(r'今日[はも]ここまで', first):
        return bool(re.fullmatch(r'(?:続きは|また)(?:明日|来週|今度)', second)
                    or _DIARY_NEW_DAY.fullmatch(second))
    return bool(re.fullmatch(r'ただいま|おはよう(?:ございます)?', first)
                and any(form.fullmatch(second) for form in (
                    _DIARY_OWN_STATE, _DIARY_DAY_END, _DIARY_DAILY_EFFORT, _DIARY_NEW_DAY)))


# These are closed, first-person diary entries. A pause or a lengthened
# vowel belongs to the writer, so this reader is for exact KEEP only.
_SPOKEN_ENTRY = re.compile(
    r'(?:(?:やっと|ようやく|ついに|無事に)、?(?:終わった|できた|出来た|間に合った|片付いた)'
    r'|(?:また|つい|うっかり)、?(?:やっちゃった|やってしまった|忘れちゃった|忘れてしまった))'
    r'(?:[〜～]|…{1,2})?'
    r'|(?:(?:本当は|ただ)、?)?(?:誰かに|だれかに)?(?:話を|気持ちを)?(?:聞いて|聴いて|分かって|わかって)'
    r'(?:ほしかった|欲しかった)だけ(?:なのかも(?:しれない)?|だった|なんだ)'
    rf'|{_SHORT_MEMO_NEXT}(?:自分のペースで|少しずつ|もう少し|また)?(?:がんば|頑張)(?:る|ろう|ります)'
    rf'|{_SHORT_MEMO_DEGREE}{_SHORT_MEMO_NOMINAL_STATE}(?:だけど|だが|だけれども?)[、，,]?'
    rf'{_SHORT_MEMO_DEGREE}{_SHORT_MEMO_NOMINAL_STATE}でもあ(?:る|ります)')


# A diary can end in a particle, a lengthened vowel or a pause. Read
# these as *part of* an already closed predicate, never trim the displayed
# field. Restrict admission to the writer's complete single utterance.
_DIARY_COLLOQUIAL = re.compile(
    r'(?:(?:(?:やっぱり|やはり|なんか|なんだか|ただ|どうも)[、，]?)?'
    r'(?:(?:最近|今日|今朝|昨日|朝|昼|夕方|夜|今週|今月)(?:から|は|も)?、?)?'
    r'(?:少し|ちょっと|かなり|とても|すごく|ずっと|つい|うまく|上手く|やっと|ようやく|久しぶりに|ひさびさに)?'
    r'(?:(?:ばたばた|バタバタ|どきどき|ドキドキ|そわそわ|ソワソワ|くたくた|クタクタ)'
    r'(?:だった|でした|していた|してた)'
    r'|(?:気|体|身体|心|足)が(?:重|軽|だる)(?:い|かった)'
    r'|(?:気にし|考え|働き|やり|頑張り|がんばり|無理し|食べ|飲み|寝)すぎた'
    r'|(?:間に合って|間に合えて|休めて|眠れて|話せて|伝えられて|会えて|行けて)(?:よ|良)かった'
    r'|(?:布団|ふとん|家|部屋|ベッド|こたつ)から出たくな(?:い|かった)'
    r'|(?:おいし|美味し|楽し|嬉し|うれし|寂し|悔し|悲し|涼し|心地よ|気持ちよ)かった'
    r'|(?:ぼーっと|ぼうっと|ぼんやり|のんびり|ゆっくり|ごろごろ|ゴロゴロ)(?:したかった|できた)'
    r'|(?:言え|伝えられ|話せ|笑え|答えられ|断れ|決められ)なかった'
    r'|(?:落ち着|落ちつ)かな(?:い|かった)|(?:間に合わない|遅れる|遅刻する)かと思った'
    r'|(?:ぐっすり|よく|しっかり)眠れた|(?:よく|我ながら)(?:頑張|がんば)った'
    r'|(?:声を出して|思い切り|思いっきり)笑った|(?:いい|良い)気分'
    r'|(?:疲れ|つかれ|寝過ごし|寝すぎ|泣い)ちゃった'
    r'|(?:言わ|聞か|行か|食べ|買わ)なきゃ(?:よ|良)かった'
    r'|(?:なんとか|どうにか)(?:一日|今日|今週)(?:を)?乗り切った'
    r'|(?:もう|あと)(?:少し|ちょっと)(?:だけ)?(?:頑張|がんば)ろう)'
    r'(?:かも(?:しれない)?|か?な[あぁ]?|です)?'
    r'|(?:気付けば|気づけば|気がつけば|気が付けば)(?:もう)?こんな時間'
    r'|(?:そんな|こういう|こんな)日もある(?:よね|ね|よな|さ|ものだ|もんだ|よねえ)?)'
    r'(?:[〜～ー]|…{1,2})?')


def _spoken_entry(memo, action):
    # A new field is not necessarily a new sentence. In particular the
    # speaker of a quotation can appear *after* the apparent diary entry.
    if action and (re.match(r'(?:と|って|だと|そう|のは|のが|という|[、」』])', action)
                   or _DIARY_OTHER_VOICE.search(action.removesuffix('。'))
                   or re.search(r'訂正|取り消|撤回|言われ|聞かされた|そうだ|らしい|他人|仮定', action)):
        return False
    words = memo[:-1] if memo.endswith(('。', '！', '!')) else memo
    if not action:
        from piece_v2_linked_diary import standalone_daily_state

        if standalone_daily_state(memo):
            return True
        if re.fullmatch(r'(?:(?:今日|明日|今夜)は)?(?:何も|なにも)したくない(?:な[あぁ]?)?'
                        r'|(?:気持ち(?:の)?いい|気持ちの良い|爽やかな|さわやかな)朝'
                        r'|(?:明日(?:も|は)早いし、?)?(?:もう|早く|そろそろ)寝よう'
                        r'|(?:また)?(?:明日|今度|来週|次の機会)にしよう', words):
            return True
        # The face is part of the original, not an emotion label or
        # permission to add one. Require a complete personal utterance.
        if (words.endswith(('😊', '😄', '😌', '😢', '😭', '😅', '😴', '😋', '😆', '🙂'))
                and (_DIARY_COLLOQUIAL.fullmatch(words[:-1]) or standalone_daily_state(words[:-1]))):
            return True
    if _SPOKEN_ENTRY.fullmatch(words) or _DIARY_COLLOQUIAL.fullmatch(words):
        return True
    # A question about the writer's own earlier reaction is complete.
    # Keep it as a question. Never use the later action to answer it.
    if (_written_self_question(words) and (why := _DIARY_WHY.fullmatch(words))
            and re.fullmatch(r'(?:(?:焦っ|慌て|緊張し|迷っ)て|(?:落ち込ん|悩ん)で)い?た', why['predicate'])):
        return True
    # The adjacent clause may name the recipient of a remark. An outside
    # speaker, quoted words or a new explanation must not be dropped.
    return bool(_written_self_question(words) and _DIARY_WHY.fullmatch(words)
                and re.fullmatch(r'(?:友達|友だち|友人|家族|親|先輩|後輩|同僚)に'
                                 r'(?:強く|きつく|冷たく|つい)?言(?:ってしまった|っちゃった)。?', action)
                and re.search(r'言(?:ってしまった|っちゃった)', words))


def _single_thought_arguments(line, *, action):
    argument = _complete_single_thought(line)
    if argument:
        return (argument,)
    words = line[:-1] if line.endswith(('。', '！', '!')) else line
    if re.search(r'[。！？!?\r\n]', words):
        return None
    if _diary_predicate(words, standalone=True, adjacent=action):
        return (words,)
    hope = _SHORT_MEMO_POTENTIAL_HOPE.fullmatch(words)
    if hope and '何' not in words:
        # Without a stem we cannot exclude a connection to another field.
        if not hope['stem'] and action:
            return None
        return (hope['stem'] or words,)
    # A state and its intended response can share a line. Prove both
    # sides of the written link and retain both for the omission check.
    link = _SHORT_MEMO_CONNECTIVE.search(words)
    if link:
        context = words[:link.start()]
        ending = words[link.end():].removeprefix('、').lstrip(' \t　')
        argument = _short_memo_written_argument(context, thought=True, memo_only=True)
        plan = _diary_plan_after(context, ending)
        if argument and plan:
            return argument, plan
    return None


_STATE_CONCESSION = re.compile(
    rf'(?:^|[。！!])[ \t　\r\n]*(?:(?:今朝|朝|昼|夕方|夜|昨日|今日)は)?'
    rf'(?:{_SHORT_MEMO_STATE_PREDICATE})[。！!][ \t　\r\n]*'
    r'それでも[、，,]?(?P<act>[一-龥々ぁ-んァ-ヴー]{2,36})[。！!]')
_DIARY_NEW_SETTING = re.compile(
    r'(?:今日|明日|週明け|来週|来月|来年|今週|今月|今年)(?:から|は)[、，,]?'
    r'(?:新しい|新たな|初めての|久しぶりの)[一-龥々ァ-ヴー]{2,12}(?:[ぁ-ん]{0,2}[いきぎしじちびみり])?')
_DIARY_COEXISTING_STATES = re.compile(
    rf'{_SHORT_MEMO_DEGREE}{_SHORT_MEMO_NOMINAL_STATE}(?:だけど|だが|だけれども?|なのに)[、，,]?'
    rf'{_SHORT_MEMO_DEGREE}{_SHORT_MEMO_NOMINAL_STATE}もあ(?:る|ります)')
_DIARY_DAY_END = re.compile(
    r'(?:今日|今週|今月|今年)(?:も|は)?(?:一日|一週間|一か月|一年)?[、，,]?お疲れ(?:様|さま)(?:でした)?')
_DIARY_NEXT_INTENT = re.compile(
    _SHORT_MEMO_NEXT + rf'(?:{_PLAN_HOW}|ぼちぼち|のんびり|じっくり|こつこつ|コツコツ)?{_PLAN_VERB}(?:かな)?')


def _state_concession(text):
    """それでも may connect two retained sentences, never supply a missing referent."""
    from piece_v2_expression import _REFERENCE
    # A complete retrospective judgement can close the writer's own
    # hesitation. Only the full pair binds それでも, with no inferred cause.
    hesitation = re.fullmatch(
        r'(?:少し|ずいぶん|かなり|最後まで)?(?:迷った|悩んだ|ためらった)[。！!]\s*'
        r'それでも、?(?P<choice>' + _DIARY_LINKED_VERB + r')(?:よかった|良かった)(?:です)?[。！!]', text)
    if hesitation:
        choice = hesitation['choice']
        return not (_DIARY_OTHER_VOICE.search(choice) or _REFERENCE.search(choice)
                    or re.search(r'[がはも誰何]|言われ|されて', choice))
    link = _STATE_CONCESSION.search(text)
    if not link or _REFERENCE.search(text.replace('それでも', '', 1)):
        return False
    act = link['act']
    return (not _DIARY_OTHER_VOICE.search(text)
            and not re.search(r'[がはも誰何]', act)
            and _DIARY_PAST.search(act) is not None
            and bool(_short_memo_written_argument(act + '。', thought=True, memo_only=True)))


_ELAPSED_IMPRESSION = re.compile(
    r'あれから(?:もう|早くも)?(?:半年|[0-9０-９一二三四五六七八九十]{1,3}(?:年|[かヶカ]月|週間|日))。'
    r'(?:まだ|まるで|まるでまだ|つい)?昨日のこと(?:みたい|のよう)(?:だ|です)?')
_NEXT_WISH = re.compile(r'(?:これから|この先)(?:は|も)[、，,]?(?P<wish>[^。！？!?「」『』\r\n]{2,60})')


def _dated_diary_reflection(words):
    """Only a complete reflection can resolve the temporal use of これから."""
    from piece_v2_expression import _REFERENCE

    if _ELAPSED_IMPRESSION.fullmatch(words):
        # Leave the unnamed occasion unnamed. Both the duration and the
        # author's impression of that duration must survive together.
        return True
    before, stop, last = words.rpartition('。')
    wish = _NEXT_WISH.fullmatch(last.strip()) if stop else None
    if not wish or _REFERENCE.search(before + wish['wish']) or _DIARY_OTHER_VOICE.search(words):
        return False
    past = [s.strip() for s in before.split('。')]
    return bool(all(_DIARY_PAST.search(s) and _short_memo_written_argument(s + stop, thought=True, memo_only=True)
                    for s in past)
                and _SHORT_MEMO_PLAIN_END.search(wish['wish'])
                and _complete_single_thought(wish['wish'] + stop))


_DIARY_WEATHER = re.compile(
    r'(?:昨日|一昨日|今日|今朝|今夜|今週|朝|昼|夕方|夜)(?:から|は|も)'
    r'(?:(?:朝|昼|夕方|夜)から)?(?:ずっと|また)?'
    r'(?:(?:雨|雪|曇り|晴れ|小雨|大雨|快晴)(?:だ|だった|です|でした)?|'
    r'(?:暑|寒|涼し|暖か)(?:い|かった)(?:です)?)')
_SEASON_NOTE = re.compile(r'(?:(?:もうすぐ|そろそろ)(?:春|夏|秋|冬|梅雨)|'
                          r'(?:まだ|ようやく)?(?:春|夏|秋|冬|梅雨)[はが]始まったばかり)(?:だ|です)?')
_LOOKING_BACK = re.compile(
    r'(?:昨日|先週|先月|去年|昨年|一昨年|前の年)(?:の今頃|の今ごろ)?は、?'
    r'(?:(?:何をして|どうして)い?|どこにい)た(?:かな[ぁあ]?|んだろう|のだろう)')
_DIARY_CONTINUING_FEELING = re.compile(
    r'(?:最近|この頃|ここ数日|今日|昨日|今週|今朝)(?:は|も|から)?(?:ずっと|いつも|毎日)'
    + _SHORT_MEMO_STATE_PREDICATE)
_DIARY_PAIRED_CAPABILITY = re.compile(
    r'(?:できた|出来た|できなかった|出来なかった)こと(?:も|は)あ(?:る|った|ります|りました)')
_DIARY_SEQUENCE_PERMISSION = re.compile(
    r'(?:[一-龥々]{2,8}し|[一-龥々][ぁ-ん]{0,5}[いしっべめけせれ]|'
    r'[一-龥々][ぁ-ん]{0,2}[一-龥々][ぁ-ん]{0,3}なく)ても(?:いい|良い)(?:んだ|よね|と思う)?')
_DIARY_CALM_INTENT = re.compile(r'(?:焦ら|急が|慌て|無理せ)ずに(?:い|行)こう(?:かな)?')
_DIARY_STATE_CONTRAST = re.compile(
    r'(?:いっぱい|たくさん|十分|しっかり|ぐっすり|よく)(?:[一-龥々][ぁ-ん]{0,6}[ただ])のに'
    + _SHORT_MEMO_STATE_PREDICATE)
_DIARY_THANKS_AND_GREETING = re.compile(
    r'(?:昨日も今日も|今日も|今週も|今年も|いつも)ありがとう(?:ございました|ございます)?。'
    r'(?:明日|来週|来年|これから)もよろしく(?:お願いします)?')


_DIARY_INTERVAL_QUESTION = re.compile(
    r'(?:何(?:日|週間|[ヶかカ]月|年)ぶり|いつ以来)(?:だろうか?|かな[ぁあ]?|でしょうか?)')
_DIARY_BREAK = re.compile(
    r'(?:やっと|ようやく|久しぶりの|せっかくの|待ちに待った|(?:明日|今日|今週末)は)'
    r'(?:お?休み|休日|連休|週末|休暇)(?:だ|です)?')
_DIARY_ALONE = re.compile(
    r'(?:一人|ひとり)(?:でいるの|の時間)?[はもが](?:好き|楽|大事|大切)(?:だ|です)?')
_DIARY_COMPANY_WISH = re.compile(
    r'(?:でも|だけど|けれども?)、?(?:たまには|時々は?|今日[はも]|今は|今夜は)?、?'
    r'誰か(?:と(?:一緒に)?(?:話し|笑い|出かけ|過ごし|食事し)|に会い)たい'
    r'(?:な[ぁあ]?|です|(?:日|とき|時)もある)?')


def _diary_pair_in_context(first, last, closed):
    """Bind a fragment to its other half only within the same complete memo."""
    from piece_v2_expression import _REFERENCE

    if _DIARY_INTERVAL_QUESTION.fullmatch(first):
        # The second sentence identifies what the author is asking about.
        inversion = re.fullmatch(r'(?:こんなに|これほど)(?:ぐっすり|ゆっくり|思い切り)?'
                                 r'([一-龥々ぁ-ん]{2,16})のは', last)
        if not inversion or re.search(r'[がはも誰何]|(?:言|書|聞|話)われ', inversion[1]):
            return False
        return bool(_DIARY_PAST.fullmatch(inversion[1])
                    or re.fullmatch(r'(?:夢中|本気|真剣)になった|[一-龥々][ぁ-ん]{1,4}[しれ]た', inversion[1]))
    if _DIARY_BREAK.fullmatch(first):
        return bool(closed[1] and not _REFERENCE.search(last)
                    and re.search(r'(?:たくない|たい|よう)(?:な[あぁ]?|です|かな)?$', last))
    return bool(re.fullmatch(r'(?:今(?:日|夜|週)|朝から)(?:は|も)?、?(?:何もかも|全部|何だか)?'
                             r'(?:面倒くさい|面倒だ|めんどくさい|しんどい|だるい)', first)
                and closed[1] and re.fullmatch(rf'{_PLAN_HOW}?{_PLAN_VERB}(?:かな)?', last))


def _complete_diary_sequence(units, closed):
    """Read a complete memo as a sequence, keeping every sentence in its original slot."""
    from piece_v2_expression import _REFERENCE
    lines = [unit[:-1] for unit in units]
    # 誰かと話したい is a wish, not the reported speech と話した.
    if (len(units) == 2 and all(unit.endswith(('。', '！', '!')) for unit in units)
            and _DIARY_ALONE.fullmatch(lines[0]) and _DIARY_COMPANY_WISH.fullmatch(lines[1])):
        return tuple(lines)
    if any(not u.endswith(('。', '！', '!')) or _DIARY_OTHER_VOICE.search(u)
           or re.search(r'[「」『』？?]', u) for u in units):
        return ()
    text = '。'.join(lines)
    if _dated_diary_reflection(text) or _DIARY_THANKS_AND_GREETING.fullmatch(text):
        return tuple(lines)
    if len(lines) == 2:
        if _diary_pair_in_context(lines[0], lines[1], closed) or _state_concession(''.join(units)):
            return tuple(lines)
        if _unsettled_doubt('。'.join(lines)):
            return tuple(lines)
        # A concessive afterthought carries the time of the reflection.
        # It cannot stand on its own or be dropped from the candidate.
        if (_DIARY_SPOKEN_REGRET.fullmatch(lines[0])
                and re.fullmatch(r'今(?:さら|更)(?:だけど|ですけど|だけれども?)', lines[1])):
            return tuple(lines)
        if _DIARY_DAY_END.fullmatch(lines[0]) and _DIARY_NEXT_INTENT.fullmatch(lines[1]):
            return tuple(lines)
        # A short self-question needs the writer's own state beside it.
        # Neither the cause nor an answer is supplied by the editor.
        if (re.fullmatch(r'(?:なんで|どうして|なぜ)だろう', lines[0])
                and (_DIARY_CONTINUING_FEELING.fullmatch(lines[1]) or _SHORT_MEMO_STATE.fullmatch(lines[1]))):
            return tuple(lines)
        if (_DIARY_ACTIVITY_FEELING.fullmatch(lines[0])
                and re.fullmatch(r'(?:もう)?(?:少し|ちょっと)?(?:早く|遅く)' + _PLAN_VERB + r'(?:かな[あぁ]?)?', lines[1])):
            return tuple(lines)
        # 「AとB。両方…」 must name both alternatives. Neither a fragment
        # nor a detached evaluation can stand in for the whole comparison.
        if (re.fullmatch(r'(?:両方|どちら|どっち)も?(?:大事|大切|必要|好き)(?:だ|です)?', lines[1])
                and re.fullmatch(r'(?:し|やり|[一-龥々][いきぎしちびみりえけげせてねべめれ])たいことと、?'
                                 r'(?:やら|し|[一-龥々][かがさたなばまらわえけげせてねべめれ])'
                                 r'(?:なきゃ|なくちゃ|なければ)(?:いけない|ならない)こと', lines[0])):
            return tuple(lines)
    for i, (line, known) in enumerate(zip(lines, closed, strict=True)):
        if known:
            continue
        if i and line.startswith('それでも') and _state_concession(units[i-1] + units[i]):
            continue
        if _DIARY_CONTINUING_FEELING.fullmatch(line):
            continue
        if _REFERENCE.search(line):
            return ()
        if any(form.fullmatch(line) for form in (
                _DIARY_PAIRED_CAPABILITY, _DIARY_WEATHER, _SEASON_NOTE, _DIARY_STATE_CONTRAST)):
            continue
        if i == 0 and _DIARY_CALM_INTENT.fullmatch(line) and _DIARY_SEQUENCE_PERMISSION.fullmatch(lines[1]):
            continue
        if i and _LOOKING_BACK.fullmatch(line) and _SEASON_NOTE.fullmatch(lines[i - 1]):
            continue
        if i and (closed[i - 1] or _DIARY_CALM_INTENT.fullmatch(lines[i - 1])) and (
                re.fullmatch(r'自分でも(?:不思議|意外|驚き|びっくり)(?:だ|だった|です|でした)?', line)
                or _DIARY_SEQUENCE_PERMISSION.fullmatch(line)):
            continue
        if re.fullmatch(r'(?P<verb>[一-龥々][ぁ-ん]{0,6}[てで]も)(?P=verb)' + _SHORT_MEMO_STATE_PREDICATE, line):
            continue
        if (i == 0 and re.fullmatch(r'(?:ゆっくり|少しずつ|自分のペース)で(?:いい|良い)(?:んだ)?', line)
                and _SHORT_MEMO_PLAIN_END.search(lines[1])):
            continue
        # Only a following feeling gives a dated noun phrase a role here.
        if i == 0 and _DIARY_NEW_SETTING.fullmatch(line) and (
                _DIARY_COEXISTING_STATES.fullmatch(lines[1]) or _SHORT_MEMO_STATE.fullmatch(lines[1])):
            continue
        if _DIARY_COEXISTING_STATES.fullmatch(line) or _complete_diary_evaluation(line):
            continue
        return ()
    return tuple(lines)


def saved_original_short_memo_piece(source: PieceSourceSnapshot, *, require_single_thought=False,
                                    verbatim_blocks=None):
    """Retain a complete selected field, including an action-only entry."""
    from cocolon_meaning_experience_engine.piece_source import (
        _role_bindings, _saved_field_bounds, _selected_feeling_bindings,
    )
    from cocolon_meaning_experience_engine.piece_semantic_admission import PieceSemanticUnsupported
    from cocolon_meaning_experience_engine.piece_v1c import PieceArtifact
    from piece_v2_content_policy import ENVELOPES, check_existing_detectors, validate_candidate_text
    from piece_v2_contract import PieceContractError

    if type(source) is not PieceSourceSnapshot or source.saved_original_json is None:
        return None
    try:
        _, parts, fields = _saved_field_bounds(source)
        action_only = fields[0][0] == 'memo_action'
        selected = parts[0].strip()
        action = parts[1].strip() if len(fields) == 2 else ''
        paragraphs = tuple(line for raw in SAVED_PIECE_PARAGRAPH_BREAK.split(selected)
                           if (line := raw.strip()))
        single = _single_thought_arguments(selected, action=action) if not action_only else None
        if not paragraphs:
            return None
        if (not single and not action_only and selected == parts[0]
                and verbatim_blocks == (selected,) and _spoken_entry(selected, action)):
            single = (selected,)
        # A compound thought may be retained only as one unchanged memo.
        # No punctuation tolerance, omitted action, or inferred speaker.
        if (not single and not action_only and not action and selected == source.original_text
                and verbatim_blocks == (selected,)
                and _verbatim_diary(selected.removesuffix('。'), entire_memo=True)):
            single = (selected,)
        # A second, separately saved field must not turn a complete
        # thought into a fragment. Require exact selection, the whole
        # thought, and an independent account of every omitted event.
        separate = False
        if action and selected == parts[0] and verbatim_blocks == (selected,):
            # Check the same thought against a bare event if the only
            # overlap may be its time or pace. Still verify the entire
            # original action, its predicate and all its arguments below.
            bare = action[_ACTION_WHEN.match(action).end():]
            independent = single
            if not independent and bare and bare != action:
                independent = _single_thought_arguments(selected, action=bare)
            if independent or _verbatim_diary(selected.removesuffix('。')):
                separate = _separate_diary_action(source, selected, action, independent or (selected,))
        if separate and not single:
            single = (selected,)
        # Read each sentence independently, including the final one if the
        # author omitted its stop. The artifact keeps every original block.
        # A complete exclamation can precede or follow a line with an
        # omitted stop. Require a complete predicate even without the !.
        # The split is for grammar only: keep punctuation, spaces and
        # paragraph boundaries intact in the model and the saved text.
        units = tuple(sentence.strip() for line in paragraphs
                      for sentence in re.split(r'(?<=[。！!])(?!$)', line))
        sentences = tuple(re.sub(r'[！!]\Z', '', unit) for unit in units)
        if len(sentences) > ENVELOPES['short_essay'][2]:
            # Independent review, including a visual-only edit, reconstructs
            # the same display from the sealed original rather than the draft.
            if not action and not action_only and verbatim_blocks:
                diary = _saved_complete_diary(source, selected, parallel_only=True)
                if diary is not None and verbatim_blocks == diary.body_blocks:
                    return diary
            return None
        if not single and not action_only and verbatim_blocks == paragraphs:
            # A final return has no model slot. Allow it after a closed
            # diary only when every nonempty paragraph matches exactly.
            # Keep the saved source and its evidence offsets untouched.
            if (not action and len(fields) == 1
                    and selected == source.original_text.rstrip(' \t　\r\n')
                    and _verbatim_diary_lines(units)):
                single = units
            elif (action and selected == parts[0] and all(u.endswith(('。', '！', '!')) for u in units)
                  and (_verbatim_diary_lines(units, separate_action=True) or _diary_company_wish(selected)
                       or _dated_diary_beside_routine(selected, action))
                  and _separate_diary_action(source, selected, action, tuple(u[:-1] for u in units))):
                # A date in the other field is not a reason to discard a
                # complete diary. Check every event against the whole memo.
                separate = True
                single = units
        if not action and not action_only and not single and len(sentences) < 2:
            return None
        # A stop ends a sentence, not the whole diary. In this fallback
        # require independent acceptance of every closed thought. Do not
        # use the more permissive missing-stop rules on rejected prose.
        closed = ()
        if not single and (require_single_thought or all(line.endswith('。') for line in paragraphs)):
            if action_only or len(units) < 2:
                return None
            closed = tuple(_complete_single_thought(unit)
                           or _diary_predicate(unit, previous=units[i - 1] if i else '', adjacent=action)
                           for i, unit in enumerate(units))
            if not action and not all(closed):
                closed = _complete_diary_sequence(units, closed)
            if not closed or not all(closed):
                return None
        if action_only:
            if len(sentences) == 1 or not all(_complete_action_sentence(s) for s in sentences):
                # For a newly supported account recheck *every* line and
                # paragraph, allowing only a model-added final full stop.
                if (not verbatim_blocks or len(verbatim_blocks) != len(paragraphs)
                        or any(draft not in (written, written + '。') for draft, written
                               in zip(verbatim_blocks, paragraphs, strict=True))
                        or not all(_retained_action_sentence(s) for s in sentences)):
                    return None
        else:
            # Use one grammar for the selected thought. Prove separately
            # that every sentence in an unselected action can stay out.
            arguments = single or closed or tuple(
                _short_memo_written_argument(sentence, thought=True, memo_only=True)
                or _diary_predicate(sentence, previous=sentences[i - 1] if i else '', adjacent=action)
                for i, sentence in enumerate(sentences))
            if len(arguments) >= 2 and all(arguments[:-1]) and not arguments[-1]:
                plan_stem = _diary_plan_after(*sentences[-2:])
                if plan_stem:
                    arguments = (*arguments[:-1], plan_stem)
            if not all(arguments) and (action or not _complete_short_diary_pair(sentences, arguments)):
                arguments = _linked_thought_arguments(units, arguments)
                if not arguments:
                    return None
            if action and not separate and not _independent_short_memo_action(source, selected, action, arguments):
                return None
        if _role_bindings(selected):
            return None
        _selected_feeling_bindings(source, (), ())
        check_existing_detectors(source.original_text)
        text = '\n\n'.join(paragraphs)
        artifact = PieceArtifact(paragraphs, text, hashlib.sha256(text.encode()).hexdigest(),
                                 'short_essay', ('short_essay',))
        validate_candidate_text(artifact.content_payload())
        return artifact
    except (PieceContractError, PieceSemanticUnsupported):
        return None


def saved_original_adjusted_piece(source: PieceSourceSnapshot, text: str):
    """Package the exact deterministic projection of a current original."""
    from cocolon_meaning_experience_engine.piece_source import (
        _saved_field_bounds, _selected_feeling_bindings,
    )
    from cocolon_meaning_experience_engine.piece_v1c import PieceArtifact
    from piece_v2_content_policy import check_existing_detectors, validate_candidate_text
    from piece_v2_safe_transform import review_piece_source_text

    if type(source) is not PieceSourceSnapshot or source.saved_original_json is None:
        raise unavailable('saved_original_projection_invalid')
    _saved_field_bounds(source)
    _selected_feeling_bindings(source, (), ())
    if type(text) is not str or not text or text == source.original_text:
        raise unavailable('saved_original_adjustment_invalid')
    if review_piece_source_text(text).decision != 'unchanged':
        raise unavailable('existing_safety_detector')
    check_existing_detectors(text)
    artifact = PieceArtifact(tuple(text.split('\n\n')), text, hashlib.sha256(text.encode()).hexdigest(),
                             'short_essay', ('short_essay',))
    validate_candidate_text(artifact.content_payload())
    return artifact
