"""Server-side health consent: fail closed; never trust client-provided state.

A request or job must bind its verified owner before sending user data to a
model. Each outbound call re-reads the current consent without caching it.
"""
from contextvars import ContextVar
from uuid import UUID

from supabase_client import sb_post_rpc

_owner = ContextVar('health_consent_owner', default=None)


class ConsentUnavailable(Exception):
    pass


class ConsentRequired(Exception):
    pass


def bind_owner(user_id):
    try:
        uid = str(UUID(user_id))
    except (ValueError, TypeError, AttributeError):
        raise ConsentUnavailable() from None
    return _owner.set(uid)


def reset_owner(token):
    _owner.reset(token)


async def require_consent(user_id=None):
    uid = user_id or _owner.get()
    try:
        uid = str(UUID(uid))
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
    except Exception:
        raise ConsentUnavailable() from None
    if not value['granted']:
        raise ConsentRequired()
    return value
