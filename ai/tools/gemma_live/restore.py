"""Recover offline from a pinned manifest. The trusted digest must come from outside the volume."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import shutil
import tarfile
import tempfile

MODEL = '3eca3b8f6d7baf218a7dd6bba5fb59a56ee25fe2d567b6f5f589b4f697eca51d'
SIZE = 14439363584


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def transfer(src, out, meta, total=None):
    name, size, expected = meta
    check(name == Path(name).name and not (src/name).is_symlink(), 'path')
    h = hashlib.sha256()
    with (src/name).open('rb') as f:
        left = size
        while left:
            data = f.read(min(8 << 20, left))
            check(data and len(data) == out.write(data), name)
            h.update(data)
            if total is not None:
                total.update(data)
            left -= len(data)
        check(not f.read(1) and h.hexdigest() == expected, name)
    print('verified', name, size, flush=True)


def restore(src, dest, trusted, local=False, *, release='release.json'):
    check(release in ('release.json', 'release-dialogue-1.json'), 'manifest')
    os.umask(0o077)
    check(not dest.exists() and not dest.is_symlink(), 'refusing overwrite')
    raw = (src/release).read_bytes()
    check(hashlib.sha256(raw).hexdigest() == trusted, 'untrusted release')
    spec = json.loads(raw)
    parts = spec['parts']
    check(len(parts) == 14 and sum(p[1] for p in parts) == SIZE, 'size')
    check(spec['model'] == MODEL, 'model')
    stage = Path(tempfile.mkdtemp(dir=dest.parent, prefix='.restore-gemma-'))
    try:
        if local:
            check((src/'gemma.gguf').stat().st_size == SIZE and digest(src/'gemma.gguf') == MODEL, 'cached model')
            os.link(src/'gemma.gguf', stage/'gemma.gguf')
        else:
            total = hashlib.sha256()
            with (stage/'gemma.gguf').open('xb') as out:
                for i, row in enumerate(parts):
                    check(row[0] == 'weights.%03d' % i, 'order')
                    transfer(src, out, row, total)
                out.flush()
                os.fsync(out.fileno())
            check(total.hexdigest() == MODEL, 'aggregate')
        for field, folder in [('engine', 'tools'), ('vendor', '.'), ('app', '.')]:
            if local and field == 'vendor':
                shutil.copytree(src/'vendor', stage/'vendor')
                continue
            archive = stage/'archive'
            with archive.open('xb') as out:
                transfer(src, out, spec[field])
            with tarfile.open(archive) as tf:
                tf.extractall(stage/folder, filter='data')
            archive.unlink()
        files = {p.relative_to(stage).as_posix(): digest(p) for p in sorted(stage.rglob('*'))
                 if p.is_file() and not p.is_symlink() and p.name != 'gemma.gguf'}
        for index in ['vendor', 'tools', 'ai']:
            content = {k:v for k,v in files.items() if k.startswith(index+'/')}
            check(content, 'missing '+index)
            if index == 'vendor':
                content = {k:v for k,v in content.items() if '.dist-info/' not in k}
                check(hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest() ==
                      spec['vendor_code'], 'vendor code')
        (stage/'runtime-index.json').write_text(json.dumps(files, sort_keys=True))
        (stage/'release.json').write_bytes(raw)
        check(not dest.exists(), 'occupied')
        stage.rename(dest)
        print('RESTORED', len(files), digest(dest/'runtime-index.json'), flush=True)
    finally:
        if stage.exists():
            shutil.rmtree(stage)


if __name__ == '__main__':
    args = argparse.ArgumentParser()
    args.add_argument('source', type=Path)
    args.add_argument('destination', type=Path)
    args.add_argument('sha256')
    args.add_argument('--verified-cache', action='store_true')
    a = args.parse_args()
    restore(a.source, a.destination, a.sha256, a.verified_cache)
