"""Account-bound gate for app API traffic; opt-out requires explicit routes."""
import re

from starlette.datastructures import Headers
from starlette.responses import JSONResponse

from emlis_private_access import _ADMIN_ROUTES, _PROBES, _SERVICE_ROUTES
from health_consent_guard import ConsentRequired, ConsentUnavailable, bind_owner, reset_owner, require_consent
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
            receipt = await require_consent(owner)
            token = bind_owner(owner, receipt['version'], receipt['revision'])
        except ConsentRequired:
            return await _error(403, 'health_consent_required')(scope, receive, send)
        except Exception:
            return await _error(503, 'Unavailable')(scope, receive, send)
        try:
            await self.app(scope, receive, send)
        finally:
            reset_owner(token)
