"""Owner-selected substitutions. Never accept client-authored Piece text.

Offsets refer to the single immutable string the browser displayed. The private
draft/normal save contain only the resulting work and standard source lineage.
No ranges, selected strings or replacement history are public fields.
"""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
import unicodedata

from piece_v2_contract import PieceContractError, canonical_json_bytes
from piece_v2_store import _hash, _positive, _preview_content, _uuid

REPLACEMENTS = frozenset(('○○', '友人', '家族', '知人', 'ある人', 'ある場所', 'ある日', '…'))


def _fail(code='PIECE_REQUEST_INVALID'):
    raise PieceContractError(code) from None


def validate_selection(change):
    if type(change) is not dict:
        _fail()
    keys = {'kind', 'text_hash', 'ranges'}
    if change.get('kind') in ('preview', 'saved'):
        keys.update(('id', 'version'))
        if _uuid(change.get('id')) != change.get('id'):
            _fail()
        _positive(change.get('version'))
    elif change.get('kind') != 'memo':
        _fail()
    if set(change) != keys:
        _fail()
    _hash(change['text_hash'])
    spans = change['ranges']
    if type(spans) is not list or not 1 <= len(spans) <= 64:
        _fail()
    prior = 0
    for item in spans:
        if (type(item) is not dict or set(item) != {'start', 'end', 'replacement'}
                or type(item['start']) is not int or type(item['end']) is not int
                or not prior <= item['start'] < item['end'] <= 2**31-1
                or type(item['replacement']) is not str or item['replacement'] not in REPLACEMENTS):
            _fail()
        prior = item['end']


def _boundary(text, i):
    # An emoji, its modifier, and connected emoji must stay together.
    if i == 0 or i == len(text):
        return True
    char = text[i]
    if (unicodedata.category(char).startswith('M') or char in '\u200d\uff9e\uff9f'
            or text[i-1] == '\u200d' or 0x1F3FB <= ord(char) <= 0x1F3FF
            or 0xE0020 <= ord(char) <= 0xE007F):
        return False
    if 0x1F1E6 <= ord(char) <= 0x1F1FF:
        j = i
        while j and 0x1F1E6 <= ord(text[j-1]) <= 0x1F1FF:
            j -= 1
        return (i-j) % 2 == 0
    return True


def replace_selected(text, change):
    validate_selection(change)
    if sha256(text.encode()).hexdigest() != change['text_hash']:
        _fail('PIECE_HASH_MISMATCH')
    positions = {0: 0}
    offset = 0
    for i, char in enumerate(text, 1):
        offset += 2 if ord(char) > 0xFFFF else 1
        positions[offset] = i
    pieces = []
    selected = []
    stop = 0
    for item in change['ranges']:
        start, end = (positions.get(item[k]) for k in ('start', 'end'))
        if (start is None or end is None or not _boundary(text, start) or not _boundary(text, end)
                or not text[start:end].strip() or item['replacement'] == text[start:end]):
            _fail()
        selected.append((start, end))
        pieces.extend((text[stop:start], item['replacement']))
        stop = end
    pieces.append(text[stop:])
    output = ''.join(pieces)
    if output == text:
        _fail()
    from piece_v2_submitted_note import unmasked_companion
    if unmasked_companion(text, selected):
        _fail('PIECE_SAFETY_UNAVAILABLE')
    return output


async def load_basis(owner, change, load_record):
    """An owner's saved or active preview only, never a public feed projection."""
    from piece_v2_preview_service import _REPLAY_COLUMNS
    row = await load_record(owner, change['id'])
    if (type(row) is not dict or row.get('owner_user_id') != owner
            or row.get('id') != change['id'] or row.get('piece_contract_version') != 'piece.record.v2'):
        _fail('PIECE_NOT_FOUND')
    if set(row) != set(_REPLAY_COLUMNS):
        _fail('PIECE_TEMPORARILY_UNAVAILABLE')
    row = json.loads(canonical_json_bytes(row))
    draft = change['kind'] == 'preview'
    if row['lifecycle_status'] != ('preview_draft' if draft else 'saved'):
        _fail('PIECE_CONFLICT')
    if row['visibility_scope'] not in (('private',) if draft else ('public', 'private')):
        _fail('PIECE_NOT_FOUND')
    if _positive(row['preview_revision' if draft else 'row_version']) != change['version']:
        _fail('PIECE_CONFLICT')
    if draft:
        expiry = datetime.fromisoformat(row['expires_at'].replace('Z', '+00:00'))
        if expiry <= datetime.now(timezone.utc):
            _fail('PIECE_PREVIEW_EXPIRED')
    if row['piece_text_hash'] != change['text_hash']:
        _fail('PIECE_HASH_MISMATCH')
    if row['safety_state'] not in ('ready', 'adjusted'):
        _fail('PIECE_SAFETY_UNAVAILABLE')
    _preview_content(dict(row, eligible_formats=row['preview_eligible_formats']))
    return row


async def bind_request(raw, owner):
    """Recover source identity on the server. No client choice for a Piece copy."""
    from piece_v2_preview_service import _load_owned_preview_for_replay, _source_ref_from_lineage
    change = raw['redaction']
    validate_selection(change)
    if change['kind'] == 'memo':
        return raw
    if set(raw) != {'requested_format', 'visual_selection', 'redaction'}:
        _fail()
    row = await load_basis(owner, change, _load_owned_preview_for_replay)
    return dict(raw, source_ref=_source_ref_from_lineage(row['source_lineage']))


def checked_copy(handoff, change, row):
    """Recompute the whole permitted edit from a server-held version, then screen it."""
    from cocolon_meaning_experience_engine.piece_v1c import PieceArtifact
    from piece_v2_preview_service import (_canonical_handoff_lineage, _current_stored_format,
                                           _project_handoff_source, PieceSavedHandoff)
    from piece_v2_content_policy import validate_candidate_text
    from piece_v2_submitted_note import _clear, private_piece_disclosure
    from piece_v2_safety_review import _scan
    if change['kind'] == 'memo':
        if row is not None or type(handoff) is not PieceSavedHandoff:
            _fail('PIECE_SOURCE_NOT_ELIGIBLE')
        text = _project_handoff_source(handoff).original_text.replace('\r\n', '\n').replace('\r', '\n')
    else:
        if (row is None or row['source_lineage'] != _canonical_handoff_lineage(handoff)
                or row['owner_user_id'] != handoff.original.authenticated_owner_id):
            _fail('PIECE_CONFLICT')
        _current_stored_format(row, handoff.original.subscription_tier)
        text = row['piece_text']
    output = replace_selected(text, change)
    # A single canonical text, no model rewrite even on partial selection.
    blocks = tuple(output.split('\n\n', 2))
    if not all(x.strip() for x in blocks):
        blocks = (output,)
    artifact = PieceArtifact(blocks, output, sha256(output.encode()).hexdigest(),
                             'short_essay', ('short_essay',))
    try:
        # Count the full visible text. Single line breaks in the owner's
        # memo are retained verbatim in the actual content, not reflowed.
        validate_candidate_text(dict(artifact.content_payload(),
                                     body_blocks=[x.replace('\n', ' ') for x in blocks]))
    except PieceContractError:
        _fail('PIECE_FORMAT_NOT_ELIGIBLE')
    try:
        if (private_piece_disclosure(output) or _scan(output) or not _clear(output)
                or not _clear(''.join(output.split()), line_view=output)):
            _fail('PIECE_SAFETY_UNAVAILABLE')
    except PieceContractError:
        _fail('PIECE_SAFETY_UNAVAILABLE')
    return artifact
