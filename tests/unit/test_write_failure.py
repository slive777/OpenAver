"""K2: permissions on our own generated artifact bytes."""
import os
import stat

from core.write_failure import artifact_write


def test_landing_permissions_follow_umask_and_existing_mode(tmp_path):
    previous = os.umask(0o022)
    try:
        dest = tmp_path / 'artifact'
        with artifact_write(dest, 'nfo', mode='w', encoding='utf-8') as fh:
            fh.write('new')
        assert stat.S_IMODE(dest.stat().st_mode) == 0o644
        dest.chmod(0o664)
        with artifact_write(dest, 'nfo', mode='w', encoding='utf-8') as fh:
            fh.write('replacement')
        assert stat.S_IMODE(dest.stat().st_mode) == 0o664
    finally:
        os.umask(previous)
