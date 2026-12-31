"""Install the exact Gemma host on a *fresh* machine. No credentials, no model fallback, no launch."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import sys
import tarfile
import tempfile

RELEASE = '9138147e4121799dcc102c36594f4d55f207e8af3588f1dc295cb85163a69b35'
RESTORE = '63d0cf3ad388edf4bbec47233f562303b51c05cdda0d502b8845fc306db7d784'
HOST = '3476bec224bd69c21ef7b429c608b9ba298a5988d06e4f3f823e18c8c4a5dab7'
RUNTIME = '37007a7677c1b90bc19b65710ed99e91fb3af4aef1ea2654d9b27d0be6038331'
PROGRAMS = {"boot.py":"7cc071d074f454c5d8d1c69e8af383e9823d3d2309a8e554b86ba223656cda4f","guard.py":"1c618b001be3cd3e92f6ed62abc869d356973864589b4d4c75d87305f5c5fd0d","status.py":"06815e9be957f541330e178a28ab34d45b5c47934b0b284ab83bc906a7e5cde1","gemma_status.py":"2317d314b333285f55b82868cd9a5a2b4e6f929753f83d921d2ea88e7d8cbccf","guard_start.sh":"1dfcb421fac7fbda640c6d792e4cb82d9022769f1d2c295bf304f2fc50cb1089"}
CONTROL = 'opt/emlis-9b-start'
INSTALL = [CONTROL, 'workspace/cocolon-jupyter-8888', 'workspace/emlis-dec12-choices-live',
           'workspace/cocolon_a5000_local', 'workspace/cocolon_a5000_venv']


def require(ok, name):
    if not ok:
        raise ValueError(name)


def verify(p, wanted):
    require(not p.is_symlink() and p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest()==wanted, p.name)


def assemble(src, root):
    path = src/'gemma-host.tar.xz'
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
        restore(src,dest,RELEASE)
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
