# SPDX-License-Identifier: BSD-2-Clause
"""Stage only the files verified by the preceding target smoke test."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import zipfile


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def run(*args):
    subprocess.run(args, check=True)


def main():
    root = Path('verified')
    dist = Path('dist')
    windows = os.name == 'nt'
    sha = os.environ['SOURCE_SHA']
    digest = os.environ['DIGEST']
    archive = Path('payload.zip')
    require(hashlib.sha256(archive.read_bytes()).hexdigest() == digest, 'Changed archive')
    with zipfile.ZipFile(archive) as z:
        meta = json.loads(z.read('manifest.json'))
        for name in z.namelist():
            if name != 'manifest.json':
                require(Path(name).name == name and (root/name).read_bytes() == z.read(name),
                        'Changed input')
    pin = meta['source']
    stage = Path('stage')
    for sub in ('include/neoj2k','lib/release','LICENSES'):
        (stage/sub).mkdir(parents=True, exist_ok=True)
    lib = 'neoj2k_static.lib' if windows else 'libneoj2k.a'
    shutil.copyfile(root/lib, stage/'lib/release'/lib)
    for name in ('neoj2k.h','neoj2k.hpp'):
        shutil.copyfile(root/name, stage/'include/neoj2k'/name)
    tool = shutil.which('llvm-nm') or shutil.which('nm')
    require(tool, 'A symbol listing tool is required')
    listing = subprocess.check_output([tool, '-g', '--defined-only', str(root/lib)], text=True)
    names = {line.split()[-1] for line in listing.splitlines() if line.split()}
    require('nj2k_version' in names and not any(re.match(r'[_?]?opj_', n) for n in names),
            'Wrong static library exports')
    licenses = stage/'LICENSES'
    banner = b'-'*76
    (licenses/'neoj2k.txt').write_bytes((root/'LICENSE').read_bytes()+b'\n\n'+banner+
        b"\nOpenJPEG (code ported into neo-j2k): licence and notices\n"+banner+b'\n\n'+(root/'LICENSE.OpenJPEG').read_bytes())
    shutil.copyfile(root/'LICENSE.OpenJPEG', licenses/'openjpeg.txt')
    shutil.copyfile(root/'NOTICE.md', licenses/'neoj2k-notice.md')
    header = (root/'neoj2k.h').read_text()
    version = '.'.join(re.search(r'#define NJ2K_VERSION_'+k+r' (\d+)', header)[1]
                       for k in ('MAJOR', 'MINOR', 'PATCH'))
    def write(path, text):
        path.write_bytes((text+'\n').encode())
    write(stage/'SOURCE_REVISION.txt', pin)
    write(stage/'VERSION.txt', version)
    write(stage/'BUILD_POLICY.txt', 'backend=cpu\nsimd=avx2\nprecise_fp=on\nstatic=1\nshared=0\nopenjp2_module=off\nthreads=none (the host lends an executor)\nprofile_opensim=off')
    flavour = os.environ['FLAVOUR']
    require(flavour in (['windows64'] if windows else ['linux64', 'linux64-lts']), 'Invalid flavour')
    config = [k+'='+v for k,v in sorted(meta['options'].items())]
    info = dict(package='neoj2k', package_version=version, flavour=flavour, upstream_source_hash=pin,
                recipe_commit=sha, build_os='FreeBSD', compiler=meta['compiler'], configure_options=config,
                build_environment='Clang cross-build, MSVC SDK' if windows else 'Clang cross-build, Devuan Excalibur',
                pipeline=meta['pipeline'], bundle_sha256=digest)
    if not windows:
        run(sys.executable, '.github/scripts/glibc_report.py', '--json', 'glibc.json', '--max',
            '2.39' if flavour=='linux64-lts' else '2.41', 'stage')
        info['min_glibc_required'] = json.loads(Path('glibc.json').read_text())['newest_glibc']
    write(licenses/'neoj2k-buildinfo.json', json.dumps(info,indent=2))
    # Use the package descriptor's manifest and version handling. The disposable
    # runner needs only the already staged files when autobuild creates metadata.
    recipe = Path('autobuild.xml')
    xml = recipe.read_bytes()
    marker = b'<string>../build-cmd.sh</string>'
    require(xml.count(marker) == 1, 'Unexpected autobuild recipe')
    recipe.write_bytes(xml.replace(marker, b'<string>test -s VERSION.txt</string>'))
    try:
        run('autobuild', 'build', '-A', '64', '-c', 'Release', '--no-configure',
            '--id', os.environ['GITHUB_RUN_ID'])
    finally:
        recipe.write_bytes(xml)
    filename = f"neoj2k-{version}-{flavour}-{os.environ['GITHUB_RUN_ID']}"
    run('autobuild', 'package', '-A', '64', '--archive-format', 'tzst', '--archive-name', filename)
    filename += '.tar.zst'
    run(sys.executable, '.github/scripts/normalize_archive.py', filename)
    run(sys.executable, 'verify_package.py', '--archive', filename, 'stage')
    shutil.move(filename, dist/filename)


if __name__ == '__main__':
    main()
