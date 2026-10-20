from pathlib import PurePosixPath
from types import SimpleNamespace

import pytest

import ingestion.graded_backup as backup


class Row(dict):
    __getattr__ = dict.__getitem__


def test_backup_path_is_grouped_by_date_and_calibration(monkeypatch):
    monkeypatch.setattr(backup.config, "GRADED_BACKUP_ROOT", "/home/mulki/graded-recordings")
    row = Row(
        ingestion_id=7,
        call_started_at="2026-08-19T12:30:00",
        calibration_program="DEBT",
        filename="call 7.mp3",
    )
    result = backup.backup_remote_path(row)
    assert result == "/home/mulki/graded-recordings/2026-08-19/DEBT/7-call_7.mp3"
    assert ".." not in PurePosixPath(result).parts


def test_backup_path_rejects_unsafe_root(monkeypatch):
    monkeypatch.setattr(backup.config, "GRADED_BACKUP_ROOT", "../escape")
    row = Row(ingestion_id=7, call_started_at=None, calibration_program=None, filename="x.mp3")
    try:
        backup.backup_remote_path(row)
    except ValueError as exc:
        assert "absolute safe path" in str(exc)
    else:
        raise AssertionError("unsafe root accepted")


def test_missing_date_uses_complete_unknown_date_folder(monkeypatch):
    monkeypatch.setattr(backup.config, "GRADED_BACKUP_ROOT", "/home/mulki/graded-recordings")
    row = Row(ingestion_id=7, call_started_at=None, calibration_program="VA", filename="x.mp3")
    assert "/unknown-date/VA/" in backup.backup_remote_path(row)


@pytest.mark.parametrize("rename_fails", [False, True])
def test_backup_publishes_verified_file_before_marking_completed(tmp_path, monkeypatch, rename_fails):
    audio = tmp_path / "call.mp3"
    audio.write_bytes(b"recorded audio")
    checksum = backup.sha256_file(audio)
    events = []
    row = Row(ingestion_id=7, filename=audio.name, local_path=str(audio),
              call_started_at=None, calibration_program="DEBT", checksum_sha256=checksum)

    class Connection:
        def execute(self, sql, params=()):
            if sql.lstrip().startswith("SELECT"):
                return SimpleNamespace(fetchall=lambda: [row])
            events.append("complete" if "backup_status='completed'" in sql else "failed")

        def commit(self):
            pass

    class SFTP:
        def stat(self, path):
            return SimpleNamespace(st_size=audio.stat().st_size)

        def put(self, source, destination):
            events.append("upload")

        def posix_rename(self, source, destination):
            assert source == destination + ".part"
            events.append("rename")
            if rename_fails:
                raise OSError("rename failed")

        def close(self):
            pass

    class Client:
        def open_sftp(self):
            return SFTP()

        def exec_command(self, command, timeout):
            events.append("verify")
            stdout = SimpleNamespace(
                read=lambda: f"{checksum}  call.mp3".encode(),
                channel=SimpleNamespace(recv_exit_status=lambda: 0),
            )
            return None, stdout, SimpleNamespace(read=lambda: b"")

        def close(self):
            pass

    monkeypatch.setattr(backup.config, "GRADED_BACKUP_ENABLED", True)
    monkeypatch.setattr(backup.config, "GRADED_BACKUP_ROOT", "/backups")
    monkeypatch.setattr(backup, "_connect", Client)
    result = backup.backup_pending_recordings(Connection())
    assert events == ["upload", "verify", "rename", "failed" if rename_fails else "complete"]
    assert result == {"selected": 1, "backed_up": int(not rename_fails), "failed": int(rename_fails)}
