"""Private Q2 store. One RPC is one short Postgres transaction; no retries.

The caller supplies a verified user ID, never an ID from a request body.
No exception includes PostgREST response text or a source-bearing payload.
"""
from __future__ import annotations

import copy
from uuid import UUID

import httpx
from supabase_client import sb_post_rpc


_MISSING_RPC = object()


class ThreadStoreError(Exception):
    def __init__(self, code: str, status: int = 503, *, transient: bool = False):
        super().__init__(code)
        self.code, self.status, self.transient = code, status, transient


class EmlisThreadStore:
    _initial_lease_token = None

    def for_initial_job(self, token):
        """Bind every write by this worker to its lease, without mutating the shared reader."""
        try:
            lease = UUID(token) if isinstance(token, str) else None
        except ValueError:
            lease = None
        if not lease or not lease.int:
            raise ThreadStoreError("invalid_initial_lease", 409)
        scoped = copy.copy(self)
        scoped._initial_lease_token = str(lease)
        return scoped

    async def _rpc(self, name, payload, *, allow_missing=False, timeout=8.0):
        try:
            response = await sb_post_rpc(name, payload, timeout=timeout)
        except (httpx.TransportError, httpx.TimeoutException):
            raise ThreadStoreError("save_result_unknown") from None
        if response.status_code >= 300:
            try:
                code = response.json().get("code", "")
            except (ValueError, AttributeError):
                code = ""
            if allow_missing and response.status_code == 404 and code == 'PGRST202':
                return _MISSING_RPC
            if code == "P0002":
                raise ThreadStoreError("thread_unavailable", 404)
            if code in {"40001", "23505", "23503"}:
                raise ThreadStoreError("thread_conflict", 409)
            # Only explicit DB rollback/unavailability codes prove retryability.
            # A generic 5xx or timeout can be a successful commit with lost ACK.
            if code in {"57P01", "57P02", "57P03", "53300"}:
                raise ThreadStoreError("storage_temporarily_unavailable", transient=True)
            raise ThreadStoreError("save_result_unknown")
        try:
            return response.json()
        except ValueError:
            raise ThreadStoreError("save_result_unknown") from None

    async def read(self, user_id, *, input_id=None, thread_id=None):
        result = await self._rpc("emlis_thread_read", {
            "p_user_id": user_id, "p_input_id": input_id, "p_thread_id": thread_id})
        if not isinstance(result, dict):
            raise ThreadStoreError("thread_unavailable", 404)
        return result

    async def read_history(self, user_id, *, input_id):
        result = await self._rpc('emlis_thread_history_read', {
            'p_user_id': user_id, 'p_input_id': input_id}, allow_missing=True)
        if result is _MISSING_RPC:
            return await self.read(user_id, input_id=input_id)
        if not isinstance(result, dict):
            raise ThreadStoreError('thread_unavailable', 404)
        return result

    async def read_piece_source(self, user_id, *, input_id):
        result = await self._rpc('piece_emlis_source_read_v2', {
            'p_user_id': user_id, 'p_input_id': input_id}, allow_missing=True, timeout=16.0)
        if result is _MISSING_RPC:
            # The previous path remains valid during migration/schema-cache rollout.
            return await self.read(user_id, input_id=input_id)
        if not isinstance(result, dict):
            raise ThreadStoreError('save_result_unknown')
        return result

    async def context(self, user_id, input_id):
        result = await self._rpc("emlis_thread_context", {"p_user_id":user_id,"p_input_id":input_id})
        if not isinstance(result, dict):
            raise ThreadStoreError("thread_unavailable",404)
        return result

    async def related_context(self, user_id, input_id, *, context_guards=None):
        result = await self._rpc('emlis_thread_related_context', {
            'p_user_id': user_id, 'p_input_id': input_id, 'p_context_guards': context_guards})
        if not isinstance(result, dict):
            raise ThreadStoreError('thread_unavailable', 404)
        return result

    async def commit(self, user_id, snapshot, next_state, events, *, finishing_attempt=None):
        old = snapshot.get("thread") or {}
        payload = {
            "p_user_id": user_id, "p_input_id": snapshot["original"]["id"],
            "p_thread_id": next_state["id"], "p_expected_revision": old.get("revision", 0),
            "p_source_snapshot": snapshot["original"], "p_access_tier": snapshot["tier"],
            "p_next": next_state, "p_events": events, "p_finishing_attempt": finishing_attempt}
        rpc = "emlis_thread_commit"
        if self._initial_lease_token is not None:
            rpc = "emlis_cloud_commit"
            payload["p_lease_token"] = self._initial_lease_token
        result = await self._rpc(rpc, payload)
        if not isinstance(result, dict) or not result.get("thread"):
            raise ThreadStoreError("save_result_unknown")
        return result
