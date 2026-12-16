"""Create only the verified application, guarded fallback and recovery fixtures."""
from pathlib import Path
import json
import runpy
import tempfile

HERE=Path(__file__).resolve().parent
OPS='ops/cloud_run/'
FLOW=runpy.run_path(str(HERE/'flow_bundle.py'))
ROOT,PKG,S=FLOW['ROOT'],FLOW['PKG'],FLOW['S']
HARNESS=FLOW['HARNESS'].split('def stage(')[0]+"""
def stage(repo,name,dest,*,candidate=False,rollback=False):
    if name=='api' and rollback and not candidate:
        name='rollback'
    elif not candidate or rollback or name not in ('api','worker'):
        raise RuntimeError('trial source only')
    shutil.copytree(Path(__file__).resolve().parents[2]/'stages'/name, dest)
    (dest/'ai/data/state').mkdir(exist_ok=True)
"""


def bundle():
    files={k:v for k,v in FLOW['bundle']().items() if not k.startswith(('stages/daily/','stages/push/'))
           and k not in ('flow_entry.py','Dockerfile','ai/tests/helpers/emlis_q2_postgres.cjs')}
    files[OPS+'stage.py']=HARNESS.encode()
    for f in ('recover_entry.py','recover_db.py','recover_old.py','recover_diary.py','link_diary.py',
              'tests/cutover_fixture.py','tests/web_push_state.sql','Dockerfile.recover'):
        path=HERE/f
        if path!=path.resolve() or not path.is_file():
            raise RuntimeError('input')
        data = FLOW['original_trial'](f) if f in ('link_diary.py', 'recover_old.py') else path.read_bytes()
        files[OPS+f if f!='Dockerfile.recover' else 'Dockerfile']=data
    with tempfile.TemporaryDirectory() as tmp:
        fallback=Path(tmp)/'old'
        S['stage'](ROOT,'api',fallback,rollback=True)
        record=json.loads((fallback/'manifest.json').read_bytes())
        if record['runtime_argv'] or 'rollback_key_guard.patch' not in record['candidate_patches']:
            raise RuntimeError('rollback')
        for name,digest in record['sha256'].items():
            if name.startswith('ai/'):
                path=fallback/name
                if path!=path.resolve() or PKG['digest'](path.read_bytes())!=digest:
                    raise RuntimeError('rollback file')
                files['stages/rollback/'+name]=path.read_bytes()
    files['requirements.txt']+=b'psycopg[binary]==3.3.6\n'
    if any(PKG['SECRET'].search(v) or b'\0' in v for v in files.values()):
        raise RuntimeError('unexpected content')
    return files

if __name__=='__main__':
    import sys
    out=Path(sys.argv[1]).resolve()
    if out.suffix!='.tar' or out.is_relative_to(ROOT): raise ValueError('outside repo only')
    with out.open('xb') as stream: PKG['write_tar'](bundle(),stream)
    print(PKG['digest'](out.read_bytes()))
