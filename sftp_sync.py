"""Run one incremental SFTP discovery/download cycle."""
import json

from ingestion.sftp_connector import SFTPRecordingConnector


if __name__ == "__main__":
    with SFTPRecordingConnector("Red Vici") as connector:
        print(json.dumps(connector.sync_once(), indent=2))
