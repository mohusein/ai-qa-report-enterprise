"""Run with the production image, a temporary SQLite DB, and no network."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import config
import db
import timestamp_regrade as regrade
import regrade_control_runtime as controls
from fastapi.testclient import TestClient


class RegradeControlsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        config.DATABASE_URL = ""
        db.DB_PATH = Path(self.temp.name) / "test.db"
        db.init_db()
        self.runner = controls.RegradeRunner(Path(self.temp.name) / "jobs.json")
        self.runner.thread = Mock(is_alive=lambda: True)
        self.runner_patch = patch.object(controls, "runner", self.runner)
        self.runner_patch.start()
        self.addCleanup(self.runner_patch.stop)
        controls.app.dependency_overrides[controls.require_dashboard_access] = lambda: "reviewer"
        controls.app.dependency_overrides[controls.require_reviewer] = lambda: "reviewer"
        self.addCleanup(controls.app.dependency_overrides.clear)
        self.client = TestClient(controls.app, headers={"Origin": "http://testserver"})
        self.addCleanup(self.client.close)
        conn = db.get_connection()
        now = db.utc_now()
        for number, (program, disposition) in enumerate((("DEBT", "XFER"), ("VA", "XFER"), ("IDR", "XFER"), ("DEBT", "SALE")), 1):
            group = f"group-{number}"
            conn.execute('''INSERT INTO CallGroups(call_group_id,source,grouping_method,grouping_reason,
                latest_segment_received_at,group_status,ready_after,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?,?)''', (group,'test','test','test',now,'completed',now,now,now))
            for segment in range(2 if number == 1 else 1):
                conn.execute("""INSERT INTO IngestedRecordings(source,remote_path,filename,call_group_id,remote_size,
                    remote_modified_at,status,raw_disposition,metadata_json,discovered_at,updated_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?)""", ("test", f"remote-{number}-{segment}", f"call-{number}-{segment}.mp3",
                    group, 1, 1, "completed", disposition, json.dumps({"source_program": program}), now, now))
            db.save_evaluation(conn, group, {"call_group_id": group}, "transcript", {"program": program, "loan_type": program, "score": 90, "overall_status": "PASS"})
        conn.commit()
        conn.close()

    def start_job(self, sample=False):
        response = self.client.post("/api/v1/admin/regrade", json={"sample": sample, "batch_size": 10})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_full_regrade_queues_all_eligible_calls_once_and_persists_runner_ownership(self):
        job = self.start_job()
        self.assertEqual(job["eligible_recordings"], 2)
        self.assertEqual(job["counts"], {"queued": 2})
        self.assertEqual(json.loads(self.runner.path.read_text()), [job["job_id"]])
        repeated = self.start_job()
        self.assertEqual(repeated["job_id"], job["job_id"])
        self.assertTrue(repeated["already_running"])

    def test_pause_resume_and_retry_failed(self):
        job = self.start_job(sample=True)
        route = f"/api/v1/admin/regrade/{job['job_id']}/action"
        self.assertEqual(self.client.post(route, json={"action": "pause"}).json()["status"], "paused")
        self.assertEqual(regrade.process_regrade_batch(job_id=job["job_id"])["selected"], 0)
        self.assertEqual(self.client.post(route, json={"action": "resume"}).json()["status"], "running")
        conn = db.get_connection()
        conn.execute("UPDATE RegradeItems SET status='failed',error='test' WHERE job_id=?", (job["job_id"],))
        conn.execute("UPDATE RegradeJobs SET status='completed' WHERE job_id=?", (job["job_id"],))
        conn.commit(); conn.close()
        retried = self.client.post(route, json={"action": "retry_failed"})
        self.assertEqual(retried.status_code, 200)
        self.assertEqual(retried.json()["counts"], {"queued": 2})

    def test_bad_jobs_and_invalid_transitions_report_errors(self):
        self.assertEqual(self.client.post("/api/v1/admin/regrade/9999/action", json={"action": "pause"}).status_code, 404)
        job = self.start_job()
        route = f"/api/v1/admin/regrade/{job['job_id']}/action"
        self.assertEqual(self.client.post(route, json={"action": "retry_failed"}).status_code, 409)
        self.assertEqual(self.client.post(route, json={"action": "invalid"}).status_code, 422)

    def test_cross_origin_and_unauthenticated_writes_rejected(self):
        self.assertEqual(self.client.post("/api/v1/admin/regrade", json={"sample": False}, headers={"Origin": "http://elsewhere"}).status_code, 403)
        del controls.app.dependency_overrides[controls.require_reviewer]
        self.assertEqual(self.client.post("/api/v1/admin/regrade", json={"sample": False}).status_code, 401)
        self.assertEqual(regrade.job_status()["status"], "not_started")

    def test_scoped_processing_leaves_other_jobs_and_leases_untouched(self):
        old = regrade.create_regrade_job()
        conn = db.get_connection()
        conn.execute("UPDATE RegradeJobs SET status='stopped' WHERE job_id=?", (old["job_id"],))
        conn.execute("UPDATE RegradeItems SET status='processing',updated_at='2000-01-01' WHERE job_id=?", (old["job_id"],))
        conn.commit(); conn.close()
        new = self.start_job()
        with patch.object(regrade, "combined_group_transcript", return_value=("text", [], {})):
            stats = regrade.process_regrade_batch(limit=1, job_id=new["job_id"])
        self.assertEqual(stats["failed"], 1)
        self.assertEqual(regrade.job_status(old["job_id"])["counts"], {"processing": 2})

    def test_runner_processes_and_audits_full_job_without_model_network_calls(self):
        job = self.start_job()
        def transcript(conn, group):
            return "evidence transcript", [], {"call_group_id": group, "timestamp_segments": [{"start": 0, "end": 2, "text": "evidence"}]}
        with patch.object(regrade, "combined_group_transcript", side_effect=transcript), patch.object(regrade, "QAEngine"), patch.object(regrade, "evaluate_routed_call", return_value={"program": "DEBT", "loan_type": "DEBT", "score": 80, "overall_status": "PASS"}):
            stats = regrade.process_regrade_batch(limit=10, job_id=job["job_id"])
        self.assertEqual(stats["completed"], 2)
        finished = regrade.job_status(job["job_id"])
        self.assertEqual(finished["status"], "completed")
        self.assertEqual(finished["progress_percentage"], 100)
        conn = db.get_connection()
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM EvaluationGradeHistory WHERE regrade_job_id=?", (job["job_id"],)).fetchone()[0], 2)
        conn.close()

    def test_pause_still_works_when_runner_reports_a_transient_error(self):
        job = self.start_job()
        self.runner.error = "temporary provider outage"
        route = f"/api/v1/admin/regrade/{job['job_id']}/action"
        self.assertEqual(self.client.post(route, json={"action": "pause"}).status_code, 200)
        self.assertEqual(self.client.post(route, json={"action": "resume"}).status_code, 503)

    def test_available_count_and_exact_quantity(self):
        self.assertEqual(self.client.get("/api/v1/admin/regrade").json()["available_recordings"], 2)
        result = self.client.post("/api/v1/admin/regrade", json={"sample": False, "max_recordings": 1})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["eligible_recordings"], 1)
        self.assertEqual(result.json()["counts"], {"queued": 1})
        self.assertEqual(self.client.get("/api/v1/admin/regrade").json()["available_recordings"], 1)

    def test_count_limits_reject_invalid_or_stale_requests_without_creating_jobs(self):
        for value in (0, -1, 1.5, True, "2", 3):
            response = self.client.post("/api/v1/admin/regrade", json={"sample": False, "max_recordings": value})
            self.assertEqual(response.status_code, 409 if value == 3 else 422, response.text)
        self.assertEqual(regrade.job_status()["status"], "not_started")
        regrade.create_regrade_job(max_recordings=1)
        response = self.client.post("/api/v1/admin/regrade", json={"sample": False, "max_recordings": 2})
        self.assertEqual(response.status_code, 409)

    def test_stop_cancels_queue_preserves_job_and_releases_availability(self):
        job = self.start_job()
        route = f"/api/v1/admin/regrade/{job['job_id']}/action"
        stopped = self.client.post(route, json={"action": "stop"})
        self.assertEqual(stopped.status_code, 200)
        self.assertEqual(stopped.json()["status"], "stopped")
        self.assertEqual(stopped.json()["counts"], {"cancelled": 2})
        self.assertEqual(regrade.regrade_availability(), 2)
        self.assertEqual(regrade.process_regrade_batch(job_id=job["job_id"])["selected"], 0)
        self.assertEqual(self.client.post(route, json={"action": "resume"}).status_code, 409)
        self.assertEqual(self.client.post(route, json={"action": "retry_failed"}).status_code, 409)

    def test_stop_during_processing_keeps_stopped_status_after_current_call_finishes(self):
        job = self.start_job()
        def transcript(conn, group):
            regrade.set_job_status(job["job_id"], "stop")
            return "transcript", [], {"call_group_id": group, "timestamp_segments": [{"start": 0, "end": 1, "text": "evidence"}]}
        with patch.object(regrade, "combined_group_transcript", side_effect=transcript), patch.object(regrade, "QAEngine"), patch.object(regrade, "evaluate_routed_call", return_value={"program": "DEBT", "loan_type": "DEBT", "score": 80, "overall_status": "PASS"}):
            stats = regrade.process_regrade_batch(limit=10, job_id=job["job_id"])
        self.assertEqual(stats["completed"], 1)
        self.assertEqual(regrade.job_status(job["job_id"])["status"], "stopped")
        self.assertEqual(regrade.job_status(job["job_id"])["counts"], {"completed": 1, "cancelled": 1})

    def test_deployment_suspension_is_preserved_until_explicit_resume(self):
        job = self.start_job()
        self.runner.suspended = True
        self.runner.persist()
        loaded = controls.RegradeRunner(self.runner.path)
        self.assertTrue(loaded.suspended)
        self.assertEqual(loaded.ids, {job["job_id"]})
        self.runner.action(job["job_id"], "resume")
        self.assertFalse(self.runner.suspended)

    def test_stopping_suspended_work_cancels_its_interrupted_attempt(self):
        job = self.start_job()
        conn = db.get_connection()
        conn.execute("UPDATE RegradeItems SET status='processing' WHERE job_id=?", (job["job_id"],))
        conn.commit(); conn.close()
        self.runner.suspended = True
        self.runner.action(job["job_id"], "stop")
        self.assertEqual(regrade.job_status(job["job_id"])["counts"], {"cancelled": 2})
        self.assertTrue(self.runner.suspended)

    def test_suspended_startup_does_not_requeue_interrupted_work(self):
        job = self.start_job()
        conn = db.get_connection()
        conn.execute("UPDATE RegradeItems SET status='processing' WHERE job_id=?", (job["job_id"],))
        conn.commit(); conn.close()
        self.runner.suspended = True
        with patch.object(self.runner, "run"):
            self.runner.start()
            self.runner.thread.join(1)
        self.assertEqual(regrade.job_status(job["job_id"])["counts"], {"processing": 2})


if __name__ == "__main__":
    unittest.main(verbosity=2)
