"""The exercise and recovery copies both refuse old writes, including on rollback."""
from pathlib import Path
import runpy

import pytest

OPS = Path(__file__).resolve().parents[1]
BUILD = runpy.run_path(str(OPS / 'stage.py'))
REMOVE = runpy.run_path(str(OPS / 'retire_input_secret.py'))


@pytest.mark.parametrize('rollback', [False, True])
def test_no_legacy_writes(tmp_path, rollback):
    dest = tmp_path / 'stage'
    BUILD['stage'](OPS.parents[1], 'api', dest, candidate=not rollback, rollback=rollback)
    REMOVE['retire'](dest)
    src = dest / BUILD['INFERENCE']
    assert not (src / 'api_emotion_secret.py').exists()
    assert 'api_emotion_secret' not in (src / 'app.py').read_text()
    assert '/emotion/secret' in (src / 'api_retired_legacy_compat.py').read_text()
    submit = (src / 'api_emotion_submit.py').read_text()
    assert submit.index('if payload.is_secret:') < submit.index('execution = await execute_home_command(')
    if rollback:
        assert 'Submission receipt unavailable' in submit
    else:
        assert 'initial_submission' in submit
    for name in REMOVE['NAMES'][1:]:
        compile((dest / name).read_bytes(), name, 'exec')
    # Avoid cached imports of the other variant. Never supply real account material.
    import os
    import subprocess
    import sys
    subprocess.run([sys.executable, '-IB', '-c', r"""
import sys
from fastapi import FastAPI
from fastapi.testclient import TestClient
from unittest.mock import AsyncMock
from pathlib import Path
sys.path[:0] = [sys.argv[1], str(Path(sys.argv[1]).parents[2])]
import api_emotion_submit as entry
import api_retired_legacy_compat as old
assert Path(entry.__file__).parent == Path(sys.argv[1])
entry._resolve_user_id_from_token = AsyncMock(return_value='00000000-0000-4000-8000-000000000011')
entry.execute_home_command = AsyncMock(side_effect=AssertionError('unexpected save'))
app = FastAPI()
entry.register_emotion_submit_routes(app)
old.register_retired_legacy_compat_routes(app)
headers = {'Authorization': 'Bearer synthetic'}
body = dict(memo='机の上を片付けた。', category=['生活'], emotions=[dict(type='平穏', strength='medium')],
            is_secret=True, send_emotion_notification=False)
with TestClient(app) as client:
    for path in ('/emotion/secret', '/emotion/submit'):
        assert client.post(path, json=body, headers=headers).status_code == 410
    if sys.argv[2] == 'rollback':
        body['is_secret'] = False
        response = client.post('/emotion/submit', json=body, headers={**headers,
            'Idempotency-Key': '00000000-0000-4000-8000-000000000012'})
        assert response.status_code == 503 and response.headers['cache-control'] == 'no-store'
entry.execute_home_command.assert_not_awaited()
""", str(src), 'rollback' if rollback else 'candidate'], check=True, timeout=60, cwd=dest,
        env=dict(PATH=os.defpath, HOME=str(tmp_path), PYTHON_DOTENV_DISABLED='1'))
