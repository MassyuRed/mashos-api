"""Overlay the reviewed retirement delta on the pinned Cloud Run candidates, including rollback."""
from pathlib import Path
from hashlib import sha256
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
LIVE = '840c25594baa0281d8619dcec27465ed8da77ebd'
REL = 'ai/services/ai_inference/'
NAMES = [REL+n+'.py' for n in ('api_emotion_secret', 'app', 'api_emotion_submit',
                               'api_contract_registry', 'api_retired_legacy_compat')]


def retire(directory):
    """Apply only the five named files. No source copy from an unpinned directory."""
    delta = subprocess.check_output(['git', '-C', str(ROOT), 'diff', '--no-ext-diff', '--no-textconv',
                                     '--no-renames', '--full-index', '-U1', LIVE, '--', *NAMES])
    if sha256(delta).hexdigest() != 'a97b67397ff3d7cd799da4a676c6294970fbe4da00b0e2acef1537d22052ce5a':
        raise ValueError('Unexpected retirement patch')
    if delta.count(b'diff --git ') != len(NAMES):
        raise ValueError('Unexpected edit set')
    subprocess.run(['git', 'apply', '--no-index', '--whitespace=error', '-'],
                   input=delta, cwd=directory, check=True)
    if (directory/NAMES[0]).exists() or b'register_emotion_secret_routes' in (directory/NAMES[1]).read_bytes():
        raise RuntimeError('Legacy updater still present')


def overlay(files, prefix):
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        (root/REL).mkdir(parents=True)
        for name in NAMES:
            (root/name).write_bytes(files[prefix+name])
        retire(root)
        del files[prefix+NAMES[0]]
        for name in NAMES[1:]:
            files[prefix+name] = (root/name).read_bytes()
