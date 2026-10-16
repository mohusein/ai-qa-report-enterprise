"""Durable, checksum-verified backup of successfully graded recordings."""
from __future__ import annotations

import hashlib
import posixpath
import shlex
from pathlib import Path, PurePosixPath

import paramiko

import config
from db import utc_now


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def safe_component(value: object, fallback: str) -> str:
    rendered = "".join(
        character if character.isalnum() or character in "-_." else "_"
        for character in str(value or "").strip()
    ).strip("._")
    return rendered[:180] or fallback


def backup_remote_path(row) -> str:
    date = safe_component(
        row["call_started_at"][:10]
        if row["call_started_at"]
        else "unknown-date",
        "unknown-date",
    )

    program = safe_component(
        row["calibration_program"],
        "UNMAPPED",
    ).upper()

    filename = safe_component(
        row["filename"],
        f"recording-{row['ingestion_id']}",
    )

    unique_filename = f"{row['ingestion_id']}-{filename}"

    root = PurePosixPath(config.GRADED_BACKUP_ROOT)

    if not root.is_absolute() or ".." in root.parts:
        raise ValueError(
            "GRADED_BACKUP_ROOT must be an absolute safe path"
        )

    return str(root / date / program / unique_filename)


def _mkdirs(sftp, directory: str) -> None:
    current = "/"
    for part in PurePosixPath(directory).parts[1:]:
        current = posixpath.join(current, part)
        try:
            sftp.stat(current)
        except FileNotFoundError:
            sftp.mkdir(current)


def _connect():
    if not all((config.GRADED_BACKUP_HOST, config.GRADED_BACKUP_USERNAME,
                config.GRADED_BACKUP_PASSWORD, config.GRADED_BACKUP_KNOWN_HOSTS_FILE)):
        raise RuntimeError("Graded backup SFTP credentials or known-hosts file are incomplete")
    client = paramiko.SSHClient()
    client.load_host_keys(config.GRADED_BACKUP_KNOWN_HOSTS_FILE)
    client.set_missing_host_key_policy(paramiko.RejectPolicy())
    client.connect(
        config.GRADED_BACKUP_HOST,
        port=config.GRADED_BACKUP_PORT,
        username=config.GRADED_BACKUP_USERNAME,
        password=config.GRADED_BACKUP_PASSWORD,
        look_for_keys=False,
        allow_agent=False,
        timeout=15,
    )
    return client


def backup_pending_recordings(conn, limit: int = 10) -> dict:
    if not config.GRADED_BACKUP_ENABLED:
        return {"selected": 0, "backed_up": 0, "failed": 0}
    rows = conn.execute(
        """SELECT r.ingestion_id, r.filename, r.local_path, r.call_started_at,
                  r.checksum_sha256, e.calibration_program
           FROM IngestedRecordings r
           JOIN CallEvaluations e ON e.call_group_id=r.call_group_id
           WHERE r.status='completed'
             AND UPPER(COALESCE(e.calibration_program, '')) IN ('VA', 'MAGNOLIA', 'DEBT')
             AND COALESCE(e.rubric_version, '') <> ''
             AND COALESCE(r.backup_status, 'pending') <> 'completed'
             AND r.backup_attempts < ?
           ORDER BY r.updated_at LIMIT ?""",
        (config.GRADED_BACKUP_MAX_ATTEMPTS, limit),
    ).fetchall()
    stats = {"selected": len(rows), "backed_up": 0, "failed": 0}
    if not rows:
        return stats
    client = None
    try:
        try:
            client = _connect()
        except Exception as exc:
            for row in rows:
                conn.execute(
                    """UPDATE IngestedRecordings SET backup_status='failed',
                       backup_attempts=backup_attempts+1, backup_error=?, updated_at=?
                       WHERE ingestion_id=?""",
                    (f"{type(exc).__name__}: {exc}"[:1000], utc_now(), row["ingestion_id"]),
                )
            conn.commit()
            stats["failed"] = len(rows)
            return stats
        sftp = client.open_sftp()
        for row in rows:
            try:
                local = Path(row["local_path"] or "")
                if not local.is_file():
                    raise FileNotFoundError("Local graded recording is unavailable for backup")
                checksum = row["checksum_sha256"] or sha256_file(local)
                remote = backup_remote_path(row)
                _mkdirs(sftp, posixpath.dirname(remote))
                temporary = remote + ".part"
                sftp.put(str(local), temporary)

                if sftp.stat(temporary).st_size != local.stat().st_size:
                    raise IOError("Remote backup size verification failed")

                _, stdout, stderr = client.exec_command(
                    "sha256sum -- " + shlex.quote(temporary),
                    timeout=30,
                )

                remote_checksum = stdout.read().decode(
                    "utf-8", "replace"
                ).split(maxsplit=1)[0]

                error = stderr.read().decode(
                    "utf-8", "replace"
                ).strip()

                if stdout.channel.recv_exit_status() != 0 or error:
                    raise IOError("Remote backup checksum command failed")

                if remote_checksum != checksum:
                    raise IOError(
                        "Remote backup checksum verification failed"
                    )

                sftp.posix_rename(temporary, remote)

                conn.execute(
                    """UPDATE IngestedRecordings SET backup_status='completed',
                       backup_attempts=backup_attempts+1, backup_remote_path=?,
                       backup_checksum_sha256=?, backup_error=NULL, backed_up_at=?, updated_at=?
                       WHERE ingestion_id=?""",
                    (remote, checksum, utc_now(), utc_now(), row["ingestion_id"]),
                )
                conn.commit()
                stats["backed_up"] += 1
            except Exception as exc:
                conn.execute(
                    """UPDATE IngestedRecordings SET backup_status='failed',
                       backup_attempts=backup_attempts+1, backup_error=?, updated_at=?
                       WHERE ingestion_id=?""",
                    (f"{type(exc).__name__}: {exc}"[:1000], utc_now(), row["ingestion_id"]),
                )
                conn.commit()
                stats["failed"] += 1
        sftp.close()
    finally:
        if client:
            client.close()
    return stats
