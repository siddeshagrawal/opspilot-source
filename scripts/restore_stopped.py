"""Validate a quiesced backup fully, then restore into a NEW directory only."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import zipfile


def restore(archive_path, destination):
    target = Path(destination).resolve()
    if target.exists():
        raise ValueError('Restore destination must not exist; never overwrite current data')
    with zipfile.ZipFile(archive_path) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)) or names.count('backup-manifest.json') != 1:
            raise ValueError('Invalid or duplicate archive entries')
        manifest = json.loads(archive.read('backup-manifest.json'))
        if set(names) != set(manifest) | {'backup-manifest.json'}:
            raise ValueError('Archive does not match manifest')
        for name, digest in manifest.items():
            normalized = name.replace('\\', '/')
            relative = PurePosixPath(normalized)
            if relative.is_absolute() or '..' in relative.parts or ':' in normalized or not relative.parts:
                raise ValueError('Unsafe archive path')
            if hashlib.sha256(archive.read(name)).hexdigest() != digest:
                raise ValueError('Backup checksum mismatch')
        target.mkdir(parents=True)
        for name in manifest:
            output = target.joinpath(*PurePosixPath(name.replace('\\', '/')).parts)
            if not output.resolve().is_relative_to(target):
                raise ValueError('Unsafe destination')
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(archive.read(name))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('archive'); parser.add_argument('destination')
    args = parser.parse_args()
    restore(args.archive, args.destination)
    print('Checksums verified; restored to a new directory. Configure this path before starting.')


if __name__ == '__main__':
    main()
