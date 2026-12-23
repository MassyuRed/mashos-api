"""Permanent retirement: all rankings and the former global-emotion display are gone."""

from __future__ import annotations

import asyncio
from collections import Counter, OrderedDict
from unittest.mock import AsyncMock, call

import httpx
import pytest


def test_piece_and_ranking_routes_are_registered_once(app_module):
    routes = Counter(
        (method, route.path)
        for route in app_module.app.routes
        for method in getattr(route, "methods", ())
    )
    for path in (
        "/piece/library", "/piece/detail", "/piece/resonances/pieces",
        "/mymodel/qna/list", "/mymodel/qna/detail", "/mymodel/qna/echoes/reflections",
        "/ranking/emotions", "/ranking/emotions/self", "/nexus/emotion-ranking",
    ):
        assert routes["GET", path] == 1, path
    assert not any(
        path.startswith(("/_compat-retired/ranking/", "/_compat-retired/mymodel/qna/"))
        for _, path in routes
    )


@pytest.mark.parametrize("method,path", [
    ("GET", "/account/profile-create"),
    ("GET", "/profile-create/questions"),
    ("POST", "/profile-create/answers"),
    ("POST", "/emotion/secret"),
    ("GET", "/ranking/emotions"),
    ("GET", "/ranking/emotions/self"),
    ("GET", "/nexus/emotion-ranking"),
    ("GET", "/ranking/input_count"),
    ("GET", "/ranking/input_length"),
    ("GET", "/ranking/login_streak"),
    ("GET", "/ranking/piece_views"),
    ("GET", "/ranking/piece_resonances"),
    ("GET", "/ranking/mymodel_resonances"),
    ("GET", "/ranking/mymodel_questions"),
    ("GET", "/ranking/mymodel_used"),
    ("GET", "/ranking/mymodel_discoveries"),
    ("GET", "/mymodel/qna/discoveries/history"),
    ("GET", "/mymodel/qna/discoveries/reflections"),
    ("POST", "/mymodel/qna/discoveries/submit"),
    ("POST", "/mymodel/qna/discoveries/delete"),
])
def test_retired_routes_only_return_gone(app_module, client, method, path):
    from api_contract_registry import get_contract_entry

    entry = get_contract_entry(method=method, path=path)
    assert entry.deprecated and not entry.replacement
    matching = [
        r.endpoint for r in app_module.app.routes
        if getattr(r, "path", None) == path and method in getattr(r, "methods", ())
    ]
    assert len(matching) == 1
    assert matching[0].__module__ == "api_retired_legacy_compat"
    # Static retired handler does not need consent, database, or a live server.
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as exc:
        asyncio.run(matching[0]())
    assert exc.value.status_code == 410


def test_no_rank_bootstrap_or_runtime_modules():
    import importlib.util
    from api_nexus import NEXUS_SOURCE_PATHS, _normalize_include_sections
    from astor_job_types import REQUIRED_JOB_TYPES, JOB_TYPE_PROFILES
    assert 'emotion_ranking' not in NEXUS_SOURCE_PATHS
    assert 'emotion_ranking' not in _normalize_include_sections(None)
    assert 'emotion_ranking' not in _normalize_include_sections('all')
    assert not any('ranking' in job for job in REQUIRED_JOB_TYPES)
    assert not any('ranking' in job for jobs in JOB_TYPE_PROFILES.values() for job in jobs)
    for name in ('api_ranking', 'astor_ranking_boards','astor_ranking_kernel','astor_ranking_enqueue'):
        assert importlib.util.find_spec(name) is None
