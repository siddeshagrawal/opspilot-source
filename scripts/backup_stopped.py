"""Quiesced backup only. Stop ALL application AND ingestion writers before invoking."""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile
import os


def main():
    p=argparse.ArgumentParser();p.add_argument('data');p.add_argument('archive');p.add_argument('--confirm-all-writers-stopped',action='store_true');args=p.parse_args()
    root=Path(args.data).resolve();target=Path(args.archive).resolve()
    if not args.confirm_all_writers_stopped:raise SystemExit('Stop all app and ingestion processes and confirm explicitly')
    if not root.is_dir() or target.is_relative_to(root) or target.exists():raise SystemExit('Use an existing data directory and a new archive OUTSIDE it')
    lease=open(root/'runner.lock','a+b');lease.seek(0);lease.write(b'1');lease.flush();lease.seek(0)
    try:
        if os.name=='nt':
            import msvcrt
            msvcrt.locking(lease.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(lease.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError:lease.close();raise SystemExit('Runner is still active; backup refused') from None
    try:
        manifest={}
        with zipfile.ZipFile(target,'x',compression=zipfile.ZIP_DEFLATED) as archive:
            for file in sorted(root.rglob('*')):
                if file.is_symlink():raise SystemExit('Backup refuses symlinks')
                if file.is_file() and file.name!='runner.lock':
                    relative=file.relative_to(root).as_posix();manifest[relative]=hashlib.sha256(file.read_bytes()).hexdigest();archive.write(file,relative)
            archive.writestr('backup-manifest.json',json.dumps(manifest,indent=2))
    finally:lease.close()
    print('Quiesced archive created; restore to a new empty directory and validate hashes before starting')


if __name__=='__main__':main()
