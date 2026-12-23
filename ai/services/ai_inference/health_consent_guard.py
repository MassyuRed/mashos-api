"""Server-side health consent: fail closed; never trust client-provided state.

A request or job must bind its verified owner before sending user data to a
model. Each outbound call re-reads the current consent without caching it.
"""
from contextvars import ContextVar
from uuid import UUID

from supabase_client import sb_post_rpc

_owner = ContextVar('health_consent_owner', default=None)
_withdrawn_owner = ContextVar('health_consent_withdrawn_owner', default=None)


class ConsentUnavailable(Exception):
    pass


class ConsentRequired(Exception):
    pass


def bind_owner(user_id, version, revision):
    if withdrawal_limited():
        raise ConsentRequired()
    try:
        uid = str(UUID(user_id))
    except (ValueError, TypeError, AttributeError):
        raise ConsentUnavailable() from None
    if type(version) is not str or not version or type(revision) is not int or revision < 1:
        raise ConsentRequired()
    return _owner.set((uid, version, revision))


def reset_owner(token):
    _owner.reset(token)


def withdrawal_limited():
    return _withdrawn_owner.get() is not None


def bind_withdrawn_owner(user_id, version, revision):
    try:
        uid = str(UUID(user_id))
    except (ValueError, TypeError, AttributeError):
        raise ConsentUnavailable() from None
    if _owner.get() is not None or type(version) is not str or not version or type(revision) is not int or revision < 1:
        raise ConsentRequired()
    return _withdrawn_owner.set((uid, version, revision))


def reset_withdrawn_owner(token):
    _withdrawn_owner.reset(token)


async def read_withdrawn_access(user_id):
    """Independent permission to manage saved data, never a processing grant."""
    try:
        uid = str(UUID(user_id))
        response = await sb_post_rpc('emlis_server_withdrawn_access', {'p_user_id': uid}, timeout=8.0)
        if response.status_code != 200:
            raise ValueError('rpc failed')
        value = response.json()
        if (type(value) is not dict or set(value) != {'version', 'revision', 'withdrawn'}
                or type(value['revision']) is not int or value['revision'] < 0
                or type(value['withdrawn']) is not bool
                or (value['version'] is not None and (type(value['version']) is not str or not value['version']))
                or (value['withdrawn'] and (value['version'] is None or value['revision'] < 2))):
            raise ValueError('invalid withdrawal receipt')
        return value
    except Exception:
        raise ConsentUnavailable() from None


async def read_current_consent(user_id):
    """Read a verified target's state without changing the bound request owner."""
    try:
        uid = str(UUID(user_id))
        response = await sb_post_rpc('emlis_server_health_consent', {'p_user_id': uid}, timeout=8.0)
        if response.status_code != 200:
            raise ValueError('rpc failed')
        value = response.json()
        if (type(value) is not dict or set(value) != {'version', 'revision', 'granted'}
                or type(value['revision']) is not int or value['revision'] < 0
                or type(value['granted']) is not bool
                or (value['version'] is not None and (type(value['version']) is not str or not value['version']))
                or (value['granted'] and (value['version'] is None or value['revision'] == 0))):
            raise ValueError('invalid receipt')
        return value
    except Exception:
        raise ConsentUnavailable() from None


async def require_consent(user_id=None):
    # No management-route operation may become a processing operation, even
    # if a concurrent regrant changes the latest database receipt.
    if withdrawal_limited():
        raise ConsentRequired()
    pinned = _owner.get()
    uid = user_id or (pinned[0] if pinned else None)
    try:
        uid = str(UUID(uid))
        if pinned and uid != pinned[0]:
            raise ValueError('consent owner mismatch')
    except Exception:
        raise ConsentUnavailable() from None
    value = await read_current_consent(uid)
    if not value['granted'] or (pinned and (value['version'], value['revision']) != pinned[1:]):
        raise ConsentRequired()
    return value

async def require_bound_consent(user_id):
    if not _owner.get():
        raise ConsentRequired()
    return await require_consent(user_id)
