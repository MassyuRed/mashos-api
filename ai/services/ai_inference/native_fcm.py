"""Only fixed, non-identifying FCM diagnostics may reach queue history."""
from hashlib import sha256
from logging import getLogger

import httpx

_FCM = "type.googleapis.com/google.firebase.fcm.v1.FcmError"
_CODES = {
    (404, "UNREGISTERED"): "unregistered",
    (403, "SENDER_ID_MISMATCH"): "sender_id_mismatch",
    (401, "THIRD_PARTY_AUTH_ERROR"): "third_party_auth",
    (400, "INVALID_ARGUMENT"): "invalid_argument",
    (429, "QUOTA_EXCEEDED"): "quota",
    (500, "INTERNAL"): "internal",
    (503, "UNAVAILABLE"): "unavailable",
}
_HTTP = {400: "bad_request", 401: "unauthorized", 403: "forbidden", 404: "not_found",
         413: "oversize", 429: "rate_limited", 500: "internal", 503: "unavailable"}
_KNOWN = set(_CODES.values()) | set(_HTTP.values()) | {
    "connect", "timeout", "transport", "other_http", "unknown", "oauth_error", "no_project_id",
    "no_credentials", "disabled",
}


def rejection(response):
    """Never infer invalid registration from HTTP status, text or age alone."""
    status = response.status_code
    try:
        error = response.json()["error"]
        details = error["details"]
        if type(details) is list and error.get("code", status) == status:
            codes = [d.get("errorCode") for d in details if type(d) is dict and d.get("@type") == _FCM]
            if len(codes) == 1 and type(codes[0]) is str and (status, codes[0]) in _CODES:
                return _CODES[status, codes[0]]
    except Exception:
        pass
    return _HTTP.get(status, "other_http")


def connection_failure(exc):
    if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)):
        return "connect"
    return "timeout" if isinstance(exc, httpx.TimeoutException) else "transport"


class FcmFailure(RuntimeError):
    def __init__(self, reason):
        self.reason = reason if type(reason) is str and reason in _KNOWN else "unknown"
        self.terminal = self.reason in {"unregistered", "sender_id_mismatch", "invalid_argument", "oversize"}
        super().__init__("native_fcm_" + self.reason)


async def retire(user_id, token):
    """Atomically forget only the rejected installation, never a replacement."""
    from supabase_client import sb_post_rpc
    try:
        response = await sb_post_rpc("emlis_retire_unregistered_fcm", {
            "p_owner": user_id, "p_digest": sha256(token.encode()).hexdigest(),
        }, timeout=5.0)
        if response.status_code == 200 and type(response.json()) is bool:
            return response.json()
    except Exception:
        pass
    # A failed or superseded cleanup never permits another attempt at this job.
    getLogger(__name__).warning("FCM registration cleanup unavailable")
    return False
