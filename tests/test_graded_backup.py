from pathlib import PurePosixPath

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
    assert result == "/home/mulki/graded-recordings/2026-08-19/DEBT/call_7.mp3"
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
