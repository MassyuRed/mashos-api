import asyncio
from uuid import uuid4

from fastapi import HTTPException
import httpx
import pytest

import analysis_model_source as sources
import analysis_cumulative_service as service
from astor_worker import _map_failure_label
from test_analysis_v24_progress_transport import core, model_source, prepared
from test_emlis_natural_reply_application import _synthetic_provider_consent


@pytest.mark.parametrize('code,body,point', [
    (200, {'error': 'analysis_bridge_unavailable', 'status': 503}, 'bridge_unavailable'),
    (503, {'error': 'SENSITIVE'}, 'http_status'),
    (200, {'model': 'SENSITIVE'}, 'response_model'),
])
def test_transport_stage_is_private_and_public_failure_stays_retryable(monkeypatch, code, body, point):
    parent = prepared(['私は朝に庭の土を確かめた。', '私は夕方に鉢を洗った。'],
                      core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE)
    stage = core.prepare_semantic_leaf(parent, (parent.frozen.members[0].saved_record_ref,))
    source = model_source(stage, lambda req: httpx.Response(code, json=body))
    monkeypatch.setattr(service, 'observed_mode', lambda: 'development')
    with _synthetic_provider_consent(str(uuid4()), monkeypatch), pytest.raises(HTTPException) as caught:
        asyncio.run(service._model_response(source, stage, per_phase=True))
    error = caught.value
    assert (error.status_code, error.detail) == (503, 'analysis_model_source_unavailable')
    assert _map_failure_label(error) == f'503: analysis_model_source_unavailable LEAF/PLAN/{point}/{code}'


def test_diagnostic_rejects_unexpected_text():
    err = sources.MapAcquisitionFailure('SENSITIVE', 'SENSITIVE', 'SENSITIVE', 'SENSITIVE')
    assert err.diagnostic == 'DIRECT/UNKNOWN/other/0'
    assert _map_failure_label(HTTPException(503, 'analysis_model_source_unavailable')) == '503: analysis_model_source_unavailable'
