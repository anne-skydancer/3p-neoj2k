# SPDX-License-Identifier: BSD-2-Clause
"""Validate a Woodpecker bundle before running it on its target OS."""
from pathlib import Path
import hashlib
import json
import os
import re
import subprocess
import sys
import zipfile


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def run(*args, **kwargs):
    subprocess.run(args, check=True, **kwargs)


def git(*args):
    return subprocess.check_output(['git', *args], text=True).strip()


def unpack(archive, digest, sha, number, windows, directory):
    require(re.fullmatch('[a-f0-9]{64}', digest) and
            hashlib.sha256(archive.read_bytes()).hexdigest() == digest, 'Wrong bundle digest')
    with zipfile.ZipFile(archive) as z:
        names = z.namelist()
        require(len(names) == len(set(names)) and 'manifest.json' in names, 'Missing or duplicate entry')
        require(z.getinfo('manifest.json').file_size < 65536, 'Oversized manifest')
        require(sum(m.file_size for m in z.infolist()) < 512*1024*1024, 'Oversized bundle')
        meta = json.loads(z.read('manifest.json'))
        require(meta['repository'] == 'anne-skydancer/3p-neoj2k' and
                meta['target'] == ('windows' if windows else 'linux') and
                meta['revision'] == sha and meta['pipeline'] == number, 'Wrong build identity')
        allowed = {'LICENSE', 'LICENSE.OpenJPEG', 'NOTICE.md'}
        allowed |= {'neoj2k.h','neoj2k.hpp'}
        allowed |= {'smoke.exe','neoj2k_static.lib'} if windows else {'smoke','libneoj2k.a'}
        require(set(meta['sha256']) == allowed and set(names) == allowed | {'manifest.json'},
                'Unexpected artifact layout')
        directory.mkdir(mode=0o700)
        for name in sorted(allowed):
            data = z.read(name)
            require(hashlib.sha256(data).hexdigest() == meta['sha256'][name], 'Corrupt '+name)
            path = directory / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        return meta


def main():
    archive, digest, number = sys.argv[1:]
    windows = os.name == 'nt'
    sha = git('rev-parse', 'HEAD')
    root = Path('verified').resolve()
    meta = unpack(Path(archive), digest, sha, number, windows, root)
    dist = Path('dist')
    dist.mkdir(exist_ok=True)
    smoke = root / ('smoke.exe' if windows else 'smoke')
    smoke.chmod(0o700)
    source = Path('neo-j2k')
    pin = git('rev-parse', 'HEAD:neo-j2k')
    require(pin == meta['source'] == git('-C', 'neo-j2k', 'rev-parse', 'HEAD'), 'Unexpected submodule')
    for name in ('LICENSE', 'LICENSE.OpenJPEG', 'NOTICE.md'):
        require((source/name).read_bytes() == (root/name).read_bytes(), 'Licence mismatch')
    for name in ('neoj2k.h','neoj2k.hpp'):
        require((source/'include/neoj2k'/name).read_bytes() == (root/name).read_bytes(), 'Header mismatch')
    library = root / ('neoj2k_static.lib' if windows else 'libneoj2k.a')
    expected = dict(NJ2K_BUILD_STATIC='ON', NJ2K_BUILD_SHARED='OFF', NJ2K_MODULE_OPENJP2='OFF',
                    NJ2K_SIMD='AVX2', NJ2K_PROFILE_OPENSIM='OFF', NJ2K_MSVC_STATIC_RUNTIME='OFF')
    require(meta['options'] == expected, 'Unexpected package settings')
    run(sys.executable, source/'tools/check_objects.py', '--library', library)
    result = subprocess.run([smoke], check=True, text=True, stdout=subprocess.PIPE, timeout=60)
    require('smoke: PASS' in result.stdout, 'Missing round-trip result')
    print(result.stdout.strip())
    (dist / 'SOURCE_REVISION.txt').write_text(sha+'\n', encoding='ascii')
    print('PASS: target runtime', meta['target'], sha)


if __name__ == '__main__':
    main()
