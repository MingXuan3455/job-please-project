from datetime import timedelta
from io import BytesIO
import os
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TransactionTestCase
from django.utils import timezone
from docx import Document
import pandas as pd

from job_please.matching import Assessment, BedrockError, Requirement
from job_please.models import CachedAssessment, Kind, Listing, Run, Status
from job_please.worker import claim, process, record_assessment

QUERY = {"query": "Data Engineer"}
RESUME = "Built ETL pipelines in Python. Contact: user@example.com"
DESCRIPTION = (
    "Build Python pipelines in production. We seek ETL, data quality, and monitoring experience. "
    "This role collaborates with analysts on database design and supports a reporting platform."
)
MATCH = Assessment(
    fit="Strong", summary="The resume shows ETL experience.",
    requirements=[Requirement(requirement="ETL", status="Supported", evidence="Built ETL pipelines in Python.")],
)


def posting(index, *, description=DESCRIPTION):
    return {
        "title": f"Data Engineer {index}", "company": "Example", "location": "Singapore",
        "description": description, "job_url": f"https://sg.indeed.com/viewjob?jk={index}",
    }


class WorkflowTests(TransactionTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"AWS_BEARER_TOKEN_BEDROCK": "fake"}))
        self.client = Client(enforce_csrf_checks=True)
        self.latest()
        self.csrf = {"X-CSRFToken": self.client.cookies["csrftoken"].value}

    def latest(self):
        return self.client.get("/api/searches/latest").json()

    def submit(self, path, data):
        return self.client.post(path, data, content_type="application/json", headers=self.csrf)

    def search(self, count=1):
        response = self.submit("/api/searches", QUERY)
        self.assertEqual(response.status_code, 202)
        search_id = response.json()["id"]
        with patch("jobspy.scrape_jobs", side_effect=[pd.DataFrame([posting(i) for i in range(count)]), pd.DataFrame()]):
            process(claim())
        return search_id

    def rank(self, search_id, text=RESUME):
        response = self.submit(f"/api/searches/{search_id}/rankings", {"text": text})
        self.assertEqual(response.status_code, 202)
        return response.json()["id"]

    def test_csrf_and_resume_preview(self):
        self.assertIsNone(self.latest()["search"])
        self.assertEqual(self.client.post("/api/searches", QUERY, content_type="application/json").status_code, 403)
        document = Document()
        document.add_paragraph(RESUME)
        stream = BytesIO()
        document.save(stream)
        self.assertEqual(
            self.client.post("/api/resume/preview", {
                "file": SimpleUploadedFile("resume.docx", stream.getvalue()),
            }, headers=self.csrf).json()["text"],
            "Built ETL pipelines in Python. Contact: [email removed]",
        )
        self.assertEqual(
            self.client.post("/api/resume/preview", {
                "file": SimpleUploadedFile("unreadable.pdf", b"invalid"),
            }, headers=self.csrf).status_code,
            422,
        )
        self.assertFalse(Run.objects.exists())

    def test_queued_search_deduplicates_and_returns_partial_snapshot(self):
        first = self.submit("/api/searches", QUERY).json()["id"]
        self.assertEqual(first, self.submit("/api/searches", QUERY).json()["id"])
        self.assertEqual(self.latest()["search"]["status"], Status.QUEUED)
        duplicate = {**posting(1), "job_url": "https://sg.indeed.com/viewjob?jk=1&tracking=2"}
        linkedin = pd.DataFrame()
        linkedin.attrs["errors"] = {"linkedin": "HTTP 429"}
        with patch("jobspy.scrape_jobs", side_effect=[pd.DataFrame([posting(1), duplicate, posting(2, description="Short")]), linkedin]):
            process(claim())
        search = self.client.get(f"/api/runs/{first}").json()
        self.assertEqual(search["status"], Status.PARTIAL)
        self.assertEqual(len(search["jobs"]), 2)
        self.assertEqual(search["board_errors"], {"linkedin": "The board rate-limited a request."})
        self.assertFalse(search["jobs"][1]["can_rank"])
        latest = self.search()
        self.assertNotEqual(first, latest)
        self.assertEqual(self.latest()["search"]["id"], latest)
        self.assertEqual(Listing.objects.filter(search_id=first).count(), 2)

    def test_ranks_two_batches_and_reuses_cache_across_searches(self):
        search_id = self.search(21)
        first = self.rank(search_id)
        self.assertEqual(first, self.rank(search_id))
        queued = Run.objects.get(pk=first)
        self.assertEqual(queued.total, 20)
        self.assertNotIn("user@example.com", queued.resume_text)
        with patch("job_please.worker.compare", return_value=MATCH) as model:
            process(claim())
            self.assertEqual(model.call_count, 20)
            self.assertEqual(len(self.latest()["ranking"]["assessments"]), 20)
            second = self.rank(search_id)
            process(claim())
            self.assertEqual(model.call_count, 21)
            self.assertEqual(len(self.latest()["ranking"]["assessments"]), 21)
        self.assertEqual(Run.objects.get(pk=first).resume_text, "")
        self.assertEqual(Run.objects.get(pk=second).resume_text, "")
        next_search = self.search(21)
        cached = self.rank(next_search)
        self.assertEqual(Run.objects.get(pk=cached).total, 0)
        self.assertEqual(len(self.latest()["ranking"]["assessments"]), 21)
        different_resume = self.rank(next_search, "Built other services.")
        self.assertEqual(Run.objects.get(pk=different_resume).total, 20)

    def test_reclaimed_run_keeps_saved_matches_and_fences_former_worker(self):
        rank_id = self.rank(self.search(2))
        former = claim()
        item = former.items.select_related("listing").order_by("listing__position").first()
        self.assertTrue(record_assessment(former, item, MATCH, ""))
        self.assertEqual(len(self.latest()["ranking"]["assessments"]), 1)
        Run.objects.filter(pk=rank_id).update(lease_until=timezone.now() - timedelta(seconds=1))
        replacement = claim()
        self.assertNotEqual(former.claim_token, replacement.claim_token)
        self.assertFalse(record_assessment(former, item, MATCH, ""))
        with patch("job_please.worker.compare", return_value=MATCH) as model:
            process(replacement)
            model.assert_called_once()
        self.assertEqual(Run.objects.get(pk=rank_id).processed, 2)

    def test_bedrock_failure_preserves_completed_assessments_for_retry(self):
        search_id = self.search(2)
        rank_id = self.rank(search_id)
        with patch("job_please.worker.compare", side_effect=[MATCH, BedrockError("Bedrock returned HTTP 429.")]):
            process(claim())
        partial = self.latest()["ranking"]
        self.assertEqual(partial["status"], Status.PARTIAL)
        self.assertEqual(len(partial["assessments"]), 1)
        self.assertEqual(Run.objects.get(pk=rank_id).resume_text, "")
        self.assertEqual(Run.objects.get(pk=self.rank(search_id)).total, 1)

    def test_clear_during_ranking_discards_late_result_and_leaves_jobs(self):
        search_id = self.search(2)
        rank_id = self.rank(search_id)
        run = claim()
        item = run.items.select_related("listing").order_by("listing__position").first()
        self.assertTrue(record_assessment(run, item, MATCH, ""))

        def clear_while_waiting(*args):
            self.assertEqual(self.client.delete("/api/resume", headers=self.csrf).status_code, 200)
            return MATCH

        with patch("job_please.worker.compare", side_effect=clear_while_waiting) as model:
            process(run)
            model.assert_called_once()
        self.assertFalse(CachedAssessment.objects.exists())
        cleared = Run.objects.get(pk=rank_id)
        self.assertEqual(cleared.status, Status.CANCELLED)
        self.assertEqual(cleared.resume_text, "")
        self.assertEqual(cleared.resume_fingerprint, "")
        current = self.latest()
        self.assertIsNone(current["ranking"])
        self.assertEqual(len(current["search"]["jobs"]), 2)

    def test_expired_rankings_are_scrubbed_without_a_model_call(self):
        rank_id = self.rank(self.search())
        Run.objects.filter(pk=rank_id).update(deadline=timezone.now() - timedelta(seconds=1))
        self.assertIsNone(claim())
        run = Run.objects.get(pk=rank_id)
        self.assertEqual(run.status, Status.EXPIRED)
        self.assertEqual(run.resume_text, "")
        self.assertFalse(Run.objects.filter(kind=Kind.RANK, status=Status.RUNNING).exists())
