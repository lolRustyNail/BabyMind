"""Run with python -m validation.setup_test after building two Windows packages."""
import argparse
from pathlib import Path
import subprocess
import tempfile

import build_host_release as build


def run(previous='0.11.0', previous_zip=None, current_zip=None, work_dir=None):
    current = build.read_version()
    release = build.ROOT / 'outputs/release'
    old = Path(previous_zip).resolve() if previous_zip else release / f'BabyMind-PC-{previous}.zip'
    new = Path(current_zip).resolve() if current_zip else release / f'BabyMind-PC-{current}.zip'
    for path, version in ((old, previous), (new, current)):
        if path.name != f'BabyMind-PC-{version}.zip' or not path.is_file():
            raise ValueError('missing or mismatched release: ' + str(path))
        if not Path(str(path) + '.sha256').is_file():
            raise ValueError('missing release checksum')
    base = Path(work_dir).resolve() if work_dir else None
    if base is not None:
        base.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base, prefix='babymind-setup-test-') as folder:
        test = Path(folder) / 'SetupTest.exe'
        work = Path(folder) / '测试'
        work.mkdir()
        build.compile_setup(build.ROOT, test, harness=build.ROOT / 'validation/SetupTest.cs')
        subprocess.run([str(test), str(work), str(old), str(new), previous, current],
                       check=True, timeout=90)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Validate install/upgrade/rollback using isolated test versions and shortcuts.')
    parser.add_argument('--previous', default='0.11.0')
    parser.add_argument('--previous-zip')
    parser.add_argument('--current-zip')
    parser.add_argument('--work-dir', help='parent directory for a fresh isolated fixture')
    args = parser.parse_args()
    run(args.previous, args.previous_zip, args.current_zip, args.work_dir)
