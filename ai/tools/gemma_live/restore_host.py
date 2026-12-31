"""Install the exact Gemma host on a *fresh* machine. No credentials, no model fallback, no launch."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import sys
import tarfile
import tempfile

RELEASE = 'af5eedf4b22a604c391d00ae390bf2655c51750fad992f0dfaae8d2e9864a7fc'
RESTORE = '378eb46ceb1b85375537f5bf930498a2e51054c2afff8fbbc362ae4a4d742690'
HOST = '543857af9e532b8b93a8b02ebeb9d227abf3177a85144f0ffc454a8a92ecc1fa'
RUNTIME = 'ef7af7e8a80e1b867aec92522ffc03f8bad87863cd70ac05a8e26ff7d5f13cbf'
PROGRAMS = {"boot.py":"fe966397f781963a2fb46b38528034089ef51d0f70daef8a0d11749df5931626","guard.py":"1c618b001be3cd3e92f6ed62abc869d356973864589b4d4c75d87305f5c5fd0d","status.py":"06815e9be957f541330e178a28ab34d45b5c47934b0b284ab83bc906a7e5cde1","gemma_status.py":"2317d314b333285f55b82868cd9a5a2b4e6f929753f83d921d2ea88e7d8cbccf","guard_start.sh":"1dfcb421fac7fbda640c6d792e4cb82d9022769f1d2c295bf304f2fc50cb1089"}
CONTROL = 'opt/emlis-9b-start'
INSTALL = [CONTROL, 'workspace/cocolon-jupyter-8888', 'workspace/emlis-dec12-choices-live',
           'workspace/cocolon_a5000_local', 'workspace/cocolon_a5000_venv']


def require(ok, name):
    if not ok:
        raise ValueError(name)


def verify(p, wanted):
    require(not p.is_symlink() and p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest()==wanted, p.name)


def assemble(src, root):
    path = src/'gemma-host-dialogue-1.tar.xz'
    verify(path, HOST)
    with tarfile.open(path) as tf:
        members = tf.getmembers()
        require(len(members)==18 and all(m.isfile() and any(
            m.name.startswith(x+'/') for x in INSTALL) for m in members), 'unexpected host content')
        tf.extractall(root, filter='data')
    for f,h in PROGRAMS.items():
        verify(root/CONTROL/f,h)
    v = root/'workspace/cocolon_a5000_venv/bin'
    v.mkdir(parents=True)
    (v/'python').symlink_to('/usr/bin/python3')
    (root/'workspace/cocolon_a5000_local/runtime/triton-cache').mkdir(exist_ok=True)
    for name in INSTALL:
        (root/name).chmod(0o700)
    for p in root.rglob('*.py'):
        compile(p.read_bytes(),str(p),'exec')


def main(src, dry):
    os.umask(0o077)
    require(os.geteuid()==0 and sys.version_info[:2]==(3,12),'use matching base')
    base=Path('/opt')
    home=Path(__file__).resolve().parent
    verify(home/'restore.py',RESTORE)
    sys.path.insert(0,str(home))
    from restore import restore
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        root=Path(tmp)
        assemble(src, root)
        if dry:
            print('HOST_VERIFIED', len(PROGRAMS))
            return
        for target in (base,Path('/workspace')):
            info=target.lstat()
            require(not target.is_symlink() and target.is_dir() and not info.st_uid and not info.st_mode&0o022,
                    'private directory required')
            require(info.st_dev==root.stat().st_dev,'use local workspace on root disk')
        require(not any(os.path.lexists(Path('/')/n) for n in INSTALL+['post_start.sh','opt/emlis-gemma']),
                'refusing overwrite')
        require(shutil.disk_usage(base).free>17_500_000_000,'disk space')
        dest=base/'emlis-gemma'
        restore(src,dest,RELEASE,release='release-dialogue-1.json')
        verify(dest/'runtime-index.json',RUNTIME)
        for name in INSTALL:
            (root/name).rename(Path('/')/name)
        # Install the hook last, only with complete, verified files.
        guard=Path('/')/CONTROL/'guard_start.sh'
        (guard.parent/'post_start.sh').hardlink_to(guard)
        Path('/post_start.sh').hardlink_to(guard)
        print('GEMMA_INSTALLED_OFFLINE. Configure both existing credentials before starting.')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('source',type=Path)
    parser.add_argument('--verify-host',action='store_true')
    args=parser.parse_args()
    main(args.source,args.verify_host)
