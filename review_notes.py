"""
Small helper class to connect to sftp
aiqa rec server. this is supposed to
upload notes to the aiqarecserver for human review
"""

from __future__ import annotations

from pathlib import PurePosixPath

import paramiko

import config


def save_review_notes(
        evaluation_id: int,
        reviewer: str,
        action: str,
        notes: str,
        created_at: str,
) -> None:

    ssh = paramiko.SSHClient()

    if not config.SFTP_KNOWN_HOSTS_FILE:
        raise RuntimeError(
            "SFTP_KNOWN_HOSTS_FILE must be configured."
        )

    ssh.load_host_keys(config.SFTP_KNOWN_HOSTS_FILE)
    ssh.set_missing_host_key_policy(paramiko.RejectPolicy())

    try:
        ssh.connect(
            hostname=config.RECSERVER_SFTP_SERVER,
            port=config.RECSERVER_SFTP_PORT,
            username=config.RECSERVER_SFTP_USER,
            password=config.RECSERVER_SFTP_PASSWORD,
            look_for_keys=False,
            allow_agent=False,
            timeout=20,
            banner_timeout=20,
            auth_timeout=20,
        )

        sftp = ssh.open_sftp()

        try:
            filename = f"evaluation_{evaluation_id}.txt"

            remote_path = str(
                PurePosixPath(config.AIQA_REVIEW_NOTES_DIR)
                / filename
            )

            content = (
                f"Evaluation ID: {evaluation_id}\n"
                f"Reviewed At: {created_at}\n"
                f"Reviewer: {reviewer}\n"
                f"Result: {action.upper()}\n"
                f"\n"
                f"Notes:\n"
                f"{notes}\n"
            )

            with sftp.open(remote_path, "a") as remote_file:
                remote_file.write(content)
                remote_file.write("\n" + "-" * 60 + "\n")

        finally:
            sftp.close()

    finally:
        ssh.close()