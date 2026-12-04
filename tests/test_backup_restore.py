import hashlib
import json
import subprocess
import sys
import zipfile

import pytest

from scripts.restore_stopped import restore


def test_quiesced_backup_restore_and_tamper_rejection(tmp_path):
    source=tmp_path/'original';source.mkdir()
    (source/'application.db').write_bytes(b'stopped synthetic database fixture')
    nested=source/'knowledge';nested.mkdir();(nested/'metadata.json').write_text('{"synthetic":true}')
    archive=tmp_path/'backup.zip';destination=tmp_path/'restored'
    subprocess.run([sys.executable,'scripts/backup_stopped.py',str(source),str(archive),'--confirm-all-writers-stopped'],check=True,capture_output=True)
    restore(archive,destination)
    assert (destination/'application.db').read_bytes()==(source/'application.db').read_bytes()
    assert (destination/'knowledge/metadata.json').read_bytes()==(nested/'metadata.json').read_bytes()
    with pytest.raises(ValueError):restore(archive,destination)
    bad=tmp_path/'bad.zip'
    with zipfile.ZipFile(bad,'w') as z:
        z.writestr('x','tampered');z.writestr('backup-manifest.json',json.dumps({'x':hashlib.sha256(b'original').hexdigest()}))
    with pytest.raises(ValueError,match='checksum'):restore(bad,tmp_path/'bad-restore')
    assert not (tmp_path/'bad-restore').exists()


def test_restore_rejects_parent_traversal(tmp_path):
    archive=tmp_path/'traversal.zip'
    with zipfile.ZipFile(archive,'w') as z:
        z.writestr('../escape','x');z.writestr('backup-manifest.json',json.dumps({'../escape':hashlib.sha256(b'x').hexdigest()}))
    with pytest.raises(ValueError,match='Unsafe'):restore(archive,tmp_path/'restored')
    assert not (tmp_path/'escape').exists()
