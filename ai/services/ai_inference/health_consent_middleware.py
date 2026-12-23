"""Account-bound gate for app API traffic; opt-out requires explicit routes."""
import re

from starlette.datastructures import Headers
from starlette.responses import JSONResponse

from emlis_private_access import _ADMIN_ROUTES, _PROBES, _SERVICE_ROUTES
from health_consent_guard import (
    ConsentRequired, bind_owner, reset_owner, require_consent,
    read_withdrawn_access, bind_withdrawn_owner, reset_withdrawn_owner,
)
from supabase_auth_token_cache import resolve_user_id_verified_fresh

# Consent itself is handled by Supabase RPC. Deletion and subscription control
# remain available independently of health consent; their own auth remains in force.
_EXEMPT = _ADMIN_ROUTES | _PROBES | _SERVICE_ROUTES | {
    ('POST', '/account/delete'),
    # These routes return a static 410 notice; they have no data access.
    ('GET', '/ranking/emotions'), ('GET', '/ranking/emotions/self'),
    ('GET', '/nexus/emotion-ranking'),
    ('GET', '/ranking/input_length'), ('GET', '/ranking/login_streak'),
    ('GET', '/ranking/piece_views'), ('GET', '/ranking/piece_resonances'),
    ('GET', '/ranking/mymodel_resonances'), ('GET', '/ranking/mymodel_used'),
    ('GET', '/ranking/mymodel_questions'), ('GET', '/ranking/mymodel_discoveries'),
    ('DELETE', '/account/web-push/subscriptions'),
    ('GET', '/public/profile/by-share-code'),
    ('GET', '/public/profile/by-friend-code'),
    # PATCH itself enforces the tutorial-only exception inside the handler.
    ('GET', '/account/profile/me'),
    ('PATCH', '/account/profile/me'),
    ('GET', '/subscription/me'),
    ('GET', '/subscription/bootstrap'),
    ('POST', '/subscription/downgrade-to-free'),
    ('GET', '/subscription/web/status'),
    ('GET', '/subscription/web/cancellation'),
    ('POST', '/subscription/web/cancellation'),
    ('POST', '/subscription/web/portal'),
}


# Exact private management routes, not a path-prefix exemption. The handlers
# keep their own authentication, owner filtering and operation validation.
_UUID = r'(?i:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})'


def _withdrawal_allowed(method, path):
    if path == '/emotion/history/search':
        return method in ('GET', 'POST')   # read-only; handler rejects free text
    if path == '/emotion/piece/history':
        return method == 'GET'
    if method == 'DELETE' and re.fullmatch('/emotion/history/' + _UUID, path):
        return True
    if method == 'GET' and re.fullmatch('/emlis/threads/by-input/' + _UUID, path):
        return True
    return bool(method in ('GET', 'DELETE') and
                re.fullmatch('/emotion/piece/(?:piece:)?' + _UUID, path))


def _error(status, detail):
    return JSONResponse({'detail': detail}, status_code=status,
                        headers={'Cache-Control': 'private, no-store', 'Vary': 'Authorization'})


class HealthConsentMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if (scope['type'] != 'http' or scope['method'] == 'OPTIONS'
                or (scope['method'], scope['path']) in _EXEMPT):
            return await self.app(scope, receive, send)
        values = Headers(scope=scope).getlist('authorization')
        bearer = (re.fullmatch(r'(?i:Bearer) +([A-Za-z0-9._~+/-]+=*)', values[0])
                  if len(values) == 1 else None)
        if not bearer:
            return await _error(401, 'Unauthorized')(scope, receive, send)
        try:
            owner = await resolve_user_id_verified_fresh(bearer[1])
            if not owner:
                return await _error(401, 'Unauthorized')(scope, receive, send)
            try:
                receipt = await require_consent(owner)
            except ConsentRequired:
                if not _withdrawal_allowed(scope['method'], scope['path']):
                    raise
                receipt = await read_withdrawn_access(owner)
                if not receipt['withdrawn']:
                    raise ConsentRequired()
                token = bind_withdrawn_owner(owner, receipt['version'], receipt['revision'])
                reset = reset_withdrawn_owner
            else:
                token = bind_owner(owner, receipt['version'], receipt['revision'])
                reset = reset_owner
        except ConsentRequired:
            return await _error(403, 'health_consent_required')(scope, receive, send)
        except Exception:
            return await _error(503, 'Unavailable')(scope, receive, send)
        try:
            await self.app(scope, receive, send)
        finally:
            reset(token)
