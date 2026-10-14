from __future__ import annotations

from datetime import datetime, timedelta, timezone
import threading
import traceback

from db import get_connection


class DownloadHeartbeat:
    def __init__(
        self,
        ingestion_id: int,
        processing_token: str,
        stale_minutes: int,
    ) -> None:
        if stale_minutes <= 0:
            raise ValueError("stale_minutes must be positive")

        self._ingestion_id: int = ingestion_id
        self._processing_token: str = processing_token
        self._interval_seconds: float = min(
            30.0,
            stale_minutes * 60.0 / 3.0,
        )
        self._stop_event: threading.Event = threading.Event()
        self.is_ownership_lost: threading.Event = threading.Event()
        self._thread: threading.Thread | None = None

    @staticmethod
    def _recover_stale(stale_minutes: int) -> int:
        if stale_minutes <= 0:
            raise ValueError("stale_minutes must be positive")

        now: datetime = datetime.now(timezone.utc)
        cutoff: str = (
            now - timedelta(minutes=stale_minutes)
        ).isoformat()

        conn = get_connection()

        try:
            cursor = conn.execute(
                """UPDATE IngestedRecordings
                   SET status='download_failed',
                       processing_token=NULL,
                       last_error='Download lease expired; retry required',
                       updated_at=?
                   WHERE status='downloading'
                     AND updated_at < ?""",
                (now.isoformat(), cutoff),
            )
            recovered_count: int = cursor.rowcount
            conn.commit()
            return recovered_count

        except Exception:
            conn.rollback()
            raise

        finally:
            conn.close()

    def _refresh(self) -> bool:
        conn = get_connection()

        try:
            cursor = conn.execute(
                """UPDATE IngestedRecordings
                   SET updated_at=?
                   WHERE ingestion_id=?
                     AND processing_token=?
                     AND status='downloading'""",
                (
                    datetime.now(timezone.utc).isoformat(),
                    self._ingestion_id,
                    self._processing_token,
                ),
            )
            is_refreshed: bool = cursor.rowcount == 1
            conn.commit()
            return is_refreshed

        except Exception:
            conn.rollback()
            raise

        finally:
            conn.close()

    def _run(self) -> None:
        is_active: bool = True

        while (
            is_active
            and not self._stop_event.wait(self._interval_seconds)
        ):
            try:
                is_active = self._refresh()
            except Exception:
                traceback.print_exc()
                is_active = False

            if not is_active:
                self.is_ownership_lost.set()

    def __enter__(self) -> DownloadHeartbeat:
        if not self._refresh():
            raise RuntimeError("Download ownership expired")

        self._thread = threading.Thread(
            target=self._run,
            name="qa-download-heartbeat",
            daemon=True,
        )
        self._thread.start()
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self._stop_event.set()

        if self._thread is not None:
            self._thread.join()