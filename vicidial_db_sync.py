"""Run one VICIdial database discovery and HTTP recording download cycle."""
import json

from ingestion.vicidial_connector import VicidialRecordingConnector


if __name__ == "__main__":
    print(json.dumps(VicidialRecordingConnector().sync_once(), indent=2))
