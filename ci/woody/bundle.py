# SPDX-License-Identifier: BSD-2-Clause
"""Retain one verified build outside the local agent's temporary workspace."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import zipfile


def git(*args):
    return subprocess.check_output(['git', *args], text=True).strip()


def require(ok, why):
    if not ok:
        raise SystemExit(why)


def main():
    os.umask(0o077)
    target = sys.argv[1]
    require(target in ('windows', 'linux'), 'Invalid target')
    windows = target == 'windows'
    repo = os.environ['CI_REPO']
    sha = os.environ['CI_COMMIT_SHA']
    number = os.environ['CI_PIPELINE_NUMBER']
    require(repo == 'anne-skydancer/3p-neoj2k', 'Wrong repository')
    require(re.fullmatch('[0-9a-f]{40}', sha) and git('rev-parse', 'HEAD') == sha, 'Wrong revision')
    require(re.fullmatch('[0-9]+', number), 'Invalid pipeline number')
    require(not git('status', '--porcelain', '--untracked-files=no'), 'Modified tracked sources')
    meta = dict(repository=repo, revision=sha, pipeline=number, target=target, sha256={})
    files = {}
    meta['source'] = git('rev-parse', 'HEAD:neo-j2k')
    require(git('-C', 'neo-j2k', 'rev-parse', 'HEAD') == meta['source'], 'Wrong pinned codec')
    smoke = 'smoke.exe' if windows else 'smoke'
    files[smoke] = Path('consumer') / smoke
    library = 'neoj2k_static.lib' if windows else 'libneoj2k.a'
    files[library] = Path('stage/lib/release') / library
    for name in ('neoj2k.h', 'neoj2k.hpp'):
        files[name] = Path('stage/include/neoj2k') / name
    for name in ('LICENSE', 'LICENSE.OpenJPEG', 'NOTICE.md'):
        files[name] = Path('neo-j2k') / name
    cache = Path('build/CMakeCache.txt').read_text()
    meta['options'] = {}
    options = dict(re.findall(r'^(NJ2K_[A-Z0-9_]+):(?:BOOL|STRING)=(.*)$', cache, re.M))
    for k, v in dict(BUILD_STATIC='ON', BUILD_SHARED='OFF', MODULE_OPENJP2='OFF', SIMD='AVX2',
                     PROFILE_OPENSIM='OFF', MSVC_STATIC_RUNTIME='OFF').items():
        require(options.get('NJ2K_'+k) == v, 'Incorrect package setting '+k)
        meta['options']['NJ2K_'+k] = v
    meta['compiler'] = subprocess.check_output(['clang', '--version'], text=True).splitlines()[0]
    for name, path in files.items():
        require(path.is_file() and path.stat().st_size and path.resolve().is_relative_to(Path.cwd()), name)
    root = Path('/build/ci/workspaces/woody-output') / repo.split('/')[1] / target
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(root.resolve() == root and root.stat().st_uid == os.geteuid(), 'Unsafe output directory')
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        bundle = Path(tmp) / 'payload.zip'
        with zipfile.ZipFile(bundle, 'x') as archive:
            for name, path in sorted(files.items()):
                data = path.read_bytes()
                meta['sha256'][name] = hashlib.sha256(data).hexdigest()
                archive.writestr(name, data)
            archive.writestr('manifest.json', json.dumps(meta, sort_keys=True, indent=2))
        with zipfile.ZipFile(bundle) as archive:
            require(archive.testzip() is None, 'Corrupt artifact')
        digest = hashlib.sha256(bundle.read_bytes()).hexdigest()
        dest = root / f'{sha}-{number}-{digest}.zip'
        os.replace(bundle, dest)
    print(f'PASS: retained {dest.name} ({dest.stat().st_size} bytes)')
    print(f'SHA256 {digest}')


if __name__ == '__main__':
    main()
