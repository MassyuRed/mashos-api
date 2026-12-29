from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from api_contract_registry import (
    API_CONTRACT_POLICY_VERSION,
    contract_ids,
    contract_route_keys,
    get_contract_entry,
    iter_public_api_contracts,
)

REQUIRED_PUBLIC_V1_ROUTE_KEYS = {
    ('GET', '/app/bootstrap'),
    ('GET', '/app/startup'),
    ('GET', '/home/state'),
    ('POST', '/emotion/submit'),
    ('GET', '/emotion/reflection/quota'),
    ('POST', '/emotion/reflection/preview'),
    ('POST', '/emotion/reflection/publish'),
    ('POST', '/emotion/reflection/cancel'),
    ('GET', '/input/summary'),
    ('GET', '/account/profile/me'),
    ('GET', '/account/display-name/availability'),
    ('PATCH', '/account/profile/me'),
    ('POST', '/account/delete'),
    ('GET', '/account/profile'),
    ('GET', '/account/id-search'),
    ('GET', '/account/visibility/me'),
    ('PATCH', '/account/visibility/me'),
    ('GET', '/account/status'),
    ('GET', '/account/profile-create'),
    ('GET', '/friends/feed'),
    ('GET', '/friends/manage'),
    ('GET', '/friends/unread-status'),
    ('POST', '/friends/unread/read-feed'),
    ('POST', '/friends/unread/read-requests'),
    ('GET', '/emotion-log/feed'),
    ('GET', '/emotion-log/unread-status'),
    ('POST', '/emotion-log/unread/read-feed'),
    ('GET', '/report-reads/status'),
    ('POST', '/report-reads/mark'),
    ('GET', '/report-reads/myweb-unread-status'),
    ('GET', '/myweb/home-summary'),
    ('GET', '/myweb/reports/{report_id}/weekly-days'),
    ('GET', '/myprofile/reports/history'),
    ('GET', '/myprofile/latest/status'),
    ('GET', '/myprofile/reports/{report_id}'),
    ('DELETE', '/emotion/history/{emotion_id}'),
    ('GET', '/myprofile/follow-list'),
    ('GET', '/mymodel/qna/detail'),
    ('GET', '/mymodel/qna/echoes/history'),
    ('GET', '/mymodel/qna/discoveries/history'),
    ('POST', '/activity/login'),
    ('GET', '/deep-insight'),
    ('PATCH', '/deep-insight/theme-notification'),
    ('POST', '/deep-insight/questions'),
    ('GET', '/deep-insight/questions/{question_id}'),
    ('POST', '/deep-insight/answers'),
    ('GET', '/notices/current'),
    ('GET', '/notices/history'),
    ('POST', '/notices/read'),
    ('POST', '/notices/popup-seen'),
    ('GET', '/report-distribution/settings'),
    ('PATCH', '/report-distribution/settings'),
    ('GET', '/emotion/history/search'),
    ('POST', '/emotion/history/search'),
    ('POST', '/emotion/secret'),
    ('POST', '/friends/request'),
    ('POST', '/friends/requests/{request_id}/accept'),
    ('POST', '/friends/requests/{request_id}/reject'),
    ('POST', '/friends/requests/{request_id}/cancel'),
    ('POST', '/friends/remove'),
    ('GET', '/friends/notification-settings'),
    ('POST', '/friends/notification-settings/{friend_user_id}'),
    ('GET', '/emotion-notifications/settings'),
    ('POST', '/emotion-notifications/settings/{friend_user_id}'),
    ('GET', '/global_summary'),
    ('GET', '/profile-create/questions'),
    ('POST', '/profile-create/answers'),
    ('POST', '/mymodel/infer'),
    ('GET', '/mymodel/qna/discoveries/reflections'),
    ('GET', '/mymodel/qna/echoes/reflections'),
    ('GET', '/mymodel/qna/list'),
    ('GET', '/mymodel/qna/unread'),
    ('GET', '/mymodel/qna/unread-status'),
    ('POST', '/mymodel/qna/view'),
    ('POST', '/mymodel/qna/resonance'),
    ('POST', '/mymodel/qna/echoes/submit'),
    ('POST', '/mymodel/qna/echoes/delete'),
    ('POST', '/mymodel/qna/discoveries/submit'),
    ('POST', '/mymodel/qna/discoveries/delete'),
    ('GET', '/mymodel/recommend/users'),
    ('POST', '/myprofile/follow'),
    ('GET', '/myprofile/follow-requests/incoming'),
    ('GET', '/myprofile/follow-requests/outgoing'),
    ('POST', '/myprofile/follow-request/cancel'),
    ('POST', '/myprofile/follow-requests/approve'),
    ('POST', '/myprofile/follow-requests/reject'),
    ('GET', '/myprofile/follow-stats'),
    ('POST', '/myprofile/unfollow'),
    ('POST', '/myprofile/remove-follower'),
    ('POST', '/myprofile/monthly/ensure'),
    ('GET', '/myweb/reports/ready'),
    ('POST', '/myweb/reports/ensure'),
    ('GET', '/ranking/emotions'),
    ('GET', '/ranking/input_count'),
    ('GET', '/ranking/input_length'),
    ('GET', '/ranking/login_streak'),
    ('GET', '/ranking/mymodel_questions'),
    ('GET', '/ranking/mymodel_resonances'),
    ('GET', '/ranking/mymodel_discoveries'),
    ('GET', '/nexus/emotion-log'),
    ('GET', '/nexus/emotion-ranking'),
    ('GET', '/subscription/bootstrap'),
    ('GET', '/subscription/me'),
    ('GET', '/subscription/test-checkout'),
    ('POST', '/subscription/update'),
}


# The default v1 registry retains old contract IDs. Only these exact methods
# and paths are retired outside OpenAPI. Deprecated, still active aliases
# remain subject to the same schema checks as new entries.
GONE_ROUTES = {
    "GET /analysis/reports/ready",
    "GET /analysis/reports/{report_id}",
    "GET /analysis/reports/{report_id}/weekly-days",
    "POST /analysis/reports/ensure",
    "POST /follow/remove",
    "POST /follow/request",
    "POST /follow/requests/{request_id}/accept",
    "POST /follow/requests/{request_id}/cancel",
    "POST /follow/requests/{request_id}/reject",
    "POST /friends/remove",
    "POST /friends/request",
    "POST /friends/requests/{request_id}/accept",
    "POST /friends/requests/{request_id}/cancel",
    "POST /friends/requests/{request_id}/reject",
    "GET /global_summary",
    "POST /mymodel/infer",
    "GET /mymodel/qna/detail",
    "GET /mymodel/qna/echoes/history",
    "GET /mymodel/qna/echoes/reflections",
    "GET /mymodel/qna/list",
    "GET /mymodel/qna/unread",
    "GET /mymodel/qna/unread-status",
    "POST /mymodel/qna/echoes/delete",
    "POST /mymodel/qna/echoes/submit",
    "POST /mymodel/qna/resonance",
    "POST /mymodel/qna/view",
    "GET /myweb/reports/ready",
    "GET /myweb/reports/{report_id}/weekly-days",
    "POST /myweb/reports/ensure",
    "GET /piece/detail",
    "GET /piece/library",
    "GET /piece/resonances/history",
    "GET /piece/resonances/pieces",
    "GET /piece/unread",
    "GET /piece/unread-status",
    "POST /piece/resonance",
    "POST /piece/resonances/delete",
    "POST /piece/resonances/submit",
    "POST /piece/view",
    "GET /report-distribution/settings",
    "PATCH /report-distribution/settings",
    "GET /report-reads/myweb-unread-status",
}
REMOVED_DRAFT_ALIASES = {
    "POST /emotion/reflection/publish",
    "POST /emotion/reflection/cancel",
}


def _published_contracts():
    registered = {f"{entry.method} {entry.path}" for entry in iter_public_api_contracts()}
    return registered - GONE_ROUTES - REMOVED_DRAFT_ALIASES


@pytest.fixture(scope="module")
def application_routes():
    """Read the production route contract without sharing pytest module state."""

    root = Path(__file__).resolve().parents[2]
    service_root = root / "services" / "ai_inference"
    script = """
import asyncio
import json
import sys

from fastapi import HTTPException, routing
import app as app_module

routes = {}
for path, path_item in app_module.app.openapi().get("paths", {}).items():
    for method in {"get", "post", "put", "patch", "delete"}:
        operation = path_item.get(method)
        if not isinstance(operation, dict):
            continue
        has_response_schema = any(
            str(status).startswith("2")
            and isinstance(response, dict)
            and any(
                isinstance(media_type, dict) and bool(media_type.get("schema"))
                for media_type in response.get("content", {}).values()
            )
            for status, response in operation.get("responses", {}).items()
        )
        routes[f"{method.upper()} {path}"] = has_response_schema
# Look beyond OpenAPI: an active handler hidden from the schema must fail
# this check too. Retain duplicate registrations instead of overwriting them.
retired = {key: [] for key in json.load(sys.stdin)}
registered = app_module.app.router.routes
contexts = getattr(routing, "iter_route_contexts", None)
effective = (
    ((ctx.path, ctx.original_route) for ctx in contexts(registered))
    if contexts is not None else
    ((getattr(route, "path", ""), route) for route in registered)
)
for path, route in effective:
    for method in getattr(route, "methods", None) or ():
        key = f"{method} {path}"
        if key not in retired:
            continue
        handler = route.endpoint
        # Never invoke a newly introduced application handler during discovery.
        if not route.include_in_schema and (handler.__module__, handler.__name__) in {
            ("api_retired_legacy_compat", "retired_processing"),
            ("api_piece_runtime", "retired_piece_operation"),
        }:
            try:
                asyncio.run(handler())
            except HTTPException as error:
                retired[key].append(error.status_code)
                continue
        retired[key].append("unexpected handler")
print(json.dumps([routes, retired], sort_keys=True))
"""
    env = os.environ.copy()
    env.setdefault("SUPABASE_URL", "https://example.supabase.co")
    env.setdefault("SUPABASE_SERVICE_ROLE_KEY", "test-service-role")
    env.setdefault("MYMODEL_APP_NAME", "Cocolon Test App")
    python_path = [str(root), str(root / "services"), str(service_root)]
    if env.get("PYTHONPATH"):
        python_path.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = os.pathsep.join(python_path)
    completed = subprocess.run(
        [sys.executable, "-c", script],
        cwd=root,
        env=env,
        input=json.dumps(sorted(GONE_ROUTES | REMOVED_DRAFT_ALIASES)),
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, (
        f"Production route import failed (exit {completed.returncode}):\n"
        f"{completed.stderr}"
    )
    return json.loads(completed.stdout)


def test_policy_version_is_fixed():
    assert API_CONTRACT_POLICY_VERSION == "2026-04-20.myprofile-lookup.v1"


def test_registry_has_unique_contract_ids_and_routes():
    ids = list(contract_ids())
    assert len(ids) == len(set(ids))

    keys = list(contract_route_keys())
    assert len(keys) == len(set(keys))


def test_registry_covers_phase6c_required_public_routes():
    missing = sorted(REQUIRED_PUBLIC_V1_ROUTE_KEYS.difference(set(contract_route_keys())))
    assert not missing, f"Required public contract routes missing from registry: {missing}"


def test_registry_routes_exist_in_fastapi_app(application_routes):
    route_map, _ = application_routes
    missing = sorted(_published_contracts() - route_map.keys())
    assert not missing, f"Missing routes in FastAPI app: {missing}"


def test_registry_routes_have_response_models(application_routes):
    route_map, _ = application_routes
    missing = sorted(key for key in _published_contracts() if route_map.get(key) is not True)
    assert not missing, f"Routes missing response_model: {missing}"


def test_retired_contracts_are_hidden_and_cannot_process_requests(application_routes):
    route_map, retired = application_routes
    registered = {f"{method} {path}" for method, path in contract_route_keys()}
    assert GONE_ROUTES.isdisjoint(REMOVED_DRAFT_ALIASES)
    assert GONE_ROUTES | REMOVED_DRAFT_ALIASES <= registered
    assert not (retired.keys() & route_map.keys())
    assert retired == {
        **{key: [410] for key in GONE_ROUTES},
        **{key: [] for key in REMOVED_DRAFT_ALIASES},
    }


def test_legacy_myprofile_and_myweb_aliases_are_marked_deprecated_with_replacements():
    expected = {
        ("POST", "/myprofile/follow"): "/follow/create",
        ("GET", "/myprofile/follow-requests/incoming"): "/follow/requests/incoming",
        ("GET", "/myprofile/follow-requests/outgoing"): "/follow/requests/outgoing",
        ("POST", "/myprofile/follow-request/cancel"): "/follow/request/cancel",
        ("POST", "/myprofile/follow-requests/approve"): "/follow/requests/approve",
        ("POST", "/myprofile/follow-requests/reject"): "/follow/requests/reject",
        ("GET", "/myprofile/follow-stats"): "/follow/stats",
        ("POST", "/myprofile/unfollow"): "/follow/delete",
        ("POST", "/myprofile/remove-follower"): "/follow/remove-follower",
        ("POST", "/myprofile/monthly/ensure"): "/self-structure/monthly/ensure",
        ("GET", "/myweb/reports/ready"): "/analysis/reports/ready",
        ("POST", "/myweb/reports/ensure"): "/analysis/reports/ensure",
    }
    for (method, path), replacement in expected.items():
        entry = get_contract_entry(method=method, path=path)
        assert entry is not None, (method, path)
        assert entry.deprecated is True, (method, path)
        assert entry.replacement == replacement, (method, path)


def test_legacy_mymodel_qna_aliases_are_marked_deprecated_with_replacements():
    expected = {
        ("GET", "/mymodel/qna/detail"): "/piece/detail",
        ("GET", "/mymodel/qna/echoes/history"): "/piece/resonances/history",
        ("GET", "/mymodel/qna/echoes/reflections"): "/piece/resonances/pieces",
        ("GET", "/mymodel/qna/list"): "/piece/library",
        ("GET", "/mymodel/qna/unread"): "/piece/unread",
        ("GET", "/mymodel/qna/unread-status"): "/piece/unread-status",
        ("POST", "/mymodel/qna/view"): "/piece/view",
        ("POST", "/mymodel/qna/resonance"): "/piece/resonance",
        ("POST", "/mymodel/qna/echoes/submit"): "/piece/resonances/submit",
        ("POST", "/mymodel/qna/echoes/delete"): "/piece/resonances/delete",
    }
    for (method, path), replacement in expected.items():
        entry = get_contract_entry(method=method, path=path)
        assert entry is not None, (method, path)
        assert entry.deprecated is True, (method, path)
        assert entry.replacement == replacement, (method, path)


def test_legacy_friends_aliases_are_marked_deprecated_with_replacements():
    expected = {
        ("POST", "/friends/request"): "/follow/request",
        ("POST", "/friends/requests/{request_id}/accept"): "/follow/requests/{request_id}/accept",
        ("POST", "/friends/requests/{request_id}/reject"): "/follow/requests/{request_id}/reject",
        ("POST", "/friends/requests/{request_id}/cancel"): "/follow/requests/{request_id}/cancel",
        ("POST", "/friends/remove"): "/follow/remove",
        ("GET", "/friends/notification-settings"): "/emotion-notifications/settings",
        ("POST", "/friends/notification-settings/{friend_user_id}"): "/emotion-notifications/settings/{friend_user_id}",
    }
    for (method, path), replacement in expected.items():
        entry = get_contract_entry(method=method, path=path)
        assert entry is not None, (method, path)
        assert entry.deprecated is True, (method, path)
        assert entry.replacement == replacement, (method, path)


def test_public_registry_doc_mentions_all_registered_routes():
    doc = (Path(__file__).resolve().parents[2] / "docs" / "PUBLIC_API_REGISTRY.md").read_text(encoding="utf-8")
    for entry in iter_public_api_contracts():
        assert f"`{entry.path}`" in doc, entry.path
        assert f"`{entry.contract_id}`" in doc, entry.contract_id



def test_legacy_profilecreate_discovery_routes_are_removed_from_registry():
    assert get_contract_entry(method="GET", path="/mymodel/qna/trending") is None
    assert get_contract_entry(method="GET", path="/mymodel/qna/holders") is None
